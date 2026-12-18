"""宣言した仕様 S を読む。入力と出力の型、範囲、構成、振る舞いは、Lean に問い合わせる。
仕様が指す実験コードは、宣言した commit のものを GitHub から読む（declared_code）。読んで渡すだけで、判定はしない。
"""

import functools
import json
import re
import secrets
import threading
from pathlib import Path

from airas.infra import lake
from airas.verification import declarations
from airas.verification.constants import LEAN

NAMESPACE = "Specifications."
CHECK_COMMANDS = Path(__file__).with_suffix(".lean")


_LEAN = threading.RLock()


def lean_cache(function):
    """Lean に問い合わせた結果のキャッシュ。仕様の検査は同時に回すので、最初の 1 回だけ Lean を動かし、ほかはそれを待って使う
    （同じ検査のファイルを、いくつもの Lean で取り合わない）。"""
    cached = functools.cache(function)

    @functools.wraps(function)
    def locked():
        with _LEAN:
            return cached()

    return locked


def ask_lean(lines: list[str]) -> str:
    """宣言をビルドし、検査の命令と、その呼び出しを、Lean に通した出力。"""
    lake.build(LEAN, "Declarations")
    path = LEAN / "SpecificationChecks.lean"
    path.write_text(
        "import Lean\nimport CodeSpecificationTemplate\nimport Declarations\n\n"
        + CHECK_COMMANDS.read_text(encoding="utf-8").strip()
        + "\n\n"
        + "\n".join(lines)
        + "\n",
        encoding="utf-8",
    )
    output = lake.run_lean_file(LEAN, path.name).stdout
    path.unlink()
    return output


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


@lean_cache
def interfaces() -> dict[str, dict]:
    """宣言の中の仕様 S の、入力と出力の型。Lean が、別名をほどいて出す。"""
    password = secrets.token_hex(16)
    names = declarations.specification_names()
    output = ask_lean(
        [f'#print_interface "{password}" {NAMESPACE}{name}' for name in names]
    )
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


@lean_cache
def ranges() -> dict[str, dict]:
    """宣言の中の仕様 S の、入力と出力の範囲を、∧ で分けた条件。Lean が出す。

    入力の変数の名前は、振る舞いの inputs の名前にする。振る舞いを読めない仕様は、出さない。"""
    password = secrets.token_hex(16)
    inputs = {
        name: behavior["inputs"]
        for name, behavior in behaviors().items()
        if "error" not in behavior
    }
    lines = [
        f'#print_ranges "{password}" {NAMESPACE}{name} '
        + " ".join(f"«{argument}»" for argument in arguments)
        for name, arguments in inputs.items()
    ]
    output = ask_lean(lines)
    found = read_ranges(output, password)
    missing = [name for name in inputs if name not in found]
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


@lean_cache
def configurations() -> dict[str, dict]:
    """宣言の中の仕様 S の、構成の値。ライブラリの部品、並び、構造体の欄、ほかの値（表示の文字）に分けて、Lean が出す。"""
    password = secrets.token_hex(16)
    names = declarations.specification_names()
    output = ask_lean(
        [f'#print_configuration "{password}" {NAMESPACE}{name}' for name in names]
    )
    found = read_configurations(output, password)
    missing = [name for name in names if name not in found]
    if missing:
        raise ValueError(f"構成が出ていない仕様がある: {missing}\n{output[-2000:]}")
    return found


def read_behaviors(lean_output: str, password: str) -> dict[str, dict]:
    """Lean の出力から、仕様ごとの振る舞い（実験コードの file と function）を読む。Lean が読めなかった仕様は、{"error": 理由}。合言葉の付いた行だけを読む。"""
    return {
        name.removeprefix(NAMESPACE): json.loads(rest)
        if rest.startswith("{")
        else {"error": rest.removeprefix("error").strip()}
        for name, rest in re.findall(
            rf"SPECIFICATION_BEHAVIOR {password} ([\w.]+) (.*)$", lean_output, re.M
        )
    }


@lean_cache
def behaviors() -> dict[str, dict]:
    """宣言の中の仕様 S の、振る舞い（実験コードの場所）。Lean が出す。"""
    password = secrets.token_hex(16)
    names = declarations.specification_names()
    output = ask_lean(
        [f'#print_behavior "{password}" {NAMESPACE}{name}' for name in names]
    )
    found = read_behaviors(output, password)
    missing = [name for name in names if name not in found]
    if missing:
        raise ValueError(f"振る舞いが出ていない仕様がある: {missing}\n{output[-2000:]}")
    return found


def declared_code(
    sources: dict[str, str | None], specification_name: str
) -> tuple[dict, str]:
    """仕様の振る舞いが指す実験コード（path、name）、仕様の入力に当たる引数の名前（inputs）と、宣言した commit の、そのファイルの中身。
    sources は、記録の組み立てが読んだ、宣言した commit のファイル（assemble_record.Builder.read_code_sources）。"""
    behavior = behaviors()[specification_name]
    if "error" in behavior:
        raise ValueError(
            f"Lean で、仕様 {specification_name} の振る舞いを読めない（{behavior['error']}）"
        )
    source = sources[behavior["file"]]
    if source is None:
        raise ValueError(f"宣言した commit に {behavior['file']} が無い")
    return {
        "path": behavior["file"],
        "name": behavior["function"],
        "inputs": behavior["inputs"],
    }, source
