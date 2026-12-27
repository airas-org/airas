"""実験の環境（計算機、GPU、並列の環境変数）を記録する。"""

import math
import os
import platform
import shutil
import subprocess
from pathlib import Path

from airas.verification.constants import THREAD_COUNT_VARIABLES
from airas.verification.observation_and_record.languages import (
    LANGUAGES,
    asked_by_command,
)
from airas.verification.observation_and_record.targets.libraries import (
    in_folder,
    in_os_package,
    python_packages,
    used_pythons,
)


def _gpu_names() -> list[str]:
    if not shutil.which("nvidia-smi"):
        return []
    listed = subprocess.run(
        ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
        capture_output=True,
        text=True,
    ).stdout
    return [line.strip() for line in listed.splitlines() if line.strip()]


def environment_record() -> dict:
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


def parallelism_variables(parallelism: dict) -> dict[str, str]:
    """並列数を渡す環境変数。スレッドの数を決めるものと、使える GPU の指定。"""
    return {
        name: str(parallelism["threadCount"]) for name in THREAD_COUNT_VARIABLES
    } | {
        "CUDA_VISIBLE_DEVICES": ",".join(str(n) for n in range(parallelism["gpuCount"]))
    }


def code_record(config: dict, variables: dict[str, str], observed: dict) -> dict:
    """実験の言語の版と、依存するライブラリ（git から入れたものは取得元と commit）と、実験の命令。
    observed は OS の観測の記録。読み込んだ共有ライブラリ（libraries）、開いたファイルがある Python のパッケージの置き場（packageFolders）、起動したプログラム（programs）を読む。
    読み込んだ共有ライブラリのうち、依存ライブラリにも、言語の処理系にも、OS にも入っていないものを、unknownLibraries に入れる。"""
    languages, command = config["languages"], config["command"]
    libraries = observed["libraries"]
    packages, packages_from_git, package_files = python_packages(
        observed["packageFolders"]
    )
    asked = asked_by_command(languages)
    # 実験の命令の Python のほかに起動した Python は、版を記録しないので、その処理系のものを、知っているものに数えない
    by_command = any(LANGUAGES[name].lists_python for name in asked)
    pythons, _, python_folders = used_pythons(
        libraries, [] if by_command else observed["programs"]
    )
    versions: list[str] = []
    dependencies: list[list[str]] = []
    from_git: list[list[str]] = []

    def add(prefix: str, listed: list, listed_from_git: list) -> None:
        dependencies.extend([prefix + name, version] for name, version in listed)
        from_git.extend([prefix + name, *rest] for name, *rest in listed_from_git)

    for name in languages:
        # 先頭でない言語の依存ライブラリは、名前の前に言語を付ける（ほかの言語の、同じ名前のものと見分けるため）
        prefix = "" if name == languages[0] else f"{name}:"
        if name in asked:
            version, listed, listed_from_git = LANGUAGES[name].libraries(command)
            versions.append(version)
            add(prefix, listed, listed_from_git)
        else:
            versions.extend(pythons)
            add(prefix, packages, packages_from_git)
    if not any(LANGUAGES[name].lists_python for name in languages):
        # 自分で書くコードに Python が無い実験では、使った Python の版と、そのパッケージも、依存ライブラリ
        add("", [["python", version] for version in pythons], [])
        add("python:", packages, packages_from_git)
    return {
        "languages": versions,
        "dependencies": sorted(dependencies),
        "gitDependencies": sorted(from_git),
        "setupCommand": config["setup_command"],
        "command": command,
        "environmentVariables": sorted(map(list, variables.items())),
        "unknownLibraries": [
            library
            for library in libraries
            if not (
                library in package_files
                or in_folder(library, python_folders)
                or any(LANGUAGES[name].owns_library(command, library) for name in asked)
                or in_os_package(library)
            )
        ],
    }


def library_names(config: dict, observed: dict, names: list[str]) -> list[dict] | None:
    """仕様 S が名前で指すライブラリの部品 names が、実験の環境にあるか。検証の側で調べる言語だけなら None。observed は OS の観測の記録。"""
    for name in config["languages"]:
        find = LANGUAGES[name].find_library_names
        if find is None:
            continue
        if name in asked_by_command(config["languages"]):
            return find(config["command"][0], [], names)
        _, interpreters, _ = used_pythons(observed["libraries"], observed["programs"])
        # 処理系が 2 つ以上あれば、どれにもあるときだけ、あるとする
        found = [find(i, observed["packageFolders"], names) for i in interpreters]
        missing = [{"name": part, "found": False} for part in names]
        return [
            min(parts, key=lambda part: part["found"])
            for parts in zip(*(found or [missing]), strict=True)
        ]
    return None
