"""Agent のログの hook。agent が道具を使う前と、応答を終えるときに、ログの増えた分と、そこまでのハッシュチェーンの値を、GitHub に足す。

agent の実行環境の設定から呼ばれる（hook の入力は、標準入力の JSON）。このファイルだけで動く（Python の標準の機能と、git だけを使う）。
足す先は、agent が動いているプロジェクト（環境変数 CLAUDE_PROJECT_DIR）の、origin のリポジトリの、ブランチ agent-log。
1 回に、commit を 1 つ足す。commit のファイルは、前回から増えたログの行（生ログ）。commit の文は、道具の番号と、ログごとの行数とハッシュチェーンの値。
ハッシュチェーンは、ログの 1 行ごとに、前の値と合わせて、ハッシュ値を取ったもの。足した後で、ログを書き換えると、値が合わなくなる。
GitHub に出さない文字（メールアドレスなど）は、手元のファイル（~/.config/formal-first-verification/hidden.txt。1 行に 1 つ）に書いておくと、伏せてから足す。
クレデンシャルのファイル（~/.airas/credentials.json）の値も、実行のたびに読んで、伏せてから足す（秘密でない名前の値は除く）。
ハッシュチェーンの値は、伏せる前のログから取る。なので、伏せた行より後ろの値は、足したログと合わなくなり、検証は「改変されていない」を偽にする。
--from-now を付けると、まだ足していない会話のログは、その時点の行数とハッシュチェーンの値だけを足し（logs/<ログの名前>/start.json）、中身は、その後の行から足す。
会話の途中から記録を始めるとき（研究の前の会話を出さないとき）に使う。subagent のログは、いつも 1 行目から足す。

使い方: python -m airas.verification.observation_and_record.observers.agent_log_hook [--from-now]
"""

import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

# 相対 import にしない: このファイルは、ファイル名を指して直に動かされることがある
from airas.core.credentials import CREDENTIAL_SPECS, CREDENTIALS_PATH
from airas.verification.constants import AGENT_LOG_BRANCH

# ブランチの中の、ログの置き場。logs/<ログの名前>/<最初の行>-<最後の行>.jsonl
LOGS = "logs"


def _place(remote: str) -> Path:
    """そのリポジトリのための、手元の作業の置き場（ブランチに足すための clone）。"""
    return (
        Path.home()
        / ".cache"
        / "formal-first-verification"
        / "agent-log"
        / re.sub(r"[^\w.-]+", "_", remote)
    )


