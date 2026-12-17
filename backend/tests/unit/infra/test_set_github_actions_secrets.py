from typing import cast

import pytest

from airas.core import credentials
from airas.core.types.github import GitHubConfig
from airas.infra.github.nodes.set_github_actions_secrets import (
    set_github_actions_secrets,
)
from airas.infra.github_client import GithubClient

CONFIG = GitHubConfig(github_owner="o", repository_name="r", branch_name="main")


class FakeGithubClient:
    def __init__(self) -> None:
        self.set: list[str] = []

    def get_repository_public_key(self, github_owner, repository_name):
        return {"key_id": "k", "key": "a" * 43 + "="}

    def create_or_update_repository_secret(self, **kw):
        self.set.append(kw["secret_name"])
        return True


@pytest.fixture(autouse=True)
def no_local_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    """このマシンの ~/.airas/credentials.json に依存しない"""
    monkeypatch.setattr(credentials, "refresh_environment", lambda: None)
    monkeypatch.setattr(credentials, "load_credentials", lambda: {})


def test_the_default_set_is_the_credentials_file_without_the_local_pat(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GH_PERSONAL_ACCESS_TOKEN", "ghp_x")
    monkeypatch.setenv("MY_LLM_KEY", "v")
    monkeypatch.setenv("GITHUB_OWNER", "o")
    monkeypatch.setattr(
        credentials,
        "load_credentials",
        # GITHUB_OWNER は非秘密
        lambda: {
            "GH_PERSONAL_ACCESS_TOKEN": "ghp_x",
            "MY_LLM_KEY": "v",
            "GITHUB_OWNER": "o",
        },
    )
    client = FakeGithubClient()
    assert set_github_actions_secrets(CONFIG, cast(GithubClient, client)) is True
    assert client.set == ["MY_LLM_KEY"]


def test_an_explicit_list_requires_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ONLY_THIS", "v")
    client = FakeGithubClient()
    assert set_github_actions_secrets(
        CONFIG, cast(GithubClient, client), secret_names=["ONLY_THIS"]
    )
    assert client.set == ["ONLY_THIS"]
