"""テストで共用するもの。"""

import io
import zipfile

import pytest

from airas.verifiers.shared import github


@pytest.fixture
def stored(monkeypatch):
    """artifact を読む部分を、渡したファイル（名前 → 中身）の作り物に差し替える。"""

    def store(files):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            for name, text in files.items():
                archive.writestr(name, text)
        opened = zipfile.ZipFile(io.BytesIO(buffer.getvalue()))
        monkeypatch.setattr(github, "_evidence_run", lambda repository, mode: {"id": 1})
        monkeypatch.setattr(github, "_artifact", lambda repository, run_id: opened)

    return store
