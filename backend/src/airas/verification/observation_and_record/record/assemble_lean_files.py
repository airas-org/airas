"""記録を、Lean の値として書き出す。型は、ML研究の信頼性条件の構造体の定義から読む。

Lean のファイルは 3 つ。Observations.lean は、記録の組み立ての欄（CHECK_FIELDS の外）。Checks.lean は、検証器の結果の欄。
Values.lean は、2 つから Values.record を組むだけ。研究の lakefile.toml には、Observations、Checks、Values の lean_lib が要る。
"""

import json
import re
from fractions import Fraction

from airas.verification.constants import (
    CHECK_FIELDS,
    CHECKS_LEAN,
    OBSERVATIONS_LEAN,
    RELIABILITY_CONDITIONS,
    VALUES,
    VALUES_ERRORS,
    VALUES_LEAN,
)


def lean_structures() -> dict[str, list[tuple[str, str]]]:
    """ML研究の信頼性条件の、構造体の欄の名前と型（宣言の順）。"""
    structures: dict[str, list[tuple[str, str]]] = {}
    current: list[tuple[str, str]] | None = None
    for line in (
        (RELIABILITY_CONDITIONS / "MlReliabilityConditions" / "Types.lean")
        .read_text(encoding="utf-8")
        .splitlines()
    ):
        if match := re.match(r"structure (\w+) where$", line):
            current = structures.setdefault(match.group(1), [])
        elif current is not None and (match := re.match(r"  (\w+) : (.+)$", line)):
            current.append((match.group(1), match.group(2).strip()))
        else:
            current = None
    return structures


STRUCTURES = lean_structures()


def _split(type_: str, separator: str) -> list[str]:
    """型の文字を、一番外の separator で分ける（括弧の中は分けない）。"""
    parts, depth, start, index = [], 0, 0, 0
    while index < len(type_):
        if type_[index] == "(":
            depth += 1
        elif type_[index] == ")":
            depth -= 1
        elif depth == 0 and type_.startswith(separator, index):
            parts.append(type_[start:index])
            index += len(separator)
            start = index
            continue
        index += 1
    return parts + [type_[start:]]


def _unwrap(type_: str) -> str:
    """型の文字の全体を囲む括弧を外す。"""
    while type_.startswith("(") and type_.endswith(")"):
        depth = 0
        for index, character in enumerate(type_):
            depth += (character == "(") - (character == ")")
            if depth == 0 and index < len(type_) - 1:
                return type_
        type_ = type_[1:-1].strip()
    return type_


def lean_string(text: str) -> str:
    escaped = []
    for character in text:
        if character in '\\"':
            escaped.append("\\" + character)
        elif character == "\n":
            escaped.append("\\n")
        elif character == "\t":
            escaped.append("\\t")
        elif character == "\r":
            escaped.append("\\r")
        elif ord(character) < 0x20 or ord(character) == 0x7F:
            escaped.append(f"\\x{ord(character):02x}")
        else:
            escaped.append(character)
    return '"' + "".join(escaped) + '"'


LIST_CHUNK = 64
# 同じ値が何度も出る型（呼び出しの引数と戻り値、書いたファイルなど）。Values.lean では種類ごとに 1 回だけ定義し、名前で参照する
SHARED_TYPES = {"ObservedValue"}


def lean_literal(
    type_: str,
    value,
    parts: list[str] | None = None,
    shared: dict[str, str] | None = None,
) -> str:
    """Python の値を、型 type_ の Lean の式にする。

    parts を渡すと、長い並びの区切りを、それぞれ別の定義（def part<番号>）にして parts に足し、式はその名前をつなぐ。
    1 つの定義が大きいと、Lean のコンパイルが深く再帰して止まるので、記録の全体（Values.lean）はこの形で書く。
    shared も渡すと、SHARED_TYPES の型の値は、種類ごとに 1 回だけ別の定義（def observed<番号>）にして parts に足し、式はその名前にする。"""
    type_ = _unwrap(type_.strip())
    if type_ == "String":
        return lean_string(value)
    if type_ == "ℕ":
        return str(int(value))
    if type_ == "Bool":
        return "true" if value else "false"
    if type_ == "ℚ":
        fraction = Fraction(value)
        return f"({fraction.numerator} / {fraction.denominator} : ℚ)"
    # Lean の × は List や Option より弱く結びつく（List A × B は (List A) × B）ので、先に分ける
    if " × " in type_ and len(product := _split(type_, " × ")) > 1:
        return (
            "("
            + ", ".join(
                lean_literal(part_type, item, parts, shared)
                for part_type, item in zip(product, value, strict=False)
            )
            + ")"
        )
    if type_.startswith("Option "):
        return (
            "none"
            if value is None
            else f"(some {lean_literal(type_[len('Option ') :], value, parts, shared)})"
        )
    if type_.startswith("List "):
        inner = type_[len("List ") :]
        items = [lean_literal(inner, item, parts, shared) for item in value]
        # 長い並びの字面は、Lean の展開が深くなるので、短い並びをつなぐ。
        # ++ でつなぐと、左から写し直した途中の並びが評価の間残り、メモリが短い並びの数の 2 乗で増えるので、List.flatten でつなぐ
        chunks = [
            "[" + ", ".join(items[start : start + LIST_CHUNK]) + "]"
            for start in range(0, len(items), LIST_CHUNK)
        ] or ["[]"]
        if len(chunks) == 1:
            return chunks[0]
        if parts is not None:
            names = []
            for chunk in chunks:
                names.append(f"part{len(parts)}")
                parts.append(f"def {names[-1]} : List ({inner}) := {chunk}")
            chunks = names
        return "List.flatten [" + ", ".join(chunks) + "]"
    fields = STRUCTURES[type_]
    literal = (
        "{ "
        + ", ".join(
            f"{name} := {lean_literal(field_type, value[name], parts, shared)}"
            for name, field_type in fields
        )
        + " }"
    )
    if parts is None or shared is None or type_ not in SHARED_TYPES:
        return literal
    if literal not in shared:
        shared[literal] = f"observed{len(shared)}"
        parts.append(f"def {shared[literal]} : {type_} := {literal}")
    return shared[literal]


