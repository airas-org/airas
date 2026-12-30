"""Rust の関数の呼び出しの観測の確かめ。cargo で、見られる側のプログラムをビルドする。cargo が無ければ、ビルドしてあるもの（環境変数 RUST_TARGET のフォルダ）を使い、それも無ければ飛ばす。"""

import json
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest

from airas.verification.observation_and_record.record.assemble_record import (
    _elements,
)

TARGET = Path(__file__).parent / "os_trace_rust_target"


@pytest.fixture(scope="session")
def built(tmp_path_factory):
    """ビルドした実行ファイルと、LLVM IR のあるフォルダ。"""
    if folder := os.environ.get("RUST_TARGET"):
        return Path(folder) / "release"
    if shutil.which("cargo") is None:
        pytest.skip("cargo も、ビルドしてあるもの（RUST_TARGET）も無い")
    folder = tmp_path_factory.mktemp("target")
    subprocess.run(
        ["cargo", "build", "--release", "--locked", "--target-dir", str(folder)],
        cwd=TARGET,
        env=os.environ | {"RUSTFLAGS": "--emit=llvm-ir"},
        check=True,
    )
    return folder / "release"


@pytest.fixture
def traced(built, tmp_path):
    (tmp_path / "target").symlink_to(
        built
    )  # LLVM IR は、起動した場所の target から読む

    def run(*arguments, named=(), languages=("rust",), command=(built / "experiment",)):
        (tmp_path / "results").mkdir(exist_ok=True)
        (tmp_path / "reference").mkdir(exist_ok=True)
        (tmp_path / "reference/answer.txt").write_text("answer")
        (tmp_path / "input.csv").write_text("1.5,-2\n3,0.25\n")
        subprocess.run(
            [
                sys.executable,
                "-m",
                "airas.verification.observation_and_record.observers.os_trace",
                "--output",
                str(tmp_path / "observed.json"),
                "--process-id-file",
                str(tmp_path / "process_id"),
                "--watch",
                str(tmp_path / "results"),
                "--watch-read",
                str(tmp_path / "reference"),
                *[a for language in languages for a in ("--language", language)],
                "--code",
                str(TARGET / "src"),
                *[argument for name in named for argument in ("--function", name)],
                "--",
                *map(str, [*command, *arguments]),
            ],
            cwd=tmp_path,
            check=True,
        )
        return json.loads((tmp_path / "observed.json").read_text())

    return run


def plain(value):
    """記録の値を、比べやすい Python の値にする。項目の名前と値の組の並びは、辞書。"""
    if "value" in value:
        return value["value"]
    if "sha256" in value:
        return ("bytes", value["length"])
    if "items" not in value:
        return "読めない"
    items = [plain(item) for item in value["items"]]
    if value["type"] == "list":
        return items
    if items and all(
        isinstance(item, tuple) and len(item) == 2 and isinstance(item[0], str)
        for item in items
    ):
        return dict(items)
    return tuple(items)


def summary(call):
    returned = plain(call["returned"]) if "returned" in call else "戻っていない"
    return (
        call["function"],
        {name: plain(value) for name, value in call["arguments"].items()},
        returned,
        call.get("raised", False),
    )


def decoded(x):
    bits = struct.unpack("Q", struct.pack("d", x))[0]
    return {
        "negative": x < 0,
        "integer": bits % 2**52 + 2**52,
        "exponent": bits >> 52 & 2047,
    }


