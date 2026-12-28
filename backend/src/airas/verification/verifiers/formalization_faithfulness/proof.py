"""Rust の実装が仕様 S のとおりであることの、証明の検査。

宣言した commit の Rust を Aeneas で Lean に変換し直して、commit した Lean（verification/lean/Generated）と比べ、証明のファイル（verification/lean/Proofs）の定理を Lean に問い合わせる。
実装 ste.smape の定理は、Proofs/ste.lean の Proofs.ste.smape_eq_spec。定理は、部品の形（Specifications.ImplementationContract）か、つなぎの形（Specifications.PipelineContract）で書く。
つなぎは、部品をじかに呼び、外部の関数を、trait を通して呼ぶ。定理は、trait に渡した値と順番を言うので、trait の実装が、受け取った値を 1 つの関数に渡すだけかは、
境目の形（Specifications.InterfaceContract）の定理（src/ask.rs のメソッド send なら、Proofs.ask.send_interface）で確かめる。Lean に変換できないメソッドには定理を書けないので、Rust のコードから機械的に読む。
定理が頼る公理は、変換のときの名前の表で、外部の関数と型、証明せずに受け入れた自作の関数、それ以外に分ける。それ以外に頼る定理は、証明として数えない。
証明できていない実装には、その理由を付ける（木では未検証になる）。仕様と違うと言っているのではない。
外部のクレートは検証せず、定理が頼るものの名前と版を出す（木では、信頼したものとして並ぶ）。
"""

import io
import json
import re
import secrets
import tarfile
import tempfile
from pathlib import Path

from airas.infra import lake, local_git, rust_tools
from airas.verification import declarations
from airas.verification._shared import declared_specification
from airas.verification.constants import GENERATED_MODULE, LEAN, PROOFS_MODULE
from airas.verification.verifiers.formalization_faithfulness import conversion
from airas.verification.verifiers.lean import code_specification

STANDARD_AXIOMS = ("propext", "Classical.choice", "Quot.sound")
STANDARD_LIBRARY = ("core", "alloc", "std")
FORMS = {
    "ImplementationContract": "部品の形（ImplementationContract）",
    "PipelineContract": "つなぎの形（PipelineContract）",
}
AGREEMENTS = ("Specifications.Exactly", "Specifications.Within")
PRINT_PROOF = Path(__file__).parent / "print_proof.lean"
# ファイルの名前が、モジュールの名前に入らないもの
CRATE_ROOTS = ("lib", "main", "mod")


def unchecked(name: str, reason: str) -> dict:
    """証明を検査できていない実装の結果。"""
    return {
        "implementation": name,
        "specification": declared_specification.implementations()[name][
            "specification"
        ],
        "specificationCheck": {
            "built": False,
            "declarationsOutsideLibrary": ["(検査できなかった)"],
            "namesMissingFromLibrary": [],
        },
        "theoremName": f"{PROOFS_MODULE}.{name}_eq_spec",
        "form": "",
        "statement": "",
        "definitions": [],
        "axioms": [],
        "externals": [],
        "accepted": [],
        "convertedAgain": False,
        "unprovedReasons": [reason],
        "judgement": {
            "verdict": "inconclusive",
            "reason": "証明がまだ無いので、定理の式を判定していない",
        },
        "crates": [],
        "standardLibrary": [],
    }


def generated_name(crate: Path, crate_name: str, file: Path, function: str) -> str:
    """ファイル file の関数 function に、Aeneas が付ける名前（クレート.モジュール.関数）。"""
    modules = list(file.relative_to(crate / "src").with_suffix("").parts)
    if modules[-1] in CRATE_ROOTS:
        modules.pop()
    return ".".join([crate_name, *modules, function])


def external_crates(metadata: dict) -> tuple[dict[str, str], list[str]]:
    """直接の依存の、コードでの名前 → 「名前 版」と、Cargo.lock にある外部のクレートのすべて（「名前 版」）。"""
    shown = {
        package["id"]: f"{package['name']} {package['version']}"
        for package in metadata["packages"]
        if package["source"] is not None
    }
    resolve = metadata["resolve"]
    root = next(node for node in resolve["nodes"] if node["id"] == resolve["root"])
    direct = {
        dependency["name"]: shown[dependency["pkg"]]
        for dependency in root["deps"]
        if dependency["pkg"] in shown
    }
    return direct, sorted(shown.values())


