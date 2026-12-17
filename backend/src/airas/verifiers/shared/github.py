"""GitHub の記録（run、artifact、commit のファイル、ブランチの操作）を読んで渡す。判定はしない。主張の形は知らない。
artifact を開くときだけ、中身が GitHub の記録した digest と一致することを確かめる。

問い合わせは (repository, mode, 変数名, **args) を受ける。mode は "full"（本番）か "sanity"（試運転）。
値の元になる run は、その mode の成功した最新の run。番号は claims に書かない。
"""

import functools
import hashlib
import io
import os
import zipfile

import httpx

from airas.infra.github_client import GithubClient

from ..constants import (
    DECLARATIONS,
    EXPERIMENT_WORKFLOW,
    MAIN_BRANCH,
    RUN_OUTPUT_ARTIFACT,
    TARGET_CLAIMS,
)

# OS の観測の記録のうち、書く操作
WRITE_OPERATIONS = {"open", "write", "truncate", "rename", "unlink"}


@functools.cache
def _client() -> GithubClient:
    # artifact の zip は、別のホストへの転送（302）で返る
    return GithubClient(
        github_token=os.environ["GH_PERSONAL_ACCESS_TOKEN"],
        sync_session=httpx.Client(follow_redirects=True),
    )


def workflow_runs(
    repository: str, workflow: str, status: str | None = None, per_page: int = 100
) -> list[dict]:
    """main の、そのワークフローの run。新しい順。"""
    owner, name = repository.split("/")
    return _client().list_workflow_runs_for_workflow(
        owner, name, workflow, MAIN_BRANCH, status, per_page
    )["workflow_runs"]


def file_at_commit(repository: str, path: str, commit: str) -> str:
    """GitHub にある、その commit のファイルの中身。"""
    owner, name = repository.split("/")
    return _client().get_repository_content(owner, name, path, commit, "bytes").decode()


def branch_activities(repository: str, branch: str) -> list[dict]:
    """そのブランチの activity（push、強制 push など）。GitHub の記録。"""
    owner, name = repository.split("/")
    return _client().list_repository_activity(owner, name, branch)


@functools.cache
def _runs(
    repository: str, mode: str, workflow: str = EXPERIMENT_WORKFLOW
) -> list[dict]:
    """そのワークフロー（既定は、実験）の、その mode の run（失敗したものも含む）。新しい順。mode は起動時の入力で、run の名前の末尾に入っている。"""
    # ponytail: run が 100 件を超えたら、ページをめくる必要がある
    return [
        run
        for run in workflow_runs(repository, workflow)
        if run["display_title"].split()[-1] == mode
    ]


def _evidence_run(repository: str, mode: str) -> dict:
    succeeded = [
        run for run in _runs(repository, mode) if run["conclusion"] == "success"
    ]
    if not succeeded:
        raise ValueError(f"成功した {mode} の run が無い")
    return succeeded[0]


@functools.cache
def _artifact_record(
    repository: str, run: int, name: str = RUN_OUTPUT_ARTIFACT
) -> dict:
    """その run の、その名前の artifact（既定は、実験の出力）について、GitHub が記録しているもの（番号、digest）。"""
    owner, repository_name = repository.split("/")
    artifacts = _client().list_workflow_run_artifacts(owner, repository_name, run)[
        "artifacts"
    ]
    matches = [a for a in artifacts if a["name"] == name and not a["expired"]]
    if len(matches) != 1:
        raise ValueError(f"run {run} に artifact {name!r} が {len(matches)} 個ある")
    return matches[0]


@functools.cache
def _archive(repository: str, run: int, name: str = RUN_OUTPUT_ARTIFACT) -> bytes:
    """その run の artifact を、GitHub から取得したもの（zip）。"""
    owner, repository_name = repository.split("/")
    return _client().download_artifact_archive(
        owner, repository_name, _artifact_record(repository, run, name)["id"]
    )


def _digest(archive: bytes) -> str:
    return "sha256:" + hashlib.sha256(archive).hexdigest()


@functools.cache
def _artifact(
    repository: str, run: int, name: str = RUN_OUTPUT_ARTIFACT
) -> zipfile.ZipFile:
    """artifact がその run のもので、中身が GitHub の記録した digest と一致することを確かめて開く。"""
    archive = _archive(repository, run, name)
    if _digest(archive) != _artifact_record(repository, run, name)["digest"]:
        raise ValueError(
            f"artifact {name!r} の中身が、GitHub の記録した digest と一致しない"
        )
    return zipfile.ZipFile(io.BytesIO(archive))


def _read(repository: str, mode: str, path: str) -> bytes:
    return _artifact(repository, _evidence_run(repository, mode)["id"]).read(path)


def artifact_digest(repository: str, mode: str, variable: str) -> dict:
    """値を読む artifact を指すもの。GitHub が記録した digest。"""
    return {
        "digest": _artifact_record(repository, _evidence_run(repository, mode)["id"])[
            "digest"
        ]
    }


def downloaded_artifact_digest(repository: str, mode: str, variable: str) -> str:
    """取得した artifact（zip）から計算した digest。GitHub が記録した digest（artifact_digest）と、Lean が比べる。"""
    return _digest(_archive(repository, _evidence_run(repository, mode)["id"]))


def _declaration_checksum(texts: list[str]) -> str:
    """宣言と主張のファイルの中身を、順につないだものの SHA-256。"""
    return hashlib.sha256("\0".join(texts).encode()).hexdigest()


def declaration_checksum(
    repository: str, mode: str, variable: str, at_experiment_run_commit: bool
) -> str:
    """宣言のチェックサム（Declarations.lean と TargetClaims.lean）。実験の run が起動された commit（GitHub が run に記録したもの）のファイルか、検証するファイルのもの。"""
    paths = [DECLARATIONS, TARGET_CLAIMS]
    if not at_experiment_run_commit:
        return _declaration_checksum(
            [path.read_text(encoding="utf-8") for path in paths]
        )
    commit = _evidence_run(repository, mode)["head_sha"]
    return _declaration_checksum(
        [file_at_commit(repository, path.as_posix(), commit) for path in paths]
    )


def _content(response) -> str:
    """OpenAI 互換の API のレスポンスの、最初の選択肢の文。無ければ空。"""
    try:
        return response["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError):
        return ""


def experiment_run_count(repository: str, mode: str, variable: str) -> int:
    """実験の workflow の、その mode の run の数。失敗したものも、途中のものも含む（GitHub の記録）。"""
    return len(_runs(repository, mode))
