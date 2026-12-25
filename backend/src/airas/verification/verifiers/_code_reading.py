"""実験コードを、実行せずに読む部分。忠実性の検証器（構成、振る舞い、コードの場所）と、LLM as a judge のコードの判定が使う。

見るのは、実装の宣言が指す関数かメソッド（工程の関数）と、そこから呼ぶ自前の関数（同じファイルの一番上の段の関数と、作ったクラスのメソッド）。
名前解決は、import の別名をほどき（np.clip → numpy.clip）、関数の中の名前、同じファイルの関数とクラス、組み込みの名前を見分ける。型解析はしない。
"""

import ast
import builtins
from pathlib import Path
from typing import Any

# 前提（構成の検証と、振る舞いの検証に共通）: 呼び先を決められなくする書き方
DYNAMIC_CALLS = {"eval", "exec", "__import__"}
DYNAMIC_MODULES = {"importlib", "pickle", "ctypes"}


def find_function(
    tree: ast.Module, name: str
) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    """ファイルの一番上の段の関数か、クラスのメソッド（クラス.メソッド）。無ければ None。"""
    *classes, function_name = name.split(".")
    body = tree.body
    for class_name in classes:
        body = next(
            (
                node.body
                for node in body
                if isinstance(node, ast.ClassDef) and node.name == class_name
            ),
            [],
        )
    return next(
        (
            node
            for node in body
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
            and node.name == function_name
        ),
        None,
    )


def read_code(source: str, path: str, function_name: str) -> dict | None:
    """実験コードの読み方。工程の関数が無ければ None。

    module は、ファイルの名前（自前の関数とクラスは「module.名前」で指す）。
    scopes は、見る関数（工程の関数が先頭）ごとの、関数の節、関数の中で決まる名前、関数の中の import、節の親。鍵は、関数の名前（メソッドは「クラス.メソッド」）。"""
    tree = ast.parse(source)
    definitions = {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
    }
    step = find_function(tree, function_name)
    if step is None:
        return None
    code: dict[str, Any] = {
        "tree": tree,
        "module": Path(path).stem,
        "imports": import_names(tree.body),
        "definitions": definitions,
        "step": step,
        "scopes": {},
    }
    pending = [(function_name, step)]
    while pending:
        owner, function = pending.pop(0)
        if owner in code["scopes"]:
            continue
        nodes = list(walk_body(function))
        scope: dict[str, Any] = {
            "function": function,
            "locals": local_names(function),
            "parents": {
                child: node for node in nodes for child in ast.iter_child_nodes(node)
            },
            "imports": import_names(
                [
                    node
                    for node in nodes
                    if isinstance(node, ast.Import | ast.ImportFrom)
                ]
            ),
        }
        code["scopes"][owner] = scope
        # そこから名前を使う、自前の関数とクラス
        for node in nodes:
            if (
                isinstance(node, ast.Name)
                and node.id not in scope["locals"]
                and node.id not in scope["imports"]
            ):
                definition = definitions.get(node.id)
                if isinstance(definition, ast.FunctionDef | ast.AsyncFunctionDef):
                    pending.append((node.id, definition))
                elif isinstance(definition, ast.ClassDef):
                    pending += [
                        (f"{node.id}.{item.name}", item)
                        for item in definition.body
                        if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef)
                    ]
    return code


def import_names(statements: list[ast.stmt]) -> dict[str, str]:
    """import 文から、名前の読み方（np → numpy、environ → os.environ）。"""
    names: dict[str, str] = {}
    for node in statements:
        if isinstance(node, ast.Import):
            names |= {
                alias.asname or alias.name.split(".")[0]: alias.name
                if alias.asname
                else alias.name.split(".")[0]
                for alias in node.names
            }
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names |= {
                alias.asname or alias.name: f"{node.module}.{alias.name}"
                for alias in node.names
            }
    return names


def walk_body(function: ast.FunctionDef):
    """関数の本体と、引数の既定値の、すべての節。工程の関数のデコレータと注釈は、含まない。"""
    for node in (
        function.body
        + function.args.defaults
        + [value for value in function.args.kw_defaults if value is not None]
    ):
        yield from ast.walk(node)


