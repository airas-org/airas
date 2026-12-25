from airas.verification.observation_and_record.languages import (
    LANGUAGES,
    locked_crates,
)
from airas.verification.observation_and_record.observers.function_calls import (
    FUNCTION_CALLS,
)

LOCK = """
version = 4

[[package]]
name = "experiment"
version = "0.1.0"
dependencies = ["ureq", "tool"]

[[package]]
name = "ureq"
version = "3.6.0"
source = "registry+https://github.com/rust-lang/crates.io-index"
checksum = "00"

[[package]]
name = "tool"
version = "0.2.0"
source = "git+https://github.com/example/tool?tag=v0.2.0#0123456789abcdef0123456789abcdef01234567"
"""


def test_locked_crates() -> None:
    crates, from_git = locked_crates(LOCK)
    assert crates == [["tool", "0.2.0"], ["ureq", "3.6.0"]]
    assert from_git == [
        [
            "tool",
            "https://github.com/example/tool",
            "0123456789abcdef0123456789abcdef01234567",
        ]
    ]


def test_every_language_has_its_observer() -> None:
    assert LANGUAGES.keys() == FUNCTION_CALLS.keys()
