"""変換できなかった自作の関数の、判定の確かめ。Charon と Aeneas は、呼ばない（ログは実物の写し、Charon の出力は、読む欄だけを持つ小さなもの）。"""

from airas.verification.verifiers.formalization_faithfulness import pass_through

# 外部の定義（PyO3 の trait）を使う所が原因のログと、自分の計算（小数）が原因のログ
OUTSIDE_LOG = """[Info ] Imported: out/split/probe.llbc
[Warn ] Found an associated type in a trait declaration; Aeneas cannot handle such types today.
Trait declaration: pyo3::instance::BoundObject
Source: Source: '/cargo/registry/src/index.crates.io/pyo3-0.30.1/src/instance.rs', lines 30:0-30:58

This definition is (transitively) used at the following locations:
Source: 'src/lib.rs', lines 6:8-6:40

Source: '/cargo/registry/src/index.crates.io/pyo3-0.30.1/src/instance.rs', lines 30:0-30:58
Compiler source: symbolic/SymbolicToPure.ml, line 226

[Error] Unexpected
Source: '/cargo/registry/src/index.crates.io/pyo3-0.30.1/src/instance.rs', lines 38:4-38:35
[Info ] Generated the partial file (because of 1 errors, including 1 unique errors): out/split/lean/Probe.lean
"""
OWN_LOG = """[Info ] Imported: out/float_split/probe.llbc
\x1b[31m[Error]\x1b[0m Improperly typed constant value
Source: 'src/lib.rs', lines 9:18-9:21
[Warn ] Could not translate the body of function 'probe::squared_error because of previous error
Name pattern: 'probe::squared_error'
Definition span: 'src/lib.rs', lines 8:0-17:1
Source: 'src/lib.rs', lines 9:18-9:21

[Error] Improperly typed constant value
Source: '/rustc/library/core/src/ops/arith.rs', lines 515:12-515:41
[Warn ] Could not translate the body of function 'probe::mean because of previous error
Name pattern: 'probe::mean'
Definition span: 'src/lib.rs', lines 4:0-6:1
Source: '/rustc/library/core/src/ops/arith.rs', lines 515:12-515:41
"""


def test_the_causes_are_read_from_the_log_with_their_file():
    assert pass_through.causes(OUTSIDE_LOG) == ({("src/lib.rs", 6, 8, 6, 40)}, set())
    # 失敗の場所が標準ライブラリの側に出た関数（mean）は、関数の全体が原因
    assert pass_through.causes(OWN_LOG) == (
        set(),
        {("src/lib.rs", 9, 18, 9, 21), ("src/lib.rs", 4, 0, 6, 1)},
    )
    assert pass_through.causes("") == (set(), set())


class Crate:
    """Charon の出力の、判定が読む欄だけを持つもの。名前と場所は、2 回目から番号で書く（実物と同じ）。"""

    def __init__(self):
        self.identifiers = iter(range(1000))
        self.root = self.name("probe", None)
        self.functions: list[dict] = []

    def name(self, text, parent):
        content = {"elem": {"Ident": [text, 0]}, "parent": parent}
        return {"Value": [next(self.identifiers), content]}

    def span(self, begin, end, file=0):
        data = {
            "file_id": file,
            "beg": {"line": begin[0], "col": begin[1]},
            "end": {"line": end[0], "col": end[1]},
        }
        return {"Value": [next(self.identifiers), {"data": data}]}

    def function(self, text, lines, parameters=(), statements=None, local=True):
        """関数を足して、番号を返す。statements が無ければ、中身の無い外部の関数。"""
        parent = (
            {"Deduplicated": self.root["Value"][0]} if self.functions else self.root
        )
        variables = ["", *parameters, *[""] * 8]
        body = {
            "locals": {
                "arg_count": len(parameters),
                "locals": [
                    {"index": i, "name": name or None}
                    for i, name in enumerate(variables)
                ],
            },
            "body": {"statements": statements or []},
        }
        self.functions.append(
            {
                "Ok": {
                    "def_id": len(self.functions),
                    "item_meta": {
                        "name": self.name(text, parent),
                        "span": self.span((lines[0], 0), (lines[1], 1)),
                        "is_local": local,
                    },
                    "body": {"Structured": body} if local else "Opaque",
                }
            }
        )
        return len(self.functions) - 1

    def call(self, line, function, arguments, result):
        """line 行で、関数 function に、変数 arguments を渡し、戻り値を変数 result に置く文。"""
        call = {
            "func": {"Regular": {"kind": {"Fun": function}}},
            "args": [{"Move": place(argument)} for argument in arguments],
        }
        kind = {"Call": {"call": call, "dest": place(result)}}
        return {"span": self.span((line, 8), (line, 40)), "kind": kind}

    def use(self, line, target, source):
        kind = {"Assign": [place(target), {"Use": {"Move": place(source)}}]}
        return {"span": self.span((line, 0), (line, 9)), "kind": kind}

    def llbc(self):
        files = [{"id": 0, "name": {"Local": "src/lib.rs"}}]
        tree = {"crate_name": "probe", "files": files, "fun_decls": self.functions}
        return {
            "translated": tree
            | {"type_decls": [], "trait_decls": [], "trait_impls": []}
        }


def place(local):
    return {"kind": {"Local": local}, "ty": None}


