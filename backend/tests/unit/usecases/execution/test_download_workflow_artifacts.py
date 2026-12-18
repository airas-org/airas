import io
import zipfile
from pathlib import Path
from typing import cast

from airas.infra.github_client import GithubClient
from airas.research.usecases.execution.download_workflow_artifacts import (
    download_workflow_artifacts,
)


def _zip(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        for name, text in files.items():
            zf.writestr(name, text)
    return buffer.getvalue()


class FakeGithubClient:
    def __init__(self) -> None:
        self.downloaded: list[int] = []

    async def alist_workflow_run_artifacts(self, **_: object) -> dict:
        return {
            "artifacts": [
                {"id": 1, "name": "judgement"},
                {"id": 2, "name": "run-output"},
            ]
        }

    async def adownload_artifact_archive(self, artifact_id: int, **_: object) -> bytes:
        self.downloaded.append(artifact_id)
        return _zip({"judgement.json": "{}", "lean/Values.lean": "-- v"})


async def test_the_judgement_lands_under_verification_and_run_output_stays_remote(
    tmp_path: Path,
) -> None:
    client = FakeGithubClient()
    result = await download_workflow_artifacts(
        cast(GithubClient, client), "o", "r", 7, str(tmp_path)
    )
    assert result == {
        "written": ["verification/judgement.json", "verification/lean/Values.lean"],
        "skipped": ["run-output"],
    }
    assert client.downloaded == [1]
    assert (tmp_path / "verification/lean/Values.lean").read_text() == "-- v"
