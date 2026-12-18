import asyncio
from typing import Any

from airas.core.types.github import GitHubConfig
from airas.infra.github_client import GithubClient
from airas.research.usecases.repository.nodes.check_repository_from_template import (
    check_repository_from_template,
)
from airas.research.usecases.repository.nodes.create_repository_from_template import (
    create_repository_from_template,
)
from airas.research.usecases.repository.nodes.retrieve_branch_sha import (
    retrieve_branch_sha,
)

TEMPLATE_OWNER = "airas-org"
TEMPLATE_REPO = "airas-template"
# 研究リポジトリの中身にする、テンプレートのブランチ。develop が安定して main に入ったら main に戻す
TEMPLATE_BRANCH = "develop"
MAIN_BRANCH = "main"

# GitHub は、テンプレートの中身を後から埋める
_TEMPLATE_SETTLE_SECONDS = 5
_TEMPLATE_SETTLE_ATTEMPTS = 6


def _put_template_branch_on_main(
    github_config: GitHubConfig, github_client: GithubClient
) -> None:
    """テンプレートの機能は既定のブランチ（main）しか写さないので、全ブランチ込みで作り、main に TEMPLATE_BRANCH の中身の commit を 1 つ足す。
    写ってきたほかのブランチは消す。TEMPLATE_BRANCH は最後に消すので、途中で止まっても、呼び直せば続きから直る。"""
    owner, name = github_config.github_owner, github_config.repository_name
    source = github_client.get_branch(owner, name, TEMPLATE_BRANCH)
    if source is None:
        return
    main = github_client.get_branch(owner, name, MAIN_BRANCH)
    if main is None:
        raise RuntimeError(f"Branch '{MAIN_BRANCH}' not found in {owner}/{name}")
    tree = source["commit"]["commit"]["tree"]["sha"]
    if main["commit"]["commit"]["tree"]["sha"] != tree:
        # 強制 push で置き換えない（論文の検証が、作った時からの main の書き換えを数える）
        commit = github_client.create_commit(
            owner,
            name,
            f"{TEMPLATE_OWNER}/{TEMPLATE_REPO} の {TEMPLATE_BRANCH} の中身にする",
            tree,
            [main["commit"]["sha"]],
        )
        github_client.update_ref(owner, name, f"heads/{MAIN_BRANCH}", commit)
    branches = github_client.list_branches(owner, name)
    for branch in sorted(branches, key=lambda branch: branch == TEMPLATE_BRANCH):
        if branch != MAIN_BRANCH:
            github_client.delete_branch(owner, name, branch)


async def prepare_repository(
    github_config: GitHubConfig,
    *,
    github_client: GithubClient,
    is_private: bool = False,
) -> dict[str, Any]:
    exists = await asyncio.to_thread(
        check_repository_from_template,
        github_config=github_config,
        github_client=github_client,
        template_owner=TEMPLATE_OWNER,
        template_repo=TEMPLATE_REPO,
    )
    if not exists:
        await asyncio.to_thread(
            create_repository_from_template,
            github_config=github_config,
            github_client=github_client,
            template_owner=TEMPLATE_OWNER,
            template_repo=TEMPLATE_REPO,
            include_all_branches=TEMPLATE_BRANCH != MAIN_BRANCH,
            is_github_repo_private=is_private,
        )
        for _ in range(_TEMPLATE_SETTLE_ATTEMPTS):
            await asyncio.sleep(_TEMPLATE_SETTLE_SECONDS)
            if await asyncio.to_thread(
                retrieve_branch_sha,
                github_config=github_config,
                github_client=github_client,
                branch_name=TEMPLATE_BRANCH,
            ):
                break
        else:
            raise RuntimeError(
                f"Branch '{TEMPLATE_BRANCH}' did not appear in "
                f"{github_config.github_owner}/{github_config.repository_name}; "
                "run prepare_repository again."
            )
    if TEMPLATE_BRANCH != MAIN_BRANCH:
        await asyncio.to_thread(
            _put_template_branch_on_main, github_config, github_client
        )

    # A CI step that fails is reported, never fatal: the repository exists.
    warnings: list[str] = []
    pages_enabled = False
    try:
        pages_enabled = await github_client.aenable_pages_from_actions(
            github_config.github_owner, github_config.repository_name
        )
    except Exception as e:
        warnings.append(
            f"GitHub Pages was not pointed at Actions ({e}); the Publish "
            "HTML workflow will have nowhere to deploy until the "
            "repository's Pages source is set to GitHub Actions."
        )

    repository = f"{github_config.github_owner}/{github_config.repository_name}"
    return {
        "is_repository_ready": True,
        "html_url": f"https://github.com/{repository}",
        "clone_url": f"https://github.com/{repository}.git",
        "pages_enabled": pages_enabled,
        "warnings": warnings,
    }
