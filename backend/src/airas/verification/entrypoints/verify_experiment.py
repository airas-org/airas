"""検証の workflow（verify_experiment.yml）の工程の順。

準備（workflow）→ 記録の組み立て → Lean 以外の検証＋ビルド → Lean の検証（木を定理にする）→ アップロード（workflow）
Lean 以外の検証は、検証器を回して、Lean に渡す記録（Record）の、検証器の結果の欄（constants.CHECK_FIELDS）を作る。
記録の組み立てが集めた情報と、artifact と、宣言だけを読む。どの検証も、ほかの検証の結果を使わない。
検証できなかった欄は、その欄の行が成り立たない値にし、理由を verification/values_errors.json に残す。
"""

import functools
import json
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from airas.verification import declarations
from airas.verification._shared import declared_specification
from airas.verification._shared.step_time import report_time
from airas.verification.constants import (
    CHECK_FIELDS,
    DECLARED,
    JUDGEMENT,
    LIBRARY_NAMES_FILE,
    VALUES,
)
from airas.verification.declarations import write_mechanism_files
from airas.verification.entrypoints._github_client import github_client
from airas.verification.observation_and_record.record import assemble_record
from airas.verification.observation_and_record.record.assemble_record import Builder
from airas.verification.observation_and_record.record.derived_values import (
    chat_template_mismatches,
    extraction_checks,
    interaction_checks,
    model_states,
    prompt_template_checks,
    training_checks,
)
from airas.verification.verifiers.agent_log.agent_log import agent_log_record
from airas.verification.verifiers.formalization_faithfulness import (
    behavior,
    code_location,
    configuration,
    proof,
    types,
    value_range,
)
from airas.verification.verifiers.formalization_faithfulness.behavior import (
    behavior_record,
)
from airas.verification.verifiers.formalization_faithfulness.configuration import (
    configuration_record,
)
from airas.verification.verifiers.lean import code_specification, prove_tree
from airas.verification.verifiers.llm_as_a_judge.code import (
    accepted_judgement,
    code_llm_judgement,
    theorem_judgement,
)
from airas.verification.verifiers.llm_as_a_judge.literature import literature_judgements

# 検証を同時に回す数。LLM の判定を同時に投げる数でもある
CHECK_WORKERS = 8
# LLM as a judge の判定が取れなかった（呼び出しの失敗など）ときに、記録に入れる値。節は未検証になる
UNOBTAINED = {"verdict": "unobtained", "reason": "判定が取れなかった"}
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


