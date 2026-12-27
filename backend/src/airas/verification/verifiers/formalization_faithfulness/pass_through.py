"""Aeneas が変換できなかった自作の関数の判定。Charon の出力（LLBC の JSON）と、Aeneas のログだけから、機械的に決める。

自作の関数、メソッド、クロージャを 1 つずつ、次のどれかにする。
- 証明が必要: 変換の失敗の原因の行を含まない
- 受け入れる: 原因は外部の関数の呼び出しで、ほかは、値をそのまま渡す、返す、エラーをそのまま返す（?）だけ。外部の関数の戻り値は、返すか、? に渡す
- 分けてください: 原因の行のほかに、分岐、繰り返し、計算、定数、ほかの呼び出しがある
- 書き方が原因: 外部の関数ではなく、自分の書き方（計算、繰り返しの中の return、async など）が、変換の失敗の原因になっている
- 外部の C の関数: 宣言だけがあり、中身は外にある
- 読めない: 中身が Charon の出力に無い
受け入れるものは、証明していない。呼ぶ外部の関数と、渡す値の並びを出す（証明の検査が、受け取った引数の並びと比べる）。
"""

import json
import re
from typing import Any

PROOF_NEEDED = "証明が必要"
ACCEPTED = "受け入れる"
SPLIT = "分けてください"
OWN_WRITING = "書き方が原因"
EXTERN = "外部の C の関数"
UNREADABLE = "読めない"

# ? が使う、標準ライブラリの関数
QUESTION = {"branch", "from_residual"}
# 値を包むだけの型（Ok(x)、Some(x) など）
WRAPPERS = {"core::result::Result", "core::option::Option"}
# 計算ではない、値の置き場所の文
IGNORED = {
    "StorageLive",
    "StorageDead",
    "Drop",
    "Nop",
    "Return",
    "Break",
    "Continue",
    "PlaceMention",
    "Deinit",
    "Borrowck",
}
STANDARD_LIBRARY = ("core::", "alloc::", "std::")
# 場所: ファイル、始まりの行と桁、終わりの行と桁
Place = tuple[str, int, int, int, int]


class Tables:
    """Charon の出力は、同じ値を 2 回目から番号で書く。番号は、名前、場所、定数で別々に付く。"""

    KINDS = {"name": "names", "parent": "names", "span": "spans"}

    def __init__(self, tree: dict):
        self.names: dict = {}
        self.spans: dict = {}
        self.constants: dict = {}
        self.structures: dict = {}
        self.files = {
            file["id"]: next(iter(file["name"].values())) for file in tree["files"]
        }
        stack: list[tuple[str | None, Any]] = [(None, tree)]
        while stack:
            key, node = stack.pop()
            if isinstance(node, dict):
                value = node.get("Value")
                table = self.KINDS.get(key or "")
                if table and value is not None:
                    getattr(self, table)[value[0]] = value[1]
                # 定数は、いろいろな場所で最初に出るので、形で見分ける
                elif isinstance(value, list) and isinstance(value[1], dict):
                    if set(value[1]) == {"kind", "ty"}:
                        self.constants[value[0]] = value[1]
                    elif set(value[1]) == {"Adt"}:
                        self.structures[value[0]] = value[1]["Adt"]["id"]
                stack.extend((k if k != "Value" else None, v) for k, v in node.items())
            elif isinstance(node, list):
                stack.extend((None, v) for v in node)

    def get(self, table: str, node: dict):
        if "Deduplicated" in node:
            return getattr(self, table)[node["Deduplicated"]]
        return node["Value"][1] if "Value" in node else node["Untagged"]

    def name(self, node: dict | None) -> str:
        parts = []
        while node is not None:
            value = self.get("names", node)
            if not isinstance(value, dict) or "elem" not in value:
                break
            kind, content = next(iter(value["elem"].items()))
            parts.append(content[0] if kind == "Ident" else "{" + kind.lower() + "}")
            node = value["parent"]
        return "::".join(reversed(parts))

    def place(self, node: dict) -> Place:
        data = self.get("spans", node)["data"]
        return (
            self.files[data["file_id"]],
            data["beg"]["line"],
            data["beg"]["col"],
            data["end"]["line"],
            data["end"]["col"],
        )