def test_arguments_and_returned_values(traced, tmp_path):
    """期待する値は、main.rs に書いた値から、人が作ったもの。"""
    record = traced("shapes", tmp_path)
    # ste.rs の中どうしの呼び出しは、値が多いので、ここでは比べない
    calls = [
        summary(call)
        for call in record["calls"]
        if call["parent"] is None
        or not record["calls"][call["parent"]]["function"].startswith("ste.")
    ]
    assert calls.pop(0)[0] == "main.main"
    rows, truth = [[1.5, -2.0], [3.0, 0.25]], [[1.0, 2.0], [3.0, 5.0]]
    values = [[decoded(x) for x in row] for row in rows]
    truths = [[decoded(x) for x in row] for row in truth]
    settings = {"model": "模型-a", "temperature": 0.75, "top_k": 40, "greedy": True}
    other = settings | {"top_k": None, "greedy": False}
    ste = next(call for call in calls if call[0] == "ste.ste")
    fraction = {
        name: sum(digit << 32 * place for place, digit in enumerate(digits))
        for name, digits in ste[2].items()
    }
    # 行ごとの |p - t| / (|p| + |t|) の平均の、平均
    expected = ((0.5 / 2.5 + 4 / 4) / 2 + (0 + 4.75 / 5.25) / 2) / 2
    assert fraction["num"] / fraction["den"] == pytest.approx(expected, rel=1e-12)
    write_failed = next(call for call in calls if call[1].get("path") == "/nowhere/x")
    missing = "No such file or directory (os error 2)"
    result = str(tmp_path / "result.txt")
    assert calls == [
        ("main.read_rows", {"path": str(tmp_path / "input.csv")}, rows, False),
        ("main.read_rows", {"path": "missing.csv"}, {"Err": missing}, True),
        ("main.to_values", {"rows": rows}, values, False),
        *[
            ("ste.decode", {"bits": bits(x)}, decoded(x), False)
            for row in rows
            for x in row
        ],
        ("main.to_values", {"rows": truth}, truths, False),
        *[
            ("ste.decode", {"bits": bits(x)}, decoded(x), False)
            for row in truth
            for x in row
        ],
        ("ste.ste", {"pred": values, "truth": truths}, ste[2], False),
        (
            "main.write_result",
            {"path": result, "score": 2.0, "settings": settings},
            None,
            False,
        ),
        (
            "main.write_result",
            {"path": "/nowhere/x", "score": 1.0, "settings": settings},
            write_failed[2],
            True,
        ),
        (
            "main.run_with",
            {"settings": settings, "mode": "Train"},
            {"Scored": 0.75},
            False,
        ),
        ("main.run_with", {"settings": settings, "mode": "Test"}, "Skipped", False),
        (
            "main.run_with",
            {"settings": other, "mode": "Test"},
            {"Failed": {"reason": "no 模型-a", "code": -3}},
            False,
        ),
        ("main.first", {"items": [3, 4]}, 3, False),
        ("main.first", {"items": ["x"]}, "x", False),
        ("main.first", {"items": []}, None, False),
        ("main.pair_of_floats", {"a": 1.25, "b": 2.5}, (1.25, 2.5), False),
        ("main.mixed_pair", {"a": 200, "b": -0.5}, (200, -0.5), False),
        ("main.small_and_large", {"a": 9, "b": 2**64 - 1}, (9, 2**64 - 1), False),
        ("main.three_bytes", {"a": 5}, ("bytes", 3), False),
        ("main.four_floats", {"a": 0.5}, [0.5, 0.5, 0.5, 1.5], False),
        ("main.wide", {"a": 1 << 100}, (1 << 100) + 1, False),
        ("main.letter", {"a": "字"}, "字", False),
        ("main.nothing", {"_a": -5}, None, False),
        ("main.part", {"text": "xyz"}, "yz", False),
        ("main.boxed", {"a": 77}, 77, False),
        ("main.checked", {"a": 12}, 12, False),
        ("main.checked", {"a": -1}, {"Err": "負の数: -1"}, True),
        ("main.checked_small", {"a": 0.5}, 0.5, False),
        ("main.checked_small", {"a": -1.0}, {"Err": 7}, True),
        ("main.table", {"key": "a"}, {"a": 0.25, "b": 2.0}, False),
        ("main.ordered", {"key": "a"}, {"a": 1, "b": 2}, False),
        *[("main.countdown", {"n": n}, n, False) for n in (3, 2, 1, 0)],
        ("shapes.halve", {"x": 3.0}, 1.5, False),
        ("shapes.halve", {"x": 5.0}, 2.5, False),
        # 宣言していない lib の関数に渡された正解も、残る
        ("shapes.peek", {"answer": "答え"}, 12, False),
        *[("shapes.inner", {"text": "答え"}, 6, False)] * 2,
        ("main.breaks", {"n": 9}, "戻っていない", True),
        ("main.breaks", {"n": 1}, 2, False),
    ]


def bits(x):
    return struct.unpack("Q", struct.pack("d", x))[0]


def test_unreadable_values_never_match(traced, tmp_path):
    calls = traced("shapes", tmp_path)["calls"]
    failed = next(
        call
        for call in calls
        if call["function"] == "main.write_result" and call.get("raised")
    )
    # std::io::Error の中身（ポインタ）は読めない。Err だとは分かる
    assert list(plain(failed["returned"])) == ["Err"]
    assert negative_addresses(failed["returned"])
    addresses = [a for call in calls for a in negative_addresses(call)]
    assert addresses and len(addresses) == len(set(addresses))


def negative_addresses(value):
    if isinstance(value, dict):
        own = [value["address"]] if value.get("address", 0) < 0 else []
        return own + [a for item in value.values() for a in negative_addresses(item)]
    if isinstance(value, list):
        return [a for item in value for a in negative_addresses(item)]
    return []


def test_calls_from_threads_are_not_lost(traced):
    calls = [
        c for c in traced("threads", 4, 100)["calls"] if c["function"] != "main.main"
    ]
    assert len({call["thread"] for call in calls}) == 4
    assert sorted(
        (plain(c["arguments"]["thread"]), plain(c["arguments"]["i"])) for c in calls
    ) == [(thread, i) for thread in range(4) for i in range(100)]
    assert all(
        plain(c["returned"])
        == plain(c["arguments"]["thread"]) * 1_000_000 + plain(c["arguments"]["i"])
        for c in calls
    )


