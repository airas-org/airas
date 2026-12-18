"""OS の観測。実験のプロセスを、子として起動し、決めたファイルへの書き込みと読み込み、外への接続を、外から見る。

見張り役（このプログラム）は、OS の機能（ptrace）で、相手が OS に頼みごと（ファイルを開く、書く、名前を変える、消す、接続する）をするたびに、相手を止める。
決めたファイルへの操作なら、その操作をした関数（実行中の、一番内側の実験コードの呼び出し）を、一緒に記録する。見たものは、見張り役が書く。
見るファイルは、ファイルでも、フォルダ（その下のすべてのファイル）でもよい。--watch は書き込み、--watch-read は読み込みを見る。
読み込みは、開いてから閉じるまでに読んだバイト数と、閉じる時点のファイルの大きさを、開いた関数と一緒に記録する（中身をすべて読んだかが分かる）。
接続（connect と、相手を付けた sendto）は、IPv4 と IPv6 のものを、すべて記録する（中継を通さない通信を見つけるため）。
実験コードの関数の呼び出しは、関数ごとに、引数と、戻り値（例外で抜けたか）を記録する（Python 3.12 以降。仕組みは、下の「関数の呼び出し」）。
相手のプログラムには、何も入れない。スレッドと、子プロセスも追う。x86_64 と aarch64 で動く。

使い方: python -m airas.verification.observation_and_record.observers.os_trace --output <記録> --process-id-file <ファイル>
          [--environment-file <実験に渡す環境変数>] --watch <見るファイル> ... [--watch-read <見るファイル> ...]
          --code <実験コードの置き場> ... -- <実験のコマンド>
"""

import argparse
import ctypes
import hashlib
import json
import math
import os
import re
import shutil
import signal
import socket
import struct
import subprocess
import sys
from pathlib import Path
from typing import cast

libc = ctypes.CDLL(None, use_errno=True)
libc.ptrace.argtypes = [ctypes.c_long, ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p]
libc.ptrace.restype = ctypes.c_long
libc.prctl.argtypes = [ctypes.c_int] + [ctypes.c_ulong] * 4

PTRACE_TRACEME, PTRACE_SYSCALL, PTRACE_SETOPTIONS, PTRACE_GET_SYSCALL_INFO = (
    0,
    24,
    0x4200,
    0x420E,
)
(
    PTRACE_SINGLESTEP,
    PTRACE_GETREGS,
    PTRACE_SETREGS,
    PTRACE_GETREGSET,
    PTRACE_SETREGSET,
) = 9, 12, 13, 0x4204, 0x4205
(
    PTRACE_EVENT_FORK,
    PTRACE_EVENT_VFORK,
    PTRACE_EVENT_CLONE,
    PTRACE_EVENT_EXEC,
    PTRACE_EVENT_EXIT,
) = 1, 2, 3, 4, 6
PTRACE_GETEVENTMSG = 0x4201
# 頼みごとの停止を見分ける印、スレッドと子プロセスを追う、終わる直前に止める、見張り役が終わったら相手も終わらせる
OPTIONS = 0x1 | 0x2 | 0x4 | 0x8 | 0x10 | 0x40 | 0x100000
WAIT_ALL = 0x40000000
PR_SET_PTRACER, ANY_PROCESS = 0x59616D61, (1 << 64) - 1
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
}[os.uname().machine]
NAMES = {number: name for name, number in NUMBERS.items()}

# 関数の呼び出し。PYTHONPERFSUPPORT=1 で起動した Python（3.12 以降）は、関数ごとに、小さな入口のコード（トランポリン）を作り、
# その場所を /tmp/perf-<プロセス>.map に書いてから、呼ぶ。見張り役は、その書き込みを見て、実験コードの関数のトランポリンの、
# 入口の命令と、関数から戻った直後の命令に、止まる印を置く。トランポリンの中身は、CPU の種類と、Python の版で決まっている（CPython の Python/asm_trampoline.S）。
# 印で止まったら、印の下の命令を、見張り役が代わりに行って進める（印は外さないので、ほかのスレッドが同時に通っても、止まる）。
MACHINE = os.uname().machine
BREAKPOINT = {"x86_64": b"\xcc", "aarch64": bytes.fromhex("000020d4")}[
    MACHINE
]  # int3、brk #0
# (中身, 戻った直後の命令の位置, 形の名前)
TRAMPOLINES = {
    "x86_64": [
        # sub $8,%rsp; call *%rcx; add $8,%rsp; ret（3.12、3.13.3 など）
        (bytes.fromhex("4883ec08ffd14883c408c3"), 6, "sub"),
        # push %rbp; mov %rsp,%rbp; call *%rcx; pop %rbp; ret（3.13.18、3.14 など）
        (bytes.fromhex("554889e5ffd15dc3"), 6, "push"),
    ],
    # stp x29,x30,[sp,#-16]!; mov x29,sp; blr x3; ldp x29,x30,[sp],#16; ret
    "aarch64": [(bytes.fromhex("fd7bbfa9fd03009160003fd6fd7bc1a8c0035fd6"), 12, "stp")],
}[MACHINE]
PERF_MAP = re.compile(r"^/tmp/perf-\d+\.map$")
SPY = Path(sys.executable).parent / "py-spy"
STEP_LIMIT = 2000  # 関数の枠が、いまの枠になるまでに進める命令の数の上限（3.12 と 3.13 では、30 ほど）
VALUE_LIMIT = 100_000  # 1 つの値の中で読む、並びの要素の数の上限

