"""型の検証。仕様 S の入力と出力の型と、実験コードの型注釈が、型の対応表で対応するかを見る。

仕様 S の型は、Lean が別名をほどいて出したもの（declared_specification.interfaces）。実験コードは、実行せずに、AST で注釈を読む。
規則は、型の対応表の「選んだ型」。判定は pass か fail。選んだ型なら pass。表と検証器の外に出るもの
（注釈が無い、Any、表に無い型、要素の型が決まらない注釈、読めない型）は、すべて fail。
仕様で定義した型（structure、列挙）は、同じファイルで class として定義していて、名前が一致すれば pass（欄は見ない）。
コードの中の型の別名（Images = UInt8[np.ndarray, "n 28 28"]）は、中身に置き換えてから比べる。
"""

import ast
import json
from typing import Any

from airas.verification._shared import declared_specification
from airas.verification.verifiers import _code_reading as code_reading

PASS, FAIL = "pass", "fail"
PREFIX = "Specifications."
LIBRARY_PREFIX = PREFIX + "Library."

# 型の対応表の「選んだ型」（引数の無い型）。Lean の名前 → Python の注釈の名前
CHOSEN = {
    "Bool": {"bool"},
    "Nat": {"int"},
    "Int": {"int"},
    "Fin": {"int"},
    "Rat": {"fractions.Fraction"},
    "Float": {"float"},
    "String": {"str"},
    "ByteArray": {"bytes"},
    "PUnit": {"None"},
    "Empty": {"typing.Never", "typing.NoReturn"},
    "Specifications.Model": {"torch.nn.Sequential"},
    "Specifications.Library.torch.Generator": {"torch.Generator"},
    "Specifications.Library.numpy.random.Generator": {"numpy.random.Generator"},
}
# 配列の要素の型。Lean の名前 → jaxtyping の名前、numpy の名前
ELEMENTS = {
    "Bool": ("Bool", "bool_"),
    "Float32": ("Float32", "float32"),
    "Float": ("Float64", "float64"),
}
ELEMENTS |= {
    f"{sign}Int{bits}": (f"{sign}Int{bits}", f"{sign.lower()}int{bits}")
    for sign in ("", "U")
    for bits in (8, 16, 32, 64)
}
# 配列の入れ物。Lean の名前 → jaxtyping の注釈の、入れ物の名前
CONTAINERS = {
    "Specifications.NdArray": "numpy.ndarray",
    "Specifications.Tensor": "torch.Tensor",
    "Specifications.ArrayData": "typing.Any",
}
# 古い別名と、同じ意味の名前
ALIASES = {
    "typing.List": "list",
    "typing.Tuple": "tuple",
    "typing.Dict": "dict",
    "typing.Set": "set",
    "typing.FrozenSet": "frozenset",
    "collections.abc.Callable": "typing.Callable",
}
CLASS = "<class>"


def type_names(tree: ast.Module) -> dict:
    """ファイルの一番上の段から、注釈の名前の読み方を作る。

    import した名前は、本当の名前（np → numpy）。class 文の名前は、自前のクラス。型の別名（X = 注釈、X: TypeAlias = 注釈、type X = 注釈）は、中身の式。"""
    names: dict[str, Any] = {}
    for node in tree.body:
        if isinstance(node, ast.Import):
            names |= {
                alias.asname or alias.name.split(".")[0]: alias.name
                if alias.asname
                else alias.name.split(".")[0]
                for alias in node.names
            }
        elif isinstance(node, ast.ImportFrom) and node.module:
            names |= {
                alias.asname or alias.name: f"{node.module}.{alias.name}"
                for alias in node.names
            }
        elif isinstance(node, ast.ClassDef):
            names[node.name] = (CLASS, node.name)
        elif (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
        ):
            names[node.targets[0].id] = node.value
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.value is not None
        ):
            names[node.target.id] = node.value
        elif type(node).__name__ == "TypeAlias":
            names[node.name.id] = node.value
    return names


def read_annotation(node: ast.expr | None, names: dict):
    """引数か返り値の注釈。引用符で書いた注釈（"torch.nn.Sequential"）は、中身を読んでから直す。注釈が無ければ None。"""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        node = ast.parse(node.value, mode="eval").body
    return None if node is None else annotation(node, names)


