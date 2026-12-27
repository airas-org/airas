import gzip
import hashlib
import io
import json
import subprocess
import tarfile
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from airas.verification import constants
from airas.verification.entrypoints import verify_experiment as verify_entrypoint
from airas.verification.observation_and_record.record import (
    assemble_record,
    derived_values,
    record_files_for_lean,
)
from airas.verification.observation_and_record.targets import literature
from airas.verification.verifiers.formalization_faithfulness import (
    behavior,
    configuration,
)
from airas.verification.verifiers.lean import prove_tree
from airas.verification.verifiers.llm_as_a_judge import literature as literature_judge


def test_merged_puts_the_check_results_into_the_record():
    observed = {
        "calls": [],
        "server": {
            "chatTemplateCheck": {"responseCount": 2, "mismatchedPromptCount": 2}
        },
    }
    results: dict[str, Any] = {key: [] for key in constants.CHECK_FIELDS} | {
        "mismatchedPromptCount": 1
    }
    merged = verify_entrypoint.merged(observed, results)
    assert merged["server"]["chatTemplateCheck"] == {
        "responseCount": 2,
        "mismatchedPromptCount": 1,
    }
    assert merged["codeChecks"] == [] and merged["calls"] == []


def test_the_record_fields_are_either_observations_or_checks():
    names = [name for name, _ in assemble_record.STRUCTURES["Record"]]
    assert set(constants.CHECK_FIELDS) <= set(names)
    assert "server" not in constants.CHECK_FIELDS


def test_observed_value_follows_content_not_address():
    row = {
        "type": "tuple",
        "address": 5,
        "items": [
            {
                "type": "tuple",
                "items": [{"type": "str", "value": "a"}, {"type": "str", "value": "1"}],
            }
        ],
    }
    copied = row | {"address": 9}
    assert assemble_record.observed_value(row) == assemble_record.observed_value(copied)
    assert assemble_record.observed_value(row)["fields"] == ["a"]
    assert assemble_record.observed_value(
        {"type": "float", "address": 7, "value": 0.1}
    )["number"] == Fraction(1, 10)


def test_elements_split_lists_but_not_rows():
    rows = {
        "type": "list",
        "items": [
            {
                "type": "tuple",
                "items": [
                    {
                        "type": "tuple",
                        "items": [
                            {"type": "str", "value": "a"},
                            {"type": "str", "value": "1"},
                        ],
                    }
                ],
            }
        ]
        * 2,
    }
    assert len(assemble_record._elements(rows)) == 2
    pair = {
        "type": "tuple",
        "items": [{"type": "float", "value": 0.5}, {"type": "NoneType", "value": None}],
    }
    assert len(assemble_record._elements(pair)) == 2


def test_configuration_and_behavior_records_split_violations():
    configured = configuration.configuration_record(
        {
            "violations": [
                "逆向き: 構成に無い部品 x",
                "部品: 構成の y を、呼んでいない",
            ],
            "forwardedToJudge": ["z"],
        }
    )
    assert configured == {
        "missingFromCode": ["部品: 構成の y を、呼んでいない"],
        "outsideConfiguration": ["逆向き: 構成に無い部品 x"],
        "forwardedToJudge": ["z"],
    }
    behaved = behavior.behavior_record(
        {
            "violations": [
                "グローバル変数: global 文",
                "finally: return",
                "前提: getattr",
            ]
        }
    )
    assert behaved == {
        "hiddenFailures": ["finally: return", "前提: getattr"],
        "undeclaredSideEffects": ["グローバル変数: global 文", "前提: getattr"],
    }


def test_entry_content_reads_lines_from_e_print():
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        data = "intro\nWe measure the   error\nof each model.\nend\n".encode()
        info = tarfile.TarInfo("sections/method.tex")
        info.size = len(data)
        archive.addfile(info, io.BytesIO(data))
    source, path, first, last = literature.parse_location(
        "arXiv:1234.56789v1/sections/method.tex#L2-L3"
    )
    assert (source, path, first, last) == (
        "arXiv:1234.56789v1",
        "sections/method.tex",
        2,
        3,
    )
    assert (
        literature.entry_content(
            literature.archive_files(source, buffer.getvalue()), path, first, last
        )
        == "We measure the error of each model."
    )
    assert literature.archive_files("arXiv:1", gzip.compress(b"x\n")) == {
        "main.tex": b"x\n"
    }


