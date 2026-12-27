"""実験のプロセスを、OS の観測を付けて走らせ、プロセスの木のメモリと GPU の使用を見張る。"""

import json
import math
import shutil
import subprocess
import sys
import time
from pathlib import Path

from airas.verification.constants import OBSERVED_OPERATIONS_FILE, RUN_OUTPUT


def process_tree(root: int) -> list[int]:
    parents = {}
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            try:
                parents[int(entry.name)] = int(
                    (entry / "stat").read_text().rsplit(")", 1)[1].split()[1]
                )
            except (OSError, IndexError):
                pass
    tree, frontier = [root], [root]
    while frontier:
        frontier = [pid for pid, parent in parents.items() if parent in frontier]
        tree += frontier
    return tree


def process_status(pid: int) -> dict:
    try:
        return dict(
            line.split(":", 1)
            for line in Path(f"/proc/{pid}/status").read_text().splitlines()
        )
    except OSError:
        return {}


def _gpu_processes() -> dict[int, int]:
    """GPU を使うプロセスと、その GPU のメモリ使用量（MiB。GPU ごとの値の和）。nvidia-smi が数を返さない行（[N/A]）は、0 とする。"""
    if not shutil.which("nvidia-smi"):
        return {}
    listed = subprocess.run(
        [
            "nvidia-smi",
            "--query-compute-apps=pid,used_memory",
            "--format=csv,noheader,nounits",
        ],
        capture_output=True,
        text=True,
    ).stdout
    processes: dict[int, int] = {}
    for line in listed.splitlines():
        process, _, memory = (part.strip() for part in line.partition(","))
        if process.isdigit():
            processes[int(process)] = processes.get(int(process), 0) + (
                int(memory) if memory.isdigit() else 0
            )
    return processes


def _new_peak() -> dict:
    return {
        "peakMemoryMebibytes": 0,
        "peakThreadCount": 0,
        "peakProcessCount": 0,
        "peakGpuProcessCount": 0,
        "peakGpuMemoryMebibytes": 0,
    }


def _sample(peak: dict, root: int, gpu_processes: dict[int, int]) -> int:
    """そのプロセスの木の、今のメモリ使用量、スレッドの数、プロセスの数、GPU を使うプロセスの数、GPU のメモリ使用量（木の和）で、最大を更新する。
    返すのは、同じ読み取りの、木で最大の VmHWM（KiB）。"""
    tree = process_tree(root)
    statuses = [status for status in map(process_status, tree) if "Threads" in status]
    memory = max(
        (int(status.get("VmRSS", "0 kB").split()[0]) for status in statuses), default=0
    )
    peak["peakMemoryMebibytes"] = max(
        peak["peakMemoryMebibytes"], math.ceil(memory / 1024)
    )
    peak["peakThreadCount"] = max(
        peak["peakThreadCount"], sum(int(status["Threads"]) for status in statuses)
    )
    peak["peakProcessCount"] = max(peak["peakProcessCount"], len(statuses))
    peak["peakGpuProcessCount"] = max(
        peak["peakGpuProcessCount"], len(gpu_processes.keys() & set(tree))
    )
    peak["peakGpuMemoryMebibytes"] = max(
        peak["peakGpuMemoryMebibytes"],
        sum(gpu_processes.get(process, 0) for process in set(tree)),
    )
    return max(
        (int(status.get("VmHWM", "0 kB").split()[0]) for status in statuses), default=0
    )


def run_and_monitor(
    command: list[str],
    environment: dict,
    watched: list[Path],
    watched_reads: list[Path],
    code_paths: list[str],
    named_functions: list[str],
    server_process_id: int | None,
    languages: list[str],
) -> tuple[dict, dict, int]:
    """実験のプロセスを、見張り役（OS の観測）の下で起動し、終わるまで、プロセスの数、スレッドの数、メモリ使用量、GPU を使うプロセスの数と GPU のメモリ使用量を測る。

    watched のファイル（フォルダ）への書き込みと、watched_reads のファイル（フォルダ）を読むために開くこと、外への接続は、
    見張り役が、observed_operations.json に記録する。推論サーバーのプロセスがあれば、同じ間隔で、別に測る。
    named_functions は、宣言と主張に名前が書いてある関数。どれだけ多く呼ばれても、すべて記録する。
    languages は、実験コードの言語（languages.py の LANGUAGES の名前）。
    返すのは、実験のプロセスの使用量、推論サーバーの実行中の最大、実行中に読んだ推論サーバーの VmHWM の最大（KiB）。"""
    writes, process_id_file, environment_file = (
        RUN_OUTPUT / name
        for name in (OBSERVED_OPERATIONS_FILE, "process_id", "environment.tmp.json")
    )
    environment_file.write_text(json.dumps(environment))
    observer = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "airas.verification.observation_and_record.observers.os_trace",
            "--output",
            str(writes),
            "--process-id-file",
            str(process_id_file),
            "--environment-file",
            str(environment_file),
            *[argument for path in watched for argument in ("--watch", str(path))],
            *[
                argument
                for path in watched_reads
                for argument in ("--watch-read", str(path))
            ],
            *[argument for path in code_paths for argument in ("--code", path)],
            *[
                argument
                for name in named_functions
                for argument in ("--function", name)
            ],
            *[
                argument
                for language in languages
                for argument in ("--language", language)
            ],
            "--",
            *command,
        ]
    )
    while not (process_id_file.exists() and process_id_file.read_text()):
        if observer.poll() is not None:
            sys.exit("見張り役（OS の観測）が、起動できなかった")
        time.sleep(0.001)
    experiment = int(process_id_file.read_text())
    peak, server_peak = _new_peak(), _new_peak()
    max_memory_kibibytes, server_max_memory_kibibytes = 0, 0
    while observer.poll() is None:
        gpu_processes = _gpu_processes()
        max_memory_kibibytes = max(
            max_memory_kibibytes, _sample(peak, experiment, gpu_processes)
        )
        if server_process_id is not None:
            server_max_memory_kibibytes = max(
                server_max_memory_kibibytes,
                _sample(server_peak, server_process_id, gpu_processes),
            )
        time.sleep(0.01)
    process_id_file.unlink()
    environment_file.unlink()
    if observer.returncode != 0:
        sys.exit(f"実験のコマンドが失敗した: {command}")
    observed = json.loads(writes.read_text())
    # 記録が無いまま進めると、呼び出しが 1 つも無かったものとして読まれる
    if observed["calls"] is None:
        sys.exit(
            f"実験コードの関数の呼び出しを、観測できなかった言語がある（{'、'.join(observed['unobservedLanguages'])}）: {command}"
        )
    # OS が持っている、実験のプロセスの木の最大のメモリ使用量（KiB）。見張り役が、プロセスごとに終わる直前に読んだものと、実行中に読んだものの大きいほう。
    # VmHWM は、メモリを madvise で手放すと、それまでの最大を残さないことがあるので、終わる直前の値だけでは、実行中に読んだ使用量より小さくなりうる
    final = max(observed["maxMemoryKibibytes"], max_memory_kibibytes)
    return (
        {
            "final": {"maxMemoryMebibytes": math.ceil(final / 1024)},
            "sampled": peak,
        },
        server_peak,
        server_max_memory_kibibytes,
    )
