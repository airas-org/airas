"""宣言した仕様 S を読む。入力と出力の型、範囲、構成、location は、宣言への問い合わせ（declarations.answers）の Lean の出力から読む。
仕様が指す実験コードは、宣言した commit のものを GitHub から読む（declared_code）。読んで渡すだけで、判定はしない。
"""

import json
import re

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


def read_ranges(lean_output: str, password: str) -> dict[str, dict]:
    """Lean の出力から、仕様ごとの範囲の条件（JSON）を読む。Lean が読めなかった仕様は、{"error": 理由}。合言葉の付いた行だけを読む。"""
    return {
        name.removeprefix(NAMESPACE): json.loads(rest)
        if rest.startswith("{")
        else {"error": rest.removeprefix("error").strip()}
        for name, rest in re.findall(
            rf"SPECIFICATION_RANGES {password} ([\w.]+) (.*)$", lean_output, re.M
        )
    }


def ranges() -> dict[str, dict]:
    """宣言の中の仕様 S の、入力と出力の範囲を、∧ で分けた条件。Lean が出す。

    入力の変数の名前は、location の inputs の名前（Lean が location から読む）。location を読めない仕様は、{"error": 理由}。"""
    output, password = declarations.answers()
    names = declarations.specification_names()
    found = read_ranges(output, password)
    missing = [name for name in names if name not in found]
    if missing:
        raise ValueError(f"範囲が出ていない仕様がある: {missing}\n{output[-2000:]}")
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


def read_locations(lean_output: str, password: str) -> dict[str, dict]:
    """Lean の出力から、仕様ごとの location（実験コードの file と function）を読む。Lean が読めなかった仕様は、{"error": 理由}。合言葉の付いた行だけを読む。"""
    return {
        name.removeprefix(NAMESPACE): json.loads(rest)
        if rest.startswith("{")
        else {"error": rest.removeprefix("error").strip()}
        for name, rest in re.findall(
            rf"SPECIFICATION_LOCATION {password} ([\w.]+) (.*)$", lean_output, re.M
        )
    }


def locations() -> dict[str, dict]:
    """宣言の中の仕様 S の、location（実験コードの場所）。Lean が出す。"""
    output, password = declarations.answers()
    names = declarations.specification_names()
    found = read_locations(output, password)
    missing = [name for name in names if name not in found]
    if missing:
        raise ValueError(
            f"location が出ていない仕様がある: {missing}\n{output[-2000:]}"
        )
    return found


def declared_code(
    sources: dict[str, str | None], specification_name: str
) -> tuple[dict, str]:
    """仕様の location が指す実験コード（path、name）、仕様の入力に当たる引数の名前（inputs）と、宣言した commit の、そのファイルの中身。
    sources は、記録の組み立てが読んだ、宣言した commit のファイル（assemble_record.Builder.read_code_sources）。"""
    location = locations()[specification_name]
    if "error" in location:
        raise ValueError(
            f"Lean で、仕様 {specification_name} の location を読めない（{location['error']}）"
        )
    source = sources[location["file"]]
    if source is None:
        raise ValueError(f"宣言した commit に {location['file']} が無い")
    return {
        "path": location["file"],
        "name": location["function"],
        "inputs": location["inputs"],
    }, source
