"""ほかのプロセスを止め、レジスタとメモリを読み書きする道具（Linux の ptrace と /proc）。x86_64 と aarch64 で動く。"""

import ctypes
import functools
import os
import re
import signal
import struct
from collections import Counter
from pathlib import Path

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
PTRACE_GETEVENTMSG, PTRACE_GETFPREGS = 0x4201, 14
# 頼みごとの停止を見分ける印、スレッドと子プロセスを追う、終わる直前に止める、見張り役が終わったら相手も終わらせる
OPTIONS = 0x1 | 0x2 | 0x4 | 0x8 | 0x10 | 0x40 | 0x100000
WAIT_ALL = 0x40000000
PR_SET_PTRACER, ANY_PROCESS = 0x59616D61, (1 << 64) - 1

MACHINE = os.uname().machine
BREAKPOINT = {"x86_64": b"\xcc", "aarch64": bytes.fromhex("000020d4")}[
    MACHINE
]  # int3、brk #0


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


def set_place(registers, place: int) -> None:
    """次に行う命令の場所を変える。"""
    if MACHINE == "x86_64":
        registers.rip = place
    else:
        registers.pc = place


def stack_pointer(registers) -> int:
    return registers.rsp if MACHINE == "x86_64" else registers.sp


def numbered_register(registers, number: int) -> int:
    """デバッグ情報（DWARF）での番号のレジスタ。"""
    if MACHINE == "x86_64":
        names = "rax rdx rcx rbx rsi rdi rbp rsp r8 r9 r10 r11 r12 r13 r14 r15"
        return getattr(registers, names.split()[number])
    return registers.sp if number == 31 else registers.x[number]


def entry_state(thread: int, registers) -> tuple[int, int, int]:
    """関数の最初の命令で止まっているときの、戻り先、戻った後のスタックの位置、レジスタに入らない戻り値を置く場所。"""
    if MACHINE == "x86_64":
        return read_word(thread, registers.rsp), registers.rsp + 8, registers.rdi
    return registers.x[30], registers.sp, registers.x[8]


def result_registers(thread: int, registers) -> tuple[bytes, bytes]:
    """戻り値の入るレジスタ。整数の 2 つ（8 バイトずつ）と、小数の 2 つ（16 バイトずつ）。"""
    buffer = ctypes.create_string_buffer(528)
    if MACHINE == "x86_64":
        libc.ptrace(PTRACE_GETFPREGS, thread, None, buffer)
        return struct.pack("QQ", registers.rax, registers.rdx), buffer.raw[160:192]
    vector = IoVector(ctypes.cast(buffer, ctypes.c_void_p), ctypes.sizeof(buffer))
    libc.ptrace(
        PTRACE_GETREGSET, thread, ctypes.c_void_p(2), ctypes.byref(vector)
    )  # 2 は、小数のレジスタの組
    return struct.pack("QQ", registers.x[0], registers.x[1]), buffer.raw[:32]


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


def link(path: str) -> str:
    try:
        return os.readlink(path)
    except OSError:
        return ""


@functools.cache
def process_of(thread: int) -> int:
    """スレッドの属するプロセス。"""
    return int(
        re.search(
            r"^Tgid:\s+(\d+)", Path(f"/proc/{thread}/status").read_text(), re.M
        ).group(1)
    )


class Stops:
    """相手のスレッドの停止を受け取り、進める。どのスレッドが動いているかを覚えていて、1 つだけを進められる。"""

    def __init__(self) -> None:
        self.running: set[int] = set()
        self.ending: set[int] = set()
        # 1 つだけを進めている間に届いた、ほかのスレッドの停止。後で wait が返す
        self.postponed: list[tuple[int, int]] = []
        # スレッド → こちらが止めるために送った SIGSTOP のうち、まだ届いていない数
        self.requested: Counter[int] = Counter()

    def wait(self) -> tuple[int, int]:
        """次の停止（か終了）の、スレッドと状態。"""
        while True:
            thread, status = (
                self.postponed.pop(0) if self.postponed else os.waitpid(-1, WAIT_ALL)
            )
            self.running.discard(thread)
            if self._is_requested(thread, status):
                self.resume(thread)
                continue
            if status >> 16 == PTRACE_EVENT_EXIT:
                self.ending.add(thread)
            return thread, status

    def resume(self, thread: int, deliver: int = 0) -> None:
        libc.ptrace(PTRACE_SYSCALL, thread, None, ctypes.c_void_p(deliver))
        # 終わる途中のスレッドは、もう命令を進めず、止めても知らせが来ないことがある
        if thread not in self.ending:
            self.running.add(thread)

    def step_over(self, thread: int, registers, place: int, original: bytes) -> int:
        """印の下の命令（original）を元に戻して 1 つ進め、印を付け直す。返すのは、その間に届いた、相手に渡すシグナル（無ければ 0）。

        印の無い間に、ほかのスレッドがそこを素通りしないように、同じプロセスのほかのスレッドを止めておく。"""
        process, deliver = process_of(thread), 0
        held = [
            other
            for other in list(self.running)
            if process_of(other) == process and self._hold(process, other)
        ]
        write_bytes(thread, place, original)
        set_place(registers, place)
        set_registers(thread, registers)
        while True:
            libc.ptrace(PTRACE_SINGLESTEP, thread, None, None)
            _, status = os.waitpid(thread, WAIT_ALL)
            if self._is_requested(thread, status):
                continue
            if not os.WIFSTOPPED(status):
                self.postponed.append((thread, status))
                break
            if os.WSTOPSIG(status) == signal.SIGTRAP:
                break
            deliver = os.WSTOPSIG(status)
            if deliver in (signal.SIGSEGV, signal.SIGBUS, signal.SIGFPE, signal.SIGILL):
                break  # この命令が起こしたもの。もう一度進めても、同じになる
        write_bytes(thread, place, BREAKPOINT)
        for other in held:
            self.resume(other)
        return deliver

    def _is_requested(self, thread: int, status: int) -> bool:
        """こちらが止めるために送った SIGSTOP か。"""
        if (
            self.requested[thread]
            and os.WIFSTOPPED(status)
            and os.WSTOPSIG(status) == signal.SIGSTOP
        ):
            self.requested[thread] -= 1
            return True
        return False

    def _hold(self, process: int, thread: int) -> bool:
        """動いているスレッドを止める。先にほかの理由で止まったら（終わっていたら）、それは後で wait が返す。"""
        self.running.discard(thread)
        if libc.tgkill(process, thread, signal.SIGSTOP):
            return False
        self.requested[thread] += 1
        _, status = os.waitpid(thread, WAIT_ALL)
        if self._is_requested(thread, status):
            return True
        self.postponed.append((thread, status))
        return False
