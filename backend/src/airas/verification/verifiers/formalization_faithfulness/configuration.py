"""構成の検証（実行前）。仕様 S の構成（Lean）で指定したもの（ライブラリ、部品、層の並び、設定値）が、実験コードにあるかを見る。
逆向きに、構成に無いもの（部品、環境変数）を使っていないかも見る。

見るのは、工程の関数と、そこから呼ぶ自前の関数（code_reading）。実行せずに、構文木と名前解決で見る。型解析はしない。
型が決まらない値の呼び出し、-1・0・1 以外の数のリテラル、ライブラリの定数は、違反にせず、LLM as a judge に回す（forwardedToJudge）。
"""

import ast
import builtins
import re

from airas.verification._shared import declared_specification
from airas.verification._shared.execution_config import execution_config
from airas.verification.constants import THREAD_COUNT_VARIABLES
from airas.verification.verifiers._code_reading import (
    DYNAMIC_CALLS,
    DYNAMIC_MODULES,
    dynamic_access,
    is_outermost,
    is_own,
    place,
    read_code,
    resolve,
    unique,
    walk_body,
)

# 共通の一覧: 構成に無くても呼んでよいもの。値を変えない組み込みの関数、組み込みの例外、宣言した経路（ファイル）への書き込みに使うもの
PURE_BUILTINS = {
    "abs",
    "all",
    "any",
    "bool",
    "bytes",
    "dict",
    "divmod",
    "enumerate",
    "filter",
    "float",
    "format",
    "frozenset",
    "getattr",
    "hasattr",
    "hash",
    "int",
    "isinstance",
    "issubclass",
    "iter",
    "len",
    "list",
    "map",
    "max",
    "min",
    "next",
    "pow",
    "print",
    "range",
    "repr",
    "reversed",
    "round",
    "set",
    "slice",
    "sorted",
    "str",
    "sum",
    "super",
    "tuple",
    "type",
    "zip",
}
EXCEPTIONS = {
    name
    for name, value in vars(builtins).items()
    if isinstance(value, type) and issubclass(value, BaseException)
}
FILE_WRITES = {
    "pathlib.Path",
    "pathlib.Path.write_text",
    "pathlib.Path.write_bytes",
    "pathlib.Path.mkdir",
    "json.dumps",
}
COMMON_CALLS = PURE_BUILTINS | EXCEPTIONS | FILE_WRITES
# 構成に層の並びがあれば、層を並べる部品として呼んでよい
LAYER_CONTAINER = "torch.nn.Sequential"
ENVIRONMENT_READS = {"os.environ.get", "os.getenv"}


def split_configuration(
    value: dict, field: str = ""
) -> tuple[list[str], list[list[str]], list[str]]:
    """構成の値（Lean が出したもの）を、部品、層の並び（部品だけの並び）、設定値の欄の名前に分ける。"""
    if "library" in value:
        return [value["library"]], [], []
    if (
        "list" in value
        and value["list"]
        and all("library" in item for item in value["list"])
    ):
        names = [item["library"] for item in value["list"]]
        return names, [names], []
    items = [split_configuration(item) for item in value.get("list", [])]
    fields = [
        split_configuration(inner, name) for name, inner in value.get("fields", [])
    ]
    components = [name for part in items + fields for name in part[0]]
    layers = [names for part in items + fields for names in part[1]]
    # 組（Prod の fst と snd）と並びの要素は、それを持つ欄の 1 つの設定値の中身で、それぞれの欄は設定値ではない
    pair = [name for name, _ in value.get("fields", [])] == ["fst", "snd"]
    settings = [] if pair else [name for part in fields for name in part[2]]
    if field and ("fields" not in value or pair and not components):
        settings.append(field)
    return components, layers, settings


def snake_case(name: str) -> str:
    """Lean の欄の名前（epochCount）を、Python の引数の名前（epoch_count）にする。"""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower()


def called_name(call: ast.Call, code: dict, owner: str) -> str | None:
    """呼び先の本当の名前。決まらなければ None。"""
    name = resolve(call.func, code, owner)
    if (
        name is None
        and isinstance(call.func, ast.Attribute)
        and isinstance(call.func.value, ast.Call)
    ):
        # クラスを作って、すぐにメソッドを呼ぶ形（Path(...).read_text()）。クラスは、名前が大文字で始まるもので見分ける
        made = resolve(call.func.value.func, code, owner)
        if made and not is_own(made, code) and made.rsplit(".", 1)[-1][:1].isupper():
            return f"{made}.{call.func.attr}"
    return name


