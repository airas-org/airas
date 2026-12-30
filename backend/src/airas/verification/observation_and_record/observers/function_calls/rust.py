"""実験コード（Rust）の関数の呼び出しの観測。関数ごとに、引数と、戻り値（Err を返したか、panic で抜けたか）を記録する。

OS の観測（os_trace.py）が、実験のプロセスを止めるたびに、ここの RustCalls を呼ぶ。相手のプログラムには、何も入れない。

関数の場所、引数の場所、型の並べ方は、実行ファイルのデバッグ情報（DWARF）から読む。Rust は、これらをどう置くかを約束していないので、決め打ちにしない。
戻り値の場所は、デバッグ情報に無いので、コンパイラが実行ファイルと一緒に出した LLVM IR の、関数の形から読む。
最適化すると、関数が呼び出し元に埋め込まれて消えるので、実験コードは、最適化を切ってビルドしてあることが要る。

見るのは、実験コードに書いてある呼び出し: 実験コードの関数すべてと、実験コードから直接呼ばれた、外部のクレートの関数。クレートの中どうしの呼び出しと、標準ライブラリの関数は見ない。
外部のクレートの関数は、デバッグ情報を付けてビルドしてあるもの（総称の関数は、実験コードと一緒にビルドされるので、いつも付く）が見える。
外部のクレートの関数と、lib.rs の側の関数どうしの呼び出しは、とても多くなりうるので、名指しされていない関数は、関数ごとに CALL_LIMIT 回までにする。
関数の、最初の命令（戻り先が分かる）、引数を置き終えた命令、戻り先の命令に、止まる印を置く。
panic を受け止める所（__rust_try）にも置く。panic しても、しなくても戻って来るので、その間に抜けた関数が分かる。
"""

import functools
import hashlib
import json
import os
import re
import struct
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from elftools.dwarf.descriptions import describe_form_class
from elftools.dwarf.dwarf_expr import DWARFExprParser
from elftools.elf.elffile import ELFFile

from airas.verification.observation_and_record.observers.ptrace import (
    BREAKPOINT,
    Stops,
    breakpoint_place,
    entry_state,
    get_registers,
    link,
    numbered_register,
    process_of,
    read_bytes,
    result_registers,
    stack_pointer,
    write_bytes,
)

# cargo がビルドしたものを置くフォルダ（実験を起動した場所から）。LLVM IR もこの下に出る
BUILD_FOLDER = "target"
# cargo が、外部のクレートのソースを置くフォルダ
CRATE_SOURCE = re.compile(r"/(registry/src|git/checkouts)/")
CALL_LIMIT = 100
VALUE_LIMIT = 100_000  # 1 つの値の中で読む、並びの要素の数の上限
Read = Callable[[int, int], bytes]  # 相手のメモリを読む（場所、大きさ）


class Unreadable(Exception):
    """読み方の分からない値。"""


# 値が読めないときに起きるもの（知らない型、読めない場所、壊れた値）
UNREADABLE = (
    Unreadable,
    OSError,
    LookupError,
    ValueError,
    OverflowError,
    struct.error,
)


@dataclass
class Function:
    # ファイルの名前.関数の名前（メソッドは、ファイルの名前.型の名前.メソッドの名前）。外部のクレートの関数は、Rust での名前（pyo3::types::dict::{impl}::set_item）
    name: str
    file: str
    symbol: str
    start: int
    body: int  # 引数を置き終えた命令
    die: Any
    external: bool  # 外部のクレートの関数か
    in_library: bool = False  # lib.rs の側の関数か
    # 上限まで記録したら、印を外してよいか（main.rs の側から呼ばれる関数は、外さない）
    removable: bool = False
    # trait の実装のメソッドか。外部の関数は、trait の実装のメソッド（ラッパー）を通して呼ぶ
    wrapper: bool = False


@dataclass
class OpenCall:
    call: dict
    function: Function | None  # panic を受け止める所なら None
    back: int  # 戻り先
    top: int  # 戻った後のスタックの位置
    destination: int  # レジスタに入らない戻り値を置く場所


@dataclass
class Placed:
    """1 つのプロセスに置いた印。"""

    program: "Program"
    entries: dict[int, Function]
    bodies: dict[int, Function]
    catches: set[int]  # panic を受け止める所の入口
    shift: int  # 実行ファイルでの場所と、メモリでの場所の差
    originals: dict[int, bytes] = field(default_factory=dict)  # 印の場所 → 元の命令


