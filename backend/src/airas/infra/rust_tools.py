"""Rust の道具（cargo、Charon、Aeneas）を動かす。"""

import json
import os
import re
import subprocess
from pathlib import Path

# 端末の制御の文字と、進み具合の行
DECORATION = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|^.*\[[#-]+\] *\d+/\d+.*$", re.M)

# 外部のクレートのビルドのコード（build.rs など）が動くので、鍵の入った環境変数は渡さない
PASSED_VARIABLES = ("PATH", "HOME", "CARGO_HOME", "RUSTUP_HOME")


def readable(output: str) -> str:
    """道具の出力から、飾りと進み具合を除いたもの。最初のエラーから 2000 字（エラーの行が無ければ、終わりの 2000 字）。"""
    text = DECORATION.sub("", output.replace("\r", "\n"))
    lines = [line for line in text.splitlines() if line.strip()]
    for number, line in enumerate(lines):
        if "error" in line.lower():
            return "\n".join(lines[number:])[:2000]
    return "\n".join(lines)[-2000:]


def _run(command: list[str], crate: Path) -> str:
    passed = {n: os.environ[n] for n in PASSED_VARIABLES if n in os.environ}
    done = subprocess.run(
        command, cwd=crate, env=passed, capture_output=True, text=True
    )
    if done.returncode != 0:
        raise RuntimeError(
            f"{command[0]} が失敗した: {readable(done.stdout + done.stderr)}"
        )
    return done.stdout


def metadata(crate: Path) -> dict:
    """クレートと、Cargo.lock で決まった依存のクレートの情報。Cargo.lock が Cargo.toml と合わなければ、失敗する。"""
    return json.loads(
        _run(["cargo", "metadata", "--format-version", "1", "--locked"], crate)
    )


def convert_to_lean(crate: Path, name: str, destination: Path) -> None:
    """クレート（名前 name）のライブラリの側（src/lib.rs からたどれるもの）を、Aeneas で Lean に変換して、フォルダ destination に書く。
    外部のクレートを呼ぶ部分は変換できないので、src/main.rs の側に置く。"""
    compiled = f"{name}.llbc"
    _run(
        ["charon", "cargo", "--preset=aeneas", "--dest-file", compiled, "--", "--lib"],
        crate,
    )
    _run(["aeneas", "-backend", "lean", "-dest", str(destination), compiled], crate)
