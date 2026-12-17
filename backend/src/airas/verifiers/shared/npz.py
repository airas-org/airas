"""npz のファイル（配列を名前ごとに入れた zip）を、numpy を使わずに読み書きする。

記録と検証は、実験の環境（numpy）の外で行うので、ここで形式を直接扱う。
"""

import ast
import io
import zipfile

MAGIC = b"\x93NUMPY"


def read_arrays(source) -> dict[str, tuple[list[int], str, bytes]]:
    """配列の名前ごとの、(形, 型の表記, 値を行の順に並べたバイト列)。source は、パスか、ファイルの中身。"""
    arrays = {}
    with zipfile.ZipFile(
        io.BytesIO(source) if isinstance(source, bytes) else source
    ) as archive:
        for member in archive.namelist():
            data = archive.read(member)
            if data[:6] != MAGIC:
                raise ValueError(f"{member} は、npy の形式ではない")
            # 版 1 はヘッダの長さが 2 バイト、版 2 以降は 4 バイト
            length_size = 2 if data[6] == 1 else 4
            start = 8 + length_size
            header_length = int.from_bytes(data[8:start], "little")
            header = ast.literal_eval(
                data[start : start + header_length].decode("latin1")
            )
            if header["fortran_order"]:
                raise ValueError(f"{member} は、列の順に並んでいる")
            arrays[member.removesuffix(".npy")] = (
                list(header["shape"]),
                header["descr"],
                data[start + header_length :],
            )
    return arrays


def write_arrays(path, arrays: dict[str, tuple[list[int], str, bytes]]) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as archive:
        for key, (shape, descr, data) in arrays.items():
            header = repr(
                {"descr": descr, "fortran_order": False, "shape": tuple(shape)}
            )
            # ヘッダの終わりまでの長さを、64 バイトの倍数にそろえる
            header += " " * (-(10 + len(header) + 1) % 64) + "\n"
            archive.writestr(
                key + ".npy",
                MAGIC
                + b"\x01\x00"
                + len(header).to_bytes(2, "little")
                + header.encode("latin1")
                + data,
            )
