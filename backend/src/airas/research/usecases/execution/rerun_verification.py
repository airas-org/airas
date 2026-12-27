from typing import Any

from airas.core.research_paths import VERIFY_EXPERIMENT_WORKFLOW, VERIFY_PAPER_WORKFLOW
from airas.infra.github_client import GithubClient


async def rerun_verification(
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
        raise ValueError(f"workflow run {workflow_run_id} が無い")
    workflow = run["path"].rsplit("/", 1)[-1]
    # 実験の run をやり直すと attempt が 2 になり、検証が偽になるので、ここでは検証の run だけを受ける
    if workflow not in (VERIFY_EXPERIMENT_WORKFLOW, VERIFY_PAPER_WORKFLOW):
        raise ValueError(
            f"workflow run {workflow_run_id} は検証の run ではない（{workflow}）"
        )
    rerun = await github_client.arerun_workflow_run(
        github_owner=github_owner,
        repository_name=repository_name,
        workflow_run_id=workflow_run_id,
    )
    return {
        "workflow_run_id": workflow_run_id,
        "rerun": rerun,
        "html_url": run["html_url"],
    }
