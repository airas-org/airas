"""Lean で、Values.record に対する主張の木を判定する。"""

import json
import os
import re
import resource
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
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
    # 判定も、Values.lean と同じく、再帰の深さと計算の量の上限を広げる
    path.write_text(
        f"import Judge\nimport {module}\nimport Values\n\nset_option maxRecDepth 100000\nset_option maxHeartbeats 0\n\n{command}\n",
        encoding="utf-8",
    )
    done = lake.run_lean_file(lean, path)
    if done.returncode != 0:
        raise RuntimeError(
            f"判定の Lean（{command}）が失敗した（終了コード {done.returncode}）:\n{(done.stdout + done.stderr)[-3000:]}"
        )
    return json.loads(done.stdout.strip().splitlines()[-1])


def _nodes(node: dict):
    yield node
    for child in node["children"]:
        yield from _nodes(child)


def _filled(node: dict, claims: dict[str, dict]) -> dict:
    """木の形の pending の C に、C ごとの判定をはめる。C の外の子を持つ節は、子の判定でまとめ直す（Judge.lean の combine と同じ）。"""
    if node["verdict"] == "pending":
        return claims[node["name"]]
    if not node["children"]:
        return node
    children = [_filled(child, claims) for child in node["children"]]
    verdicts = {child["verdict"] for child in children}
    return node | {
        "verdict": "false"
        if "false" in verdicts
        else "undetermined"
        if "undetermined" in verdicts
        else "true",
        "children": children,
    }


def declared() -> dict:
    """宣言（Declarations.lean）の、名前空間の外にある値の定義の、名前 → 値（論文の \\decl{鍵} が引く）。judge の後に呼ぶ（Values を build した後）。"""
    with tempfile.TemporaryDirectory() as folder:
        return _lean_judge(
            LEAN,
            Path(folder) / "Declared.lean",
            "#declared Declarations",
            "Declarations",
        )


def judge_workers(peak: int, available: int, cpus: int) -> int:
    """同時に動かす判定の Lean の数。1 本の最大のメモリ peak で、使えるメモリ available の 8 割を割った数（1 以上、コアの数以下）。"""
    return max(1, min(cpus, int(available * 0.8) // max(peak, 1)))


def verify_with_lean(root: str, module: str = "TargetClaims") -> dict:
    """Lean の検証。Values.lean をビルドし、根の T（モジュール module の定義）の木の判定を出す。
    #judgeTree で木の形を出し、C ごとに #judge を別の Lean で同時に動かして、木にはめる。C には、判定にかかった秒数（seconds）を付ける。"""
    lean = LEAN
    lake_build("Values", module, "Judge")
    started = time.monotonic()
    with tempfile.TemporaryDirectory() as folder:
        tree = _lean_judge(
            lean, Path(folder) / "Tree.lean", f"#judgeTree {root} Values.record", module
        )
        names = sorted(
            {node["name"] for node in _nodes(tree) if node["verdict"] == "pending"}
        )

        def claim(name: str) -> dict:
            started = time.monotonic()
            judged = _lean_judge(
                lean,
                Path(folder) / f"{name}.lean",
                f"#judge {name} Values.record",
                module,
            )
            return judged | {"seconds": round(time.monotonic() - started, 1)}

        # C は記録だけを受け取り、ほかの C の判定を使わないので、同時に判定できる。木の 2 か所に出る C も、判定は 1 回。
        # 大きな記録では Lean 1 本のメモリが大きくなるので、同時に動かす数は、それまでの Lean（ビルドと木の形）の最大のメモリから決める
        peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss * 1024
        meminfo = Path("/proc/meminfo").read_text()
        found = re.search(r"MemAvailable:\s+(\d+)", meminfo)
        available = int(found[1]) * 1024 if found else 0
        workers = judge_workers(peak, available, os.cpu_count() or 1)
        print(
            f"判定の Lean: 1 本の最大のメモリ {peak >> 20} MiB、"
            f"使えるメモリ {available >> 20} MiB、同時に {workers} 本",
            flush=True,
        )
        with ThreadPoolExecutor(max_workers=workers) as pool:
            claims = dict(zip(names, pool.map(claim, names), strict=False))
    report_time("Lean の検証（R の計算と伝播）", started)
    return _filled(tree, claims)
