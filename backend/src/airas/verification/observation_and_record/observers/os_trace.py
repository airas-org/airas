"""OS の観測。実験のプロセスを、子として起動し、決めたファイルへの書き込みと読み込み、外への接続を、外から見る。

見張り役（このプログラム）は、OS の機能（ptrace）で、相手が OS に頼みごと（ファイルを開く、書く、名前を変える、消す、接続する）をするたびに、相手を止める。
決めたファイルへの操作なら、その操作をした関数（実行中の、一番内側の実験コードの呼び出し）を、一緒に記録する。見たものは、見張り役が書く。
見るファイルは、ファイルでも、フォルダ（その下のすべてのファイル）でもよい。--watch は書き込み、--watch-read は読み込みを見る。
読み込みは、開いてから閉じるまでに読んだバイト数と、閉じる時点のファイルの大きさを、開いた関数と一緒に記録する（中身をすべて読んだかが分かる）。
接続（connect と、相手を付けた sendto）は、IPv4 と IPv6 のものを、すべて記録する（中継を通さない通信を見つけるため）。
読むために開けた共有ライブラリ（.so）と、開けたファイルがある Python のパッケージの置き場（site-packages）も、すべて記録する（宣言していないライブラリを見つけるため）。
実験コードの関数の呼び出しは、関数ごとに、引数と、戻り値を記録する。言語の処理系に依る部分は、function_calls/ にある。
スレッドと、子プロセスも追う。x86_64 と aarch64 で動く。

使い方: python -m airas.verification.observation_and_record.observers.os_trace --output <記録> --process-id-file <ファイル>
          [--environment-file <実験に渡す環境変数>] --watch <見るファイル> ... [--watch-read <見るファイル> ...]
          --language <実験コードの言語> ... --code <実験コードの置き場> ... [--function <すべての呼び出しを見る関数> ...] -- <実験のコマンド>
"""

import argparse
import ctypes
import json
import os
import re
import signal
import socket
import struct
import sys
from pathlib import Path

from airas.verification.observation_and_record.observers.function_calls import (
    FUNCTION_CALLS,
    FunctionCalls,
    observer_environment,
)
from airas.verification.observation_and_record.observers.ptrace import (
    ANY_PROCESS,
    MACHINE,
    OPTIONS,
    PR_SET_PTRACER,
    PTRACE_EVENT_CLONE,
    PTRACE_EVENT_EXEC,
    PTRACE_EVENT_EXIT,
    PTRACE_EVENT_FORK,
    PTRACE_EVENT_VFORK,
    PTRACE_GETEVENTMSG,
    PTRACE_SETOPTIONS,
    PTRACE_TRACEME,
    Stops,
    libc,
    link,
    process_of,
    read_bytes,
    read_string,
    syscall_stop,
)

WRITE_FLAGS = (
    0o1 | 0o2 | 0o100 | 0o1000 | 0o2000
)  # 書くために開く、作る、切り詰める、書き足す
# 頼みごとの番号は、CPU の種類で違う
NUMBERS = {
    "x86_64": {
        "open": 2,
        "creat": 85,
        "openat": 257,
        "write": 1,
        "pwrite64": 18,
        "writev": 20,
        "pwritev": 296,
        "pwritev2": 328,
        "ftruncate": 77,
        "truncate": 76,
        "rename": 82,
        "renameat": 264,
        "renameat2": 316,
        "unlink": 87,
        "unlinkat": 263,
        "connect": 42,
        "sendto": 44,
        "read": 0,
        "pread64": 17,
        "readv": 19,
        "preadv": 295,
        "preadv2": 327,
        "close": 3,
    },
    "aarch64": {
        "openat": 56,
        "write": 64,
        "pwrite64": 68,
        "writev": 66,
        "pwritev": 70,
        "pwritev2": 287,
        "ftruncate": 46,
        "truncate": 45,
        "renameat": 38,
        "renameat2": 276,
        "unlinkat": 35,
        "connect": 203,
        "sendto": 206,
        "read": 63,
        "pread64": 67,
        "readv": 65,
        "preadv": 69,
        "preadv2": 286,
        "close": 57,
    },
}[MACHINE]
NAMES = {number: name for name, number in NUMBERS.items()}
# 共有ライブラリの名前（libfoo.so、libfoo.so.1.2）と、Python のパッケージの置き場
LIBRARY = re.compile(r"\.so(\.[0-9]+)*$")
PACKAGE_FOLDER = re.compile(r"^(.*/(?:site|dist)-packages)/")


