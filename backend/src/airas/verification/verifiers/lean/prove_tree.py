"""Lean で、記録（values.json の形）に対する主張の木を、定理にする。"""

import json
import tempfile
import time
from pathlib import Path

from airas.infra import lake
from airas.verification._shared.step_time import report_time
from airas.verification.constants import LEAN
from airas.verification.observation_and_record.record import record_files_for_lean

# エポックの行と、データの行の照合の、信頼性条件
EPOCH_ROWS_MATCH = "MlReliabilityConditions.Trains.epochRowsMatch"


def lake_build(*modules: str) -> None:
    started = time.monotonic()
    lake.build(LEAN, *modules)
    report_time(f"ビルド {' '.join(modules)}", started)


def _text(value: str) -> str:
    """Lean の文字列の字面。"""
    return json.dumps(value, ensure_ascii=False)


def epoch_rows_proof(record: dict) -> tuple[str, list[str]]:
    """信頼性条件 epochRowsMatch（エポックの行と、データの行の照合）のために足す Lean の文と、木に与える定理の名前。

    - エポックの行が 1 つも無い: 何も足さない（中核が、そのまま計算できる）。
    - 学習の呼び出しが 1 つ、データの鍵が 2 つで、どのエポックの行も、2 つの鍵の行を合わせたものと同じ集まり: 小分けごとの確かめから、定理を作る。
    - ほか: 定理にしない理由を置く（中核に、行の数の 2 乗の計算をさせない）。この条件には真偽が付かず、未検証になる。

    ここで行を比べるのは、定理を作れるかを先に知るためだけで、真偽は、中核が確かめた定理からしか出ない。"""
    checks = record["trainingChecks"]
    if not any(rows for check in checks for rows in check["epochRows"]):
        return "", []
    pair = record_files_for_lean.training_data_rows(record)
    reason = ""
    if pair is None:
        reason = "行の照合の定理を作れるのは、学習の呼び出しが 1 つで、データの鍵が 2 つの記録だけ"
    else:
        data = sorted(record["rows"][pair[0]][1] + record["rows"][pair[1]][1])
        if not all(rows and sorted(rows) == data for rows in checks[0]["epochRows"]):
            reason = "エポックの行が、データの行を合わせたものと一致しない（否定の定理は、まだ作れない）"
    if pair is None or reason:
        return (
            f"def ProveTree.LeftUnproved.{EPOCH_ROWS_MATCH} : String := {_text(reason)}\n",
            [],
        )
    x, y = pair
    key_x, key_y = checks[0]["data"]
    epochs = range(len(checks[0]["epochRows"]))
    combined = "\n".join(
        f"#proveCombined Values.check0epoch{e} Values.rows{x} Values.rows{y}"
        for e in epochs
    )
    same_rows = "\n".join(
        f"theorem epoch{e}SameRows : SameRows Values.check0epoch{e} (Values.rows{x} ++ Values.rows{y}) := Combined.sameRows Values.check0epoch{e}.combined"
        for e in epochs
    )
    epoch_names = ", ".join(f"Values.check0epoch{e}" for e in epochs)
    cases = "\n".join(f"  · exact epoch{e}SameRows" for e in epochs)
    return (
        f"""namespace ProveTree.OfRecord

{combined}

def keyX : String := {_text(key_x)}
def keyY : String := {_text(key_y)}

{same_rows}

-- 記録の行から、鍵を引いたもの。鍵の照合は、中核が計算する
theorem lookupX : valuesAt Values.record.rows keyX = [Values.rows{x}] := by kernel_rfl
theorem lookupY : valuesAt Values.record.rows keyY = [Values.rows{y}] := by kernel_rfl

theorem checksEq : Values.record.trainingChecks = [Values.check0] := rfl
theorem dataEq : Values.check0.data = [keyX, keyY] := rfl
theorem epochsEq : Values.check0.epochRows = [{epoch_names}] := rfl

/-- 信頼性条件 epochRowsMatch が、この記録で成り立つ。 -/
theorem epochRowsMatch_holds (function : DeclaredTraining) : Trains.epochRowsMatch Values.record function := by
  intro k hk _ e he
  rw [checksEq, List.mem_singleton] at hk
  subst hk
  rw [epochsEq] at he
  rw [dataEq, rowsOfKeys_pair, rowsOfKeys_single Values.record keyX Values.rows{x} [] lookupX, rowsOfKeys_single Values.record keyY Values.rows{y} [] lookupY]
  first
    | simp only [List.mem_cons, List.mem_singleton, List.not_mem_nil, or_false] at he
    | simp at he
  rcases he with {" | ".join("rfl" for _ in epochs)}
{cases}

end ProveTree.OfRecord
""",
        ["ProveTree.OfRecord.epochRowsMatch_holds"],
    )


