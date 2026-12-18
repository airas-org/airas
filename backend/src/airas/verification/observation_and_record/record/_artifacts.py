"""workflow の run の artifact を、GitHub から取る。中身が GitHub の記録した digest と一致することを確かめてから開く。

実験の値を読む artifact は、その mode（"full" は本番、"sanity" は試運転）の、成功した最新の実験の run のもの。
クライアントは、検証のプロセスの入口が作って渡す。
"""

import functools
import hashlib
import io
import zipfile

from airas.core.research_paths import EXPERIMENT_WORKFLOW, MAIN_BRANCH
from airas.infra.github_client import GithubClient
from airas.verification.constants import RUN_OUTPUT_ARTIFACT


@functools.cache
def experiment_runs(client: GithubClient, repository: str, mode: str) -> list[dict]:
    """main の、その mode の実験の run（失敗したものも含む）。新しい順。mode は run の題の最後の語。"""
    owner, name = repository.split("/")
    # ponytail: run が 100 件を超えたら、ページをめくる必要がある
    runs = client.list_workflow_runs_for_workflow(
        owner, name, EXPERIMENT_WORKFLOW, MAIN_BRANCH, None, 100
    )["workflow_runs"]
    return [run for run in runs if run["display_title"].split()[-1] == mode]


def latest_successful_experiment_run(
    client: GithubClient, repository: str, mode: str
) -> dict:
    """値の元になる実験の run（その mode の、成功した最新の run）。"""
    succeeded = [
        run
        for run in experiment_runs(client, repository, mode)
        if run["conclusion"] == "success"
    ]
    if not succeeded:
        raise ValueError(f"成功した {mode} の run が無い")
    return succeeded[0]


@functools.cache
def _artifact_record(
    client: GithubClient, repository: str, run: int, name: str
) -> dict:
    """その run の、その名前の artifact について、GitHub が記録しているもの（番号、digest など）。"""
    owner, repository_name = repository.split("/")
    artifacts = client.list_workflow_run_artifacts(owner, repository_name, run)[
        "artifacts"
    ]
    matches = [a for a in artifacts if a["name"] == name and not a["expired"]]
    if len(matches) != 1:
        raise ValueError(f"run {run} に artifact {name!r} が {len(matches)} 個ある")
    return matches[0]


@functools.cache
def _archive(client: GithubClient, repository: str, run: int, name: str) -> bytes:
    """その run の artifact を、GitHub から取得したもの（zip）。"""
    owner, repository_name = repository.split("/")
    return client.download_artifact_archive(
        owner, repository_name, _artifact_record(client, repository, run, name)["id"]
    )


def _digest(archive: bytes) -> str:
    return "sha256:" + hashlib.sha256(archive).hexdigest()


@functools.cache
def artifact(
    client: GithubClient, repository: str, run: int, name: str = RUN_OUTPUT_ARTIFACT
) -> zipfile.ZipFile:
    """run の artifact（既定は、実験の出力）を、中身が GitHub の記録した digest と一致することを確かめて開く。"""
    archive = _archive(client, repository, run, name)
    if _digest(archive) != _artifact_record(client, repository, run, name)["digest"]:
        raise ValueError(
            f"artifact {name!r} の中身が、GitHub の記録した digest と一致しない"
        )
    return zipfile.ZipFile(io.BytesIO(archive))


def artifact_digest(client: GithubClient, repository: str, mode: str) -> dict:
    """値を読む artifact を指すもの。GitHub が記録した digest。"""
    run = latest_successful_experiment_run(client, repository, mode)["id"]
    return {
        "digest": _artifact_record(client, repository, run, RUN_OUTPUT_ARTIFACT)[
            "digest"
        ]
    }


def downloaded_artifact_digest(client: GithubClient, repository: str, mode: str) -> str:
    """取得した artifact（zip）から計算した digest。GitHub が記録した digest（artifact_digest）と、Lean が比べる。"""
    run = latest_successful_experiment_run(client, repository, mode)["id"]
    return _digest(_archive(client, repository, run, RUN_OUTPUT_ARTIFACT))
