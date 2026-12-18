from typing import Any

from airas.infra.github_client import GithubClient


async def cancel_experiment(
    github_client: GithubClient,
    github_owner: str,
    repository_name: str,
    workflow_run_id: int,
) -> dict[str, Any]:
    # cancelled は中止の要求が受理されたかどうか。run が実際に止まったかは get_experiment_run_status で見る
    cancelled = await github_client.acancel_workflow_run(
        github_owner=github_owner,
        repository_name=repository_name,
        workflow_run_id=workflow_run_id,
    )
    return {"workflow_run_id": workflow_run_id, "cancelled": cancelled}