class RustCalls:
    """1 回の実行の、関数の呼び出しの記録。code_paths は実験コードの置き場、named は名指しされた関数、start は実験を起動した場所、events は OS の観測が記録した操作、calls は呼び出しを足す並び（ほかの言語の観測と共有する）。"""

    # 実験を起動するときに足す環境変数
    ENVIRONMENT: dict[str, str] = {}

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
        self.named, self.stops = named, stops
        # 関数の名前 → CALL_LIMIT までに数えた呼び出し
        self.counted: Counter[str] = Counter()
        self.signatures = read_signatures(Path(start, BUILD_FOLDER))
        self.calls = calls
        self.programs: dict[str, Program | None] = {}
        self.placed: dict[int, Placed | None] = {}
        self.entering: dict[int, OpenCall] = {}
        self.open_calls: dict[int, list[OpenCall]] = {}

    def on_write(self, thread: int, path: str, address: int, size: int) -> bool:
        return False

    def on_exec(self, thread: int) -> None:
        """起動した（入れ替えた）プログラムが実験のものなら、印を置く。"""
        process, path = process_of(thread), link(f"/proc/{thread}/exe")
        if path not in self.programs:
            program = Program(path, self.code_paths, self.signatures)
            self.programs[path] = program if program.functions else None
        found = self.programs[path]
        self.placed[process] = None
        if found is None:
            return
        maps = Path(f"/proc/{thread}/maps").read_text().splitlines()
        shift = (
            min(int(line.split("-")[0], 16) for line in maps if line.endswith(path))
            - found.lowest_address
        )
        placed = Placed(
            found,
            {shift + function.start: function for function in found.functions},
            {shift + function.body: function for function in found.functions},
            {shift + place for place in found.catches},
            shift,
        )
        for place in placed.entries.keys() | placed.bodies.keys() | placed.catches:
            self._place(thread, placed, place)
        self.placed[process] = placed

    def on_breakpoint(self, thread: int) -> int | None:
        """置いた印で止まったなら、呼び出しを記録して、印の下の命令を進め、相手に渡すシグナル（無ければ 0）を返す。ほかの理由で止まったなら None。"""
        registers = get_registers(thread)
        place, placed = breakpoint_place(registers), self._placed_of(process_of(thread))
        if placed is None or place not in placed.originals:
            return None
        self._return_from_calls(thread, registers, place)
        stack = self.open_calls.setdefault(thread, [])
        finished: Function | None = None
        if place in placed.catches:
            back, top, _ = entry_state(thread, registers)
            stack.append(OpenCall({}, None, back, top, 0))
            self._place(thread, placed, back)
        if place in placed.entries:
            back, top, destination = entry_state(thread, registers)
            self.entering[thread] = OpenCall(
                {}, placed.entries[place], back, top, destination
            )
        if place in placed.bodies and thread in self.entering:
            entered, function = self.entering.pop(thread), placed.bodies[place]
            outer = self._innermost(thread)
            limited = function.name not in self.named and (
                function.external
                or bool(
                    function.in_library
                    and outer
                    and outer.function
                    and outer.function.in_library
                )
            )
            # 外部のクレートの関数は、戻り先が実験コードの中のときだけ（クレートの中からも呼ばれる）
            own = not function.external or placed.program.in_own_code(
                entered.back - placed.shift
            )
            if own and limited:
                self.counted[function.name] += 1
            if own and not (limited and self.counted[function.name] > CALL_LIMIT):
                # parent は、同じスレッドで実行中の、外側の、実験コードの関数の呼び出し（calls の番号）
                entered.call |= {
                    "function": function.name,
                    "file": os.path.relpath(function.file, self.start),
                    "external": function.external,
                    "process": process_of(thread),
                    "thread": thread,
                    "arguments": placed.program.arguments(
                        function, registers, self._reader(thread)
                    ),
                    "eventsBefore": len(self.events),
                    "parent": self.innermost(thread),
                    "number": len(self.calls),
                }
                self.calls.append(entered.call)
                stack.append(entered)
                self._place(thread, placed, entered.back)
            if own and limited and self.counted[function.name] > CALL_LIMIT:
                finished = function
        deliver = self.stops.step_over(
            thread, registers, place, placed.originals[place]
        )
        if finished and finished.removable:
            for at in (finished.start + placed.shift, finished.body + placed.shift):
                write_bytes(thread, at, placed.originals[at])
        return deliver

    def observes(self, process: int) -> bool:
        return self._placed_of(process) is not None

    def innermost(self, thread: int) -> int | None:
        """スレッドで実行中の、一番内側の、実験コードの関数の呼び出し（calls の番号）。"""
        entered = self._innermost(thread)
        return entered.call["number"] if entered else None

    def current_function(self, thread: int) -> str | None:
        """スレッドが今、実行している関数。実験コードの中の、一番内側の呼び出し。
        ラッパーの中なら、ライブラリの関数の中と同じく、それを呼んだ関数。
        名指しされた関数の中なら、その関数（一番内側のもの）。名指しされた関数が、名指しされていない関数を通して読み書きしても、その関数のものになる。"""
        self._return_from_calls(thread, get_registers(thread), None)
        own = [
            entered.function
            for entered in reversed(self.open_calls.get(thread, []))
            if entered.function and not entered.function.external
        ]
        callers = [function for function in own if not function.wrapper]
        named = [function for function in callers if function.name in self.named]
        return (named or callers or own)[0].name if own else None

    def finish(self) -> dict:
        """呼び出しの記録（calls）と、呼び出しを見られなかった関数。"""
        for stack in self.open_calls.values():
            for entered in stack:  # 戻る前に、プロセスが終わった
                entered.call["eventsAfter"] = len(self.events)
        for call in self.calls:
            call.pop("number", None)
        found = [program for program in self.programs.values() if program]
        # 実験のプログラムが無かった（デバッグ情報を付けずにビルドしたなど）なら、呼び出しは見ていないので、None
        return {
            "calls": self.calls if found else None,
            # 初めの CALL_LIMIT 回だけを記録した関数
            "limitedFunctions": sorted(
                name for name, count in self.counted.items() if count > CALL_LIMIT
            ),
            "unobservedFunctions": sorted(
                {name for program in found for name in program.unobserved}
            ),
        }

    def _innermost(self, thread: int) -> OpenCall | None:
        """スレッドで実行中の、一番内側の、実験コードの関数の呼び出し。"""
        return next(
            (
                entered
                for entered in reversed(self.open_calls.get(thread, []))
                if entered.function and not entered.function.external
            ),
            None,
        )

    def _reader(self, thread: int) -> Read:
        return lambda address, size: read_bytes(thread, address, size)

    def _placed_of(self, process: int) -> Placed | None:
        # fork で作られたプロセスは、親のメモリ（置いた印も）を写して持つので、親の表を写す
        if process not in self.placed:
            status = Path(f"/proc/{process}/status").read_text()
            found = re.search(r"^PPid:\s+(\d+)", status, re.M)
            parent = self.placed.get(int(found[1])) if found else None
            self.placed[process] = parent and replace(
                parent, originals=dict(parent.originals)
            )
        return self.placed[process]

    def _place(self, thread: int, placed: Placed, place: int) -> None:
        if place not in placed.originals:
            placed.originals[place] = read_bytes(thread, place, len(BREAKPOINT))
            write_bytes(thread, place, BREAKPOINT)

    def _return_from_calls(self, thread: int, registers, place: int | None) -> None:
        """もう抜けている呼び出しを閉じる。戻り先に、戻った後のスタックで来たなら、戻った。そうでなくスタックが手前に戻っているなら、panic で抜けた。"""
        stack, now = self.open_calls.get(thread, []), stack_pointer(registers)
        while stack and stack[-1].top <= now:
            entered = stack.pop()
            if entered.function is None:
                continue
            entered.call["eventsAfter"] = len(self.events)
            if (entered.back, entered.top) != (place, now):
                entered.call["raised"] = True
                continue
            placed = self.placed[process_of(thread)]
            assert placed is not None
            value, failed = placed.program.returned(
                entered.function,
                entered.destination,
                result_registers(thread, registers),
                self._reader(thread),
            )
            entered.call["returned"] = value
            if failed:
                entered.call["raised"] = True