def origin(project: Path) -> str:
    return subprocess.run(
        ["git", "-C", str(project), "remote", "get-url", "origin"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def chain_heads(lines, head=""):
    """行ごとの、ハッシュチェーンの値。行は、改行を含むバイト列。head は、最初の行の前までの値。"""
    for line in lines:
        head = hashlib.sha256(head.encode() + line).hexdigest()
        yield head


def complete_lines(transcript: Path) -> list[bytes]:
    """ログの行のうち、書き終わっているもの（改行で終わる行）。"""
    with transcript.open("rb") as lines:
        return [line for line in lines if line.endswith(b"\n")]


def credential_values() -> list[bytes]:
    """クレデンシャルのファイルの値。秘密でない名前（CREDENTIAL_SPECS の is_secret=False）の値は除く。"""
    if not CREDENTIALS_PATH.exists():
        return []
    # 読めないときはエラーにして、伏せないまま足すことはしない（load_credentials は空にして続けるので使わない）
    credentials = json.loads(CREDENTIALS_PATH.read_text(encoding="utf-8"))
    non_secret = {spec.name for spec in CREDENTIAL_SPECS if not spec.is_secret}
    return [
        value.encode()
        for name, value in credentials.items()
        if name not in non_secret and isinstance(value, str) and value
    ]


def hidden_strings() -> list[bytes]:
    """GitHub に出さない文字。手元のファイルから読む（リポジトリには置かない）。"""
    listed = Path.home() / ".config" / "formal-first-verification" / "hidden.txt"
    hidden = (
        [
            line.encode()
            for line in listed.read_text(encoding="utf-8").splitlines()
            if line
        ]
        if listed.exists()
        else []
    )
    # 長いものから伏せる: 短い値が長い値の一部のとき、長い値の残りが出ないように
    return sorted(hidden + credential_values(), key=len, reverse=True)


def hide(line: bytes, hidden: list[bytes]) -> bytes:
    for text in hidden:
        line = line.replace(text, b"[hidden]")
    return line


def read_logs(event: dict) -> dict[str, list[bytes]]:
    """hook の入力から、足すログを決めて、行を読む。subagent の中の呼び出しなら、その subagent のログも読む。"""
    main = Path(event["transcript_path"])
    paths = [main]
    if event.get("agent_id"):
        paths.append(
            main.with_suffix("") / "subagents" / f"agent-{event['agent_id']}.jsonl"
        )
    return {path.name: complete_lines(path) for path in paths if path.exists()}


def anchor(name: str, lines: list[bytes]) -> dict:
    """そのログの、今の行数と、最後の行までのハッシュチェーンの値。"""
    heads = list(chain_heads(lines))
    head = heads[-1] if heads else ""
    return {"transcript": name, "lineCount": len(lines), "head": head}


def push(
    remote: str,
    branch: str,
    message: str,
    logs: dict[str, list[bytes]],
    from_now: set[str],
) -> None:
    """ログの増えた分をファイルにして、commit を 1 つ、ブランチに足す。増えた分が無くても、commit は足す。
    from_now は、まだ足していなければ、今の行数から始めるログの名前。"""
    clone = _place(remote) / "clone"
    clone.mkdir(parents=True, exist_ok=True)

    def git(*arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", str(clone), *arguments],
            check=True,
            capture_output=True,
            text=True,
        )

    hidden = hidden_strings()
    # 道具の呼び出しが並んで走ると、hook も並んで走る。1 つずつ足す
    with (clone.parent / "lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not (clone / ".git").exists():
            git("init", "--quiet")
            git("remote", "add", "origin", remote)
        fetched = subprocess.run(
            [
                "git",
                "-C",
                str(clone),
                "fetch",
                "--quiet",
                "--depth",
                "1",
                "origin",
                branch,
            ],
            capture_output=True,
        )
        git(
            "checkout",
            "--quiet",
            "-B",
            branch,
            *(["FETCH_HEAD"] if fetched.returncode == 0 else []),
        )
        for name, lines in logs.items():
            directory = clone / LOGS / name
            # すでに足した行数は、ブランチにあるファイルの名前から分かる
            pushed = max(
                (int(path.stem.split("-")[1]) for path in directory.glob("*.jsonl")),
                default=0,
            )
            start = directory / "start.json"
            if start.exists():
                pushed = max(pushed, json.loads(start.read_text())["lineCount"])
            elif pushed == 0 and name in from_now:
                directory.mkdir(parents=True, exist_ok=True)
                start.write_text(json.dumps(anchor(name, lines)))
                git("add", str(directory))
                continue
            if len(lines) > pushed:
                directory.mkdir(parents=True, exist_ok=True)
                (directory / f"{pushed + 1:08d}-{len(lines):08d}.jsonl").write_bytes(
                    b"".join(hide(line, hidden) for line in lines[pushed:])
                )
                git("add", str(directory))
        git(
            "-c",
            "user.name=agent-log-hook",
            "-c",
            "user.email=agent-log-hook@users.noreply.github.com",
            "commit",
            "--quiet",
            "--allow-empty",
            "-m",
            message,
        )
        git("push", "--quiet", "origin", f"HEAD:{branch}")


if __name__ == "__main__":
    event = json.load(sys.stdin)
    remote = origin(Path(os.environ["CLAUDE_PROJECT_DIR"]))
    logs = read_logs(event)
    value = {
        "session": event["session_id"],
        "event": event["hook_event_name"],
        "toolUseId": event.get("tool_use_id"),
        "agentId": event.get("agent_id"),
        "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "anchors": [anchor(name, lines) for name, lines in logs.items()],
    }
    try:
        push(
            remote,
            AGENT_LOG_BRANCH,
            json.dumps(value),
            logs,
            {Path(event["transcript_path"]).name}
            if "--from-now" in sys.argv
            else set(),
        )
    except subprocess.CalledProcessError as error:
        # 足せなかったときは、道具を止めない。値が途切れるので、検証の側で、検証不能になる
        print(f"agent_log_hook: ログを足せなかった: {error.stderr}", file=sys.stderr)