def lean_commands(
    root: str, module: str, record: dict, record_files: Path, written: Path
) -> str:
    """木を定理にする Lean のファイルの中身。記録のフォルダ record_files を読み、根の T（モジュール module の定義 root）の木を定理にして、結果の木を written に書く。"""
    proof, given = epoch_rows_proof(record)
    # 記録の項の組み立てと、木の定理は、再帰の深さと計算の量の上限を広げる
    return f"""import ProveTree
import {module}

open MlReliabilityConditions

set_option maxHeartbeats 0
set_option maxRecDepth 100000
set_option Elab.async false

#recordTerm {_text(str(record_files))}

{proof}
#proveTree {_text(str(written))} [{", ".join(given)}] {root} Values.record
"""


def prove_tree(root: str, module: str, values: Path) -> dict:
    """Lean の検証。根の T（モジュール module の定義）の木を、1 本の Lean で定理にし、節ごとの結果の木（judgement.json の形）を返す。
    記録は、記録のファイル values（values.json の形）を、Lean が読むファイルに書き直して渡す。Lean の出力（節ごとの経過）は、そのままログに出す。"""
    lake_build(module, "ProveTree")
    started = time.monotonic()
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary).resolve()
        record = json.loads(values.read_text(encoding="utf-8"))
        record_files_for_lean.write(record, folder / "record")
        path = folder / "ProveTargetClaims.lean"
        written = folder / "judgement.json"
        path.write_text(
            lean_commands(root, module, record, folder / "record", written),
            encoding="utf-8",
        )
        # Lean がメモリを使うので、読んだ記録は先に手放す
        del record
        judged = _written_tree(path, written)
    report_time("Lean の検証（木を定理にする）", started)
    return judged


def prove_tree_without_record(root: str, module: str) -> dict:
    """検証の前の木。記録を、中身の分からない仮定（axiom）にして、根の T の木を定理にする。記録に依る節は、宣言していない axiom に頼るので、未検証になる。"""
    lake_build(module, "ProveTree")
    with tempfile.TemporaryDirectory() as temporary:
        path = Path(temporary).resolve() / "ProveTargetClaims.lean"
        written = path.with_name("judgement.json")
        path.write_text(
            f"import ProveTree\nimport {module}\nopen MlReliabilityConditions\n"
            f"axiom Values.record : Record\n"
            f"#proveTree {_text(str(written))} [] {root} Values.record\n",
            encoding="utf-8",
        )
        return _written_tree(path, written)


def _written_tree(path: Path, written: Path) -> dict:
    """Lean のファイル path を動かし、それが written に書いた結果の木を返す。Lean の出力（節ごとの経過）は、そのままログに出す。"""
    done = lake.run_lean_file(LEAN, path)
    print(done.stdout, flush=True)
    if done.returncode != 0 or not written.exists():
        raise RuntimeError(
            f"Lean（{path.name}）が失敗した（終了コード {done.returncode}）:\n{(done.stdout + done.stderr)[-3000:]}"
        )
    return json.loads(written.read_text(encoding="utf-8"))
