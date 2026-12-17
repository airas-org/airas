"""Lean のビルドの道具 lake を動かす。"""

import subprocess
from pathlib import Path


def build(project: Path, *targets: str) -> None:
    subprocess.run(["lake", "build", *targets], cwd=project, check=True)


def run_lean_file(
    project: Path, file: Path | str, check: bool = False
) -> subprocess.CompletedProcess[str]:
    """プロジェクトの環境で、Lean のファイルを 1 本動かす。"""
    return subprocess.run(
        ["lake", "env", "lean", str(file)],
        cwd=project,
        check=check,
        capture_output=True,
        text=True,
    )
