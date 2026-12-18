"""検証のプロセスの GitHub のクライアント。入口が 1 回作り、記録の側に渡す。"""

import os

import httpx

from airas.infra.github_client import GithubClient


def github_client() -> GithubClient:
    # artifact の zip は、別のホストへの転送（302）で返る
    return GithubClient(
        github_token=os.environ["GH_PERSONAL_ACCESS_TOKEN"],
        sync_session=httpx.Client(follow_redirects=True),
    )