def direct_crates(metadata: dict) -> dict[str, dict]:
    """外部のクレートの、コードでの名前 → その package（版が違うものが複数あれば、すべて）と、それを含む直接の依存のクレートの名前（名前の順）。
    直接の依存は、自作のクレート（リポジトリの中のクレート）が、Cargo.toml に書いたもの。自分が直接の依存なら、自分の名前も入る。"""
    packages = {package["id"]: package for package in metadata["packages"]}
    resolve = metadata["resolve"]
    dependencies = {
        node["id"]: [dependency["pkg"] for dependency in node["deps"]]
        for node in resolve["nodes"]
    }

    def reachable(start: str, own: bool) -> list[str]:
        """start から、依存をたどって届くもの。own なら、自作のクレートだけをたどる。"""
        found = [start]
        for current in found:
            if not own or packages[current]["source"] is None:
                found += [d for d in dependencies.get(current, []) if d not in found]
        return found

    crates: dict[str, dict] = {}
    for direct in reachable(resolve["root"], own=True):
        if packages[direct]["source"] is None:
            continue
        for inside in reachable(direct, own=False):
            crate = crates.setdefault(
                conversion.code_name(packages[inside]), {"packages": [], "through": []}
            )
            if packages[inside] not in crate["packages"]:
                crate["packages"].append(packages[inside])
            crate["through"] = sorted({*crate["through"], packages[direct]["name"]})
    return crates


def classify_axioms(
    axioms: list[str],
    methods: list[dict],
    converted: dict,
    crates: dict[str, dict],
    declared: list[str],
    interfaces: dict[tuple, str],
) -> dict:
    """定理が頼る公理を、名前の表で分ける。externals は外部の関数と型、accepted は証明せずに受け入れた自作の関数、
    externC は自作の宣言で呼ぶ外部の C の関数、others はそれ以外（externC と others は、証明として数えない）、
    functions は、定理がじかに頼る、外部の関数と受け入れた関数、crates は頼る外部のクレート（名前と版）、standardLibrary は頼る Rust の標準ライブラリのクレート。
    methods は、つなぎの関数が受け取る trait の実装のメソッド（trait_methods）。受け入れた関数として、accepted に足す。
    受け入れた自作の関数が呼ぶ外部の関数も、externals に入れる（公理の一覧には出ないため）。クレートが分からないものは unknownCalls。
    converted は変換の結果（conversion.convert）、crates は direct_crates の値、declared は宣言したクレート、interfaces は、メソッドの場所 → 証明になっている、境目の形の定理の名前。"""
    keys = ("externals", "accepted", "externC", "others", "functions", "crates")
    found: dict = {key: [] for key in (*keys, "standardLibrary", "unknownCalls")}
    table = converted["table"]

    def count_external(lean_name: str, rust_name: str) -> bool:
        """外部の関数か型を、そのクレートのものに数える。どのクレートのものか分からなければ、数えずに False。"""
        crate = rust_name.split("::")[0]
        if crate in STANDARD_LIBRARY:
            through = crate
            found["standardLibrary"].append(crate)
        elif crate in crates:
            names = crates[crate]["through"]
            through = next((name for name in names if name in declared), names[0])
            found["crates"] += [
                f"{package['name']} {package['version']}"
                for code_name in {crate, conversion.code_name({"name": through})}
                for package in crates.get(code_name, {"packages": []})["packages"]
                if code_name == crate or package["name"] == through
            ]
        else:
            return False
        found["externals"].append(
            {"name": lean_name, "rustName": rust_name, "crate": through}
        )
        return True

    def accept(lean_name: str, function: dict) -> None:
        hidden = ("file", "lines", "called", "trait")
        shown = {key: value for key, value in function.items() if key not in hidden}
        place = (function["file"], tuple(function["lines"]))
        found["accepted"].append(
            {"name": lean_name}
            | shown
            | {"interfaceTheorem": interfaces.get(place, "")}
        )
        found["unknownCalls"] += [
            called
            for called in function["called"]
            if not called.startswith(f"{converted['name']}::")
            and not count_external("", called)
        ]

    for axiom in axioms:
        if axiom in STANDARD_AXIOMS:
            continue
        # 変換が足した小数の型（名前だけの型）は、Rust の組み込みの型
        if axiom in [f"{converted['name']}.{f}" for f in conversion.FLOATS]:
            rust_name = axiom.rsplit(".", 1)[1].lower()
            found["externals"].append(
                {"name": axiom, "rustName": rust_name, "crate": "core"}
            )
            found["standardLibrary"].append("core")
            continue
        kind, entry = table.get(axiom, ("", None))
        if entry is None:
            found["others"].append(axiom)
            continue
        if entry["is_local"]:
            place = entry["source"]
            lines = (place["begin_line"], place["end_line"])
            # 同じ場所に自作の関数が 2 つあれば、どちらかを決められないので、受け入れた関数に数えない
            alone = kind == "functions" and 1 == sum(
                k == "functions" and e["is_local"] and e["source"] == place
                for k, e in table.values()
            )
            accepted = [
                function
                for function in converted["accepted"]
                if alone
                and (function["file"], tuple(function["lines"]))
                == (place["file"], lines)
            ]
            if len(accepted) == 1:
                accept(axiom, accepted[0])
                found["functions"].append(axiom)
            elif alone and (place["file"], lines) in [
                (file, tuple(extern_lines))
                for file, extern_lines in converted["externC"]
            ]:
                found["externC"].append(axiom)
            else:
                found["others"].append(axiom)
            continue
        if not count_external(axiom, entry["rust_name"]):
            found["others"].append(axiom)
        elif kind != "types":
            found["functions"].append(axiom)
    for method in methods:
        accept(lean_name_at(table, method) or "", method)
    return found | {
        "crates": sorted(set(found["crates"])),
        "standardLibrary": sorted(set(found["standardLibrary"])),
    }