def causes(log: str) -> tuple[set[Place], set[Place]]:
    """変換の失敗の原因の場所。（外部の定義を使う所、自分の計算の所）"""
    log = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", log)
    source = r"'(src/[^']*)', lines (\d+):(\d+)-(\d+):(\d+)"

    def places(prefix: str, block: str) -> set[Place]:
        return {
            (file, *map(int, numbers))
            for file, *numbers in re.findall(prefix + source, block)
        }

    outside: set[Place] = set()
    own: set[Place] = set()
    for block in re.split(r"\n(?=\[(?:Error|Warn|Info))", log):
        if "This definition is (transitively) used at" in block:
            outside |= places("Source: ", block)
        elif block.startswith("[Error"):
            own |= places("Source: ", block)
        # 失敗の場所が標準ライブラリなどの側に出たときは、変換できなかった自作の関数の場所を使う
        elif "Could not translate the body of function" in block and not re.search(
            r"^Source: 'src/", block, re.M
        ):
            own |= places("Definition span: ", block)
    return outside, own


def operands(node):
    """式の中の、値の使い方（Copy、Move、Const）。型の中は見ない。"""
    if isinstance(node, dict):
        for key, value in node.items():
            if key in ("Copy", "Move", "Const"):
                yield key, value
            elif key not in ("ty", "generics", "ptr_metadata", "trait_refs"):
                yield from operands(value)
    elif isinstance(node, list):
        for value in node:
            yield from operands(value)


def local_of(place) -> int | None:
    """場所の、一番元の変数の番号。定数の置き場所なら None。"""
    place = place[0] if isinstance(place, list) else place
    kind = place["kind"]
    if "Projection" in kind:
        return local_of(kind["Projection"][0])
    return kind.get("Local")


