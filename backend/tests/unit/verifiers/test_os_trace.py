"""OS の観測の確かめ。見られる側のプログラムを、見張り役の下で動かし、誰が書いたかが取れるかを見る。Linux で、ptrace が使えることが要る。"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

TARGET = Path(__file__).parent / "os_trace_target"


def traced(
    tmp_path,
    *steps,
    watch=("results/metrics.json",),
    watch_read=(),
    languages=("python",),
):
    output = tmp_path / "observed_writes.json"
    (tmp_path / "reference").mkdir(exist_ok=True)
    (tmp_path / "reference/answer.txt").write_text("answer")
    subprocess.run(
        [
            sys.executable,
            "-m",
            "airas.verification.observation_and_record.observers.os_trace",
            "--output",
            str(output),
            "--process-id-file",
            str(tmp_path / "process_id"),
            *[a for path in watch for a in ("--watch", str(tmp_path / path))],
            *[a for path in watch_read for a in ("--watch-read", str(tmp_path / path))],
            *[a for language in languages for a in ("--language", language)],
            "--code",
            str(TARGET),
            "--",
            sys.executable,
            str(TARGET / "experiment.py"),
            *steps,
        ],
        cwd=tmp_path,
        check=True,
    )
    return json.loads(output.read_text())


def writers(record):
    return sorted({event["writer"] for event in record["events"]}, key=str)


def test_the_declared_function_is_the_only_writer(tmp_path):
    record = traced(tmp_path)
    assert writers(record) == ["experiment.write_metrics"]
    assert {event["operation"] for event in record["events"]} == {"open", "write"}
    assert {event["path"] for event in record["events"]} == {"results/metrics.json"}


@pytest.mark.parametrize(
    "step",
    ["overwrite", "write_from_thread", "replace_by_rename", "write_with_c_function"],
)
def test_another_writer_is_seen(tmp_path, step):
    expected = "overwrite" if step == "write_from_thread" else step
    assert writers(traced(tmp_path, step)) == sorted(
        ["experiment.write_metrics", f"experiment.{expected}"]
    )


def test_a_child_process_is_followed(tmp_path):
    record = traced(tmp_path, "write_from_child_process")
    processes = {event["process"] for event in record["events"]}
    assert len(processes) == 2
    # 子プロセスの中の呼び出しは、実験コードの関数ではないので、書いた関数は付かない
    assert writers(record) == sorted(["experiment.write_metrics", None], key=str)


def test_a_watched_folder_covers_the_files_under_it(tmp_path):
    record = traced(tmp_path, "write_into_folder", watch=("results",))
    assert {
        event["path"] for event in record["events"] if event["operation"] == "write"
    } == {"results/metrics.json", "results/scores/a.json"}
    assert {
        event["writer"]
        for event in record["events"]
        if event["path"] == "results/scores/a.json"
    } == {"experiment.write_into_folder"}


def test_opening_a_watched_file_for_reading_is_seen(tmp_path):
    record = traced(tmp_path, "read_reference", watch_read=("reference",))
    reads = [event for event in record["events"] if event["operation"] == "read"]
    assert [
        (event["path"], event["writer"], event["bytesRead"], event["size"])
        for event in reads
    ] == [("reference/answer.txt", "experiment.read_reference", 6, 6)]
    # 見ていないファイルを読んでも、記録しない
    assert not [
        event
        for event in traced(tmp_path, "read_reference")["events"]
        if event["operation"] == "read"
    ]


def test_connections_are_recorded_with_their_address(tmp_path):
    record = traced(tmp_path, "connect_outside")
    connections = [
        (event["address"], event["port"], event["writer"])
        for event in record["events"]
        if event["operation"] == "connect"
    ]
    assert connections == [
        ("127.0.0.1", 9, "experiment.connect_outside"),
        ("192.0.2.1", 9, "experiment.connect_outside"),
        ("127.0.0.1", 9, "experiment.connect_outside"),
    ]


def plain(value):
    """記録の値を、比べるために、Python の値に戻す。"""
    if value is None:
        return None
    return (
        [plain(item) for item in value["items"]]
        if "items" in value
        else value.get("value")
    )


def test_calls_are_recorded_with_arguments_and_returned_values(tmp_path):
    record = traced(tmp_path, "call_functions")
    calls = [
        call
        for call in record["calls"]
        if call["function"]
        in ("experiment.write_metrics", "experiment.build_prompt", "experiment.fail")
    ]
    assert [
        (
            call["function"],
            {name: plain(value) for name, value in call["arguments"].items()},
        )
        for call in calls
    ] == [
        ("experiment.write_metrics", {"value": 0.9577}),
        (
            "experiment.build_prompt",
            {
                "values": [0.5, -3, 2**100, None, True, [1, "a"]],
                "template": "{count} 個の値:",
                "count": 6,
            },
        ),
        ("experiment.fail", {"reason": "止める"}),
        ("experiment.build_prompt", {"values": [], "template": "スレッド", "count": 0}),
    ]
    assert calls[0]["returned"]["type"] == "NoneType"
    # py-spy なら途中で切れる長さの文字列も、全部読む
    assert plain(calls[1]["returned"]) == "6 個の値:" + "x" * 5000
    assert calls[2].get("raised") and "returned" not in calls[2]
    assert plain(calls[3]["returned"]) == "スレッド" + "x" * 5000
    assert calls[3]["thread"] != calls[1]["thread"]
    # 外側の呼び出しは、同じスレッドで実行中の呼び出し。別のスレッドの呼び出しには無い
    outer = next(
        index
        for index, call in enumerate(record["calls"])
        if call["function"] == "experiment.call_functions"
    )
    assert calls[1]["parent"] == outer and calls[3]["parent"] is None


HELPER = """
class Table:
    def __init__(self, rows):
        self.rows = rows
    def total(self, times):
        return sum(self.rows) * times + (self.total(times - 1) if times else 0)
