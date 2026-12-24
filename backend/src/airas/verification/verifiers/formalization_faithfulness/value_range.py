"""値の範囲の検証。仕様 S の入力と出力の範囲と、実験コードの関数の @validate_call と、注釈の Annotated の Field を、突き合わせる。

比べるのは、Field で書ける形（数の上下、空でないこと）だけ。カスタムバリデータが要る形（配列の形や要素、自前の述語）と、
引数どうしの関係は、見ない。見なかった条件は、notChecked に並べる。
"""

import ast
from fractions import Fraction

from airas.verification._shared import declared_specification
from airas.verification.verifiers.formalization_faithfulness.types import (
    FAIL,
    PASS,
    type_names,
)

COMPARED = {"ge", "gt", "le", "lt", "min_length"}
# Field の欄のうち、範囲を狭めるのに、仕様の形と比べないもの。付いていれば fail にする
NOT_COMPARED = {
    "max_length",
    "multiple_of",
    "pattern",
    "strict",
    "allow_inf_nan",
    "max_digits",
    "decimal_places",
}
ANNOTATED = {"typing.Annotated", "typing_extensions.Annotated"}
RESULT = "返り値"


def _name(node: ast.expr, names: dict) -> str | None:
    """デコレータや注釈の頭の名前を、import の別名をほどいて読む（vc → pydantic.validate_call）。"""
    if isinstance(node, ast.Name):
        value = names.get(node.id, node.id)
        return value if isinstance(value, str) else None
    if isinstance(node, ast.Attribute):
        base = _name(node.value, names)
        return base and f"{base}.{node.attr}"
    return None


def _validates_return(
    function: ast.FunctionDef | ast.AsyncFunctionDef, names: dict
) -> bool:
    """関数に @validate_call(validate_return=True) が付いているか。"""
    return any(
        isinstance(decorator, ast.Call)
        and _name(decorator.func, names) == "pydantic.validate_call"
        and any(
            keyword.arg == "validate_return"
            and isinstance(keyword.value, ast.Constant)
            and keyword.value.value is True
            for keyword in decorator.keywords
        )
        for decorator in function.decorator_list
    )


def _number(text: str) -> Fraction | None:
    """Lean が出した境界（"0"、"0.5"、"1 / 2"、"-1"）。数でなければ None。"""
    try:
        return Fraction(text.replace(" ", ""))
    except (ValueError, ZeroDivisionError):
        return None


def _literal(node: ast.expr) -> Fraction | None:
    """Field の欄の値。数の字面（-1、0.5 など）でなければ None。"""
    try:
        value = ast.literal_eval(node)
    except ValueError:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return Fraction(repr(value)) if isinstance(value, float) else Fraction(value)


def code_bounds(annotation: ast.expr | None, names: dict) -> tuple[set, list[str]]:
    """注釈の Annotated の中の Field から、比べる欄（(欄, 値) の集まり）と、比べられない欄を読む。"""
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        annotation = ast.parse(annotation.value, mode="eval").body
    if not (
        isinstance(annotation, ast.Subscript)
        and _name(annotation.value, names) in ANNOTATED
        and isinstance(annotation.slice, ast.Tuple)
    ):
        return set(), []
    bounds, unknown = set(), []
    for item in annotation.slice.elts[1:]:
        # Field のほか（AfterValidator など）は、カスタムバリデータ。見ない
        if not (
            isinstance(item, ast.Call) and _name(item.func, names) == "pydantic.Field"
        ):
            continue
        for keyword in item.keywords:
            value = _literal(keyword.value) if keyword.arg in COMPARED else None
            if value is not None:
                bounds.add((keyword.arg, value))
            elif keyword.arg in COMPARED | NOT_COMPARED:
                unknown.append(ast.unparse(keyword))
    return bounds, unknown


def _show(bounds: set) -> str:
    return ", ".join(f"{kind}={value}" for kind, value in sorted(bounds)) or "なし"


def compare_ranges(
    ranges: dict, source: str, function_name: str, inputs: list[str]
) -> dict:
    """仕様の範囲の条件（Lean が出したもの）と、関数の @validate_call と Field を突き合わせる。

    inputs は、仕様の入力（の組）に当たる引数の名前を、順に並べたもの。"""
    tree = ast.parse(source)
    names = type_names(tree)
    function = next(
        (
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
            and node.name == function_name
        ),
        None,
    )
    if function is None:
        return {
            "verdict": FAIL,
            "reason": f"関数 {function_name} が無い",
            "notChecked": [],
        }
    if "error" in ranges:
        return {
            "verdict": FAIL,
            "reason": f"Lean で、仕様の範囲を読めない（{ranges['error']}）",
            "notChecked": [],
        }
    wanted: dict[str, set] = {name: set() for name in inputs + [RESULT]}
    not_checked = []
    for section, conditions in (
        ("input", ranges["input"]),
        ("output", ranges["output"]),
    ):
        for condition in conditions:
            arguments = condition["arguments"]
            bounds = {
                (bound["kind"], _number(bound["bound"]))
                for bound in condition.get("bounds", [])
            }
            if len(arguments) > 1:
                why = "引数どうしの関係"
            elif not arguments:
                why = "引数を含まない"
            elif "bounds" not in condition:
                why = "カスタムバリデータが要る"
            elif any(value is None for _, value in bounds):
                why = "境界が数でない"
            else:
                wanted[arguments[0] if section == "input" else RESULT] |= bounds
                continue
            # Lean の表示は、長いと改行が入る。1 行にする
            not_checked.append(f"{' '.join(condition['text'].split())}（{why}）")
    parameters = {
        argument.arg: argument.annotation
        for argument in function.args.posonlyargs
        + function.args.args
        + function.args.kwonlyargs
    }
    reasons = (
        []
        if _validates_return(function, names)
        else ["@validate_call(validate_return=True) が付いていない"]
    )
    for name, bounds in wanted.items():
        if name != RESULT and name not in parameters:
            reasons.append(f"関数に、引数 {name} が無い")
            continue
        found, unknown = code_bounds(
            function.returns if name == RESULT else parameters[name], names
        )
        if found != bounds:
            reasons.append(f"{name}: 仕様は {_show(bounds)}、コードは {_show(found)}")
        if unknown:
            reasons.append(f"{name}: 比べない Field の欄 {', '.join(unknown)}")
    return {
        "verdict": FAIL if reasons else PASS,
        "reason": "。".join(reasons),
        "notChecked": not_checked,
    }


def range_check(sources: dict[str, str | None], specification_name: str) -> dict:
    """値の範囲の検証の結果。verdict は、pass か fail。reason は、fail のときの理由。notChecked は、見なかった仕様の条件と、その訳。

    実験コードは、宣言した commit のものを読む。仕様の入力に当たる引数の名前は、仕様の location の inputs から読む。"""
    code, source = declared_specification.declared_code(sources, specification_name)
    return compare_ranges(
        declared_specification.ranges()[specification_name],
        source,
        code["name"],
        code["inputs"],
    )
