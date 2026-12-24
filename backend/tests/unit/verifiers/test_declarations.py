"""宣言のファイル（Declarations.lean、TargetClaims.lean）の読み取りの確かめ。Lean と GitHub は、呼ばない。"""

import pytest

from airas.verification import declarations
from airas.verification.observation_and_record.record import assemble_record

DECLARATIONS = f'''import MlReliabilityConditions
import CodeSpecificationTemplate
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
    behavior := fun c path => c.readText path
    location := {{ file := "src/steps.py", function := "read_partial", inputs := ["instance"] }} }}

def askSpec : Specification :=
  {{ Configuration := Unit, configuration := (), Input := String, Output := String,
    inputRange := fun _ _ => True, outputRange := fun _ _ => True,
    behavior := fun _ prompt => prompt
    location := {{ file := "src/steps.py", function := "ask_model", inputs := ["prompt"] }} }}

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


def test_every_query_to_the_declarations_runs_in_one_lean_and_only_password_lines_are_read(
    declared, monkeypatch, tmp_path
):
    written = []

    def run_lean_file(project, name):
        text = (project / name).read_text(encoding="utf-8")
        written.append(text)
        password = text.rsplit('#declared "', 1)[1].split('"')[0]
        # 宣言のファイルが出した、合言葉の無い行は読まない
        output = f'DECLARED 0 {{"x": 1}}\nDECLARED {password} {{"x": 2}}\n'
        return type("Done", (), {"stdout": output})()

    monkeypatch.setattr(declarations, "LEAN", tmp_path)
    monkeypatch.setattr(declarations.lake, "build", lambda *args: None)
    monkeypatch.setattr(declarations.lake, "run_lean_file", run_lean_file)
    declarations._answers.cache_clear()
    try:
        assert declarations.tagged("DECLARED") == '{"x": 2}'
        assert declarations.declared_values("DeclaredTraining") == []
        assert len(written) == 1
        for query in declarations.SPECIFICATION_QUERIES:
            assert f"#{query} " in written[0] and "Specifications.askSpec" in written[0]
        with pytest.raises(ValueError):
            declarations.tagged("DECLARED_ENTRIES")
    finally:
        declarations._answers.cache_clear()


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
    declared, monkeypatch, tmp_path, stored
):
    claims = tmp_path / "TargetClaims.lean"
    claims.write_text("import Declarations\n", encoding="utf-8")
    monkeypatch.setattr(assemble_record, "DECLARATIONS", declared)
    monkeypatch.setattr(assemble_record, "TARGET_CLAIMS", claims)
    committed = {
        declared.as_posix(): DECLARATIONS,
        claims.as_posix(): "import Declarations\n",
    }
    asked = []

    class Client:
        def get_repository_content(self, owner, name, path, commit, as_):
            asked.append((owner, name, path, commit))
            return committed[path].encode()

    stored({})
    builder = assemble_record.Builder(Client(), "owner/study", "full", 1, "")
    builder.experiment_run = {"head_sha": "b" * 40}
    now = builder.declaration_checksum(False)
    assert builder.declaration_checksum(True) == now
    assert asked == [
        ("owner", "study", declared.as_posix(), "b" * 40),
        ("owner", "study", claims.as_posix(), "b" * 40),
    ]
    claims.write_text("import Declarations\n-- 足した主張\n", encoding="utf-8")
    assert builder.declaration_checksum(False) != now
