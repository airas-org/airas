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
from airas.verification.entrypoints import verify as verify_entrypoint
from airas.verification.observation_and_record.record import (
    assemble_lean_files,
    assemble_record,
    derived_values,
)
from airas.verification.observation_and_record.targets import literature
from airas.verification.verifiers.formalization_faithfulness import (
    behavior,
    configuration,
)
from airas.verification.verifiers.lean import judge


def test_lean_literal_writes_nested_types():
    assert (
        assemble_lean_files.lean_literal("List (String × List String)", [("a", ["b"])])
        == '[("a", ["b"])]'
    )
    assert (
        assemble_lean_files.lean_literal("Option ℚ", Fraction(-3, 10))
        == "(some (-3 / 10 : ℚ))"
    )
    assert assemble_lean_files.lean_literal("Option String", None) == "none"
    assert (
        assemble_lean_files.lean_literal(
            "ObservedValue",
            {"location": "m", "checksum": "c", "number": None, "fields": []},
        )
        == '{ location := "m", checksum := (some "c"), number := none, fields := [] }'
    )


def test_lean_literal_splits_long_lists():
    written = assemble_lean_files.lean_literal(
        "List ℕ", list(range(assemble_lean_files.LIST_CHUNK + 1))
    )
    assert written.startswith("List.flatten [[0, ") and written.endswith(
        f"], [{assemble_lean_files.LIST_CHUNK}]]"
    )


def test_lean_literal_moves_chunks_of_long_lists_to_parts():
    parts: list[str] = []
    written = assemble_lean_files.lean_literal(
        "List (List ℕ)", [list(range(assemble_lean_files.LIST_CHUNK + 1))], parts
    )
    assert written == "[List.flatten [part0, part1]]"
    assert parts == [
        f"def part0 : List (ℕ) := [{', '.join(map(str, range(assemble_lean_files.LIST_CHUNK)))}]",
        f"def part1 : List (ℕ) := [{assemble_lean_files.LIST_CHUNK}]",
    ]


def test_lean_literal_defines_each_shared_value_once():
    parts: list[str] = []
    shared: dict[str, str] = {}
    value: dict[str, Any] = {
        "location": "m",
        "checksum": "c",
        "number": None,
        "fields": [],
    }
    other = value | {"checksum": "d"}
    assert (
        assemble_lean_files.lean_literal(
            "List ObservedValue", [value, other, value], parts, shared
        )
        == "[observed0, observed1, observed0]"
    )
    assert parts == [
        'def observed0 : ObservedValue := { location := "m", checksum := (some "c"), number := none, fields := [] }',
        'def observed1 : ObservedValue := { location := "m", checksum := (some "d"), number := none, fields := [] }',
    ]


def test_the_record_is_split_into_observations_and_checks(monkeypatch):
    monkeypatch.setitem(
        assemble_lean_files.STRUCTURES,
        "Record",
        [("modelDownloads", "List ObservedValue"), ("agentLog", "List ObservedValue")],
    )
    monkeypatch.setattr(assemble_lean_files, "CHECK_FIELDS", ("agentLog",))
    value: dict[str, Any] = {
        "location": "m",
        "checksum": "c",
        "number": None,
        "fields": [],
    }
    record_values = {
        "modelDownloads": [value],
        "agentLog": [value, value | {"checksum": "d"}],
        "server": {"chatTemplateCheck": {"mismatchedPromptCount": 3}},
    }
    shared: dict[str, str] = {}
    observations = assemble_lean_files.observations_lean(record_values, shared)
    assert (
        "def modelDownloads : List ObservedValue := [observed0]" in observations
        and "agentLog" not in observations
    )
    checked = assemble_lean_files.checks_lean(
        record_values,
        {literal: f"Observations.{name}" for literal, name in shared.items()},
    )
    assert (
        "def agentLog : List ObservedValue := [Observations.observed0, observed1]"
        in checked
    )
    assert (
        "def mismatchedPromptCount : ℕ := 3" in checked
        and "import Observations" in checked
    )
    assembled = assemble_lean_files.values_lean()
    assert (
        "modelDownloads := Observations.modelDownloads" in assembled
        and "agentLog := Checks.agentLog" in assembled
    )
    assert "mismatchedPromptCount := Checks.mismatchedPromptCount" in assembled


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
    names = [name for name, _ in assemble_lean_files.STRUCTURES["Record"]]
    assert set(constants.CHECK_FIELDS) <= set(names)
    assert "server" not in constants.CHECK_FIELDS


