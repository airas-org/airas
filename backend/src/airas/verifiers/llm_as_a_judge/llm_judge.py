"""LLM as a judge。機械的検証が見ていない所を、LLM に、観点ごとに判定させる。実験コード（仕様 S と照らす）。

実験コード: 機械的検証（型、値の範囲、構成、振る舞い）が見ていない所を見る。

観点は 5 つ。構成の検証が回したもの、データ固有の分岐、データリーク、評価結果による選択、その他。
判定は、観点ごとに pass（仕様 S に反していない）、fail（反している）、inconclusive（決められない）。pass 以外は、理由が付く。
全体の判定は、1 つでも fail なら fail。そうでなく、1 つでも inconclusive なら inconclusive。それ以外は pass。
LLM に見せるのは、仕様 S、宣言した呼び出し、工程の関数とそこから使う自前の関数、工程をつなぐ部分のファイル、構成の検証が回した項目。
判定は、機械的検証とは別の枠で残す。宣言した引数が、実際に渡されたかは、ここでは見ない（宣言と、観測した呼び出しを比べる行が、別にある）。
LLM は、airas の LiteLLMClient で呼ぶ。名前は、その書き方に従う（RIKYU は「rikyu/<名前>」、鍵は RIKYU_API_KEY）。
"""

import ast
import asyncio
import hashlib
import json
import re

from .. import declarations
from ..constants import RELIABILITY_CONDITIONS
from ..shared import code_reading, declared_specification, github

VIEWPOINTS = (
    "forwarded",
    "data_specific_branch",
    "data_leak",
    "selection_by_evaluation",
    "other",
)
INSTRUCTION = """You are reviewing experiment code against its formal specification. Mechanical checks have already run. You judge only what they cannot decide.

The specification is written in Lean 4. It has a configuration (library parts and setting values), an input, an output, ranges, and a behavior.
Declarations under `Library.` are parts of third-party libraries, named by their name in the library. Trust them; do not check their internals.
The declared call is also written in Lean 4. It gives the function the experiment calls and the arguments it passes (setting values).
Do not question whether the experiment really passes those arguments: that is verified separately.

You are given the step function with the functions of the experiment that it uses, and the file that connects the steps (it calls the steps in order).

Already verified mechanically (do not judge these):
- the types and the value ranges of the inputs and the output of the step function;
- that every library part and setting value of the configuration appears in the step function, and that the step function calls nothing
  outside the configuration, except the items listed under "Forwarded items";
- that a failure is raised, or returned as a value in the output;
- that the step function does not rewrite global variables or environment variables.

Judge these five viewpoints separately.
1. forwarded: each item under "Forwarded items" is something the mechanical check could not decide (a call whose target is not known before
   running, a library part matched only by its method name, a number or a library constant that is not in the configuration, an order of
   layers that is not known before running). Does any item contradict the specification? If there are no items, answer pass.
2. data_specific_branch: does the code treat particular data (a particular problem, instance, file, or index) differently, in a way the
   specification does not state? A branch on a mode or on a declared setting value is not this.
3. data_leak: does test data, or the correct answers, reach training, preprocessing, tuning, or the input given to a model, in a way the
   specification does not state?
4. selection_by_evaluation: does the code choose what to report (a seed, a run, a model, a subset of the data) by looking at evaluation
   results, in a way the specification does not state?
5. other: is there anything else in the code that contradicts the specification, and that is covered neither by the mechanical checks
   nor by the viewpoints above?

Answer with one JSON object and nothing else. It has one entry for each viewpoint:
{"forwarded": {"verdict": "...", "reason": "..."}, "data_specific_branch": {...}, "data_leak": {...}, "selection_by_evaluation": {...}, "other": {...}}
Each verdict is "pass", "fail", or "inconclusive".
- pass: nothing on this viewpoint contradicts the specification. Leave the reason empty.
- fail: something contradicts the specification. The reason states each point in one short sentence.
- inconclusive: what is shown is not enough to decide, for example the code relies on a function that is not shown. The reason says what is missing."""
VERDICTS = ("pass", "fail", "inconclusive")
UNREADABLE = "LLM の返答を、決まった形で読めなかった"
ANSWER_ATTEMPTS = 3


def step_source(source: str, path: str, function_name: str) -> str:
    """工程の関数のファイルのうち、工程の関数から使わない自前の関数とクラスを除いた部分（import と、一番上の段の定数は残す）。"""
    code = code_reading.read_code(source, path, function_name)
    if code is None:
        raise ValueError(f"ソースに、{function_name} が無い")
    used = {code["definitions"][owner.split(".")[0]] for owner in code["scopes"]}
    return "\n\n".join(
        ast.get_source_segment(source, node)
        for node in code["tree"].body
        if node in used or node not in code["definitions"].values()
    )


