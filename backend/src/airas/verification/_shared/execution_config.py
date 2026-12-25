"""実行の設定（verification/execution.json）を読む。"""

import json
import re
from pathlib import Path

from airas.verification.constants import EXECUTION_CONFIG


def execution_config(folder: Path = Path(".")) -> dict:
    """リポジトリを取り出したフォルダ folder の、実行の設定。頭が // の行は、コメントとして読み飛ばす。"""
    text = (folder / EXECUTION_CONFIG).read_text(encoding="utf-8")
    return json.loads(re.sub(r"^\s*//.*$", "", text, flags=re.M))
