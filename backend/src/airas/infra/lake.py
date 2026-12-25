"""Lean のビルドの道具 lake を動かす。"""

import subprocess
from pathlib import Path


def build(project: Path, *targets: str) -> None:
    subprocess.run(["lake", "build", *targets], cwd=project, check=True)


def try_build(project: Path, target: str) -> tuple[bool, str]:
    """ビルドして、通ったかと、出力を返す。"""
    done = subprocess.run(
        ["lake", "build", target],
        cwd=project,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    return done.returncode == 0, done.stdout


def run_lean_file(
    project: Path, file: Path | str, check: bool = False
) -> subprocess.CompletedProcess[str]:
    """プロジェクトの環境で、Lean のファイルを 1 本動かす。Lean のメッセージは stdout に溜め、標準エラーへの出力はその場でそのまま出す。"""
    return subprocess.run(
        ["lake", "env", "lean", "-DstderrAsMessages=false", str(file)],
        cwd=project,
        check=check,
        stdout=subprocess.PIPE,
        text=True,
    )
