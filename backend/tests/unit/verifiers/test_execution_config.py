from airas.verification._shared.execution_config import execution_config
from airas.verification.constants import EXECUTION_CONFIG


def test_comment_lines_are_skipped(tmp_path) -> None:
    path = tmp_path / EXECUTION_CONFIG
    path.parent.mkdir()
    path.write_text(
        '{\n  // 言語\n  "languages": ["rust"],\n  // "languages": ["python"],\n'
        '  "location": "https://example.com/a//b"\n}\n',
        encoding="utf-8",
    )
    assert execution_config(tmp_path) == {
        "languages": ["rust"],
        "location": "https://example.com/a//b",
    }
