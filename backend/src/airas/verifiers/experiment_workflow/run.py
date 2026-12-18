"""観測。実行の入口と、プロセスの外で測る部分。

run      宣言（verification/lean/Declarations.lean の declaredCommit）が指定する commit を取り出し、その中身だけで実験を実行する
execute  データを用意し、実験を実行し、観測したものを run-output/ に集める（取り出した commit の中で呼ばれる）
"""

import atexit
import hashlib
import json
import math
import os
import platform
import random
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .. import declarations
from ..constants import (
    CODE_FILE,
    ENVIRONMENT_FILE,
    EXECUTION,
    EXECUTION_CONFIG,
    INFERENCE_SERVER_FILE,
    INFERENCE_SERVER_LOG_FILE,
    LIBRARY_NAMES_FILE,
    LITERATURE_FILE,
    LLM_EXCHANGES_FILE,
    OBSERVED_OPERATIONS_FILE,
    PREPARED_FILE,
    REPOSITORY_COMMIT_FILE,
    RUN_OUTPUT,
    THREAD_COUNT_VARIABLES,
    USAGE_FILE,
)
from ..shared import npz
from ..shared.literature import literature_file_name
from ..shared.row_hash import row_sha256, row_sha256s
from . import sanity_sbml

# 実験リポジトリの verification/。命令は、リポジトリの一番上で動かす
# 推論サーバーの出力のすべて。大きいので、artifact には入れない（宣言した形に合う行だけを、run-output/ に残す）
INFERENCE_SERVER_FULL_LOG = Path("inference_server.full.log")
# 推論サーバーが応答するまで待つ時間（秒）。モデルの読み込みに、数分かかることがある
INFERENCE_SERVER_START_TIMEOUT = 1800
# npy の型の表記と、記録の処理が書く型の名前（numpy の dtype の名前）
NUMPY_TYPE_NAMES = {
    "|u1": "uint8",
    "|i1": "int8",
    "<i4": "int32",
    "<i8": "int64",
    "<f4": "float32",
    "<f8": "float64",
}


