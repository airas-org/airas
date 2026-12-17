from typing import Any

from airas.infra.github_client import GithubClient
from airas.verifiers.constants import MAIN_BRANCH


async def dispatch_workflow(
    github_client: GithubClient,
    github_owner: str,
    repository_name: str,
    workflow: str,
    inputs: dict[str, str],
) -> dict[str, Any]:
    response = await github_client.acreate_workflow_dispatch(
        github_owner,
        repository_name,
        workflow,
        ref=MAIN_BRANCH,
        inputs=inputs,
        return_run_details=True,
    )
    details = response if isinstance(response, dict) else {}
    return {
        "workflow_run_id": details.get("workflow_run_id"),
        "html_url": details.get("html_url"),
    }
