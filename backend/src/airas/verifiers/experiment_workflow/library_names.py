"""実験の環境の Python で動かす。ライブラリでの名前（torch.nn.Linear など）が、その環境にあるかを調べる。

使い方: <実験の Python> library_names.py '["numpy.load", "torch.nn.Linear"]'
"""

import ctypes
import importlib
import json
import sys
import sysconfig
from pathlib import Path

# uv が入れた Python では、拡張（libroadrunner など）が libpython を見つけられずに import に失敗することがあるので、先に読み込む
libpython = (
    Path(sysconfig.get_config_var("LIBDIR") or "")
    / f"libpython{sysconfig.get_python_version()}.so.1.0"
)
if libpython.exists():
    ctypes.CDLL(str(libpython), mode=ctypes.RTLD_GLOBAL)


def find(name: str):
    """名前を、ライブラリから取り出す。モジュールとして読める所まで読み、残りは、属性としてたどる。"""
    parts = name.split(".")
    for split in range(len(parts), 0, -1):
        try:
            found = importlib.import_module(".".join(parts[:split]))
        except ImportError:
            continue
        for attribute in parts[split:]:
            found = getattr(found, attribute)
        return found
    raise ImportError(name)


results = []
for name in json.loads(sys.argv[1]):
    try:
        results.append({"name": name, "found": True, "kind": type(find(name)).__name__})
    except Exception as error:  # 見つからない理由（import の失敗など）も残す
        results.append(
            {
                "name": name,
                "found": False,
                "kind": None,
                "error": f"{type(error).__name__}: {error}",
            }
        )
print(json.dumps(results))
