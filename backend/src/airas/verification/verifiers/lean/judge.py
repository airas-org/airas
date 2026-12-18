"""Lean で、記録（values.json）に対する主張の木を判定する。"""

import json
import tempfile
import time
from pathlib import Path

from airas.infra import lake
from airas.verification._shared.step_time import report_time
from airas.verification.constants import LEAN


def lake_build(*modules: str) -> None:
    started = time.monotonic()
    lake.build(LEAN, *modules)
    report_time(f"ビルド {' '.join(modules)}", started)


def _lean_judge(lean: Path, path: Path, command: str, module: str) -> dict:
    """判定のコマンドを path に書き、1 本の Lean で動かして、出力の最後の行（判定の木の JSON）を返す。"""
    # 判定は、再帰の深さと計算の量の上限を広げる
    path.write_text(
        f"import Judge\nimport {module}\n\nset_option maxRecDepth 100000\nset_option maxHeartbeats 0\n\n{command}\n",
        encoding="utf-8",
    )
    done = lake.run_lean_file(lean, path)
    if done.returncode != 0:
        raise RuntimeError(
            f"判定の Lean（{command}）が失敗した（終了コード {done.returncode}）:\n{(done.stdout + done.stderr)[-3000:]}"
        )
    return json.loads(done.stdout.strip().splitlines()[-1])


def declared() -> dict:
    """宣言（Declarations.lean）の、名前空間の外にある値の定義の、名前 → 値（論文の \\decl{鍵} が引く）。judge の後に呼ぶ（Judge を build した後）。"""
    with tempfile.TemporaryDirectory() as folder:
        return _lean_judge(
            LEAN,
            Path(folder) / "Declared.lean",
            "#declared Declarations",
            "Declarations",
        )


def judge(root: str, module: str, values: Path) -> dict:
    """Lean の検証。根の T（モジュール module の定義）の木を、1 本の Lean で判定する。
    記録は、記録のファイル values（values.json の形）から読む（#loadRecord）。C の節には、判定にかかった秒数（seconds）が付く。"""
    lake_build(module, "Judge")
    started = time.monotonic()
    with tempfile.TemporaryDirectory() as folder:
        judged = _lean_judge(
            LEAN,
            Path(folder) / "Judge.lean",
            f"#loadRecord {json.dumps(str(values.resolve()), ensure_ascii=False)}\n#judge {root} Values.record",
            module,
        )
    report_time("Lean の検証（R の計算と伝播）", started)
    return judged
