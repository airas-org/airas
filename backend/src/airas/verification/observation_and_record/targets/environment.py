"""実験の環境（計算機、GPU、並列の環境変数）を記録する。"""

import json
import math
import os
import platform
import shutil
import subprocess
from pathlib import Path

from airas.verification.constants import THREAD_COUNT_VARIABLES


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


def code_record(config: dict, variables: dict[str, str]) -> dict:
    """実験の Python の版と、入っているライブラリ（git から入れたものは取得元と commit）と、実験の命令。"""
    python = config["command"][0]
    language = subprocess.run(
        [
            python,
            "-c",
            "import platform; print(platform.python_implementation(), platform.python_version())",
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    installed = subprocess.run(
        [
            python,
            "-c",
            "import importlib.metadata, json; print(json.dumps(sorted([d.metadata['Name'].lower(), d.version] "
            "for d in importlib.metadata.distributions())))",
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    # git から入れたライブラリの、取得元と commit（pip と uv が、入れたときに direct_url.json に書く）
    from_git = subprocess.run(
        [
            python,
            "-c",
            "import importlib.metadata, json; print(json.dumps(sorted([d.metadata['Name'].lower(), u['url'], "
            "u['vcs_info']['commit_id']] for d in importlib.metadata.distributions() "
            "for u in [json.loads(d.read_text('direct_url.json') or '{}')] if 'vcs_info' in u)))",
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return {
        "language": language,
        "dependencies": json.loads(installed),
        "gitDependencies": json.loads(from_git),
        "setupCommand": config["setup_command"],
        "command": config["command"],
        "environmentVariables": sorted(map(list, variables.items())),
    }
