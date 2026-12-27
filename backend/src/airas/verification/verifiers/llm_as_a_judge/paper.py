"""論文の文ごとに、指す節の Lean の式と値が言うことだけを言っているかを、LLM as a judge に判定させる。

判定は pass、fail、inconclusive。決まった形で読めない文は、inconclusive にする。LLM は、airas の LiteLLMClient で呼ぶ。
"""

import asyncio
import json
import re

from airas.verification._shared.paper_markup import (
    DECLARED_VALUE,
    VALUE,
    recorded_text,
    value_text,
)
from airas.verification.constants import RELIABILITY_CONDITIONS

VERDICTS = ("pass", "fail", "inconclusive")
UNREADABLE = "LLM の返答を、決まった形で読めなかった"
ANSWER_ATTEMPTS = 3
CONDITION = re.compile(
    r"/-- ((?:(?!-/).)*?) -/\s*abbrev (\w+) \(record : Record\)", re.S
)
SENTENCE_INSTRUCTION = """You check the sentences of a research paper against the target claims they point to.
The target claims are written in Lean 4, with the declared values they use. The Lean source is shown without its comments: a node says only what its
Lean expression and the values say. Each sentence points to one node of the claim tree: a target claim (a definition named T…), or a condition
(a definition named c…, which applies one reliability-condition definition, named C_…, to this study's arguments). The node is named by its path from the root,
for example T0/T3/c8.
For each node you are given its verdict (true, false, or unverified). A sentence that points to a false node must state the negation.
The values embedded in a sentence come from the record the claims were judged on, or from the declarations (declared values: the values of the
definitions in Declarations.lean); each sentence lists them with their keys.
Decide for each sentence whether it says what its node says (with the values embedded), and nothing that the node does not say.
Answer with one JSON object and nothing else, with one entry per sentence number: {"1": {"verdict": "...", "reason": "..."}, ...}.
Each verdict is "pass", "fail", or "inconclusive". Leave the reason empty for pass."""


def _answer(model: str, instruction: str, question: str) -> str:
    """LLM の返答の本文。"""
    # litellm の読み込みに 20 秒ほどかかるので、LLM に聞くときだけ読み込む
    from airas.infra.litellm_client import LiteLLMClient

    # 推論が長い LLM は、本文が無い返答を返すことがある。判定が 1 つも無いままにせず、聞き直す
    for _ in range(ANSWER_ATTEMPTS):
        if answer := asyncio.run(
            LiteLLMClient().generate(
                question, model, {"timeout": 600}, system_message=instruction
            )
        ):
            return answer
    raise ValueError(f"LLM が、{ANSWER_ATTEMPTS} 回とも、本文の無い返答を返した")


def condition_definitions(names: set[str]) -> str:
    """ML研究の信頼性条件の定義の説明（定義の doc コメント）。"""
    text = (
        RELIABILITY_CONDITIONS / "MlReliabilityConditions" / "ProcessPredicates.lean"
    ).read_text(encoding="utf-8")
    return "\n".join(
        f"{name}: {' '.join(doc.split())}"
        for doc, name in CONDITION.findall(text)
        if name in names
    )


def sentence_judgements(
    model: str,
    pointed: list[tuple[str, str, bool]],
    verdicts: dict[str, str],
    definitions: set[str],
    values: dict,
    declared: dict,
    claims: str,
) -> list[dict]:
    """文ごとの、LLM の判定（文、判定、理由）。文の埋め込みは、値に置き換え、鍵と値の並びも添えて見せる。"""

    def shown(text: str) -> str:
        embedded = [
            f"{key} = {recorded_text(values, declared, digits, key)}"
            for digits, key in VALUE.findall(text)
        ]
        embedded += [
            f"{key} = {value_text(declared, key)} (declared)"
            for key in DECLARED_VALUE.findall(text)
        ]
        replaced = DECLARED_VALUE.sub(
            lambda match: value_text(declared, match[1]),
            VALUE.sub(
                lambda match: recorded_text(values, declared, match[1] or "", match[2]),
                text,
            ),
        )
        return replaced + (
            f" (embedded values: {', '.join(embedded)})" if embedded else ""
        )

    question = (
        f"Target claims and declarations (Lean 4):\n\n{claims}\n\nReliability-condition definitions applied by the conditions (C) in the tree:\n\n"
        f"{condition_definitions(definitions)}\n\nVerdicts of the nodes:\n\n"
        + "\n".join(f"{node}: {verdict}" for node, verdict in verdicts.items())
        + "\n\nSentences:\n\n"
        + "\n".join(
            f"{number}. [{node}] {shown(text)}"
            for number, (text, node, _) in enumerate(pointed, 1)
        )
    )
    answer = _answer(model, SENTENCE_INSTRUCTION, question)
    try:
        judgement = json.loads(re.search(r"\{.*\}", answer, re.S).group(0))
    except (AttributeError, ValueError):
        judgement = {}
    judgements = []
    for number, (text, _, _) in enumerate(pointed, 1):
        entry = judgement.get(str(number)) if isinstance(judgement, dict) else None
        verdict = entry.get("verdict") if isinstance(entry, dict) else None
        readable = verdict in VERDICTS
        judgements.append(
            {
                "sentence": text,
                "verdict": verdict if readable else "inconclusive",
                # 理由は、Lean の文字列としても渡す。制御文字は、空白にする
                "reason": re.sub(
                    r"[\x00-\x08\x0b-\x1f\x7f]", " ", str(entry.get("reason", ""))
                )
                if readable
                else UNREADABLE,
            }
        )
    return judgements