def run(mode: str) -> None:
    commit = declarations.declared_commit()
    subprocess.run(
        ["git", "worktree", "add", "--detach", str(EXECUTION), commit], check=True
    )
    # submodule は、commit が指すものを取り出す（取得元は .gitmodules。計算機の上のパスも受け付ける）。違う commit なら、下の --dirty に出る
    # submodule の中の submodule は取り出さない（取り出せない取得元を持つものがある）。要るものは、実験リポジトリの submodule に並べる
    subprocess.run(
        [
            "git",
            "-C",
            str(EXECUTION),
            "-c",
            "protocol.file.allow=always",
            "submodule",
            "update",
            "--init",
        ],
        check=True,
    )
    subprocess.run(
        [sys.executable, "-m", "airas.verifiers", "execute", mode],
        cwd=EXECUTION,
        check=True,
    )
    shutil.rmtree(RUN_OUTPUT, ignore_errors=True)
    shutil.copytree(EXECUTION / RUN_OUTPUT, RUN_OUTPUT)
    # 取り出した commit の番号と、取り出した後に書き換えたファイルの有無は、実験コードとは別に記録する
    head = subprocess.run(
        [
            "git",
            "-C",
            str(EXECUTION),
            "describe",
            "--always",
            "--abbrev=40",
            "--dirty",
            "--exclude",
            "*",
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    _write(REPOSITORY_COMMIT_FILE, {"commit": head})
    # 仕様 S が名前で指すライブラリの部品が、実験の環境にあるかは、実験の Python で調べる
    python = json.loads((EXECUTION / EXECUTION_CONFIG).read_text(encoding="utf-8"))[
        "command"
    ][0]
    found = subprocess.run(
        [
            python,
            str(Path(__file__).parent / "library_names.py"),
            json.dumps(declarations.library_names()),
        ],
        cwd=EXECUTION,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    _write(LIBRARY_NAMES_FILE, json.loads(found))


def _write(name: str, value) -> None:
    (RUN_OUTPUT / name).write_text(
        json.dumps(value, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )


def _prepare_dataset(dataset: dict, mode: str) -> dict:
    return (_prepare_parquet if dataset.get("kind") == "parquet" else _prepare_npz)(
        dataset, mode
    )


# 正解の行として照合に使う、行の長さの下限（短い行は、たまたま一致する）
MINIMUM_TEST_LINE_LENGTH = 20


def _prepare_parquet(dataset: dict, mode: str) -> dict:
    """表のファイル（parquet）を取得し、行ごとに、列の中身をファイルに書き分ける。正解の列は、実験の入力とは別の場所に書く。

    files は、列、ファイルの名前、書く場所（places。その下の <行の名前>/<ファイルの名前> に書く）、正解か（test）。
    試運転では、合成の行（sanity の generator）で同じ形の表を作る（本番のデータで先に実験しないため）。"""
    import pyarrow as arrow
    import pyarrow.parquet as parquet

    path = Path(dataset["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    if mode == "sanity":
        rows = {"sbml": sanity_sbml.rows}[dataset["sanity"]["generator"]](
            dataset["sanity"]["extra_species_counts"]
        )
        parquet.write_table(arrow.Table.from_pylist(rows), path)
        location = f"sanity:{dataset['name']}"
    else:
        location = dataset["location"]
        path.write_bytes(urllib.request.urlopen(location).read())
    table = parquet.read_table(path)
    instances = table.column(dataset["instance_column"]).to_pylist()
    test_lines = set()
    for row, instance in enumerate(instances):
        contents = {}
        for file in dataset["files"]:
            contents[file["name"]] = table.column(file["column"])[row].as_py()
            for place in file["places"]:
                target = Path(place) / instance / file["name"]
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(contents[file["name"]], encoding="utf-8")
        # 正解のファイルの行のうち、正解でないファイルに無い行。agent のログと、LLM への入力の照合に使う
        given = {
            line.strip()
            for file in dataset["files"]
            if not file.get("test")
            for line in contents[file["name"]].splitlines()
        }
        test_lines |= {
            line.strip()
            for file in dataset["files"]
            if file.get("test")
            for line in contents[file["name"]].splitlines()
            if len(line.strip()) >= MINIMUM_TEST_LINE_LENGTH
            and line.strip() not in given
        }
    return {
        "name": dataset["name"],
        "location": location,
        "checksum": hashlib.sha256(path.read_bytes()).hexdigest(),
        "kind": "table",
        "fields": [
            {
                "name": field.name,
                "type": str(field.type),
                "count": table.num_rows,
                "shape": [],
            }
            for field in table.schema
        ],
        "path": str(path),
        "folder": str(path.parent),
        "rows": [row_sha256(list(row.values())) for row in table.to_pylist()],
        "testLineSha256s": sorted(
            hashlib.sha256(line.encode()).hexdigest() for line in test_lines
        ),
    }


def _prepare_npz(dataset: dict, mode: str) -> dict:
    """データのファイル（npz）を、実験が読む場所に用意する。試運転では、乱数の配列を書く（本番のデータで先に実験しないため）。

    rows は、arrays に書いた順の、配列ごとの値のバイト列の SHA-256（実験コードが返す配列と、同じ取り方で比べる）。"""
    path = Path(dataset["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    if mode == "sanity":
        generator = random.Random(0)
        arrays = {}
        for array in dataset["sanity"]:
            count = math.prod(array["shape"])
            # ラベル（1 次元）は 0〜9、画像は 0〜255
            data = (
                bytes(generator.randrange(10) for _ in range(count))
                if len(array["shape"]) == 1
                else generator.randbytes(count)
            )
            arrays[array["key"]] = (array["shape"], "|u1", data)
        npz.write_arrays(path, arrays)
        location = f"sanity:{dataset['name']}"
    else:
        location = dataset["location"]
        path.write_bytes(
            urllib.request.urlopen(location).read()
            if "://" in location
            else Path(location).read_bytes()
        )
    arrays = npz.read_arrays(path)
    # テストデータの、行ごとのハッシュ値。agent のログの照合に使う。1 件が 1 つの値だけの配列（ラベル）は、行として短すぎるので、取らない
    test_rows = sorted(
        {
            row
            for key in dataset["test_arrays"]
            if len(arrays[key][0]) >= 2
            for row in row_sha256s(*arrays[key])
        }
    )
    # 項目は、ファイルの中の配列。名前、型、件数（最初の次元）、1 件の形（残りの次元）
    return {
        "name": dataset["name"],
        "location": location,
        "checksum": hashlib.sha256(path.read_bytes()).hexdigest(),
        "kind": "arrays",
        "fields": [
            {
                "name": key,
                "type": NUMPY_TYPE_NAMES.get(arrays[key][1], arrays[key][1]),
                "count": arrays[key][0][0],
                "shape": arrays[key][0][1:],
            }
            for key in sorted(arrays)
        ],
        "path": str(path),
        "folder": str(path.parent),
        "rows": [
            hashlib.sha256(arrays[key][2]).hexdigest() for key in dataset["arrays"]
        ],
        "testRowSha256s": test_rows,
    }


def _gpu_names() -> list[str]:
    if not shutil.which("nvidia-smi"):
        return []
    listed = subprocess.run(
        ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
        capture_output=True,
        text=True,
    ).stdout
    return [line.strip() for line in listed.splitlines() if line.strip()]


def _environment() -> dict:
    """計算機の OS、CPU、メモリ、GPU。実験コードではなく、ここで測る。"""
    release = dict(
        line.split("=", 1)
        for line in Path("/etc/os-release").read_text().splitlines()
        if "=" in line
    )
    processors = Path("/proc/cpuinfo").read_text().strip().split("\n\n")
    fields = [
        dict(
            (key.strip(), value.strip())
            for key, value in (
                line.split(":", 1) for line in processor.splitlines() if ":" in line
            )
        )
        for processor in processors
    ]
    return {
        "osName": release["NAME"].strip('"'),
        "osVersion": release["VERSION_ID"].strip('"'),
        "kernelRelease": platform.release(),
        "cpuModel": fields[0].get("model name", ""),
        "cpuArchitecture": platform.machine(),
        "physicalCoreCount": len(
            {(field.get("physical id"), field.get("core id")) for field in fields}
        ),
        "logicalCpuCount": os.cpu_count(),
        # メモリは実測が公称をわずかに下回るので、GiB の端数を切り上げる
        "memoryGibibytes": math.ceil(
            os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
        ),
        "gpuNames": _gpu_names(),
        "nodeCount": 1,
    }


def _process_tree(root: int) -> list[int]:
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


def _status(pid: int) -> dict:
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
    tree = _process_tree(root)
    statuses = [status for status in map(_status, tree) if "Threads" in status]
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


def _run_and_monitor(
    command: list[str],
    environment: dict,
    watched: list[Path],
    watched_reads: list[Path],
    code_paths: list[str],
    server_process_id: int | None,
) -> tuple[dict, dict]:
    """実験のプロセスを、見張り役（OS の観測）の下で起動し、終わるまで、プロセスの数、スレッドの数、メモリ使用量、GPU を使うプロセスの数と GPU のメモリ使用量を測る。

    watched のファイル（フォルダ）への書き込みと、watched_reads のファイル（フォルダ）を読むために開くこと、外への接続は、
    見張り役が、observed_operations.json に記録する。推論サーバーのプロセスがあれば、同じ間隔で、別に測る。"""
    writes, process_id_file, environment_file = (
        RUN_OUTPUT / name
        for name in (OBSERVED_OPERATIONS_FILE, "process_id", "environment.tmp.json")
    )
    environment_file.write_text(json.dumps(environment))
    observer = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "airas.verifiers.experiment_workflow.os_trace",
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
            "--",
            *command,
        ]
    )
    while not (process_id_file.exists() and process_id_file.read_text()):
        if observer.poll() is not None:
            sys.exit("見張り役（OS の観測）が、起動できなかった")
        time.sleep(0.001)
    experiment = int(process_id_file.read_text())
    peak, server_peak, high_water = _new_peak(), _new_peak(), 0
    while observer.poll() is None:
        gpu_processes = _gpu_processes()
        high_water = max(high_water, _sample(peak, experiment, gpu_processes))
        if server_process_id is not None:
            _sample(server_peak, server_process_id, gpu_processes)
        time.sleep(0.01)
    process_id_file.unlink()
    environment_file.unlink()
    if observer.returncode != 0:
        sys.exit(f"実験のコマンドが失敗した: {command}")
    # OS が持っている、実験のプロセスの木の最大のメモリ使用量（KiB）。見張り役が、プロセスごとに終わる直前に読んだものと、実行中に読んだものの大きいほう。
    # VmHWM は、メモリを madvise で手放すと、それまでの最大を残さないことがあるので、終わる直前の値だけでは、実行中に読んだ使用量より小さくなりうる
    final = max(json.loads(writes.read_text())["maxMemoryKibibytes"], high_water)
    return {
        "final": {"maxMemoryMebibytes": math.ceil(final / 1024)},
        "sampled": peak,
    }, server_peak


def _parallelism_variables(parallelism: dict) -> dict[str, str]:
    """並列数を渡す環境変数。スレッドの数を決めるものと、使える GPU の指定。"""
    return {
        name: str(parallelism["threadCount"]) for name in THREAD_COUNT_VARIABLES
    } | {
        "CUDA_VISIBLE_DEVICES": ",".join(str(n) for n in range(parallelism["gpuCount"]))
    }


def _fetch_literature(literature: list[dict]) -> list[dict]:
    """宣言した文献（execution.json の literature。識別子と版 source、取得元 url）を取得し、artifact の literature/ に置く。
    記録は、識別子と版、取得元、ファイルの SHA-256。"""
    records = []
    for entry in literature:
        request = urllib.request.Request(
            entry["url"], headers={"User-Agent": "lean-first-verification"}
        )
        with urllib.request.urlopen(request, timeout=300) as response:
            data = response.read()
        path = RUN_OUTPUT / "literature" / literature_file_name(entry["source"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        records.append(
            {
                "source": entry["source"],
                "location": entry["url"],
                "checksum": hashlib.sha256(data).hexdigest(),
            }
        )
    return records


def _download(location: str, path: Path) -> str:
    """URL かパスから、ファイルを取得する。取得したものの SHA-256 を返す。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    with (
        (
            urllib.request.urlopen(location)
            if "://" in location
            else open(location, "rb")
        ) as source,
        path.open("wb") as target,
    ):
        while block := source.read(1 << 20):
            digest.update(block)
            target.write(block)
    return digest.hexdigest()


def _checksum(path: Path) -> str:
    """SHA-256。フォルダなら、中のすべてのファイルの「相対パス SHA-256」の行を、パスの順に並べたものの SHA-256（リンクは先をたどる）。"""
    if path.is_dir():
        files = sorted(
            (file.relative_to(path).as_posix(), file)
            for file in path.rglob("*")
            if file.is_file()
        )
        return hashlib.sha256(
            "".join(f"{name} {_checksum(file)}\n" for name, file in files).encode()
        ).hexdigest()
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while block := file.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


def _at(value, keys: list):
    for key in keys:
        value = value[key]
    return value


def _build_from_source(source: dict) -> dict:
    """推論サーバーを、宣言した repository の tag から組む。取り出した commit が宣言と同じか、組んだものの版の表示がその commit を指すかを確かめる。

    modules は、組むときと動かすときに要る環境モジュール（例: cuda/12.9.2）。読み込むのは run を起動する側で、ここでは、読み込まれているかを確かめて記録する。"""
    loaded = [
        module for module in os.environ.get("LOADEDMODULES", "").split(":") if module
    ]
    if missing := [
        module for module in source.get("modules", []) if module not in loaded
    ]:
        sys.exit(f"宣言した環境モジュールが、読み込まれていない: {missing}")
    path = source["path"]
    # 版の番号を commit の数で決めるもの（llama.cpp）があるので、履歴はすべて取る。ファイルの中身は、取り出すときに取る
    subprocess.run(
        [
            "git",
            "clone",
            "--quiet",
            "--filter=blob:none",
            "--no-checkout",
            source["repository"],
            path,
        ],
        check=True,
    )
    subprocess.run(
        [
            "git",
            "-C",
            path,
            "-c",
            "advice.detachedHead=false",
            "checkout",
            "--quiet",
            "--detach",
            f"refs/tags/{source['tag']}",
        ],
        check=True,
    )
    commit = subprocess.run(
        ["git", "-C", path, "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if commit != source["commit"]:
        sys.exit(f"tag {source['tag']} の commit が、宣言と違う: {commit}")
    subprocess.run(source["configure"], check=True)
    subprocess.run(source["build"], check=True)
    shown = subprocess.run(
        source["version_command"],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    ).stdout.strip()
    if not any(
        commit.startswith(word) for word in re.findall(r"\b[0-9a-f]{7,40}\b", shown)
    ):
        sys.exit(f"組んだものの版の表示が、宣言の commit を指さない: {shown}")
    return {
        "repository": source["repository"],
        "tag": source["tag"],
        "commit": commit,
        "loadedModules": loaded,
        "configure": source["configure"],
        "build": source["build"],
        "version": shown,
    }


def _fetched(item: dict) -> str:
    """item の location のチェックサム。path があれば、そこへ取得する。無ければ、写さずに、その場で計算する（計算機の上の大きなファイルやフォルダ）。"""
    return (
        _download(item["location"], Path(item["path"]))
        if "path" in item
        else _checksum(Path(item["location"]))
    )


def _start_inference_server(server: dict) -> tuple[subprocess.Popen, dict]:
    """推論サーバーを、実験のプロセスの外で用意して起動する。応答するまで待ち、サーバーへの問い合わせの結果を、そのまま記録する。

    配布物（archive）とモデルのファイル（model）は、ここで取得し、チェックサムを記録する。配布物の代わりに source があれば、そこから組む。
    loadedModel は、サーバーが、読み込んだと答えたパス（問い合わせの結果の、loaded_model_keys をたどった先）のファイルと、そのチェックサム。
    chat_template_file があれば、その中身を記録する（chat template を問い合わせで答えないサーバーのため）。"""
    model = server["model"]
    record = {
        "model": {
            "location": model["location"],
            "path": model.get("path", model["location"]),
            "checksum": _fetched(model),
        }
    }
    if "source" in server:
        record["source"] = _build_from_source(server["source"])
    else:
        archive = server["archive"]
        record["archive"] = {
            "location": archive["location"],
            "checksum": _fetched(archive),
        }
        if "extract_to" in archive:
            shutil.unpack_archive(archive["path"], archive["extract_to"], filter="data")
    if "chat_template_file" in server:
        record["chatTemplate"] = Path(server["chat_template_file"]).read_text(
            encoding="utf-8"
        )
    variables = _parallelism_variables(server["parallelism"])
    with INFERENCE_SERVER_FULL_LOG.open("wb") as log:
        started = subprocess.Popen(
            server["command"],
            env=os.environ | variables,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    deadline = time.monotonic() + INFERENCE_SERVER_START_TIMEOUT
    while True:
        if started.poll() is not None:
            sys.exit("推論サーバーが、起動できなかった")
        try:
            urllib.request.urlopen(server["ready_url"], timeout=1)
            break
        except OSError:  # まだ応答しない（接続できない、または、読み込み中の 503）
            if time.monotonic() > deadline:
                started.kill()
                sys.exit("推論サーバーが、時間内に応答しなかった")
            time.sleep(0.1)
    ready = urllib.parse.urlsplit(server["ready_url"])
    record["address"] = f"{ready.scheme}://{ready.netloc}"
    record["queries"] = {
        name: json.loads(urllib.request.urlopen(url, timeout=60).read())
        for name, url in server["queries"].items()
    }
    loaded = Path(_at(record["queries"], server["loaded_model_keys"]))
    record["loadedModel"] = {"path": str(loaded), "checksum": _checksum(loaded)}
    return started, record | {
        "command": server["command"],
        "environmentVariables": sorted(map(list, variables.items())),
    }


def _stop_inference_server(
    started: subprocess.Popen, server: dict, record: dict, sampled: dict
) -> None:
    """推論サーバーを止め、記録（inference_server.json）と、ログのうち宣言した形に合う行（inference_server.log）を書く。"""
    # 止める前に、OS が持っている、サーバーのプロセスの木の、プロセスごとの最大のメモリ使用量（KiB）を読み、最大のものを取る
    # （実行中の測定も、木の中で最大のプロセスの値。コンテナで動かすと、モデルを持つのは子のプロセス）
    final = math.ceil(
        max(
            (
                int(_status(process).get("VmHWM", "0 kB").split()[0])
                for process in _process_tree(started.pid)
            ),
            default=0,
        )
        / 1024
    )
    started.terminate()
    started.wait()
    pattern = re.compile(server["log_pattern"])
    with (
        INFERENCE_SERVER_FULL_LOG.open(encoding="utf-8", errors="replace") as full,
        (RUN_OUTPUT / INFERENCE_SERVER_LOG_FILE).open("w", encoding="utf-8") as kept,
    ):
        kept.writelines(line for line in full if pattern.search(line))
    INFERENCE_SERVER_FULL_LOG.unlink()
    _write(
        INFERENCE_SERVER_FILE,
        record
        | {
            "usage": {
                "configured": server["parallelism"],
                "sampled": sampled,
                "final": {"maxMemoryMebibytes": final},
            }
        },
    )


def _start_llm_proxy(proxy: dict) -> subprocess.Popen:
    """LLM の API との通信の中継を、実験のプロセスの外で起動する。鍵は、中継のプロセスだけが持つ。"""
    started = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "airas.verifiers.experiment_workflow.llm_proxy",
            "--upstream",
            proxy["upstream"],
            *(
                ["--key-variable", proxy["key_variable"]]
                if "key_variable" in proxy
                else []
            ),
            "--port",
            str(proxy["port"]),
            "--output",
            str(RUN_OUTPUT / LLM_EXCHANGES_FILE),
        ]
    )
    for _ in range(500):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{proxy['port']}/", timeout=1)
        except urllib.error.HTTPError:
            return started  # 中継が応答した（GET は受け付けないので、501 が返る）
        except OSError:
            time.sleep(0.02)
    sys.exit("LLM の中継が、起動できなかった")


def execute(mode: str) -> None:
    config = json.loads(EXECUTION_CONFIG.read_text(encoding="utf-8"))
    shutil.rmtree(RUN_OUTPUT, ignore_errors=True)
    RUN_OUTPUT.mkdir()
    _write(
        PREPARED_FILE,
        [_prepare_dataset(dataset, mode) for dataset in config["datasets"]],
    )
    _write(LITERATURE_FILE, _fetch_literature(config.get("literature", [])))
    subprocess.run(config["setup_command"], check=True)

    # 並列数は、スレッドの数を決める環境変数と、使える GPU の指定で渡す。mode（本番か試運転か）は RUN_MODE で渡す
    # （データを実験コードが作るときに、試運転では本番の問題を使わないため）
    parallelism = config["parallelism"]
    variables = _parallelism_variables(parallelism) | {"RUN_MODE": mode}
    environment = os.environ | variables
    server = config.get("inference_server")
    if server:
        server_process, server_record = _start_inference_server(server)
        atexit.register(
            server_process.kill
        )  # どこで止まっても、サーバーを残さない（止めた後なら、何もしない）
    proxy = config.get("llm_proxy")
    if proxy:
        started = _start_llm_proxy(proxy)
        # 実験のプロセスには、鍵を渡さない。中継の場所だけを渡す
        environment.pop(proxy.get("key_variable"), None)
        variables[proxy["base_url_variable"]] = f"http://127.0.0.1:{proxy['port']}/v1"
        environment |= variables
    code_paths = [str(Path(path).resolve()) for path in config["code_paths"]]
    # 実験の出力とデータへの書き込み、読むために開くファイル、外への接続は、OS の観測で見る
    watched = [
        Path(path).resolve()
        for path in config["outputs"] + config.get("watch_writes", [])
    ]
    try:
        usage, server_sampled = _run_and_monitor(
            config["command"],
            environment,
            watched,
            [Path(path).resolve() for path in config.get("watch_reads", [])],
            code_paths,
            server_process.pid if server else None,
        )
        if server:
            _stop_inference_server(
                server_process, server, server_record, server_sampled
            )
    finally:
        if proxy:
            started.terminate()
    _write(USAGE_FILE, usage | {"configured": parallelism})
    _write(ENVIRONMENT_FILE, _environment())

    python = config["command"][0]
    language = subprocess.run(
        [
            python,
            "-c",
            "import platform; print(platform.python_implementation(), platform.python_version())",
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    installed = subprocess.run(
        [
            python,
            "-c",
            "import importlib.metadata, json; print(json.dumps(sorted([d.metadata['Name'].lower(), d.version] "
            "for d in importlib.metadata.distributions())))",
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    # git から入れたライブラリの、取得元と commit（pip と uv が、入れたときに direct_url.json に書く）
    from_git = subprocess.run(
        [
            python,
            "-c",
            "import importlib.metadata, json; print(json.dumps(sorted([d.metadata['Name'].lower(), u['url'], "
            "u['vcs_info']['commit_id']] for d in importlib.metadata.distributions() "
            "for u in [json.loads(d.read_text('direct_url.json') or '{}')] if 'vcs_info' in u)))",
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    _write(
        CODE_FILE,
        {
            "language": language,
            "dependencies": json.loads(installed),
            "gitDependencies": json.loads(from_git),
            "setupCommand": config["setup_command"],
            "command": config["command"],
            "environmentVariables": sorted(map(list, variables.items())),
        },
    )
    for path in config["outputs"]:
        target = RUN_OUTPUT / "outputs" / path
        target.parent.mkdir(parents=True, exist_ok=True)
        (shutil.copytree if Path(path).is_dir() else shutil.copyfile)(path, target)
