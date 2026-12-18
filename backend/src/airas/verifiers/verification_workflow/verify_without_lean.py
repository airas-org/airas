"""Lean 以外の検証。検証器を回して、Lean に渡す記録（Record）の、検証器の結果の欄（constants.CHECK_FIELDS）を作る。

記録の組み立て（assemble_record.Builder.build）が集めた情報と、artifact と、宣言だけを読む。どの検証も、ほかの検証の結果を使わない。
- 相互作用の照合（interactionChecks）は、Declarations.lean の DeclaredInteraction の関数の呼び出しごと。環境は、environmentArgument の引数の値の SHA-256。
  入力は、inputsArgument の引数の値（行、または行の並び）の、（項目の名前、数）。
- 学習の照合（trainingChecks）は、Declarations.lean の DeclaredTraining の関数の呼び出しごと。データは、配列の引数の SHA-256。
  エポックごとの行は、その呼び出しの中の epochFunction の呼び出しごとの、配列の引数の行の SHA-256。
- 推論の前後のモデル（modelStates）は、Declarations.lean の DeclaredInference の関数の呼び出しごとの、引数のモデルの、
  入口と戻る時点の重みの SHA-256 と、戻る時点のモード（train か eval。読めなければ空）。引数にモデルが無い呼び出しは、数えない。
- プロンプトのひな形の照合は、引数 template と placeholder を受ける関数ごと。データの行のどれかの値を、印に入れたものと、書いたプロンプトを比べる。
- 取り出しの照合は、ファイルを書く関数ごと。書いたファイルのどの行も、その呼び出しに渡されたもの（読んだファイル、文字列の値）の中にあるか。
検証できなかった欄は、その欄の行が成り立たない値にし、理由を verification/values_errors.json に残す。
"""

import functools
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import jinja2

from airas.infra import local_git

from .. import declarations
from ..agent_log import agent_log
from ..constants import AGENT_LOG_BRANCH, CHECK_FIELDS
from ..formalization_faithfulness import (
    behavior,
    code_location,
    configuration,
    types,
    value_range,
)
from ..lean import specification
from ..llm_as_a_judge import llm_judge
from ..shared import github
from ..shared.timing import report_time
from .assemble_record import (
    Builder,
    _arrays,
    _chat_template_environment,
    _numbers,
    _readable,
    _server_config,
    _text_values,
    observed_value,
)

# 検証を同時に回す数。LLM の判定を同時に投げる数でもある
CHECK_WORKERS = 8

EMPTY_PAPER_CHECK = {
    "source": "",
    "buildCommit": "",
    "sourceMatchesBuildCommit": False,
    "judgedCommit": "",
    "sentences": [],
    "unpointedSentences": [],
    "embeddedValueChecksums": [],
    "judgedValueChecksums": [],
    "unboundDeclaredValues": [],
    "writtenNumbers": [],
    "falseNodes": [],
    "negatedSentences": [],
    "mainRewriteCount": 0,
}


def verify_without_lean(
    builder: Builder, record: dict, judge_model: str, connecting_path: str
) -> dict:
    """Lean 以外の検証。検証器の結果（CHECK_FIELDS の欄と、chat template に合わないプロンプトの数 mismatchedPromptCount）。record は、記録の組み立ての結果。
    どの検証も、記録と artifact と宣言だけを読み、ほかの検証の結果を使わないので、CHECK_WORKERS 個ずつ同時に回す。秒数は、検証ごとにログに出す。"""
    started = time.monotonic()
    calls, raw = record["calls"], builder.raw_calls
    names = declarations.specification_names()
    tasks: dict[str, Callable[[], object]] = {
        "mismatchedPromptCount": lambda: chat_template_mismatches(
            builder.inference_server, record["exchanges"]
        ),
        "promptTemplateChecks": lambda: prompt_template_checks(builder, calls, raw),
        "extractionChecks": lambda: extraction_checks(builder, calls, raw),
        "runValueChecks": lambda: run_value_checks(
            calls, builder.metrics, builder.mode
        ),
        # 学習とやり取りと推論は、どれも宣言を同じファイル（DeclaredValues.lean）で問い合わせるので、続けて回す
        "trainingAndInteractionChecks": lambda: (
            training_checks(calls, raw),
            interaction_checks(calls, raw),
            model_states(calls, raw),
        ),
        "agentLog": lambda: agent_log_check(builder),
        "literatureJudgements": lambda: builder.attempt(
            "literatureJudgements",
            lambda: literature_judgements(
                record["literatureEntries"], builder.literature_meanings, judge_model
            ),
            [],
        ),
        **{
            f"codeChecks.{name}": functools.partial(
                code_check, builder, name, judge_model, connecting_path
            )
            for name in names
        },
    }

    def run(name: str):
        task_started = time.monotonic()
        value = tasks[name]()
        report_time(f"Lean 以外の検証 {name}", task_started)
        return value

    with ThreadPoolExecutor(max_workers=CHECK_WORKERS) as pool:
        results = dict(zip(tasks, pool.map(run, tasks), strict=False))
    report_time("Lean 以外の検証", started)
    training, interaction, states = results.pop("trainingAndInteractionChecks")
    return {
        key: value
        for key, value in results.items()
        if not key.startswith("codeChecks.")
    } | {
        "codeChecks": [results[f"codeChecks.{name}"] for name in names],
        "trainingChecks": training,
        "interactionChecks": interaction,
        "modelStates": states,
        "selectiveChecks": [],
        "paperCheck": EMPTY_PAPER_CHECK,
        "paperJudgements": [],
        "literatureComparisons": [],
    }