# 型（PyTypeObject）の中の位置（3.12 と 3.13）: tp_name、tp_flags、tp_base、tp_dictoffset
TYPE_NAME, TYPE_FLAGS, TYPE_BASE, TYPE_DICT_OFFSET = 24, 168, 256, 288
# Py_TPFLAGS_MANAGED_DICT と、その辞書の場所（値の前）
MANAGED_DICT, MANAGED_DICT_OFFSET = 1 << 4, -24
TENSOR_BASE = "torch._C.TensorBase"
# torch のテンソル（C++ の TensorImpl）の中の位置は、torch の版で変わるので、相手と同じ Python と torch で割り出す。
# 形・間隔・始まりの位置・要素の数がどれも違う値になるテンソルを作り、TensorImpl と StorageImpl の中から、その値の場所を探す
TORCH_LAYOUT = """
import ctypes, json, sys
sys.path.insert(0, sys.argv[1])
import torch
def words(address, count): return list((ctypes.c_uint64 * count).from_address(address))
def where(values, found): return next(8 * i for i in range(len(values) - len(found) + 1) if values[i:i + len(found)] == found)
t = torch.arange(5 * 6 * 7, dtype=torch.float64).reshape(5, 6, 7)[2:]
impl, storage = t._cdata, t.untyped_storage()._cdata
inside = words(impl, 64)
layout = {"impl": where(words(id(t), 8), [impl]), "storage": where(inside, [storage]),
          "data": where(words(storage, 16), [t.untyped_storage().data_ptr()]), "sizes": where(inside, [3, 6, 7]),
          "strides": where(inside, [42, 7, 1]), "offset": where(inside, [84])}
assert words(impl + layout["sizes"] - 8, 1) == [3]
types = [getattr(torch, name) for name in ("uint8", "int8", "int16", "int32", "int64", "float16", "float32", "float64", "bool", "bfloat16")]
# 最初の 8 つの型の番号（ScalarType）は 0〜7。その番号が 2 バイトで並ぶ場所が、型の場所
places = None
for number, dtype in enumerate(types[:8]):
    raw = ctypes.string_at(torch.zeros(1, dtype=dtype)._cdata, 512)
    found = {i for i in range(0, 510, 2) if int.from_bytes(raw[i:i + 2], "little") == number}
    places = found if places is None else places & found
layout["dtype"] = min(places)
layout["types"] = {}
for dtype in types:
    x = torch.zeros(1, dtype=dtype)
    layout["types"][str(int.from_bytes(ctypes.string_at(x._cdata + layout["dtype"], 2), "little"))] = [str(dtype).removeprefix("torch."), x.element_size()]
print(json.dumps(layout))
"""
# 3.12 と 3.13 の、関数の枠（_PyInterpreterFrame）と関数のコード（PyCodeObject）の中の位置。枠の先頭はコード、引数の値の場所は 72 バイト目から並ぶ。
# コードの 48 バイト目から co_flags、co_argcount、co_posonlyargcount、co_kwonlyargcount（4 バイトずつ）、96 バイト目が co_localsplusnames、128 バイト目が co_qualname
FRAME_ARGUMENTS, CODE_COUNTS, CODE_NAMES, CODE_QUALIFIED_NAME = 72, 48, 96, 128
VARIABLE_ARGUMENTS, VARIABLE_KEYWORDS = (
    0x04,
    0x08,
)  # co_flags の、*args と **kwargs の印


class X86Registers(ctypes.Structure):
    _fields_ = [
        (name, ctypes.c_ulonglong)
        for name in "r15 r14 r13 r12 rbp rbx r11 r10 r9 r8 rax rcx rdx rsi rdi orig_rax rip cs eflags rsp ss fs_base gs_base ds es fs gs".split()
    ]


class Arm64Registers(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_ulonglong * 31),
        ("sp", ctypes.c_ulonglong),
        ("pc", ctypes.c_ulonglong),
        ("pstate", ctypes.c_ulonglong),
    ]


class IoVector(ctypes.Structure):
    _fields_ = [("base", ctypes.c_void_p), ("length", ctypes.c_size_t)]


def get_registers(thread: int):
    if MACHINE == "x86_64":
        registers = X86Registers()
        libc.ptrace(PTRACE_GETREGS, thread, None, ctypes.byref(registers))
        return registers
    registers = Arm64Registers()
    vector = IoVector(
        ctypes.cast(ctypes.byref(registers), ctypes.c_void_p), ctypes.sizeof(registers)
    )
    libc.ptrace(
        PTRACE_GETREGSET, thread, ctypes.c_void_p(1), ctypes.byref(vector)
    )  # 1 は、ふつうのレジスタの組
    return registers


def set_registers(thread: int, registers) -> None:
    if MACHINE == "x86_64":
        libc.ptrace(PTRACE_SETREGS, thread, None, ctypes.byref(registers))
        return
    vector = IoVector(
        ctypes.cast(ctypes.byref(registers), ctypes.c_void_p), ctypes.sizeof(registers)
    )
    libc.ptrace(PTRACE_SETREGSET, thread, ctypes.c_void_p(1), ctypes.byref(vector))


def breakpoint_place(registers) -> int:
    """止まった印の場所。x86_64 は、int3 の次を指して止まり、aarch64 は、brk を指して止まる。"""
    return registers.rip - 1 if MACHINE == "x86_64" else registers.pc


def trampoline_arguments(registers) -> tuple[int, int]:
    """トランポリンに渡された、スレッドの状態と、関数の枠の場所。"""
    return (
        (registers.rdi, registers.rsi)
        if MACHINE == "x86_64"
        else (registers.x[0], registers.x[1])
    )


