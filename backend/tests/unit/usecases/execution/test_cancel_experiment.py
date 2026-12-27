from typing import cast

import httpx
import pytest

from airas.infra.github_client import GithubClient
from airas.research.usecases.execution.cancel_experiment import cancel_experiment
from airas.research.usecases.execution.get_experiment_run_status import (
    get_experiment_run_status,
)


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


class FakeStatusClient:
    def __init__(self, title: str) -> None:
        self.title = title
        self.logs_read: list[int] = []

    async def aget_workflow_run(self, **_: object) -> dict:
        return {
            "display_title": self.title,
            "status": "completed",
            "conclusion": "failure",
        }

    async def alist_workflow_run_jobs(self, **_: object) -> dict:
        return {
            "jobs": [
                {"id": 1, "name": "run", "conclusion": "failure"},
                {"id": 2, "name": "save", "conclusion": "success"},
            ]
        }

    async def aget_job_logs(self, job_id: int, **_: object) -> str:
        self.logs_read.append(job_id)
        return "a\nb\nError: boom"


@pytest.mark.parametrize(
    ("title", "failed_jobs"),
    [
        ("run_experiment sanity", [{"name": "run", "log_tail": "b\nError: boom"}]),
        ("run_experiment full", None),
        ("verify_experiment (run_experiment full)", None),
    ],
)
async def test_a_failed_run_shows_its_log_tail_except_for_the_full_run(
    title: str, failed_jobs: list | None
) -> None:
    client = FakeStatusClient(title)
    result = await get_experiment_run_status(
        cast(GithubClient, client), "o", "r", 7, log_tail_lines=2
    )
    assert result.get("failed_jobs") == failed_jobs
    assert client.logs_read == ([1] if failed_jobs else [])