def annotation(node: ast.expr, names: dict, seen: frozenset = frozenset()):
    """注釈を、(名前, 引数の並び) の形にする。型の別名は、中身に置き換える。"""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        # 注釈の中の文字（jaxtyping の形 "n 784" など）は、型ではなく、文字のまま残す
        return ("<str>", node.value)
    if isinstance(node, ast.Constant) and node.value is None:
        return ("None", [])
    if isinstance(node, ast.Constant) and node.value is Ellipsis:
        return ("...", [])
    if isinstance(node, ast.Name):
        value = names.get(node.id, node.id)
        if isinstance(value, ast.expr):
            # 自分を指す別名は、置き換えない
            return (
                ("<unknown>", node.id)
                if node.id in seen
                else annotation(value, names, seen | {node.id})
            )
        if isinstance(value, tuple):
            return value
        return (ALIASES.get(value, value), [])
    if isinstance(node, ast.Attribute):
        base = annotation(node.value, names, seen)[0]
        name = f"{base}.{node.attr}"
        return (ALIASES.get(name, name), [])
    if isinstance(node, ast.List):
        return ("<list>", [annotation(item, names, seen) for item in node.elts])
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return (
            "typing.Union",
            _union_members(annotation(node.left, names, seen))
            + _union_members(annotation(node.right, names, seen)),
        )
    if isinstance(node, ast.Subscript):
        head = annotation(node.value, names, seen)[0]
        items = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
        arguments = [annotation(item, names, seen) for item in items]
        if head in ("typing.Annotated", "typing_extensions.Annotated"):
            # 範囲（Field など）は、値の範囲の検証が見る。型は、最初の引数
            return arguments[0]
        if head == "typing.Optional":
            return ("typing.Union", _union_members(arguments[0]) + [("None", [])])
        if head == "typing.Union":
            return (
                "typing.Union",
                [
                    member
                    for argument in arguments
                    for member in _union_members(argument)
                ],
            )
        return (head, arguments)
    return ("<unknown>", ast.unparse(node))


def _union_members(term) -> list:
    return term[1] if term[0] == "typing.Union" else [term]


def show_lean(term: dict) -> str:
    if "n" in term:
        return str(term["n"])
    if "pi" in term:
        return f"{show_lean(term['pi'][0])} → {show_lean(term['pi'][1])}"
    if "x" in term:
        return term["x"]
    name = term["c"].removeprefix(PREFIX)
    if name == "Prod":
        left, right = term["a"]
        return f"{f'({show_lean(left)})' if left.get('c') == 'Prod' or 'pi' in left else show_lean(left)} × {show_lean(right)}"
    return " ".join(
        [name]
        + [
            f"({show_lean(a)})" if a.get("a") or "pi" in a else show_lean(a)
            for a in term["a"]
        ]
    )


def show_python(term) -> str:
    head, arguments = term
    if head in {"<str>"}:
        return json.dumps(arguments)
    if head in {"<unknown>", CLASS}:
        return arguments
    if head == "<list>":
        return "[" + ", ".join(map(show_python, arguments)) + "]"
    if head == "typing.Union":
        return " | ".join(map(show_python, arguments))
    return head + (f"[{', '.join(map(show_python, arguments))}]" if arguments else "")


def split(term: dict, count: int) -> list[dict] | None:
    """右に入れ子になった組（A × B × C）を、count 個に分ける。分けられなければ None。"""
    parts = []
    for _ in range(count - 1):
        if term.get("c") != "Prod":
            return None
        parts.append(term["a"][0])
        term = term["a"][1]
    return parts + [term]


def combine(results: list[tuple[str, str]]) -> tuple[str, str]:
    """1 つでも fail なら fail。全部 pass なら pass。"""
    reasons = [reason for verdict, reason in results if verdict == FAIL]
    return (
        (FAIL, "。".join(reason for reason in reasons if reason))
        if reasons
        else (PASS, "")
    )


def compare(lean: dict, python) -> tuple[str, str]:
    """仕様の型 1 つと、注釈 1 つを、型の対応表で突き合わせる。"""
    if python is None:
        return FAIL, "注釈が無い"
    head, arguments = python
    wanted = f"仕様は {show_lean(lean)}、注釈は {show_python(python)}"
    not_chosen = (FAIL, f"{wanted}（表で選んだ型ではない）")
    if "x" in lean:
        return FAIL, f"{wanted}（仕様の型を、検証器が読めない）"
    if "pi" in lean:
        return _callable(lean, python, not_chosen)
    name = lean["c"]
    if name in CHOSEN:
        return (PASS, "") if head in CHOSEN[name] and not arguments else not_chosen
    if name in CONTAINERS:
        return _array(lean, python, not_chosen)
    if name == "List":
        if head == "list" and len(arguments) == 1:
            return compare(lean["a"][0], arguments[0])
        if head == "tuple" and len(arguments) == 2 and arguments[1][0] == "...":
            return compare(lean["a"][0], arguments[0])
        return not_chosen
    if name == "Prod":
        parts = split(lean, len(arguments)) if head == "tuple" else None
        if (
            parts is None
            or len(arguments) < 2
            or any(argument[0] == "..." for argument in arguments)
        ):
            return not_chosen
        return combine(
            [
                compare(part, argument)
                for part, argument in zip(parts, arguments, strict=False)
            ]
        )
    if name == "Option":
        others = (
            [member for member in arguments if member[0] != "None"]
            if head == "typing.Union"
            else []
        )
        if head == "typing.Union" and len(others) == len(arguments) - 1 == 1:
            return compare(lean["a"][0], others[0])
        return not_chosen
    if name == "Sum":
        if head == "typing.Union" and len(arguments) == 2:
            return combine(
                [
                    compare(lean["a"][0], arguments[0]),
                    compare(lean["a"][1], arguments[1]),
                ]
            )
        return not_chosen
    if name == "Finset":
        return (
            compare(lean["a"][0], arguments[0])
            if head in {"set", "frozenset"} and len(arguments) == 1
            else not_chosen
        )
    if (
        name.startswith(PREFIX)
        and not name.startswith(LIBRARY_PREFIX)
        and lean.get("inductive")
    ):
        # 仕様で定義した型（structure、列挙）は、同じファイルで class として定義していて、名前が一致するか。欄は見ない
        short = name.removeprefix(PREFIX)
        if head == CLASS and arguments == short:
            return PASS, ""
        return (
            FAIL,
            f"{wanted}（同じファイルで定義した、同じ名前のクラス {short} ではない）",
        )
    return FAIL, f"{wanted}（仕様の型が、表の外）"


