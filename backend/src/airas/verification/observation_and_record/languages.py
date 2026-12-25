"""実験コードの言語ごとに変わるもの。どの言語かは、実行の設定（verification/execution.json）の language が決める。

language は、研究が自分で書く実験コードと、その起動のコード（code_paths）の言語。使うライブラリの言語は問わない。
言語を足すときは、ここの LANGUAGES に 1 つ足し、関数の呼び出しの観測を observers/function_calls/<言語>.py に作る。
"""

import json
import subprocess
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from airas.verification.constants import EXECUTION


@dataclass(frozen=True)
class Language:
    # 準備のコマンドに足す環境変数
    build_environment: dict[str, str]
    # 実験の命令 → 言語の版、依存するライブラリの名前と版、git から入れたものの名前と取得元と commit
    libraries: Callable[[list[str]], tuple[str, list, list]]
    # 実験の命令と、仕様 S が名前で指すライブラリの部品 → 実験の環境にあるか。検証の側で調べる言語なら None
    find_library_names: Callable[[list[str], list[str]], list[dict]] | None


def _output(command: list[str], folder: Path = Path(".")) -> str:
    return subprocess.run(
        command, cwd=folder, check=True, capture_output=True, text=True
    ).stdout


def _python_libraries(command: list[str]) -> tuple[str, list, list]:
    """実験の Python の版と、その環境に入っているライブラリ。"""
    python = command[0]
    language = _output(
        [
            python,
            "-c",
            "import platform; print(platform.python_implementation(), platform.python_version())",
        ]
    ).strip()
    installed = _output(
        [
            python,
            "-c",
            "import importlib.metadata, json; print(json.dumps(sorted([d.metadata['Name'].lower(), d.version] "
            "for d in importlib.metadata.distributions())))",
        ]
    )
    # git から入れたライブラリの、取得元と commit（pip と uv が、入れたときに direct_url.json に書く）
    from_git = _output(
        [
            python,
            "-c",
            "import importlib.metadata, json; print(json.dumps(sorted([d.metadata['Name'].lower(), u['url'], "
            "u['vcs_info']['commit_id']] for d in importlib.metadata.distributions() "
            "for u in [json.loads(d.read_text('direct_url.json') or '{}')] if 'vcs_info' in u)))",
        ]
    )
    return language, json.loads(installed), json.loads(from_git)


def _find_python_names(command: list[str], names: list[str]) -> list[dict]:
    script = Path(__file__).parent / "targets" / "library.py"
    return json.loads(
        _output([command[0], str(script), json.dumps(names)], folder=EXECUTION)
    )


def locked_crates(lock: str) -> tuple[list[list[str]], list[list[str]]]:
    """Cargo.lock にある外部のクレートの、名前と版。git から入れたものは、名前、取得元、commit も。"""
    packages = [p for p in tomllib.loads(lock)["package"] if "source" in p]
    from_git = []
    for package in packages:
        kind, _, location = package["source"].partition("+")
        if kind == "git":
            url, _, commit = location.partition("#")
            from_git.append([package["name"], url.partition("?")[0], commit])
    return sorted([p["name"], p["version"]] for p in packages), sorted(from_git)


def _rust_libraries(command: list[str]) -> tuple[str, list, list]:
    """Rust の版（rustc 1.101.0 など）と、Cargo.lock にある外部のクレート。"""
    version = " ".join(_output(["rustc", "--version"]).split()[:2])
    return version, *locked_crates(Path("Cargo.lock").read_text())


LANGUAGES = {
    "python": Language(
        build_environment={},
        libraries=_python_libraries,
        find_library_names=_find_python_names,
    ),
    "rust": Language(
        # 呼び出しの観測が、戻り値の場所を LLVM IR から読む
        build_environment={"RUSTFLAGS": "--emit=llvm-ir"},
        libraries=_rust_libraries,
        # 仕様 S が指すクレートは、証明の検査（verifiers/formalization_faithfulness/proof.py）が Cargo.lock と比べる
        find_library_names=None,
    ),
}
