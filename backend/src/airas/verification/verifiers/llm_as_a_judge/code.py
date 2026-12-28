"""LLM as a judge。機械的検証が見ていない所を、LLM に、観点ごとに判定させる。実験コード（仕様 S と照らす）。

実験コード: 機械的検証（型、値の範囲、構成、振る舞い）が見ていない所を見る。

観点は 5 つ。構成の検証が回したもの、データ固有の分岐、データリーク、評価結果による選択、その他。
判定は、観点ごとに pass（仕様 S に反していない）、fail（反している）、inconclusive（決められない）。pass 以外は、理由が付く。
全体の判定は、1 つでも fail なら fail。そうでなく、1 つでも inconclusive なら inconclusive。それ以外は pass。
LLM に見せるのは、仕様 S、宣言した呼び出し、工程の関数とそこから使う自前の関数、工程をつなぐ部分のファイル、構成の検証が回した項目。

Rust の実装は、仕様どおりであることを Lean の証明で確かめる。定理の形（部品の形か、つなぎの形か）と、定理が頼る公理は、機械的に確かめるので、
定理の式が使う、Rust の値と仕様の値の対応だけを判定させる（theorem_judgement）。観点は 1 つ。
証明せずに受け入れた自作の関数は、証明できない実験コードなので、上の 5 つの観点で判定させる（accepted_judgement）。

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
# 指示の文のうち、渡すコードと、機械的に確かめ済みのことの部分。実験コードと、証明せずに受け入れた自作の関数（Rust）で違う
CODE_GIVEN = """You are given the step function with the functions of the experiment that it uses, and the file that connects the steps (it calls the steps in order)."""
CODE_CHECKED = """- the types and the value ranges of the inputs and the output of the step function;
- that every library part and setting value of the configuration appears in the step function, and that the step function calls nothing
  outside the configuration, except the items listed under "Forwarded items";
- that a failure is raised, or returned as a value in the output;
- that the step function does not rewrite global variables or environment variables."""
ACCEPTED_GIVEN = """The step function is written in Rust. A Lean proof checks it against the specification, except for the body of one function that the step function calls.
You are given that function, its file, the Lean definitions that say which operation of the specification it does, and the file that connects the steps.
Judge only that function: does it do the operation of the specification that the definitions use it for?"""
ACCEPTED_CHECKED = """- that the rest of the step function follows the specification, and gives this function the values the specification gives to the operation;
- that this function only calls one other function, passes the arguments it received in the order it received them, and returns what it returns;
- that the called function belongs to a crate the study declared. Trust its internals, but judge whether it is the right function for the operation."""
INSTRUCTION = f"""You are reviewing experiment code against its formal specification. Mechanical checks have already run. You judge only what they cannot decide.

The specification is written in Lean 4. It has a configuration (library parts and setting values), an input, an output, ranges, a behavior (the logic that gives the output
from the configuration and the input, written in Lean), and the location of the experiment code that implements it.
Declarations under `Library.` are parts of third-party libraries, named by their name in the library. Trust them; do not check their internals.
The declared call is also written in Lean 4. It gives the function the experiment calls and the arguments it passes (setting values).
Do not question whether the experiment really passes those arguments: that is verified separately.

{CODE_GIVEN}

Already verified mechanically (do not judge these):
{CODE_CHECKED}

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
{{"forwarded": {{"verdict": "...", "reason": "..."}}, "data_specific_branch": {{...}}, "data_leak": {{...}}, "selection_by_evaluation": {{...}}, "other": {{...}}}}
Each verdict is "pass", "fail", or "inconclusive".
- pass: nothing on this viewpoint contradicts the specification. Leave the reason empty.
- fail: something contradicts the specification. The reason states each point in one short sentence.
- inconclusive: what is shown is not enough to decide, for example the code relies on a function that is not shown. The reason says what is missing."""
ACCEPTED_INSTRUCTION = INSTRUCTION.replace(CODE_GIVEN, ACCEPTED_GIVEN).replace(
    CODE_CHECKED, ACCEPTED_CHECKED
)
THEOREM_VIEWPOINTS = ("conversions",)
THEOREM_INSTRUCTION = """You are reading one theorem written in Lean 4. Lean has already checked its proof. You judge only the conversions between Rust values and
specification values that the theorem uses.

