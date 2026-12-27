import io
import zipfile
from pathlib import Path
from typing import Any

from airas.core.research_paths import (
    GENERATED_ARTIFACT,
    JUDGEMENT_ARTIFACT,
    PAPER_ARTIFACT,
    PAPER_JUDGEMENT_ARTIFACT,
    VERIFICATION,
)
from airas.infra.github_client import GithubClient

# artifact には、workflow が上げたファイルが、共通の親（verification/ か paper/。generated はリポジトリの根）を除いた形で入っている。
# 実験の run-output はここに無いので、手元に来ない（本番の出力を手元に持ってこない決まり）
DESTINATIONS = {
    JUDGEMENT_ARTIFACT: VERIFICATION,
    PAPER_JUDGEMENT_ARTIFACT: VERIFICATION,
    PAPER_ARTIFACT: Path("paper"),
    GENERATED_ARTIFACT: Path("."),
}


async def download_workflow_artifacts(
    github_client: GithubClient,
    github_owner: str,
    repository_name: str,
    workflow_run_id: int,
    local_path: str,
) -> dict[str, Any]:
    response = await github_client.alist_workflow_run_artifacts(
        github_owner=github_owner,
        repository_name=repository_name,
        workflow_run_id=workflow_run_id,
    )
    written: list[str] = []
    skipped: list[str] = []
    for artifact in (response or {}).get("artifacts", []):
        destination = DESTINATIONS.get(artifact["name"])
        if destination is None:
            skipped.append(artifact["name"])
            continue
        archive = await github_client.adownload_artifact_archive(
            github_owner=github_owner,
            repository_name=repository_name,
            artifact_id=artifact["id"],
        )
        if not archive:
            raise RuntimeError(f"Could not download artifact {artifact['name']}")
        with zipfile.ZipFile(io.BytesIO(archive)) as zf:
            # extractall は、.. や絶対パスの入った名前を、展開先の中に収める
            zf.extractall(Path(local_path) / destination)
            written += [
                (destination / name).as_posix()
                for name in zf.namelist()
                if not name.endswith("/")
            ]
    return {"written": written, "skipped": skipped}