def read_signatures(folder: Path) -> dict[str, tuple[str, str]]:
    """LLVM IR の関数の、戻り値の形と、最初の引数。"""
    result = {}
    for path in folder.rglob("*.ll"):
        with path.open(encoding="utf-8") as lines:
            for line in lines:
                if not line.startswith("define "):
                    continue
                found = re.match(r'define (.*?)@"?([\w.$]+)"?\(([^,]*)', line)
                shape = found and re.search(
                    r"(\{[^}]*\}|\[[^]]*\]|\w+)\s*$",  # 組、同じ形の並び、1 つ
                    found[1],
                )
                if found and shape:
                    result[found[2]] = shape[1], found[3]
    return result


def x86_targets(code: bytes, start: int) -> Iterator[int]:
    """命令の中の 32 ビットの相対の位置が指しうる所。命令の区切りを見ずに、すべて試す。"""
    for place in range(len(code) - 3):
        yield start + place + 4 + struct.unpack_from("i", code, place)[0]


def arm64_targets(code: bytes, start: int) -> Iterator[int]:
    """命令が指す所。遠くは、ADRP（4 KB ごとの区切り）と、続く ADD か LDR（区切りの中の位置）の組で指す。"""
    pages: dict[int, int] = {}  # レジスタ → 区切り
    for place in range(0, len(code) - 3, 4):
        word, here = struct.unpack_from("I", code, place)[0], start + place
        if word & 0x7C000000 == 0x14000000:  # B、BL
            yield here + ((word & 0x3FFFFFF ^ 0x2000000) - 0x2000000) * 4
        elif word & 0x9F000000 == 0x90000000:  # ADRP
            away = (word >> 5 & 0x7FFFF) << 2 | word >> 29 & 3
            pages[word & 31] = (here & ~0xFFF) + ((away ^ 0x100000) - 0x100000) * 4096
        elif word >> 5 & 31 in pages:
            within = word >> 10 & 0xFFF
            if word & 0xFFC00000 == 0x91000000:  # ADD
                yield pages[word >> 5 & 31] + within
            elif word & 0xFFC00000 == 0xF9400000:  # LDR
                yield pages[word >> 5 & 31] + within * 8


@functools.cache
def source_lines(file: str) -> list[str]:
    return Path(file).read_text(encoding="utf-8").splitlines()


def text(die, name: str) -> str:
    value = die.attributes.get(name)
    return value.value.decode() if value else ""


def number(die, name: str) -> int:
    return die.attributes[name].value


def origin(die):
    """中身を別の所に書いてある項目なら、書いてある所。"""
    for name in ("DW_AT_abstract_origin", "DW_AT_specification"):
        if name in die.attributes:
            return origin(die.get_DIE_from_attribute(name))
    return die


def type_of(die):
    """項目の型。無い（戻り値の無い関数など）なら None。"""
    die = origin(die)
    if "DW_AT_type" not in die.attributes:
        return None
    found = die.get_DIE_from_attribute("DW_AT_type")
    return type_of(found) if found.tag == "DW_TAG_typedef" else found


def members(kind) -> list[tuple[str, int, Any]]:
    """構造体の欄の、名前、位置、型。"""
    return [
        (
            text(child, "DW_AT_name"),
            number(child, "DW_AT_data_member_location"),
            type_of(child),
        )
        for child in kind.iter_children()
        if child.tag == "DW_TAG_member"
    ]


def field_at(kind, path: str) -> tuple[int, Any]:
    """構造体の中の欄を、名前でたどった、位置と型。"""
    offset = 0
    for name in path.split("."):
        found = next((member for member in members(kind) if member[0] == name), None)
        if found is None:
            raise Unreadable(f"{text(kind, 'DW_AT_name')} に {name} が無い")
        offset, kind = offset + found[1], found[2]
    return offset, kind


def type_parameter(kind, name: str):
    for child in kind.iter_children():
        if (
            child.tag == "DW_TAG_template_type_param"
            and text(child, "DW_AT_name") == name
        ):
            return type_of(child)
    raise Unreadable(f"{text(kind, 'DW_AT_name')} に型引数 {name} が無い")


def length_of(kind) -> int:
    bounds = next(c for c in kind.iter_children() if c.tag == "DW_TAG_subrange_type")
    if "DW_AT_count" in bounds.attributes:
        return number(bounds, "DW_AT_count")
    return number(bounds, "DW_AT_upper_bound") + 1