def test_entry_content_reads_lines_from_a_repository_at_a_commit():
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        data = b"def a := 1\ndef b := 2\n"
        info = tarfile.TarInfo(f"specs-{'a' * 40}/lean/Ste.lean")
        info.size = len(data)
        archive.addfile(info, io.BytesIO(data))
    source, path, first, last = literature.parse_location(
        f"github:owner/specs@{'a' * 40}/lean/Ste.lean#L2-L2"
    )
    assert source == f"github:owner/specs@{'a' * 40}"
    assert (
        literature.entry_content(
            literature.archive_files(source, buffer.getvalue()), path, first, last
        )
        == "def b := 2"
    )


def test_the_meaning_of_code_is_not_judged(monkeypatch):
    monkeypatch.setattr(literature_judge, "meaning_verdict", lambda *_: "pass")
    entries = [{"location": "a", "content": "x"}, {"location": "b", "content": "y"}]
    assert literature_judge.literature_judgements(entries, [["x"], None], "m") == [
        {"location": "a", "aspect": "meaning", "verdict": "pass"}
    ]


def _str(text):
    return {"type": "str", "value": text}


def _number(value):
    return {"type": "float", "value": value}


def _row(*pairs, address=1):
    return {
        "type": "tuple",
        "address": address,
        "items": [
            {"type": "tuple", "items": [_str(name), value]} for name, value in pairs
        ],
    }


def _array(sha, rows, address=2):
    return {
        "type": "numpy.ndarray",
        "address": address,
        "shape": [len(rows)],
        "sha256": sha,
        "rows": rows,
    }


def test_unreadable_values_are_told_apart_by_address():
    first, second = {"type": "dict", "address": 11}, {"type": "dict", "address": 12}
    assert assemble_record.observed_value(first)["location"] == "memory@11"
    assert assemble_record.observed_value(first) != assemble_record.observed_value(
        second
    )
    assert (
        assemble_record.observed_value(
            {"type": "list", "address": 13, "items": [first]}
        )["location"]
        == "memory@13"
    )
    assert assemble_record.observed_value(_array("a", ["r"]))["checksum"] == "a"


def _read(path: str, writer: str | None, thread: int, bytes_read: int, size: int):
    return {
        "operation": "read",
        "path": path,
        "writer": writer,
        "thread": thread,
        "process": 1,
        "bytesRead": bytes_read,
        "size": size,
    }


def test_reads_go_to_the_innermost_call_and_need_not_cover_the_file(monkeypatch):
    builder = object.__new__(assemble_record.Builder)
    monkeypatch.setattr(builder, "file_value", lambda path: path, raising=False)
    events = [
        _read("data/table.parquet", None, 9, 10, 100),
        _read("results/empty.txt", "steps.extract", 1, 0, 0),
        _read("data/only_opened", "steps.extract", 1, 0, 50),
    ]
    calls = [
        {
            "file": file,
            "function": function,
            "thread": 1,
            "process": 1,
            "eventsBefore": before,
            "eventsAfter": after,
            "parent": parent,
            "external": False,
        }
        for file, function, before, after, parent in (
            ("src/run_experiment.py", "run_experiment.main", 0, 3, None),
            ("src/steps.py", "steps.load", 0, 1, 0),
            ("src/steps.py", "steps.extract", 1, 3, 0),
        )
    ]
    result = builder.calls({"events": events, "calls": calls})
    assert {call["function"]: call["reads"] for call in result} == {
        "run_experiment.main": [],
        "steps.load": ["data/table.parquet"],
        "steps.extract": ["results/empty.txt"],
    }
    assert {
        (item["folder"], item["function"], item["fileCount"])
        for item in builder.folder_operations(events)
    } == {("data", "(不明)", 1), ("results", "steps.extract", 1)}