def judged_one(statements, parameters=("names", "name", "value")):
    crate = Crate()
    outside = crate.function("set_item", (1, 1), local=False)
    crate.function("pass", (5, 7), parameters, statements(crate, outside))
    (judged,) = pass_through.judge(crate.llbc(), OUTSIDE_LOG)
    return judged


def test_a_function_that_only_passes_what_it_received_is_accepted():
    judged = judged_one(lambda crate, outside: [crate.call(6, outside, [1, 2, 3], 0)])
    assert judged["verdict"] == pass_through.ACCEPTED
    assert (judged["file"], judged["lines"]) == ("src/lib.rs", (5, 7))
    assert judged["pattern"] == "crate::pass" and judged["cause"] == [6]
    assert pass_through.accepted_function(judged) == {
        "rustName": "probe::pass",
        "call": "probe::set_item(names, name, value)",
        "called": ["probe::set_item"],
        "received": ["names", "name", "value"],
        "passed": ["names", "name", "value"],
        "otherStatements": [],
    }
    assert (
        "受け入れる\tprobe::pass\tsrc/lib.rs 5-7 行\t原因 [6] 行"
        in pass_through.report([judged])
    )


def test_a_value_passed_in_another_order_is_seen_in_the_record():
    judged = judged_one(lambda crate, outside: [crate.call(6, outside, [1, 3, 2], 0)])
    # 判定は受け入れるが、渡す値の並びが受け取った並びと違うので、木の条件が偽になる
    assert judged["verdict"] == pass_through.ACCEPTED
    assert pass_through.accepted_function(judged)["passed"] == [
        "names",
        "value",
        "name",
    ]


def test_a_function_that_drops_the_returned_value_or_does_more_is_to_be_split():
    dropped = judged_one(lambda crate, outside: [crate.call(6, outside, [1, 2, 3], 4)])
    assert dropped["verdict"] == pass_through.SPLIT
    assert dropped["found"] == [(6, "外部の関数の戻り値を使っていない probe::set_item")]
    # 戻り値を、そのまま返す（変数 0 に移す）なら、捨てていない
    returned = judged_one(
        lambda crate, outside: [
            crate.call(6, outside, [1, 2, 3], 4),
            crate.use(6, 0, 4),
        ]
    )
    assert returned["verdict"] == pass_through.ACCEPTED

    def with_own_call(crate, outside):
        own = crate.function("helper", (1, 3), (), [])
        return [crate.call(6, outside, [1, 2, 3], 0), crate.call(6, own, [2], 5)]

    crate = Crate()
    outside = crate.function("set_item", (1, 1), local=False)
    statements = with_own_call(crate, outside)
    crate.function("pass", (5, 7), ("names", "name", "value"), statements)
    judged = {r["name"]: r for r in pass_through.judge(crate.llbc(), OUTSIDE_LOG)}
    assert judged["probe::pass"]["verdict"] == pass_through.SPLIT
    assert (6, "自作の関数の呼び出し probe::helper") in judged["probe::pass"]["found"]
    # 原因の行を含まない関数は、証明が必要
    assert judged["probe::helper"]["verdict"] == pass_through.PROOF_NEEDED


def test_a_cause_in_own_computation_is_not_accepted():
    crate = Crate()
    outside = crate.function("set_item", (1, 1), local=False)
    crate.function("mean", (4, 6), ("a",), [crate.call(5, outside, [1], 0)])
    (judged,) = pass_through.judge(crate.llbc(), OWN_LOG)
    assert judged["verdict"] == pass_through.OWN_WRITING


def test_the_passed_values_are_reduced_to_the_received_arguments():
    passed = pass_through.passed_roots(["self.names", "name", "i64(column)?", "(a, b)"])
    assert passed == ["self", "name", "i64(column)?", "(a, b)"]


def test_a_method_of_a_trait_may_pass_what_it_received_to_an_own_function():
    crate = Crate()
    own = crate.function("ste", (1, 3), ("pred", "truth"), [])

    def method(line, arguments):
        parameters = ("self", "pred", "truth")
        statements = [crate.call(line, own, arguments, 0)]
        return crate.function("ste", (line - 1, line + 1), parameters, statements)

    methods = [method(6, [2, 3]), method(10, [3, 2])]
    llbc = crate.llbc()
    tree = llbc["translated"]
    trait = {"name": crate.name("Outside", crate.root), "is_local": True}
    tree["trait_decls"] = [{"Ok": {"def_id": 0, "item_meta": trait}}]
    tree["trait_impls"] = [{"Ok": {"def_id": 0, "impl_trait": {"id": 0}}}]
    for number in methods:
        name = crate.functions[number]["Ok"]["item_meta"]["name"]["Value"][1]
        implementation = {"elem": {"Impl": {"Trait": {"impl_id": 0}}}}
        name["parent"] = {"Value": [500 + number, implementation | {"parent": None}]}
        implementation["parent"] = {"Deduplicated": crate.root["Value"][0]}
        name["parent"]["Value"][1] = implementation
    judged = [r for r in pass_through.judge(llbc, "") if "trait" in r]
    # すべて変換できても、trait の実装は読む。self は、値に数えない
    assert [r["trait"] for r in judged] == ["probe::Outside"] * 2
    assert judged[0]["passes"] == {
        "rustName": "probe::{impl}::ste",
        "call": "probe::ste(pred, truth)",
        "called": ["probe::ste"],
        "received": ["pred", "truth"],
        "passed": ["pred", "truth"],
        "otherStatements": [],
    }
    assert judged[1]["passes"]["passed"] == ["truth", "pred"]