def _is_builtin(name: str) -> bool:
    return "." not in name and hasattr(builtins, name)


def _environment_name(node: ast.expr | None) -> str | None:
    return (
        node.value
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
        else None
    )


def check_configuration(
    configuration: dict,
    source: str,
    path: str,
    function_name: str,
    environment_variables: set[str],
) -> dict:
    """仕様の構成（Lean が出したもの）と、実験コードを突き合わせる。

    environment_variables は、実験の実行が渡す環境変数の名前。読んでよい。"""
    code = read_code(source, path, function_name)
    if code is None:
        return {"violations": [f"関数 {function_name} が無い"], "forwardedToJudge": []}
    if "error" in configuration:
        return {
            "violations": [
                f"Lean で、仕様の構成を読めない（{configuration['error']}）"
            ],
            "forwardedToJudge": [],
        }
    components, layer_lists, settings = split_configuration(configuration)
    libraries = {name.split(".")[0] for name in components}
    violations, forwarded = dynamic_access(code), []
    used, methods, calls_of_values = set(), set(), False
    containers = []

    def allowed(name: str) -> bool:
        return (
            name in COMMON_CALLS
            or name in components
            or f"{name}.__init__" in components
            or any(name.startswith(f"{component}.") for component in components)
            or name == LAYER_CONTAINER
            and bool(layer_lists)
        )

    def library(name: str, where: str) -> None:
        top = name.split(".")[0]
        if (
            not _is_builtin(name)
            and top not in libraries
            and top not in DYNAMIC_MODULES
            and name not in COMMON_CALLS
        ):
            # ライブラリごとに、最初に使った所だけを出す
            if not any(
                item.startswith(f"ライブラリ: 構成に無いライブラリ {top}（")
                for item in violations
            ):
                violations.append(
                    f"ライブラリ: 構成に無いライブラリ {top}（{name}、{where}）"
                )

    for owner, scope in code["scopes"].items():
        parents = scope["parents"]
        for node in walk_body(scope["function"]):
            where = place(owner, node) if hasattr(node, "lineno") else owner
            if isinstance(node, ast.Call):
                name = called_name(node, code, owner)
                if name is None:
                    if isinstance(node.func, ast.Attribute):
                        methods.add(node.func.attr)
                    elif isinstance(node.func, ast.Name):
                        calls_of_values = True
                    forwarded.append(
                        f"呼び先が決まらない: {ast.unparse(node.func)}（{where}）"
                    )
                    continue
                used.add(name)
                if (
                    is_own(name, code)
                    or name in DYNAMIC_CALLS
                    or name.split(".")[0] in DYNAMIC_MODULES
                ):
                    continue
                if name not in ENVIRONMENT_READS:
                    library(name, where)
                if name == LAYER_CONTAINER:
                    containers.append((owner, node))
                if name in ENVIRONMENT_READS:
                    variable = _environment_name(node.args[0] if node.args else None)
                    if variable is None:
                        violations.append(
                            f"逆向き: 読む環境変数の名前が決まらない（{where}）"
                        )
                    elif variable not in environment_variables:
                        violations.append(
                            f"逆向き: 構成に無い環境変数 {variable}（{where}）"
                        )
                elif not allowed(name):
                    violations.append(f"逆向き: 構成に無い部品 {name}（{where}）")
            elif (
                isinstance(node, ast.Name | ast.Attribute)
                and isinstance(node.ctx, ast.Load)
                and is_outermost(node, code, owner)
            ):
                parent = parents.get(node)
                name = resolve(node, code, owner)
                if (
                    name is None
                    or is_own(name, code)
                    or _is_builtin(name)
                    or isinstance(parent, ast.Call)
                    and parent.func is node
                ):
                    continue
                used.add(name)
                if name.split(".")[0] in DYNAMIC_MODULES:
                    continue
                if name == "os.environ":
                    # 書き込み（代入、del）は、振る舞いの検証で見る
                    if isinstance(parent, ast.Subscript) and isinstance(
                        parent.ctx, ast.Load
                    ):
                        variable = _environment_name(parent.slice)
                        if variable is None:
                            violations.append(
                                f"逆向き: 読む環境変数の名前が決まらない（{where}）"
                            )
                        elif variable not in environment_variables:
                            violations.append(
                                f"逆向き: 構成に無い環境変数 {variable}（{where}）"
                            )
                    elif not isinstance(parent, ast.Subscript):
                        violations.append(
                            f"逆向き: 環境変数を、まとめて読む（{where}）"
                        )
                    continue
                library(name, where)
                if (
                    name not in components
                    and not isinstance(parent, ast.ExceptHandler)
                    and not isinstance(parents.get(parent), ast.ExceptHandler)
                ):
                    forwarded.append(f"ライブラリの定数: {name}（{where}）")
            elif (
                isinstance(node, ast.Constant)
                and isinstance(node.value, int | float)
                and not isinstance(node.value, bool)
            ):
                negative = isinstance(parents.get(node), ast.UnaryOp) and isinstance(
                    parents[node].op, ast.USub
                )
                value = -node.value if negative else node.value
                if value not in (-1, 0, 1):
                    forwarded.append(
                        f"数のリテラル: {'-' if negative else ''}{ast.unparse(node)}（{where}）"
                    )

    for component in unique(components):
        method = component.rsplit(".", 1)[-1]
        if (
            component in used
            or method == "__init__"
            and component.removesuffix(".__init__") in used
        ):
            continue
        if method == "__call__" and calls_of_values or method in methods:
            forwarded.append(
                f"部品 {component} は、名前（{method}）だけで照合した。型が決まらない"
            )
        else:
            violations.append(f"部品: 構成の {component} を、呼んでいない")

    for layers in layer_lists:
        if not containers:
            violations.append(f"層の並び: {LAYER_CONTAINER} を呼んでいない")
            continue
        found = []
        for owner, call in containers:
            kinds = [
                called_name(argument, code, owner)
                if isinstance(argument, ast.Call)
                else None
                for argument in call.args
            ]
            if None in kinds:
                forwarded.append(
                    f"層の並びが、実行前に決まらない（{place(owner, call)}）"
                )
            found.append(kinds)
        if layers not in found and not any(None in kinds for kinds in found):
            shown = "、".join(" → ".join(kinds) for kinds in found)
            violations.append(
                f"層の並び: 構成は {' → '.join(layers)}、コードは {shown}"
            )

    parameters = {
        argument.arg
        for argument in code["step"].args.posonlyargs
        + code["step"].args.args
        + code["step"].args.kwonlyargs
    }
    for setting in unique(settings):
        if snake_case(setting) not in parameters:
            violations.append(
                f"設定値: 構成の {setting} に当たる引数 {snake_case(setting)} が、{function_name} に無い"
            )
    return {"violations": unique(violations), "forwardedToJudge": unique(forwarded)}


