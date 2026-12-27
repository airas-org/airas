"""実験の workflow の入口。宣言した実験を、観測を付けて走らせ、記録を run-output/ にまとめる。

宣言（verification/lean/Declarations.lean の declaredCommit）が指定する commit を取り出し、その中で、データを用意し、
推論サーバーと LLM の中継を立て、OS の観測を付けて実験を走らせ、記録を run-output/ に書く。
"""

import atexit
import json
import os
import shutil
import subprocess
from pathlib import Path

from airas.verification import declarations
from airas.verification._shared.execution_config import execution_config
from airas.verification.constants import (
    CODE_FILE,
    ENVIRONMENT_FILE,
    EXECUTION,
    LIBRARY_NAMES_FILE,
    LITERATURE_FILE,
    OBSERVED_OPERATIONS_FILE,
    PREPARED_FILE,
    REPOSITORY_COMMIT_FILE,
    RUN_OUTPUT,
    USAGE_FILE,
)
from airas.verification.observation_and_record.languages import LANGUAGES
from airas.verification.observation_and_record.observers.llm_proxy import (
    start_llm_proxy,
)
from airas.verification.observation_and_record.observers.process_monitor import (
    run_and_monitor,
)
from airas.verification.observation_and_record.run_output import write_run_output
from airas.verification.observation_and_record.targets.datasets import prepare_dataset
from airas.verification.observation_and_record.targets.environment import (
    code_record,
    environment_record,
    library_names,
    parallelism_variables,
)
from airas.verification.observation_and_record.targets.inference_server import (
    start_inference_server,
    stop_inference_server,
)
from airas.verification.observation_and_record.targets.literature import (
    fetch_literature,
)


def run(mode: str) -> None:
    # 主張の真偽は、この run（GitHub が振る番号と attempt）の値についてのもの。渡されていなければ、実験を始める前に止める
    github_run = {
        "id": int(os.environ["GITHUB_RUN_ID"]),
        "attempt": int(os.environ["GITHUB_RUN_ATTEMPT"]),
    }
    commit = declarations.declared_commit()
    named_functions = declarations.named_functions()
    subprocess.run(
        ["git", "worktree", "add", "--detach", str(EXECUTION), commit], check=True
    )
    # submodule は、commit が指すものを取り出す（取得元は .gitmodules。計算機の上のパスも受け付ける）。違う commit なら、下の --dirty に出る
    # submodule の中の submodule は取り出さない（取り出せない取得元を持つものがある）。要るものは、実験リポジトリの submodule に並べる
    subprocess.run(
        [
            "git",
            "-C",
            str(EXECUTION),
            "-c",
            "protocol.file.allow=always",
            "submodule",
            "update",
            "--init",
        ],
        check=True,
    )
    # 設定もデータの置き場も相対パスなので、取り出した場所に移って実行し、宣言した commit の中身だけを使う
    top = Path.cwd()
    os.chdir(EXECUTION)
    try:
        _execute(mode, named_functions)
    finally:
        os.chdir(top)
    shutil.rmtree(RUN_OUTPUT, ignore_errors=True)
    shutil.copytree(EXECUTION / RUN_OUTPUT, RUN_OUTPUT)
    # 取り出した commit の番号と、取り出した後に書き換えたファイルの有無は、実験コードとは別に記録する
    head = subprocess.run(
        [
            "git",
            "-C",
            str(EXECUTION),
            "describe",
            "--always",
            "--abbrev=40",
            "--dirty",
            "--exclude",
            "*",
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    write_run_output(REPOSITORY_COMMIT_FILE, {"commit": head, "run": github_run})
    # 仕様 S が名前で指すライブラリの部品が、実験の環境にあるか
    observed = json.loads((RUN_OUTPUT / OBSERVED_OPERATIONS_FILE).read_text())
    found = library_names(
        execution_config(EXECUTION), observed, declarations.library_names()
    )
    if found is not None:
        write_run_output(LIBRARY_NAMES_FILE, found)


def _execute(mode: str, named_functions: list[str]) -> None:
    config = execution_config()
    shutil.rmtree(RUN_OUTPUT, ignore_errors=True)
    RUN_OUTPUT.mkdir()
    write_run_output(
        PREPARED_FILE,
        [prepare_dataset(dataset, mode) for dataset in config["datasets"]],
    )
    write_run_output(LITERATURE_FILE, fetch_literature(config.get("literature", [])))
    proxy = config.get("llm_proxy")
    # 準備（依存のビルドのコードも動く）と実験のプロセスには、鍵を渡さない。鍵は、中継だけが使う
    environment = dict(os.environ)
    if proxy:
        environment.pop(proxy.get("key_variable"), None)
    subprocess.run(
        config["setup_command"],
        check=True,
        env=environment
        | {
            name: value
            for language in config["languages"]
            for name, value in LANGUAGES[language].build_environment.items()
        },
    )

    # 並列数は、スレッドの数を決める環境変数と、使える GPU の指定で渡す。mode（本番か試運転か）は RUN_MODE で渡す
    # （データを実験コードが作るときに、試運転では本番の問題を使わないため）
    parallelism = config["parallelism"]
    variables = parallelism_variables(parallelism) | {"RUN_MODE": mode}
    environment |= variables
    server = config.get("inference_server")
    if server:
        server_process, server_record = start_inference_server(server)
        atexit.register(
            server_process.kill
        )  # どこで止まっても、サーバーを残さない（止めた後なら、何もしない）
    if proxy:
        started = start_llm_proxy(proxy)
        # 実験のプロセスには、中継の場所だけを渡す
        variables[proxy["base_url_variable"]] = f"http://127.0.0.1:{proxy['port']}/v1"
        environment |= variables
    code_paths = [str(Path(path).resolve()) for path in config["code_paths"]]
    # 実験の出力とデータへの書き込み、読むために開くファイル、外への接続は、OS の観測で見る
    watched = [
        Path(path).resolve()
        for path in config["outputs"] + config.get("watch_writes", [])
    ]
    try:
        usage, server_sampled, server_max_memory_kibibytes = run_and_monitor(
            config["command"],
            environment,
            watched,
            [Path(path).resolve() for path in config.get("watch_reads", [])],
            code_paths,
            named_functions,
            server_process.pid if server else None,
            config["languages"],
        )
        if server:
            stop_inference_server(
                server_process,
                server,
                server_record,
                server_sampled,
                server_max_memory_kibibytes,
            )
    finally:
        if proxy:
            started.terminate()
    write_run_output(USAGE_FILE, usage | {"configured": parallelism})
    write_run_output(ENVIRONMENT_FILE, environment_record())

    observed = json.loads((RUN_OUTPUT / OBSERVED_OPERATIONS_FILE).read_text())
    write_run_output(CODE_FILE, code_record(config, variables, observed))
    for path in config["outputs"]:
        target = RUN_OUTPUT / "outputs" / path
        target.parent.mkdir(parents=True, exist_ok=True)
        (shutil.copytree if Path(path).is_dir() else shutil.copyfile)(path, target)