def lean_name_at(table: dict, function: dict) -> str | None:
    """自作の関数 function（file、lines）の、Lean での名前。同じ場所に関数が 1 つでなければ None。"""
    place = (function["file"], tuple(function["lines"]))
    names = [
        lean_name
        for lean_name, (kind, entry) in table.items()
        if kind == "functions"
        and entry["is_local"]
        and place
        == (
            entry["source"]["file"],
            (entry["source"]["begin_line"], entry["source"]["end_line"]),
        )
    ]
    return names[0] if len(names) == 1 else None


def interface_questions(converted: dict) -> dict[str, tuple[tuple, str, str]]:
    """trait の実装のメソッドごとの、境目の形の定理の名前 → （メソッドの場所、Lean での名前、呼ぶ外部の関数の Lean での名前）。
    Lean に名前が無いメソッドと、外部の関数を 1 つだけ呼ぶのでないメソッドには、定理を書けない。"""
    table = converted["table"]
    outside = {
        entry["rust_name"]: lean_name
        for lean_name, (kind, entry) in table.items()
        if kind == "functions" and not entry["is_local"]
    }
    questions = {}
    for method in converted["methods"]:
        wrapper = lean_name_at(table, method)
        if wrapper and len(method["called"]) == 1 and method["called"][0] in outside:
            short = method["rustName"].rsplit("::", 1)[-1]
            theorem = f"{PROOFS_MODULE}.{Path(method['file']).stem}.{short}_interface"
            place = (method["file"], tuple(method["lines"]))
            questions[theorem] = (place, wrapper, outside[method["called"][0]])
    return questions


def interface_proved(answer: dict | str, outside: str, converted: dict) -> bool:
    """境目の形の定理が、メソッドが、受け取った値を外部の関数 outside に渡すだけであることの、証明になっているか。
    頼ってよい公理は、標準の公理、outside、外部の型。"""
    if isinstance(answer, str) or answer["form"] != "InterfaceContract":
        return False
    table = converted["table"]
    floats = [f"{converted['name']}.{f}" for f in conversion.FLOATS]

    def allowed(axiom: str) -> bool:
        kind, entry = table.get(axiom, ("", None))
        return (
            axiom in (*STANDARD_AXIOMS, outside, *floats)
            or entry is not None
            and kind == "types"
            and not entry["is_local"]
        )

    return (
        answer["wrapperIsFunction"]
        and answer["outsideIsFunction"]
        and not answer["binders"]
        and all(allowed(axiom) for axiom in answer["axioms"])
    )