def verify(
    mode: str,
    repository: str,
    run_id: str,
    root: str,
    judge_model: str,
    connecting_path: str,
) -> None:
    write_mechanism_files()
    started = time.monotonic()
    builder = assemble_record.Builder(
        github_client(), repository, mode, int(run_id), connecting_path
    )
    observations = builder.build()
    report_time("記録の組み立て", started)

    # Lean 以外の検証とビルドは、互いを使わないので同時に動かす。
    # 宣言は先にビルドしておき、同時に動く 2 つの lake が、同じものをビルドしないようにする（Lean 以外の検証も、宣言を Lean に問い合わせる）
    started = time.monotonic()
    prove_tree.lake_build("Declarations")
    with ThreadPoolExecutor(max_workers=1) as pool:
        built = pool.submit(prove_tree.lake_build, "TargetClaims", "ProveTree")
        record = merged(
            observations,
            verify_without_lean(builder, observations, judge_model),
        )
        built.result()
    assemble_record.write(record, builder.errors)
    report_time("Lean 以外の検証＋ビルド", started)

    started = time.monotonic()
    judged = prove_tree.prove_tree(root, "TargetClaims", VALUES)
    JUDGEMENT.write_text(
        json.dumps(judged, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    DECLARED.write_text(
        json.dumps(declarations.declared(), ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
    )
    report_time("Lean の検証", started)
    print(f"{root}: {judged['verdict']}")


def build_declarations(root: str) -> None:
    """宣言のビルドの workflow（build_declarations.yml）。宣言とターゲット主張をビルドし、検証の前の木を verification/judgement.json に書く。"""
    write_mechanism_files()
    judged = prove_tree.prove_tree_without_record(root, "TargetClaims")
    JUDGEMENT.write_text(
        json.dumps(judged, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )


def verify_without_lean(builder: Builder, record: dict, judge_model: str) -> dict:
    """Lean 以外の検証。検証器の結果（CHECK_FIELDS の欄と、chat template に合わないプロンプトの数 mismatchedPromptCount）。record は、記録の組み立ての結果。
    どの検証も、記録と artifact と宣言だけを読み、ほかの検証の結果を使わないので、CHECK_WORKERS 個ずつ同時に回す。秒数は、検証ごとにログに出す。"""
    started = time.monotonic()
    calls, raw = record["calls"], builder.raw_calls
    implementations = declared_specification.implementations()
    in_rust = [n for n, i in implementations.items() if i["file"].endswith(".rs")]
    names = [name for name in implementations if name not in in_rust]
    tasks: dict[str, Callable[[], object]] = {
        "mismatchedPromptCount": lambda: chat_template_mismatches(
            builder.inference_server, record["exchanges"]
        ),
        "promptTemplateChecks": lambda: prompt_template_checks(builder, calls, raw),
        "extractionChecks": lambda: extraction_checks(builder, calls, raw),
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
        "proofs": lambda: proof_checks(builder, in_rust, judge_model),
        **{
            f"codeChecks.{name}": functools.partial(
                code_check, builder, name, judge_model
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
    proofs, locked_crates = results.pop("proofs")
    return {
        key: value
        for key, value in results.items()
        if not key.startswith("codeChecks.")
    } | {
        "codeChecks": [results[f"codeChecks.{name}"] for name in names],
        "proofs": proofs,
        "lockedCrates": locked_crates,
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


def proof_checks(
    builder: Builder, names: list[str], judge_model: str
) -> tuple[list[dict], list[str]]:
    """Rust の実装 names の、証明の検査の結果と、Cargo.lock にある外部のクレート。定理の式は、証明ができている実装だけを LLM に判定させる。
    証明せずに受け入れた自作の関数は、証明があるかどうかによらず判定させる。"""
    if not names:
        return [], []
    checks, locked_crates = builder.attempt(
        "proofs",
        lambda: proof.proof_checks(builder.code_sources, names),
        ([proof.unchecked(name, "検査できなかった") for name in names], []),
    )

    def accepted_judged(check: dict, function: dict) -> dict:
        kept = {k: v for k, v in function.items() if k not in ("source", "code")}
        return kept | {
            "judgement": builder.attempt(
                f"{check['implementation']}.{function['name']}.judgement",
                lambda: accepted_judgement(
                    check,
                    function,
                    builder.code_sources[builder.connecting_path],
                    judge_model,
                ),
                UNOBTAINED,
            )
        }

    def judged(check: dict) -> dict:
        check = check | {
            "accepted": [accepted_judged(check, f) for f in check["accepted"]]
        }
        if check["unprovedReasons"]:
            return check
        name = check["implementation"]
        source = builder.code_sources[
            declared_specification.implementations()[name]["file"]
        ]
        return check | {
            "judgement": builder.attempt(
                f"{name}.judgement",
                lambda: theorem_judgement(source, check, judge_model),
                UNOBTAINED,
            )
        }

    with ThreadPoolExecutor(max_workers=CHECK_WORKERS) as pool:
        return list(pool.map(judged, checks)), locked_crates


def code_check(builder: Builder, name: str, judge_model: str) -> dict:
    """実装 name（Python）の検査。検査ごとの秒数をログに出す。"""
    sources = builder.code_sources
    specification = declared_specification.implementations()[name]["specification"]

    def timed(key: str, compute, fallback):
        started = time.monotonic()
        value = builder.attempt(f"{name}.{key}", compute, fallback)
        report_time(f"Lean 以外の検証 {name}.{key}", started)
        return value

    return {
        "implementation": name,
        "specification": specification,
        "specificationCheck": timed(
            "specificationCheck",
            lambda: code_specification.specification_check(
                builder.json(LIBRARY_NAMES_FILE), specification
            ),
            {
                "built": False,
                "declarationsOutsideLibrary": ["(検査できなかった)"],
                "namesMissingFromLibrary": [],
            },
        ),
        "codeLocationFound": timed(
            "codeLocationFound",
            lambda: code_location.code_location_check(sources, name),
            False,
        ),
        "typeCheck": timed(
            "typeCheck",
            lambda: types.type_check(sources, name),
            {"verdict": "error", "reason": "検査できなかった"},
        ),
        "rangeCheck": timed(
            "rangeCheck",
            lambda: value_range.range_check(sources, name),
            {"verdict": "error", "reason": "検査できなかった", "notChecked": []},
        ),
        "configurationCheck": timed(
            "configurationCheck",
            lambda: configuration_record(
                configuration.configuration_check(sources, name)
            ),
            {
                "missingFromCode": ["(検査できなかった)"],
                "outsideConfiguration": [],
                "forwardedToJudge": [],
            },
        ),
        "behaviorCheck": timed(
            "behaviorCheck",
            lambda: behavior_record(behavior.behavior_check(sources, name)),
            {"hiddenFailures": ["(検査できなかった)"], "undeclaredSideEffects": []},
        ),
        "judgement": timed(
            "judgement",
            # 構成の検査が失敗したら、空の一覧で判定させず、判定も取れないままにする
            lambda: code_llm_judgement(
                sources,
                name,
                builder.connecting_path,
                judge_model,
                configuration.configuration_check(sources, name)["forwardedToJudge"],
            ),
            UNOBTAINED,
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
        "viewedRowHashes": [],
        "searchResults": [],
        "retrievalsOutsideSearch": 0,
        "userUrls": [],
    }
    if builder.agent_log_branch is None:
        return unavailable  # ブランチを読めなかった理由は、記録の組み立てが errors に残している
    return builder.attempt(
        "agentLog",
        lambda: agent_log_record(builder.agent_log_branch, locations, builder.prepared),
        unavailable,
    )
