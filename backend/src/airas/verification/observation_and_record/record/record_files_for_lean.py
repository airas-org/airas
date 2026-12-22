"""記録（values.json の形）を、定理にするプログラム（verifiers/lean/ProveTree.lean の #recordTerm）が読むファイルに書く。

- record.json: 記録から、行の並び（rows の値、trainingChecks の epochRows の中身）を空にしたもの。鍵と、エポックの数は残す。
- rows<記録の rows の中の番号>.bin / .sizes: 値の鍵ごとの行。
- check<c>epoch<e>.bin / .sizes: 学習の呼び出し c のエポック e の入力の行。

行は、SHA-256 を数にしたものに元の位置を付け、数の小さい順に並べる（Lean の Row）。
.bin は 1 行 36 バイト（SHA-256 の 32 バイト、元の位置の 4 バイト）、.sizes は小分けごとの行の数（1 行に 1 つ）。
小分けの切り方は、Lean の確かめを軽くするための手がかりで、定理の正しさは切り方によらない。
"""

import json
from pathlib import Path

# 小分け 1 つの行の数
CHUNK = 1000


def training_data_rows(record: dict) -> tuple[int, int] | None:
    """学習の呼び出しが 1 つで、そのデータの鍵が、記録に行のある別々の 2 つのときの、2 つの鍵の、記録の rows の中の番号。ほかは None。
    この形のときだけ、2 つの鍵の行の小分けを、エポックの行の小分けに合わせて書く（エポックの行の照合の定理を、小分けごとに作れる）。"""
    checks = record["trainingChecks"]
    keys = [key for key, _ in record["rows"]]
    if len(checks) != 1 or len(checks[0]["data"]) != 2:
        return None
    x, y = checks[0]["data"]
    if x == y or x not in keys or y not in keys:
        return None
    return keys.index(x), keys.index(y)


def _sorted_rows(hashes: list[str]) -> list[tuple[int, int]]:
    return sorted((int(value, 16), position) for position, value in enumerate(hashes))


def _even_sizes(count: int) -> list[int]:
    return [min(CHUNK, count - start) for start in range(0, count, CHUNK)]


def _merged_sizes(
    x: list[tuple[int, int]], y: list[tuple[int, int]]
) -> tuple[list[int], list[int]]:
    """x と y を、数の小さい順に合わせ（同じ値なら x が先）、CHUNK 行ごとに、x と y から取った数。"""
    sizes_x, sizes_y = [], []
    i = j = 0
    while i < len(x) or j < len(y):
        took_x = took_y = 0
        while took_x + took_y < CHUNK and (i < len(x) or j < len(y)):
            if j == len(y) or (i < len(x) and x[i][0] <= y[j][0]):
                i += 1
                took_x += 1
            else:
                j += 1
                took_y += 1
        sizes_x.append(took_x)
        sizes_y.append(took_y)
    return sizes_x, sizes_y


def _write_rows(path: Path, rows: list[tuple[int, int]], sizes: list[int]) -> None:
    with open(f"{path}.bin", "wb") as sink:
        for value, position in rows:
            sink.write(value.to_bytes(32, "big") + position.to_bytes(4, "big"))
    Path(f"{path}.sizes").write_text(
        "".join(f"{size}\n" for size in sizes), encoding="utf-8"
    )


def write(record: dict, folder: Path) -> None:
    """記録 record を、フォルダ folder のファイルに書く。"""
    folder.mkdir(parents=True, exist_ok=True)
    rows = [_sorted_rows(hashes) for _, hashes in record["rows"]]
    sizes = [_even_sizes(len(value)) for value in rows]
    if (pair := training_data_rows(record)) is not None:
        x, y = pair
        sizes[x], sizes[y] = _merged_sizes(rows[x], rows[y])
    for index, value in enumerate(rows):
        _write_rows(folder / f"rows{index}", value, sizes[index])
    for c, check in enumerate(record["trainingChecks"]):
        for e, hashes in enumerate(check["epochRows"]):
            _write_rows(
                folder / f"check{c}epoch{e}",
                _sorted_rows(hashes),
                _even_sizes(len(hashes)),
            )
    without_rows = record | {
        "rows": [[key, []] for key, _ in record["rows"]],
        "trainingChecks": [
            check | {"epochRows": [[] for _ in check["epochRows"]]}
            for check in record["trainingChecks"]
        ],
    }
    (folder / "record.json").write_text(
        json.dumps(without_rows, ensure_ascii=False), encoding="utf-8"
    )
