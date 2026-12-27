"""実験リポジトリの宣言（verification/lean/Declarations.lean）と主張（verification/lean/TargetClaims.lean）を読む。

仕様 S は、Declarations.lean の namespace Specifications の中に置く。宣言した実験コードの commit は、`def declaredCommit : String := "<commit>"`。
"""

import functools
import json
import re
import secrets
import shutil
import threading
from pathlib import Path

from airas.infra import lake
from airas.verification.constants import (
    DECLARATIONS,
    LEAN,
    RELIABILITY_CONDITIONS,
    TARGET_CLAIMS,
)

# 検証機構が持ち、実験リポジトリの verification/lean に写す Lean のファイル（写し先のパス → 元のファイル）
MECHANISM_FILES = {
    path.relative_to(RELIABILITY_CONDITIONS): path
    for path in sorted(RELIABILITY_CONDITIONS.rglob("*.lean"))
} | {
    Path("ProveTree.lean"): Path(__file__).parent
    / "verifiers"
    / "lean"
    / "ProveTree.lean"
}
# 仕様の定義。正本の書き方は決めないので、名前と「: Specification :=」の間の引数は、どんな形でもよい
SPECIFICATION = re.compile(
    r"^\s*(?:noncomputable\s+)?def\s+(\w+)(?:(?!:=|=>|\n\s*\n)[\s\S])*?:\s*Specification\s*:=",
    re.M,
)
ENTRY = re.compile(r"^def (\w+) : DeclaredEntry\b", re.M)
# 宣言への問い合わせのコマンド（仕様 S の 3 つ、実装の #print_implementations、宣言の値の #declared）
SPECIFICATION_COMMANDS = (
    Path(__file__).parent / "_shared" / "declared_specification.lean"
)
SPECIFICATION_QUERIES = (
    "check_specification",
    "print_interface",
    "print_configuration",
)
# 宣言の値を問い合わせる型と、出す欄（JSON の名前 → 宣言の欄）
DECLARED_VALUE_FIELDS = {
    "DeclaredInteraction": {
        "function": "implementation.name",
        "environment": "environmentArgument",
        "inputs": "inputsArgument",
    },
    "DeclaredInference": {"function": "implementation.name"},
    "DeclaredTraining": {"function": "implementation.name", "epoch": "epochFunction"},
}
ENTRY_JSON = """def entryJson (e : DeclaredEntry) : Lean.Json :=
  Lean.Json.mkObj [("location", e.location), ("content", e.content), ("meaning", Lean.toJson e.meaning),
    ("isCode", Lean.toJson (decide (e.kind = EntryKind.code)))]"""
_ASKING = threading.Lock()


def write_mechanism_files() -> None:
    """辞書とコードの仕様のテンプレートを、verification/lean に写す。宣言のファイルが import する。"""
    for destination, source in MECHANISM_FILES.items():
        (LEAN / destination).parent.mkdir(exist_ok=True)
        shutil.copyfile(source, LEAN / destination)


def declaration_files() -> list[Path]:
    """宣言と主張と、そこから import する、研究が書いた Lean のファイル（仕様の正本など）。検証機構が写すファイルは除く。"""
    files = [DECLARATIONS, TARGET_CLAIMS]
    for path in files:
        for module in re.findall(
            r"^import ([\w.]+)", path.read_text(encoding="utf-8"), re.M
        ):
            relative = Path(*module.split(".")).with_suffix(".lean")
            imported = LEAN / relative
            if (
                relative not in MECHANISM_FILES
                and imported not in files
                and imported.is_file()
            ):
                files.append(imported)
    return files


def _text() -> str:
    return DECLARATIONS.read_text(encoding="utf-8")


def declared_commit() -> str:
    """宣言した、実験コードの commit。"""
    return re.search(r'def declaredCommit : String := "([0-9a-f]{40})"', _text()).group(
        1
    )


def named_functions() -> list[str]:
    """宣言と主張に、名前（"ファイル.関数" か、クレートの関数の Rust での名前 "クレート::関数"）が書いてある関数。"""
    text = _text() + TARGET_CLAIMS.read_text(encoding="utf-8")
    return sorted(set(re.findall(r'"([A-Za-z_]\w*(?:(?:\.|::)[\w{}]+)+)"', text)))


def library_names() -> list[str]:
    """仕様 S が、名前で指しているライブラリの部品（`axiom Library.<ライブラリでの名前>`）。"""
    return sorted(set(re.findall(r"^axiom Library\.([\w.]+)", _text(), re.M)))


def specification_names() -> list[str]:
    """仕様 S の名前（Specification の定義）。"""
    return SPECIFICATION.findall(_text())