def returned_address(registers) -> int:
    """関数が返した値の場所。例外で抜けたときは、0。"""
    return registers.rax if MACHINE == "x86_64" else registers.x[0]


def step_over_entry(thread: int, registers, place: int, shape: str) -> None:
    """入口の命令（sub $8,%rsp、push %rbp、stp x29,x30,[sp,#-16]!）を、代わりに行う。"""
    if shape == "sub":
        registers.rsp -= 8
        registers.rip = place + 4
    elif shape == "push":
        registers.rsp -= 8
        write_bytes(thread, registers.rsp, struct.pack("Q", registers.rbp))
        registers.rip = place + 1
    else:
        registers.sp -= 16
        write_bytes(
            thread, registers.sp, struct.pack("2Q", registers.x[29], registers.x[30])
        )
        registers.pc = place + 4
    set_registers(thread, registers)


def step_over_return(thread: int, registers, place: int, shape: str) -> None:
    """戻った直後の命令（add $8,%rsp、pop %rbp、ldp x29,x30,[sp],#16）を、代わりに行う。"""
    if shape == "sub":
        registers.rsp += 8
        registers.rip = place + 4
    elif shape == "push":
        registers.rbp = read_word(thread, registers.rsp)
        registers.rsp += 8
        registers.rip = place + 1
    else:
        registers.x[29], registers.x[30] = struct.unpack(
            "2Q", read_bytes(thread, registers.sp, 16)
        )
        registers.sp += 16
        registers.pc = place + 4
    set_registers(thread, registers)


def syscall_stop(thread: int):
    """止まっている相手が、頼みごとに入る所なら ("entry", 番号, 引数)、出る所なら ("exit", 結果)。CPU の種類に依らない読み方。"""
    buffer = ctypes.create_string_buffer(88)
    libc.ptrace(PTRACE_GET_SYSCALL_INFO, thread, ctypes.c_void_p(88), buffer)
    if buffer.raw[0] == 1:
        number, *arguments = struct.unpack_from("7Q", buffer.raw, 24)
        return "entry", number, arguments
    if buffer.raw[0] == 2:
        return "exit", struct.unpack_from("q", buffer.raw, 24)[0], None
    return "other", None, None


def read_bytes(thread: int, address: int, size: int) -> bytes:
    with open(f"/proc/{thread}/mem", "rb") as memory:
        memory.seek(address)
        return memory.read(size)


def write_bytes(thread: int, address: int, data: bytes) -> None:
    with open(f"/proc/{thread}/mem", "r+b", buffering=0) as memory:
        memory.seek(address)
        memory.write(data)


def read_word(thread: int, address: int) -> int:
    return struct.unpack("Q", read_bytes(thread, address, 8))[0]


def read_string(thread: int, address: int) -> str:
    # ページの境目を越えて読むと、次のページが無いときに失敗するので、ページごとに読む
    data = b""
    while b"\0" not in data and len(data) < 4096:
        data += read_bytes(
            thread, address + len(data), 4096 - (address + len(data)) % 4096
        )
    return data.split(b"\0")[0].decode(errors="replace")


def places_holding(thread: int, thread_state: int, value: int) -> set[tuple[int, ...]]:
    """スレッドの状態の中で、値を持つ欄（(位置,)）と、スレッドの状態の欄が指す先で、値を持つ欄（(位置, 指す先の位置)）。"""
    packed, found = struct.pack("Q", value), set()
    block = read_bytes(thread, thread_state, 1024)
    for offset in range(0, len(block) - 7, 8):
        word = block[offset : offset + 8]
        if word == packed:
            found.add((offset,))
        pointer = struct.unpack("Q", word)[0]
        if 4096 < pointer < 1 << 48:
            try:
                inner = read_bytes(thread, pointer, 64)
            except OSError:
                continue
            found |= {
                (offset, place)
                for place in range(0, len(inner) - 7, 8)
                if inner[place : place + 8] == packed
            }
    return found


def holds(thread: int, thread_state: int, place: tuple[int, ...], value: int) -> bool:
    address = thread_state + place[0]
    if len(place) == 2:
        address = read_word(thread, address) + place[1]
    return read_word(thread, address) == value


def step_until_current(
    thread: int,
    thread_state: int,
    frame: int,
    learned: dict,
    process: int,
    postponed: dict,
) -> bool:
    """関数の枠が、そのスレッドの、いまの枠になるまで、1 命令ずつ進める。なれば True。

    いまの枠を指す欄は、3.13 は、スレッドの状態の欄、3.12 は、スレッドの状態が指す先の欄（cframe）。どちらかを、プロセスごとに、
    最初の呼び出しで、「止まった時には枠を指さず、進めると、枠を指すようになった欄」として見つけ、覚える。"""
    before = None if process in learned else places_holding(thread, thread_state, frame)
    for _ in range(STEP_LIMIT):
        libc.ptrace(PTRACE_SINGLESTEP, thread, None, None)
        _, status = os.waitpid(thread, WAIT_ALL)
        if os.WIFEXITED(status) or os.WIFSIGNALED(status):
            return False
        if os.WSTOPSIG(status) != signal.SIGTRAP:
            postponed[thread] = os.WSTOPSIG(status)  # 進め終わってから、渡す
        if process in learned:
            if holds(thread, thread_state, learned[process], frame):
                return True
        elif before is not None and (
            now := places_holding(thread, thread_state, frame) - before
        ):
            learned[process] = min(now)
            return True
    return False


