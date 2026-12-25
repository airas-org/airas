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
    def __init__(self, archives: dict[str, dict[str, str]]) -> None:
        self.archives = archives
        self.downloaded: list[str] = []

    async def alist_workflow_run_artifacts(self, **_: object) -> dict:
        return {"artifacts": [{"id": name, "name": name} for name in self.archives]}

    async def adownload_artifact_archive(self, artifact_id: str, **_: object) -> bytes:
        self.downloaded.append(artifact_id)
        return _zip(self.archives[artifact_id])


async def test_the_judgement_lands_under_verification_and_run_output_stays_remote(
    tmp_path: Path,
) -> None:
    client = FakeGithubClient(
        {
            "judgement": {"judgement.json": "{}", "lean/Values.lean": "-- v"},
            "run-output": {},
        }
    )
    result = await download_workflow_artifacts(
        cast(GithubClient, client), "o", "r", 7, str(tmp_path)
    )
    assert result == {
        "written": ["verification/judgement.json", "verification/lean/Values.lean"],
        "skipped": ["run-output"],
    }
    assert client.downloaded == ["judgement"]
    assert (tmp_path / "verification/lean/Values.lean").read_text() == "-- v"


async def test_the_converted_lean_lands_at_the_paths_it_was_uploaded_from(
    tmp_path: Path,
) -> None:
    lean = "verification/lean/Generated/Experiment.lean"
    client = FakeGithubClient({"generated": {"Cargo.lock": "new", lean: "-- g"}})
    (tmp_path / "Cargo.lock").write_text("old")
    result = await download_workflow_artifacts(
        cast(GithubClient, client), "o", "r", 7, str(tmp_path)
    )
    assert result == {"written": ["Cargo.lock", lean], "skipped": []}
    assert (tmp_path / "Cargo.lock").read_text() == "new"
    assert (tmp_path / lean).read_text() == "-- g"
