"""Rust の実装の、証明の検査の確かめ。cargo、Aeneas、Lean、LLM は、呼ばない。"""

import io
import json
import re
import tarfile

import pytest

from airas.verification.entrypoints import verify
from airas.verification.verifiers.formalization_faithfulness import proof
from airas.verification.verifiers.llm_as_a_judge import code as code_judge

METADATA = {
    "packages": [
        {"id": "own", "name": "sci-gym", "version": "0.1.0", "source": None},
        {"id": "ureq", "name": "ureq", "version": "3.6.0", "source": "registry"},
        {"id": "md", "name": "md-5", "version": "0.10.6", "source": "registry"},
        {"id": "tls", "name": "rustls", "version": "0.23.1", "source": "registry"},
    ],
    "resolve": {
        "root": "own",
        "nodes": [
            {"id": "ureq", "deps": [{"name": "rustls", "pkg": "tls"}]},
            {
                "id": "own",
                "deps": [{"name": "ureq", "pkg": "ureq"}, {"name": "md5", "pkg": "md"}],
            },
        ],
    },
}
SOURCES = {
    "src/ste.rs": "pub fn ste(x: u64) -> u64 { x }\n",
    "src/ask.rs": "use crate::http;\npub fn ask(x: u64) -> u64 { http::send(x) }\n",
    "src/http.rs": "pub fn send(x: u64) -> u64 { ureq::get(x) }\n",
}
ANSWER = {
    "statement": "∀ x r, sci_gym.ste.ste x = .ok r → …",
    "definitions": [{"module": "Proofs.ste", "start": 2, "end": 3}],
    "axioms": ["propext", "Quot.sound"],
    "functionModule": "Generated.SciGym",
    "mentionsFunction": True,
    "mentionsSpecification": True,
}


@pytest.fixture
def lean(monkeypatch, tmp_path):
    """研究の verification/lean。Aeneas は「-- <クレート>」と書いた SciGym.lean を出し、Lean は answers の答えを出す。"""
    folder = tmp_path / "lean"
    for path, text in {
        "Generated/SciGym.lean": "-- sci_gym",
        "Proofs/ste.lean": "import Generated.SciGym\ndef value (x : ℕ) :=\n  x\n",
        "Proofs/ask.lean": "",
    }.items():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_text(text, encoding="utf-8")
    answers = {"Proofs.ste.ste_eq_spec": ANSWER, "Proofs.ask.ask_eq_spec": None}

    def convert(crate, name, destination):
        (destination / "SciGym.lean").write_text(f"-- {name}", encoding="utf-8")

    def run_lean_file(project, name):
        text = (project / name).read_text(encoding="utf-8")
        lines = [
            f"PROOF {password} {theorem} {json.dumps(answers[theorem])}"
            for password, theorem in re.findall(
                r'^#print_proof "(\w+)" "(\S+)"', text, re.M
            )
        ]
        # 証明のファイルが出した、合言葉の無い行は読まない
        output = "\n".join(['PROOF 0 Proofs.ask.ask_eq_spec {"axioms": []}', *lines])
        return type("Done", (), {"stdout": output})()

    monkeypatch.setattr(proof, "LEAN", folder)
    monkeypatch.setattr(proof.rust_tools, "metadata", lambda crate: METADATA)
    monkeypatch.setattr(proof.rust_tools, "convert_to_lean", convert)
    monkeypatch.setattr(proof.lake, "try_build", lambda project, module: (True, ""))
    monkeypatch.setattr(proof.lake, "run_lean_file", run_lean_file)
    return folder