def socket_address(thread: int, address: int, length: int) -> tuple[str, int] | None:
    """connect に渡された相手の住所（IPv4 か IPv6 の、住所と番号）。それ以外（UNIX のソケットなど）は None。"""
    data = read_bytes(thread, address, min(length, 128))
    family = struct.unpack_from("H", data)[0] if len(data) >= 2 else None
    if family == socket.AF_INET and len(data) >= 8:
        return socket.inet_ntop(socket.AF_INET, data[4:8]), struct.unpack_from(
            ">H", data, 2
        )[0]
    if family == socket.AF_INET6 and len(data) >= 24:
        return socket.inet_ntop(socket.AF_INET6, data[8:24]), struct.unpack_from(
            ">H", data, 2
        )[0]
    return None


def matches(path: str, watched: tuple[str, ...]) -> bool:
    """見るファイルか、見るフォルダの下のファイルか。"""
    return any(path == entry or path.startswith(entry + os.sep) for entry in watched)


def path_from(thread: int, directory: int | None, address: int) -> str:
    """頼みごとに渡されたパスを、リンクをたどった絶対パスにする。directory は、起点のファイル記述子（None は、今の場所）。"""
    return os.path.realpath(absolute_path(thread, directory, address))


def absolute_path(thread: int, directory: int | None, address: int) -> str:
    """頼みごとに渡されたパスを、絶対パスにする（リンクは、たどらない）。"""
    path = read_string(thread, address)
    if not path.startswith("/"):
        # 今の場所を指す値は、-100
        current = (
            directory is None or ctypes.c_int32(directory & 0xFFFFFFFF).value == -100
        )
        path = os.path.join(
            link(f"/proc/{thread}/cwd")
            if current
            else link(f"/proc/{thread}/fd/{directory}"),
            path,
        )
    return os.path.normpath(path)


