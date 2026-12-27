import httpx
import pytest

from airas.infra.github_client import GithubClient
from airas.research.usecases.execution.rerun_verification import rerun_verification


def _github_client(workflow: str, rerun_status: int, posted: list[str]) -> GithubClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            posted.append(request.url.path)
            return httpx.Response(rerun_status)
        assert request.url.path.endswith("/actions/runs/12345")
        return httpx.Response(
            200,
            json={
                "path": f".github/workflows/{workflow}",
                "html_url": "https://github.com/o/r/actions/runs/12345",
            },
        )

    return GithubClient(
        github_token="t",
        async_session=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )


@pytest.mark.parametrize(
    ("workflow", "rerun_status", "rerun"),
    [
        ("verify_experiment.yml", 201, True),
        ("verify_paper.yml", 201, True),
        ("verify_experiment.yml", 403, False),
    ],
)
async def test_a_verification_run_is_rerun_and_reports_whether_github_accepted_it(
    workflow: str, rerun_status: int, rerun: bool
) -> None:
    posted: list[str] = []
    result = await rerun_verification(
        _github_client(workflow, rerun_status, posted), "o", "r", 12345
    )
    assert result == {
        "workflow_run_id": 12345,
        "rerun": rerun,
        "html_url": "https://github.com/o/r/actions/runs/12345",
    }
    assert posted == ["/repos/o/r/actions/runs/12345/rerun"]


async def test_an_experiment_run_is_not_rerun() -> None:
    posted: list[str] = []
    with pytest.raises(ValueError, match="検証の run ではない"):
        await rerun_verification(
            _github_client("run_experiment.yml", 201, posted), "o", "r", 12345
        )
    assert posted == []
