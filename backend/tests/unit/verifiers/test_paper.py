import json

from airas.verification._shared import paper_markup
from airas.verification.entrypoints import build_paper
from airas.verification.observation_and_record.record import paper
from airas.verification.verifiers.llm_as_a_judge.paper import condition_definitions

SOURCE = r"""\documentclass{article}
\input{values}
\begin{abstract}
\target{T0/T1}{要旨の文。}
\end{abstract}
\begin{document}
\section{はじめに}
\target{T0/T6}{提案の平均は \val{outputs.meanProposed.0} である。}% メモ 12
\negtarget{T0}{主張は成り立たない。}
余った文。
\begin{thebibliography}{9}
\bibitem{a} 文献 2025.
\end{thebibliography}
\end{document}
"""


def test_sentences_and_checks():
    assert paper_markup.sentences(SOURCE)[0] == ("要旨の文。", "T0/T1", False)
    assert paper_markup.sentences(SOURCE)[1:] == [
        ("提案の平均は \\val{outputs.meanProposed.0} である。", "T0/T6", False),
        ("主張は成り立たない。", "T0", True),
    ]
    assert paper.unpointed_sentences(SOURCE) == ["余った文"]
    assert paper.written_numbers(SOURCE) == []
    assert paper.written_numbers(SOURCE.replace("である", "で 3 である")) == ["3"]


def test_value_text_and_node_paths():
    values = {
        "outputs": [["meanProposed", ["423955703367643/625000000000000"]]],
        "server": {"contextLength": 8192},
    }
    assert paper_markup.value_text(values, "outputs.meanProposed.0") == "0.6783"
    assert paper_markup.value_text(values, "server.contextLength") == "8192"
    tree = {
        "name": "T0",
        "kind": "T",
        "verdict": "false",
        "children": [
            {"name": "R", "kind": "C", "verdict": "true", "children": []},
            {"name": "R", "kind": "C", "verdict": "false", "children": []},
            {"name": "x", "kind": "R", "verdict": "true", "children": []},
        ],
    }
    assert paper_markup.node_verdicts(tree) == {
        "T0": "false",
        "T0/R": "true",
        "T0/R[2]": "false",
    }


def test_node_paths_reach_claims_under_an_unnamed_formula():
    """名前の無い式の節（「または」などで項を分けたもの）の下の C は、上の T の下のものとして数える。"""
    tree = {
        "name": "T0",
        "kind": "T",
        "verdict": "true",
        "children": [
            {
                "name": "c1 record ∨ c2 record",
                "kind": "math",
                "verdict": "true",
                "children": [
                    {"name": "c1", "kind": "C", "verdict": "true", "children": []},
                    {"name": "c2", "kind": "C", "verdict": "false", "children": []},
                ],
            },
        ],
    }
    assert paper_markup.node_verdicts(tree) == {
        "T0": "true",
        "T0/c1": "true",
        "T0/c2": "false",
    }


def test_tree_definitions():
    tree = {
        "name": "T0",
        "kind": "T",
        "children": [
            {
                "name": "c1",
                "kind": "C",
                "definition": "C_CallsLlm",
                "children": [{"name": "R0", "kind": "R", "children": []}],
            },
            {
                "name": "T1",
                "kind": "T",
                "children": [
                    {
                        "name": "c2",
                        "kind": "C",
                        "definition": "C_WritesPaper",
                        "children": [],
                    }
                ],
            },
        ],
    }
    assert paper.tree_definitions(tree) == {"C_CallsLlm", "C_WritesPaper"}


def test_condition_definitions():
    text = condition_definitions({"C_WritesPaper", "C_CallsLlm"})
    assert (
        text.startswith("C_CallsLlm: ")
        and "\nC_WritesPaper: 判定の結果 judgement" in text
    )


def test_embedded_keys_skip_comments():
    assert paper_markup.embedded_keys(SOURCE.replace("% メモ 12", "% \\val{鍵}")) == [
        ("", "outputs.meanProposed.0")
    ]


def test_an_integer_with_declared_digits_is_shown_as_a_decimal():
    source = SOURCE.replace("\\val{", "\\val[metricDigits]{")
    assert paper_markup.embedded_texts(
        source,
        {"outputs": [["meanProposed", ["333333333333333333"]]]},
        {"metricDigits": 18},
    ) == {"val:metricDigits:outputs.meanProposed.0": "0.3333"}
    assert paper.written_numbers(source) == []


def test_lean_without_comments():
    text = '/-! 説明 /- 入れ子 -/ -/\nimport X\n-- 行の説明\ndef a : String := "x -- y /- z -/" -- 後ろ\n/-- 説明 -/\nabbrev b (s : String) : Prop := s = "\\"--"\n'
    assert (
        paper.lean_without_comments(text)
        == 'import X\n\ndef a : String := "x -- y /- z -/" \n\nabbrev b (s : String) : Prop := s = "\\"--"\n'
    )


