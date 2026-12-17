from typing import Any

from airas.core.types.github import GitHubConfig
from airas.mcp.app import mcp
from airas.mcp.context import _github_client
from airas.usecases.repository import prepare_repository as prepare_repository_usecase
from airas.usecases.repository import (
    set_github_actions_secrets as set_github_actions_secrets_usecase,
)


@mcp.tool()
async def prepare_repository(
    github_owner: str,
    repository_name: str,
    branch_name: str = "main",
    is_private: bool = False,
) -> dict[str, Any]:
    """Create a GitHub repository for running experiments.

    Creates the repository from the AIRAS experiment template and the
    working branch, and returns `html_url` and `clone_url` so the next step,
    cloning it locally, needs nothing reconstructed by hand. Run it once
    before writing experiment code, then `set_github_actions_secrets`.

    It also points GitHub Pages at the artifact the `Publish HTML` workflow
    deploys. A failure there does not abort the creation; it is reported in
    `warnings` and `pages_enabled`. The call is safe to repeat on a
    repository it created, and re-running it is how a failed setup gets
    repaired.

    Requires GH_PERSONAL_ACCESS_TOKEN.
    """
    return await prepare_repository_usecase.prepare_repository(
        GitHubConfig(
            github_owner=github_owner,
            repository_name=repository_name,
            branch_name=branch_name,
        ),
        github_client=_github_client(),
        is_private=is_private,
    )


@mcp.tool()
async def set_github_actions_secrets(
    github_owner: str,
    repository_name: str,
    branch_name: str = "main",
    secret_names: list[str] | None = None,
) -> dict[str, Any]:
    """Copy locally configured API keys into the repository's Actions secrets.

    Run once right after `prepare_repository`, and again when a key is
    added or rotated. Two secrets are required and the call refuses when
    either is missing locally: `GH_PERSONAL_ACCESS_TOKEN` (Publish Paper
    pushes the PDF onto the protected branch) and `SEYVAL_API_KEY` (the
    record gate re-fetches each run's stored outputs; without it that check
    is skipped rather than failed, so CI would look green without having
    run it).

    Reads the values from this machine's environment and writes them
    encrypted; no value appears in the result. `secret_names` defaults to
    every key in `~/.airas/credentials.json` plus the two above — the same
    names the dispatched runs receive as `AIRAS_SECRET_NAMES` for
    redaction — and a name with no local value is skipped. Pass
    `secret_names` explicitly to copy a chosen set (then nothing is
    required). Requires GH_PERSONAL_ACCESS_TOKEN with admin rights on the
    repository.
    """
    secrets_set = await set_github_actions_secrets_usecase.set_github_actions_secrets(
        GitHubConfig(
            github_owner=github_owner,
            repository_name=repository_name,
            branch_name=branch_name,
        ),
        github_client=_github_client(),
        secret_names=secret_names,
    )
    return {"secrets_set": secrets_set}
