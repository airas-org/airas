"""LLM as a judge。機械的検証が見ていない所を、LLM に、観点ごとに判定させる。実験コード（仕様 S と照らす）。

実験コード: 機械的検証（型、値の範囲、構成、振る舞い）が見ていない所を見る。

観点は 5 つ。構成の検証が回したもの、データ固有の分岐、データリーク、評価結果による選択、その他。
判定は、観点ごとに pass（仕様 S に反していない）、fail（反している）、inconclusive（決められない）。pass 以外は、理由が付く。
全体の判定は、1 つでも fail なら fail。そうでなく、1 つでも inconclusive なら inconclusive。それ以外は pass。
LLM に見せるのは、仕様 S、宣言した呼び出し、工程の関数とそこから使う自前の関数、工程をつなぐ部分のファイル、構成の検証が回した項目。

Rust の実装は、計算が仕様どおりであることを Lean の証明で確かめるので、定理の式だけを判定させる（theorem_judgement）。
観点は 3 つ。結論が実装と仕様を比べているか、Rust の値と仕様の値の対応、前提。

判定は、機械的検証とは別の枠で残す。宣言した引数が、実際に渡されたかは、ここでは見ない（宣言と、観測した呼び出しを比べる行が、別にある）。
LLM は、airas の LiteLLMClient で呼ぶ。名前は、その書き方に従う（RIKYU は「rikyu/<名前>」、鍵は RIKYU_API_KEY）。
"""

import ast
import asyncio
import hashlib
import json
import re

from airas.verification import declarations
from airas.verification._shared import declared_specification
from airas.verification.constants import RELIABILITY_CONDITIONS
from airas.verification.verifiers import _code_reading as code_reading

VIEWPOINTS = (
    "forwarded",
    "data_specific_branch",
    "data_leak",
    "selection_by_evaluation",
    "other",
)
INSTRUCTION = """You are reviewing experiment code against its formal specification. Mechanical checks have already run. You judge only what they cannot decide.

The specification is written in Lean 4. It has a configuration (library parts and setting values), an input, an output, ranges, a behavior (the logic that gives the output
from the configuration and the input, written in Lean), and the location of the experiment code that implements it.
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
THEOREM_VIEWPOINTS = ("conclusion", "conversions", "premises")
THEOREM_INSTRUCTION = """You are reading one theorem written in Lean 4. Lean has already checked its proof. You judge only what the theorem says.

The theorem is about a step function of an experiment, written in Rust. Aeneas translated the function to Lean mechanically: `f x = .ok r` means that the
function returned the value `r` for the input `x`. The specification has a configuration, an input, an output, ranges, and a behavior (the logic that gives the
output from the configuration and the input). Declarations under `Library.` are parts of third-party libraries. Trust them.
The theorem should say: for every input in the input range of the specification, if the function returns a value, that value is the output that the behavior
gives for the same input. Rust values and specification values have different types, so the theorem may relate them with conversions, for example from a list of
digits to the integer it stands for. When the output is a number with decimals, the function may return the integer `value × 10^digits`, with the digits
that the configuration gives; the theorem then says that the returned value, divided by `10^digits`, is within one unit of the last digit (`1 / 10^digits`) of
the output. It is fine that the theorem says nothing about an input for which the function does not return a value.

Judge these three viewpoints separately.
1. conclusion: does the conclusion compare the whole value that the function returned with the output of the behavior for the same input? It must not be weaker
   than that (for the integer `value × 10^digits`: than a difference of at most `1 / 10^digits`), and it must not be true for reasons unrelated to the function.
2. conversions: does every conversion give the value that the Rust value stands for, for the inputs and for the output? A conversion that ignores part of
   its argument, gives the same value for Rust values that stand for different values, or does the computation of the behavior by itself is wrong.