def trait_methods(
    taken_types: list[str], converted: dict
) -> tuple[list[dict], list[str]]:
    """つなぎの関数が受け取る自作の trait の、実装のメソッド（受け入れた関数と同じ形）と、つなぎの証明にならない理由。
    taken_types は関数が受け取る型の Lean での名前。"""
    table = converted["table"]
    traits = {
        entry["rust_name"]
        for kind, entry in (table.get(name, ("", {})) for name in taken_types)
        if kind == "trait_decls" and entry["is_local"]
    }
    methods = [m for m in converted["methods"] if m["trait"] in traits]
    missing = sorted(traits - {method["trait"] for method in methods})
    unknown = sorted(
        {
            called
            for method in methods
            for called in method["called"]
            if called.startswith(f"{converted['name']}::")
        }
    )
    reasons = []
    if missing:
        reasons.append(
            f"trait の実装が、src/lib.rs からたどれるファイルに無い: {'、'.join(missing)}"
        )
    if unknown:
        reasons.append(
            f"trait の実装が、自作の関数を呼ぶ（部品は、trait を通さずに、じかに呼ぶ）: {'、'.join(unknown)}"
        )
    return methods, reasons


def convert_again(crate: Path, metadata: dict) -> tuple[dict | None, set[str], str]:
    """クレートを Lean に変換し直し、変換の結果（できなければ None）、できたモジュールの名前、commit した Lean と違う理由（同じなら空）を返す。"""
    with tempfile.TemporaryDirectory() as temporary:
        destination = Path(temporary).resolve()
        try:
            converted = conversion.convert(crate, metadata, destination)
        except (OSError, RuntimeError) as error:
            return None, set(), f"Rust を Lean に変換できない（{error}）"
        files = sorted(destination.glob("*.lean"))
        different = [
            file.name
            for file in files
            if not (committed := LEAN / GENERATED_MODULE / file.name).is_file()
            or committed.read_bytes() != file.read_bytes()
        ]
        return (
            converted,
            {f"{GENERATED_MODULE}.{file.stem}" for file in files},
            (
                f"Rust から変換し直した Lean が、commit したもの（{', '.join(different)}）と違う"
                if different
                else ""
            ),
        )


def read_answers(lean_output: str, password: str) -> dict[str, dict | None]:
    """Lean の出力から、定理ごとの答えを読む。合言葉の付いた行だけを読む。無い定理は None。"""
    return {
        name: json.loads(answer)
        for name, answer in re.findall(
            rf"^PROOF {password} (\S+) (.*)$", lean_output, re.M
        )
    }


def ask_lean(questions: dict[str, tuple[str, str]]) -> dict[str, dict | str]:
    """定理ごとの、Lean の答え。答えが無ければ、その理由の文。questions は、定理の名前 → （Rust から変換した関数、仕様か、包まれる関数の名前）。"""
    modules = {theorem: ".".join(theorem.split(".")[:2]) for theorem in questions}
    failed: dict[str, str] = {}
    for module in sorted(set(modules.values())):
        file = Path(*module.split(".")).with_suffix(".lean")
        if not (LEAN / file).is_file():
            failed[module] = f"証明のファイル {(LEAN / file).as_posix()} が無い"
            continue
        built, output = lake.try_build(LEAN, module)
        if not built:
            errors = output[output.find("error:") :] if "error:" in output else output
            failed[module] = f"{module} のビルドが失敗した: {errors[:2000]}"
    asked = {t: q for t, q in questions.items() if modules[t] not in failed}
    if not asked:
        return {theorem: failed[module] for theorem, module in modules.items()}
    password = secrets.token_hex(16)
    imports = "\n".join(f"import {m}" for m in sorted({modules[t] for t in asked}))
    path = LEAN / "ProofQueries.lean"
    path.write_text(
        f"import Lean\nimport Declarations\n{imports}\n\n{PRINT_PROOF.read_text(encoding='utf-8')}\n"
        + "\n".join(
            f'#print_proof "{password}" "{theorem}" "{function}" "{other}"'
            for theorem, (function, other) in asked.items()
        )
        + "\n",
        encoding="utf-8",
    )
    try:
        output = lake.run_lean_file(LEAN, path.name).stdout
    finally:
        path.unlink()
    found = read_answers(output, password)
    answers: dict[str, dict | str] = {}
    for theorem, module in modules.items():
        if module in failed:
            answers[theorem] = failed[module]
        elif theorem not in found:
            answers[theorem] = f"Lean が答えを出していない: {output[-1000:]}"
        else:
            answers[theorem] = found[theorem] or f"定理 {theorem} が無い"
    return answers


