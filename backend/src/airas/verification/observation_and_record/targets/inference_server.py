"""推論サーバーを、実験のプロセスの外で、宣言したとおりに用意して起動し、読み込んだモデル、版、メモリ、ログを記録する。"""

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from airas.verification.constants import (
    INFERENCE_SERVER_FILE,
    INFERENCE_SERVER_LOG_FILE,
    RUN_OUTPUT,
)
from airas.verification.observation_and_record.observers.process_monitor import (
    process_status,
    process_tree,
)
from airas.verification.observation_and_record.run_output import write_run_output
from airas.verification.observation_and_record.targets.environment import (
    parallelism_variables,
)

# 推論サーバーの出力のすべて。大きいので、artifact には入れない（宣言した形に合う行だけを、run-output/ に残す）
INFERENCE_SERVER_FULL_LOG = Path("inference_server.full.log")
# 推論サーバーが応答するまで待つ時間（秒）。モデルの読み込みに、数分かかることがある
INFERENCE_SERVER_START_TIMEOUT = 1800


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
        download(item["location"], Path(item["path"]))
        if "path" in item
        else checksum(Path(item["location"]))
    )


def start_inference_server(server: dict) -> tuple[subprocess.Popen, dict]:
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
    variables = parallelism_variables(server["parallelism"])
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
    record["loadedModel"] = {"path": str(loaded), "checksum": checksum(loaded)}
    return started, record | {
        "command": server["command"],
        "environmentVariables": sorted(map(list, variables.items())),
    }


def stop_inference_server(
    started: subprocess.Popen,
    server: dict,
    record: dict,
    sampled: dict,
    max_memory_kibibytes: int,
) -> None:
    """推論サーバーを止め、記録（inference_server.json）と、ログのうち宣言した形に合う行（inference_server.log）を書く。"""
    # 止める前に、OS が持っている、サーバーのプロセスの木の、プロセスごとの最大のメモリ使用量（KiB）を読み、最大のものを取る
    # （実行中の測定も、木の中で最大のプロセスの値。コンテナで動かすと、モデルを持つのは子のプロセス）
    # VmHWM は、それまでの最大を残さないことがあるので、実行中に読んだ VmHWM の最大（max_memory_kibibytes）とも比べる
    final = math.ceil(
        max(
            max_memory_kibibytes,
            *(
                int(process_status(process).get("VmHWM", "0 kB").split()[0])
                for process in process_tree(started.pid)
            ),
            0,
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
    write_run_output(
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


def download(location: str, path: Path) -> str:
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


def checksum(path: Path) -> str:
    """SHA-256。フォルダなら、中のすべてのファイルの「相対パス SHA-256」の行を、パスの順に並べたものの SHA-256（リンクは先をたどる）。"""
    if path.is_dir():
        files = sorted(
            (file.relative_to(path).as_posix(), file)
            for file in path.rglob("*")
            if file.is_file()
        )
        return hashlib.sha256(
            "".join(f"{name} {checksum(file)}\n" for name, file in files).encode()
        ).hexdigest()
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while block := file.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()
