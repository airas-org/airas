"""実験コード（Python）の関数の呼び出しの観測。関数ごとに、引数と、戻り値（例外で抜けたか）を記録する（Python 3.12 以降）。

OS の観測（os_trace.py）が、実験のプロセスを止めるたびに、ここの PythonCalls を呼ぶ。相手のプログラムには、何も入れない。

PYTHONPERFSUPPORT=1 で起動した Python（3.12 以降）は、関数ごとに、小さな入口のコード（トランポリン）を作り、
その場所を /tmp/perf-<プロセス>.map に書いてから、呼ぶ。見張り役は、その書き込みを見て、実験コードの関数のトランポリンの、
入口の命令と、関数から戻った直後の命令に、止まる印を置く。トランポリンの中身は、CPU の種類と、Python の版で決まっている（CPython の Python/asm_trampoline.S）。
見るのは、実験コードに書いてある呼び出し: 実験コードの関数すべてと、実験コードから呼ばれた、ライブラリの Python の関数（3.12 と 3.13）。
C や C++ で書かれたライブラリの関数（torch の演算など）と、標準ライブラリの関数は見ない。
印で止まったら、印の下の命令を、見張り役が代わりに行って進める（印は外さないので、ほかのスレッドが同時に通っても、止まる）。
"""

import ast
import hashlib
import json
import math
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
from pathlib import Path
from typing import cast

from airas.verification.observation_and_record.observers.ptrace import (
    BREAKPOINT,
    MACHINE,
    PTRACE_SINGLESTEP,
    WAIT_ALL,
    Stops,
    breakpoint_place,
    get_registers,
    libc,
    link,
    process_of,
    read_bytes,
    read_string,
    read_word,
    set_registers,
    stack_pointer,
    write_bytes,
)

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
# ライブラリの置き場と、その中でのファイルの場所
LIBRARY_FILE = re.compile(r"/(?:site|dist)-packages/(.+)\.py$")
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
CODE_FILE = 112  # co_filename
# スレッドの状態（PyThreadState）から、いまの枠までにたどる位置。3.12 は cframe を通す
CURRENT_FRAME = {12: (56, 0), 13: (72,)}
VARIABLE_ARGUMENTS, VARIABLE_KEYWORDS = (
    0x04,
    0x08,
)  # co_flags の、*args と **kwargs の印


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


def called_names(code_paths: tuple[str, ...]) -> set[str]:
    """実験コードが呼んでいる関数の名前（メソッドは、メソッドの名前だけ）。"""
    names = set()
    for path in map(Path, code_paths):
        for file in [path] if path.is_file() else path.rglob("*.py"):
            for node in ast.walk(ast.parse(file.read_bytes())):
                if isinstance(node, ast.Call):
                    if isinstance(node.func, ast.Attribute):
                        names.add(node.func.attr)
                    elif isinstance(node.func, ast.Name):
                        names.add(node.func.id)
                elif isinstance(node, ast.ImportFrom):
                    names |= {alias.name for alias in node.names if alias.asname}
    return names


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


