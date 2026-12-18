"""実験の実行の記録を、run-output/ に書く。"""

import json

from airas.verification.constants import RUN_OUTPUT


def write_run_output(name: str, value) -> None:
    (RUN_OUTPUT / name).write_text(
        json.dumps(value, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
