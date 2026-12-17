import logging
import os

from airas.core import credentials
from airas.core.types.github import GitHubConfig
from airas.infra.github_client import GithubClient, GithubClientError

logger = logging.getLogger(__name__)


def set_github_actions_secrets(
    github_config: GitHubConfig,
    github_client: GithubClient,
    secret_names: list[str] | None = None,
) -> bool:
    if secret_names is None:
        credentials.refresh_environment()  # 固定ワークフロー経由でも credentials.json を読む
        secret_names = credentials.secret_names()
    try:
        # Get repository public key once for all secrets
        public_key_info = github_client.get_repository_public_key(
            github_owner=github_config.github_owner,
            repository_name=github_config.repository_name,
        )
        if not public_key_info:
            logger.error(
                f"Failed to get public key for repository {github_config.github_owner}/{github_config.repository_name}"
            )
            return False

        success_count = 0
        for secret_name in secret_names:
            token_value = os.getenv(secret_name)
            if not token_value:
                logger.warning(
                    f"Token '{secret_name}' not found in environment variables, skipping"
                )
                continue

            logger.info(f"Token '{secret_name}' retrieved from environment variables")

            success = github_client.create_or_update_repository_secret(
                github_owner=github_config.github_owner,
                repository_name=github_config.repository_name,
                secret_name=secret_name,
                secret_value=token_value,
                public_key_info=public_key_info,
            )

            if success:
                logger.info(
                    f"Successfully set GitHub Actions secret '{secret_name}' for {github_config.github_owner}/{github_config.repository_name}"
                )
                success_count += 1
            else:
                logger.error(
                    f"Failed to set GitHub Actions secret '{secret_name}' for {github_config.github_owner}/{github_config.repository_name}"
                )

        logger.info(f"Successfully set {success_count}/{len(secret_names)} secrets")
        return success_count > 0

    except GithubClientError as e:
        logger.error(f"GitHub API error while setting secrets: {e}")
        return False
    except Exception as e:
        logger.error(f"Unexpected error while setting GitHub Actions secrets: {e}")
        return False