def unproved_reasons(
    answer: dict,
    function: str,
    specification: str,
    modules: set[str],
    classified: dict,
) -> list[str]:
    """定理があっても、実装が仕様どおりであることの証明になっていない理由。classified は、定理が頼る公理を分けたもの（classify_axioms）。"""
    reasons = []
    form = answer["form"]
    if form not in FORMS:
        return [
            "定理の式が、部品の形（Specifications.ImplementationContract）でも、つなぎの形（Specifications.PipelineContract）でもない"
        ]
    # 総称の関数の定理は、型と、trait の実装（Rust から変換した Lean か、Aeneas のライブラリのもの）を、先頭の ∀ で受け取る
    if any(
        binder != "Sort" and binder not in modules and not binder.startswith("Aeneas")
        for binder in answer["binders"]
    ):
        reasons.append(
            "定理の式の先頭の ∀ に、型と、Rust から変換した trait の実装のほかのものがある"
        )
    if not answer["rustMentionsFunction"]:
        reasons.append(
            f"定理の式の Rust の側に、Rust から変換した関数 {function} が出てこない"
        )
    elif answer["functionModule"] not in modules:
        reasons.append(f"{function} が、Aeneas が出した Lean のものでない")
    if form == "ImplementationContract":
        if not answer["specificationIsDeclared"]:
            reasons.append(
                f"定理の式の仕様が、宣言した仕様 Specifications.{specification} でない"
            )
    elif not answer["specifiedMentionsSpecification"]:
        reasons.append(
            f"定理の式の正本の側に、宣言した仕様 Specifications.{specification} が出てこない"
        )
    if answer["agreement"] not in AGREEMENTS:
        reasons.append(f"一致の意味が、{'、'.join(AGREEMENTS)} のどちらでもない")
    if classified["functions"]:
        reasons.append(
            "外部の関数か、受け入れた自作の関数を、trait を通さずに呼ぶ（つなぎの形で、trait を通して呼ぶ）"
        )
    if classified["externC"]:
        reasons.append(
            f"自作の宣言で呼ぶ外部の C の関数に頼る（どのライブラリの関数かを確かめる仕組みが、まだ無い）: {'、'.join(classified['externC'])}"
        )
    if classified["unknownCalls"]:
        reasons.append(
            f"受け入れた自作の関数が呼ぶ外部の関数の、クレートが分からない: {'、'.join(classified['unknownCalls'])}"
        )
    others = classified["others"]
    if "sorryAx" in others:
        reasons.append("証明に sorry が残っている")
    if others := [axiom for axiom in others if axiom != "sorryAx"]:
        reasons.append(
            f"{'、'.join(STANDARD_AXIOMS)}、外部の関数と型、受け入れた自作の関数のほかの公理に頼る: {'、'.join(others)}"
        )
    return reasons


def definition_text(definition: dict) -> str:
    """証明のファイルの定義の、Lean の文。"""
    file = LEAN / Path(*definition["module"].split(".")).with_suffix(".lean")
    lines = file.read_text(encoding="utf-8").splitlines()
    return "\n".join(lines[definition["start"] - 1 : definition["end"]])


def _nearest_crate(root: Path, file: Path) -> Path:
    for folder in file.parents:
        if (folder / "Cargo.toml").is_file():
            return folder
        if folder == root:
            break
    raise ValueError(f"{file.relative_to(root)} の上のフォルダに、Cargo.toml が無い")


