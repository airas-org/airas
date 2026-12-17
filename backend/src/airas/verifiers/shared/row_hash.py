"""行のハッシュ値。書く側（実験の実行）と読む側（記録の組み立て、agent のログの検証）が、同じ取り方で比べる。"""

import hashlib
import json
import struct

STRUCT_FORMATS = {
    "|u1": "B",
    "|i1": "b",
    "<i2": "h",
    "<i4": "i",
    "<i8": "q",
    "<u2": "H",
    "<u4": "I",
    "<u8": "Q",
    "<f4": "f",
    "<f8": "d",
}


def row_sha256(values: list) -> str:
    """表の 1 行の値（列の順）を、決まった形の JSON に直したものの SHA-256。実験コードが返した行と、同じ取り方で比べる。"""
    return hashlib.sha256(
        json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def canonical_row(numbers) -> str:
    """行の値を、書き方に依らない形にする。0 と 0.0 は、同じになる。"""
    return ",".join(format(float(number), "g") for number in numbers)


def row_sha256s(shape: list[int], descr: str, data: bytes) -> list[str]:
    """配列の、行ごとのハッシュ値。行は、最初の次元の 1 件を、1 行に並べたもの。"""
    width = 1
    for size in shape[1:]:
        width *= size
    values = struct.unpack(
        f"<{len(data) // struct.calcsize(STRUCT_FORMATS[descr])}{STRUCT_FORMATS[descr]}",
        data,
    )
    return [
        hashlib.sha256(
            canonical_row(values[start : start + width]).encode()
        ).hexdigest()
        for start in range(0, len(values), width)
    ]
