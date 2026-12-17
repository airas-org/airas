from typing import Any

from airas.infra.github_client import GithubClient


async def get_experiment_run_status(
    github_client: GithubClient,
    github_owner: str,
    repository_name: str,
    workflow_run_id: int,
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
    return {
        "workflow_run_id": workflow_run_id,
        "name": run.get("display_title"),
        "status": run.get("status"),
        "conclusion": run.get("conclusion"),
        "html_url": run.get("html_url"),
    }
