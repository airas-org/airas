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
    behavior := fun c path => c.readText path }}

def askSpec : Specification :=
  {{ Configuration := Unit, configuration := (), Input := String, Output := String,
    inputRange := fun _ _ => True, outputRange := fun _ _ => True,
    behavior := fun _ prompt => prompt }}

-- つなぎの正本は、部品と、外部にしてもらうことを、引数で受け取る
def connectSpec {{m : Type → Type}} [Monad m] (send : String → m String) : Specification :=
  {{ Configuration := Unit, configuration := (), Input := String, Output := m String,
    inputRange := fun _ _ => True, outputRange := fun _ _ => True,
    behavior := fun _ prompt => send prompt }}

end Specifications

-- 提案の枝で、LLM を呼ぶ関数
def llmP : DeclaredImplementation :=
  {{ name := "steps.ask_model", file := "src/steps.py", inputs := ["prompt"], specification := "askSpec", settings := [],
    crates := [] }}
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
    assert declarations.specification_names() == ["readSpec", "askSpec", "connectSpec"]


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
        assert "#print_implementations " in written[0]
        with pytest.raises(ValueError):
            declarations.tagged("DECLARED_ENTRIES")
    finally:
        declarations._answers.cache_clear()


def test_the_judge_sees_one_specification_with_the_library_parts_and_the_function_that_points_to_it(
    declared, monkeypatch, tmp_path
):
    # 仕様が名前で呼ぶ定義は、宣言が import する、別のファイルにもある
    (tmp_path / "MeanSpec.lean").write_text("def mean := 0\n", encoding="utf-8")
    declared.write_text(f"import MeanSpec\n{DECLARATIONS}", encoding="utf-8")
    monkeypatch.setattr(declarations, "LEAN", tmp_path)
    monkeypatch.setattr(declarations, "TARGET_CLAIMS", declared)
    shown = declarations.specification_text("askSpec")
    assert shown.startswith("def mean := 0\n\n")
    assert (
        "axiom Library.pathlib.Path.read_text" in shown
        and "structure ReadConfiguration" in shown
    )
    assert "def askSpec" in shown and "readSpec" not in shown
    assert declarations.declared_call("steps.ask_model").startswith(
        "-- 提案の枝で、LLM を呼ぶ関数\ndef llmP"
    )
    with pytest.raises(ValueError, match="実装 steps.read の宣言の定義を読めない"):
        declarations.declared_call("steps.read")


def test_the_declaration_checksum_covers_the_files_at_the_run_commit_and_now(
    declared, monkeypatch, tmp_path, stored
):
    claims = tmp_path / "TargetClaims.lean"
    claims.write_text("import Declarations\n", encoding="utf-8")
    # 宣言が import する仕様の正本も入る。検証機構が写すファイルと、置いていないライブラリは入らない
    specification = tmp_path / "MeanSpec.lean"
    specification.write_text("import Mathlib\n", encoding="utf-8")
    (tmp_path / "CodeSpecificationTemplate.lean").write_text("", encoding="utf-8")
    declared.write_text(f"import MeanSpec\n{DECLARATIONS}", encoding="utf-8")
    monkeypatch.setattr(declarations, "LEAN", tmp_path)
    monkeypatch.setattr(declarations, "TARGET_CLAIMS", claims)
    committed = {
        declared.as_posix(): f"import MeanSpec\n{DECLARATIONS}",
        claims.as_posix(): "import Declarations\n",
        specification.as_posix(): "import Mathlib\n",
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
        ("owner", "study", specification.as_posix(), "b" * 40),
    ]
    specification.write_text("import Mathlib\n-- 変えた仕様\n", encoding="utf-8")
    assert builder.declaration_checksum(False) != now


def test_named_functions_are_read_from_the_declarations_and_the_claims(
    monkeypatch, tmp_path
):
    for name, text in (
        (
            "DECLARATIONS",
            '{ name := "ste.ste", file := "src/ste.rs", version := "1.0.157" } "serde_json::map::{impl}::insert"',
        ),
        ("TARGET_CLAIMS", '(returnedOf record "main.Files.read_label")'),
    ):
        (tmp_path / name).write_text(text)
        monkeypatch.setattr(declarations, name, tmp_path / name)
    assert declarations.named_functions() == [
        "main.Files.read_label",
        "serde_json::map::{impl}::insert",
        "ste.ste",
    ]


def test_a_specification_may_take_arguments_of_any_form():
    text = """
def table : List ℕ → ℕ
  | xs => xs.length

def giveSpec {m : Type → Type} [Monad m] (Text : Type) (set : Text → m (Except (Option Text) Unit)) :
    Specification :=
  { origin := "" }

noncomputable def steSpec : Specification :=
  { origin := "" }
"""
    assert declarations.SPECIFICATION.findall(text) == ["giveSpec", "steSpec"]
