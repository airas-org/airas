import re
from typing import Any

from airas.infra.github_client import GithubClient

MAX_LOG_TAIL_LINES = 10_000


async def get_experiment_run_status(
    github_client: GithubClient,
    github_owner: str,
    repository_name: str,
    workflow_run_id: int,
    log_tail_lines: int = 200,
) -> dict[str, Any]:
    run = await github_client.aget_workflow_run(
        github_owner=github_owner,
        repository_name=repository_name,
        workflow_run_id=workflow_run_id,
    )
    if run is None:
        raise ValueError(
            f"Workflow run {workflow_run_id} not found in "
            f"{github_owner}/{repository_name}"
        )
    status = {
        "workflow_run_id": workflow_run_id,
        "name": run.get("display_title"),
        "status": run.get("status"),
        "conclusion": run.get("conclusion"),
        "html_url": run.get("html_url"),
    }
    # 本番の run（とその検証）のログは返さない。テストデータの行が出ていれば agent のログの照合に掛かり、
    # 本番は失敗しても止めて報告するだけなので、読む用が無い
    if run.get("conclusion") != "failure" or re.search(
        r"\bfull\b", run.get("display_title") or ""
    ):
        return status
    jobs = await github_client.alist_workflow_run_jobs(
        github_owner=github_owner,
        repository_name=repository_name,
        run_id=workflow_run_id,
    )
    tail = max(1, min(log_tail_lines, MAX_LOG_TAIL_LINES))
    status["failed_jobs"] = [
        {
            "name": job.get("name"),
            "log_tail": "\n".join(
                (
                    await github_client.aget_job_logs(
                        github_owner=github_owner,
                        repository_name=repository_name,
                        job_id=job["id"],
                    )
                ).splitlines()[-tail:]
            ),
        }
        for job in (jobs or {}).get("jobs", [])
        if job.get("conclusion") == "failure"
    ]
    return status
