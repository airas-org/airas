from typing import Any

from airas.core.types.github import GitHubConfig
from airas.research.mcp.app import mcp
from airas.research.mcp.context import _github_client
from airas.research.usecases.repository import (
    prepare_repository as prepare_repository_usecase,
)
from airas.research.usecases.repository import (
    set_github_actions_secrets as set_github_actions_secrets_usecase,
)


@mcp.tool()
async def prepare_repository(
    github_owner: str,
    repository_name: str,
    is_private: bool = False,
) -> dict[str, Any]:
    """Create a GitHub repository for running experiments.

    Creates the repository from the AIRAS experiment template (the research
    happens on its `main`), and returns `html_url` and `clone_url` so the next step,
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
            branch_name="main",
        ),
        github_client=_github_client(),
        is_private=is_private,
    )


@mcp.tool()
async def set_github_actions_secrets(
    github_owner: str,
    repository_name: str,
    secret_names: list[str] | None = None,
) -> dict[str, Any]:
    """Copy locally configured API keys into the repository's Actions secrets.

    Run once right after `prepare_repository`, and again when a key is
    added or rotated. The repository's workflows read them: the LLM as a
    judge's key in verification (e.g. RIKYU_API_KEY or
    VERCEL_AI_GATEWAY_API_KEY, after the repository variable
    LLM_JUDGE_MODEL), the keys of the LLMs the experiment calls, and the
    SSH settings of a remote machine (RIKYU_HOST, RIKYU_USER,
    RIKYU_SSH_KEY, RIKYU_KNOWN_HOSTS).

    Reads the values from this machine's environment and writes them
    encrypted; no value appears in the result. `secret_names` defaults to
    every key in `~/.airas/credentials.json` except
    GH_PERSONAL_ACCESS_TOKEN (the workflows use the repository's own
    token); a name with no local value is skipped. Requires
    GH_PERSONAL_ACCESS_TOKEN with admin rights on the repository.
    """
    secrets_set = await set_github_actions_secrets_usecase.set_github_actions_secrets(
        GitHubConfig(
            github_owner=github_owner,
            repository_name=repository_name,
            branch_name="main",
        ),
        github_client=_github_client(),
        secret_names=secret_names,
    )
    return {"secrets_set": secrets_set}