The theorem is about a step function of an experiment, written in Rust. Aeneas translated the function to Lean mechanically: `f x = .ok r` means that the
function returned the value `r` for the input `x`. The specification has a configuration, an input, an output, ranges, and a behavior (the logic that gives the
output from the configuration and the input). The theorem has one of two forms, and this has already been checked mechanically.
- `ImplementationContract S rust input agrees`: for every argument `x`, if `rust x` returns a value `y`, then `agrees y (S.behavior S.configuration (input x))`.
  `input` converts the Rust arguments to the input of the specification. `agrees` is `Exactly read` (`read y` equals the output) or `Within digits read`
  (`read y` is the integer `value × 10^digits`, and `read y / 10^digits` is within `1 / 10^digits` of the output). `rust` may wrap the translated function, for
  example to pass a tuple of arguments or to convert the returned value.
- `PipelineContract rust specified agrees`: for every argument `x` and whatever the called functions answer, if `rust x` returns a value `y`, then the functions it
  called and the values it passed, in the order of the calls, are those of `specified x`, and `agrees y o` holds for the value `o` that `specified x` makes from the
  same answers. `agrees` is `Exactly read` or `Within digits read`, as above. Some functions have a body that Lean cannot see. The theorem stands
  `callOpaqueFunction (Call.f values)` in for them, which adds the call to a history and returns the answer: in an implementation of the Rust trait given to `rust`, and
  in the operations given to the specification. `specified` gives the behavior of the specification the Rust arguments.
Rust values and specification values have different types, so the theorem relates them with conversions: `input`, the `read` of `agrees`, the
conversions inside `rust` and `specified`, the stand-ins (each trait method, and each operation given to the specification, must add the call that stands for it, with
every value it received), and the definitions these use.
Also already checked mechanically: which form the theorem has, that it is about the declared function and the declared specification, and which axioms and
external functions the proof relies on. Do not judge these, and do not judge how an external crate is used to do an operation.

Judge this one viewpoint.
1. conversions: does every conversion give the value that the Rust value stands for, for the arguments and for the returned value? A conversion that ignores part
   of its argument, gives the same value for Rust values that stand for different values, swaps values that stand for different things (for example a success and
   an error), or does the computation of the behavior by itself is wrong.

Answer with one JSON object and nothing else. It has one entry for the viewpoint:
{"conversions": {"verdict": "...", "reason": "..."}}
The verdict is "pass", "fail", or "inconclusive".
- pass: every conversion is right. Leave the reason empty.
- fail: a conversion is wrong. The reason states each point in one short sentence.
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
    """定理の式が使う、Rust の値と仕様 S の値の対応が正しいかの、LLM の判定。source は実装の Rust のファイルの中身、proof は証明の検査の結果（formalization_faithfulness/proof.py）。"""
    definitions = "\n\n".join(proof["definitions"]) or "(none)"
    question = (
        f"Specification (Lean 4):\n\n{_specification(proof['implementation'])}\n\nTheorem {proof['theoremName']} (Lean 4):\n\n{proof['statement']}\n\n"
        f"Definitions the theorem uses (Lean 4):\n\n{definitions}\n\nFile of the step function (Rust):\n\n{source}"
    )
    return _judgement(model, THEOREM_INSTRUCTION, question, THEOREM_VIEWPOINTS)


def accepted_judgement(
    proof: dict, function: dict, connecting: str, model: str
) -> dict:
    """証明せずに受け入れた自作の関数 function（formalization_faithfulness/conversion.py の accepted の 1 つ）の、LLM の判定。観点は、実験コードの判定と同じ。
    proof は、その関数に頼る証明の検査の結果、connecting は工程をつなぐ部分のファイルの中身。"""
    name = proof["implementation"]
    definitions = "\n\n".join(proof["definitions"]) or "(none)"
    question = (
        f"Specification (Lean 4):\n\n{_specification(name)}\n\nDeclared call (Lean 4):\n\n{declarations.declared_call(name)}\n\n"
        f"Definitions that use the function (Lean 4):\n\n{definitions}\n\nFunction to judge (Rust):\n\n{function['code']}\n\n"
        f"File of the function (Rust):\n\n{function['source']}\n\nFile that connects the steps (Rust):\n\n{connecting}\n\n"
        "Forwarded items:\n\n(none)"
    )
    return _judgement(model, ACCEPTED_INSTRUCTION, question, VIEWPOINTS)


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