def _crate_checks(
    crate: Path, codes: dict[str, dict], files: dict[str, Path]
) -> tuple[dict[str, dict], list[str]]:
    """1 つのクレートの中の実装の、検査の結果と、そのクレートの Cargo.lock にある外部のクレート。"""
    metadata = rust_tools.metadata(crate)
    crate_name = conversion.code_name(conversion.root_package(metadata))
    direct, locked = external_crates(metadata)
    crates = direct_crates(metadata)
    converted, modules, different = convert_again(crate, metadata)
    library = [
        {"name": part, "found": part.split(".")[0] in direct}
        for part in declarations.library_names()
    ]
    declared = declared_specification.implementations()
    checks = {name: unchecked(name, "") for name in files}
    questions = {
        name: (
            generated_name(crate, crate_name, files[name], codes[name]["name"]),
            check["specification"],
        )
        for name, check in checks.items()
    }
    wrappers = interface_questions(converted) if converted is not None else {}
    answers = ask_lean(
        {
            checks[name]["theoremName"]: (function, f"Specifications.{specification}")
            for name, (function, specification) in questions.items()
        }
        | {
            theorem: (wrapper, outside)
            for theorem, (_, wrapper, outside) in wrappers.items()
        }
    )
    interfaces = {
        place: theorem
        for theorem, (place, _, outside) in wrappers.items()
        if converted is not None
        and interface_proved(answers[theorem], outside, converted)
    }
    for name, check in checks.items():
        answer = answers[check["theoremName"]]
        reasons = [different] if different else []
        named = {
            part.split(".")[0]
            for part in code_specification.library_parts(check["specification"])
        }
        check["crates"] = sorted(
            shown for part, shown in direct.items() if part in named
        )
        if isinstance(answer, str):
            reasons.append(answer)
        else:
            check["form"] = FORMS.get(answer["form"], "")
            check["statement"] = answer["statement"]
            check["definitions"] = [definition_text(d) for d in answer["definitions"]]
            check["axioms"] = answer["axioms"]
            # 変換し直せなかったときは、名前の表が無く、公理を分けられない（理由は、もう付いている）
            if converted is not None:
                methods, missing = (
                    trait_methods(answer["takenTypes"], converted)
                    if answer["form"] == "PipelineContract"
                    else ([], [])
                )
                reasons += missing
                classified = classify_axioms(
                    answer["axioms"],
                    methods,
                    converted,
                    crates,
                    declared[name]["crates"],
                    interfaces,
                )
                reasons += unproved_reasons(
                    answer, *questions[name], modules, classified
                )
                check["externals"] = classified["externals"]
                check["accepted"] = classified["accepted"]
                check["crates"] = sorted({*check["crates"], *classified["crates"]})
                check["standardLibrary"] = classified["standardLibrary"]
        check["specificationCheck"] = code_specification.specification_check(
            library, check["specification"]
        )
        check["convertedAgain"] = not different
        check["unprovedReasons"] = reasons
    return checks, locked


def proof_checks(
    sources: dict[str, str | None], names: list[str]
) -> tuple[list[dict], list[str]]:
    """Rust の実装 names の、証明の検査の結果（LLM の判定を除く）と、Cargo.lock にある外部のクレート。"""
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary).resolve()
        archive = local_git.archive(Path("."), declarations.declared_commit())
        with tarfile.open(fileobj=io.BytesIO(archive)) as opened:
            opened.extractall(root, filter="data")
        codes = {
            name: declared_specification.declared_code(sources, name)[0]
            for name in names
        }
        files = {name: root / code["path"] for name, code in codes.items()}
        crates = {name: _nearest_crate(root, file) for name, file in files.items()}
        checks: dict[str, dict] = {}
        locked: set[str] = set()
        for crate in sorted(set(crates.values())):
            inside = {name: files[name] for name in names if crates[name] == crate}
            try:
                found, crates_locked = _crate_checks(crate, codes, inside)
            except Exception as error:
                found = {
                    name: unchecked(name, f"証明を検査できなかった（{error}）")
                    for name in inside
                }
                crates_locked = []
            checks |= found
            locked.update(crates_locked)
    return [checks[name] for name in names], sorted(locked)
