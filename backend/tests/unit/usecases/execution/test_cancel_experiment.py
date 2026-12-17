import httpx
import pytest

from airas.infra.github_client import GithubClient
from airas.usecases.execution.cancel_experiment import cancel_experiment


def _github_client(status_code: int) -> GithubClient:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/actions/runs/12345/cancel")
        return httpx.Response(status_code)

    return GithubClient(
        github_token="t",
        async_session=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )


@pytest.mark.parametrize(("status_code", "cancelled"), [(202, True), (409, False)])
async def test_cancel_reports_whether_the_run_was_still_running(
    status_code: int, cancelled: bool
) -> None:
    result = await cancel_experiment(
        _github_client(status_code), "airas-org", "experiment-repo", 12345
    )
    assert result == {"workflow_run_id": 12345, "cancelled": cancelled}
