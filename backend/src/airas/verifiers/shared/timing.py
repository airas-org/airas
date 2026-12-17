"""検証の工程ごとの秒数を、ログに出す（検証の時間の内訳を見るため）。"""

import time


def report_time(name: str, started: float) -> None:
    print(f"時間 {name}: {time.monotonic() - started:.1f} s", flush=True)
