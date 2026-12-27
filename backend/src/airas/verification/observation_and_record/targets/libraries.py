"""実験のプロセスが読み込んだ共有ライブラリ（OS の観測が記録したもの）を、どこのものかで分ける。

Python のパッケージのファイル、実験が使った Python の処理系、実験コードの言語の処理系と依存ライブラリ、OS のパッケージのどれでもないものが、不明なライブラリ。
"""

import importlib.metadata
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

PYTHON_LIBRARY = re.compile(r"^libpython(\d+\.\d+)[a-z]*\.so")
PYTHON_PROGRAM = re.compile(r"^python(\d+\.\d+)[a-z]*$")
PACKAGE_FOLDERS = ("site-packages", "dist-packages")


def python_packages(folders: list[str]) -> tuple[list, list, set[str]]:
    """Python のパッケージの置き場 folders にあるパッケージの、名前と版、git から入れたものの名前と取得元と commit、パッケージのファイルの場所。"""
    packages: set[tuple[str, str]] = set()
    from_git: set[tuple[str, str, str]] = set()
    files: set[str] = set()
    for distribution in importlib.metadata.distributions(path=folders):
        name = distribution.metadata["Name"]
        if name is None:
            continue
        packages.add((name.lower(), distribution.version))
        # git から入れたものは、pip と uv が、入れたときに direct_url.json に書く
        direct = json.loads(distribution.read_text("direct_url.json") or "{}")
        if "vcs_info" in direct:
            from_git.add((name.lower(), direct["url"], direct["vcs_info"]["commit_id"]))
        files.update(
            os.path.realpath(distribution.locate_file(file))
            for file in distribution.files or []
        )
    return sorted(map(list, packages)), sorted(map(list, from_git)), files


def used_pythons(
    libraries: list[str], programs: list[str]
) -> tuple[list[str], list[str], list[str]]:
    """実験が使った Python の処理系（読み込んだ libpython と、起動したプログラム）の、版（CPython 3.12.3 など）、実行ファイル、処理系のものの場所（本体のファイルと、標準ライブラリの置き場）。"""
    folders: set[str] = set()
    # 処理系の置き場（lib か lib64 と、bin の 1 つ上）と、短い版
    places: set[tuple[Path, str]] = set()
    for library in libraries:
        found = PYTHON_LIBRARY.match(os.path.basename(library))
        above = [p for p in Path(library).parents if p.name in ("lib", "lib64")]
        if found and above:
            # 処理系の本体（libpython）も、処理系のもの
            folders.add(library)
            places.add((above[0].parent, found.group(1)))
    for program in programs:
        if found := PYTHON_PROGRAM.match(os.path.basename(program)):
            places.add((Path(program).parents[1], found.group(1)))
    versions, interpreters = set(), []
    for prefix, short in sorted(places):
        interpreter = prefix / "bin" / f"python{short}"
        if interpreter.is_file():
            interpreters.append(str(interpreter))
            versions.add(
                subprocess.run(
                    [
                        str(interpreter),
                        "-c",
                        "import platform; print(platform.python_implementation(), platform.python_version())",
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                ).stdout.strip()
            )
        else:
            versions.add(f"Python {short}")
        folders.update(
            os.path.realpath(prefix / name / f"python{short}")
            for name in ("lib", "lib64")
        )
    return sorted(versions), interpreters, sorted(folders)


def in_folder(path: str, folders: list[str]) -> bool:
    """path が、folders のどれかか、その下にあり、Python のパッケージの置き場の下ではないか。"""
    return any(
        path == folder
        or path.startswith(folder + os.sep)
        and not set(Path(path[len(folder) :]).parts) & set(PACKAGE_FOLDERS)
        for folder in folders
    )


def in_os_package(path: str) -> bool:
    """path が、OS のパッケージ（dpkg か rpm）のファイルか。"""
    query = next(
        (
            command
            for command in (["dpkg-query", "-S"], ["rpm", "-qf"])
            if shutil.which(command[0])
        ),
        None,
    )
    if query is None:
        return False
    # /lib が /usr/lib へのリンクになっている OS では、パッケージの側の記録が /lib のままのことがある
    places = [path, path.removeprefix("/usr")] if path.startswith("/usr/") else [path]
    return any(
        subprocess.run([*query, place], capture_output=True).returncode == 0
        for place in places
    )
