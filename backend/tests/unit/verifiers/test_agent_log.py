"""Agent のログの検証の確かめ。作り物のログを使う。"""

import hashlib
import json
import struct

from airas.verification._shared import row_hash
from airas.verification.observation_and_record.observers.agent_log_hook import (
    chain_heads,
)
from airas.verification.observation_and_record.record import assemble_record
from airas.verification.verifiers.agent_log import agent_log


def entry(kind, block):
    return (json.dumps({"type": kind, "message": {"content": [block]}}) + "\n").encode()


def log(result_text="total 0"):
    return [
        entry(
            "assistant",
            {
                "type": "tool_use",
                "id": "t1",
                "name": "Bash",
                "input": {"command": "ls data"},
            },
        ),
        entry(
            "user", {"type": "tool_result", "tool_use_id": "t1", "content": result_text}
        ),
        entry(
            "assistant",
            {
                "type": "tool_use",
                "id": "t2",
                "name": "WebFetch",
                "input": {"url": "https://example.org/paper"},
            },
        ),
        entry(
            "user",
            {
                "type": "tool_result",
                "tool_use_id": "t2",
                "content": [{"type": "text", "text": "a page"}],
            },
        ),
    ]


def anchors(lines, counts):
    """commit の文の値。1 つの commit に、ログ（session.jsonl）の値が 1 つ。"""
    heads = [""] + list(chain_heads(lines))
    return [
        {
            "anchors": [
                {
                    "transcript": "session.jsonl",
                    "lineCount": count,
                    "head": heads[count],
                }
            ]
        }
        for count in counts
    ]


def mismatched_counts(lines, recorded):
    return [
        anchor["lineCount"]
        for anchor in agent_log.mismatched_anchors(
            {"session.jsonl": lines}, recorded, {}
        )
    ]


def test_an_untouched_log_matches_its_anchors():
    lines = log()
    assert mismatched_counts(lines, anchors(lines, [0, 1, 3, 4])) == []


def test_rewriting_deleting_inserting_or_rebuilding_a_line_is_detected():
    lines = log()
    recorded = anchors(lines, [1, 3, 4])
    rewritten = [lines[0], lines[1].replace(b"total 0", b"total 9"), *lines[2:]]
    assert mismatched_counts(rewritten, recorded) == [3, 4]
    assert mismatched_counts(lines[:1] + lines[2:], recorded) == [3, 4]
    assert mismatched_counts([lines[0], lines[0], *lines[1:]], recorded) == [3, 4]
    assert mismatched_counts(log("another run"), recorded) == [3, 4]


def test_an_anchor_of_a_log_that_was_never_pushed_does_not_match():
    lines = log()
    assert [
        anchor["lineCount"]
        for anchor in agent_log.mismatched_anchors({}, anchors(lines, [0, 2]), {})
    ] == [2]


def test_rewrites_and_pushes_after_the_run_are_counted_from_the_records_of_github():
    activities = [
        {"activity_type": "branch_creation", "timestamp": "2026-12-01T10:00:00Z"},
        {"activity_type": "push", "timestamp": "2026-12-01T10:05:00Z"},
        {"activity_type": "push", "timestamp": "2026-12-01T10:20:00Z"},
    ]
    assert agent_log.rewrite_count(activities) == 0
    assert (
        agent_log.push_count_after(activities, "2026-12-01T10:10:00Z") == 1
        and agent_log.push_count_after(activities, "2026-12-01T10:30:00Z") == 0
    )
    assert (
        agent_log.rewrite_count(
            activities
            + [
                {"activity_type": "force_push", "timestamp": "x"},
                {"activity_type": "branch_deletion", "timestamp": "x"},
            ]
        )
        == 2
    )


def test_a_tool_call_naming_a_blacklisted_location_is_a_hit():
    calls = agent_log.tool_calls(log())
    assert agent_log.location_hits(calls, ["https://example.org/test.npz"]) == []
    assert agent_log.location_hits(calls, ["https://example.org/paper"]) == [
        {"toolUseId": "t2", "tool": "WebFetch", "location": "https://example.org/paper"}
    ]