class PythonCalls:
    """1 回の実行の、関数の呼び出しの記録。code_paths は実験コードの置き場、start は実験を起動した場所、events は OS の観測が記録した操作、calls は呼び出しを足す並び（ほかの言語の観測と共有する）。named と stops は使わない。"""

    # 実験を起動するときに足す環境変数
    ENVIRONMENT = {"PYTHONPERFSUPPORT": "1"}

    def __init__(
        self,
        code_paths: list[str],
        named: set[str],
        start: str,
        events: list[dict],
        stops: Stops,
        calls: list[dict],
    ):
        self.code_paths, self.start, self.events = tuple(code_paths), start, events
        self.calls = calls
        self.called_names = called_names(self.code_paths)
        # プロセス → 印の場所 → 関数（入口と、戻る所）。プロセス → 書きかけの行。プロセス → いまの枠を指す欄。スレッド → 呼び出し中の、記録の番号と、スタックの位置
        self.entries: dict = {}
        self.returns: dict = {}
        self.map_rest: dict = {}
        self.learned: dict = {}
        self.open_calls: dict = {}
        # スレッド → 1 命令ずつ進める間に届いた、まだ渡していないシグナル
        self.postponed: dict = {}
        self.minors: dict = {}
        self.maps_seen: set[int] = set()
        self.unrecognized: set[str] = set()

    def on_write(self, thread: int, path: str, address: int, size: int) -> bool:
        """トランポリンの一覧への書き込みなら、書いた関数に印を置いて、True。"""
        if not PERF_MAP.match(path):
            return False
        self._place_breakpoints(thread, read_bytes(thread, address, size))
        return True

    def on_exec(self, thread: int) -> None:
        """プログラムを入れ替えたプロセスには、印は無い。"""
        process = process_of(thread)
        self.entries[process], self.returns[process] = {}, {}

    def on_breakpoint(self, thread: int) -> int | None:
        """置いた印で止まったなら、呼び出しを記録して、印の下の命令を代わりに行い、相手に渡すシグナル（無ければ 0）を返す。ほかの理由で止まったなら None。"""
        registers, process = get_registers(thread), process_of(thread)
        place = breakpoint_place(registers)
        entry_table, return_table = self._breakpoints_of(process)
        if place in entry_table:
            function, file, qualified_name, shape, external = entry_table[place]
            thread_state, frame = trampoline_arguments(registers)
            step_over_entry(thread, registers, place, shape)
            if external and not self._called_from_own(thread, process, thread_state):
                return self.postponed.pop(thread, 0)
            # eventsBefore と eventsAfter は、呼び出しの間に OS の観測が記録した操作（events の番号の範囲）。どの呼び出しが読み書きしたかを、これで引く
            # parent は、同じスレッドで実行中の、外側の、実験コードの関数の呼び出し（calls の番号）
            call = {
                "function": function,
                "file": os.path.relpath(file, self.start),
                "external": external,
                "process": process,
                "thread": thread,
                "arguments": None,
                "eventsBefore": len(self.events),
                "parent": self.innermost(thread),
            }
            contents = self._minor_of(thread, process) in CURRENT_FRAME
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
                thread,
                thread_state,
                frame,
                self.learned,
                process,
                self.postponed,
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
            self.calls.append(call)
            self.open_calls.setdefault(thread, []).append(
                (len(self.calls) - 1, stack_pointer(registers))
            )
            return self.postponed.pop(thread, 0)
        if place in return_table:
            function, shape = return_table[place]
            position = stack_pointer(registers)
            address = returned_address(registers)
            step_over_return(thread, registers, place, shape)
            stack = self.open_calls.get(thread, [])
            # fork の前に始まった呼び出し（子プロセスには、記録が無い）と、ライブラリの中から呼ばれた呼び出しは、飛ばす
            if (
                stack
                and stack[-1][1] == position
                and self.calls[stack[-1][0]]["function"] == function
            ):
                call = self.calls[stack.pop()[0]]
                call["eventsAfter"] = len(self.events)
                if address == 0:
                    call["raised"] = True
                else:
                    call["returned"] = python_object(
                        thread, address, self.minors.get(process) in CURRENT_FRAME
                    )
                # 引数のモデルは、戻る時点でも読む（推論の前後で、重みとモードが変わったか）
                call["argumentsAfter"] = {
                    name: python_object(thread, value["address"], True)
                    for name, value in (call["arguments"] or {}).items()
                    if value and "layers" in value
                }
            return self.postponed.pop(thread, 0)
        return None

    def observes(self, process: int) -> bool:
        return process in self.maps_seen

    def innermost(self, thread: int) -> int | None:
        """スレッドで実行中の、一番内側の、実験コードの関数の呼び出し（calls の番号）。"""
        return next(
            (
                number
                for number, _ in reversed(self.open_calls.get(thread, []))
                if not self.calls[number]["external"]
            ),
            None,
        )

    def current_function(self, thread: int) -> str | None:
        """スレッドが今、実行している関数。実験コードの中の、一番内側の呼び出し。"""
        # 呼び出しを観測しているプロセス（3.12 以降）では、そのスレッドで実行中の呼び出しから決める（py-spy を使わない）
        if process_of(thread) in self.maps_seen:
            innermost = self.innermost(thread)
            return None if innermost is None else self.calls[innermost]["function"]
        own = [
            frame
            for frame in python_stack(thread)
            if os.path.realpath(os.path.join(self.start, frame["file"])).startswith(
                self.code_paths
            )
        ]
        return f"{Path(own[0]['file']).stem}.{own[0]['function']}" if own else None

    def finish(self) -> dict:
        """呼び出しの記録（calls）と、印を置けなかった関数。"""
        # トランポリンの一覧は、Python が /tmp に残すので、消す
        for process in self.maps_seen:
            Path(f"/tmp/perf-{process}.map").unlink(missing_ok=True)
        # Python が一覧を書かなかった（3.11 以前など）なら、呼び出しは見ていないので、None
        return {
            "calls": self.calls if self.maps_seen else None,
            "unrecognizedTrampolines": sorted(self.unrecognized),
        }

    def _minor_of(self, thread: int, process: int) -> int | None:
        if process not in self.minors:
            self.minors[process] = python_minor(thread)
        return self.minors[process]

    def _called_from_own(self, thread: int, process: int, thread_state: int) -> bool:
        """入口で止まったとき、呼んだ側の関数（まだ、いまの枠のまま）が、実験コードのものか。"""
        address = thread_state
        try:
            for offset in CURRENT_FRAME[self.minors[process]]:
                address = read_word(thread, address + offset)
            file = python_object(
                thread, read_word(thread, read_word(thread, address) + CODE_FILE), True
            )
        except (OSError, struct.error):
            return False
        return self._is_own(thread, str((file or {}).get("value")))

    def _is_own(self, thread: int, file: str) -> bool:
        path = os.path.join(link(f"/proc/{thread}/cwd"), file)
        return os.path.realpath(path).startswith(self.code_paths)

    def _is_called_library(self, thread: int, name: str) -> bool:
        """実験コードが呼んでいる名前の関数か。クラスを呼ぶと、__init__ が動く。"""
        parts = name.removesuffix(".__init__").split(".")
        return (
            parts[-1] in self.called_names
            and self._minor_of(thread, process_of(thread)) in CURRENT_FRAME
        )

    def _breakpoints_of(self, process: int) -> tuple[dict, dict]:
        # fork で作られたプロセスは、親のメモリ（置いた印も）を写して持つので、親の表を写す
        if process not in self.entries:
            parent = int(
                re.search(
                    r"^PPid:\s+(\d+)", Path(f"/proc/{process}/status").read_text(), re.M
                ).group(1)
            )
            self.entries[process], self.returns[process] = (
                dict(self.entries.get(parent, {})),
                dict(self.returns.get(parent, {})),
            )
        return self.entries[process], self.returns[process]

    def _place_breakpoints(self, thread: int, data: bytes) -> None:
        """Python が書いた、トランポリンの一覧の行（<場所> <大きさ> py::<関数>:<ファイル>）を読み、実験コードの関数と、実験コードが呼んでいる名前の、ライブラリの関数に、印を置く。"""
        process = process_of(thread)
        self.maps_seen.add(process)
        lines = (self.map_rest.pop(process, "") + data.decode(errors="replace")).split(
            "\n"
        )
        self.map_rest[process] = lines.pop()
        entry_table, return_table = self._breakpoints_of(process)
        for line in lines:
            found = re.match(r"^([0-9a-f]+) ([0-9a-f]+) py::([^:]+):(.+)$", line)
            if not found or found[3].split(".")[-1].startswith("<"):
                continue  # <module>、<lambda>、<genexpr> など
            file = os.path.realpath(os.path.join(link(f"/proc/{thread}/cwd"), found[4]))
            code, function = int(found[1], 16), f"{Path(file).stem}.{found[3]}"
            external = not file.startswith(self.code_paths)
            if external:
                library = LIBRARY_FILE.search(file)
                if not library or not self._is_called_library(thread, found[3]):
                    continue
                module = library[1].removesuffix("/__init__").replace("/", ".")
                function = f"{module}.{found[3]}"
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
                self.unrecognized.add(
                    function
                )  # 中身の分からないトランポリン。印を置けないので、この関数の呼び出しは記録されない
                continue
            offset, return_offset, shape = known
            write_bytes(thread, code + offset, BREAKPOINT)
            write_bytes(thread, code + offset + return_offset, BREAKPOINT)
            entry_table[code + offset] = (function, file, found[3], shape, external)
            return_table[code + offset + return_offset] = (function, shape)