def _array(lean: dict, python, not_chosen) -> tuple[str, str]:
    """配列。入れ物と、要素の型（dtype）を見る。形（"n 784"）は、型では比べない。"""
    head, arguments = python
    element = ELEMENTS.get(lean["a"][0].get("c"))
    if element is None:
        return FAIL, f"仕様は {show_lean(lean)}（要素の型が、表の外）"
    if head.startswith("jaxtyping."):
        has_container = bool(arguments) and arguments[0][0] == CONTAINERS[lean["c"]]
        return (
            (PASS, "")
            if has_container and head == f"jaxtyping.{element[0]}"
            else not_chosen
        )
    if head == "numpy.typing.NDArray" and lean["c"] == "Specifications.NdArray":
        return (
            (PASS, "")
            if arguments and arguments[0][0] == f"numpy.{element[1]}"
            else not_chosen
        )
    return not_chosen


def _callable(lean: dict, python, not_chosen) -> tuple[str, str]:
    """関数の型。Lean の A → B → C は、Callable[[A, B], C] に対応させる。"""
    head, arguments = python
    if head != "typing.Callable" or len(arguments) != 2 or arguments[0][0] != "<list>":
        return not_chosen
    parameters, returned = arguments[0][1], arguments[1]
    domains, term = [], lean
    for _ in parameters:
        if "pi" not in term:
            return not_chosen
        domains.append(term["pi"][0])
        term = term["pi"][1]
    return combine(
        [
            compare(domain, parameter)
            for domain, parameter in zip(domains, parameters, strict=False)
        ]
        + [compare(term, returned)]
    )


def check_function(
    interface: dict, source: str, function: str, inputs: list[str]
) -> dict:
    """1 つの関数の、入力の引数と、返り値の型注釈を、仕様の入力と出力の型と突き合わせる。

    inputs は、仕様の入力（の組）に当たる引数の名前を、順に並べたもの。設定値の引数は、入れない。"""
    tree = ast.parse(source)
    names = type_names(tree)
    found = code_reading.find_function(tree, function)
    if found is None:
        return {"verdict": FAIL, "reason": f"関数 {function} が無い"}
    parameters = {
        argument.arg: argument.annotation
        for argument in found.args.posonlyargs + found.args.args + found.args.kwonlyargs
    }
    results = []
    if not inputs:
        results.append(
            (PASS, "")
            if interface["input"].get("c") == "PUnit"
            else (
                FAIL,
                f"仕様の入力は {show_lean(interface['input'])}、関数に入力の引数が無い",
            )
        )
    else:
        parts = split(interface["input"], len(inputs))
        if parts is None:
            results.append(
                (
                    FAIL,
                    f"仕様の入力 {show_lean(interface['input'])} を、{len(inputs)} 個の引数に分けられない",
                )
            )
        else:
            for name, part in zip(inputs, parts, strict=False):
                if name not in parameters:
                    results.append((FAIL, f"関数に、引数 {name} が無い"))
                    continue
                verdict, reason = compare(
                    part, read_annotation(parameters[name], names)
                )
                results.append((verdict, f"{name}: {reason}" if reason else ""))
    verdict, reason = compare(
        interface["output"], read_annotation(found.returns, names)
    )
    results.append((verdict, f"返り値: {reason}" if reason else ""))
    verdict, reason = combine(results)
    return {"verdict": verdict, "reason": reason}


def type_check(sources: dict[str, str | None], implementation_name: str) -> dict:
    """型の検証の結果。verdict は、pass か fail。reason は、fail のときの理由。

    実験コードは、宣言した commit のものを読む。仕様の入力に当たる引数の名前は、実装の宣言の inputs から読む。"""
    code, source = declared_specification.declared_code(sources, implementation_name)
    return check_function(
        declared_specification.interfaces()[
            declared_specification.implementations()[implementation_name][
                "specification"
            ]
        ],
        source,
        code["name"],
        code["inputs"],
    )