def specification_text(name: str) -> str:
    """仕様 name の文。namespace Specifications の中身から、ほかの仕様の定義を除いたもの（ライブラリの部品、型、その仕様）と、その前に、宣言が import する、研究が書いた Lean のファイル（仕様の正本など）。"""
    section = re.search(
        r"^namespace Specifications\n(.*?)^end Specifications", _text(), re.M | re.S
    ).group(1)
    blocks = [block.strip() for block in section.split("\n\n") if block.strip()]
    imported = [
        path.read_text(encoding="utf-8").strip()
        for path in declaration_files()
        if path not in (DECLARATIONS, TARGET_CLAIMS)
    ]
    return "\n\n".join(
        imported
        + [
            block
            for block in blocks
            if (found := SPECIFICATION.search(block)) is None or found.group(1) == name
        ]
    )


def declared_call(name: str) -> str:
    """実装 name の宣言（`name := "<name>"`）を含む定義。同じ実装を 2 か所で宣言していれば、どちらも。"""
    found = [
        block.strip() for block in _text().split("\n\n") if f'name := "{name}"' in block
    ]
    if not found:
        raise ValueError(f"実装 {name} の宣言の定義を読めない")
    return "\n\n".join(found)


def _names(type_name: str) -> list[str]:
    return re.findall(rf"^def (\w+) : {type_name} :=", _text(), re.M)


def _json_line(tag: str, password: str, values: str) -> str:
    return f'#eval IO.println ("{tag} {password} " ++ ({values}).compress)'


def answers() -> tuple[str, str]:
    """宣言への問い合わせを、1 本の Lean でまとめて動かした出力と、その合言葉。最初の 1 回だけ Lean を動かし、ほかはそれを使う。
    問い合わせは、仕様 S の検査・型・構成と、実装（_shared/declared_specification.lean）、宣言の値（DECLARED_VALUE_FIELDS）、文献の記載、#declared。
    どの行にも、その場で作る合言葉を付け、読む側は合言葉の付いた行だけを読む（宣言のファイルが出す行は読まない）。"""
    with _ASKING:
        return _answers()


@functools.cache
def _answers() -> tuple[str, str]:
    password = secrets.token_hex(16)
    lines = [
        f'#{query} "{password}" Specifications.{name}'
        for name in specification_names()
        for query in SPECIFICATION_QUERIES
    ]
    for type_name, fields in DECLARED_VALUE_FIELDS.items():
        if names := _names(type_name):
            shown = ", ".join(
                "Lean.Json.mkObj ["
                + ", ".join(
                    f'("{key}", Lean.toJson {name}.{field})'
                    for key, field in fields.items()
                )
                + "]"
                for name in names
            )
            lines.append(
                _json_line(
                    f"DECLARED_VALUES.{type_name}",
                    password,
                    f"Lean.Json.arr #[{shown}]",
                )
            )
    if entries := ENTRY.findall(_text()):
        shown = ", ".join(f"entryJson {name}" for name in entries)
        lines.append(
            _json_line("DECLARED_ENTRIES", password, f"Lean.Json.arr #[{shown}]")
        )
    lines += [
        f'#print_implementations "{password}" Declarations',
        f'#declared "{password}" Declarations',
    ]
    path = LEAN / "DeclaredValues.lean"
    path.write_text(
        "import Lean\nimport CodeSpecificationTemplate\nimport Declarations\n\n"
        + SPECIFICATION_COMMANDS.read_text(encoding="utf-8").strip()
        + f"\n\nopen MlReliabilityConditions\n\n{ENTRY_JSON}\n\n"
        + "\n".join(lines)
        + "\n",
        encoding="utf-8",
    )
    lake.build(LEAN, "Declarations")
    try:
        output = lake.run_lean_file(LEAN, path.name).stdout
    finally:
        path.unlink()
    # 問い合わせのコマンドが動かなかったときは、行が出ないだけで、読む側からは「宣言が無い」に見える
    if errors := re.findall(
        rf"^{re.escape(path.name)}:\d+:\d+: error: .*$", output, re.M
    ):
        raise ValueError("宣言への問い合わせが失敗した\n" + "\n".join(errors))
    return output, password


def tagged(tag: str) -> str:
    """answers() の出力の、印 tag と合言葉の付いた 1 行の残り。行が無ければ、Lean の出力の終わりを添えて止める。"""
    output, password = answers()
    found = re.search(rf"^{re.escape(tag)} {password} (.*)$", output, re.M)
    if found is None:
        raise ValueError(f"Lean の出力に {tag} の行が無い\n{output[-2000:]}")
    return found.group(1)


def declared() -> dict:
    """宣言（Declarations.lean）の、名前空間の外にある値の定義の、名前 → 値（論文の \\decl{鍵} が引く）。answers() の #declared の結果。"""
    return json.loads(tagged("DECLARED"))


def declared_values(type_name: str) -> list[dict]:
    """型 type_name の宣言（`def <名前> : <型> :=`）ごとの、欄（DECLARED_VALUE_FIELDS）の値。answers() の Lean が JSON で出す。"""
    if not _names(type_name):
        return []
    return json.loads(tagged(f"DECLARED_VALUES.{type_name}"))