3. premises: is every premise one of these: the function returned a value; the input is in the input range of the specification; an external part that is
   passed to the function as an argument behaves as the part of the configuration it stands for? Any other premise, or premises that cannot all hold, is wrong.

Answer with one JSON object and nothing else. It has one entry for each viewpoint:
{"conclusion": {"verdict": "...", "reason": "..."}, "conversions": {...}, "premises": {...}}
Each verdict is "pass", "fail", or "inconclusive".
- pass: the theorem says what it should on this viewpoint. Leave the reason empty.
- fail: it does not. The reason states each point in one short sentence.
- inconclusive: what is shown is not enough to decide. The reason says what is missing."""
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


def read_answer(answer: str, viewpoint_names: tuple[str, ...]) -> dict:
    """LLM の返答から、観点ごとの判定と理由、全体の判定を読む。決まった形で読めない観点は、inconclusive にする。"""
    try:
        judgement = json.loads(re.search(r"\{.*\}", answer, re.S).group(0))
    except (AttributeError, ValueError):
        judgement = {}
    viewpoints = []
    for name in viewpoint_names:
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
    return _judgement(model, INSTRUCTION, question, VIEWPOINTS) | {
        "forwardedItems": forwarded
    }


def _judgement(
    model: str, instruction: str, question: str, viewpoint_names: tuple[str, ...]
) -> dict:
    """LLM に聞いた、観点ごとの判定。LLM の名前、指示の文のハッシュ値、返答そのものも残す。"""
    answer = _answer(model, instruction, question)
    return read_answer(answer, viewpoint_names) | {
        "model": model,
        "instructionSha256": hashlib.sha256(instruction.encode()).hexdigest(),
        "response": answer,
    }


def _specification(implementation_name: str) -> str:
    """実装が指す仕様 S の文と、その型の定義（テンプレート）。"""
    template = (RELIABILITY_CONDITIONS / "CodeSpecificationTemplate.lean").read_text(
        encoding="utf-8"
    )
    name = declared_specification.implementations()[implementation_name][
        "specification"
    ]
    return f"{template.strip()}\n\n{declarations.specification_text(name)}"


def theorem_judgement(source: str, proof: dict, model: str) -> dict:
    """定理の式が、実装は仕様 S のとおりだと言っているかの、LLM の判定。source は実装の Rust のファイルの中身、proof は証明の検査の結果（formalization_faithfulness/proof.py）。"""
    definitions = "\n\n".join(proof["definitions"]) or "(none)"
    question = (
        f"Specification (Lean 4):\n\n{_specification(proof['implementation'])}\n\nTheorem {proof['theoremName']} (Lean 4):\n\n{proof['statement']}\n\n"
        f"Definitions the theorem uses (Lean 4):\n\n{definitions}\n\nFile of the step function (Rust):\n\n{source}"
    )
    return _judgement(model, THEOREM_INSTRUCTION, question, THEOREM_VIEWPOINTS)


def code_llm_judgement(
    sources: dict[str, str | None],
    implementation_name: str,
    connecting_path: str,
    model: str,
    forwarded: list[str],
) -> dict:
    """LLM の判定。verdict は全体の判定、reason は pass でない観点の理由、viewpoints は観点ごとの判定と理由。

    実験コードは、宣言した commit のもの（sources。記録の組み立てが読んだもの）。connecting_path は、工程をつなぐ部分のファイル。forwarded は、構成の検査が LLM に回した項目。
    宣言した呼び出しは、その実装の宣言を含む定義。回した項目、LLM の名前、指示の文のハッシュ値、返答そのものも残す。"""
    code, source = declared_specification.declared_code(sources, implementation_name)
    connecting = sources[connecting_path]
    if connecting is None:
        raise ValueError(f"宣言した commit に {connecting_path} が無い")
    return ask(
        model,
        _specification(implementation_name),
        declarations.declared_call(implementation_name),
        step_source(source, code["path"], code["name"]),
        connecting,
        forwarded,
    )
