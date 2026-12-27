"""宣言した仕様 S（入力と出力の型、構成）と、実装を読む。宣言への問い合わせ（declarations.answers）の Lean の出力から読む。
実装の実験コードは、宣言した commit のものを GitHub から読む（declared_code）。読んで渡すだけで、判定はしない。
"""

import json
import re
from pathlib import Path

from airas.verification import declarations

NAMESPACE = "Specifications."


def read_interfaces(lean_output: str, password: str) -> dict[str, dict]:
    """Lean の出力から、仕様ごとの入力と出力の型（JSON）を読む。合言葉の付いた行だけを読む。"""
    return {
        name.removeprefix(NAMESPACE): json.loads(value)
        for name, value in re.findall(
            rf"SPECIFICATION_INTERFACE {password} ([\w.]+) (\{{.*\}})$",
            lean_output,
            re.M,
        )
    }


def interfaces() -> dict[str, dict]:
    """宣言の中の仕様 S の、入力と出力の型。Lean が、別名をほどいて出す。"""
    output, password = declarations.answers()
    names = declarations.specification_names()
    found = read_interfaces(output, password)
    missing = [name for name in names if name not in found]
    if missing:
        raise ValueError(
            f"入力と出力の型が出ていない仕様がある: {missing}\n{output[-2000:]}"
        )
    return found


def read_configurations(lean_output: str, password: str) -> dict[str, dict]:
    """Lean の出力から、仕様ごとの構成（JSON）を読む。Lean が読めなかった仕様は、{"error": 理由}。合言葉の付いた行だけを読む。"""
    return {
        name.removeprefix(NAMESPACE): json.loads(rest)
        if rest.startswith("{")
        else {"error": rest.removeprefix("error").strip()}
        for name, rest in re.findall(
            rf"SPECIFICATION_CONFIGURATION {password} ([\w.]+) (.*)$", lean_output, re.M
        )
    }


def configurations() -> dict[str, dict]:
    """宣言の中の仕様 S の、構成の値。ライブラリの部品、並び、構造体の欄、ほかの値（表示の文字）に分けて、Lean が出す。"""
    output, password = declarations.answers()
    names = declarations.specification_names()
    found = read_configurations(output, password)
    missing = [name for name in names if name not in found]
    if missing:
        raise ValueError(f"構成が出ていない仕様がある: {missing}\n{output[-2000:]}")
    return found


def read_implementations(lean_output: str, password: str) -> dict[str, dict]:
    """Lean の出力から、実装の名前ごとの、ファイル（file）、入力の引数（inputs）、仕様の名前（specification）、証明が頼ってよいクレート（crates）、仕様の範囲の条件（ranges）を読む。合言葉の付いた行だけを読む。"""
    found: dict[str, dict] = {}
    for line in re.findall(
        rf"^DECLARED_IMPLEMENTATION {password} (.*)$", lean_output, re.M
    ):
        if not line.startswith("{"):
            raise ValueError(f"実装の宣言を読めない（{line}）")
        implementation = json.loads(line)
        name = implementation.pop("name")
        if found.setdefault(name, implementation) != implementation:
            raise ValueError(f"実装 {name} の宣言が 2 つあり、中身が違う")
    return found


def implementations() -> dict[str, dict]:
    """宣言の中の実装（DeclaredImplementation）。Lean が出す。"""
    return read_implementations(*declarations.answers())


def declared_code(
    sources: dict[str, str | None], implementation_name: str
) -> tuple[dict, str]:
    """宣言した実装の実験コード（path、ファイルの中の名前 name）、仕様の入力に当たる引数の名前（inputs）と、宣言した commit の、そのファイルの中身。
    sources は、記録の組み立てが読んだ、宣言した commit のファイル（assemble_record.Builder.read_code_sources）。"""
    implementation = implementations()[implementation_name]
    path = implementation["file"]
    prefix = f"{Path(path).stem}."
    if not implementation_name.startswith(prefix):
        raise ValueError(f"実装 {implementation_name} の名前が、{prefix} で始まらない")
    source = sources[path]
    if source is None:
        raise ValueError(f"宣言した commit に {path} が無い")
    return {
        "path": path,
        "name": implementation_name.removeprefix(prefix),
        "inputs": implementation["inputs"],
    }, source
