"""推論サーバーを使う研究のために足した部品の確かめ。サーバーの用意（配布物か、宣言した tag から組む）と起動と記録、GPU の測り方、
鍵の無い上流への中継、レスポンスの欄の値、chat template の照合。

本物の推論サーバーと、本物のモデルは使わない（サーバーは、応答を返すだけの作り物）。"""

import hashlib
import json
import os
import socket
import subprocess
import sys
import tarfile
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from airas.verification.observation_and_record.observers import (
    llm_proxy,
    process_monitor,
)
from airas.verification.observation_and_record.targets import inference_server

# 作り物のサーバー。起動のときに 2 行を出力し、/health と、読み込んだモデルのパスを返す問い合わせに答える
FAKE_SERVER = """
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
print("load_model: initializing, n_slots = 1", flush=True)
print("a line that is not kept", flush=True)
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"status": "ok"} if self.path == "/health" else {"model_path": sys.argv[2], "total_slots": 1}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *arguments):
        pass
HTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
"""


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def test_the_server_is_prepared_started_measured_and_recorded(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    inference_server.RUN_OUTPUT.mkdir()
    Path("source").mkdir()
    Path("source/fake_server.py").write_text(FAKE_SERVER)
    with tarfile.open("source/server.tar.gz", "w:gz") as archive:
        archive.add("source/fake_server.py", arcname="fake_server.py")
    Path("source/model.bin").write_bytes(b"weights")
    port = free_port()
    server = {
        "archive": {
            "location": "source/server.tar.gz",
            "path": "server/server.tar.gz",
            "extract_to": "server",
        },
        "model": {"location": "source/model.bin", "path": "models/model.bin"},
        "command": [
            sys.executable,
            "server/fake_server.py",
            str(port),
            "models/model.bin",
        ],
        "parallelism": {"threadCount": 1, "processCount": 1, "gpuCount": 0},
        "ready_url": f"http://127.0.0.1:{port}/health",
        "queries": {"props": f"http://127.0.0.1:{port}/props"},
        "loaded_model_keys": ["props", "model_path"],
        "log_pattern": "n_slots",
    }
    started, record = inference_server.start_inference_server(server)
    try:
        sampled = process_monitor._new_peak()
        process_monitor._sample(sampled, started.pid, {})
        # 止めるときの VmHWM が、実行中に読んだ値より小さい場合
        inference_server.stop_inference_server(
            started, server, record, sampled, 5_000_000 * 1024
        )
    finally:
        started.kill()
    written = json.loads(
        (inference_server.RUN_OUTPUT / "inference_server.json").read_text()
    )
    assert written["archive"] == {
        "location": "source/server.tar.gz",
        "checksum": hashlib.sha256(
            Path("source/server.tar.gz").read_bytes()
        ).hexdigest(),
    }
    assert written["model"] == {
        "location": "source/model.bin",
        "path": "models/model.bin",
        "checksum": hashlib.sha256(b"weights").hexdigest(),
    }
    assert written["queries"] == {
        "props": {"model_path": "models/model.bin", "total_slots": 1}
    }
    assert written["loadedModel"] == {
        "path": "models/model.bin",
        "checksum": hashlib.sha256(b"weights").hexdigest(),
    }
    assert written["command"] == server["command"]
    assert ["OMP_NUM_THREADS", "1"] in written["environmentVariables"]
    usage = written["usage"]
    assert usage["final"]["maxMemoryMebibytes"] == 5_000_000
    assert usage["configured"] == server["parallelism"]
    assert (
        usage["sampled"]["peakProcessCount"] == 1
        and usage["sampled"]["peakThreadCount"] >= 1
        and usage["sampled"]["peakMemoryMebibytes"] > 0
    )
    assert (
        usage["final"]["maxMemoryMebibytes"] >= usage["sampled"]["peakMemoryMebibytes"]
    )
    # ログは、宣言した形に合う行だけが残り、すべての出力のファイルは残らない
    assert (
        inference_server.RUN_OUTPUT / "inference_server.log"
    ).read_text() == "load_model: initializing, n_slots = 1\n"
    assert not inference_server.INFERENCE_SERVER_FULL_LOG.exists()
    assert started.poll() is not None


def test_a_local_image_and_model_folder_are_checksummed_in_place(tmp_path, monkeypatch):
    # 計算機の上の大きな配布物（コンテナのイメージ）とモデルのフォルダは、写さない。フォルダのチェックサムは、相対パスとチェックサムの行の並びから
    monkeypatch.chdir(tmp_path)
    inference_server.RUN_OUTPUT.mkdir()
    Path("shared/model/sub").mkdir(parents=True)
    Path("shared/blobs").mkdir()
    Path("shared/image.sif").write_bytes(b"image")
    Path("shared/blobs/weights").write_bytes(b"weights")
    Path("shared/model/weights.safetensors").symlink_to(Path("../blobs/weights"))
    Path("shared/model/sub/config.json").write_text("{}")
    Path("shared/model/chat_template.jinja").write_text("{{ messages }}")
    Path("fake_server.py").write_text(FAKE_SERVER)
    port = free_port()
    model = str(tmp_path / "shared/model")
    server = {
        "archive": {"location": "shared/image.sif"},
        "model": {"location": model},
        "chat_template_file": f"{model}/chat_template.jinja",
        "command": [sys.executable, "fake_server.py", str(port), model],
        "parallelism": {"threadCount": 1, "processCount": 1, "gpuCount": 0},
        "ready_url": f"http://127.0.0.1:{port}/health",
        "queries": {"models": f"http://127.0.0.1:{port}/v1/models"},
        "loaded_model_keys": ["models", "model_path"],
        "log_pattern": "n_slots",
    }
    started, record = inference_server.start_inference_server(server)
    started.kill()
    started.wait()
    sha = lambda data: hashlib.sha256(data).hexdigest()  # noqa: E731
    folder = sha(
        f"chat_template.jinja {sha(b'{{ messages }}')}\nsub/config.json {sha(b'{}')}\nweights.safetensors {sha(b'weights')}\n".encode()
    )
    assert record["archive"] == {
        "location": "shared/image.sif",
        "checksum": sha(b"image"),
    }
    assert record["model"] == {"location": model, "path": model, "checksum": folder}
    assert record["loadedModel"] == {"path": model, "checksum": folder}
    assert record["chatTemplate"] == "{{ messages }}"
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "fake_server.py",
        "inference_server.full.log",
        "run-output",
        "shared",
    ]