def test_writing_a_blacklisted_location_into_a_file_is_not_a_hit():
    """宣言と実行の設定に場所を書く呼び出し（Write、Edit）は、一致にしない。Bash で書くと、一致になる。"""
    location = "https://example.org/test.npz"
    calls = [
        {"id": "t1", "name": "Write", "input": {"content": location}},
        {"id": "t2", "name": "Edit", "input": {"new_string": location}},
        {"id": "t3", "name": "Bash", "input": {"command": f"echo {location} > a"}},
    ]
    assert [hit["toolUseId"] for hit in agent_log.location_hits(calls, [location])] == [
        "t3"
    ]


def test_a_subagent_report_naming_a_blacklisted_location_is_not_a_hit():
    """subagent が報告の文に場所を書いた呼び出し（SubagentHandback）は、一致にしない。subagent への依頼文（Agent）に書くと、一致になる。"""
    location = "https://example.org/test.npz"
    calls = [
        {"id": "t1", "name": "SubagentHandback", "input": {"message": location}},
        {"id": "t2", "name": "Agent", "input": {"prompt": f"read {location}"}},
    ]
    assert [hit["toolUseId"] for hit in agent_log.location_hits(calls, [location])] == [
        "t2"
    ]


def test_a_returned_line_equal_to_a_test_row_is_a_hit_in_any_format():
    rows = [[5, 0, 255, 17, 3, 9, 200, 41], [1, 2, 3, 4, 5, 6, 7, 8]]
    blacklisted = set(
        row_hash.row_sha256s([2, 8], "|u1", struct.pack("16B", *rows[0], *rows[1]))
    )

    def seen(text):
        return [
            hit["toolUseId"]
            for hit in agent_log.content_hits(
                agent_log.tool_calls(log(text)), blacklisted
            )
        ]

    assert seen("5,0,255,17,3,9,200,41") == ["t1"]
    assert seen("row: [5.0, 0.0, 255.0, 17.0, 3.0, 9.0, 200.0, 41.0]") == ["t1"]
    assert seen("1 2 3 4 5 6 7 8\n5 0 255 17 3 9 200 41") == ["t1", "t1"]
    assert seen("5,0,255,17,3,9,200,42") == []
    assert seen("5,0,255,17") == []


def test_row_hashes_use_the_first_dimension_as_rows():
    data = struct.pack("<12f", *range(12))
    assert row_hash.row_sha256s([2, 2, 3], "<f4", data) == [
        hashlib.sha256(b"0,1,2,3,4,5").hexdigest(),
        hashlib.sha256(b"6,7,8,9,10,11").hexdigest(),
    ]


def pushed(lines, tool_use_ids, name="session.jsonl"):
    heads = list(chain_heads(lines))
    return [
        {
            "toolUseId": tool,
            "anchors": [
                {"transcript": name, "lineCount": count, "head": heads[count - 1]}
            ],
        }
        for count, tool in zip(range(1, len(lines) + 1, 2), tool_use_ids, strict=False)
    ]


def test_check_counts_mismatches_and_hits():
    lines = log()
    result = agent_log.check(
        {"session.jsonl": lines},
        pushed(lines, ["t1", "t2"]),
        {},
        ["https://example.org/paper"],
        set(),
    )
    assert result == {
        "toolCallCount": 2,
        "unanchoredToolCallCount": 0,
        "mismatchedAnchorCount": 0,
        "locationHitCount": 1,
        "contentHitCount": 0,
    }
    edited = [
        lines[0],
        entry(
            "user", {"type": "tool_result", "tool_use_id": "t1", "content": "edited"}
        ),
        *lines[2:],
    ]
    assert (
        agent_log.check(
            {"session.jsonl": edited}, pushed(lines, ["t1", "t2"]), {}, [], set()
        )["mismatchedAnchorCount"]
        == 1
    )


def test_a_tool_call_without_an_anchor_is_counted():
    """hook が動いていない間の呼び出しは、止めずに、数として返す。"""
    lines = log()
    result = agent_log.check(
        {"session.jsonl": lines}, pushed(lines, ["t1"]), {}, [], set()
    )
    assert result["toolCallCount"] == 2 and result["unanchoredToolCallCount"] == 1


