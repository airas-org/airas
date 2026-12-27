"""LLM as a judge（観点ごとの判定）の確かめ。LLM、GitHub、Lean は、呼ばない。"""

import json

import pytest

from airas.verification.verifiers.llm_as_a_judge import code as code_judge

SOURCE = """import numpy

LIMIT = 3


def helper(values):
    return numpy.asarray(values)


def unused(values):
    return values


class Scaler:
    def scale(self, values):
        return values * LIMIT


def step(values):
    return Scaler().scale(helper(values))
"""


def answer(**verdicts):
    entries = {
        name: {"verdict": "pass", "reason": ""} for name in code_judge.VIEWPOINTS
    }
    return json.dumps(
        entries
        | {
            name: {"verdict": verdict, "reason": f"about {name}"}
            for name, verdict in verdicts.items()
        }
    )


def test_the_step_is_shown_with_what_it_uses_and_without_the_other_functions():
    shown = code_judge.step_source(SOURCE, "src/steps.py", "step")
    assert (
        "def helper(values)" in shown
        and "class Scaler" in shown
        and "def step(values)" in shown
    )
    # import と、一番上の段の定数は残す。工程の関数から使わない関数は、見せない
    assert "import numpy" in shown and "LIMIT = 3" in shown
    assert "def unused" not in shown
    assert (
        shown.index("import numpy")
        < shown.index("def helper")
        < shown.index("class Scaler")
        < shown.index("def step")
    )


def test_each_viewpoint_gets_a_verdict_and_one_failure_makes_the_whole_fail():
    read = code_judge.read_answer(
        "Here: " + answer(data_leak="fail", other="inconclusive"),
        code_judge.VIEWPOINTS,
    )
    assert [viewpoint["name"] for viewpoint in read["viewpoints"]] == list(
        code_judge.VIEWPOINTS
    )
    assert {
        viewpoint["name"]: viewpoint["verdict"] for viewpoint in read["viewpoints"]
    } == {
        "forwarded": "pass",
        "data_specific_branch": "pass",
        "data_leak": "fail",
        "selection_by_evaluation": "pass",
        "other": "inconclusive",
    }
    assert read["verdict"] == "fail"
    assert read["reason"] == "data_leak: about data_leak / other: about other"


def test_all_pass_is_pass_and_an_undecided_viewpoint_makes_the_whole_inconclusive():
    assert code_judge.read_answer(answer(), code_judge.VIEWPOINTS)["verdict"] == "pass"
    assert code_judge.read_answer(answer(), code_judge.VIEWPOINTS)["reason"] == ""
    assert (
        code_judge.read_answer(answer(forwarded="inconclusive"), code_judge.VIEWPOINTS)[
            "verdict"
        ]
        == "inconclusive"
    )


def test_a_viewpoint_that_cannot_be_read_is_inconclusive():
    missing = json.loads(answer())
    del missing["other"]
    missing["data_leak"] = {"verdict": "fine"}
    read = code_judge.read_answer(json.dumps(missing), code_judge.VIEWPOINTS)
    assert read["verdict"] == "inconclusive"
    assert (
        read["reason"]
        == f"data_leak: {code_judge.UNREADABLE} / other: {code_judge.UNREADABLE}"
    )
    assert (
        code_judge.read_answer("no JSON here", code_judge.VIEWPOINTS)["verdict"]
        == "inconclusive"
    )


def test_the_judgement_shows_every_part_and_keeps_the_model_the_instruction_and_the_answer(
    monkeypatch,
):
    sent = {}

    def fake(model, instruction, question):
        sent["model"], sent["instruction"], sent["question"] = (
            model,
            instruction,
            question,
        )
        return answer(forwarded="fail")

    monkeypatch.setattr(code_judge, "_generate", fake)
    judgement = code_judge.ask(
        "rikyu/some-model",
        "def s : Specification := ...",
        "def C10.value : Metric := ...",
        "def step(x):\n    return x * 0.98",
        "print(step(1))",
        ["数のリテラル: 0.98（step の 2 行目）"],
    )
    assert (
        sent["model"] == "rikyu/some-model"
        and sent["instruction"] == code_judge.INSTRUCTION
    )
    question = sent["question"]
    assert all(
        part in question
        for part in [
            "def s : Specification",
            "def C10.value",
            "def step(x)",
            "print(step(1))",
            "- 数のリテラル: 0.98",
        ]
    )
    assert (
        judgement["verdict"] == "fail"
        and judgement["reason"] == "forwarded: about forwarded"
    )
    assert (
        judgement["forwardedItems"] == ["数のリテラル: 0.98（step の 2 行目）"]
        and judgement["model"] == "rikyu/some-model"
    )
    assert (
        len(judgement["instructionSha256"]) == 64
        and json.loads(judgement["response"])["forwarded"]["verdict"] == "fail"
    )


def test_an_answer_without_text_is_asked_again_and_gives_up_after_the_attempts(
    monkeypatch,
):
    contents = [None, "", answer()]

    monkeypatch.setattr(
        code_judge, "_generate", lambda model, instruction, question: contents.pop(0)
    )
    assert (
        code_judge.ask("some/model", "s", "d", "def step(): pass", "step()", [])[
            "verdict"
        ]
        == "pass"
        and contents == []
    )
    contents.extend([None] * code_judge.ANSWER_ATTEMPTS)
    with pytest.raises(ValueError, match="本文の無い返答"):
        code_judge.ask("some/model", "s", "d", "def step(): pass", "step()", [])


def test_no_forwarded_items_are_shown_as_none(monkeypatch):
    sent = {}

    def fake(model, instruction, question):
        sent["question"] = question
        return answer()

    monkeypatch.setattr(code_judge, "_generate", fake)
    code_judge.ask("some/model", "s", "d", "def step(): pass", "step()", [])
    assert sent["question"].endswith("Forwarded items:\n\n(none)")


def test_an_accepted_rust_function_is_judged_from_the_same_viewpoints(monkeypatch):
    sent = {}

    def fake(model, instruction, question):
        sent["instruction"], sent["question"] = instruction, question
        return answer(other="fail")

    monkeypatch.setattr(code_judge, "_generate", fake)
    monkeypatch.setattr(code_judge, "_specification", lambda name: f"spec of {name}")
    monkeypatch.setattr(
        code_judge.declarations, "declared_call", lambda name: f"call of {name}"
    )
    proof = {"implementation": "names.give", "definitions": ["def outside := pass"]}
    function = {"code": "fn pass() { del_item() }", "source": "use pyo3;\nfn pass() {}"}
    judgement = code_judge.accepted_judgement(proof, function, "fn main() {}", "m")
    assert (
        judgement["verdict"] == "fail" and judgement["reason"] == "other: about other"
    )
    for part in (
        "spec of names.give",
        "call of names.give",
        "def outside := pass",
        "fn pass() { del_item() }",
        "use pyo3;",
        "fn main() {}",
    ):
        assert part in sent["question"]
    # 観点は同じで、渡すものと、確かめ済みのことの部分だけが違う
    start = "Judge these five viewpoints separately."
    assert sent["instruction"] == code_judge.ACCEPTED_INSTRUCTION
    assert sent["instruction"].split(start)[1] == code_judge.INSTRUCTION.split(start)[1]
    assert code_judge.ACCEPTED_CHECKED in sent["instruction"]
    assert code_judge.CODE_CHECKED not in sent["instruction"]
    assert code_judge.CODE_GIVEN not in sent["instruction"]
