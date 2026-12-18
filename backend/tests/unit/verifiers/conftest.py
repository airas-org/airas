"""テストで共用するもの。"""

import io
import zipfile

import pytest

from airas.verification.observation_and_record.record import _artifacts


@pytest.fixture
def stored(monkeypatch):
    """artifact を読む部分を、渡したファイル（名前 → 中身）の作り物に差し替える。"""

    def store(files):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            for name, text in files.items():
                archive.writestr(name, text)
        opened = zipfile.ZipFile(io.BytesIO(buffer.getvalue()))
        monkeypatch.setattr(
            _artifacts,
            "latest_successful_experiment_run",
            lambda client, repository, mode: {"id": 1},
        )
        monkeypatch.setattr(
            _artifacts, "artifact", lambda client, repository, run_id: opened
        )

    return store