def test_generators_carry_the_seed_they_were_made_with():
    generator = {"type": "numpy.random._generator.Generator", "address": 40}
    raw = [
        {
            "file": "src/steps.py",
            "function": "steps.make_generator",
            "process": 1,
            "external": False,
            "arguments": {"seed": {"type": "int", "value": 0}},
            "returned": generator,
        },
        {
            "file": "src/steps.py",
            "function": "steps.resample",
            "process": 1,
            "external": False,
            "arguments": {"generator": generator},
            "returned": {"type": "NoneType", "value": None},
        },
        {
            "file": "src/steps.py",
            "function": "steps.other",
            "process": 1,
            "external": False,
            "arguments": {"generator": {"type": "dict", "address": 40}},
        },
        {
            "file": "src/steps.py",
            "function": "steps.unread",
            "process": 1,
            "external": False,
            "arguments": None,
        },
    ]
    calls = assemble_record.Builder.__new__(assemble_record.Builder).calls(
        {"events": [], "calls": raw}
    )
    assert [(call["seed"], call["generator"]) for call in calls] == [
        (None, None),
        (0, "numpy.random._generator.Generator"),
        (None, None),
        (None, None),
    ]
    assert [
        (call["process"], call["order"], call["argumentsRead"]) for call in calls
    ] == [(1, 0, True), (1, 1, True), (1, 2, True), (1, 3, False)]


def test_interaction_checks_read_the_declared_arguments(monkeypatch):
    monkeypatch.setattr(
        assemble_record.declarations,
        "declared_values",
        lambda *_: [
            {
                "function": "steps.experiment",
                "environment": "problem",
                "inputs": "points",
            }
        ],
    )
    problem = _row(("problem", _str("p1")))
    points = {
        "type": "list",
        "address": 3,
        "items": [_row(("signal", _number(2.0)), ("pert_A", _number(0.05)))],
    }
    raw = [{"arguments": {"problem": problem, "points": points}}]
    checked = derived_values.interaction_checks([{"function": "steps.experiment"}], raw)
    assert checked == [
        {
            "function": "steps.experiment",
            "environment": assemble_record.observed_value(problem)["checksum"],
            "inputs": [("signal", Fraction(2)), ("pert_A", Fraction(1, 20))],
        }
    ]
    raw = [{"arguments": {"problem": {"type": "dict", "address": 9}, "points": points}}]
    with pytest.raises(ValueError):
        derived_values.interaction_checks([{"function": "steps.experiment"}], raw)


def test_training_checks_collect_the_epochs_inside_each_call(monkeypatch):
    monkeypatch.setattr(
        assemble_record.declarations,
        "declared_values",
        lambda *_: [{"function": "steps.fit", "epoch": "steps.step"}],
    )
    theta, y = _array("t", ["t1", "t2"]), _array("y", ["y1", "y2"], address=3)
    keep = {"type": "list", "address": 4, "items": [{"type": "bool", "value": True}]}
    raw = [
        {"arguments": {"theta": theta, "y": y}, "parent": None},
        {"arguments": {"theta": theta, "y": y, "keep": keep}, "parent": 0},
        {"arguments": {"theta": theta, "y": y, "keep": keep}, "parent": 0},
        {"arguments": {"theta": theta, "y": y, "keep": keep}, "parent": None},
    ]
    calls = [
        {"function": name}
        for name in ("steps.fit", "steps.step", "steps.step", "steps.step")
    ]
    assert derived_values.training_checks(calls, raw) == [
        {
            "function": "steps.fit",
            "data": ["t", "y"],
            "epochRows": [["t1", "t2", "y1", "y2"]] * 2,
        }
    ]