def read_answer(answer: str, names: tuple[str, ...] = VIEWPOINTS) -> dict:
    """LLM の返答から、観点ごとの判定と理由、全体の判定を読む。決まった形で読めない観点は、inconclusive にする。"""
    try:
        judgement = json.loads(re.search(r"\{.*\}", answer, re.S).group(0))
    except (AttributeError, ValueError):
        judgement = {}
    viewpoints = []
    for name in names:
        entry = judgement.get(name) if isinstance(judgement, dict) else None
        verdict = entry.get("verdict") if isinstance(entry, dict) else None
        # 理由は、Lean の文字列としても渡す。制御文字は、空白にする
        reason = (
            re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", " ", str(entry.get("reason", "")))
            if verdict in VERDICTS
            else UNREADABLE
        )
        viewpoints.append(
            {
                "name": name,
                "verdict": verdict if verdict in VERDICTS else "inconclusive",
                "reason": reason,
            }
        )
    verdicts = {viewpoint["verdict"] for viewpoint in viewpoints}
    overall = (
        "fail"
        if "fail" in verdicts
        else "inconclusive"
        if "inconclusive" in verdicts
        else "pass"
    )
    reason = " / ".join(
        f"{viewpoint['name']}: {viewpoint['reason']}"
        for viewpoint in viewpoints
        if viewpoint["verdict"] != "pass"
    )
    return {"verdict": overall, "reason": reason, "viewpoints": viewpoints}


def _generate(model: str, instruction: str, question: str) -> str:
    # litellm の読み込みに 20 秒ほどかかるので、LLM に聞くときだけ読み込む
    from airas.infra.litellm_client import LiteLLMClient

    return asyncio.run(
        LiteLLMClient().generate(
            question, model, {"timeout": 600}, system_message=instruction
        )
    )


def _answer(model: str, instruction: str, question: str) -> str:
    """LLM の返答の本文。"""
    # 推論が長い LLM は、本文が無い返答を返すことがある。判定が 1 つも無いままにせず、聞き直す
    for _ in range(ANSWER_ATTEMPTS):
        if answer := _generate(model, instruction, question):
            return answer
    raise ValueError(f"LLM が、{ANSWER_ATTEMPTS} 回とも、本文の無い返答を返した")


def ask(
    model: str,
    specification_text: str,
    declaration_text: str,
    step_text: str,
    connecting_text: str,
    forwarded: list[str],
) -> dict:
    """LLM に、仕様 S、宣言した呼び出し、工程の関数、工程をつなぐ部分、構成の検証が回した項目を渡して、観点ごとの判定を取る。"""
    items = "\n".join(f"- {item}" for item in forwarded) or "(none)"
    question = (
        f"Specification (Lean 4):\n\n{specification_text}\n\nDeclared call (Lean 4):\n\n{declaration_text}\n\n"
        f"Step function and the functions it uses (Python):\n\n{step_text}\n\nFile that connects the steps (Python):\n\n{connecting_text}\n\n"
        f"Forwarded items:\n\n{items}"
    )
    answer = _answer(model, INSTRUCTION, question)
    return read_answer(answer) | {
        "forwardedItems": forwarded,
        "model": model,
        "instructionSha256": hashlib.sha256(INSTRUCTION.encode()).hexdigest(),
        "response": answer,
    }


def code_llm_judgement(
    repository: str,
    mode: str,
    variable: str,
    specification_name: str,
    connecting_path: str,
    model: str,
    forwarded: list[str],
) -> dict:
    """LLM の判定。verdict は全体の判定、reason は pass でない観点の理由、viewpoints は観点ごとの判定と理由。

    実験コードは、宣言した commit のものを読む。connecting_path は、工程をつなぐ部分のファイル。forwarded は、構成の検査が LLM に回した項目。
    宣言した呼び出しは、その仕様を指す、宣言した関数の定義。回した項目、LLM の名前、指示の文のハッシュ値、返答そのものも残す。"""
    code, source = declared_specification.declared_code(repository, specification_name)
    commit = declarations.declared_commit()
    connecting = github.file_at_commit(repository, connecting_path, commit)
    template = (RELIABILITY_CONDITIONS / "SpecificationTemplate.lean").read_text(
        encoding="utf-8"
    )
    return ask(
        model,
        "\n\n".join(
            [template.strip(), declarations.specification_text(specification_name)]
        ),
        declarations.declared_call(specification_name),
        step_source(source, code["path"], code["name"]),
        connecting,
        forwarded,
    )


MEANING_INSTRUCTION = """You check a citation. You are given a passage quoted from a paper (its LaTeX source) and the meaning that the citing study
states for the passage, as a list of items. Decide whether the passage supports every item.
Answer with one JSON object and nothing else: {"meaning": {"verdict": "...", "reason": "..."}}.
- pass: the passage supports every item. Leave the reason empty.
- fail: the passage contradicts an item, or does not support it. The reason names each such item in one short sentence.
- inconclusive: the passage alone is not enough to decide. The reason says what is missing."""


def meaning_judgement(model: str, content: str, meaning: list[str]) -> dict:
    """読んだ文が、宣言した意味を支えるかの、LLM の判定（pass、fail、inconclusive）。"""
    question = f"Passage:\n\n{content}\n\nStated meaning:\n\n" + "\n".join(
        f"- {item}" for item in meaning
    )
    return read_answer(_answer(model, MEANING_INSTRUCTION, question), ("meaning",))
