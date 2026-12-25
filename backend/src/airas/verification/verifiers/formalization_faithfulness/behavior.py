"""振る舞いの検証（実行前）。工程の関数と、そこから呼ぶ自前の関数に、「出力 = 振る舞い(入力, 構成)」の外に出る書き方が無いかを見る。

見るのは、前提（呼び先を決められなくする書き方）と、8 つ。
  失敗と例外の扱い  try … except、結果を見てから失敗にする、finally、with suppress の類、途中で終わる関数、警告を消す関数
  副作用            グローバル変数、環境変数
実行せずに、構文木と名前解決と、関数の中の値の流れで見る。型解析はしない。
"""

import ast
import builtins
import symtable

from airas.verification._shared import declared_specification
from airas.verification.verifiers._code_reading import (
    dynamic_access,
    place,
    read_code,
    resolve,
    statements,
    unique,
    walk_body,
)
from airas.verification.verifiers.formalization_faithfulness.configuration import (
    PURE_BUILTINS,
)

TRY = tuple(getattr(ast, name) for name in ("Try", "TryStar") if hasattr(ast, name))
LOOPS = (ast.For, ast.AsyncFor, ast.While)
TERMINATORS = (ast.Raise, ast.Return, ast.Continue, ast.Break)
DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
EXIT_FUNCTIONS = {"sys.exit", "os._exit", "exit", "quit", "os.abort"}
WARNING_FILTERS = {"warnings.filterwarnings", "warnings.simplefilter"}
NUMPY_ERROR_SETTINGS = {"numpy.seterr", "numpy.errstate"}
SUPPRESS = "contextlib.suppress"
ENVIRONMENT = "os.environ"
ENVIRONMENT_WRITES = {"os.putenv", "os.unsetenv"} | {
    f"{ENVIRONMENT}.{method}"
    for method in ("update", "setdefault", "pop", "popitem", "clear")
}
EXCEPTIONS = {
    name
    for name, value in vars(builtins).items()
    if isinstance(value, type) and issubclass(value, BaseException)
}


def _definitions(function: ast.FunctionDef) -> list[ast.FunctionDef]:
    """関数と、その中の入れ子の関数。"""
    return [function] + [
        node
        for node in walk_body(function)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    ]


def _outside_definitions(body: list[ast.stmt]):
    """文の並びの節。入れ子の関数とクラスの中には入らない。"""
    pending = list(body)
    while pending:
        node = pending.pop(0)
        yield node
        if not isinstance(node, DEFINITIONS):
            pending += list(ast.iter_child_nodes(node))


def _roots(target: ast.expr) -> set[str]:
    """値が入る先の、一番元の名前（a.b[0] なら a）。"""
    if isinstance(target, ast.Tuple | ast.List):
        return set().union(*(_roots(element) for element in target.elts))
    while isinstance(target, ast.Attribute | ast.Subscript | ast.Starred):
        target = target.value
    return {target.id} if isinstance(target, ast.Name) else set()


def _flows(node: ast.AST) -> list[tuple[set[str], list[ast.expr]]]:
    """節の中の、値の入り方。(入る先の名前, 値の式) の並び。代入、for、with、:=、メソッドの呼び出し（a.append(x) は x が a に入る）。"""
    flows = []
    for child in ast.walk(node):
        if isinstance(child, ast.Assign):
            flows.append(
                (
                    set().union(*(_roots(target) for target in child.targets)),
                    [child.value],
                )
            )
        elif (
            isinstance(child, ast.AugAssign | ast.AnnAssign | ast.NamedExpr)
            and child.value is not None
        ):
            flows.append((_roots(child.target), [child.value]))
        elif isinstance(child, ast.For | ast.AsyncFor | ast.comprehension):
            flows.append((_roots(child.target), [child.iter]))
        elif isinstance(child, ast.withitem) and child.optional_vars is not None:
            flows.append((_roots(child.optional_vars), [child.context_expr]))
        elif isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute):
            flows.append(
                (
                    _roots(child.func.value),
                    list(child.args) + [keyword.value for keyword in child.keywords],
                )
            )
    return flows