def merged(record: dict, checks: dict) -> dict:
    """記録の組み立ての結果に、検証器の結果をはめた、記録の全体（values.json の形）。"""
    server = record["server"]
    return (
        record
        | {key: checks[key] for key in CHECK_FIELDS}
        | {
            "server": server
            | {
                "chatTemplateCheck": server["chatTemplateCheck"]
                | {"mismatchedPromptCount": checks["mismatchedPromptCount"]}
            }
        }
    )


def literature_judgements(
    entries: list[dict], meanings: list[list[str]], judge_model: str
) -> list[dict]:
    """宣言した記載ごとに、宣言した場所の文が、宣言した意味を支えるかを、LLM as a judge に判定させる。"""
    return [
        {
            "location": entry["location"],
            "aspect": "meaning",
            "verdict": llm_judge.meaning_judgement(
                judge_model, entry["content"], meaning
            )["verdict"],
        }
        for entry, meaning in zip(entries, meanings, strict=False)
    ]


def chat_template_mismatches(server: dict | None, exchanges: list[dict]) -> int:
    """成功したやりとりのうち、chat template をメッセージに当てたものが、推論サーバーが受け取ったプロンプトと違うものの数。"""
    if server is None:
        return 0
    config = _server_config()
    template = server.get(
        "chatTemplate", server["queries"].get("props", {}).get("chat_template", "")
    )
    compiled = _chat_template_environment().from_string(template)
    mismatched = 0
    for exchange in exchanges:
        if exchange["status"] != 200:
            continue
        try:
            rendered = compiled.render(
                messages=exchange["_messages"],
                add_generation_prompt=True,
                **config.get("template_variables", {}),
            )
        except jinja2.TemplateError:
            rendered = None
        mismatched += rendered != exchange["_verbosePrompt"]
    return mismatched


def code_check(
    builder: Builder, name: str, judge_model: str, connecting_path: str
) -> dict:
    """仕様 name の検査。検査ごとの秒数をログに出す。"""
    repository, mode = builder.repository, builder.mode

    def timed(key: str, compute, fallback):
        started = time.monotonic()
        value = builder.attempt(f"{name}.{key}", compute, fallback)
        report_time(f"Lean 以外の検証 {name}.{key}", started)
        return value

    return {
        "specification": name,
        "specificationCheck": timed(
            "specificationCheck",
            lambda: specification.specification_check(repository, mode, "", name),
            {
                "built": False,
                "declarationsOutsideLibrary": ["(検査できなかった)"],
                "namesMissingFromLibrary": [],
            },
        ),
        "codeLocationFound": timed(
            "codeLocationFound",
            lambda: code_location.code_location_check(repository, mode, "", name),
            False,
        ),
        "typeCheck": timed(
            "typeCheck",
            lambda: types.type_check(repository, mode, "", name),
            {"verdict": "error", "reason": "検査できなかった"},
        ),
        "rangeCheck": timed(
            "rangeCheck",
            lambda: value_range.range_check(repository, mode, "", name),
            {"verdict": "error", "reason": "検査できなかった", "notChecked": []},
        ),
        "configurationCheck": timed(
            "configurationCheck",
            lambda: configuration_record(
                configuration.configuration_check(repository, mode, "", name)
            ),
            {
                "missingFromCode": ["(検査できなかった)"],
                "outsideConfiguration": [],
                "forwardedToJudge": [],
            },
        ),
        "behaviorCheck": timed(
            "behaviorCheck",
            lambda: behavior_record(
                behavior.behavior_check(repository, mode, "", name)
            ),
            {"hiddenFailures": ["(検査できなかった)"], "undeclaredSideEffects": []},
        ),
        "judgement": timed(
            "judgement",
            # 構成の検査が失敗したら、空の一覧で判定させず、判定も取れないままにする
            lambda: llm_judge.code_llm_judgement(
                repository,
                mode,
                "",
                name,
                connecting_path,
                judge_model,
                configuration.configuration_check(repository, mode, "", name)[
                    "forwardedToJudge"
                ],
            ),
            {"verdict": "inconclusive", "reason": "判定が取れなかった"},
        ),
    }


