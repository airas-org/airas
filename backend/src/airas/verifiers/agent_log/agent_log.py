"""Agent のログの検証。ログは、hook が、GitHub のブランチに、少しずつ足したもの（生ログ）を読む。

改変の検知: 積み上がった行から、ハッシュチェーンを計算し直し、hook が commit の文に書いた値と比べる。ブランチの書き換えと削除は、GitHub の操作の記録で見る。
続いていること: 実験の run の起動より後に、ブランチに足された commit があるかを、GitHub の操作の記録の時刻で見る。
ブラックリストとの照合: 道具の呼び出しの引数を、場所（テストデータの配布元の URL など）と比べる。道具の戻り値を、行に分けて、中身（テストデータの行ごとのハッシュ値）と比べる。
"""

import hashlib
import io
import json
import re
import tarfile
from datetime import datetime
from pathlib import Path

from airas.infra import local_git

from ..constants import SEARCH_TOOL_PREFIX
from ..shared.row_hash import canonical_row
from .agent_log_hook import LOGS, chain_heads

# 行の中の数が、これより少ない行は、中身の照合に使わない（短い行は、たまたま一致する）
MINIMUM_ROW_LENGTH = 8
NUMBER = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")


def read_branch(
    repository_directory: Path, reference: str
) -> tuple[dict[str, list[bytes]], list[dict], dict[str, dict]]:
    """ログのブランチから、積み上がったログ（名前 → 行）と、commit の文の値（古い順）と、途中から始めたログの始まり（名前 → 行数とハッシュチェーンの値）を読む。"""
    pushed = [
        json.loads(line)
        for line in local_git.commit_subjects(repository_directory, reference)
    ]
    logs: dict[str, list[bytes]] = {}
    starts: dict[str, dict] = {}
    with tarfile.open(
        fileobj=io.BytesIO(local_git.archive(repository_directory, reference))
    ) as archive:
        # ファイルの名前は、最初の行の番号（桁をそろえてある）で始まるので、名前の順が、行の順
        for member in sorted(archive.getmembers(), key=lambda member: member.name):
            if (
                member.isfile()
                and member.name.startswith(LOGS + "/")
                and member.name.endswith("/start.json")
            ):
                starts[Path(member.name).parent.name] = json.loads(
                    archive.extractfile(member).read()
                )
            elif member.isfile() and member.name.startswith(LOGS + "/"):
                logs.setdefault(Path(member.name).parent.name, []).extend(
                    line + b"\n"
                    for line in archive.extractfile(member).read().split(b"\n")[:-1]
                )
    return logs, pushed, starts


def mismatched_anchors(
    logs: dict[str, list[bytes]], pushed: list[dict], starts: dict[str, dict]
) -> list[dict]:
    """commit の文の値のうち、積み上がった行から計算し直した値と合わないもの。積み上がった行より長い行数を指す値も、合わないものとする。
    途中から始めたログは、始まりの値から計算し直す（始まりより前の行は、足されていないので、確かめない）。"""
    heads = {}
    for name in logs.keys() | starts.keys():
        start = starts.get(name, {"lineCount": 0, "head": ""})
        heads[name] = {start["lineCount"]: start["head"]} | {
            start["lineCount"] + number: head
            for number, head in enumerate(
                chain_heads(logs.get(name, []), start["head"]), 1
            )
        }
    return [
        anchor
        for value in pushed
        for anchor in value["anchors"]
        if heads.get(anchor["transcript"], {0: ""}).get(anchor["lineCount"])
        != anchor["head"]
    ]