def spy_top_frame(
    thread: int, process: int
) -> tuple[str, list[tuple[str, int]]] | None:
    """スレッドの、いまの枠の関数の名前と、引数（名前と、値の場所）。py-spy で読む。"""
    dumped = subprocess.run(
        [
            str(SPY) if SPY.exists() else cast(str, shutil.which("py-spy")),
            "dump",
            "--pid",
            str(process),
            "--nonblocking",
            "--locals",
            "--json",
        ],
        capture_output=True,
        text=True,
    ).stdout
    for entry in json.loads(dumped or "[]"):
        if entry.get("os_thread_id") == thread and entry["frames"]:
            top = entry["frames"][0]
            return top["name"], [
                (local["name"], local["addr"])
                for local in top.get("locals") or []
                if local.get("arg")
            ]
    return None


def argument_names(thread: int, code: int, qualified_name: str) -> list[str] | None:
    """関数のコード（3.12 と 3.13）の、引数の名前（*args と **kwargs を含む、並びの順）。コードの関数の名前が qualified_name でなければ None。"""
    try:
        if (
            python_object(thread, read_word(thread, code + CODE_QUALIFIED_NAME), True)
            or {}
        ).get("value") != qualified_name:
            return None
        flags, count, _, keyword_only = struct.unpack(
            "4i", read_bytes(thread, code + CODE_COUNTS, 16)
        )
        count += (
            keyword_only
            + bool(flags & VARIABLE_ARGUMENTS)
            + bool(flags & VARIABLE_KEYWORDS)
        )
        names = [
            item.get("value")
            for item in cast(
                dict,
                python_object(thread, read_word(thread, code + CODE_NAMES), True),
            )["items"][:count]
        ]
        return (
            names
            if len(names) == count and all(isinstance(name, str) for name in names)
            else None
        )
    except (OSError, struct.error, KeyError, TypeError):
        return None


def python_minor(thread: int) -> int | None:
    """相手の Python の版（3.<minor>）。読み込んだ Python の本体のファイルの名前から取る。free-threaded の版は None。"""
    found = re.search(r"python3\.(\d+)(t?)\b", Path(f"/proc/{thread}/maps").read_text())
    return int(found[1]) if found and not found[2] else None


def python_object(
    thread: int, address: int, contents: bool, budget: list[int] | None = None
) -> dict | None:
    """相手のメモリの、Python の値。型の名前と、場所（同じ値が、どこに渡ったかを、場所で追える）。

    contents（CPython 3.12 と 3.13）なら、中身も読む。None、真偽、整数、小数、文字列は、値。バイト列は、長さと SHA-256。
    並び（list、tuple）は、要素ごとに同じ形（要素の数の上限は VALUE_LIMIT）。numpy の配列は、形と、C の並びで隙間なく並ぶなら、値のバイト列の SHA-256 と、
    行（先頭の次元）ごとのバイト列の SHA-256（行の数の上限は VALUE_LIMIT）。torch のテンソル（CPU）も、numpy の配列と同じ取り方。
    torch のモデル（nn.Module）は、層、学習モードか、重みの SHA-256（read_module）。
    ほかの型（辞書など）は、型の名前と場所だけ。"""
    if address == 0:
        return None
    try:
        return read_object(
            thread, address, contents, [VALUE_LIMIT] if budget is None else budget
        )
    except (OSError, struct.error, ValueError):
        return {
            "address": address,
            "readable": False,
        }  # 場所が読めない（並び方の違う版など）