def interaction_checks(calls: list[dict], raw: list[dict]) -> list[dict]:
    checks = []
    for declared in declarations.declared_values(
        "DeclaredInteraction",
        {
            "function": "function.name",
            "environment": "environmentArgument",
            "inputs": "inputsArgument",
        },
    ):
        for call, original in zip(calls, raw, strict=False):
            if call["function"] != declared["function"]:
                continue
            arguments = original.get("arguments") or {}
            environment = arguments.get(declared["environment"])
            if environment is None or not _readable(environment):
                raise ValueError(
                    f"{declared['function']} の環境の値（引数 {declared['environment']}）が読めない"
                )
            checks.append(
                {
                    "function": declared["function"],
                    "environment": observed_value(environment)["checksum"],
                    "inputs": _numbers(arguments.get(declared["inputs"])),
                }
            )
    return checks


def model_states(calls: list[dict], raw: list[dict]) -> list[dict]:
    states = []
    for declared in declarations.declared_values(
        "DeclaredInference", {"function": "function.name"}
    ):
        for call, original in zip(calls, raw, strict=False):
            if call["function"] != declared["function"]:
                continue
            after = original.get("argumentsAfter") or {}
            states += [
                {
                    "function": declared["function"],
                    "before": value.get("sha256", ""),
                    "after": after.get(name, {}).get("sha256", ""),
                    "mode": {True: "train", False: "eval"}.get(
                        after.get(name, {}).get("training"), ""
                    ),
                }
                for name, value in (original.get("arguments") or {}).items()
                if value and "layers" in value
            ]
    return states


def training_checks(calls: list[dict], raw: list[dict]) -> list[dict]:
    checks = []
    for declared in declarations.declared_values(
        "DeclaredTraining", {"function": "function.name", "epoch": "epochFunction"}
    ):
        epochs: dict[int, list[list[str]]] = {}
        for index, call in enumerate(calls):
            if call["function"] != declared["epoch"]:
                continue
            # 外側をたどり、いちばん近い学習の関数の呼び出しに付ける
            outer = raw[index].get("parent")
            while (
                outer is not None and calls[outer]["function"] != declared["function"]
            ):
                outer = raw[outer].get("parent")
            if outer is not None:
                epochs.setdefault(outer, []).append(
                    [
                        row
                        for value in _arrays(raw[index].get("arguments") or {})
                        for row in value["rows"]
                    ]
                )
        checks += [
            {
                "function": declared["function"],
                "data": [
                    value["sha256"]
                    for value in _arrays(raw[index].get("arguments") or {})
                ],
                "epochRows": epochs.get(index, []),
            }
            for index, call in enumerate(calls)
            if call["function"] == declared["function"]
        ]
    return checks


def prompt_template_checks(
    builder: Builder, calls: list[dict], raw: list[dict]
) -> list[dict]:
    checks: dict[str, dict] = {}
    for call, original in zip(calls, raw, strict=False):
        arguments = original.get("arguments") or {}
        if not ({"template", "placeholder"} <= arguments.keys()):
            continue
        template, placeholder = (
            arguments["template"].get("value"),
            arguments["placeholder"].get("value"),
        )
        check = checks.setdefault(
            call["function"],
            {
                "template": template,
                "placeholder": placeholder,
                "pairs": [],
                "mismatched": [],
            },
        )
        texts = [
            text
            for key, value in arguments.items()
            if key not in ("template", "placeholder")
            for text in _text_values(value)
        ]
        for data, prompt in zip(call["arguments"], call["writes"], strict=False):
            check["pairs"].append(([data], prompt))
            written = builder.file_text(prompt["location"])
            if written is None or not any(
                written == template.replace(placeholder, text) for text in texts
            ):
                check["mismatched"].append(([data], prompt))
    return list(checks.values())


def extraction_checks(
    builder: Builder, calls: list[dict], raw: list[dict]
) -> list[dict]:
    checks: dict[str, dict] = {}
    for call, original in zip(calls, raw, strict=False):
        if not call["writes"]:
            continue
        check = checks.setdefault(
            call["function"],
            {"function": call["function"], "outputs": [], "fromInputs": []},
        )
        given = [
            text
            for value in (original.get("arguments") or {}).values()
            for text in _text_values(value)
        ]
        given += [
            text
            for value in call["reads"]
            if (text := builder.file_text(value["location"])) is not None
        ]
        for output in call["writes"]:
            check["outputs"].append(output)
            text = builder.file_text(output["location"])
            if text and all(
                any(line.strip() in source for source in given)
                for line in text.splitlines()
                if line.strip()
            ):
                check["fromInputs"].append(output)
    return list(checks.values())


