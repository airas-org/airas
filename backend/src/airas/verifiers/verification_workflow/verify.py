"""検証の workflow（verify.yml）の工程の順。

準備（workflow）→ 記録の組み立て → Lean 以外の検証＋ビルド → Lean の検証 → アップロード（workflow）
"""

import json
import time
from concurrent.futures import ThreadPoolExecutor

from ..constants import DECLARED, JUDGEMENT
from ..declarations import write_mechanism_files
from ..lean import verify_with_lean, write_lean_files
from ..shared.timing import report_time
from . import assemble_record, verify_without_lean


def verify(
    mode: str, repository: str, root: str, judge_model: str, connecting_path: str
) -> None:
    write_mechanism_files()
    started = time.monotonic()
    builder = assemble_record.Builder(repository, mode)
    observations = builder.build()
    shared = write_lean_files.write_observations(observations)
    report_time("記録の組み立て", started)

    # Lean 以外の検証とビルドは、互いを使わないので同時に動かす。
    # 宣言は先にビルドしておき、同時に動く 2 つの lake が、同じものをビルドしないようにする（Lean 以外の検証も、宣言を Lean に問い合わせる）
    started = time.monotonic()
    verify_with_lean.lake_build("Declarations")
    with ThreadPoolExecutor(max_workers=1) as pool:
        built = pool.submit(
            verify_with_lean.lake_build, "Observations", "TargetClaims", "Judge"
        )
        merged = verify_without_lean.merged(
            observations,
            verify_without_lean.verify_without_lean(
                builder, observations, judge_model, connecting_path
            ),
        )
        built.result()
    write_lean_files.write(merged, builder.errors, shared)
    report_time("Lean 以外の検証＋ビルド", started)

    started = time.monotonic()
    judged = verify_with_lean.verify_with_lean(root)
    JUDGEMENT.write_text(
        json.dumps(judged, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    DECLARED.write_text(
        json.dumps(verify_with_lean.declared(), ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
    )
    report_time("Lean の検証", started)
    print(f"{root}: {judged['verdict']}")
