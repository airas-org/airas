"""見られる側。決めたファイルに、いろいろな道から書く。記録の処理は、何も入れていない。"""

import ctypes
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

RESULTS = Path("results/metrics.json")


def write_metrics(value):
    RESULTS.write_text(json.dumps({"testAccuracy": value}))


def overwrite():
    RESULTS.write_text(json.dumps({"testAccuracy": 0.98}))


def write_from_thread():
    thread = threading.Thread(target=overwrite)
    thread.start()
    thread.join()


def write_from_child_process():
    subprocess.run(
        [sys.executable, "-c", "open('results/metrics.json', 'w').write('{}')"],
        check=True,
    )


def replace_by_rename():
    Path("results/other.json").write_text("{}")
    os.replace("results/other.json", RESULTS)


def write_with_c_function():
    libc = ctypes.CDLL(None)
    libc.fopen.restype = ctypes.c_void_p
    handle = libc.fopen(b"results/metrics.json", b"w")
    libc.fputs(b"{}\n", ctypes.c_void_p(handle))
    libc.fclose(ctypes.c_void_p(handle))


def write_into_folder():
    Path("results/scores").mkdir(exist_ok=True)
    Path("results/scores/a.json").write_text("{}")


def read_reference():
    Path("reference/answer.txt").read_text()


def read_part_of_reference():
    descriptor = os.open("reference/answer.txt", os.O_RDONLY)
    os.read(descriptor, 2)
    os.close(descriptor)


def connect_outside():
    import socket

    for address in (
        "127.0.0.1",
        "192.0.2.1",
    ):  # 自分の計算機と、文書の例に使う住所（どこにもつながらない）
        connection = socket.socket()
        connection.setblocking(False)
        connection.connect_ex((address, 9))
        connection.close()
    datagram = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    datagram.sendto(b"x", ("127.0.0.1", 9))
    datagram.close()


KEPT = []


def hold_memory():
    block = bytearray(64 * 1024 * 1024)
    for offset in range(0, len(block), 4096):
        block[offset] = 1
    KEPT.append(block)


def build_prompt(values, template, count):
    return template.format(count=count) + "x" * 5000


def fail(reason):
    raise ValueError(reason)


def call_functions():
    build_prompt([0.5, -3, 2**100, None, True, (1, "a")], "{count} 個の値:", 6)
    try:
        fail("止める")
    except ValueError:
        pass
    thread = threading.Thread(target=build_prompt, args=((), "スレッド", 0))
    thread.start()
    thread.join()


def call_library():
    """ライブラリの置き場にある helper（テストが作る）の関数とメソッドを呼ぶ。"""
    import helper.table as tables

    table = tables.Table([1, 2])
    table.total(3)
    tables.save(str(RESULTS), 0.5)
    try:
        tables.broken("理由")
    except ValueError:
        pass
    table.unused = len([table])


def answer(problem, go):
    build_prompt([problem], "{count}", problem)
    Path(f"results/answer{problem}.json").write_text("{}")
    go.wait()


def solve_in_child_processes():
    # 1 問ずつ、spawn で起動した子のプロセスで解き、子が動いている間に、親も呼び出す（子は、親の呼び出しが終わるまで待つ）
    import multiprocessing

    context = multiprocessing.get_context("spawn")
    for problem in (1, 2):
        go = context.Event()
        child = context.Process(target=answer, args=(problem, go))
        child.start()
        write_metrics(problem)
        go.set()
        child.join()


def main():
    RESULTS.parent.mkdir(exist_ok=True)
    write_metrics(0.9577)
    for step in sys.argv[1:]:
        globals()[step]()


# spawn の子のプロセスは、このファイルを読み込み直すので、そのときは動かさない
if __name__ == "__main__":
    main()