def trace(
    command: list[str],
    environment: dict,
    watched: set[str],
    code_paths: list[str],
    process_id_file: Path,
    languages: list[str],
    named: set[str],
    watched_reads: set[str] = frozenset(),
) -> dict:
    root = os.fork()
    if root == 0:
        libc.prctl(
            PR_SET_PTRACER, ANY_PROCESS, 0, 0, 0
        )  # メモリを読む道具（兄弟のプロセス）に、読むことを許す
        libc.ptrace(PTRACE_TRACEME, 0, None, None)
        os.execvpe(
            command[0],
            command,
            environment | observer_environment(languages),
        )
    process_id_file.write_text(str(root))
    os.waitpid(root, 0)
    libc.ptrace(PTRACE_SETOPTIONS, root, None, ctypes.c_void_p(OPTIONS))
    start = link(f"/proc/{root}/cwd")
    seen, pending, result, high_water = {root}, {}, {}, 0
    events: list[dict] = []
    watched, watched_reads = tuple(watched), tuple(watched_reads)
    # 読むために開いたファイル: (プロセス, ファイル記述子) → 場所、開いたスレッド、呼び出しの並び、読んだバイト数。読み込みの途中のスレッド → (プロセス, 記述子)
    reading: dict = {}
    in_read = {}
    # 開こうとしている共有ライブラリと、Python のパッケージの置き場: スレッド → (リンクをたどった場所, 置き場)。開けたものの集まり
    opening: dict = {}
    libraries: set[str] = set()
    package_folders: set[str] = set()
    # 起動したプログラム（リンクをたどった場所）
    programs = {link(f"/proc/{root}/exe")}
    stops = Stops()
    function_calls = FunctionCalls(languages, code_paths, named, start, events, stops)
    function_calls.on_exec(root)
    stops.resume(root)
    # プロセス → 親、起動と終了の時点（それまでに始まった呼び出しの数）。スレッドは入れない
    observed = {root: {"process": root, "parent": None, "started": 0, "ended": None}}

    def record(
        operation: str, path: str | None, thread: int, writer: str | None, **extra
    ) -> None:
        events.append(
            {
                "operation": operation,
                "path": None if path is None else os.path.relpath(path, start),
                "process": process_of(thread),
                "thread": thread,
                "writer": writer,
            }
            | extra
        )

    def finish_read(key: tuple[int, int], size: int) -> None:
        opened = reading.pop(key)
        record(
            "read",
            opened["path"],
            opened["thread"],
            opened["writer"],
            bytesRead=opened["bytes"],
            size=size,
        )

    while True:
        try:
            thread, status = stops.wait()
        except ChildProcessError:
            break
        if os.WIFEXITED(status) or os.WIFSIGNALED(status):
            if thread in observed:
                observed[thread]["ended"] = len(function_calls.calls)
            if thread == root:
                result = {
                    "exitStatus": os.WEXITSTATUS(status)
                    if os.WIFEXITED(status)
                    else -os.WTERMSIG(status),
                    "maxMemoryKibibytes": high_water,
                }
                break
            continue
        stop, deliver = os.WSTOPSIG(status), 0
        if stop == (signal.SIGTRAP | 0x80):
            kind, value, arguments = syscall_stop(thread)
            name = NAMES.get(value) if kind == "entry" else None
            if name in ("open", "creat", "openat"):
                directory, address, flags = (
                    (arguments[0], arguments[1], arguments[2])
                    if name == "openat"
                    else (None, arguments[0], arguments[1])
                )
                writing = name == "creat" or flags & WRITE_FLAGS
                given = absolute_path(thread, directory, address)
                path = os.path.realpath(given)
                if not writing:
                    # Python のパッケージの置き場は、リンクをたどる前の場所で見分ける（中のファイルが、置き場の外へのリンクのことがある）
                    folder = PACKAGE_FOLDER.match(given)
                    library = LIBRARY.search(given) or LIBRARY.search(path)
                    if folder or library:
                        opening[thread] = (
                            path if library else None,
                            folder.group(1) if folder else None,
                        )
                # フォルダを開く（中のファイルの名前を読む）ことは、読み込みに数えない
                if matches(path, watched if writing else watched_reads) and (
                    writing or not os.path.isdir(path)
                ):
                    pending[thread] = (
                        "open" if writing else "read",
                        path,
                        function_calls.current_function(thread),
                    )
            elif name in (
                "write",
                "pwrite64",
                "writev",
                "pwritev",
                "pwritev2",
                "ftruncate",
            ):
                path = link(f"/proc/{thread}/fd/{arguments[0]}")
                if name == "write" and function_calls.on_write(
                    thread, path, arguments[1], arguments[2]
                ):
                    pass  # 実験のファイルではない（言語の処理系が、関数の場所を書いた）
                elif matches(path, watched):
                    record(
                        "truncate" if name == "ftruncate" else "write",
                        path,
                        thread,
                        function_calls.current_function(thread),
                    )
            elif name in ("rename", "renameat", "renameat2"):
                pairs = (
                    [(None, arguments[0]), (None, arguments[1])]
                    if name == "rename"
                    else [(arguments[0], arguments[1]), (arguments[2], arguments[3])]
                )
                for path in [
                    path_from(thread, directory, address)
                    for directory, address in pairs
                ]:
                    if matches(path, watched):
                        record(
                            "rename",
                            path,
                            thread,
                            function_calls.current_function(thread),
                        )
            elif name in ("unlink", "unlinkat", "truncate"):
                path = path_from(
                    thread,
                    *(
                        (arguments[0], arguments[1])
                        if name == "unlinkat"
                        else (None, arguments[0])
                    ),
                )
                if matches(path, watched):
                    record(
                        "truncate" if name == "truncate" else "unlink",
                        path,
                        thread,
                        function_calls.current_function(thread),
                    )
            elif name in ("read", "pread64", "readv", "preadv", "preadv2"):
                key = (process_of(thread), arguments[0])
                if key in reading:
                    in_read[thread] = key
            elif name == "close":
                key = (process_of(thread), arguments[0])
                if key in reading:
                    # 閉じる前（記述子が、まだ有効な間）に、ファイルの大きさを測る
                    finish_read(
                        key, os.stat(f"/proc/{thread}/fd/{arguments[0]}").st_size
                    )
            elif name in ("connect", "sendto"):
                # sendto は、相手の住所を付けて送るときだけ（付けないときは、connect で決めた相手に送る）
                address, length = (
                    (arguments[1], arguments[2])
                    if name == "connect"
                    else (arguments[4], arguments[5])
                )
                peer = socket_address(thread, address, length) if address else None
                if peer is not None:
                    record(
                        "connect",
                        None,
                        thread,
                        function_calls.current_function(thread),
                        address=peer[0],
                        port=peer[1],
                    )
            elif kind == "exit" and thread in in_read:
                key = in_read.pop(thread)
                if value > 0 and key in reading:
                    reading[key]["bytes"] += value
            elif kind == "exit" and thread in opening:
                library, folder = opening.pop(thread)
                if value >= 0 and library and not os.path.isdir(library):
                    libraries.add(library)
                if value >= 0 and folder:
                    package_folders.add(folder)
            # 開けたファイルが、見るファイルでもあるときがあるので、上とは別に見る
            if kind == "exit" and thread in pending:
                operation, path, writer = pending.pop(thread)
                if value >= 0 and operation == "read":
                    reading[(process_of(thread), value)] = {
                        "path": path,
                        "thread": thread,
                        "writer": writer,
                        "bytes": 0,
                    }
                elif value >= 0:
                    record(operation, path, thread, writer)
        elif (
            stop == signal.SIGTRAP
            and not status >> 16
            and (held := function_calls.on_breakpoint(thread)) is not None
        ):
            deliver = held
        elif stop == signal.SIGTRAP and status >> 16:
            # スレッドや子プロセスを作った、プログラムを入れ替えた、終わろうとしている、という知らせ
            if status >> 16 == PTRACE_EVENT_EXEC:
                programs.add(link(f"/proc/{thread}/exe"))
                function_calls.on_exec(thread)
            elif status >> 16 in (
                PTRACE_EVENT_FORK,
                PTRACE_EVENT_VFORK,
                PTRACE_EVENT_CLONE,
            ):
                # 作った側が止まっている間に数えるので、作った直後の親の呼び出しも、起動より後になる
                created = ctypes.c_ulong()
                libc.ptrace(PTRACE_GETEVENTMSG, thread, None, ctypes.byref(created))
                if process_of(created.value) == created.value:
                    observed[created.value] = {
                        "process": created.value,
                        "parent": process_of(thread),
                        "started": len(function_calls.calls),
                        "ended": None,
                    }
            elif status >> 16 == PTRACE_EVENT_EXIT and process_of(thread) == thread:
                # 最大のメモリは、プロセスごとに、メモリをまだ持っている、終わる直前に読み、プロセスの木で最大のもの（実行中の測定も、木の中で最大の
                # プロセスの値）。終わった後の ru_maxrss は、CPU ごとにためた数え（64 KiB のページで、CPU 1 つあたり最大 18 MiB ほど）を
                # 足さない値で、CPU の多い計算機では小さく出る（0 にもなる）
                found = re.search(
                    r"^VmHWM:\s+(\d+)", Path(f"/proc/{thread}/status").read_text(), re.M
                )
                high_water = max(high_water, int(found.group(1)) if found else 0)
        elif stop == signal.SIGSTOP and thread not in seen:
            pass  # 新しいスレッドや子プロセスの、最初の停止
        else:
            deliver = stop
        seen.add(thread)
        stops.resume(thread, deliver)
    # 閉じずに終わったファイル（プロセスの終了で閉じたもの）は、終わった時点の大きさで記録する
    for key in list(reading):
        finish_read(
            key,
            os.stat(reading[key]["path"]).st_size
            if os.path.exists(reading[key]["path"])
            else 0,
        )
    # 終わる前に観測を終えたプロセスは、観測を終えた時点を終了とする
    processes_seen = [
        entry
        | {
            "ended": len(function_calls.calls)
            if entry["ended"] is None
            else entry["ended"]
        }
        for entry in observed.values()
    ]
    return (
        result
        | {
            "events": events,
            "processes": processes_seen,
            "libraries": sorted(libraries),
            "packageFolders": sorted(package_folders),
            "programs": sorted(programs),
        }
        | function_calls.finish()
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--process-id-file", type=Path, required=True)
    parser.add_argument(
        "--environment-file",
        type=Path,
        help="実験のプロセスに渡す環境変数（JSON）。無ければ、見張り役と同じ",
    )
    parser.add_argument("--watch", action="append", required=True)
    parser.add_argument("--watch-read", action="append", default=[])
    parser.add_argument("--code", action="append", required=True)
    parser.add_argument("--function", action="append", default=[])
    parser.add_argument(
        "--language", action="append", choices=sorted(FUNCTION_CALLS), required=True
    )
    parser.add_argument("command", nargs="+")
    arguments = parser.parse_args()
    environment = (
        json.loads(arguments.environment_file.read_text())
        if arguments.environment_file
        else dict(os.environ)
    )
    traced = trace(
        arguments.command,
        environment,
        {os.path.realpath(path) for path in arguments.watch},
        [os.path.realpath(path) + os.sep for path in arguments.code],
        arguments.process_id_file,
        arguments.language,
        set(arguments.function),
        {os.path.realpath(path) for path in arguments.watch_read},
    )
    arguments.output.write_text(
        json.dumps(traced, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    sys.exit(traced["exitStatus"])