@pytest.fixture
def declared(monkeypatch):
    """ste と ask の 2 つの実装を宣言し、宣言した commit に SOURCES がある研究。"""
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w") as opened:
        for path, text in ({"Cargo.toml": ""} | SOURCES).items():
            entry = tarfile.TarInfo(path)
            entry.size = len(text.encode())
            opened.addfile(entry, io.BytesIO(text.encode()))
    monkeypatch.setattr(
        proof.local_git, "archive", lambda root, commit: archive.getvalue()
    )
    monkeypatch.setattr(proof.declarations, "declared_commit", lambda: "a" * 40)
    monkeypatch.setattr(proof.declarations, "library_names", lambda: ["ureq.send"])
    monkeypatch.setattr(
        proof.declared_specification,
        "implementations",
        lambda: {
            f"{name}.{name}": {
                "file": f"src/{name}.rs",
                "inputs": ["x"],
                "specification": f"{name}Spec",
            }
            for name in ("ste", "ask")
        },
    )
    monkeypatch.setattr(
        proof.code_specification,
        "_checks",
        lambda: {
            "steSpec": {"built": True, "outside": [], "library": []},
            "askSpec": {"built": True, "outside": [], "library": ["ureq.send"]},
        },
    )
    return ["ste.ste", "ask.ask"]


def test_a_proved_implementation_has_no_reason_and_the_other_says_what_is_missing(
    lean, declared
):
    (ste, ask), locked = proof.proof_checks(SOURCES, declared)
    assert ste["unprovedReasons"] == [] and ste["convertedAgain"]
    assert ste["axioms"] == ["propext", "Quot.sound"]
    assert ste["definitions"] == ["def value (x : ℕ) :=\n  x"]
    assert ste["crates"] == []
    assert ask["unprovedReasons"] == ["定理 Proofs.ask.ask_eq_spec が無い"]
    # http.rs を通して使うクレートも、実装 ask が使うものに入る
    assert ask["crates"] == ["ureq 3.6.0"]
    assert ask["specificationCheck"]["namesMissingFromLibrary"] == []
    assert locked == ["md-5 0.10.6", "rustls 0.23.1", "ureq 3.6.0"]
    assert not (lean / "ProofQueries.lean").exists()


def test_a_committed_lean_that_differs_from_the_rust_is_not_a_proof(lean, declared):
    (lean / "Generated/SciGym.lean").write_text("-- edited", encoding="utf-8")
    (ste, _), _ = proof.proof_checks(SOURCES, declared)
    assert not ste["convertedAgain"]
    assert "commit したもの（SciGym.lean）と違う" in ste["unprovedReasons"][0]


def test_every_failure_of_the_tools_becomes_a_reason(lean, declared, monkeypatch):
    monkeypatch.setattr(
        proof.lake,
        "try_build",
        lambda project, module: (module != "Proofs.ste", "info\nerror: ste.lean:3"),
    )
    (lean / "Proofs/ask.lean").unlink()
    (ste, ask), _ = proof.proof_checks(SOURCES, declared)
    assert ste["unprovedReasons"] == [
        "Proofs.ste のビルドが失敗した: error: ste.lean:3"
    ]
    assert "Proofs/ask.lean が無い" in ask["unprovedReasons"][0]

    def fail(*args):
        raise RuntimeError("charon が失敗した: unsupported")

    monkeypatch.setattr(proof.rust_tools, "convert_to_lean", fail)
    (ste, _), _ = proof.proof_checks(SOURCES, declared)
    assert "charon が失敗した: unsupported" in ste["unprovedReasons"][0]
    monkeypatch.setattr(proof.rust_tools, "metadata", fail)
    (ste, ask), locked = proof.proof_checks(SOURCES, declared)
    assert "証明を検査できなかった" in ste["unprovedReasons"][0] and locked == []
    assert ask["unprovedReasons"]


@pytest.mark.parametrize(
    ("changed", "reason"),
    [
        ({"mentionsFunction": False}, "関数 a.f が出てこない"),
        ({"functionModule": "Proofs.ste"}, "Aeneas が出した Lean のものでない"),
        ({"mentionsSpecification": False}, "Specifications.s が出てこない"),
        ({"axioms": ["propext", "sorryAx"]}, "sorry が残っている"),
        ({"axioms": ["Proofs.ste.trust"]}, "ほかの公理に頼る: Proofs.ste.trust"),
    ],
)
def test_a_theorem_that_does_not_prove_the_implementation_has_a_reason(changed, reason):
    modules = {"Generated.SciGym"}
    assert proof.unproved_reasons(ANSWER, "a.f", "s", modules) == []
    (found,) = proof.unproved_reasons(ANSWER | changed, "a.f", "s", modules)
    assert reason in found