def test_lean_string_escapes():
    assert assemble_lean_files.lean_string('a"b\\c\nd\x01') == '"a\\"b\\\\c\\nd\\x01"'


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
            literature.archive_files(buffer.getvalue()), path, first, last
        )
        == "We measure the error of each model."
    )
    assert literature.archive_files(gzip.compress(b"x\n")) == {"main.tex": b"x\n"}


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


def test_generators_carry_the_seed_they_were_made_with():
    generator = {"type": "numpy.random._generator.Generator", "address": 40}
    raw = [
        {
            "file": "src/steps.py",
            "function": "make_generator",
            "process": 1,
            "arguments": {"seed": {"type": "int", "value": 0}},
            "returned": generator,
        },
        {
            "file": "src/steps.py",
            "function": "resample",
            "process": 1,
            "arguments": {"generator": generator},
            "returned": {"type": "NoneType", "value": None},
        },
        {
            "file": "src/steps.py",
            "function": "other",
            "process": 1,
            "arguments": {"generator": {"type": "dict", "address": 40}},
        },
        {"file": "src/steps.py", "function": "unread", "process": 1, "arguments": None},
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
    builder = assemble_record.Builder(None, "r", "sanity", "")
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
    builder = assemble_record.Builder(None, "r", "sanity", "")
    assert builder.remote_run() == remote | {"declaredCodeChecksum": tree}
    stored({})
    assert assemble_record.Builder(None, "r", "sanity", "").remote_run() is None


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


def judged_node(name, kind, verdict, children=()):
    return {
        "name": name,
        "kind": kind,
        "verdict": verdict,
        "reason": "",
        "definition": "",
        "counterexamples": [],
        "children": list(children),
    }


def test_each_claim_is_judged_once_and_put_into_every_place_of_the_tree(monkeypatch):
    tree = judged_node(
        "T0",
        "T",
        "true",
        [
            judged_node(
                "T1",
                "T",
                "true",
                [judged_node("C1", "C", "pending"), judged_node("C2", "C", "pending")],
            ),
            judged_node(
                "T2",
                "T",
                "true",
                [
                    judged_node("C2", "C", "pending"),
                    judged_node("x < y", "math", "true"),
                ],
            ),
        ],
    )
    claims = {
        "C1": judged_node("C1", "C", "true", [judged_node("R1", "R", "true")]),
        "C2": judged_node("C2", "C", "false", [judged_node("R2", "R", "false")]),
    }
    commands = []

    def lean_judge(lean, path, command, module):
        commands.append(command)
        return tree if command.startswith("#judgeTree") else claims[command.split()[1]]

    monkeypatch.setattr(judge.lake, "build", lambda *args: None)
    monkeypatch.setattr(judge, "_lean_judge", lean_judge)
    judged = judge.verify_with_lean("T0")
    assert sorted(commands) == [
        "#judge C1 Values.record",
        "#judge C2 Values.record",
        "#judgeTree T0 Values.record",
    ]
    assert [judged["verdict"], *(child["verdict"] for child in judged["children"])] == [
        "false",
        "false",
        "false",
    ]
    first, second = (
        judged["children"][0]["children"][1],
        judged["children"][1]["children"][0],
    )
    assert (
        first["children"] == second["children"] == claims["C2"]["children"]
        and "seconds" in second
    )
    assert judged["children"][1]["children"][1] == judged_node("x < y", "math", "true")


def test_a_node_with_an_undetermined_child_and_no_false_child_is_undetermined():
    tree = judged_node(
        "T0",
        "T",
        "true",
        [judged_node("C1", "C", "pending"), judged_node("C2", "C", "pending")],
    )
    claims = {
        "C1": judged_node("C1", "C", "true"),
        "C2": judged_node("C2", "C", "undetermined"),
    }
    assert judge._filled(tree, claims)["verdict"] == "undetermined"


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


def test_judge_workers_fits_memory():
    # 本番の MNIST の記録: 1 本 18 GiB、120 GiB で 30 コア → 5 本。32 GiB なら 1 本。小さい記録はコアの数まで
    gib = 1 << 30
    assert judge.judge_workers(18 * gib, 118 * gib, 30) == 5
    assert judge.judge_workers(18 * gib, 30 * gib, 8) == 1
    assert judge.judge_workers(gib // 2, 30 * gib, 8) == 8