class Function:
    """自作の関数 1 つの中身を読み、外部の関数の呼び出し（calls）と、そのほかの文（found）に分ける。"""

    def __init__(
        self, tables: Tables, functions: dict, types: dict, declaration: dict, outside
    ):
        # outside は、変換できない外部の関数を呼ぶ場所。None なら、どの関数の呼び出しも calls に入れる
        self.t, self.functions, self.types = tables, functions, types
        self.outside = outside
        self.found: list[tuple[int, str]] = []
        self.calls: list[tuple[int, str, list[str]]] = []
        # 外部の関数の戻り値の置き場所と、どこかで使った変数
        self.results: list[tuple[int, str, int | None]] = []
        self.used: set[int | None] = set()
        body = declaration["body"]["Structured"]
        local_variables = body["locals"]["locals"]
        self.variables = {
            v["index"]: v["name"] or f"_{v['index']}" for v in local_variables
        }
        # 変数 0 は戻り値の置き場所で、その次から、受け取った引数が並ぶ
        self.received = [
            self.variables[v["index"]]
            for v in local_variables[1 : 1 + body["locals"]["arg_count"]]
        ]
        self.sources: dict[int | None, str] = {}
        self.branched: set[int | None] = set()
        self.at: Place | None = None
        self.walk(body["body"])
        # 変数 0（戻り値の置き場所）に直接置くか、あとで使う（返す、? に渡す）のでなければ、戻り値を捨てている
        for line, name, result in self.results:
            if result != 0 and result not in self.used:
                self.note(line, f"外部の関数の戻り値を使っていない {name}")

    def note(self, line: int, what: str) -> None:
        if (line, what) not in self.found:
            self.found.append((line, what))

    def source(self, local: int | None) -> str:
        """変数に入っている値の、元の名前。"""
        return self.sources.get(local, self.variables.get(local, f"_{local}"))

    def written(self, place) -> str:
        """場所の、元の名前（欄があれば、self.names のように続ける）。"""
        place = place[0] if isinstance(place, list) else place
        if "Projection" not in place["kind"]:
            return self.source(local_of(place))
        inner, step = place["kind"]["Projection"]
        # ? で取り出した値は、元の値の名前に ? を付けて書く
        if local_of(place) in self.branched:
            return self.source(local_of(place))
        if not (isinstance(step, dict) and "Field" in step):
            return self.written(inner)
        ty = inner["ty"]
        identifier = (
            ty["Value"][1].get("Adt", {}).get("id")
            if "Value" in ty
            else self.t.structures.get(ty.get("Deduplicated"))
        )
        kind = self.types[identifier]["kind"] if identifier in self.types else {}
        fields = kind.get("Struct", []) if isinstance(kind, dict) else []
        index = step["Field"][1]
        name = fields[index]["name"] if index < len(fields) else None
        return f"{self.written(inner)}.{name if name is not None else index}"

    def constant(self, line: int, node: dict) -> None:
        kind = self.t.get("constants", node)["kind"]
        name = next(iter(kind)) if isinstance(kind, dict) else kind
        if name in ("Integer", "Str", "Bool", "Char", "Float", "ByteStr"):
            self.note(line, f"定数 {json.dumps(kind[name], ensure_ascii=False)}")

    def called(self, function: dict) -> tuple[str, bool]:
        """呼ぶ関数の名前と、自作かどうか。"""
        kind = function["Regular"]["kind"] if "Regular" in function else {}
        if "Fun" in kind and isinstance(kind["Fun"], int):
            meta = self.functions[kind["Fun"]]["item_meta"]
            return self.t.name(meta["name"]), meta["is_local"]
        return json.dumps(kind)[:60], False

    def walk(self, block: dict) -> None:
        for statement in block["statements"]:
            self.at = self.t.place(statement["span"])
            line, kind = self.at[1], statement["kind"]
            name, content = (
                next(iter(kind.items())) if isinstance(kind, dict) else (kind, None)
            )
            if name in IGNORED:
                continue
            handler = getattr(self, "on_" + name.lower(), None)
            if handler is None:
                self.note(line, f"ほかの文 {name}")
            else:
                handler(line, content)

    def on_assign(self, line: int, content) -> None:
        place, value = content
        inner: Any
        name, inner = (
            next(iter(value.items())) if isinstance(value, dict) else (value, None)
        )
        for kind, operand in operands(inner):
            if kind == "Const":
                self.constant(line, operand)
            else:
                self.used.add(local_of(operand))
        if name == "Ref":
            self.used.add(local_of(inner["place"]))
        if name == "Aggregate":
            adt = inner[0].get("Adt") if isinstance(inner[0], dict) else None
            if adt and adt[0]["builtin"] != "Tuple":
                built = self.t.name(self.types[adt[0]["id"]]["item_meta"]["name"])
                if built not in WRAPPERS:
                    self.note(line, "値の組み立て " + built)
            parts = [self.written(o) for k, o in operands(inner[1]) if k != "Const"]
            self.sources[local_of(place)] = "(" + ", ".join(parts) + ")"
        elif name in ("Use", "Ref"):
            projection = place["kind"].get("Projection")
            if projection and "Field" in json.dumps(projection[1]):
                self.note(line, "値の書き換え")
            used = (
                inner["place"]
                if name == "Ref"
                else next((o for k, o in operands(inner) if k != "Const"), None)
            )
            if used is not None and local_of(used) is None:
                self.note(line, "定数")
            elif used is not None and local_of(used) != local_of(place):
                self.sources[local_of(place)] = self.written(used)
        else:
            self.note(line, f"計算 {name}")

    def on_call(self, line: int, content) -> None:
        call = content["call"]
        name, own = self.called(call["func"])
        arguments = [self.written(o) for k, o in operands(call["args"]) if k != "Const"]
        for kind, operand in operands(call["args"]):
            if kind == "Const":
                self.constant(line, operand)
            else:
                self.used.add(local_of(operand))
        last = name.rsplit("::", 1)[-1]
        result = local_of(content["dest"])
        if last in QUESTION and name.startswith("core::"):
            self.branched.add(result)
            self.sources[result] = f"{arguments[0]}?" if arguments else "?"
        elif own and self.outside is not None:
            self.note(line, f"自作の関数の呼び出し {name}")
        elif self.outside is not None and self.at not in self.outside:
            self.note(line, f"原因ではない呼び出し {last}")
        else:
            self.calls.append((line, name, arguments))
            self.results.append((line, name, result))
            self.sources[result] = f"{last}({', '.join(arguments)})"

    def on_switch(self, line: int, content) -> None:
        scrutinee = content["data"]["scrutinee"]
        for kind, operand in operands(scrutinee):
            if kind != "Const":
                self.used.add(local_of(operand))
        if "Discriminant" in scrutinee:
            self.used.add(local_of(scrutinee["Discriminant"]))
        if not (
            "Discriminant" in scrutinee
            and local_of(scrutinee["Discriminant"]) in self.branched
        ):
            self.note(line, "分岐")
        for block in content["branches"]:
            self.walk(block)

    def on_loop(self, line: int, block) -> None:
        self.note(line, "繰り返し")
        self.walk(block)


def _declarations(items: list) -> dict[int, dict]:
    return {item["Ok"]["def_id"]: item["Ok"] for item in items if item and "Ok" in item}