def save(path, value):
    with open(path, "a") as file:
        file.write(str(inner(value)))
def inner(value):
    return total(value)
def total(value):
    return value
def broken(reason):
    raise ValueError(reason)
"""


def test_library_functions_are_recorded_only_when_the_experiment_calls_them(
    tmp_path, monkeypatch
):
    library = tmp_path / "lib/site-packages/helper"
    library.mkdir(parents=True)
    (library / "__init__.py").write_text("")
    (library / "table.py").write_text(HELPER)
    monkeypatch.setenv("PYTHONPATH", str(library.parent))
    record = traced(tmp_path, "call_library")
    calls = [call for call in record["calls"] if call["external"]]
    # 中から呼ばれた total と inner は、名前が同じものも、記録しない
    assert [
        (
            call["function"],
            {k: plain(v) for k, v in call["arguments"].items() if k != "self"},
            plain(call["returned"]) if "returned" in call else "例外",
        )
        for call in calls
    ] == [
        ("helper.table.Table.__init__", {"rows": [1, 2]}, None),
        ("helper.table.Table.total", {"times": 3}, 18),
        (
            "helper.table.save",
            {"path": "results/metrics.json", "value": 0.5},
            None,
        ),
        ("helper.table.broken", {"reason": "理由"}, "例外"),
    ]
    outer = next(
        index
        for index, call in enumerate(record["calls"])
        if call["function"] == "experiment.call_library"
    )
    assert {call["parent"] for call in calls} == {outer}
    # ライブラリの中での書き込みは、それを呼んだ、実験コードの関数のもの
    assert "experiment.call_library" in writers(record)


def test_child_processes_are_recorded_with_their_parent_and_lifetime(tmp_path):
    record = traced(tmp_path, "solve_in_child_processes", watch=("results",))
    root, *others = record["processes"]
    # 実験コードの関数を呼んだ子だけ（multiprocessing の見張りのプロセスなど、呼び出しの無い子もある）
    children = [
        process
        for process in others
        if any(call["process"] == process["process"] for call in record["calls"])
    ]
    assert (
        root["parent"] is None
        and [child["parent"] for child in children] == [root["process"]] * 2
    )
    for problem, child in zip((1, 2), children, strict=False):
        own = [call for call in record["calls"] if call["process"] == child["process"]]
        assert [call["function"] for call in own] == [
            "experiment.answer",
            "experiment.build_prompt",
        ]
        # py-spy を使わずに読むので、ほかのプロセスのメモリを読むことを制限した計算機でも、子の引数と、子が書いたファイルの関数が取れる
        assert plain(own[1]["arguments"]["count"]) == problem
        assert [
            (event["writer"], event["process"])
            for event in record["events"]
            if event["path"] == f"results/answer{problem}.json"
        ] == [("experiment.answer", child["process"])] * 2
        written = next(
            index
            for index, call in enumerate(record["calls"])
            if call["function"] == "experiment.write_metrics"
            and plain(call["arguments"]["value"]) == problem
        )
        assert record["calls"][written]["process"] == root["process"]
        assert child["started"] <= written < child["ended"]


def test_a_partial_read_is_recorded_with_its_byte_count(tmp_path):
    record = traced(tmp_path, "read_part_of_reference", watch_read=("reference",))
    reads = [
        (event["writer"], event["bytesRead"], event["size"])
        for event in record["events"]
        if event["operation"] == "read"
    ]
    assert reads == [("experiment.read_part_of_reference", 2, 6)]


def test_the_peak_memory_is_read_before_the_process_ends(tmp_path):
    # 終わった後の ru_maxrss は、CPU の多い計算機で小さく出る（0 にもなる）ので、終わる直前に読んだ値を記録する
    assert traced(tmp_path, "hold_memory")["maxMemoryKibibytes"] >= 64 * 1024


def test_the_shared_libraries_and_the_package_folders_that_were_opened_are_recorded(
    tmp_path,
):
    record = traced(tmp_path)
    assert os.path.realpath(sys.executable) in record["programs"]
    # Python の処理系が、起動のときに読み込むもの
    assert any(
        Path(library).name.startswith("libc.so") for library in record["libraries"]
    )
    assert all(Path(library).is_absolute() for library in record["libraries"])
    assert all(
        Path(folder).name in ("site-packages", "dist-packages")
        for folder in record["packageFolders"]
    )


def test_a_language_without_calls_is_named(tmp_path):
    record = traced(tmp_path, languages=("python", "rust"))
    assert record["calls"] is None
    assert record["unobservedLanguages"] == ["rust"]
    # 書いた関数は、観測できた言語のものが付く
    assert writers(record) == ["experiment.write_metrics"]
