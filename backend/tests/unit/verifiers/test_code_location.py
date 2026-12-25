"""コードの場所の検査の確かめ。Lean は、呼ばない。ファイルは、記録の組み立てが読んだものの作り物。"""

import pytest

from airas.verification._shared import declared_specification
from airas.verification.verifiers.formalization_faithfulness import code_location

SOURCE = "import json\n\n\nclass Reader:\n    def ask_model(self):\n        return None\n\n\ndef create_prompt(instance):\n    return instance\n"


@pytest.fixture
def declared(monkeypatch, tmp_path):
    """宣言と、Lean が出した実装。記録の組み立てが読んだファイルは、テストごとに決める。"""
    declarations = tmp_path / "Declarations.lean"
    declarations.write_text(
        f'def declaredCommit : String := "{"a" * 40}"\n', encoding="utf-8"
    )
    monkeypatch.setattr(
        declared_specification.declarations, "DECLARATIONS", declarations
    )
    monkeypatch.setattr(
        declared_specification,
        "implementations",
        lambda: {
            name: {"file": "src/steps.py", "inputs": []}
            for name in (
                "steps.create_prompt",
                "steps.ask_model",
                "steps.Reader.ask_model",
            )
        },
    )

    def sources(reply):
        """str はファイルの中身、None は commit に無いファイル、"unreachable" は取れなかったファイル。"""
        return {} if reply == "unreachable" else {"src/steps.py": reply}

    return sources


def test_the_function_in_the_file_at_the_declared_commit_is_found(declared):
    sources = declared(SOURCE)
    assert code_location.code_location_check(sources, "steps.create_prompt") is True


def test_a_method_is_found_only_by_the_name_with_its_class(declared):
    sources = declared(SOURCE)
    assert code_location.code_location_check(sources, "steps.Reader.ask_model") is True
    assert code_location.code_location_check(sources, "steps.ask_model") is False


def test_a_missing_file_is_not_found(declared):
    sources = declared(None)
    assert code_location.code_location_check(sources, "steps.create_prompt") is False


def test_a_file_that_is_not_python_is_not_found(declared):
    sources = declared("def create_prompt(:\n")
    assert code_location.code_location_check(sources, "steps.create_prompt") is False


def test_when_the_file_could_not_be_read_no_value_is_given(declared):
    sources = declared("unreachable")
    with pytest.raises(KeyError):
        code_location.code_location_check(sources, "steps.create_prompt")
