"""論文のビルドの workflow（build_paper.yml）の入口。

原稿の隣に、埋め込みの定義（values.tex）、埋め込んだ値の SHA-256（embedded.json）、開発用の版（review.tex と values_review.tex）を書く。
開発用の版は、文ごとに番号を振り、指す節が未検証のときと、木に無いときだけ、赤にする（真と偽は黒）。
"""

import json
from pathlib import Path

from airas.verification._shared.paper_markup import (
    declared_keys,
    embedded_keys,
    embedded_texts,
    node_verdicts,
    sentences,
    text_sha256,
)
from airas.verification.constants import DECLARED, JUDGEMENT, VALUES


def _tex(text: str) -> str:
    return "".join(
        {
            "\\": "\\textbackslash{}",
            "{": "\\{",
            "}": "\\}",
            "$": "\\$",
            "&": "\\&",
            "#": "\\#",
            "_": "\\_",
            "%": "\\%",
        }.get(character, character)
        for character in text
    )


def build(source_path: str) -> None:
    """埋め込みの定義と、埋め込んだ値と、開発用の版を書く。"""
    source_file = Path(source_path)
    source = source_file.read_text(encoding="utf-8")
    values = json.loads(VALUES.read_text(encoding="utf-8"))
    declared = (
        json.loads(DECLARED.read_text(encoding="utf-8"))
        if declared_keys(source) or any(digits for digits, _ in embedded_keys(source))
        else {}
    )
    verdicts = node_verdicts(json.loads(JUDGEMENT.read_text(encoding="utf-8")))
    texts = embedded_texts(source, values, declared)
    definitions = [
        "\\newcommand{\\val}[2][]{\\csname val:#1:#2\\endcsname}",
        "\\newcommand{\\decl}[1]{\\csname decl:#1\\endcsname}",
    ]
    definitions += [
        f"\\expandafter\\def\\csname {name}\\endcsname{{{_tex(text)}}}"
        for name, text in texts.items()
    ]
    (source_file.parent / "values.tex").write_text(
        "\n".join(
            definitions
            + ["\\newcommand{\\target}[2]{#2}", "\\newcommand{\\negtarget}[2]{#2}"]
        )
        + "\n",
        encoding="utf-8",
    )
    review = definitions + [
        "\\usepackage[dvipdfmx]{color}",
        "\\newcounter{sentence}",
        "\\newcommand{\\target}[2]{\\stepcounter{sentence}{\\color{\\csname color@#1\\endcsname}#2}\\textsuperscript{\\tiny\\thesentence}}",
        "\\let\\negtarget\\target",
    ]
    review += [
        f"\\expandafter\\def\\csname color@{node}\\endcsname{{{'black' if verdict in ('true', 'false') else 'red'}}}"
        for node, verdict in verdicts.items()
    ]
    review += [
        f"\\expandafter\\def\\csname color@{node}\\endcsname{{red}}"
        for _, node, _ in sentences(source)
        if node not in verdicts
    ]
    (source_file.parent / "values_review.tex").write_text(
        "\n".join(review) + "\n", encoding="utf-8"
    )
    (source_file.parent / "review.tex").write_text(
        source.replace("\\input{values}", "\\input{values_review}"), encoding="utf-8"
    )
    (source_file.parent / "embedded.json").write_text(
        json.dumps(
            [[key, text_sha256(text)] for key, text in texts.items()],
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