def test_declared_values_build(tmp_path, monkeypatch):
    source = SOURCE.replace(
        "である。}",
        "で、版は \\decl{model.revision}、numpy は \\decl{code.dependencies.numpy}、上限は \\decl{limits.1} である。}",
    )
    source = source.replace(
        "\\end{abstract}", "\\target{T9}{木に無い節。}\n\\end{abstract}"
    )
    assert paper_markup.declared_keys(source) == [
        "code.dependencies.numpy",
        "limits.1",
        "model.revision",
    ]
    assert paper.written_numbers(source) == []
    values, declared = tmp_path / "values.json", tmp_path / "declared.json"
    values.write_text('{"outputs": [["meanProposed", ["1/2"]]]}')
    declared.write_text(
        '{"model": {"revision": "7fb38b9e"}, "code": {"dependencies": [["numpy", "1.26.4"]]}, "limits": [3, 5]}'
    )
    judgement = tmp_path / "judgement.json"
    judgement.write_text(
        '{"name": "T0", "kind": "T", "verdict": "false", "children": ['
        '{"name": "T1", "kind": "T", "verdict": "true", "children": []}, {"name": "T6", "kind": "T", "verdict": "false", "children": []}]}'
    )
    monkeypatch.setattr(build_paper, "VALUES", values)
    monkeypatch.setattr(build_paper, "DECLARED", declared)
    monkeypatch.setattr(build_paper, "JUDGEMENT", judgement)
    (tmp_path / "main.tex").write_text(source, encoding="utf-8")
    build_paper.build(str(tmp_path / "main.tex"))
    definitions = (tmp_path / "values.tex").read_text(encoding="utf-8")
    assert (
        "\\csname decl:model.revision\\endcsname{7fb38b9e}" in definitions
        and "\\csname val::outputs.meanProposed.0\\endcsname{0.5000}" in definitions
    )
    assert (
        "\\csname decl:limits.1\\endcsname{5}" in definitions
        and "\\csname decl:code.dependencies.numpy\\endcsname{1.26.4}" in definitions
    )
    embedded = json.loads((tmp_path / "embedded.json").read_text(encoding="utf-8"))
    assert [name for name, _ in embedded] == [
        "val::outputs.meanProposed.0",
        "decl:code.dependencies.numpy",
        "decl:limits.1",
        "decl:model.revision",
    ]
    assert embedded == [
        [name, paper_markup.text_sha256(text)]
        for name, text in paper_markup.embedded_texts(
            source, json.loads(values.read_text()), json.loads(declared.read_text())
        ).items()
    ]
    review = (tmp_path / "values_review.tex").read_text(encoding="utf-8")
    # 開発用の版は、真も偽も黒。木に無い節だけ赤
    assert (
        "\\csname color@T0/T6\\endcsname{black}" in review
        and "\\csname color@T0\\endcsname{black}" in review
    )
    assert "\\csname color@T9\\endcsname{red}" in review


def test_unbound_declared_values():
    claims = """-- モデル model をダウンロードする（servedModel はここに書いても数えない）
def c5 (record : Record) : Prop := C_DownloadsModel record model (modelFileOf record model.location)

def c8 (record : Record) : Prop :=
  C_CallsLlm record (writtenOf record proposed.function.name) llmP servedModel settings

def T1 (record : Record) : Prop := c5 record ∧ c8 record
"""
    tree = {
        "name": "T0",
        "kind": "T",
        "verdict": "true",
        "children": [
            {
                "name": "T1",
                "kind": "T",
                "verdict": "true",
                "children": [
                    {
                        "name": "c5",
                        "kind": "C",
                        "verdict": "true",
                        "children": [
                            {
                                "name": "R1",
                                "kind": "R",
                                "verdict": "true",
                                "children": [],
                            }
                        ],
                    },
                    {"name": "c8", "kind": "C", "verdict": "true", "children": []},
                ],
            },
            {"name": "c5", "kind": "C", "verdict": "true", "children": []},
        ],
    }
    pointed = [
        ("版は \\decl{model.revision}。", "T0/T1/c5", False),
        ("モデルは \\decl{servedModel}。", "T0/T1/c5", False),
        (
            "モデルは \\decl{servedModel}、設定は \\decl{settings.seed}。",
            "T0/T1",
            False,
        ),
        ("\\decl{model.location}。", "T0/c5", False),
        ("関数は \\decl{function.name}。", "T0/T1/c8", False),
        ("\\decl{model.revision}。", "T9", False),
    ]
    assert paper.unbound_declared_values(pointed, tree, claims) == [
        ("モデルは \\decl{servedModel}。", "servedModel"),
        ("関数は \\decl{function.name}。", "function.name"),
        ("\\decl{model.revision}。", "model.revision"),
    ]