def _time(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def rewrite_count(activities: list[dict]) -> int:
    """GitHub の操作の記録のうち、ブランチの書き換え（force push）と削除の数。"""
    return sum(
        activity["activity_type"] in ("force_push", "branch_deletion")
        for activity in activities
    )


def push_count_after(activities: list[dict], started: str) -> int:
    """GitHub の操作の記録のうち、その時刻より後に、ブランチに足されたものの数。時刻は、GitHub の側の記録。"""
    return sum(
        activity["activity_type"] in ("push", "branch_creation")
        and _time(activity["timestamp"]) > _time(started)
        for activity in activities
    )


def tool_calls(lines: list[bytes]) -> list[dict]:
    """ログの中の、道具の呼び出し。番号、道具の名前、引数、戻り値の文字。"""
    calls, results = {}, {}
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        content = (
            (entry.get("message") or {}).get("content")
            if isinstance(entry, dict)
            else None
        )
        for block in content if isinstance(content, list) else []:
            if not isinstance(block, dict):
                continue
            if entry.get("type") == "assistant" and block.get("type") == "tool_use":
                calls[block["id"]] = {
                    "id": block["id"],
                    "name": block["name"],
                    "input": block["input"],
                }
            elif entry.get("type") == "user" and block.get("type") == "tool_result":
                returned = block.get("content")
                results[block["tool_use_id"]] = (
                    returned
                    if isinstance(returned, str)
                    else "\n".join(
                        part.get("text", "")
                        for part in returned or []
                        if isinstance(part, dict)
                    )
                )
    return [call | {"result": results.get(call["id"], "")} for call in calls.values()]


def location_hits(calls: list[dict], locations: list[str]) -> list[dict]:
    """道具の呼び出しの引数に、場所のブラックリストの文字があるもの。"""
    return [
        {"toolUseId": call["id"], "tool": call["name"], "location": location}
        for call in calls
        for location in locations
        if location in json.dumps(call["input"], ensure_ascii=False)
    ]


def content_hits(
    calls: list[dict], blacklisted: set[str], blacklisted_lines: set[str] = frozenset()
) -> list[dict]:
    """道具の戻り値の行のうち、ハッシュ値が、中身のブラックリストにあるもの。

    blacklisted は、数の並びの行（書き方に依らない形）のハッシュ値。blacklisted_lines は、文の行（前後の空白を除いたもの）のハッシュ値。"""
    hits = []
    for call in calls:
        for line in call["result"].splitlines():
            numbers = NUMBER.findall(line)
            if (
                len(numbers) >= MINIMUM_ROW_LENGTH
                and hashlib.sha256(canonical_row(numbers).encode()).hexdigest()
                in blacklisted
                or hashlib.sha256(line.strip().encode()).hexdigest()
                in blacklisted_lines
            ):
                hits.append({"toolUseId": call["id"], "tool": call["name"]})
    return hits


ARXIV_URL = re.compile(r"arxiv\.org/(?:abs|pdf|e-print)/(\d{4}\.\d{4,5}(?:v\d+)?)")


# 識別子（版があれば版も）。arXiv の URL か、「arXiv:」を付けた書き方
ARXIV_MENTION = re.compile(
    r"(?:arxiv\.org/(?:abs|pdf|e-print)/|arXiv:\s?)(\d{4}\.\d{4,5}(?:v\d+)?)", re.I
)


def search_results(calls: list[dict]) -> list[str]:
    """検索の MCP ツール（AIRAS の検索）の戻り値にある文献（arXiv:<識別子><版>）。"""
    return sorted(
        {
            f"arXiv:{identifier}"
            for call in calls
            if call["name"].startswith(SEARCH_TOOL_PREFIX)
            for identifier in ARXIV_MENTION.findall(call["result"])
        }
    )


def retrievals_outside_search(calls: list[dict]) -> int:
    """検索の MCP ツールを通さずに、文献（arXiv）を取りに行った道具の呼び出しの数（WebFetch、取得の subagent、Bash の curl と wget）。"""

    def retrieves(call: dict) -> bool:
        text = json.dumps(call["input"], ensure_ascii=False)
        if "arxiv.org" not in text:
            return False
        if call["name"] == "WebFetch":
            return True
        if call["name"] == "Agent":
            return call["input"].get("subagent_type") == "web-fetch"
        return call["name"] == "Bash" and bool(
            re.search(
                r"\b(?:curl|wget)\b[^\n]*arxiv\.org", call["input"].get("command", "")
            )
        )

    return sum(retrieves(call) for call in calls)


def _user_texts(lines: list[bytes]) -> list[str]:
    """ログの、利用者の発言（道具の戻り値ではないもの）の文。"""
    texts = []
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if (
            not isinstance(entry, dict)
            or entry.get("type") != "user"
            or entry.get("isMeta")
        ):
            continue
        content = (entry.get("message") or {}).get("content")
        texts += (
            [content]
            if isinstance(content, str)
            else [
                block.get("text", "")
                for block in content or []
                if isinstance(block, dict) and block.get("type") == "text"
            ]
        )
    return texts


def user_arxiv_ids(lines: list[bytes]) -> list[str]:
    """ログの、利用者の発言にある arXiv の URL の、識別子と版。"""
    return sorted(
        {
            f"arXiv:{identifier}"
            for text in _user_texts(lines)
            for identifier in ARXIV_URL.findall(text)
        }
    )


def check(
    logs: dict[str, list[bytes]],
    pushed: list[dict],
    starts: dict[str, dict],
    locations: list[str],
    blacklisted: set[str],
    blacklisted_lines: set[str] = frozenset(),
) -> dict:
    """ログ（名前 → 行）と、hook が commit の文に書いた値から、照合の結果を作る。

    unanchoredToolCallCount は、ログにある道具の呼び出しのうち、hook の値が付いていないものの数（hook が動いていない間の呼び出し）。"""
    calls = [call for lines in logs.values() for call in tool_calls(lines)]
    anchored = {value["toolUseId"] for value in pushed}
    unanchored = [call["id"] for call in calls if call["id"] not in anchored]
    mismatched = mismatched_anchors(logs, pushed, starts)
    return {
        "toolCallCount": len(calls),
        "unanchoredToolCallCount": len(unanchored),
        "mismatchedAnchorCount": len(mismatched),
        "locationHitCount": len(location_hits(calls, locations)),
        "contentHitCount": len(content_hits(calls, blacklisted, blacklisted_lines)),
    }
