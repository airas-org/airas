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


def charon(crate: Path, compiled: Path, opaque: list[str], included: list[str]) -> None:
    """クレートのライブラリの側（src/lib.rs からたどれるもの）を、Charon で読み、compiled に書く。
    opaque は、中身を見ない名前（外部のクレートは、Lean では名前と型だけになる）。included は、その中でも中身を見る型。"""
    options = [part for name in opaque for part in ("--opaque", name)]
    options += [part for name in included for part in ("--include", name)]
    _run(
        [
            "charon",
            "cargo",
            "--preset=aeneas",
            *options,
            "--dest-file",
            str(compiled),
            "--",
            "--lib",
        ],
        crate,
    )


def aeneas(crate: Path, compiled: Path, destination: Path) -> tuple[bool, str]:
    """Charon の出力 compiled を、Aeneas で Lean に変換して、フォルダ destination に書く。Lean での名前と Rust での名前の表（translation.json）も書く。
    すべて変換できたかと、ログを返す。変換できない関数があっても、ほかの関数の Lean は書く。"""
    passed = {n: os.environ[n] for n in PASSED_VARIABLES if n in os.environ}
    done = subprocess.run(
        [
            "aeneas",
            "-backend",
            "lean",
            "-no-progress-bar",
            "-max-error-spans",
            "1000",
            "-emit-json",
            "-dest",
            str(destination),
            str(compiled),
        ],
        cwd=crate,
        env=passed,
        capture_output=True,
        text=True,
    )
    return done.returncode == 0, done.stdout + done.stderr
