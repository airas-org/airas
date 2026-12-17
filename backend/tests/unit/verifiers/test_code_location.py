"""コードの場所の検査の確かめ。Lean と GitHub は、呼ばない。"""

import pytest

from airas.infra.github_client import GithubClientFatalError
from airas.verifiers.formalization_faithfulness import code_location
from airas.verifiers.shared import declared_specification

SOURCE = "import json\n\n\nclass Reader:\n    def ask_model(self):\n        return None\n\n\ndef create_prompt(instance):\n    return instance\n"


@pytest.fixture
def declared(monkeypatch, tmp_path):
    """宣言と、Lean が出した振る舞い。GitHub の返事は、テストごとに決める。"""
    declarations = tmp_path / "Declarations.lean"
    declarations.write_text(
        f'def declaredCommit : String := "{"a" * 40}"\n', encoding="utf-8"
    )
    monkeypatch.setattr(
        declared_specification.declarations, "DECLARATIONS", declarations
    )
    monkeypatch.setattr(
        declared_specification,
        "behaviors",
        lambda: {
            "createPromptSpec": {
                "file": "src/steps.py",
                "function": "create_prompt",
                "inputs": ["instance"],
            },
            "askSpec": {"file": "src/steps.py", "function": "ask_model", "inputs": []},
            "notLiteralSpec": {
                "error": "Specifications.CodeLocation.file が、文字の字面でない"
            },
        },
    )

    def answer(reply):
        def file_at_commit(repository, path, commit):
            if isinstance(reply, str):
                return reply
            raise GithubClientFatalError("GitHub の返事", status_code=reply)

        monkeypatch.setattr(
            declared_specification.github, "file_at_commit", file_at_commit
        )

    return answer


def test_the_function_in_the_file_at_the_declared_commit_is_found(declared):
    declared(SOURCE)
    assert (
        code_location.code_location_check(
            "owner/study", "full", "found", "createPromptSpec"
        )
        is True
    )


def test_a_function_that_is_not_at_the_top_of_the_file_is_not_found(declared):
    # ask_model は、クラスの中にしか無い
    declared(SOURCE)
    assert (
        code_location.code_location_check("owner/study", "full", "found", "askSpec")
        is False
    )


def test_a_missing_file_is_not_found(declared):
    declared(404)
    assert (
        code_location.code_location_check(
            "owner/study", "full", "found", "createPromptSpec"
        )
        is False
    )


def test_a_file_that_is_not_python_is_not_found(declared):
    declared("def create_prompt(:\n")
    assert (
        code_location.code_location_check(
            "owner/study", "full", "found", "createPromptSpec"
        )
        is False
    )


def test_a_behavior_that_lean_cannot_read_is_not_found(declared):
    declared(SOURCE)
    assert (
        code_location.code_location_check(
            "owner/study", "full", "found", "notLiteralSpec"
        )
        is False
    )


def test_when_github_cannot_be_reached_no_value_is_given(declared):
    declared(401)
    with pytest.raises(GithubClientFatalError):
        code_location.code_location_check(
            "owner/study", "full", "found", "createPromptSpec"
        )
