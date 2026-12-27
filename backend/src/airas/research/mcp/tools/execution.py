"""Workflow runs in the research repository: start them, follow them, bring their outputs back."""

from typing import Any, Literal

from airas.core.research_paths import EXPERIMENT_WORKFLOW, PAPER_BUILD_WORKFLOW
from airas.research.mcp.app import mcp
from airas.research.mcp.context import _github_client
from airas.research.usecases.execution.cancel_experiment import (
    cancel_experiment as cancel_experiment_usecase,
)
from airas.research.usecases.execution.dispatch_workflow import dispatch_workflow
from airas.research.usecases.execution.download_workflow_artifacts import (
    download_workflow_artifacts as download_workflow_artifacts_usecase,
)
from airas.research.usecases.execution.get_experiment_run_status import (
    get_experiment_run_status as get_experiment_run_status_usecase,
)
from airas.research.usecases.execution.rerun_verification import (
    rerun_verification as rerun_verification_usecase,
)


@mcp.tool()
async def dispatch_experiment(
    github_owner: str,
    repository_name: str,
    mode: Literal["sanity", "full"],
) -> dict[str, Any]:
    """Start the experiment workflow (`run_experiment.yml`) on `main` (asynchronous).

    Push the experiment code and the declarations first. "sanity" is the
    trial run on synthetic data, repeated as often as needed; "full" is the
    real run, and every full run is counted. When the run succeeds, the repository's
    `verify_experiment` workflow starts by itself on it; do not start it (re-run it
    with `rerun_verification` when it ends without its output). Returns `workflow_run_id` and `html_url`. Requires
    GH_PERSONAL_ACCESS_TOKEN.
    """
    return await dispatch_workflow(
        _github_client(),
        github_owner,
        repository_name,
        EXPERIMENT_WORKFLOW,
        {"mode": mode},
    )


@mcp.tool()
async def dispatch_paper_build(
    github_owner: str,
    repository_name: str,
) -> dict[str, Any]:
    """Build the paper (`build_paper.yml`) on `main` (asynchronous).

    Push the paper and its claims first. When the build succeeds, the
    repository's `verify_paper` workflow starts by itself on it; do not
    start it (re-run it with `rerun_verification` when it ends without its
    output). Returns `workflow_run_id` and `html_url`. Requires
    GH_PERSONAL_ACCESS_TOKEN.
    """
    return await dispatch_workflow(
        _github_client(), github_owner, repository_name, PAPER_BUILD_WORKFLOW, {}
    )


@mcp.tool()
async def get_experiment_run_status(
    github_owner: str,
    repository_name: str,
    workflow_run_id: int,
    log_tail_lines: int = 200,
) -> dict[str, Any]:
    """Check one workflow run (non-blocking): its name, status and conclusion.

    `workflow_run_id` comes from a dispatch tool or `get_workflow_runs`.
    When the run failed, `failed_jobs` gives the last `log_tail_lines`
    lines of each failed job's log, to find what to fix. The logs of the
    full run and of its verification are not returned: a failed full run
    is reported to the user, not fixed. Requires GH_PERSONAL_ACCESS_TOKEN.
    """
    return await get_experiment_run_status_usecase(
        _github_client(),
        github_owner,
        repository_name,
        workflow_run_id,
        log_tail_lines,
    )


@mcp.tool()
async def cancel_experiment(
    github_owner: str,
    repository_name: str,
    workflow_run_id: int,
) -> dict[str, Any]:
    """Cancel a running workflow run (asynchronous, irreversible).

    The cancel is only requested here; poll `get_experiment_run_status`
    until the run reports "cancelled". `cancelled` is False when the run
    had already finished. Requires GH_PERSONAL_ACCESS_TOKEN.
    """
    return await cancel_experiment_usecase(
        _github_client(), github_owner, repository_name, workflow_run_id
    )


@mcp.tool()
async def rerun_verification(
    github_owner: str,
    repository_name: str,
    workflow_run_id: int,
) -> dict[str, Any]:
    """Re-run a verification run (`verify_experiment` or `verify_paper`), for one that ended without its output (failed or stopped).

    It verifies the same experiment run or paper build again, at the same
    commit, and is not another full run. Other workflow runs are refused.
    `rerun` is False when the run is still running. Returns
    `workflow_run_id`, `rerun` and `html_url`. Requires
    GH_PERSONAL_ACCESS_TOKEN.
    """
    return await rerun_verification_usecase(
        _github_client(), github_owner, repository_name, workflow_run_id
    )


@mcp.tool()
async def get_workflow_runs(
    github_owner: str,
    repository_name: str,
    limit: int = 5,
    event: str | None = None,
) -> list[dict[str, Any]]:
    """List the recent GitHub Actions runs in the research repository, newest first (non-blocking).

    Covers every workflow, including the `verify_experiment` and `verify_paper` runs
    that start by themselves (`event="workflow_run"`) after an experiment
    run or a paper build. Poll it between other work instead of waiting.
    Requires GH_PERSONAL_ACCESS_TOKEN.
    """
    response = await _github_client().alist_workflow_runs(
        github_owner=github_owner,
        repository_name=repository_name,
        event=event,
    )
    runs = (response or {}).get("workflow_runs", [])[:limit]
    return [
        {
            "workflow_run_id": run.get("id"),
            "name": run.get("display_title"),
            "event": run.get("event"),
            "head_sha": run.get("head_sha"),
            "status": run.get("status"),
            "conclusion": run.get("conclusion"),
            "created_at": run.get("created_at"),
            "html_url": run.get("html_url"),
        }
        for run in runs
    ]


@mcp.tool()
async def download_workflow_artifacts(
    github_owner: str,
    repository_name: str,
    workflow_run_id: int,
    local_path: str,
) -> dict[str, Any]:
    """Bring a run's verification output, paper or converted Lean back into the clone at `local_path`.

    Writes the artifacts `judgement` (from `verify_experiment`) and `paper-judgement`
    (from `verify_paper`) under `verification/`, `paper` (from the paper
    build) under `paper/`, and `generated` (from `convert_and_prove`) as `Cargo.lock`
    and `verification/lean/Generated/`, at the paths the workflow uploaded
    them from. Commit them as they are. Any other artifact, the experiment's
    `run-output` included, is not downloaded and is listed in `skipped`.
    Requires GH_PERSONAL_ACCESS_TOKEN.
    """
    return await download_workflow_artifacts_usecase(
        _github_client(), github_owner, repository_name, workflow_run_id, local_path
    )