def size_of(kind) -> int:
    if kind is None:
        return 0
    if "DW_AT_byte_size" in kind.attributes:
        return number(kind, "DW_AT_byte_size")
    if kind.tag == "DW_TAG_pointer_type":
        return 8
    if kind.tag == "DW_TAG_array_type":
        return length_of(kind) * size_of(type_of(kind))
    raise Unreadable(f"大きさの分からない型 {kind.tag}")


def sequence(items: list[dict], kind: str = "tuple") -> dict:
    return {"type": kind, "length": len(items), "items": items}


def string(value: str) -> dict:
    return {"type": "str", "value": value}


def row(pairs: list[tuple[str, dict]]) -> dict:
    """項目の名前と値の組の並び。記録の側は、これを表の 1 行として扱う。"""
    return sequence([sequence([string(name), value]) for name, value in pairs])


class Program:
    """実験の実行ファイル。関数と、値の読み方。"""

    def __init__(
        self,
        path: str,
        code_paths: tuple[str, ...],
        signatures: dict[str, tuple[str, str]],
    ):
        self.signatures = signatures
        self.functions: list[Function] = []
        self.catches: set[int] = set()
        self.unobserved: set[str] = set()  # 呼び出し元に埋め込まれた関数
        self.unreadable_count = 0
        self.decoders: dict[int, Callable[[bytes, Read, list[int]], dict]] = {}
        # デバッグ情報は、値を読むたびに引くので、開いたままにする
        self.elf = ELFFile(open(path, "rb"))  # noqa: SIM115
        if not self.elf.has_dwarf_info():
            return
        self.lowest_address = min(
            segment["p_vaddr"] & ~0xFFF
            for segment in self.elf.iter_segments()
            if segment["p_type"] == "PT_LOAD"
        )
        self.dwarf = self.elf.get_dwarf_info()
        self.own: list[tuple[int, int]] = []  # 実験コードの機械語の、始まりと終わり
        library_files, outer_code = set(), list[tuple[int, int]]()
        for unit in self.dwarf.iter_CUs():
            root = self._root_of(unit)
            if root.startswith(code_paths):
                known_code = len(self.own)
                found = self._functions_of(unit, code_paths)
                self.functions += found
                if os.path.basename(root) == "lib.rs":
                    library_files |= {f.file for f in found if not f.external}
                else:
                    outer_code += self.own[known_code:]
        for function in self.functions:
            function.in_library = function.file in library_files
        if not self.functions:
            return
        self.own.sort()
        symbols = [
            symbol
            for symbol in self.elf.get_section_by_name(".symtab").iter_symbols()
            if symbol["st_value"]
        ]
        self.catches = {s["st_value"] for s in symbols if "__rust_try" in s.name}
        starts = {s["st_value"] for s in symbols}
        called = self._called_from(self.own, starts)
        known = {function.start for function in self.functions}
        places = self.dwarf.get_aranges()
        units = {places.cu_offset_at_addr(start) for start in called - known if places}
        for offset in sorted(offset for offset in units if offset is not None):
            unit = self.dwarf.get_CU_at(offset)
            if CRATE_SOURCE.search(self._root_of(unit)):
                self.functions += self._functions_of(unit, code_paths)
        self.functions = [
            function
            for function in self.functions
            if not function.external or function.start in called
        ]
        from_outer = self._called_from(outer_code, starts) | self._in_tables(starts)
        for function in self.functions:
            function.removable = function.external or (
                function.in_library and function.start not in from_outer
            )

    @staticmethod
    def _root_of(unit) -> str:
        """crate の根のファイル。名前は、根のファイルと、分けたときの印（src/main.rs/@/experiment.…）。"""
        top = unit.get_top_DIE()
        name = text(top, "DW_AT_name").split("/@/")[0]
        return os.path.join(text(top, "DW_AT_comp_dir"), name)

    def in_own_code(self, address: int) -> bool:
        position = bisect_right(self.own, (address, float("inf"))) - 1
        return position >= 0 and address <= self.own[position][1]

    def _functions_of(self, unit, code_paths: tuple[str, ...]) -> list[Function]:
        """実験コードと、外部のクレートの関数。"""
        folder = text(unit.get_top_DIE(), "DW_AT_comp_dir")
        lines = self.dwarf.line_program_for_CU(unit)
        bodies = sorted(
            {
                entry.state.address
                for entry in lines.get_entries()
                if entry.state and entry.state.prologue_end
            }
        )
        header, files = lines.header, {}
        # 番号は、第 5 版からは 0 で、それより前は 1 で始まり、0 はビルドした場所を指す
        first = 0 if header["version"] >= 5 else 1
        folders = [name.decode() for name in header["include_directory"]]
        for index, entry in enumerate(header["file_entry"], first):
            inside = (
                folders[entry.dir_index - first] if entry.dir_index >= first else ""
            )
            files[index] = os.path.join(folder, inside, entry.name.decode())
        found = []
        for die in unit.iter_DIEs():
            if die.tag != "DW_TAG_subprogram":
                continue
            declared = origin(die)
            if "DW_AT_decl_file" not in declared.attributes:
                continue
            file = files.get(number(declared, "DW_AT_decl_file"), "")
            name = text(declared, "DW_AT_name").split("<")[0]
            external = not file.startswith(code_paths)
            if not external and "DW_AT_low_pc" in die.attributes:
                start = number(die, "DW_AT_low_pc")
                self.own.append((start, start + number(die, "DW_AT_high_pc")))
            if (external and not CRATE_SOURCE.search(file)) or name.startswith("{"):
                continue  # 標準ライブラリのものと、クロージャ
            if self._is_derived(file, number(declared, "DW_AT_decl_line")):
                continue
            if external:
                name = "::".join([*self._namespaces(declared), name])
            else:
                owner = self._owner(declared, die)
                name = ".".join([Path(file).stem, *([owner] if owner else []), name])
            if "DW_AT_inline" in die.attributes and not external:
                self.unobserved.add(name)
            if "DW_AT_low_pc" not in die.attributes:
                continue
            start = number(die, "DW_AT_low_pc")
            position = bisect_left(bodies, start)
            body = bodies[position] if position < len(bodies) else None
            if body is None or body >= start + number(die, "DW_AT_high_pc"):
                if not external:
                    self.unobserved.add(name)
                    continue
                body = start  # 最適化した関数は、引数を置き直さないことがある
            symbol = text(declared, "DW_AT_linkage_name") or text(
                declared, "DW_AT_name"
            )
            wrapper = not external and self._in_trait_implementation(declared)
            found.append(
                Function(
                    name, file, symbol, start, body, die, external, wrapper=wrapper
                )
            )
        return found

    @staticmethod
    def _namespaces(declared) -> list[str]:
        """関数の外側の、モジュールと型の名前。"""
        names: list[str] = []
        parent = declared.get_parent()
        while parent is not None and parent.tag != "DW_TAG_compile_unit":
            name = text(parent, "DW_AT_name").split("<")[0]
            names.insert(0, "{impl}" if name.startswith("{impl#") else name)
            parent = parent.get_parent()
        return names

    @staticmethod
    def _is_derived(file: str, line: int) -> bool:
        """#[derive(…)] が作った関数か。"""
        source = source_lines(file)
        return 0 < line <= len(source) and "derive(" in source[line - 1]

    @staticmethod
    def _in_trait_implementation(declared) -> bool:
        """trait の実装のメソッドか。型そのもののメソッドは型の下に、trait の実装のメソッドは {impl#…} の下に置かれる。"""
        parent = declared.get_parent()
        return parent.tag == "DW_TAG_namespace" and text(
            parent, "DW_AT_name"
        ).startswith("{impl#")

    @staticmethod
    def _owner(declared, die) -> str:
        """メソッドなら、型の名前。"""
        parent = declared.get_parent()
        if parent.tag != "DW_TAG_namespace":
            return (
                text(parent, "DW_AT_name").split("<")[0]
                if parent.tag.endswith("_type")
                else ""
            )
        if not text(parent, "DW_AT_name").startswith("{impl#"):
            return ""
        own = [c for c in die.iter_children() if c.tag == "DW_TAG_formal_parameter"]
        if own and text(origin(own[0]), "DW_AT_name") == "self":
            name = text(type_of(own[0]), "DW_AT_name")
            return re.sub(r"^&(mut )?", "", name).split("<")[0].split("::")[-1]
        return text(parent, "DW_AT_name")

    def _relocations(self, functions: set[int]) -> Iterator[tuple[int, int]]:
        """アドレスの表のうち、関数の始まりを入れる所と、その関数。"""
        for section in self.elf.iter_sections():
            if section["sh_type"] == "SHT_RELA":
                for relocation in section.iter_relocations():
                    if relocation["r_addend"] in functions:
                        yield relocation["r_offset"], relocation["r_addend"]

    def _in_tables(self, functions: set[int]) -> set[int]:
        """トレイトのメソッドの表などにある関数。呼び出しの命令からは、どこから呼ばれるか分からない。"""
        linked = [
            (section["sh_addr"], section["sh_addr"] + section["sh_size"])
            for section in self.elf.iter_sections()
            if section.name.startswith(".got")
        ]
        return {
            function
            for place, function in self._relocations(functions)
            if not any(start <= place < end for start, end in linked)
        }

    def _called_from(
        self, code_ranges: list[tuple[int, int]], functions: set[int]
    ) -> set[int]:
        """機械語の範囲 code_ranges が指している関数の始まり。crate をまたぐ呼び出しは、アドレスの表を通すことがある。"""
        targets = {start: start for start in functions} | dict(
            self._relocations(functions)
        )
        code = self.elf.get_section_by_name(".text")
        assert code is not None
        data, base = code.data(), code["sh_addr"]
        pointed = (
            arm64_targets if self.elf["e_machine"] == "EM_AARCH64" else x86_targets
        )
        return {
            targets[target]
            for start, end in code_ranges
            for target in pointed(data[start - base : end - base], start)
            if target in targets
        }

    # 引数と戻り値

    def arguments(self, function: Function, registers, read: Read) -> dict[str, dict]:
        result = {}
        for index, parameter in enumerate(function.die.iter_children()):
            if parameter.tag != "DW_TAG_formal_parameter":
                continue
            name, kind = text(origin(parameter), "DW_AT_name"), type_of(parameter)
            try:
                size = size_of(kind)
                data = (
                    self._stored(function, parameter, registers, read, size)
                    if size
                    else b""
                )
                value = self._value(kind, data, read, [VALUE_LIMIT])
            except UNREADABLE:
                value = self._unreadable(kind)
            result[name or f"_{index}"] = value
        return result

    def returned(
        self,
        function: Function,
        destination: int,
        registers: tuple[bytes, bytes],
        read: Read,
    ) -> tuple[dict, bool]:
        """戻り値と、失敗（Err）を返したか。"""
        kind = type_of(function.die)
        try:
            shape, first_argument = self.signatures[function.symbol]
            data = (
                read(destination, size_of(kind))
                if " sret(" in first_argument
                else self._from_registers(shape, *registers)
            )
            value = self._value(kind, data, read, [VALUE_LIMIT])
        except UNREADABLE:
            return self._unreadable(kind), False
        failed = (
            text(kind, "DW_AT_name").startswith("Result<")
            and self._variant_of(kind, data)[0] == "Err"
            if kind
            else False
        )
        return value, failed

    @staticmethod
    def _from_registers(shape: str, integers: bytes, floats: bytes) -> bytes:
        """レジスタに入った戻り値を、メモリに置いたときの並びにする。"""
        if shape == "void":
            return b""
        if repeated := re.match(r"\[(\d+) x (\w+)\]", shape):
            shape = ", ".join([repeated[2]] * int(repeated[1]))
        data, used = b"", {"integer": 0, "float": 0}
        for part in shape.strip("{} ").split(","):
            name = part.strip()
            size = {"float": 4, "double": 8, "ptr": 8}.get(name)
            if size is None:
                bits = int(name.removeprefix("i"))
                size = next(s for s in (1, 2, 4, 8, 16) if 8 * s >= bits)
            source, place = (
                (floats, 16 * used["float"])
                if name in ("float", "double")
                else (integers, 8 * used["integer"])
            )
            used["float" if source is floats else "integer"] += 1
            if place + size > len(source):
                raise Unreadable(f"レジスタに収まらない戻り値 {shape}")
            data += b"\0" * (-len(data) % size) + source[place : place + size]
        return data

    def _location(self, function: Function, parameter) -> Sequence[int]:
        """引数の置いてある場所の式。"""
        if "DW_AT_location" not in parameter.attributes:
            raise Unreadable("引数の場所が書かれていない")
        location = parameter.attributes["DW_AT_location"]
        if describe_form_class(location.form) == "exprloc":
            return location.value
        # 命令の範囲ごとに、場所が変わる
        base = parameter.cu.get_top_DIE().attributes.get("DW_AT_low_pc")
        shift = base.value if base else 0
        for entry in self.dwarf.location_lists().get_location_list_at_offset(
            location.value, parameter
        ):
            if hasattr(entry, "base_address"):
                shift = entry.base_address
                continue
            added = 0 if entry.is_absolute else shift
            if added + entry.begin_offset <= function.body < added + entry.end_offset:
                return entry.loc_expr
        raise Unreadable("引数の場所が、この命令では書かれていない")

    def _stored(
        self, function: Function, parameter, registers, read: Read, size: int
    ) -> bytes:
        """引数の値。最適化した関数では、レジスタにあるか、いくつかの場所に分かれている。"""

        def load(operations: list, count: int) -> bytes:
            register = len(operations) == 1 and re.fullmatch(
                r"DW_OP_reg(\d+)", operations[0].op_name
            )
            if not register:
                return read(
                    self._evaluate(operations, function, registers, read), count
                )
            if count > 8:
                raise Unreadable("レジスタに収まらない引数")
            value = numbered_register(registers, int(register[1]))
            return value.to_bytes(8, "little")[:count]

        data, part = b"", list[Any]()
        for operation in self._operations(
            self._location(function, parameter), function
        ):
            if operation.op_name == "DW_OP_piece":
                data, part = data + load(part, operation.args[0]), []
            else:
                part.append(operation)
        return data + load(part, size) if part else data

    @staticmethod
    def _operations(expression: Sequence[int], function: Function) -> list:
        return DWARFExprParser(function.die.cu.structs).parse_expr(expression)

    def _evaluate(
        self, operations: list, function: Function, registers, read: Read
    ) -> int:
        """デバッグ情報の、場所の式。"""
        stack: list[int] = []
        for operation in operations:
            name, values = operation.op_name, operation.args
            if name == "DW_OP_fbreg":
                frame = self._operations(
                    function.die.attributes["DW_AT_frame_base"].value, function
                )
                stack.append(
                    self._evaluate(frame, function, registers, read) + values[0]
                )
            elif found := re.fullmatch(r"DW_OP_(b?)reg(\d+)", name):
                stack.append(
                    numbered_register(registers, int(found[2]))
                    + (values[0] if found[1] else 0)
                )
            elif name == "DW_OP_deref":
                stack.append(struct.unpack("Q", read(stack.pop(), 8))[0])
            elif name == "DW_OP_plus_uconst":
                stack.append(stack.pop() + values[0])
            else:
                raise Unreadable(name)
        if not stack:
            raise Unreadable("引数の場所が書かれていない")
        return stack[-1]

    # 値。形は、Python の観測（python_object）と同じ

    def _unreadable(self, kind) -> dict:
        """読めない値。ほかのどの値とも一致しないように、場所の代わりに、通し番号を付ける。"""
        self.unreadable_count += 1
        return {
            "type": text(kind, "DW_AT_name") if kind else "()",
            "address": -self.unreadable_count,
        }

    def _value(self, kind, data: bytes, read: Read, budget: list[int]) -> dict:
        """型 kind の値 data を読む。数と文字列と真偽は値、並びは要素ごと、構造体と、文字列を鍵にした表は、項目の名前と値の組の並び。

        Some と Ok は、中身だけ。None は、値なし。ほかの enum は、名前だけか、名前と中身の、項目が 1 つの行。Vec<u8> などは、バイト列の長さと SHA-256。"""
        if kind is None:
            return {"type": "NoneType", "value": None}
        if kind.offset not in self.decoders:
            self.decoders[kind.offset] = self._decoder(kind)
        return self.decoders[kind.offset](data, read, budget)

    def _part(self, kind, data: bytes, read: Read, budget: list[int]) -> dict:
        """値の中の値。読めなくても、外側は読む。"""
        try:
            return self._value(kind, data, read, budget)
        except UNREADABLE:
            return self._unreadable(kind)

    def _items(
        self, kind, count: int, load: Callable[[int], bytes], read: Read, budget
    ) -> dict:
        """並び。load は、大きさを受け取って、要素の並んだメモリを返す。"""
        if text(kind, "DW_AT_name") == "u8":
            data = load(count) if count else b""
            digest = hashlib.sha256(data).hexdigest()
            return {"type": "bytes", "length": count, "sha256": digest}
        budget[0] -= count
        if budget[0] < 0:
            raise Unreadable("要素が多すぎる")
        size = size_of(kind)
        data = load(size * count) if size * count else b""
        return sequence(
            [
                self._part(kind, data[index * size : (index + 1) * size], read, budget)
                for index in range(count)
            ],
            "list",
        )

    def _decoder(self, kind) -> Callable[[bytes, Read, list[int]], dict]:
        """型の読み方。型ごとに 1 回だけ作る。"""
        name = text(kind, "DW_AT_name")
        if kind.tag == "DW_TAG_base_type":
            return self._scalar_decoder(name, size_of(kind))
        if kind.tag == "DW_TAG_enumeration_type":
            size = size_of(kind)
            names = {
                number(child, "DW_AT_const_value") % (1 << 8 * size): text(
                    child, "DW_AT_name"
                )
                for child in kind.iter_children()
                if child.tag == "DW_TAG_enumerator"
            }
            return lambda data, read, budget: string(
                names[int.from_bytes(data[:size], "little")]
            )
        if kind.tag == "DW_TAG_pointer_type":
            target = type_of(kind)
            if target is None or not name.startswith(
                ("&", "alloc::boxed::Box<", "Box<")
            ):
                raise Unreadable(f"ポインタ {name}")
            return lambda data, read, budget: self._value(
                target,
                read(struct.unpack_from("Q", data)[0], size_of(target))
                if size_of(target)
                else b"",
                read,
                budget,
            )
        if kind.tag == "DW_TAG_array_type":
            element, count = type_of(kind), length_of(kind)
            return lambda data, read, budget: self._items(
                element, count, lambda size: data[:size], read, budget
            )
        if kind.tag != "DW_TAG_structure_type":
            raise Unreadable(f"{kind.tag} {name}")
        return self._structure_decoder(kind, name)

    @staticmethod
    def _scalar_decoder(name: str, size: int) -> Callable[..., dict]:
        if name in ("f32", "f64"):
            form = "f" if size == 4 else "d"
            return lambda data, read, budget: {
                "type": "float",
                "value": struct.unpack_from(form, data)[0],
            }
        if name == "()":
            return lambda data, read, budget: {"type": "NoneType", "value": None}

        def whole(data: bytes, read: Read, budget: list[int]) -> dict:
            value = int.from_bytes(data[:size], "little", signed=name.startswith("i"))
            if name == "char":
                return string(chr(value))
            if name == "bool":
                return {"type": "bool", "value": bool(value)}
            return {"type": "int", "value": value}

        return whole

    def _structure_decoder(self, kind, name: str) -> Callable[..., dict]:
        own = members(kind)
        names = [member[0] for member in own]
        if names == ["data_ptr", "length"]:  # &str、&[T]、&Path、Box<[T]> など
            element = type_of(own[0][2])
            is_text = re.search(r"\b(str|Path|OsStr)>?$", name)

            def slice_value(data: bytes, read: Read, budget: list[int]) -> dict:
                address, count = struct.unpack_from("QQ", data)
                if is_text:
                    return string(read(address, count).decode() if count else "")
                return self._items(
                    element, count, lambda size: read(address, size), read, budget
                )

            return slice_value
        if name.startswith("Vec<"):
            length_at = field_at(kind, "len")[0]
            pointer_at = field_at(kind, "buf.inner.ptr")[0]
            element = type_parameter(kind, "T")

            def vector(data: bytes, read: Read, budget: list[int]) -> dict:
                address = struct.unpack_from("Q", data, pointer_at)[0]
                count = struct.unpack_from("Q", data, length_at)[0]
                return self._items(
                    element, count, lambda size: read(address, size), read, budget
                )

            return vector
        if name in ("String", "PathBuf", "OsString"):
            place, holder = 0, kind
            while not text(holder, "DW_AT_name").startswith("Vec<"):
                _, offset, holder = members(holder)[0]
                place += offset
            pointer_at = place + field_at(holder, "buf.inner.ptr")[0]
            length_at = place + field_at(holder, "len")[0]

            def owned_text(data: bytes, read: Read, budget: list[int]) -> dict:
                address = struct.unpack_from("Q", data, pointer_at)[0]
                count = struct.unpack_from("Q", data, length_at)[0]
                return string(read(address, count).decode() if count else "")

            return owned_text
        if name.startswith("HashMap<"):
            return self._hash_map_decoder(kind)
        if name.startswith("BTreeMap<"):
            return self._tree_map_decoder(kind)
        if any(child.tag == "DW_TAG_variant_part" for child in kind.iter_children()):
            return lambda data, read, budget: self._enum(kind, name, data, read, budget)

        def structure(data: bytes, read: Read, budget: list[int]) -> dict:
            values = [
                (field_name, self._part(inner, data[offset:], read, budget))
                for field_name, offset, inner in own
            ]
            if name == "()":
                return {"type": "NoneType", "value": None}
            if all(re.fullmatch(r"__\d+", field_name) for field_name in names):
                if len(values) == 1 and not name.startswith("("):
                    return values[0][1]  # 1 つの値を包んだだけの型
                return sequence([value for _, value in values])
            return row(values)

        return structure

    def _variant_of(self, kind, data: bytes) -> tuple[str, Any, int]:
        """enum の値 data の、名前、中身の型、中身の位置。"""
        part = next(c for c in kind.iter_children() if c.tag == "DW_TAG_variant_part")
        variants = [c for c in part.iter_children() if c.tag == "DW_TAG_variant"]
        chosen = variants[0] if len(variants) == 1 else None
        if "DW_AT_discr" in part.attributes:
            mark = part.get_DIE_from_attribute("DW_AT_discr")
            size, place = (
                size_of(type_of(mark)),
                number(mark, "DW_AT_data_member_location"),
            )
            found = int.from_bytes(data[place : place + size], "little")
            # 印の値の書かれていない variant は、ほかのどれでもないとき
            chosen = next(
                (
                    variant
                    for variant in variants
                    if "DW_AT_discr_value" in variant.attributes
                    and number(variant, "DW_AT_discr_value") % (1 << 8 * size) == found
                ),
                None,
            ) or next(
                (v for v in variants if "DW_AT_discr_value" not in v.attributes), None
            )
        if chosen is None:
            raise Unreadable("enum のどれか分からない")
        member = next(c for c in chosen.iter_children() if c.tag == "DW_TAG_member")
        return (
            text(member, "DW_AT_name"),
            type_of(member),
            number(member, "DW_AT_data_member_location"),
        )

    def _enum(self, kind, name: str, data: bytes, read: Read, budget) -> dict:
        variant, inner, place = self._variant_of(kind, data)
        fields = [
            (field_name, self._part(field_kind, data[place + offset :], read, budget))
            for field_name, offset, field_kind in members(inner)
        ]
        if name.startswith("Option<") and variant == "None":
            return {"type": "NoneType", "value": None}
        if (name.startswith("Option<") and variant == "Some") or (
            name.startswith("Result<") and variant == "Ok"
        ):
            return fields[0][1]
        if not fields:
            return string(variant)
        # 名前と中身の組にすると、その並びが、表の 1 行と見分けられないので、項目が 1 つの行にする
        if not all(re.fullmatch(r"__\d+", field_name) for field_name, _ in fields):
            return row([(variant, row(fields))])
        values = [value for _, value in fields]
        return row([(variant, values[0] if len(values) == 1 else sequence(values))])

    @staticmethod
    def _table(pairs: list[tuple[dict, dict]]) -> dict:
        """鍵と値の表。並ぶ順は実行ごとに変わるので、鍵の順にする。"""
        ordered = sorted(
            pairs, key=lambda pair: json.dumps(pair[0], ensure_ascii=False)
        )
        return sequence([sequence([key, value]) for key, value in ordered])

    def _hash_map_decoder(self, kind) -> Callable[..., dict]:
        """hashbrown の表。印の並び（ctrl）の手前に、要素が逆順に並ぶ。"""
        place, table = field_at(kind, "base.table")
        at = {
            name: place + field_at(table, f"table.{name}")[0]
            for name in ("ctrl", "bucket_mask", "items")
        }
        element = type_parameter(table, "T")
        (_, key_at, key), (_, value_at, value) = members(element)
        size = size_of(element)

        def hash_map(data: bytes, read: Read, budget: list[int]) -> dict:
            control, mask, items = (
                struct.unpack_from("Q", data, at[name])[0]
                for name in ("ctrl", "bucket_mask", "items")
            )
            budget[0] -= items
            if budget[0] < 0:
                raise Unreadable("要素が多すぎる")
            pairs = []
            for index, used in enumerate(read(control, mask + 1) if items else b""):
                if used < 0x80:
                    pair = read(control - (index + 1) * size, size)
                    pairs.append(
                        (
                            self._part(key, pair[key_at:], read, budget),
                            self._part(value, pair[value_at:], read, budget),
                        )
                    )
            return self._table(pairs)

        return hash_map

    def _tree_map_decoder(self, kind) -> Callable[..., dict]:
        """標準ライブラリの B 木。節ごとに、鍵と値が並び、葉でなければ、その後に子の場所が並ぶ。"""
        root_at, root = field_at(kind, "root")
        part = next(c for c in root.iter_children() if c.tag == "DW_TAG_variant_part")
        some = next(
            member
            for variant in part.iter_children()
            if variant.tag == "DW_TAG_variant"
            for member in variant.iter_children()
            if text(member, "DW_AT_name") == "Some"
        )
        reference = members(type_of(some))[0][2]
        height_at = root_at + field_at(reference, "height")[0]
        node_at = root_at + field_at(reference, "node")[0]
        length_at = field_at(kind, "length")[0]
        leaf = type_of(field_at(reference, "node.pointer")[1])
        at = {name: offset for name, offset, _ in members(leaf)}
        key, value = type_parameter(kind, "K"), type_parameter(kind, "V")

        def pairs_of(
            address: int, height: int, read: Read, budget: list[int]
        ) -> Iterator[tuple[dict, dict]]:
            node = read(address, size_of(leaf))
            count = struct.unpack_from("H", node, at["len"])[0]
            for index in range(count):
                yield (
                    self._part(
                        key, node[at["keys"] + index * size_of(key) :], read, budget
                    ),
                    self._part(
                        value, node[at["vals"] + index * size_of(value) :], read, budget
                    ),
                )
            if height:
                children = read(address + size_of(leaf), 8 * (count + 1))
                for child in struct.unpack(f"{count + 1}Q", children):
                    yield from pairs_of(child, height - 1, read, budget)

        def tree_map(data: bytes, read: Read, budget: list[int]) -> dict:
            length = struct.unpack_from("Q", data, length_at)[0]
            budget[0] -= length
            if budget[0] < 0:
                raise Unreadable("要素が多すぎる")
            if not length:
                return self._table([])
            address, height = (
                struct.unpack_from("Q", data, place)[0]
                for place in (node_at, height_at)
            )
            return self._table(list(pairs_of(address, height, read, budget)))

        return tree_map