def test_a_call_rejected_before_running_is_not_counted_as_unanchored():
    """入力の誤りで実行の前に拒まれた呼び出しは、hook が動かないので、値が無くても数えない。"""
    lines = log(
        result_text="<tool_use_error>InputValidationError: bad input</tool_use_error>"
    )
    lines[1] = entry(
        "user",
        {
            "type": "tool_result",
            "tool_use_id": "t1",
            "is_error": True,
            "content": "<tool_use_error>InputValidationError: bad input</tool_use_error>",
        },
    )
    result = agent_log.check(
        {"session.jsonl": lines}, pushed(lines, ["t2"]), {}, [], set()
    )
    assert result["toolCallCount"] == 2 and result["unanchoredToolCallCount"] == 0


def run_hook(event, project, home, wait=True, arguments=()):
    import subprocess
    import sys

    from airas.verification.observation_and_record.observers import agent_log_hook

    process = subprocess.Popen(
        [sys.executable, agent_log_hook.__file__, *arguments],
        stdin=subprocess.PIPE,
        text=True,
        env={
            "HOME": str(home),
            "PATH": "/usr/bin:/bin",
            "CLAUDE_PROJECT_DIR": str(project),
        },
    )
    process.stdin.write(json.dumps(event))
    process.stdin.close()
    if wait:
        assert process.wait() == 0
    return process


def make_project(tmp_path):
    """agent が動くプロジェクトと、その origin（手元に作ったリポジトリ）。"""
    import subprocess

    remote, project = tmp_path / "remote.git", tmp_path / "project"
    subprocess.run(["git", "init", "--quiet", "--bare", str(remote)], check=True)
    subprocess.run(["git", "init", "--quiet", str(project)], check=True)
    subprocess.run(
        ["git", "-C", str(project), "remote", "add", "origin", str(remote)], check=True
    )
    return remote, project