def _mentions(expression: ast.expr, names: set[str]) -> bool:
    return any(
        isinstance(node, ast.Name) and node.id in names for node in ast.walk(expression)
    )


def _spread(flows: list, names: set[str], starts) -> set[str]:
    """names から、値の入り方をたどって、届く名前を広げる。starts(式) が真の式から入る名前も、足す。"""
    reached = set(names)
    changed = True
    while changed:
        changed = False
        for targets, values in flows:
            if not targets <= reached and any(
                _mentions(value, reached) or starts(value) for value in values
            ):
                reached |= targets
                changed = True
    return reached


def _reaches_return(function: ast.FunctionDef, names: set[str]) -> bool:
    """名前の値が、関数の戻り値に届くか。"""
    reached = _spread(_flows(function), names, lambda _: False)
    return any(
        isinstance(statement, ast.Return)
        and statement.value is not None
        and _mentions(statement.value, reached)
        for statement, _ in statements(function.body)
    )


def _carries_error(expression: ast.expr, name: str) -> bool:
    """式が、例外の値（種類とメッセージ）を持つか。例外そのもの、repr(error)、f"{error!r}"、または type(error).__name__ と str(error) の両方。"""
    parents = {
        child: node
        for node in ast.walk(expression)
        for child in ast.iter_child_nodes(node)
    }
    whole, kinds = False, set()
    for node in ast.walk(expression):
        if not (isinstance(node, ast.Name) and node.id == name):
            continue
        parent = parents.get(node)
        if (
            isinstance(parent, ast.Call)
            and isinstance(parent.func, ast.Name)
            and parent.func.id in vars(builtins)
            and parent.func.id != "repr"
        ):
            kinds.add(parent.func.id)
        elif isinstance(parent, ast.FormattedValue) and parent.conversion != ord("r"):
            kinds.add("str")
        elif not isinstance(parent, ast.Attribute):
            whole = True
    return whole or {"str", "type"} <= kinds


def _paths(body: list[ast.stmt]) -> list[list[ast.stmt]]:
    """文の並びの、道。if は両方に分かれる。繰り返しと with は、中を 1 回通るとみなす。raise、return、continue、break で終わる。"""
    paths: list[list[ast.stmt]] = [[]]
    for statement in body:
        if isinstance(statement, ast.If):
            branches = _paths(statement.body) + _paths(statement.orelse)
        elif isinstance(statement, LOOPS + (ast.With, ast.AsyncWith)):
            branches = _paths(statement.body)
        elif isinstance(statement, TRY):
            branches = _paths(statement.body + statement.finalbody)
        else:
            branches = [[statement]]
        paths = [
            path for path in paths if path and isinstance(path[-1], TERMINATORS)
        ] + [
            path + branch
            for path in paths
            if not (path and isinstance(path[-1], TERMINATORS))
            for branch in branches
        ]
    return paths


def _passes(path: list[ast.stmt], name: str | None, function: ast.FunctionDef) -> bool:
    """except の道が、raise を通るか、例外の値を、関数の戻り値に届く所に入れるか。"""
    for statement in path:
        if isinstance(statement, ast.Raise):
            return True
        if name is None:
            continue
        if isinstance(statement, ast.Return):
            return statement.value is not None and _carries_error(statement.value, name)
        for targets, values in _flows(statement):
            if any(_carries_error(value, name) for value in values) and _reaches_return(
                function, targets
            ):
                return True
    return False


def _calls_impure(expression: ast.expr, code: dict, owner: str) -> bool:
    """式が、値を変えない組み込みの関数のほかを、呼ぶか。"""
    return any(
        isinstance(node, ast.Call)
        and resolve(node.func, code, owner) not in PURE_BUILTINS
        for node in ast.walk(expression)
    )


