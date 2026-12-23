"""宣言したデータセットを、実験が読む場所に用意し、チェックサムと行のハッシュを記録する。試運転では合成のデータを置く。"""

import ast
import hashlib
import io
import math
import random
import urllib.request
import zipfile
from pathlib import Path

from airas.verification._shared.row_hash import row_sha256, row_sha256s

# npy の型の表記と、記録の処理が書く型の名前（numpy の dtype の名前）
NUMPY_TYPE_NAMES = {
    "|u1": "uint8",
    "|i1": "int8",
    "<i4": "int32",
    "<i8": "int64",
    "<f4": "float32",
    "<f8": "float64",
}


def prepare_dataset(dataset: dict, mode: str) -> dict:
    return (_prepare_parquet if dataset.get("kind") == "parquet" else _prepare_npz)(
        dataset, mode
    )


# 正解の行として照合に使う、行の長さの下限（短い行は、たまたま一致する）
MINIMUM_TEST_LINE_LENGTH = 20


def _prepare_parquet(dataset: dict, mode: str) -> dict:
    """表のファイル（parquet）を取得し、行ごとに、列の中身をファイルに書き分ける。正解の列は、実験の入力とは別の場所に書く。

    files は、列、ファイルの名前、書く場所（places。その下の <行の名前>/<ファイルの名前> に書く）、正解か（test）。
    試運転では、研究リポジトリに置いた合成の表（sanity の file）を使う（本番のデータで先に実験しないため）。"""
    import pyarrow.parquet as parquet

    path = Path(dataset["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    if mode == "sanity":
        path.write_bytes(Path(dataset["sanity"]["file"]).read_bytes())
        location = f"sanity:{dataset['name']}"
    else:
        location = dataset["location"]
        path.write_bytes(urllib.request.urlopen(location).read())
    table = parquet.read_table(path)
    instances = table.column(dataset["instance_column"]).to_pylist()
    test_lines = set()
    for row, instance in enumerate(instances):
        contents = {}
        for file in dataset["files"]:
            contents[file["name"]] = table.column(file["column"])[row].as_py()
            for place in file["places"]:
                target = Path(place) / instance / file["name"]
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(contents[file["name"]], encoding="utf-8")
        # 正解のファイルの行のうち、正解でないファイルに無い行。agent のログと、LLM への入力の照合に使う
        given = {
            line.strip()
            for file in dataset["files"]
            if not file.get("test")
            for line in contents[file["name"]].splitlines()
        }
        test_lines |= {
            line.strip()
            for file in dataset["files"]
            if file.get("test")
            for line in contents[file["name"]].splitlines()
            if len(line.strip()) >= MINIMUM_TEST_LINE_LENGTH
            and line.strip() not in given
        }
    return {
        "name": dataset["name"],
        "location": location,
        "checksum": hashlib.sha256(path.read_bytes()).hexdigest(),
        "kind": "table",
        "fields": [
            {
                "name": field.name,
                "type": str(field.type),
                "count": table.num_rows,
                "shape": [],
            }
            for field in table.schema
        ],
        "path": str(path),
        "folder": str(path.parent),
        "rows": [row_sha256(list(row.values())) for row in table.to_pylist()],
        "testLineSha256s": sorted(
            hashlib.sha256(line.encode()).hexdigest() for line in test_lines
        ),
    }


def _prepare_npz(dataset: dict, mode: str) -> dict:
    """データのファイル（npz）を、実験が読む場所に用意する。試運転では、乱数の配列を書く（本番のデータで先に実験しないため）。

    rows は、arrays に書いた順の、配列ごとの値のバイト列の SHA-256（実験コードが返す配列と、同じ取り方で比べる）。"""
    path = Path(dataset["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    if mode == "sanity":
        generator = random.Random(0)
        arrays = {}
        for array in dataset["sanity"]:
            count = math.prod(array["shape"])
            # ラベル（1 次元）は 0〜9、画像は 0〜255
            data = (
                bytes(generator.randrange(10) for _ in range(count))
                if len(array["shape"]) == 1
                else generator.randbytes(count)
            )
            arrays[array["key"]] = (array["shape"], "|u1", data)
        write_arrays(path, arrays)
        location = f"sanity:{dataset['name']}"
    else:
        location = dataset["location"]
        path.write_bytes(
            urllib.request.urlopen(location).read()
            if "://" in location
            else Path(location).read_bytes()
        )
    arrays = read_arrays(path)
    # テストデータの、行ごとのハッシュ値。agent のログの照合に使う。1 件が 1 つの値だけの配列（ラベル）は、行として短すぎるので、取らない
    test_rows = sorted(
        {
            row
            for key in dataset["test_arrays"]
            if len(arrays[key][0]) >= 2
            for row in row_sha256s(*arrays[key])
        }
    )
    # 項目は、ファイルの中の配列。名前、型、件数（最初の次元）、1 件の形（残りの次元）
    return {
        "name": dataset["name"],
        "location": location,
        "checksum": hashlib.sha256(path.read_bytes()).hexdigest(),
        "kind": "arrays",
        "fields": [
            {
                "name": key,
                "type": NUMPY_TYPE_NAMES.get(arrays[key][1], arrays[key][1]),
                "count": arrays[key][0][0],
                "shape": arrays[key][0][1:],
            }
            for key in sorted(arrays)
        ],
        "path": str(path),
        "folder": str(path.parent),
        "rows": [
            hashlib.sha256(arrays[key][2]).hexdigest() for key in dataset["arrays"]
        ],
        "testRowSha256s": test_rows,
    }


# npz（配列を名前ごとに入れた zip）は、numpy を使わずに読み書きする。記録は、実験の環境（numpy）の外で行う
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