def test_the_reason_of_a_failed_tool_is_readable():
    output = "\x1b[?25lTranslated:  [###---] 1/2 ⠋\rTranslated:  [######] 2/2\n[Error] a.rs: no\nend\n"
    assert proof.rust_tools.readable(output) == "[Error] a.rs: no\nend"
    assert proof.rust_tools.readable("a\n\nb") == "a\nb"


def test_the_generated_name_follows_the_modules_of_the_crate(tmp_path):
    def name(file, function):
        return proof.generated_name(tmp_path, "gym", tmp_path / file, function)

    assert name("src/ste.rs", "ste") == "gym.ste.ste"
    assert name("src/data/mod.rs", "Reader.read") == "gym.data.Reader.read"
    assert name("src/lib.rs", "run") == "gym.run"


def test_a_crate_that_belongs_to_no_implementation_counts_for_all(lean, declared):
    crate = lean.parent / "crate"
    files = SOURCES | {"src/main.rs": "mod ste;\nuse md5;\nfn main() { ureq::get(1) }"}
    for path, text in files.items():
        (crate / path).parent.mkdir(parents=True, exist_ok=True)
        (crate / path).write_text(text, encoding="utf-8")
    codes = {name: {"name": name.split(".")[1]} for name in declared}
    paths = {name: crate / f"src/{name.split('.')[0]}.rs" for name in declared}
    checks, _ = proof._crate_checks(crate, codes, paths)
    # ureq は、実装 ask のもの。md-5 は、main.rs だけが使う
    assert checks["ste.ste"]["crates"] == ["md-5 0.10.6"]
    assert checks["ask.ask"]["crates"] == ["md-5 0.10.6", "ureq 3.6.0"]


def test_only_the_theorem_of_a_proved_implementation_is_judged(monkeypatch):
    checks = [
        proof_check | {"unprovedReasons": reasons}
        for proof_check, reasons in [
            ({"implementation": "ste.ste", "judgement": None}, []),
            ({"implementation": "ask.ask", "judgement": None}, ["sorry"]),
        ]
    ]
    monkeypatch.setattr(proof, "proof_checks", lambda sources, names: (checks, ["c 1"]))
    monkeypatch.setattr(
        verify.declared_specification,
        "implementations",
        lambda: {
            name: {"file": "src/ste.rs", "specification": "s"}
            for name in ("ste.ste", "ask.ask")
        },
    )
    monkeypatch.setattr(
        verify, "theorem_judgement", lambda source, check, model: {"verdict": source}
    )

    class Builder:
        code_sources = {"src/ste.rs": "rust"}

        def attempt(self, key, compute, fallback):
            return compute()

    judged, locked = verify.proof_checks(Builder(), ["ste.ste", "ask.ask"], "model")
    assert [check["judgement"] for check in judged] == [{"verdict": "rust"}, None]
    assert locked == ["c 1"]
    assert verify.proof_checks(Builder(), [], "model") == ([], [])


def test_the_judge_reads_the_theorem_with_its_definitions_and_the_specification(
    monkeypatch,
):
    asked = {}

    def generate(model, instruction, question):
        asked["instruction"], asked["question"] = instruction, question
        return json.dumps(
            {"conclusion": {"verdict": "pass"}, "conversions": {"verdict": "pass"}}
            | {"premises": {"verdict": "fail", "reason": "x < 0"}}
        )

    monkeypatch.setattr(code_judge, "_generate", generate)
    monkeypatch.setattr(code_judge, "_specification", lambda name: f"spec of {name}")
    judgement = code_judge.theorem_judgement(
        "pub fn ste",
        {
            "implementation": "ste.ste",
            "theoremName": "Proofs.ste.ste_eq_spec",
            "statement": "∀ x, …",
            "definitions": ["def value"],
        },
        "model",
    )
    assert judgement["verdict"] == "fail" and judgement["reason"] == "premises: x < 0"
    assert asked["instruction"] == code_judge.THEOREM_INSTRUCTION
    for part in ("spec of ste.ste", "∀ x, …", "def value", "pub fn ste"):
        assert part in asked["question"]
