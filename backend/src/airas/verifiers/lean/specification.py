"""仕様 S の検査。対象 X の仕様 S が、テンプレートの欄を、すべて定義しているかを見る。

検査 1: 仕様が、テンプレートの型の定義として、Lean を通る（宣言のファイルがビルドできなければ、検査は止まる）
検査 2: 仕様が頼る、中身の無い宣言は、Library の下のものだけである
検査 3: Library の下の名前は、実験の環境の、宣言したライブラリにある（実験の実行のときに調べて、artifact に記録したものを読む）
"""

import json
import re
import secrets

from .. import declarations
from ..constants import LIBRARY_NAMES_FILE
from ..shared import github
from ..shared.declared_specification import NAMESPACE, ask_lean, lean_cache

LIBRARY_PREFIX = NAMESPACE + "Library."


def _items(text: str) -> list[str]:
    return [item for item in text.split(",") if item]


def read_checks(lean_output: str, password: str) -> dict[str, dict]:
    """Lean の出力から、検査の行を読む。合言葉の付いた行だけを読む。"""
    checks = {}
    for name, built, rest in re.findall(
        rf"SPECIFICATION_CHECK {password} ([\w.]+) built=(true|false)(.*)", lean_output
    ):
        lists = dict(re.findall(r"(outside|library)=\[([^\]]*)\]", rest))
        checks[name.removeprefix(NAMESPACE)] = {
            "built": built == "true",
            "outside": _items(lists.get("outside", "")),
            "library": [
                item.removeprefix(LIBRARY_PREFIX)
                for item in _items(lists.get("library", ""))
            ],
        }
    return checks


@lean_cache
def _checks() -> dict[str, dict]:
    """宣言の中の仕様 S を、Lean に通して、検査 1 と検査 2 の結果を取る。"""
    password = secrets.token_hex(16)
    names = declarations.specification_names()
    output = ask_lean(
        [f'#check_specification "{password}" {NAMESPACE}{name}' for name in names]
    )
    checks = read_checks(output, password)
    missing = [name for name in names if name not in checks]
    if missing:
        raise ValueError(
            f"検査の結果が出ていない仕様がある: {missing}\n{output[-2000:]}"
        )
    return checks


def specification_check(repository: str, mode: str, variable: str, name: str) -> dict:
    """仕様 S の検査の結果。built = 検査 1、declarationsOutsideLibrary = 検査 2、namesMissingFromLibrary = 検査 3。"""
    check = _checks()[name]
    found = {
        entry["name"]: entry["found"]
        for entry in json.loads(github._read(repository, mode, LIBRARY_NAMES_FILE))
    }
    return {
        "built": check["built"],
        "declarationsOutsideLibrary": check["outside"],
        "namesMissingFromLibrary": sorted(
            part for part in check["library"] if not found.get(part, False)
        ),
    }
