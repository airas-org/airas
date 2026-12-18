"""A setup step that fails may not abort the creation (a repository that
exists is still worth returning) but may not pass unreported either."""

from typing import Any

import pytest

from airas.core.types.github import GitHubConfig
from airas.research.usecases.repository import prepare_repository as usecase

CONFIG = GitHubConfig(github_owner="o", repository_name="r", branch_name="main")


class _Recorder:
    def __init__(self) -> None:
        self.template_checks = 0
        self.pages: list[tuple[str, str]] = []


class _FakeClient:
    def __init__(self, recorder: _Recorder, pages_error: str | None = None) -> None:
        self._recorder = recorder
        self._pages_error = pages_error

    def get_branch(self, owner: str, repo: str, branch: str) -> dict | None:
        return None

    async def aenable_pages_from_actions(self, owner: str, repo: str) -> bool:
        if self._pages_error:
            raise RuntimeError(self._pages_error)
        self._recorder.pages.append((owner, repo))
        return True


@pytest.fixture
def recorder(monkeypatch: pytest.MonkeyPatch) -> _Recorder:
    """The repository already exists and its main already holds the template branch;
    only the CI setup runs."""
    rec = _Recorder()

    def _exists(**_kwargs: Any) -> bool:
        rec.template_checks += 1
        return True

    monkeypatch.setattr(usecase, "check_repository_from_template", _exists)
    monkeypatch.setattr(usecase, "retrieve_branch_sha", lambda **_: "sha")
    return rec


async def _prepare(
    recorder: _Recorder, config: GitHubConfig = CONFIG, **kwargs: Any
) -> dict[str, Any]:
    client = kwargs.pop("client", None) or _FakeClient(recorder)
    return await usecase.prepare_repository(config, github_client=client, **kwargs)


async def test_setup_returns_the_location(recorder: _Recorder) -> None:
    result = await _prepare(recorder)

    assert result["clone_url"] == "https://github.com/o/r.git"
    assert result["html_url"] == "https://github.com/o/r"
    assert result["pages_enabled"] is True
    assert result["warnings"] == []
    assert recorder.pages == [("o", "r")]


async def test_rerunning_is_the_repair_path(recorder: _Recorder) -> None:
    """No separate repair tool: a second run reaches the same code."""
    await _prepare(recorder)
    await _prepare(recorder)
    assert recorder.template_checks == 2
    assert len(recorder.pages) == 2


async def test_pages_that_cannot_be_enabled_are_reported_not_fatal(
    recorder: _Recorder,
) -> None:
    client = _FakeClient(
        recorder, pages_error="Upgrade to GitHub Pro or make this repository public"
    )
    result = await _prepare(recorder, client=client)
    assert result["is_repository_ready"] is True
    assert result["pages_enabled"] is False
    assert any("make this repository public" in w for w in result["warnings"])


class _Repository:
    """A repository just generated with every template branch: main holds the
    template's main, develop the content the research starts from."""

    def __init__(self) -> None:
        self.branches = {
            "main": ("c-main", "t-main"),
            "develop": ("c-develop", "t-develop"),
            "feat/x": ("c-x", "t-x"),
        }
        self.commits: list[tuple[str, list[str]]] = []
        self.updates: list[tuple[str, str]] = []
        self.deleted: list[str] = []

    def get_branch(self, owner: str, repo: str, branch: str) -> dict | None:
        if branch not in self.branches:
            return None
        sha, tree = self.branches[branch]
        return {"commit": {"sha": sha, "commit": {"tree": {"sha": tree}}}}

    def create_commit(
        self, owner: str, repo: str, message: str, tree: str, parents: list[str]
    ) -> str:
        self.commits.append((tree, parents))
        return "c-new"

    def update_ref(self, owner: str, repo: str, ref: str, sha: str) -> bool:
        self.updates.append((ref, sha))
        self.branches["main"] = (sha, self.commits[-1][0])
        return True

    def list_branches(self, owner: str, repo: str) -> list[str]:
        return list(self.branches)

    def delete_branch(self, owner: str, repo: str, branch: str) -> None:
        self.deleted.append(branch)
        del self.branches[branch]


def test_main_gets_the_template_branch_by_a_commit_not_a_force_push() -> None:
    repository = _Repository()
    usecase._put_template_branch_on_main(CONFIG, repository)

    assert repository.commits == [("t-develop", ["c-main"])]
    assert repository.updates == [("heads/main", "c-new")]
    # develop は最後に消す: 途中で止まっても、呼び直せば続きから直る
    assert repository.deleted == ["feat/x", "develop"]

    usecase._put_template_branch_on_main(CONFIG, repository)
    assert len(repository.commits) == 1