def test_calls_inside_the_library_side_are_recorded(traced):
    calls = traced("inner", 5)["calls"]
    outer = next(i for i, c in enumerate(calls) if c["function"] == "shapes.repeat")
    small = [c for c in calls if c["function"] == "shapes.small"]
    assert [plain(call["returned"]) for call in small] == [0, 1, 2, 3, 4, 3]
    assert [call["parent"] == outer for call in small] == [True] * 5 + [False]


def test_unnamed_functions_of_the_library_side_are_recorded_up_to_the_limit(traced):
    def small_calls(named):
        record = traced("inner", 500, named=named)
        found = [c for c in record["calls"] if c["function"] == "shapes.small"]
        assert plain(found[-1]["returned"]) == 3  # main.rs の側からの呼び出しは残る
        return len(found), record["limitedFunctions"]

    assert small_calls([]) == (101, ["shapes.small"])
    assert small_calls(["shapes.small"]) == (501, [])


def test_functions_of_a_crate_are_recorded_only_when_the_experiment_calls_them(traced):
    record = traced("crates", 500)
    calls = [call for call in record["calls"] if call["external"]]
    text, checksum = ("bytes", 9), 0x11E60398
    assert [summary(call) for call in calls[:2]] == [
        ("adler2::adler32_slice", {"data": text}, checksum, False),
        ("adler2::adler32", {"reader": text}, checksum, False),
    ]
    assert [call["function"] for call in calls[2:]] == ["adler2::adler32_slice"] * 99
    assert record["limitedFunctions"] == ["adler2::adler32_slice"]


def test_writers_and_readers(traced):
    record = traced("files")
    events = [
        (event["operation"], event["writer"])
        for event in record["events"]
        if event["operation"] in ("write", "read")
    ]
    assert events == [
        ("write", "main.write_metrics"),
        ("write", "main.main"),  # panic で抜けた後
        ("read", "main.read_answer"),
        ("write", "main.write_metrics"),  # 別のスレッド
        ("write", "main.write_through_wrapper"),  # ラッパーの中
        ("write", "main.write_through_wrapper"),
    ]
    # 名指しされた関数が、名指しされていない関数を通して書いたものは、名指しされた関数のもの
    named = traced("files", named=("main.write_through_helper",))
    writers = [e["writer"] for e in named["events"] if e["operation"] == "write"]
    assert writers[-2:] == ["main.write_through_wrapper", "main.write_through_helper"]
    calls = {call["function"]: call for call in record["calls"]}
    assert calls["main.write_then_panic"]["raised"]
    assert all("eventsAfter" in call for call in record["calls"])
    first = next(c for c in record["calls"] if c["function"] == "main.write_metrics")
    assert record["calls"][first["parent"]]["function"] == "main.write_then_panic"
    saved = next(c for c in record["calls"] if c["function"] == "main.Disk.save")
    assert summary(saved)[1]["path"] == "results/metrics.json"


def test_child_processes_are_followed(traced):
    record = traced("children")
    work = [call for call in record["calls"] if call["function"] == "main.work"]
    assert sorted(plain(call["returned"]) for call in work) == [5, 1000005, 2000005]
    assert len({call["process"] for call in work}) == 3


def test_functions_of_two_languages_are_recorded_together(built, traced):
    record = traced(
        built / "experiment",
        languages=("python", "rust"),
        command=(sys.executable, TARGET / "src/start.py"),
    )
    calls = [(call["function"], call["file"][-3:]) for call in record["calls"]]
    assert calls[0] == ("start.start_rust", ".py")
    assert ("main.work", ".rs") in calls
    assert len({call["process"] for call in record["calls"]}) == 2


def test_methods_and_functions_that_cannot_be_seen(traced):
    record = traced("others", 5)
    calls = [summary(call) for call in record["calls"]]
    settings = {"model": "a", "temperature": 0.0, "top_k": None, "greedy": False}
    renamed = ("main.Settings.rename", {"self": settings, "model": "b"}, "models/b")
    assert calls[1][:3] == renamed
    assert calls[2][0] == "shapes.scorer"
    assert calls[3][:3] == (
        "shapes.Exact.score",
        {"self": {"weight": 3}, "answer": 7},
        21,
    )
    assert calls[4][:3] == ("main.bytes_of", {"text": "ab"}, ("bytes", 2))
    # 値を持つ enum の並びは、表の 1 行ではなく、要素に分かれる
    outcomes = next(c for c in record["calls"] if c["function"] == "main.outcomes")
    assert [plain(value) for value in _elements(outcomes["returned"])] == [
        {"Scored": 0.5},
        {"Scored": 0.75},
    ]
    assert record["unobservedFunctions"] == ["main.embedded"]
    # プロセスを終わらせた関数は、戻っていないが、失敗でもない
    left = next(c for c in record["calls"] if c["function"] == "main.leave_early")
    assert "returned" not in left and "raised" not in left
    assert left["eventsAfter"] == len(record["events"])