def pushed_values(remote):
    import subprocess

    messages = subprocess.run(
        ["git", "-C", str(remote), "log", "--reverse", "--format=%s", "agent-log"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [json.loads(line) for line in messages.splitlines()]


def test_the_hook_pushes_the_new_lines_and_the_chain_head_to_the_origin_of_the_project(
    tmp_path,
):
    """hook を、本物と同じ入力で動かす。足す先は、プロジェクトの origin（手元に作ったリポジトリ）。そのあと、ブランチからログを読んで、照合する。"""
    remote, project = make_project(tmp_path)
    home = tmp_path / "home"
    transcript = tmp_path / "session.jsonl"
    subagent = tmp_path / "session" / "subagents" / "agent-a1.jsonl"
    subagent.parent.mkdir(parents=True)
    lines = log()
    transcript.write_bytes(lines[0] + lines[1][:10])  # 2 行目は、まだ書きかけ
    subagent.write_bytes(lines[2])
    for tool, agent, written in [
        ("t1", None, lines[:3]),
        ("t2", "a1", lines[:4]),
        (None, None, lines[:4]),
    ]:
        run_hook(
            {
                "session_id": "s",
                "transcript_path": str(transcript),
                "hook_event_name": "PreToolUse" if tool else "Stop",
                "tool_use_id": tool,
                "agent_id": agent,
            },
            project,
            home,
        )
        transcript.write_bytes(b"".join(written))
    logs, values, starts = assemble_record.read_branch(remote, "agent-log")
    assert [value["toolUseId"] for value in values] == ["t1", "t2", None]
    # 書きかけの行は、足さない。次の回に、書き終わってから足す
    assert values[0]["anchors"] == [
        {
            "transcript": "session.jsonl",
            "lineCount": 1,
            "head": list(chain_heads(lines[:1]))[-1],
        }
    ]
    assert [anchor["transcript"] for anchor in values[1]["anchors"]] == [
        "session.jsonl",
        "agent-a1.jsonl",
    ]
    assert values[1]["anchors"][0] == {
        "transcript": "session.jsonl",
        "lineCount": 3,
        "head": list(chain_heads(lines[:3]))[-1],
    }
    assert logs == {"session.jsonl": lines[:4], "agent-a1.jsonl": [lines[2]]}
    assert (
        agent_log.check(logs, values, starts, [], set())["mismatchedAnchorCount"] == 0
    )


def test_from_now_pushes_only_the_lines_after_the_start(tmp_path):
    """--from-now では、最初の回は、その時点の行数と値だけを足す。中身は、その後の行から足し、値は、始まりの値から計算し直して合う。subagent のログは 1 行目から。"""
    remote, project = make_project(tmp_path)
    home = tmp_path / "home"
    transcript = tmp_path / "session.jsonl"
    subagent = tmp_path / "session" / "subagents" / "agent-a1.jsonl"
    subagent.parent.mkdir(parents=True)
    lines = log()
    subagent.write_bytes(lines[0])
    for tool, agent, written in [
        ("t1", None, lines[:2]),
        ("t2", "a1", lines[:3]),
        (None, None, lines),
    ]:
        transcript.write_bytes(b"".join(written))
        run_hook(
            {
                "session_id": "s",
                "transcript_path": str(transcript),
                "hook_event_name": "PreToolUse" if tool else "Stop",
                "tool_use_id": tool,
                "agent_id": agent,
            },
            project,
            home,
            arguments=["--from-now"],
        )
    logs, values, starts = assemble_record.read_branch(remote, "agent-log")
    assert starts == {
        "session.jsonl": {
            "transcript": "session.jsonl",
            "lineCount": 2,
            "head": list(chain_heads(lines[:2]))[-1],
        }
    }
    assert logs == {"session.jsonl": lines[2:], "agent-a1.jsonl": [lines[0]]}
    assert (
        agent_log.check(logs, values, starts, [], set())["mismatchedAnchorCount"] == 0
    )
    # 始まりの前の行の道具の呼び出し（t1）は、数えない
    assert agent_log.check(logs, values, starts, [], set())["toolCallCount"] == 2
    # 始まりより後ろの行を書き換えると、合わなくなる
    edited = {
        "session.jsonl": [lines[2], lines[3].replace(b"a page", b"b page")],
        "agent-a1.jsonl": [lines[0]],
    }
    assert (
        agent_log.check(edited, values, starts, [], set())["mismatchedAnchorCount"] == 1
    )


def test_rewriting_the_local_log_after_it_was_pushed_does_not_match(tmp_path):
    """足した後で、手元のログの、足した部分を書き換えると、次に足す値が、積み上がった行と合わなくなる。"""
    remote, project = make_project(tmp_path)
    transcript = tmp_path / "session.jsonl"
    lines = log()
    transcript.write_bytes(b"".join(lines[:2]))
    run_hook(
        {
            "session_id": "s",
            "transcript_path": str(transcript),
            "hook_event_name": "PreToolUse",
            "tool_use_id": "t1",
        },
        project,
        tmp_path / "home",
    )
    transcript.write_bytes(
        lines[0] + lines[1].replace(b"total 0", b"total 9") + lines[2] + lines[3]
    )
    run_hook(
        {
            "session_id": "s",
            "transcript_path": str(transcript),
            "hook_event_name": "PreToolUse",
            "tool_use_id": "t2",
        },
        project,
        tmp_path / "home",
    )
    logs, values, starts = assemble_record.read_branch(remote, "agent-log")
    assert (
        logs["session.jsonl"] == lines
    )  # 積み上がっているのは、最初に足した行と、その後に増えた行
    assert (
        agent_log.check(logs, values, starts, [], set())["mismatchedAnchorCount"] == 1
    )


def test_a_hidden_string_is_not_pushed_and_makes_the_later_anchors_mismatch(tmp_path):
    """手元のファイルに書いた文字は、伏せてから足す。値は、伏せる前のログのものなので、伏せた行より後ろは、合わなくなる。"""
    remote, project = make_project(tmp_path)
    home = tmp_path / "home"
    (home / ".config" / "formal-first-verification").mkdir(parents=True)
    (home / ".config" / "formal-first-verification" / "hidden.txt").write_text(
        "someone@example.org\n"
    )
    transcript = tmp_path / "session.jsonl"
    lines = log("mail someone@example.org now")
    for tool, written in [("t1", lines[:1]), ("t2", lines[:3]), (None, lines)]:
        transcript.write_bytes(b"".join(written))
        run_hook(
            {
                "session_id": "s",
                "transcript_path": str(transcript),
                "hook_event_name": "PreToolUse" if tool else "Stop",
                "tool_use_id": tool,
            },
            project,
            home,
        )
    logs, values, starts = assemble_record.read_branch(remote, "agent-log")
    pushed_text = b"".join(logs["session.jsonl"])
    assert (
        b"someone@example.org" not in pushed_text
        and b"mail [hidden] now" in pushed_text
    )
    # 1 行目までの値は合う。伏せた 2 行目を含む値（3 行、4 行）は、合わない
    assert [
        anchor["lineCount"]
        for anchor in agent_log.mismatched_anchors(logs, values, starts)
    ] == [3, 4]


def test_the_values_of_the_credentials_file_are_not_pushed(tmp_path):
    """クレデンシャルのファイルの値は、伏せてから足す。名前と、秘密でない名前（GITHUB_OWNER）の値は、そのまま。"""
    remote, project = make_project(tmp_path)
    home = tmp_path / "home"
    (home / ".airas").mkdir(parents=True)
    (home / ".airas" / "credentials.json").write_text(
        json.dumps(
            {"SAMPLE": "aaa-secret", "SAMPLE2": "bk-ddd", "GITHUB_OWNER": "someone"}
        )
    )
    transcript = tmp_path / "session.jsonl"
    transcript.write_bytes(
        b"".join(log("SAMPLE uses aaa-secret and bk-ddd for someone"))
    )
    run_hook(
        {
            "session_id": "s",
            "transcript_path": str(transcript),
            "hook_event_name": "Stop",
            "tool_use_id": None,
        },
        project,
        home,
    )
    logs, _, _ = assemble_record.read_branch(remote, "agent-log")
    pushed_text = b"".join(logs["session.jsonl"])
    assert b"aaa-secret" not in pushed_text and b"bk-ddd" not in pushed_text
    assert b"SAMPLE uses [hidden] and [hidden] for someone" in pushed_text


def test_a_credentials_file_that_is_not_json_pushes_nothing(tmp_path):
    """クレデンシャルのファイルが JSON として読めないと、伏せないまま足すことはせず、何も足さない。"""
    import subprocess

    remote, project = make_project(tmp_path)
    home = tmp_path / "home"
    (home / ".airas").mkdir(parents=True)
    (home / ".airas" / "credentials.json").write_text("SAMPLE2=bk-ddd\n")
    transcript = tmp_path / "session.jsonl"
    transcript.write_bytes(b"".join(log("bk-ddd")))
    process = run_hook(
        {
            "session_id": "s",
            "transcript_path": str(transcript),
            "hook_event_name": "Stop",
            "tool_use_id": None,
        },
        project,
        home,
        wait=False,
    )
    assert process.wait() != 0
    assert not subprocess.run(
        ["git", "ls-remote", str(remote)], check=True, capture_output=True, text=True
    ).stdout


def test_hooks_running_at_the_same_time_all_push(tmp_path):
    """道具の呼び出しが並んで走ると、hook も並んで走る。どの値も、足される。"""
    remote, project = make_project(tmp_path)
    transcript = tmp_path / "session.jsonl"
    transcript.write_bytes(b"".join(log()))
    processes = [
        run_hook(
            {
                "session_id": "s",
                "transcript_path": str(transcript),
                "hook_event_name": "PreToolUse",
                "tool_use_id": f"t{number}",
            },
            project,
            tmp_path / "home",
            wait=False,
        )
        for number in range(5)
    ]
    assert [process.wait() for process in processes] == [0] * 5
    assert sorted(value["toolUseId"] for value in pushed_values(remote)) == [
        f"t{number}" for number in range(5)
    ]
