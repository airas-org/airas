"""引用した記載ごとに、宣言した場所の文が、宣言した意味を支えるかを、LLM as a judge に判定させる。

判定は pass、fail、inconclusive。決まった形で読めない返答は、inconclusive にする。LLM は、airas の LiteLLMClient で呼ぶ。
"""

import asyncio
import json
import re

VERDICTS = ("pass", "fail", "inconclusive")
ANSWER_ATTEMPTS = 3
MEANING_INSTRUCTION = """You check a citation. You are given a passage quoted from a paper (its LaTeX source) and the meaning that the citing study
states for the passage, as a list of items. Decide whether the passage supports every item.
Answer with one JSON object and nothing else: {"meaning": {"verdict": "...", "reason": "..."}}.
- pass: the passage supports every item. Leave the reason empty.
- fail: the passage contradicts an item, or does not support it. The reason names each such item in one short sentence.
- inconclusive: the passage alone is not enough to decide. The reason says what is missing."""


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


def meaning_verdict(model: str, content: str, meaning: list[str]) -> str:
    """読んだ文が、宣言した意味を支えるかの、LLM の判定。"""
    question = f"Passage:\n\n{content}\n\nStated meaning:\n\n" + "\n".join(
        f"- {item}" for item in meaning
    )
    answer = _answer(model, MEANING_INSTRUCTION, question)
    try:
        verdict = json.loads(re.search(r"\{.*\}", answer, re.S).group(0))["meaning"][
            "verdict"
        ]
    except (AttributeError, ValueError, KeyError, TypeError):
        verdict = None
    return verdict if verdict in VERDICTS else "inconclusive"


def literature_judgements(
    entries: list[dict], meanings: list[list[str] | None], judge_model: str
) -> list[dict]:
    """宣言した記載ごとに、宣言した場所の文が、宣言した意味を支えるかを、LLM as a judge に判定させる。意味が None の記載（コード）は、判定しない。"""
    return [
        {
            "location": entry["location"],
            "aspect": "meaning",
            "verdict": meaning_verdict(judge_model, entry["content"], meaning),
        }
        for entry, meaning in zip(entries, meanings, strict=False)
        if meaning is not None
    ]