def pattern(tables: Tables, tree: dict, node: dict | None) -> str:
    """Charon の --opaque に渡す名前。"""
    parts = []
    while node is not None:
        value = tables.get("names", node)
        kind, content = next(iter(value["elem"].items()))
        if kind == "Impl":
            if "Trait" in content:
                implementation = _declarations(tree["trait_impls"])[
                    content["Trait"]["impl_id"]
                ]
                trait = _declarations(tree["trait_decls"])[
                    implementation["impl_trait"]["id"]
                ]
                trait_name = tables.name(trait["item_meta"]["name"]).split("::", 1)[1]
                parts.append("{impl crate::" + trait_name + " for _}")
            else:
                # 型のメソッドは、impl の形では指せない（Charon が対応していない）
                parts.append("_")
        else:
            parts.append(content[0])
        node = value["parent"]
    return "::".join(["crate", *list(reversed(parts))[1:]])


def implemented_trait(tables: Tables, tree: dict, node: dict) -> str | None:
    """関数の名前 node が、自作の trait の実装のメソッドなら、その trait の名前。"""
    parent = tables.get("names", node)["parent"]
    elem = tables.get("names", parent)["elem"] if parent is not None else {}
    implemented = elem.get("Impl", {})
    if not isinstance(implemented, dict) or "Trait" not in implemented:
        return None
    implementation = _declarations(tree["trait_impls"])[implemented["Trait"]["impl_id"]]
    trait = _declarations(tree["trait_decls"])[implementation["impl_trait"]["id"]]
    meta = trait["item_meta"]
    return tables.name(meta["name"]) if meta["is_local"] else None


def opened_types(llbc: dict) -> list[str]:
    """自作のコードが、組み立てるか、欄に触る、外部の型の名前。Charon に、中身を見るように渡す。"""
    tree = llbc["translated"]
    tables = Tables(tree)
    types = _declarations(tree["type_decls"])
    found = set()

    def visit(node) -> None:
        if isinstance(node, dict):
            built = node.get("Aggregate")
            if built and isinstance(built[0], dict) and "Adt" in built[0]:
                found.add(built[0]["Adt"][0]["id"])
            projection = node.get("Projection")
            if (
                isinstance(projection, list)
                and isinstance(projection[1], dict)
                and "Field" in projection[1]
            ):
                ty = projection[0]["ty"]
                found.add(
                    ty["Value"][1].get("Adt", {}).get("id")
                    if "Value" in ty
                    else tables.structures.get(ty.get("Deduplicated"))
                )
            for value in node.values():
                visit(value)
        elif isinstance(node, list):
            for value in node:
                visit(value)

    for declaration in _declarations(tree["fun_decls"]).values():
        if declaration["item_meta"]["is_local"]:
            visit(declaration["body"])
    names = (
        tables.name(types[identifier]["item_meta"]["name"])
        for identifier in found
        if identifier in types
        and types[identifier]["kind"] == "Opaque"
        and not types[identifier]["item_meta"]["is_local"]
    )
    return sorted(
        name
        for name in names
        if not name.startswith(STANDARD_LIBRARY) and "{" not in name
    )