def tagged_repository(tmp_path) -> tuple[str, str]:
    """作り物のサーバーを置いて、tag v1 を付けたリポジトリ。その場所（URL）と commit。"""
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    (upstream / "fake_server.py").write_text(FAKE_SERVER)
    git = [
        "git",
        "-C",
        str(upstream),
        "-c",
        "user.name=test",
        "-c",
        "user.email=test@example.com",
    ]
    subprocess.run(["git", "init", "--quiet", str(upstream)], check=True)
    subprocess.run(git + ["add", "."], check=True)
    subprocess.run(git + ["commit", "--quiet", "-m", "server"], check=True)
    subprocess.run(git + ["tag", "v1"], check=True)
    return upstream.as_uri(), subprocess.run(
        git + ["rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()


def declared_source(location: str, commit: str) -> dict:
    # 組む手順の代わりに、写すだけ。版の表示は、取り出した commit の頭を出す
    return {
        "repository": location,
        "tag": "v1",
        "commit": commit,
        "path": "server/src",
        "modules": ["cuda/12.9.2"],
        "configure": [
            sys.executable,
            "-c",
            "import os; os.makedirs('server/build', exist_ok=True)",
        ],
        "build": [
            sys.executable,
            "-c",
            "import shutil; shutil.copy('server/src/fake_server.py', 'server/build/fake_server.py')",
        ],
        "version_command": [
            "git",
            "-C",
            "server/src",
            "log",
            "-1",
            "--format=version: 1 (%h)",
        ],
    }


def test_the_server_is_built_from_the_declared_tag(tmp_path, monkeypatch):
    location, commit = tagged_repository(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LOADEDMODULES", "gcc/13:cuda/12.9.2")
    Path("source").mkdir()
    Path("source/model.bin").write_bytes(b"weights")
    port = free_port()
    server: dict[str, Any] = {
        "source": declared_source(location, commit),
        "model": {"location": "source/model.bin", "path": "models/model.bin"},
        "command": [
            sys.executable,
            "server/build/fake_server.py",
            str(port),
            "models/model.bin",
        ],
        "parallelism": {"threadCount": 1, "processCount": 1, "gpuCount": 0},
        "ready_url": f"http://127.0.0.1:{port}/health",
        "queries": {"props": f"http://127.0.0.1:{port}/props"},
        "loaded_model_keys": ["props", "model_path"],
        "log_pattern": "n_slots",
    }
    started, record = inference_server.start_inference_server(server)
    started.kill()
    started.wait()
    short = subprocess.run(
        ["git", "-C", "server/src", "rev-parse", "--short", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    assert "archive" not in record
    assert record["source"] == {
        "repository": location,
        "tag": "v1",
        "commit": commit,
        "loadedModules": ["gcc/13", "cuda/12.9.2"],
        "configure": server["source"]["configure"],
        "build": server["source"]["build"],
        "version": f"version: 1 ({short})",
    }
    assert record["loadedModel"] == {
        "path": "models/model.bin",
        "checksum": hashlib.sha256(b"weights").hexdigest(),
    }


@pytest.mark.parametrize(
    "change",
    [
        {"commit": "0" * 40},
        {"modules": ["cuda/13.0"]},
        {"version_command": [sys.executable, "-c", "print('version: 0 (unknown)')"]},
    ],
)
def test_a_build_that_differs_from_the_declaration_stops(tmp_path, monkeypatch, change):
    location, commit = tagged_repository(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LOADEDMODULES", "cuda/12.9.2")
    with pytest.raises(SystemExit):
        inference_server._build_from_source(declared_source(location, commit) | change)


def test_gpu_memory_is_summed_over_the_process_tree(tmp_path, monkeypatch):
    # 作り物の nvidia-smi。このプロセスが GPU 2 枚を使い、ほかのプロセス（1 番）の値は、数を返さない
    fake = tmp_path / "bin/nvidia-smi"
    fake.parent.mkdir()
    fake.write_text(
        f"#!/bin/sh\necho '{os.getpid()}, 1500'\necho '{os.getpid()}, 500'\necho '1, [N/A]'\n"
    )
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}{os.pathsep}{os.environ['PATH']}")
    processes = process_monitor._gpu_processes()
    assert processes == {os.getpid(): 2000, 1: 0}
    peak = process_monitor._new_peak()
    process_monitor._sample(peak, os.getpid(), processes)
    assert peak["peakGpuProcessCount"] == 1 and peak["peakGpuMemoryMebibytes"] == 2000


def test_the_proxy_adds_no_key_when_none_is_given(tmp_path):
    seen = {}

    class Upstream(BaseHTTPRequestHandler):
        def do_POST(self):
            seen["authorization"] = self.headers["Authorization"]
            body = b"{}"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *arguments):
            pass

    upstream = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
    threading.Thread(target=upstream.serve_forever, daemon=True).start()
    proxy = llm_proxy.serve(
        f"http://127.0.0.1:{upstream.server_port}/v1", None, 0, tmp_path / "log.jsonl"
    )
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{proxy.server_port}/v1/chat/completions",
        data=b'{"messages": []}',
        method="POST",
    )
    assert urllib.request.urlopen(request).status == 200
    assert seen == {"authorization": None}
    upstream.shutdown()
    proxy.shutdown()