def read_object(thread: int, address: int, contents: bool, budget: list[int]) -> dict:
    kind = read_word(thread, address + 8)  # ob_type
    name = read_string(thread, read_word(thread, kind + TYPE_NAME))
    value = {"type": name, "address": address}
    if not contents:
        return value
    if name == "NoneType":
        value["value"] = None
    elif name in ("int", "bool"):
        tag = read_word(
            thread, address + 16
        )  # 下の 2 ビットが符号（0 は正、1 は 0、2 は負）、3 ビット目から上が桁の数
        count = tag >> 3
        digits = (
            struct.unpack(f"{count}I", read_bytes(thread, address + 24, 4 * count))
            if count
            else ()
        )
        number = sum(digit << (30 * index) for index, digit in enumerate(digits))
        value["value"] = (
            bool(number) if name == "bool" else -number if tag & 3 == 2 else number
        )
    elif name == "float":
        value["value"] = struct.unpack("d", read_bytes(thread, address + 16, 8))[0]
    elif name == "str":
        length, state = (
            read_word(thread, address + 16),
            struct.unpack("I", read_bytes(thread, address + 32, 4))[0],
        )
        kind, compact, ascii_only = (state >> 2) & 7, (state >> 5) & 1, (state >> 6) & 1
        if compact and kind in (1, 2, 4):
            data = read_bytes(
                thread, address + (40 if ascii_only else 56), length * kind
            )
            value["value"] = data.decode(
                {1: "latin-1", 2: "utf-16-le", 4: "utf-32-le"}[kind]
            )
    elif name == "bytes":
        data = read_bytes(thread, address + 32, read_word(thread, address + 16))
        value |= {"length": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    elif name in ("list", "tuple"):
        size = read_word(thread, address + 16)
        value["length"] = size
        if size <= budget[0]:
            budget[0] -= size
            items = read_word(thread, address + 24) if name == "list" else address + 24
            pointers = (
                struct.unpack(f"{size}Q", read_bytes(thread, items, 8 * size))
                if size
                else ()
            )
            value["items"] = [
                python_object(thread, pointer, contents, budget) for pointer in pointers
            ]
    elif name == "numpy.ndarray":
        data, dimensions = (
            read_word(thread, address + 16),
            struct.unpack("i", read_bytes(thread, address + 24, 4))[0],
        )
        shape = (
            struct.unpack(
                f"{dimensions}q",
                read_bytes(thread, read_word(thread, address + 32), 8 * dimensions),
            )
            if dimensions
            else ()
        )
        strides = (
            struct.unpack(
                f"{dimensions}q",
                read_bytes(thread, read_word(thread, address + 40), 8 * dimensions),
            )
            if dimensions
            else ()
        )
        flags = struct.unpack("i", read_bytes(thread, address + 64, 4))[0]
        value["shape"] = list(shape)
        # C の並びで隙間なく並ぶなら、長さが 2 以上の最後の次元の間隔が、1 つの値のバイト数（長さ 1 の次元の間隔は、何でもよいため）
        spans = [
            stride for length, stride in zip(shape, strides, strict=False) if length > 1
        ]
        if flags & 1 and spans and spans[-1] > 0:
            add_bytes(
                value,
                read_bytes(thread, data, spans[-1] * math.prod(shape)),
                list(shape),
                budget,
            )
    elif TENSOR_BASE in (chain := type_chain(thread, kind)):
        read_tensor(thread, address, value, budget)
    elif "Module" in chain:
        read_module(thread, address, value)
    return value


def add_bytes(value: dict, raw: bytes, shape: list[int], budget: list[int]) -> None:
    """配列の値のバイト列の SHA-256 と、行（先頭の次元）ごとのバイト列の SHA-256（行の数の上限は、残りの budget）。"""
    value["sha256"] = hashlib.sha256(raw).hexdigest()
    if shape and shape[0] <= budget[0]:
        budget[0] -= shape[0]
        size = len(raw) // shape[0] if shape[0] else 0
        value["rows"] = [
            hashlib.sha256(raw[index * size : (index + 1) * size]).hexdigest()
            for index in range(shape[0])
        ]


def type_chain(thread: int, kind: int) -> list[str]:
    """型と、その基底の型（tp_base をたどる）の名前。"""
    names: list[str] = []
    while kind and len(names) < 64:
        names.append(read_string(thread, read_word(thread, kind + TYPE_NAME)))
        kind = read_word(thread, kind + TYPE_BASE)
    return names


MINORS: dict[int, int | None] = {}


def read_dict(thread: int, address: int) -> dict[str, int]:
    """辞書（3.12 と 3.13）の、文字列の鍵 → 値の場所。並びは、鍵の表の順（分割された表では、型の初めのインスタンスで鍵を足した順）。"""
    if thread not in MINORS:
        MINORS[thread] = python_minor(thread)
    # ma_keys、ma_values
    keys, values = read_word(thread, address + 32), read_word(thread, address + 40)
    header = read_bytes(thread, keys, 32)
    index_bytes, general = 1 << header[9], header[10] == 0
    count = struct.unpack_from("q", header, 24)[0]
    size = 24 if general else 16  # 鍵の表の 1 項目（hash、key、value か、key、value）
    entries = read_bytes(thread, keys + 32 + index_bytes, size * count)
    slots: tuple[int, ...] = ()
    if values:
        # 3.13 は、値の並びの前に 8 バイト（capacity など）がある
        start, capacity = (
            (8, read_bytes(thread, values, 1)[0])
            if MINORS[thread] == 13
            else (0, count)
        )
        slots = struct.unpack(
            f"{min(count, capacity)}Q",
            read_bytes(thread, values + start, 8 * min(count, capacity)),
        )
    result = {}
    for index in range(count):
        key = struct.unpack_from("Q", entries, index * size + (8 if general else 0))[0]
        item = (
            (slots[index] if index < len(slots) else 0)
            if values
            else struct.unpack_from("Q", entries, index * size + size - 8)[0]
        )
        name = python_object(thread, key, True) if key and item else None
        if name and name.get("type") == "str" and "value" in name:
            result[name["value"]] = item
    return result


def attributes(thread: int, address: int) -> dict[str, int]:
    """インスタンスの属性の辞書（鍵 → 値の場所）。辞書がまだ作られていない（値だけ持つ）インスタンスは、空。"""
    kind = read_word(thread, address + 8)
    if read_word(thread, kind + TYPE_FLAGS) & MANAGED_DICT:
        dictionary = read_word(thread, address + MANAGED_DICT_OFFSET)
    else:
        offset = struct.unpack("q", read_bytes(thread, kind + TYPE_DICT_OFFSET, 8))[0]
        dictionary = read_word(thread, address + offset) if offset > 0 else 0
    return read_dict(thread, dictionary) if dictionary and not dictionary & 1 else {}


LAYOUTS: dict[tuple[str, str], dict | None] = {}
TORCH_PLACES: dict[int, tuple[str, str] | None] = {}


def torch_layout(thread: int) -> dict | None:
    """相手の torch のテンソルの中の位置。相手の Python で、相手が読み込んだ torch を import して割り出す（torch ごとに 1 回）。"""
    if thread not in TORCH_PLACES:
        found = re.search(
            r"(/\S+)/torch/lib/libtorch_python\.so",
            Path(f"/proc/{thread}/maps").read_text(),
        )
        TORCH_PLACES[thread] = (
            (os.readlink(f"/proc/{thread}/exe"), found[1]) if found else None
        )
    place = TORCH_PLACES[thread]
    if place is None:
        return None
    if place not in LAYOUTS:
        done = subprocess.run(
            [place[0], "-I", "-c", TORCH_LAYOUT, place[1]],
            capture_output=True,
            text=True,
            timeout=600,
        )
        LAYOUTS[place] = json.loads(done.stdout) if done.returncode == 0 else None
    return LAYOUTS[place]


def read_tensor(thread: int, address: int, value: dict, budget: list[int]) -> None:
    """torch のテンソル（CPU）の、形、型、C の並びで隙間なく並ぶなら、値のバイト列の SHA-256 と行ごとの SHA-256（numpy の配列と同じ取り方）。"""
    layout = torch_layout(thread)
    if layout is None:
        return
    impl = read_word(thread, address + layout["impl"])
    rank = read_word(thread, impl + layout["sizes"] - 8)
    if rank > 5:  # 6 次元以上は、形を別の場所に置く
        return
    shape = list(
        struct.unpack(f"{rank}q", read_bytes(thread, impl + layout["sizes"], 8 * rank))
    )
    strides = list(
        struct.unpack(
            f"{rank}q", read_bytes(thread, impl + layout["strides"], 8 * rank)
        )
    )
    dtype = layout["types"].get(
        str(struct.unpack("H", read_bytes(thread, impl + layout["dtype"], 2))[0])
    )
    if dtype is None:
        return
    value["shape"], value["dtype"] = shape, dtype[0]
    expected = [math.prod(shape[index + 1 :]) for index in range(rank)]
    if any(
        length > 1 and stride != step
        for length, stride, step in zip(shape, strides, expected, strict=True)
    ):
        return
    data = read_word(
        thread, read_word(thread, impl + layout["storage"]) + layout["data"]
    )
    offset = read_word(thread, impl + layout["offset"])
    add_bytes(
        value,
        read_bytes(thread, data + offset * dtype[1], dtype[1] * math.prod(shape)),
        shape,
        budget,
    )


def read_module(thread: int, address: int, value: dict) -> None:
    """torch のモデル（nn.Module）の、層（子の無い部品ごとの、型の名前と、整数の属性の値）、学習モードか、
    重み（パラメータとバッファ）の、名前・形・型・SHA-256 の並びの SHA-256。"""
    top = attributes(thread, address)
    if not {"_parameters", "_buffers", "_modules", "training"} <= top.keys():
        return
    weights: list[list] = []
    layers: list[dict] = []

    def walk(prefix: str, place: int, own: dict[str, int]) -> None:
        for kind in ("_parameters", "_buffers"):
            for name, item in read_dict(thread, own[kind]).items():
                tensor = python_object(thread, item, True, [0])
                if tensor and tensor.get("type") != "NoneType":
                    if "sha256" not in tensor:
                        raise ValueError(f"重み {prefix}{name} が読めない")
                    weights.append(
                        [
                            prefix + name,
                            tensor["shape"],
                            tensor["dtype"],
                            tensor["sha256"],
                        ]
                    )
        children = read_dict(thread, own["_modules"])
        if not children:
            sizes = [
                python_object(thread, item, True, [0]) or {}
                for name, item in own.items()
                if not name.startswith("_")
            ]
            layers.append(
                {
                    "kind": read_string(
                        thread,
                        read_word(thread, read_word(thread, place + 8) + TYPE_NAME),
                    ),
                    "size": [
                        size["value"]
                        for size in sizes
                        if size.get("type") == "int" and size.get("value", -1) >= 0
                    ],
                }
            )
        for name, child in children.items():
            walk(f"{prefix}{name}.", child, attributes(thread, child))

    walk("", address, top)
    value["layers"] = layers
    value["training"] = read_object(thread, top["training"], True, [0]).get("value")
    value["sha256"] = hashlib.sha256(
        json.dumps(weights, separators=(",", ":")).encode()
    ).hexdigest()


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


def link(path: str) -> str:
    try:
        return os.readlink(path)
    except OSError:
        return ""


def path_from(thread: int, directory: int | None, address: int) -> str:
    """頼みごとに渡されたパスを、絶対パスにする。directory は、起点のファイル記述子（None は、今の場所）。"""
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
    return os.path.realpath(path)


def python_stack(thread: int) -> list[dict]:
    """止まっているスレッドの、Python の呼び出しの並び（内側から）。読めなければ、空。"""
    process = re.search(
        r"^Tgid:\s+(\d+)", Path(f"/proc/{thread}/status").read_text(), re.M
    ).group(1)
    dumped = subprocess.run(
        [
            str(SPY) if SPY.exists() else cast(str, shutil.which("py-spy")),
            "dump",
            "--pid",
            process,
            "--nonblocking",
            "--full-filenames",
        ],
        capture_output=True,
        text=True,
    ).stdout
    stacks: dict[int, list[dict]] = {}
    current: list[dict] | None = None
    for line in dumped.splitlines():
        if header := re.match(r"^Thread (\d+)", line):
            current = stacks.setdefault(int(header[1]), [])
        elif current is not None and (
            frame := re.match(r"^    (\S+) \((.+):(\d+)\)$", line)
        ):
            current.append(
                {"function": frame[1], "file": frame[2], "line": int(frame[3])}
            )
    return stacks.get(thread) or (
        next(iter(stacks.values())) if len(stacks) == 1 else []
    )


def trace(
    command: list[str],
    environment: dict,
    watched: set[str],
    code_paths: list[str],
    process_id_file: Path,
    watched_reads: set[str] = frozenset(),
) -> dict:
    root = os.fork()
    if root == 0:
        libc.prctl(
            PR_SET_PTRACER, ANY_PROCESS, 0, 0, 0
        )  # メモリを読む道具（兄弟のプロセス）に、読むことを許す
        libc.ptrace(PTRACE_TRACEME, 0, None, None)
        os.execvpe(command[0], command, environment | {"PYTHONPERFSUPPORT": "1"})
    process_id_file.write_text(str(root))
    os.waitpid(root, 0)
    libc.ptrace(PTRACE_SETOPTIONS, root, None, ctypes.c_void_p(OPTIONS))
    libc.ptrace(PTRACE_SYSCALL, root, None, None)
    start = link(f"/proc/{root}/cwd")
    seen, pending, result, high_water = {root}, {}, {}, 0
    events: list[dict] = []
    watched, watched_reads = tuple(watched), tuple(watched_reads)
    # 読むために開いたファイル: (プロセス, ファイル記述子) → 場所、開いたスレッド、呼び出しの並び、読んだバイト数。読み込みの途中のスレッド → (プロセス, 記述子)
    reading: dict = {}
    in_read, processes = {}, {}
    # 関数の呼び出し。プロセス → 印の場所 → 関数（入口と、戻る所）。プロセス → 書きかけの行。プロセス → いまの枠を指す欄。スレッド → 呼び出し中の記録の番号
    entries: dict = {}
    returns: dict = {}
    map_rest: dict = {}
    learned: dict = {}
    open_calls: dict = {}
    postponed: dict = {}
    minors, calls, maps_seen = {}, [], set()
    unrecognized = set()
    # プロセス → 親、起動と終了の時点（それまでに始まった呼び出しの数）。スレッドは入れない
    observed = {root: {"process": root, "parent": None, "started": 0, "ended": None}}

    def process_of(thread: int) -> int:
        if thread not in processes:
            processes[thread] = int(
                re.search(
                    r"^Tgid:\s+(\d+)", Path(f"/proc/{thread}/status").read_text(), re.M
                ).group(1)
            )
        return processes[thread]

    def breakpoints_of(process: int) -> tuple[dict, dict]:
        # fork で作られたプロセスは、親のメモリ（置いた印も）を写して持つので、親の表を写す
        if process not in entries:
            parent = int(
                re.search(
                    r"^PPid:\s+(\d+)", Path(f"/proc/{process}/status").read_text(), re.M
                ).group(1)
            )
            entries[process], returns[process] = (
                dict(entries.get(parent, {})),
                dict(returns.get(parent, {})),
            )
        return entries[process], returns[process]

    def place_breakpoints(thread: int, data: bytes) -> None:
        """Python が書いた、トランポリンの一覧の行（<場所> <大きさ> py::<関数>:<ファイル>）を読み、実験コードの関数に、印を置く。"""
        process = process_of(thread)
        maps_seen.add(process)
        lines = (map_rest.pop(process, "") + data.decode(errors="replace")).split("\n")
        map_rest[process] = lines.pop()
        entry_table, return_table = breakpoints_of(process)
        for line in lines:
            found = re.match(r"^([0-9a-f]+) ([0-9a-f]+) py::([^:]+):(.+)$", line)
            if not found or found[3].split(".")[-1].startswith("<"):
                continue  # <module>、<lambda>、<genexpr> など
            file = os.path.realpath(os.path.join(link(f"/proc/{thread}/cwd"), found[4]))
            if not file.startswith(tuple(code_paths)):
                continue
            code, function = int(found[1], 16), f"{Path(file).stem}.{found[3]}"
            content = read_bytes(thread, code, int(found[2], 16))
            known = next(
                (
                    (content.find(pattern), return_offset, shape)
                    for pattern, return_offset, shape in TRAMPOLINES
                    if pattern in content
                ),
                None,
            )
            if known is None:
                unrecognized.add(
                    function
                )  # 中身の分からないトランポリン。印を置けないので、この関数の呼び出しは記録されない
                continue
            offset, return_offset, shape = known
            write_bytes(thread, code + offset, BREAKPOINT)
            write_bytes(thread, code + offset + return_offset, BREAKPOINT)
            entry_table[code + offset] = (function, file, found[3], shape)
            return_table[code + offset + return_offset] = (function, shape)

    def on_breakpoint(thread: int) -> bool:
        """置いた印で止まったなら、呼び出しを記録して、印の下の命令を代わりに行い、True。"""
        registers, process = get_registers(thread), process_of(thread)
        place = breakpoint_place(registers)
        entry_table, return_table = breakpoints_of(process)
        if place in entry_table:
            function, file, qualified_name, shape = entry_table[place]
            thread_state, frame = trampoline_arguments(registers)
            step_over_entry(thread, registers, place, shape)
            # eventsBefore と eventsAfter は、呼び出しの間に記録した操作（events の番号の範囲）。どの呼び出しが読み書きしたかを、これで引く
            # parent は、同じスレッドで実行中の、外側の呼び出し（calls の番号）
            call = {
                "function": function,
                "file": os.path.relpath(file, start),
                "process": process,
                "thread": thread,
                "arguments": None,
                "eventsBefore": len(events),
                "parent": (open_calls.get(thread) or [None])[-1],
            }
            if process not in minors:
                minors[process] = python_minor(thread)
            contents = minors[process] in (12, 13)
            if contents:
                # 枠の並び方を知っている版（3.12、3.13）は、引数の名前を関数のコードから、値の場所を関数の枠から、じかに読む（呼ぶ側が、呼ぶ前に並べてある）。
                # py-spy を使わないので、ほかのプロセスのメモリを読むことを制限した計算機（Yama）でも、子のプロセスの引数が読める
                names = argument_names(thread, read_word(thread, frame), qualified_name)
                if names is not None:
                    addresses = (
                        struct.unpack(
                            f"{len(names)}Q",
                            read_bytes(thread, frame + FRAME_ARGUMENTS, 8 * len(names)),
                        )
                        if names
                        else ()
                    )
                    call["arguments"] = {
                        name: python_object(thread, address, contents)
                        for name, address in zip(names, addresses, strict=False)
                    }
            elif step_until_current(
                thread, thread_state, frame, learned, process, postponed
            ):
                top = spy_top_frame(thread, process)
                # py-spy は、関数の名前を、クラスや外の関数の名前を付けて返す（版によっては、付けない）
                if top is not None and top[0] in (
                    qualified_name,
                    qualified_name.split(".")[-1],
                ):
                    call["arguments"] = {
                        name: python_object(thread, address, contents)
                        for name, address in top[1]
                    }
            calls.append(call)
            open_calls.setdefault(thread, []).append(len(calls) - 1)
            return True
        if place in return_table:
            function, shape = return_table[place]
            address = returned_address(registers)
            step_over_return(thread, registers, place, shape)
            stack = open_calls.get(thread, [])
            # fork の前に始まった呼び出し（子プロセスには、記録が無い）は、飛ばす
            if stack and calls[stack[-1]]["function"] == function:
                call = calls[stack.pop()]
                call["eventsAfter"] = len(events)
                if address == 0:
                    call["raised"] = True
                else:
                    call["returned"] = python_object(
                        thread, address, minors.get(process) in (12, 13)
                    )
                # 引数のモデルは、戻る時点でも読む（推論の前後で、重みとモードが変わったか）
                call["argumentsAfter"] = {
                    name: python_object(thread, value["address"], True)
                    for name, value in (call["arguments"] or {}).items()
                    if value and "layers" in value
                }
            return True
        return False

    def writer_of(thread: int) -> str | None:
        """書いた（開いた、読んだ、接続した）関数。実験コードの中の、一番内側の呼び出し。"""
        # 呼び出しを観測しているプロセス（3.12 以降）では、そのスレッドで実行中の呼び出しから決める（py-spy を使わない）
        if process_of(thread) in maps_seen:
            stack = open_calls.get(thread)
            return calls[stack[-1]]["function"] if stack else None
        own = [
            frame
            for frame in python_stack(thread)
            if os.path.realpath(os.path.join(start, frame["file"])).startswith(
                tuple(code_paths)
            )
        ]
        return f"{Path(own[0]['file']).stem}.{own[0]['function']}" if own else None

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
            thread, status = os.waitpid(-1, WAIT_ALL)
        except ChildProcessError:
            break
        if os.WIFEXITED(status) or os.WIFSIGNALED(status):
            if thread in observed:
                observed[thread]["ended"] = len(calls)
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
                if writing or watched_reads:
                    path = path_from(thread, directory, address)
                    # フォルダを開く（中のファイルの名前を読む）ことは、読み込みに数えない
                    if matches(path, watched if writing else watched_reads) and (
                        writing or not os.path.isdir(path)
                    ):
                        pending[thread] = (
                            "open" if writing else "read",
                            path,
                            writer_of(thread),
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
                if name == "write" and PERF_MAP.match(path):
                    place_breakpoints(
                        thread, read_bytes(thread, arguments[1], arguments[2])
                    )
                elif matches(path, watched):
                    record(
                        "truncate" if name == "ftruncate" else "write",
                        path,
                        thread,
                        writer_of(thread),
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
                        record("rename", path, thread, writer_of(thread))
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
                        writer_of(thread),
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
                        writer_of(thread),
                        address=peer[0],
                        port=peer[1],
                    )
            elif kind == "exit" and thread in in_read:
                key = in_read.pop(thread)
                if value > 0 and key in reading:
                    reading[key]["bytes"] += value
            elif kind == "exit" and thread in pending:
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
        elif stop == signal.SIGTRAP and not status >> 16 and on_breakpoint(thread):
            deliver = postponed.pop(thread, 0)
        elif stop == signal.SIGTRAP and status >> 16:
            # スレッドや子プロセスを作った、プログラムを入れ替えた、終わろうとしている、という知らせ。入れ替えたプロセスには、印は無い
            if status >> 16 == PTRACE_EVENT_EXEC:
                entries[process_of(thread)], returns[process_of(thread)] = {}, {}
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
                        "started": len(calls),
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
        libc.ptrace(PTRACE_SYSCALL, thread, None, ctypes.c_void_p(deliver))
    # 閉じずに終わったファイル（プロセスの終了で閉じたもの）は、終わった時点の大きさで記録する
    for key in list(reading):
        finish_read(
            key,
            os.stat(reading[key]["path"]).st_size
            if os.path.exists(reading[key]["path"])
            else 0,
        )
    # トランポリンの一覧は、Python が /tmp に残すので、消す
    for process in maps_seen:
        Path(f"/tmp/perf-{process}.map").unlink(missing_ok=True)
    # Python が一覧を書かなかった（3.11 以前など）なら、呼び出しは見ていないので、None
    # 終わる前に観測を終えたプロセスは、観測を終えた時点を終了とする
    processes_seen = [
        entry | {"ended": len(calls) if entry["ended"] is None else entry["ended"]}
        for entry in observed.values()
    ]
    return result | {
        "events": events,
        "calls": calls if maps_seen else None,
        "processes": processes_seen,
        "unrecognizedTrampolines": sorted(unrecognized),
    }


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
        {os.path.realpath(path) for path in arguments.watch_read},
    )
    arguments.output.write_text(
        json.dumps(traced, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    sys.exit(traced["exitStatus"])
