"""Rust のクレートを、Lean に変換する。convert_and_prove の workflow（convert_rust）と、検証の変換し直し（proof.py）が、同じ変換をする。

1. 外部のクレート（Cargo.lock にあるもの）は、中身を見ない設定にして、Charon で読む。外部の関数と型は、Lean では、名前と型だけになる。
   自作のコードが、組み立てるか、欄に触る外部の型は、中身を見る。
2. Aeneas で Lean に変換する。変換できない自作の関数があれば、関数ごとに判定する（pass_through.py）。
3. 受け入れる関数（変換できない外部の関数の呼び出しを、切り出したもの）だけを、中身を見ない設定にして、もう一度変換する。
   それでも変換できない関数が残れば、失敗にして、判定を理由に付ける。
"""

import json
import re
import tempfile
from pathlib import Path

from airas.infra import rust_tools
from airas.verification.constants import GENERATED_MODULE, LEAN
from airas.verification.verifiers.formalization_faithfulness import pass_through

# Aeneas の Lean のライブラリに無い、小数の型
FLOATS = ("F32", "F64")
NAME_TABLE = "translation.json"
TABLE_KINDS = ("functions", "types", "globals", "trait_decls", "trait_impls")


def code_name(package: dict) -> str:
    """クレートの、コードでの名前（ライブラリの名前。md-5 は md5）。"""
    for target in package.get("targets", []):
        if {"lib", "rlib", "dylib", "cdylib", "proc-macro"} & set(target["kind"]):
            return target["name"].replace("-", "_")
    return package["name"].replace("-", "_")


def root_package(metadata: dict) -> dict:
    root = metadata["resolve"]["root"]
    return next(package for package in metadata["packages"] if package["id"] == root)


def _add_float_types(file: Path, name: str) -> None:
    """変換した Lean が使う小数の型を、名前だけの型として足す。"""
    text = file.read_text(encoding="utf-8")
    used = [
        float_type for float_type in FLOATS if re.search(rf"\b{float_type}\b", text)
    ]
    if used:
        opening = f"namespace {name}\n"
        added = "".join(f"\naxiom {float_type} : Type\n" for float_type in used)
        file.write_text(text.replace(opening, opening + added, 1), encoding="utf-8")


def _source(file: Path, lines: tuple[int, int]) -> dict:
    source = file.read_text(encoding="utf-8")
    begin, end = lines
    return {
        "source": source,
        "code": "\n".join(source.splitlines()[begin - 1 : end]),
    }


def convert(crate: Path, metadata: dict, destination: Path) -> dict:
    """クレート（cargo metadata が metadata）を Lean に変換して、フォルダ destination に書き、次を返す。変換できない関数が残れば、失敗する。
    name: クレートのコードでの名前、judged: 自作の関数ごとの判定、
    accepted: 証明せずに受け入れた関数（file、lines と、LLM の判定に渡す source（ファイルの中身）と code（関数の部分）と、証明の記録に入れる値）、externC: 自作の宣言で呼ぶ外部の C の関数の場所（file、lines）、
    methods: 自作の trait の実装のメソッド（accepted と同じ形に、trait（trait の名前）を足したもの）、
    table: Lean での名前 → （種類、名前の表の行）。"""
    name = code_name(root_package(metadata))
    hidden = sorted(
        {code_name(p) for p in metadata["packages"] if p["source"] is not None}
    )
    with tempfile.TemporaryDirectory() as temporary:
        # Lean のファイルの名前は、Charon の出力のファイルの名前から決まる
        compiled = Path(temporary).resolve() / f"{name}.llbc"

        def read(opaque: list[str], included: list[str]) -> dict:
            rust_tools.charon(crate, compiled, hidden + opaque, included)
            return json.loads(compiled.read_text(encoding="utf-8"))

        llbc = read([], [])
        included = pass_through.opened_types(llbc)
        if included:
            llbc = read([], included)
        converted, log = rust_tools.aeneas(crate, compiled, destination)
        # すべて変換できたときは、ログの警告を、失敗の原因として読まない
        judged = pass_through.judge(llbc, "" if converted else log)
        accepted = [r for r in judged if r["verdict"] == pass_through.ACCEPTED]
        if accepted:
            read([r["pattern"] for r in accepted], included)
            converted, log = rust_tools.aeneas(crate, compiled, destination)
    if not converted:
        unconverted = [r for r in judged if r["verdict"] != pass_through.PROOF_NEEDED]
        raise RuntimeError(
            "Aeneas が変換できない関数がある:\n"
            f"{pass_through.report(unconverted)}\n{rust_tools.readable(log)}"
        )
    for file in destination.glob("*.lean"):
        _add_float_types(file, name)
    names = json.loads((destination / NAME_TABLE).read_text(encoding="utf-8"))
    return {
        "name": name,
        "judged": judged,
        "accepted": [
            {"file": r["file"], "lines": r["lines"]}
            | _source(crate / r["file"], r["lines"])
            | pass_through.accepted_function(r)
            for r in accepted
        ],
        "methods": [
            {"file": r["file"], "lines": r["lines"], "trait": r["trait"]}
            | _source(crate / r["file"], r["lines"])
            | r["passes"]
            for r in judged
            if "trait" in r
        ],
        "externC": [
            (r["file"], r["lines"])
            for r in judged
            if r["verdict"] == pass_through.EXTERN
        ],
        "table": {
            entry["lean_name"]: (kind, entry)
            for kind in TABLE_KINDS
            for entry in names[kind]
        },
    }


def convert_rust() -> None:
    """convert_and_prove の workflow の入口。リポジトリの一番上のクレートを Lean に変換して、verification/lean/Generated に書き、自作の関数ごとの判定を出す。"""
    crate = Path(".").resolve()
    destination = (LEAN / GENERATED_MODULE).resolve()
    converted = convert(crate, rust_tools.metadata(crate), destination)
    (destination / NAME_TABLE).unlink()
    print(pass_through.report(converted["judged"]))
