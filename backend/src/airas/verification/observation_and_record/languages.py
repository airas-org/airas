"""実験コードの言語ごとに変わるもの。どの言語かは、実行の設定（verification/execution.json）の languages が決める。

languages は、研究が自分で書く実験コードと、その起動のコード（code_paths）の言語の並び。先頭は、実験の命令で起動する言語。使うライブラリの言語は問わない。
言語を足すときは、ここの LANGUAGES に 1 つ足し、関数の呼び出しの観測を observers/function_calls/<言語>.py に作る。
"""

import functools
import json
import os
import re
import subprocess
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from airas.verification.constants import EXECUTION
from airas.verification.observation_and_record.targets.libraries import in_folder


@dataclass(frozen=True)
class Language:
    # 準備のコマンドに足す環境変数
    build_environment: dict[str, str]
    # 実験の命令 → 言語の版、依存するライブラリの名前と版、git から入れたものの名前と取得元と commit
    libraries: Callable[[list[str]], tuple[str, list, list]]
    # 実験の処理系の実行ファイルと、パッケージの置き場（処理系が自分で見つけるなら空）と、仕様 S が名前で指すライブラリの部品 → 実験の環境にあるか。検証の側で調べる言語なら None
    find_library_names: Callable[[str, list[str], list[str]], list[dict]] | None
    # libraries が、実験の命令の Python に、版とパッケージを聞くか
    lists_python: bool
    # 実験の命令と、実験のプロセスが読み込んだ共有ライブラリの場所 → 言語の処理系か、libraries が返した依存ライブラリのものか
    owns_library: Callable[[list[str], str], bool]


def _output(
    command: list[str],
    folder: Path = Path("."),
    variables: dict[str, str] | None = None,
) -> str:
    return subprocess.run(
        command,
        cwd=folder,
        check=True,
        capture_output=True,
        text=True,
        env=os.environ | (variables or {}),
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


@functools.cache
def _python_standard_library(python: str) -> str:
    return os.path.realpath(
        _output(
            [python, "-c", "import sysconfig; print(sysconfig.get_path('stdlib'))"]
        ).strip()
    )


def _python_owns(command: list[str], library: str) -> bool:
    """実験の Python の標準ライブラリの置き場にあるか（パッケージのファイルは、パッケージの記録で調べる）。"""
    return in_folder(library, [_python_standard_library(command[0])])


def _find_python_names(python: str, folders: list[str], names: list[str]) -> list[dict]:
    script = Path(__file__).parent / "targets" / "library.py"
    return json.loads(
        _output(
            [python, str(script), json.dumps(names)],
            EXECUTION,
            {"PYTHONPATH": os.pathsep.join(folders)} if folders else None,
        )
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


@functools.cache
def _rust_folders() -> tuple[str, str]:
    """Rust の処理系の置き場と、ビルドの出力の置き場。"""
    return (
        os.path.realpath(_output(["rustc", "--print", "sysroot"]).strip()),
        os.path.realpath(os.environ.get("CARGO_TARGET_DIR", "target")),
    )


def _rust_owns(command: list[str], library: str) -> bool:
    """Rust の処理系のものか、Cargo.lock にある外部のクレートが、ビルドで作ったか、配っているものか。"""
    sysroot, target = _rust_folders()
    if library.startswith(sysroot + os.sep):
        return True
    crates = locked_crates(Path("Cargo.lock").read_text())[0]
    names = {name for name, _ in crates}
    # クレートのビルドのコード（build.rs）が作ったもの: target/<profile>/build/<クレート>-<ハッシュ>/
    if library.startswith(target + os.sep):
        built = re.search(r"/build/(.+)-[0-9a-f]{16}/", library)
        linked = re.search(r"/deps/lib(.+)-[0-9a-f]{16}\.so$", library)
        return (built is not None and built.group(1) in names) or (
            linked is not None
            and linked.group(1) in {name.replace("-", "_") for name in names}
        )
    # クレートが配っているもの: registry/src/<取得元>/<クレート>-<版>/
    parts = Path(library).parts
    return any(
        parts[i : i + 2] == ("registry", "src")
        and parts[i + 3 : i + 4] in [(f"{name}-{version}",) for name, version in crates]
        for i in range(len(parts))
    )


LANGUAGES = {
    "python": Language(
        build_environment={},
        libraries=_python_libraries,
        find_library_names=_find_python_names,
        lists_python=True,
        owns_library=_python_owns,
    ),
    "rust": Language(
        # 呼び出しの観測が、戻り値の場所を LLVM IR から読む
        build_environment={"RUSTFLAGS": "--emit=llvm-ir"},
        libraries=_rust_libraries,
        # 仕様 S が指すクレートは、証明の検査（verifiers/formalization_faithfulness/proof.py）が Cargo.lock と比べる
        find_library_names=None,
        lists_python=False,
        owns_library=_rust_owns,
    ),
}


def asked_by_command(languages: list[str]) -> list[str]:
    """languages のうち、版と依存ライブラリを、実験の命令から調べるもの。先頭でない Python は、命令からはどれか分からないので、観測した処理系から調べる。"""
    return [
        name
        for place, name in enumerate(languages)
        if place == 0 or not LANGUAGES[name].lists_python
    ]