def run_value_checks(
    calls: list[dict], metrics: dict, mode: str
) -> list[tuple[str, int]]:
    """集計の関数ごとに、本番の run の評価指標の値が、そのまま渡された run の数。値の並びが、出力の、ある評価指標の並びと同じなら、その run を数える。"""
    lists = [
        value
        for value in metrics.values()
        if isinstance(value, list) and value and not isinstance(value[0], bool)
    ]
    result: list[tuple[str, int]] = []
    for call in calls:
        numbers = [value["number"] for value in call["arguments"]]
        if (
            numbers
            and all(number is not None for number in numbers)
            and any(numbers == list(values) for values in lists)
        ):
            result.append((call["function"], 1 if mode == "full" else 0))
    return result


def agent_log_record(
    repository: str, mode: str, locations: list[str], prepared: list[dict]
) -> dict:
    """agent のログの照合の結果（Lean の AgentLogCheck の形）。locations は場所のブラックリスト、prepared はデータの用意の記録（中身のブラックリスト）。"""
    branch = AGENT_LOG_BRANCH
    local_git.fetch_branch(Path("."), branch)
    logs, pushed, starts = agent_log.read_branch(Path("."), f"origin/{branch}")
    activities = github.branch_activities(repository, branch)
    rows = {row for entry in prepared for row in entry.get("testRowSha256s", [])}
    lines = {line for entry in prepared for line in entry.get("testLineSha256s", [])}
    counted = agent_log.check(logs, pushed, starts, locations, rows, lines)
    calls = [
        call for log_lines in logs.values() for call in agent_log.tool_calls(log_lines)
    ]
    return {
        "toolCallCount": counted["toolCallCount"],
        "unanchoredToolCallCount": counted["unanchoredToolCallCount"],
        "mismatchedAnchorCount": counted["mismatchedAnchorCount"],
        "rewriteCount": agent_log.rewrite_count(activities),
        "pushCountAfterRunStart": agent_log.push_count_after(
            activities, github._evidence_run(repository, mode)["created_at"]
        ),
        "checkedLocations": locations,
        "checkedRowHashes": sorted(rows | lines),
        "locationHits": sorted(
            {hit["location"] for hit in agent_log.location_hits(calls, locations)}
        ),
        # 中身の行が戻り値に現れたら、どの場所のものかは分けられないので、ブラックリストの場所をすべて挙げる
        "contentHits": locations if agent_log.content_hits(calls, rows, lines) else [],
        "searchResults": agent_log.search_results(calls),
        "retrievalsOutsideSearch": agent_log.retrievals_outside_search(calls),
        "userUrls": agent_log.user_arxiv_ids(
            [line for log_lines in logs.values() for line in log_lines]
        ),
    }


def agent_log_check(builder: Builder) -> dict:
    locations = [entry["location"] for entry in builder.prepared]
    unavailable = {
        "toolCallCount": 0,
        "unanchoredToolCallCount": 1,
        "mismatchedAnchorCount": 0,
        "rewriteCount": 0,
        "pushCountAfterRunStart": 0,
        "checkedLocations": [],
        "checkedRowHashes": [],
        "locationHits": [],
        "contentHits": [],
        "searchResults": [],
        "retrievalsOutsideSearch": 0,
        "userUrls": [],
    }
    return builder.attempt(
        "agentLog",
        lambda: agent_log_record(
            builder.repository, builder.mode, locations, builder.prepared
        ),
        unavailable,
    )


# 構成の検証の違反の頭。逆向き（構成に無いものを使う）と、前提（動的な読み書き）は outsideConfiguration、ほかは missingFromCode
OUTSIDE_CONFIGURATION = ("逆向き", "ライブラリ", "前提")
# 振る舞いの検証の違反の頭。副作用は undeclaredSideEffects、ほかは hiddenFailures。前提（動的な読み書き）は、どちらにも入れる
SIDE_EFFECTS = ("グローバル変数", "環境変数")
PREMISE = "前提"


def configuration_record(check: dict) -> dict:
    """構成の検証の結果を、Lean の ConfigurationCheck の形にする。"""
    outside = [
        item for item in check["violations"] if item.startswith(OUTSIDE_CONFIGURATION)
    ]
    return {
        "missingFromCode": [
            item for item in check["violations"] if item not in outside
        ],
        "outsideConfiguration": outside,
        "forwardedToJudge": check["forwardedToJudge"],
    }


def behavior_record(check: dict) -> dict:
    """振る舞いの検証の結果を、Lean の BehaviorCheck の形にする。"""
    violations = check["violations"]
    return {
        "hiddenFailures": [
            item for item in violations if not item.startswith(SIDE_EFFECTS)
        ],
        "undeclaredSideEffects": [
            item for item in violations if item.startswith(SIDE_EFFECTS + (PREMISE,))
        ],
    }