def _without_private(value):
    if isinstance(value, dict):
        return {
            key: _without_private(item)
            for key, item in value.items()
            if not key.startswith("_")
        }
    if isinstance(value, (list, tuple)):
        return [_without_private(item) for item in value]
    return value


def _lean_module(name: str, imports: list[str], definitions: list[str]) -> str:
    return "\n".join(
        [
            *(f"import {module}" for module in imports),
            "/-! 検証器から Lean に渡す記録。airas.verification verify が生成する。手で編集しない。 -/",
            "open MlReliabilityConditions",
            "set_option maxRecDepth 100000",
            "set_option maxHeartbeats 0",
            f"namespace {name}",
            "",
            *definitions,
            "",
            f"end {name}",
            "",
        ]
    )


def _definitions(
    fields: list[tuple[str, str]], values: dict, shared: dict[str, str]
) -> list[str]:
    """欄ごとの定義（def <欄> : <型> := ...）。長い並びの区切りと、観測した値は、その前に、別の定義として書く。"""
    parts: list[str] = []
    definitions = [
        f"def {name} : {type_} := {lean_literal(type_, values[name], parts, shared)}"
        for name, type_ in fields
    ]
    return parts + definitions


def observations_lean(record: dict, shared: dict[str, str]) -> str:
    """Observations.lean の中身。記録の組み立ての欄（CHECK_FIELDS の外）を、欄ごとに Observations.<欄> の定義にする。shared に、定義した観測した値を足す。"""
    fields = [
        (name, type_)
        for name, type_ in STRUCTURES["Record"]
        if name not in CHECK_FIELDS
    ]
    return _lean_module(
        "Observations",
        ["MlReliabilityConditions"],
        _definitions(fields, _without_private(record), shared),
    )


def checks_lean(record: dict, shared: dict[str, str]) -> str:
    """Checks.lean の中身。検証器の結果の欄（CHECK_FIELDS と mismatchedPromptCount）を、欄ごとに Checks.<欄> の定義にする。
    観測した値は、Observations.lean で定義したもの（shared）を、その名前で参照する。"""
    fields = [
        (name, type_) for name, type_ in STRUCTURES["Record"] if name in CHECK_FIELDS
    ] + [("mismatchedPromptCount", "ℕ")]
    values = _without_private(record) | {
        "mismatchedPromptCount": record["server"]["chatTemplateCheck"][
            "mismatchedPromptCount"
        ]
    }
    return _lean_module(
        "Checks", ["Observations"], _definitions(fields, values, shared)
    )


def values_lean() -> str:
    """Values.lean の中身。Observations と Checks の欄から、記録（Values.record）を組むだけ。"""
    fields = [
        f"{name} := {'Checks' if name in CHECK_FIELDS else 'Observations'}.{name}"
        for name, _ in STRUCTURES["Record"]
        if name != "server"
    ]
    fields.append(
        "server := { Observations.server with chatTemplateCheck := "
        "{ Observations.server.chatTemplateCheck with mismatchedPromptCount := Checks.mismatchedPromptCount } }"
    )
    return _lean_module(
        "Values",
        ["Observations", "Checks"],
        ["def record : Record := {", "  " + ",\n  ".join(fields), "}"],
    )


def write_observations(record: dict) -> dict[str, str]:
    """Observations.lean を書き、そこで定義した観測した値（字面 → 名前）を返す。Checks.lean は、同じ値を、その名前で参照する。"""
    shared: dict[str, str] = {}
    OBSERVATIONS_LEAN.write_text(observations_lean(record, shared), encoding="utf-8")
    return {literal: f"Observations.{name}" for literal, name in shared.items()}


def write_lean(record: dict, shared: dict[str, str]) -> None:
    """Checks.lean と Values.lean を書く。record は記録の全体（entrypoints/verify.py の merged の形）、shared は write_observations の返す値。"""
    CHECKS_LEAN.write_text(checks_lean(record, dict(shared)), encoding="utf-8")
    VALUES_LEAN.write_text(values_lean(), encoding="utf-8")


def write(record: dict, errors: dict[str, str], shared: dict[str, str]) -> None:
    write_lean(record, shared)
    VALUES.write_text(
        json.dumps(_without_private(record), ensure_ascii=False, indent=1, default=str)
        + "\n",
        encoding="utf-8",
    )
    VALUES_ERRORS.write_text(
        json.dumps(errors, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