def _records_failure(
    statement: ast.stmt, enclosing: tuple, code: dict, owner: str
) -> bool:
    """失敗として出力に入れる文か。例外を作る（raise しない）か、except の中で、例外の値を使う。"""
    if not isinstance(
        statement, ast.Expr | ast.Assign | ast.AugAssign | ast.AnnAssign | ast.Return
    ):
        return False
    for node in ast.walk(statement):
        if isinstance(node, ast.Call):
            name = resolve(node.func, code, owner) or ""
            if name in EXCEPTIONS or name.rsplit(".", 1)[-1].endswith(
                ("Error", "Exception")
            ):
                return True
    handlers = [
        outer
        for outer in enclosing
        if isinstance(outer, ast.ExceptHandler) and outer.name
    ]
    return bool(handlers) and _mentions(statement, {handlers[-1].name})


def _swallowing_classes(code: dict) -> set[str]:
    """__exit__ が、真になりうる値を返す、自前のクラス（module.名前）。"""
    names = set()
    for name, definition in code["definitions"].items():
        for item in definition.body if isinstance(definition, ast.ClassDef) else []:
            if isinstance(
                item, ast.FunctionDef | ast.AsyncFunctionDef
            ) and item.name in ("__exit__", "__aexit__"):
                if any(
                    isinstance(node, ast.Return)
                    and node.value is not None
                    and not (
                        isinstance(node.value, ast.Constant)
                        and node.value.value in (None, False)
                    )
                    for node in ast.walk(item)
                ):
                    names.add(f"{code['module']}.{name}")
    return names


def _failure_handling(code: dict) -> list[str]:
    """失敗と例外の扱いの 6 つ。"""
    found = []
    swallowing = _swallowing_classes(code)
    for owner, scope in code["scopes"].items():
        for function in _definitions(scope["function"]):
            # 工程の結果から来た名前。値を変えない組み込みの関数のほかの、呼び出しの値と、それから作った値
            results = _spread(
                _flows(function),
                set(),
                lambda value, owner=owner: _calls_impure(value, code, owner),
            )
            for statement, enclosing in statements(function.body):
                if isinstance(statement, TRY):
                    for handler in statement.handlers:
                        if not all(
                            _passes(path, handler.name, function)
                            for path in _paths(handler.body)
                        ):
                            found.append(
                                f"try … except: except の道が、raise も、例外の値を出力に入れることも通らない（{place(owner, handler)}）"
                            )
                    for inner, inner_enclosing in statements(statement.finalbody):
                        if (
                            isinstance(inner, ast.Return)
                            or isinstance(inner, ast.Break | ast.Continue)
                            and not any(
                                isinstance(outer, LOOPS) for outer in inner_enclosing
                            )
                        ):
                            found.append(
                                f"finally: finally の中の {type(inner).__name__.lower()}（{place(owner, inner)}）"
                            )
                if isinstance(statement, ast.Raise | ast.Assert) or _records_failure(
                    statement, enclosing, code, owner
                ):
                    tests = [
                        outer.test
                        for outer in enclosing
                        if isinstance(outer, ast.If | ast.While)
                    ]
                    tests += (
                        [statement.test] if isinstance(statement, ast.Assert) else []
                    )
                    if any(
                        _mentions(test, results) or _calls_impure(test, code, owner)
                        for test in tests
                    ):
                        found.append(
                            f"結果を見てから失敗にする: 失敗にする条件に、工程の結果から来た値が入る（{place(owner, statement)}）"
                        )
                if isinstance(statement, ast.With | ast.AsyncWith):
                    for item in statement.items:
                        made = (
                            resolve(item.context_expr.func, code, owner)
                            if isinstance(item.context_expr, ast.Call)
                            else None
                        )
                        if made in swallowing:
                            found.append(
                                f"with suppress の類: __exit__ が真を返すクラス {made}（{place(owner, statement)}）"
                            )
        for node in walk_body(scope["function"]):
            if not isinstance(node, ast.Call):
                continue
            name = resolve(node.func, code, owner)
            values = [
                argument.value
                for argument in node.args
                if isinstance(argument, ast.Constant)
            ]
            values += [
                keyword.value.value
                for keyword in node.keywords
                if isinstance(keyword.value, ast.Constant)
            ]
            action = (
                node.args[0]
                if node.args
                else next(
                    (
                        keyword.value
                        for keyword in node.keywords
                        if keyword.arg == "action"
                    ),
                    None,
                )
            )
            if name == SUPPRESS:
                found.append(f"with suppress の類: {SUPPRESS}（{place(owner, node)}）")
            elif name in EXIT_FUNCTIONS:
                found.append(f"途中で終わる関数: {name}（{place(owner, node)}）")
            elif (
                name in WARNING_FILTERS
                and isinstance(action, ast.Constant)
                and action.value == "ignore"
                or name in NUMPY_ERROR_SETTINGS
                and "ignore" in values
            ):
                found.append(f"警告を消す関数: {name}（{place(owner, node)}）")
    return found


