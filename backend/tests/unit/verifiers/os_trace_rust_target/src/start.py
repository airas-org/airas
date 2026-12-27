"""見られる側の、Python の部分。Rust のプログラムを起動する。"""

import subprocess
import sys


def start_rust(program, count):
    subprocess.run([program, "work", str(count)], check=True)
    return count


start_rust(sys.argv[1], 5)