def judge(llbc: dict, log: str) -> list[dict]:
    """自作の関数ごとの判定。name は Rust での名前、pattern は Charon の --opaque に渡す名前、file と lines は場所、
    found は外部の関数の呼び出しのほかの文（行、内容）、calls は外部の関数の呼び出し（行、関数、渡す値）、received は受け取った引数の名前。
    自作の trait の実装のメソッドには、trait（trait の名前）と、passes（どの関数の呼び出しも数えた、accepted_function の値）も付ける。"""
    tree = llbc["translated"]
    tables = Tables(tree)
    functions = _declarations(tree["fun_decls"])
    types = _declarations(tree["type_decls"])
    outside, own = causes(log)
    results = []
    # Charon が変換できなかった自作のもの（使っていないだけのものは除く）
    for item in tree["fun_decls"]:
        if item and "Err" in item and item["Err"]["reason"] != "NotUsed":
            name = tables.name(item["Err"]["name"])
            if name.split("::")[0] == tree["crate_name"]:
                reason = json.dumps(item["Err"]["reason"], ensure_ascii=False)[:80]
                results.append(
                    {
                        "name": name,
                        "pattern": name,
                        "file": "",
                        "lines": (0, 0),
                        "verdict": UNREADABLE,
                        "found": [(0, reason)],
                        "calls": [],
                        "received": [],
                    }
                )
    # 原因は、それを含む一番内側のもの（クロージャなら、外の関数ではなくクロージャ）に付ける
    spans = {
        identifier: tables.place(declaration["item_meta"]["span"])
        for identifier, declaration in functions.items()
        if declaration["item_meta"]["is_local"]
    }

    def contains(span: Place, place: Place) -> bool:
        return span[0] == place[0] and span[1:3] <= place[1:3] and place[3:] <= span[3:]

    def inside(places: set[Place], identifier: int) -> list[int]:
        innermost = {
            p for p in places if not any(q != p and contains(p, q) for q in places)
        }
        return sorted(
            {
                p[1]
                for p in innermost
                if identifier
                == min(
                    (i for i, span in spans.items() if contains(span, p)),
                    key=lambda i: (
                        spans[i][3] - spans[i][1],
                        spans[i][4] - spans[i][2],
                    ),
                    default=None,
                )
            }
        )

    for identifier, declaration in functions.items():
        meta, body = declaration["item_meta"], declaration["body"]
        # trait の宣言の、中身の無いメソッドは、実装の側で見る。DropGlue は、Rust が自動で作る後片付け
        if (
            not meta["is_local"]
            or body == "TraitMethodWithoutDefault"
            or pattern(tables, tree, meta["name"]).endswith("::DropGlue")
        ):
            continue
        place = spans[identifier]
        result = {
            "name": tables.name(meta["name"]),
            "pattern": pattern(tables, tree, meta["name"]),
            "file": place[0],
            "lines": (place[1], place[3]),
            "found": [],
            "calls": [],
            "received": [],
        }
        trait = implemented_trait(tables, tree, meta["name"])
        if trait and isinstance(body, dict) and "Structured" in body:
            read = Function(tables, functions, types, declaration, None)
            passes: dict[str, Any] = {
                "name": result["name"],
                "found": sorted(read.found),
                "calls": read.calls,
                "received": read.received,
            }
            result["trait"], result["passes"] = trait, accepted_function(passes)
        own_causes, outside_causes = (
            inside(own, identifier),
            inside(outside, identifier),
        )
        if isinstance(body, dict) and "Extern" in body:
            result["verdict"] = EXTERN
        elif not (isinstance(body, dict) and "Structured" in body):
            result |= {
                "verdict": UNREADABLE,
                "found": [(place[1], f"中身が {json.dumps(body)[:60]}")],
            }
        elif not own_causes and not outside_causes:
            result["verdict"] = PROOF_NEEDED
        else:
            read = Function(tables, functions, types, declaration, outside)
            result |= {
                "found": sorted(read.found),
                "calls": read.calls,
                "received": read.received,
                "cause": own_causes or outside_causes,
                "verdict": OWN_WRITING
                if own_causes
                else SPLIT
                if read.found
                else ACCEPTED,
            }
        results.append(result)
    return sorted(results, key=lambda r: (r["file"], r["lines"]))


def passed_roots(arguments: list[str]) -> list[str]:
    """渡す値（self.names、name など）の、元の引数の名前。引数か、その欄でない値（計算の結果など）は、そのまま。"""
    return [
        text.split(".")[0] if re.fullmatch(r"[A-Za-z_]\w*(\.\w+)*", text) else text
        for text in arguments
    ]


def accepted_function(judged: dict) -> dict:
    """受け入れる関数の、証明の記録に入れる値（Lean での名前を除く）。関数の呼び出しが 1 つでなければ、ほかの文に数える。
    メソッドの self（つなぐ相手そのもの）は、受け取った値にも、渡す値にも数えない。"""
    calls = judged["calls"]
    shown = "、".join(f"{name}({', '.join(arguments)})" for _, name, arguments in calls)
    return {
        "rustName": judged["name"],
        "call": shown,
        "called": [name for _, name, _ in calls],
        "received": [name for name in judged["received"] if name != "self"],
        "passed": [
            name
            for name in passed_roots(calls[0][2] if calls else [])
            if name != "self"
        ],
        "otherStatements": [f"{line} 行: {what}" for line, what in judged["found"]]
        + [f"{line} 行: 2 つ目からの呼び出し {name}" for line, name, _ in calls[1:]]
        + ([] if calls else ["関数を呼ばない"]),
    }


def report(judged: list[dict]) -> str:
    """判定を、人が読む行にする（convert_and_prove の workflow のログに出す）。"""
    lines = []
    for r in judged:
        cause = f"\t原因 {r['cause']} 行" if "cause" in r else ""
        lines.append(
            f"{r['verdict']}\t{r['name']}\t{r['file']} {r['lines'][0]}-{r['lines'][1]} 行{cause}"
        )
        lines += [f"    {line} 行: {what}" for line, what in r["found"]]
        if r["verdict"] == ACCEPTED:
            lines += [
                f"    {line} 行: {name} に ({', '.join(arguments)}) を渡す"
                for line, name, arguments in r["calls"]
            ]
    return "\n".join(lines)