def _side_effects(code: dict, source: str) -> list[str]:
    """副作用の 2 つ。グローバル変数（global 文、モジュールの変数を変える代入と del）と、環境変数への書き込み。"""
    tables, pending = {}, [symtable.symtable(source, "code", "exec")]
    while pending:
        table = pending.pop()
        pending += table.get_children()
        if table.get_type() == "function":
            tables[(table.get_name(), table.get_lineno())] = table
    module_variables = {
        node.id
        for node in _outside_definitions(code["tree"].body)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)
    }
    found = []
    for owner, scope in code["scopes"].items():
        for function in _definitions(scope["function"]):
            table = tables.get((function.name, function.lineno))
            for node in _outside_definitions(function.body):
                if isinstance(node, ast.Global):
                    found.append(
                        f"グローバル変数: global 文（{', '.join(node.names)}、{place(owner, node)}）"
                    )
                targets = (
                    node.targets
                    if isinstance(node, ast.Assign | ast.Delete)
                    else [node.target]
                    if isinstance(node, ast.AugAssign | ast.AnnAssign)
                    else []
                )
                for target in targets:
                    for element in (
                        target.elts
                        if isinstance(target, ast.Tuple | ast.List)
                        else [target]
                    ):
                        if (
                            resolve(element, code, owner) == ENVIRONMENT
                            or isinstance(element, ast.Subscript)
                            and resolve(element.value, code, owner) == ENVIRONMENT
                        ):
                            found.append(
                                f"環境変数: {ENVIRONMENT} を変える（{place(owner, node)}）"
                            )
                        elif isinstance(element, ast.Attribute | ast.Subscript):
                            root = next(iter(_roots(element)), None)
                            if (
                                root in module_variables
                                and table is not None
                                and root in table.get_identifiers()
                                and table.lookup(root).is_global()
                            ):
                                found.append(
                                    f"グローバル変数: モジュールの変数 {root} を変える（{place(owner, node)}）"
                                )
                if (
                    isinstance(node, ast.Call)
                    and resolve(node.func, code, owner) in ENVIRONMENT_WRITES
                ):
                    found.append(
                        f"環境変数: {resolve(node.func, code, owner)}（{place(owner, node)}）"
                    )
    return found


def check_behavior(source: str, path: str, function_name: str) -> dict:
    """工程の関数と、そこから呼ぶ自前の関数の、振る舞いの違反。"""
    code = read_code(source, path, function_name)
    if code is None:
        return {"violations": [f"関数 {function_name} が無い"]}
    return {
        "violations": unique(
            dynamic_access(code) + _failure_handling(code) + _side_effects(code, source)
        )
    }


def behavior_check(sources: dict[str, str | None], implementation_name: str) -> dict:
    """振る舞いの検証の結果。violations は、違反（無ければ空）。実験コードは、宣言した commit のものを読む。"""
    code, source = declared_specification.declared_code(sources, implementation_name)
    return check_behavior(source, code["path"], code["name"])


# 振る舞いの検証の違反の頭。副作用は undeclaredSideEffects、ほかは hiddenFailures。前提（動的な読み書き）は、どちらにも入れる
SIDE_EFFECTS = ("グローバル変数", "環境変数")
PREMISE = "前提"


def behavior_record(check: dict) -> dict:
    """振る舞いの検証の結果を、Lean の BehaviorCheck の形にする。"""
    violations = check["violations"]
    return {
        "hiddenFailures": [
            item for item in violations if not item.startswith(SIDE_EFFECTS)
        ],
        "undeclaredSideEffects": [
            item for item in violations if item.startswith(SIDE_EFFECTS + (PREMISE,))
        ],
    }
