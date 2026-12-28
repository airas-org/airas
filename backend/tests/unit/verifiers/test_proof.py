"""Rust の実装の、証明の検査の確かめ。cargo、Aeneas、Lean、LLM は、呼ばない。"""

import io
import json
import re
import tarfile
from types import SimpleNamespace

import pytest

from airas.verification.entrypoints import verify_experiment
from airas.verification.verifiers.formalization_faithfulness import (
    conversion,
    pass_through,
    proof,
)
from airas.verification.verifiers.llm_as_a_judge import code as code_judge

METADATA = {
    "packages": [
        {"id": "own", "name": "sci-gym", "version": "0.1.0", "source": None},
        {"id": "ureq", "name": "ureq", "version": "3.6.0", "source": "registry"},
        {"id": "md", "name": "md-5", "version": "0.10.6", "source": "registry"},
        {"id": "tls", "name": "rustls", "version": "0.23.1", "source": "registry"},
        {"id": "py", "name": "pyo3", "version": "0.30.1", "source": "registry"},
    ],
    "resolve": {
        "root": "own",
        "nodes": [
            {"id": "ureq", "deps": [{"name": "rustls", "pkg": "tls"}]},
            {
                "id": "own",
                "deps": [
                    {"name": "ureq", "pkg": "ureq"},
                    {"name": "md5", "pkg": "md"},
                    {"name": "pyo3", "pkg": "py"},
                ],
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
    "statement": "ImplementationContract steSpec (fun x => sci_gym.ste.ste x) …",
    "definitions": [{"module": "Proofs.ste", "start": 2, "end": 3}],
    "axioms": ["propext", "Quot.sound"],
    "functionModule": "Generated.SciGym",
    "form": "ImplementationContract",
    "binders": [],
    "rustMentionsFunction": True,
    "specificationIsDeclared": True,
    "agreement": "Specifications.Exactly",
}
CONNECTION = {
    "statement": "PipelineContract (fun x => sci_gym.ask.ask x) …",
    "definitions": [],
    "axioms": ["sci_gym.rustls.Error"],
    "takenTypes": ["sci_gym.ask.Outside", "sci_gym.ask.Answer"],
    "functionModule": "Generated.SciGym",
    "form": "PipelineContract",
    "binders": ["Sort", "Generated.SciGym"],
    "rustMentionsFunction": True,
    "specifiedMentionsSpecification": True,
    "agreement": "Specifications.Exactly",
}
# trait の実装のメソッド send が、ureq::get に渡すだけであることの定理
INTERFACE = {
    "statement": "InterfaceContract sci_gym.Session.send sci_gym.ureq.get",
    "definitions": [],
    "axioms": ["sci_gym.ureq.get", "sci_gym.rustls.Error"],
    "takenTypes": [],
    "functionModule": "Generated.SciGym",
    "form": "InterfaceContract",
    "binders": [],
    "wrapperIsFunction": True,
    "outsideIsFunction": True,
}


# 定理ごとの、Lean の答え（テストが書き換える）
ANSWERS: dict[str, dict | None] = {}


def _entry(rust_name: str, lines: tuple[int, int] | None = None) -> dict:
    """Aeneas の名前の表の 1 行。lines があれば、自作のもの（src/ask.rs のその行）。"""
    return {
        "rust_name": rust_name,
        "is_local": lines is not None,
        "is_opaque": True,
        "source": {
            "file": "src/ask.rs" if lines else "/cargo/registry/x.rs",
            "begin_line": (lines or (1, 1))[0],
            "end_line": (lines or (1, 1))[1],
        },
    }


# 変換の結果: 受け入れた自作の関数 Session.pass と、自作の宣言で呼ぶ C の関数 c_abs がある
SET_ITEM = "pyo3::types::dict::{impl}::set_item"
ACCEPTED = {
    "rustName": "sci_gym::{impl}::pass",
    "call": f"{SET_ITEM}(self.names, name, value)",
    "received": ["name", "value"],
    "passed": ["name", "value"],
    "otherStatements": [],
}
SEND = {
    "rustName": "sci_gym::{impl}::send",
    "call": "ureq::get(x)",
    "received": ["x"],
    "passed": ["x"],
    "otherStatements": [],
}
PART = {
    "rustName": "sci_gym::{impl}::ste",
    "call": "sci_gym::ste::ste(x)",
    "received": ["x"],
    "passed": ["x"],
    "otherStatements": [],
}
CONVERTED: dict = {
    "name": "sci_gym",
    "judged": [],
    "accepted": [
        {"file": "src/ask.rs", "lines": (4, 6), "called": [SET_ITEM]} | ACCEPTED
    ],
    # つなぎが受け取る trait（ask.Outside）の実装のメソッド
    "methods": [
        {
            "file": "src/ask.rs",
            "lines": (4, 6),
            "called": [SET_ITEM],
            "trait": "sci_gym::ask::Outside",
        }
        | ACCEPTED,
        {
            "file": "src/ask.rs",
            "lines": (14, 16),
            "called": ["ureq::get"],
            "trait": "sci_gym::ask::Outside",
        }
        | SEND,
        {
            "file": "src/ask.rs",
            "lines": (18, 20),
            "called": ["sci_gym::other"],
            "trait": "sci_gym::Unused",
        }
        | PART,
    ],
    "externC": [("src/ask.rs", (8, 8))],
    "table": {
        "sci_gym.ureq.get": ("functions", _entry("ureq::get")),
        "sci_gym.rustls.Error": ("types", _entry("rustls::error::Error")),
        "sci_gym.alloc.vec.Vec.leak": ("functions", _entry("alloc::vec::{impl}::leak")),
        "sci_gym.Session.pass": ("functions", _entry("sci_gym::{impl}::pass", (4, 6))),
        "sci_gym.c_abs": ("functions", _entry("sci_gym::c_abs", (8, 8))),
        "sci_gym.Session.send": (
            "functions",
            _entry("sci_gym::{impl}::send", (14, 16)),
        ),
        "sci_gym.ask.Outside": (
            "trait_decls",
            _entry("sci_gym::ask::Outside", (1, 2)),
        ),
        "sci_gym.ask.Answer": ("types", _entry("sci_gym::ask::Answer", (3, 3))),
        "sci_gym.hidden": ("functions", _entry("sci_gym::hidden", (10, 12))),
    },
}


@pytest.fixture
def lean(monkeypatch, tmp_path):
    """研究の verification/lean。変換は「-- sci_gym」と書いた SciGym.lean を出し、Lean は answers の答えを出す。"""
    folder = tmp_path / "lean"
    for path, text in {
        "Generated/SciGym.lean": "-- sci_gym",
        "Proofs/ste.lean": "import Generated.SciGym\ndef value (x : ℕ) :=\n  x\n",
        "Proofs/ask.lean": "",
    }.items():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_text(text, encoding="utf-8")
    answers = ANSWERS
    answers.clear()
    answers.update(
        {
            "Proofs.ste.ste_eq_spec": ANSWER,
            "Proofs.ask.ask_eq_spec": None,
            "Proofs.ask.send_interface": None,
        }
    )

    def convert(crate, metadata, destination):
        (destination / "SciGym.lean").write_text("-- sci_gym", encoding="utf-8")
        return CONVERTED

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
    monkeypatch.setattr(proof.conversion, "convert", convert)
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
                "crates": ["ureq"] if name == "ask" else [],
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
    assert ste["form"] == "部品の形（ImplementationContract）"
    assert ste["axioms"] == ["propext", "Quot.sound"]
    assert ste["definitions"] == ["def value (x : ℕ) :=\n  x"]
    assert ste["crates"] == [] and ste["externals"] == [] and ste["accepted"] == []
    assert ask["unprovedReasons"] == ["定理 Proofs.ask.ask_eq_spec が無い"]
    # 仕様 S が名前で指すクレートは、定理が無くても、実装 ask が使うものに入る
    assert ask["crates"] == ["ureq 3.6.0"]
    assert ask["specificationCheck"]["namesMissingFromLibrary"] == []
    assert locked == ["md-5 0.10.6", "pyo3 0.30.1", "rustls 0.23.1", "ureq 3.6.0"]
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

    monkeypatch.setattr(proof.conversion, "convert", fail)
    (ste, _), _ = proof.proof_checks(SOURCES, declared)
    assert "charon が失敗した: unsupported" in ste["unprovedReasons"][0]
    monkeypatch.setattr(proof.rust_tools, "metadata", fail)
    (ste, ask), locked = proof.proof_checks(SOURCES, declared)
    assert "証明を検査できなかった" in ste["unprovedReasons"][0] and locked == []
    assert ask["unprovedReasons"]


NOTHING: dict[str, list] = {
    key: [] for key in ("accepted", "externC", "others", "functions", "unknownCalls")
}


@pytest.mark.parametrize(
    ("changed", "others", "reason"),
    [
        ({"form": ""}, [], "部品の形（Specifications.ImplementationContract）でも"),
        ({"binders": ["Sort", "Init.Prelude"]}, [], "先頭の ∀ に"),
        ({"rustMentionsFunction": False}, [], "関数 a.f が出てこない"),
        ({"functionModule": "Proofs.ste"}, [], "Aeneas が出した Lean のものでない"),
        ({"specificationIsDeclared": False}, [], "仕様 Specifications.s でない"),
        ({"agreement": "Proofs.ste.close"}, [], "一致の意味が"),
        ({}, ["sorryAx"], "sorry が残っている"),
        ({}, ["Proofs.ste.trust"], "ほかの公理に頼る: Proofs.ste.trust"),
    ],
)
def test_a_theorem_that_does_not_prove_the_implementation_has_a_reason(
    changed, others, reason
):
    modules = {"Generated.SciGym"}
    assert proof.unproved_reasons(ANSWER, "a.f", "s", modules, NOTHING) == []
    (found,) = proof.unproved_reasons(
        ANSWER | changed, "a.f", "s", modules, NOTHING | {"others": others}
    )
    assert reason in found


def test_the_axioms_of_a_theorem_are_sorted_by_the_name_table(lean, declared):
    ANSWERS["Proofs.ask.ask_eq_spec"] = CONNECTION
    (_, ask), _ = proof.proof_checks(SOURCES, declared)
    assert ask["unprovedReasons"] == []
    assert ask["form"] == "つなぎの形（PipelineContract）"
    # rustls は、宣言した ureq を通して入るクレートなので、ureq のものに数える
    assert ask["externals"] == [
        {
            "name": "sci_gym.rustls.Error",
            "rustName": "rustls::error::Error",
            "crate": "ureq",
        },
        # 受け入れた関数の中で呼ぶ外部の関数。宣言していないクレートでも、数える
        {"name": "", "rustName": SET_ITEM, "crate": "pyo3"},
        {"name": "", "rustName": "ureq::get", "crate": "ureq"},
    ]
    # 境目の形の定理が無いので、どちらも、証明せずに受け入れたもの
    assert ask["accepted"] == [
        {"name": "sci_gym.Session.pass"} | ACCEPTED | {"interfaceTheorem": ""},
        {"name": "sci_gym.Session.send"} | SEND | {"interfaceTheorem": ""},
    ]
    assert ask["crates"] == ["pyo3 0.30.1", "rustls 0.23.1", "ureq 3.6.0"]
    assert ask["standardLibrary"] == []


@pytest.mark.parametrize(
    ("answer", "axiom", "reason"),
    [
        # どちらの形の定理も、外部の関数に、じかには頼れない（型だけなら、頼ってよい）
        (ANSWER, "sci_gym.ureq.get", "trait を通さずに呼ぶ"),
        (CONNECTION, "sci_gym.ureq.get", "trait を通さずに呼ぶ"),
        (CONNECTION, "sci_gym.Session.pass", "trait を通さずに呼ぶ"),
        (CONNECTION, "sci_gym.alloc.vec.Vec.leak", "trait を通さずに呼ぶ"),
        (ANSWER, "sci_gym.rustls.Error", None),
        (CONNECTION, "sci_gym.rustls.Error", None),
        (CONNECTION, "sci_gym.c_abs", "外部の C の関数に頼る"),
        # 受け入れた関数でない自作の関数と、名前の表に無い公理は、数えない
        (CONNECTION, "sci_gym.hidden", "ほかの公理に頼る: sci_gym.hidden"),
        (CONNECTION, "Proofs.ask.trust", "ほかの公理に頼る: Proofs.ask.trust"),
    ],
)
def test_what_a_theorem_may_rely_on_depends_on_its_form(answer, axiom, reason):
    crates = proof.direct_crates(METADATA)
    classified = proof.classify_axioms([axiom], [], CONVERTED, crates, ["ureq"], {})
    reasons = proof.unproved_reasons(
        answer, "a.f", "s", {"Generated.SciGym"}, classified
    )
    assert reasons == [] if reason is None else reason in reasons[0]
    if axiom == "sci_gym.alloc.vec.Vec.leak":
        assert classified["standardLibrary"] == ["alloc"]
        assert classified["externals"][0]["crate"] == "alloc"


def test_the_implementations_of_the_trait_must_be_in_the_library_and_call_no_own_function():
    taken = CONNECTION["takenTypes"]
    methods, reasons = proof.trait_methods(taken, CONVERTED)
    assert len(methods) == 2 and reasons == []
    part = CONVERTED["methods"][2] | {"trait": "sci_gym::ask::Outside"}
    _, (own,) = proof.trait_methods(taken, CONVERTED | {"methods": [part]})
    assert own.endswith("じかに呼ぶ）: sci_gym::other")
    _, (missing,) = proof.trait_methods(taken, CONVERTED | {"methods": []})
    assert missing.endswith("たどれるファイルに無い: sci_gym::ask::Outside")


def test_a_wrapper_with_an_interface_theorem_is_proved_to_only_pass(lean, declared):
    ANSWERS["Proofs.ask.ask_eq_spec"] = CONNECTION
    ANSWERS["Proofs.ask.send_interface"] = INTERFACE
    (_, ask), _ = proof.proof_checks(SOURCES, declared)
    assert ask["unprovedReasons"] == []
    # set_item は、名前の表に無い（Lean に変換できない）ので、定理を書けない
    assert [f["interfaceTheorem"] for f in ask["accepted"]] == [
        "",
        "Proofs.ask.send_interface",
    ]


@pytest.mark.parametrize(
    "changed",
    [
        {"form": "PipelineContract"},
        {"wrapperIsFunction": False},
        {"outsideIsFunction": False},
        {"binders": ["Sort"]},
        {"axioms": ["sorryAx"]},
        {"axioms": ["sci_gym.alloc.vec.Vec.leak"]},
        {"axioms": ["sci_gym.hidden"]},
    ],
)
def test_an_interface_theorem_must_name_the_wrapper_and_the_function_it_calls(
    changed,
):
    outside = "sci_gym.ureq.get"
    assert proof.interface_proved(INTERFACE, outside, CONVERTED)
    assert not proof.interface_proved(INTERFACE | changed, outside, CONVERTED)
    assert not proof.interface_proved("定理が無い", outside, CONVERTED)


def test_an_accepted_function_that_calls_an_unknown_crate_has_a_reason():
    methods = CONVERTED["methods"][:1]
    classified = proof.classify_axioms([], methods, CONVERTED, {}, [], {})
    assert classified["unknownCalls"] == [SET_ITEM] and classified["externals"] == []
    (reason,) = proof.unproved_reasons(
        CONNECTION, "a.f", "s", {"Generated.SciGym"}, classified
    )
    assert reason.endswith(f"クレートが分からない: {SET_ITEM}")


def test_a_float_type_added_by_the_conversion_belongs_to_the_standard_library():
    classified = proof.classify_axioms(["sci_gym.F64"], [], CONVERTED, {}, [], {})
    assert classified["externals"] == [
        {"name": "sci_gym.F64", "rustName": "f64", "crate": "core"}
    ]
    assert classified["functions"] == [] and classified["standardLibrary"] == ["core"]


def test_a_crate_reached_only_through_others_is_counted_for_the_declared_one():
    crates = proof.direct_crates(METADATA)
    assert crates["rustls"]["through"] == ["ureq"]
    assert crates["ureq"]["through"] == ["ureq"] and "sci_gym" not in crates
    # md-5 のコードでの名前は、ライブラリの名前から決まる
    assert conversion.code_name({"name": "md-5", "targets": []}) == "md_5"
    named = {"name": "md-5", "targets": [{"kind": ["lib"], "name": "md5"}]}
    assert conversion.code_name(named) == "md5"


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


def test_only_the_theorem_of_a_proved_implementation_is_judged(monkeypatch):
    checks = [
        proof_check | {"unprovedReasons": reasons, "accepted": []}
        for proof_check, reasons in [
            ({"implementation": "ste.ste", "judgement": None}, []),
            ({"implementation": "ask.ask", "judgement": None}, ["sorry"]),
        ]
    ]
    monkeypatch.setattr(proof, "proof_checks", lambda sources, names: (checks, ["c 1"]))
    monkeypatch.setattr(
        verify_experiment.declared_specification,
        "implementations",
        lambda: {
            name: {"file": "src/ste.rs", "specification": "s"}
            for name in ("ste.ste", "ask.ask")
        },
    )
    monkeypatch.setattr(
        verify_experiment,
        "theorem_judgement",
        lambda source, check, model: {"verdict": source},
    )

    class Builder:
        code_sources = {"src/ste.rs": "rust"}

        def attempt(self, key, compute, fallback):
            return compute()

    judged, locked = verify_experiment.proof_checks(
        Builder(), ["ste.ste", "ask.ask"], "model"
    )
    assert [check["judgement"] for check in judged] == [{"verdict": "rust"}, None]
    assert locked == ["c 1"]
    assert verify_experiment.proof_checks(Builder(), [], "model") == ([], [])


def test_the_judge_reads_the_theorem_with_its_definitions_and_the_specification(
    monkeypatch,
):
    asked = {}

    def generate(model, instruction, question):
        asked["instruction"], asked["question"] = instruction, question
        return json.dumps(
            {"conversions": {"verdict": "fail", "reason": "ignores the sign"}}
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
    assert judgement["verdict"] == "fail"
    assert judgement["reason"] == "conversions: ignores the sign"
    assert asked["instruction"] == code_judge.THEOREM_INSTRUCTION
    for part in ("spec of ste.ste", "∀ x, …", "def value", "pub fn ste"):
        assert part in asked["question"]


def test_the_conversion_hides_only_the_accepted_functions_and_converts_again(
    monkeypatch, tmp_path
):
    judged: list[dict] = [
        {
            "verdict": pass_through.PROOF_NEEDED,
            "name": "c::run",
            "pattern": "crate::run",
            "file": "src/lib.rs",
            "lines": (1, 3),
            "found": [],
            "calls": [],
        },
        {
            "verdict": pass_through.ACCEPTED,
            "name": "c::pass",
            "pattern": "crate::pass",
            "file": "src/lib.rs",
            "lines": (5, 7),
            "found": [],
            "received": ["a"],
            "calls": [(6, "pyo3::set", ["a"])],
            "cause": [6],
        },
    ]
    runs = []

    def charon(crate, compiled, opaque, included):
        runs.append((opaque, included))
        compiled.write_text("{}", encoding="utf-8")

    def aeneas(crate, compiled, destination):
        assert compiled.name == "sci_gym.llbc"
        (destination / "SciGym.lean").write_text(
            "namespace sci_gym\ndef f (x : F64) : F64 := x\n", encoding="utf-8"
        )
        table: dict[str, list] = {kind: [] for kind in conversion.TABLE_KINDS}
        table["functions"] = [{"lean_name": "sci_gym.pass", "is_local": True}]
        (destination / conversion.NAME_TABLE).write_text(json.dumps(table))
        # 受け入れた関数を隠す前は、変換できない
        return len(runs) > 1, "[Error] no"

    monkeypatch.setattr(conversion.rust_tools, "charon", charon)
    monkeypatch.setattr(conversion.rust_tools, "aeneas", aeneas)
    monkeypatch.setattr(conversion.pass_through, "opened_types", lambda llbc: [])
    monkeypatch.setattr(conversion.pass_through, "judge", lambda llbc, log: judged)
    source = "// 1\n// 2\n// 3\n// 4\nfn pass() {\n    set()\n}\n"
    (tmp_path / "src").mkdir()
    (tmp_path / "src/lib.rs").write_text(source, encoding="utf-8")
    converted = conversion.convert(tmp_path, METADATA, tmp_path)
    # 外部のクレートは、いつも隠す。2 回目は、受け入れた関数も隠す
    hidden = ["md_5", "pyo3", "rustls", "ureq"]
    assert runs == [(hidden, []), ([*hidden, "crate::pass"], [])]
    assert converted["name"] == "sci_gym"
    assert converted["accepted"] == [
        {
            "file": "src/lib.rs",
            "lines": (5, 7),
            # LLM の判定に渡す、ファイルの中身と、関数の部分
            "source": source,
            "code": "fn pass() {\n    set()\n}",
            "rustName": "c::pass",
            "call": "pyo3::set(a)",
            "received": ["a"],
            "called": ["pyo3::set"],
            "passed": ["a"],
            "otherStatements": [],
        }
    ]
    assert converted["table"]["sci_gym.pass"][0] == "functions"
    # 小数の型は、名前だけの型として足す
    assert "namespace sci_gym\n\naxiom F64 : Type\n" in (
        tmp_path / "SciGym.lean"
    ).read_text(encoding="utf-8")
    # 受け入れられない関数が残れば、判定を付けて失敗する
    judged[1] = judged[1] | {"verdict": pass_through.SPLIT, "found": [(6, "分岐")]}
    runs.clear()
    monkeypatch.setattr(
        conversion.rust_tools, "aeneas", lambda *args: (False, "[Error] no")
    )
    with pytest.raises(RuntimeError, match="分けてください\tc::pass"):
        conversion.convert(tmp_path, METADATA, tmp_path)
    assert len(runs) == 1


def test_an_accepted_function_is_judged_even_before_the_theorem_is_proved(monkeypatch):
    accepted = {"name": "c.pass", "source": "whole file", "code": "fn pass() {}"}

    def check(name, functions, reasons):
        return {
            "implementation": name,
            "accepted": functions,
            "unprovedReasons": reasons,
            "judgement": "まだ",
        }

    checks = [
        check("give", [accepted], ["定理が無い"]),
        check("ste", [], []),
        check("broken", [accepted], []),
    ]
    monkeypatch.setattr(
        verify_experiment.proof, "proof_checks", lambda sources, names: (checks, [])
    )
    monkeypatch.setattr(
        verify_experiment.declared_specification,
        "implementations",
        lambda: {
            name: {"file": "src/a.rs", "specification": "s"}
            for name in ("give", "ste", "broken")
        },
    )
    asked = []

    def accepted_judgement(proof, function, connecting, model):
        asked.append((proof["implementation"], function["code"], connecting))
        if proof["implementation"] == "broken":
            raise OSError
        return {"verdict": "pass"}

    monkeypatch.setattr(verify_experiment, "accepted_judgement", accepted_judgement)
    monkeypatch.setattr(
        verify_experiment, "theorem_judgement", lambda *arguments: {"verdict": "pass"}
    )

    def attempt(key, compute, fallback):
        try:
            return compute()
        except OSError:
            return fallback

    builder = SimpleNamespace(
        attempt=attempt,
        code_sources={"src/a.rs": "a", "src/main.rs": "main"},
        connecting_path="src/main.rs",
    )
    (give, ste, broken), _ = verify_experiment.proof_checks(
        builder, ["give", "ste", "broken"], "m"
    )
    assert sorted(asked) == [
        ("broken", "fn pass() {}", "main"),
        ("give", "fn pass() {}", "main"),
    ]
    # ソースの中身は、記録に残さない
    assert give["accepted"] == [{"name": "c.pass", "judgement": {"verdict": "pass"}}]
    assert give["judgement"] == "まだ"
    assert ste["accepted"] == [] and ste["judgement"] == {"verdict": "pass"}
    assert broken["accepted"][0]["judgement"]["verdict"] == "inconclusive"