def statements(body: list[ast.stmt], enclosing: tuple = ()):
    """文を、入れ子もたどって順に。(文, 外側の複合文の並び)。入れ子の関数とクラスの中には入らない。"""
    for statement in body:
        yield statement, enclosing
        if isinstance(statement, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            continue
        inner = enclosing + (statement,)
        for field in ("body", "orelse", "finalbody"):
            yield from statements(getattr(statement, field, None) or [], inner)
        for handler in getattr(statement, "handlers", None) or []:
            yield from statements(handler.body, inner + (handler,))
        for case in getattr(statement, "cases", None) or []:
            yield from statements(case.body, inner)


def local_names(function: ast.FunctionDef) -> set[str]:
    """関数の中で決まる名前（引数、代入した名前、関数の中の import、入れ子の定義、except の名前）。global と nonlocal の名前は除く。"""
    arguments = function.args
    names = {
        argument.arg
        for argument in arguments.posonlyargs + arguments.args + arguments.kwonlyargs
    }
    names |= {
        argument.arg
        for argument in (arguments.vararg, arguments.kwarg)
        if argument is not None
    }
    declared = set()
    for node in walk_body(function):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, ast.Import | ast.ImportFrom):
            names |= {alias.asname or alias.name.split(".")[0] for alias in node.names}
        elif (
            isinstance(
                node,
                ast.FunctionDef
                | ast.AsyncFunctionDef
                | ast.ClassDef
                | ast.ExceptHandler,
            )
            and node.name
        ):
            names.add(node.name)
        elif isinstance(node, ast.Global | ast.Nonlocal):
            declared |= set(node.names)
    return names - declared


def dotted(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = dotted(node.value)
        return base and f"{base}.{node.attr}"
    return None


def resolve(node: ast.expr, code: dict, owner: str) -> str | None:
    """式が指すものの、本当の名前。import した名前（numpy.clip）、自前の関数とクラス（module.名前）、組み込みの名前（len）。

    関数の中で決まる名前（引数や変数）から始まる式と、名前の並びでない式は、決まらない（None）。"""
    text = dotted(node)
    if text is None:
        return None
    scope = code["scopes"][owner]
    head, _, rest = text.partition(".")
    if head in scope["imports"]:
        base = scope["imports"][head]
    elif head in scope["locals"]:
        return None
    elif head in code["imports"]:
        base = code["imports"][head]
    elif head in code["definitions"]:
        base = f"{code['module']}.{head}"
    elif hasattr(builtins, head):
        base = head
    else:
        return None
    return f"{base}.{rest}" if rest else base


def is_own(name: str | None, code: dict) -> bool:
    """自前の関数かクラス（module.名前）か。"""
    head, _, rest = (name or "").partition(".")
    return head == code["module"] and rest.split(".")[0] in code["definitions"]


def is_outermost(node: ast.expr, code: dict, owner: str) -> bool:
    """名前の並び（a.b.c）の、一番外の節か。中の a や a.b は、False。"""
    parent = code["scopes"][owner]["parents"].get(node)
    return not (isinstance(parent, ast.Attribute) and parent.value is node)


def place(owner: str, node: ast.AST) -> str:
    return f"{owner}:{node.lineno}"


def dynamic_access(code: dict) -> list[str]:
    """前提の違反。eval、exec、importlib（__import__ も）、名前を組み立てる getattr、pickle、ctypes、__wrapped__。"""
    found = []
    for owner, scope in code["scopes"].items():
        for node in walk_body(scope["function"]):
            if isinstance(node, ast.Attribute) and node.attr == "__wrapped__":
                found.append(f"前提: __wrapped__ を使う（{place(owner, node)}）")
            if isinstance(node, ast.Call):
                name = resolve(node.func, code, owner)
                if name in DYNAMIC_CALLS:
                    found.append(f"前提: {name} を呼ぶ（{place(owner, node)}）")
                elif (
                    name == "getattr"
                    and len(node.args) > 1
                    and not (
                        isinstance(node.args[1], ast.Constant)
                        and isinstance(node.args[1].value, str)
                    )
                ):
                    found.append(
                        f"前提: 名前を組み立てる getattr（{place(owner, node)}）"
                    )
            if isinstance(node, ast.Name | ast.Attribute) and is_outermost(
                node, code, owner
            ):
                name = resolve(node, code, owner)
                if name and name.partition(".")[0] in DYNAMIC_MODULES:
                    found.append(f"前提: {name}（{place(owner, node)}）")
    return unique(found)


def unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))