# vLLM のログ（--enable-log-requests と --log-level DEBUG）の形。a のプロンプトは、ログの区切りと同じ文字を中に持つ
VLLM_LOG = """(APIServer pid=1) INFO 12-15 03:48:08 [startup.py:96] non-default args: {'model': '/models/m', 'max_model_len': 64, 'max_num_seqs': 4}
(APIServer pid=1) DEBUG 12-15 03:48:45 [request_logger.py:56] Request chatcmpl-a details: prompt: '<s><|im_start|>user\\nhi, prompt_token_ids: [1]<|im_end|>\\n<|im_start|>assistant\\n', prompt_token_ids: [0, 1], prompt_embeds shape: None.
(APIServer pid=1) INFO 12-15 03:48:45 [request_logger.py:66] Received request chatcmpl-a: params: SamplingParams(n=1, presence_penalty=0.0, frequency_penalty=0.0, repetition_penalty=1.0, temperature=1.0, top_p=0.95, top_k=0, min_p=0.0, seed=None, stop=[], max_tokens=54), lora_request: None.
(APIServer pid=1) DEBUG 12-15 03:48:46 [request_logger.py:56] Request chatcmpl-b details: prompt: '<|im_start|>user\\nyo<|im_end|>\\n<|im_start|>assistant\\n', prompt_token_ids: [5], prompt_embeds shape: None.
(APIServer pid=1) INFO 12-15 03:48:46 [request_logger.py:66] Received request chatcmpl-b: params: SamplingParams(n=1, presence_penalty=0.0, frequency_penalty=0.0, repetition_penalty=1.0, temperature=0.0, top_p=1.0, top_k=0, min_p=0.0, seed=3, stop=[], max_tokens=8), lora_request: None.
"""
VLLM_TEMPLATE = (
    "{{- bos_token }}{%- for message in messages %}{{- '<|im_start|>' + message.role + '\\n' + message.content + '<|im_end|>\\n' }}{%- endfor %}"
    "{%- if add_generation_prompt %}{{- '<|im_start|>assistant\\n' }}{%- endif %}"
)


def vllm_exchange(
    content, status=200, identifier="", prompt_tokens=0, completion_tokens=0
):
    response = {
        "id": identifier,
        "model": "m",
        "system_fingerprint": "vllm-0.35.0-3d2eb8cc",
        "choices": [{"message": {"content": "ok"}}],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "prompt_tokens_details": {"cached_tokens": 0},
        },
    }
    return json.dumps(
        {
            "url": "http://127.0.0.1:8000/v1/chat/completions",
            "request": {
                "model": "m",
                "messages": [{"role": "user", "content": content}],
            },
            "status": status,
            "response": response if status == 200 else {"error": "too long"},
        }
    )


