"""宣言のファイル（Declarations.lean、TargetClaims.lean）の読み取りの確かめ。Lean と GitHub は、呼ばない。"""

import pytest

from airas.verifiers import declarations
from airas.verifiers.shared import github

DECLARATIONS = f'''import MlReliabilityConditions
import SpecificationTemplate
open MlReliabilityConditions

-- 実験コードの commit
def declaredCommit : String := "{"a" * 40}"

namespace Specifications

axiom Library.pathlib.Path.read_text : String → String

structure ReadConfiguration where
  readText : String → String

noncomputable def readSpec : Specification :=
  {{ Configuration := ReadConfiguration
    configuration := {{ readText := Library.pathlib.Path.read_text }}
    Input := String
    Output := String
    inputRange := fun _ _ => True
    outputRange := fun _ _ => True
    behavior := {{ file := "src/steps.py", function := "read_partial", inputs := ["instance"] }} }}

def askSpec : Specification :=
  {{ Configuration := Unit, configuration := (), Input := String, Output := String,
    inputRange := fun _ _ => True, outputRange := fun _ _ => True,
    behavior := {{ file := "src/steps.py", function := "ask_model", inputs := ["prompt"] }} }}

end Specifications

-- 提案の枝で、LLM を呼ぶ関数
def llmP : DeclaredFunction := {{ name := "ask_model", specification := "askSpec", settings := [] }}
'''


@pytest.fixture
def declared(monkeypatch, tmp_path):
    path = tmp_path / "Declarations.lean"
    path.write_text(DECLARATIONS, encoding="utf-8")
    monkeypatch.setattr(declarations, "DECLARATIONS", path)
    return path


def test_the_commit_library_names_and_specifications_are_read_from_the_declarations(
    declared,
):
    assert declarations.declared_commit() == "a" * 40
    assert declarations.library_names() == ["pathlib.Path.read_text"]
    assert declarations.specification_names() == ["readSpec", "askSpec"]


def test_the_judge_sees_one_specification_with_the_library_parts_and_the_function_that_points_to_it(
    declared,
):
    shown = declarations.specification_text("askSpec")
    assert (
        "axiom Library.pathlib.Path.read_text" in shown
        and "structure ReadConfiguration" in shown
    )
    assert "def askSpec" in shown and "readSpec" not in shown
    assert declarations.declared_call("askSpec").startswith(
        "-- 提案の枝で、LLM を呼ぶ関数\ndef llmP"
    )
    with pytest.raises(
        ValueError, match="readSpec を指す、宣言した関数の定義が 0 個ある"
    ):
        declarations.declared_call("readSpec")


def test_the_declaration_checksum_covers_both_files_at_the_run_commit_and_now(
    declared, monkeypatch, tmp_path
):
    claims = tmp_path / "TargetClaims.lean"
    claims.write_text("import Declarations\n", encoding="utf-8")
    monkeypatch.setattr(github, "DECLARATIONS", declared)
    monkeypatch.setattr(github, "TARGET_CLAIMS", claims)
    committed = {
        declared.as_posix(): DECLARATIONS,
        claims.as_posix(): "import Declarations\n",
    }
    asked = []
    monkeypatch.setattr(
        github, "_evidence_run", lambda repository, mode: {"head_sha": "b" * 40}
    )

    def file_at_commit(*arguments):
        asked.append(arguments)
        return committed[arguments[1]]

    monkeypatch.setattr(github, "file_at_commit", file_at_commit)
    now = github.declaration_checksum("owner/study", "full", "checksum", False)
    assert github.declaration_checksum("owner/study", "full", "checksum", True) == now
    assert asked == [
        ("owner/study", declared.as_posix(), "b" * 40),
        ("owner/study", claims.as_posix(), "b" * 40),
    ]
    claims.write_text("import Declarations\n-- 足した主張\n", encoding="utf-8")
    assert github.declaration_checksum("owner/study", "full", "checksum", False) != now