def passed_environment_variables() -> set[str]:
    """実験の実行が、実験のプロセスに渡す環境変数の名前（entrypoints/observe_experiment.py の _execute と同じ）。"""
    execution = execution_config()
    names = set(THREAD_COUNT_VARIABLES) | {"CUDA_VISIBLE_DEVICES"}
    if execution.get("llm_proxy"):
        names.add(execution["llm_proxy"]["base_url_variable"])
    return names


def configuration_check(
    sources: dict[str, str | None], implementation_name: str
) -> dict:
    """構成の検証の結果。violations は、違反（無ければ空）。forwardedToJudge は、機械的に決まらず、LLM as a judge に回すもの。

    実験コードは、宣言した commit のものを読む。"""
    code, source = declared_specification.declared_code(sources, implementation_name)
    return check_configuration(
        declared_specification.configurations()[
            declared_specification.implementations()[implementation_name][
                "specification"
            ]
        ],
        source,
        code["path"],
        code["name"],
        passed_environment_variables(),
    )


# 構成の検証の違反の頭。逆向き（構成に無いものを使う）と、前提（動的な読み書き）は outsideConfiguration、ほかは missingFromCode
OUTSIDE_CONFIGURATION = ("逆向き", "ライブラリ", "前提")


def configuration_record(check: dict) -> dict:
    """構成の検証の結果を、Lean の ConfigurationCheck の形にする。"""
    outside = [
        item for item in check["violations"] if item.startswith(OUTSIDE_CONFIGURATION)
    ]
    return {
        "missingFromCode": [
            item for item in check["violations"] if item not in outside
        ],
        "outsideConfiguration": outside,
        "forwardedToJudge": check["forwardedToJudge"],
    }