def test_vllm_values_come_from_the_log_lines_with_the_response_id(
    stored, tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    Path("verification").mkdir()
    Path("verification/execution.json").write_text(
        json.dumps(
            {
                "inference_server": {
                    "kind": "vllm",
                    "log_pattern": "Received request|details: prompt|non-default args",
                    "processed_pattern": "Received request",
                    "template_variables": {"bos_token": "<s>"},
                }
            }
        )
    )
    stored(
        {
            "inference_server.log": VLLM_LOG,
            "llm_exchanges.jsonl": "\n".join(
                [
                    vllm_exchange(
                        "hi, prompt_token_ids: [1]",
                        identifier="chatcmpl-a",
                        prompt_tokens=10,
                        completion_tokens=54,
                    ),
                    vllm_exchange(
                        "yo",
                        identifier="chatcmpl-b",
                        prompt_tokens=5,
                        completion_tokens=5,
                    ),
                    vllm_exchange("x " * 100, status=400),
                ]
            )
            + "\n",
        }
    )
    server = {
        "archive": {"location": "/images/vllm.sif", "checksum": "c"},
        "command": ["apptainer"],
        "chatTemplate": VLLM_TEMPLATE,
        "queries": {"models": {"data": [{"max_model_len": 64}]}},
        "loadedModel": {"path": "/models/m", "checksum": "m"},
        "usage": {
            "configured": assemble_record.ZERO_PARALLELISM,
            "sampled": assemble_record.ZERO_USAGE,
            "final": {"maxMemoryMebibytes": 1},
        },
    }
    builder = assemble_record.Builder(None, "r", "sanity", 1, "")
    exchanges = builder.exchanges([], [], server)
    assert [
        (e["sampling"], e["seed"], e["truncated"], e["serverVersion"])
        for e in exchanges
    ] == [
        (
            ["1.0", "0", "0.95", "0.0", "1.0", "0.0", "0.0"],
            None,
            True,
            "vllm-0.35.0-3d2eb8cc",
        ),
        (
            ["0.0", "0", "1.0", "0.0", "1.0", "0.0", "0.0"],
            3,
            False,
            "vllm-0.35.0-3d2eb8cc",
        ),
        ([], None, False, None),
    ]
    checked = builder.server(server, exchanges)
    assert (
        checked["contextLength"],
        checked["concurrentRequestCount"],
        checked["processedRequestCount"],
    ) == (64, 4, 2)
    assert checked["chatTemplateCheck"] == {
        "templateChecksum": assemble_record._sha(VLLM_TEMPLATE.encode()),
        "thinking": True,
        "responseCount": 2,
        "mismatchedPromptCount": 2,
    }
    # b は、サーバーのプロンプトに bos_token が無いので、一致しない（数えるのは検証の側）
    assert derived_values.chat_template_mismatches(server, exchanges) == 1


def test_the_remote_run_takes_the_tree_of_the_declared_commit(
    stored, tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    git = ["git", "-c", "user.name=test", "-c", "user.email=test@example.com"]
    subprocess.run(["git", "init", "--quiet"], check=True)
    Path("a.txt").write_text("a")
    subprocess.run(git + ["add", "."], check=True)
    subprocess.run(git + ["commit", "--quiet", "-m", "a"], check=True)
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()
    tree = subprocess.run(
        ["git", "rev-parse", "HEAD^{tree}"], check=True, capture_output=True, text=True
    ).stdout.strip()
    monkeypatch.setattr(assemble_record.declarations, "declared_commit", lambda: head)
    remote = {
        "sentCodeChecksum": tree,
        "initialWorkspaceFiles": ["x", "y"],
        "sentCodeFiles": ["y", "x"],
        "returnedChecksum": "r",
        "remoteChecksum": "r",
    }
    stored({"remote_run.json": json.dumps(remote)})
    builder = assemble_record.Builder(None, "r", "sanity", 1, "")
    assert builder.remote_run() == remote | {"declaredCodeChecksum": tree}
    stored({})
    assert assemble_record.Builder(None, "r", "sanity", 1, "").remote_run() is None


def test_the_declaration_checksum_is_the_same_for_a_file_with_crlf(
    monkeypatch, tmp_path
):
    file = tmp_path / "Declarations.lean"
    file.write_bytes(b"def a := 1\r\n")
    monkeypatch.setattr(
        assemble_record.declarations, "declaration_files", lambda: [file]
    )

    class Client:
        def get_repository_content(self, *_: object) -> bytes:
            return file.read_bytes()

    builder: Any = assemble_record.Builder.__new__(assemble_record.Builder)
    builder.repository, builder.client = "o/r", Client()
    builder.experiment_run = {"head_sha": "c"}
    assert builder.declaration_checksum(True) == builder.declaration_checksum(False)


def test_exchanges_go_to_the_calls_that_read_the_prompt_and_wrote_the_response():
    builder = assemble_record.Builder.__new__(assemble_record.Builder)

    def line(content):
        return json.dumps(
            {
                "request": {
                    "model": "m",
                    "messages": [{"role": "user", "content": "p"}],
                },
                "status": 200,
                "response": {
                    "model": "m",
                    "choices": [{"message": {"content": content}}],
                },
            }
        )

    builder.names = {"llm_exchanges.jsonl"}
    builder.read = lambda path: (
        "\n".join([line(""), line(""), line("b")]) + "\n"
    ).encode()

    def value(text):
        return {
            "location": "f",
            "checksum": hashlib.sha256(text.encode()).hexdigest(),
            "number": None,
            "fields": [],
        }

    # 2 つの関数が、同じプロンプトに空のレスポンスを受け取った。会話をつなぐ関数（b.prompt）も、後で同じプロンプトを読む
    calls = [
        {"function": "a.ask", "reads": [value("p")], "writes": [value("")]},
        {"function": "b.ask", "reads": [value("p")], "writes": [value("")]},
        {"function": "b.ask", "reads": [value("p")], "writes": [value("b")]},
        {
            "function": "b.prompt",
            "reads": [value("p"), value("b")],
            "writes": [value("q")],
        },
    ]
    assert [
        exchange["function"] for exchange in builder.exchanges(calls, [], None)
    ] == ["a.ask", "b.ask", "b.ask"]


def _row_hash(number: int) -> str:
    return f"{number:064x}"


def _training_record(epoch: list[int]) -> dict:
    """学習の呼び出しが 1 つ、データの鍵が 2 つ（行は 3 と 1、2）、エポックが 1 つの記録。"""
    return {
        "rows": [
            ["x", [_row_hash(3)]],
            ["y", [_row_hash(1), _row_hash(2)]],
            ["z", []],
        ],
        "trainingChecks": [
            {"data": ["y", "x"], "epochRows": [[_row_hash(n) for n in epoch]]}
        ],
    }


def test_record_files_for_lean_hold_the_rows_as_sorted_numbers(tmp_path):
    record = _training_record([2, 3, 1])
    record_files_for_lean.write(record, tmp_path)
    # 1 行 36 バイト（SHA-256 を数にしたもの、元の位置）。数の小さい順
    epoch = (tmp_path / "check0epoch0.bin").read_bytes()
    assert [
        (int.from_bytes(epoch[i : i + 32]), int.from_bytes(epoch[i + 32 : i + 36]))
        for i in range(0, len(epoch), 36)
    ] == [(1, 2), (2, 0), (3, 1)]
    # データの 2 つの鍵（y、x の順）の小分けは、合わせた並びの小分けにそろえる
    assert (tmp_path / "rows1.sizes").read_text() == "2\n"
    assert (tmp_path / "rows0.sizes").read_text() == "1\n"
    assert (tmp_path / "rows2.sizes").read_text() == ""
    written = json.loads((tmp_path / "record.json").read_text())
    assert written["rows"] == [["x", []], ["y", []], ["z", []]]
    assert written["trainingChecks"] == [{"data": ["y", "x"], "epochRows": [[]]}]


def test_epoch_rows_proof_is_made_only_when_the_rows_match():
    matching, given = prove_tree.epoch_rows_proof(_training_record([2, 3, 1]))
    assert given == ["ProveTree.OfRecord.epochRowsMatch_holds"]
    # データの鍵は y、x の順なので、記録の rows の 1 番目と 0 番目
    assert "#proveCombined Values.check0epoch0 Values.rows1 Values.rows0" in matching
    # 行が合わないときと、形が違うときは、定理にしない理由だけを置く
    for record in (
        _training_record([2, 3, 3]),
        _training_record([2, 3, 1])
        | {"trainingChecks": []}
        | {
            "trainingChecks": [
                {"data": ["y"], "epochRows": [[_row_hash(1), _row_hash(2)]]}
            ]
        },
    ):
        text, given = prove_tree.epoch_rows_proof(record)
        assert given == [] and text.startswith(
            "def ProveTree.LeftUnproved.MlReliabilityConditions.Trains.epochRowsMatch : String := "
        )
    assert prove_tree.epoch_rows_proof({"rows": [], "trainingChecks": []}) == ("", [])


def test_prove_tree_passes_the_record_files_and_reads_the_written_tree(
    monkeypatch, tmp_path
):
    commands = []

    def run_lean_file(project, path):
        text = Path(path).read_text(encoding="utf-8")
        commands.append(text)
        folder = Path(path).parent
        assert (folder / "record" / "record.json").exists()
        (folder / "judgement.json").write_text(
            json.dumps({"name": "T0", "verdict": "true", "children": []})
        )
        return subprocess.CompletedProcess([], 0, "", "")

    monkeypatch.setattr(prove_tree.lake, "build", lambda *args: None)
    monkeypatch.setattr(prove_tree.lake, "run_lean_file", run_lean_file)
    values = tmp_path / "values.json"
    values.write_text(json.dumps({"rows": [], "trainingChecks": []}))
    assert prove_tree.prove_tree("T0", "TargetClaims", values)["verdict"] == "true"
    assert commands[0].startswith("import ProveTree\nimport TargetClaims\n")
    assert "#recordTerm " in commands[0]
    assert commands[0].rstrip().endswith("[] T0 Values.record")


def test_prove_tree_without_record_assumes_the_record(monkeypatch):
    commands = []

    def run_lean_file(project, path):
        commands.append(Path(path).read_text(encoding="utf-8"))
        (Path(path).parent / "judgement.json").write_text(
            json.dumps({"name": "T0", "verdict": "unverified", "children": []})
        )
        return subprocess.CompletedProcess([], 0, "", "")

    monkeypatch.setattr(prove_tree.lake, "build", lambda *args: None)
    monkeypatch.setattr(prove_tree.lake, "run_lean_file", run_lean_file)
    judged = prove_tree.prove_tree_without_record("T0", "TargetClaims")
    assert judged["verdict"] == "unverified"
    assert "axiom Values.record : Record\n" in commands[0]
    assert "#recordTerm " not in commands[0]
    assert commands[0].rstrip().endswith("[] T0 Values.record")


def test_build_declarations_writes_the_tree_without_a_record(monkeypatch, tmp_path):
    tree = {"name": "T0", "verdict": "unverified", "children": []}
    monkeypatch.setattr(verify_entrypoint, "write_mechanism_files", lambda: None)
    monkeypatch.setattr(
        verify_entrypoint.prove_tree,
        "prove_tree_without_record",
        lambda root, module: tree | {"module": module},
    )
    monkeypatch.setattr(verify_entrypoint, "JUDGEMENT", tmp_path / "judgement.json")
    verify_entrypoint.build_declarations("T0")
    assert json.loads((tmp_path / "judgement.json").read_text()) == tree | {
        "module": "TargetClaims"
    }


def _model(address, sha256, training):
    return {
        "type": "Sequential",
        "address": address,
        "sha256": sha256,
        "training": training,
        "layers": [{"kind": "Linear", "size": [4, 3]}, {"kind": "ReLU", "size": []}],
    }


def test_models_give_their_structures_and_the_states_around_inference(monkeypatch):
    monkeypatch.setattr(
        derived_values.declarations,
        "declared_values",
        lambda *_: [{"function": "steps.predict"}],
    )
    inputs = _array("x", ["x1"])
    raw = [
        {
            "arguments": {"seed": {"type": "int", "value": 0}},
            "returned": _model(1, "m0", True),
        },
        {
            "arguments": {"model": _model(1, "m0", True), "inputs": inputs},
            "argumentsAfter": {"model": _model(1, "m1", True)},
            "returned": _model(1, "m1", True),
        },
        {
            "arguments": {"model": _model(1, "m1", True), "inputs": inputs},
            "argumentsAfter": {"model": _model(1, "m1", False)},
        },
        {"arguments": {"inputs": inputs}},
    ]
    calls = [
        {"function": name}
        for name in (
            "steps.initialize",
            "steps.train",
            "steps.predict",
            "steps.predict",
        )
    ]
    layers = [{"kind": "Linear", "size": [4, 3]}, {"kind": "ReLU", "size": []}]
    assert assemble_record.model_structures(raw) == [("m0", layers), ("m1", layers)]
    assert derived_values.model_states(calls, raw) == [
        {"function": "steps.predict", "before": "m1", "after": "m1", "mode": "eval"}
    ]


def test_a_prompt_template_is_recorded_by_its_checksum():
    template = "Fix {{X}}."
    value = lambda text: {"type": "str", "value": text}  # noqa: E731
    raw = [
        {
            "arguments": {
                "text": value(text),
                "template": value(template),
                "placeholder": value("{{X}}"),
            }
        }
        for text in ("a", "b")
    ]
    written = {"p1": "Fix a.", "p2": "Fix something else."}
    calls = [
        {"function": "steps.prompt", "arguments": [name], "writes": [{"location": p}]}
        for name, p in (("d1", "p1"), ("d2", "p2"))
    ]
    builder = type("Files", (), {"file_text": staticmethod(written.get)})
    assert derived_values.prompt_template_checks(builder, calls, raw) == [
        {
            "templateChecksum": hashlib.sha256(template.encode()).hexdigest(),
            "placeholder": "{{X}}",
            "pairs": [(["d1"], {"location": "p1"}), (["d2"], {"location": "p2"})],
            "mismatched": [(["d2"], {"location": "p2"})],
        }
    ]
