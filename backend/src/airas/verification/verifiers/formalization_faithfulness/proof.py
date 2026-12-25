"""Rust の実装が仕様 S のとおりに計算することの、証明の検査。

宣言した commit の Rust を Aeneas で Lean に変換し直して、commit した Lean（verification/lean/Generated）と比べ、証明のファイル（verification/lean/Proofs）の定理を Lean に問い合わせる。
実装 ste.smape の定理は、Proofs/ste.lean の Proofs.ste.smape_eq_spec。
証明できていない実装には、その理由を付ける（木では未検証になる）。仕様と違うと言っているのではない。
外部のクレートは検証せず、実装が使うものの名前と版を出す（木では、信頼しているものとして並ぶ）。
"""

import io
import json
import re
import secrets
import tarfile
import tempfile
from collections.abc import Iterable
from pathlib import Path

from airas.infra import lake, local_git, rust_tools
from airas.verification import declarations
from airas.verification._shared import declared_specification
from airas.verification.constants import GENERATED_MODULE, LEAN, PROOFS_MODULE
from airas.verification.verifiers.lean import code_specification

STANDARD_AXIOMS = ("propext", "Classical.choice", "Quot.sound")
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
        "statement": "",
        "definitions": [],
        "axioms": [],
        "convertedAgain": False,
        "unprovedReasons": [reason],
        "judgement": {
            "verdict": "inconclusive",
            "reason": "証明がまだ無いので、定理の式を判定していない",
        },
        "crates": [],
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


def reached_files(texts: dict[Path, str], file: Path) -> list[Path]:
    """file と、そこから名前でたどれる、自作のファイル。"""
    found = [file]
    for path in found:
        found += [
            other
            for other in texts
            if other not in found and re.search(rf"\b{other.stem}\b", texts[path])
        ]
    return found


def crates_in(texts: Iterable[str], direct: dict[str, str]) -> set[str]:
    """コードが使う外部のクレート（「名前 版」）。direct は、コードでの名前 → 「名前 版」。"""
    code = "\n".join(texts)
    return {
        crate
        for name, crate in direct.items()
        if re.search(rf"\b{name}::|\b(?:use|extern crate) {name}\b", code)
    }


def convert_again(crate: Path, name: str) -> tuple[set[str], str]:
    """クレートを Lean に変換し直し、できたモジュールの名前と、commit した Lean と違う理由（同じなら空）を返す。"""
    with tempfile.TemporaryDirectory() as temporary:
        destination = Path(temporary).resolve()
        try:
            rust_tools.convert_to_lean(crate, name, destination)
        except (OSError, RuntimeError) as error:
            return set(), f"Rust を Lean に変換できない（{error}）"
        files = sorted(destination.glob("*.lean"))
        different = [
            file.name
            for file in files
            if not (committed := LEAN / GENERATED_MODULE / file.name).is_file()
            or committed.read_bytes() != file.read_bytes()
        ]
        return {f"{GENERATED_MODULE}.{file.stem}" for file in files}, (
            f"Rust から変換し直した Lean が、commit したもの（{', '.join(different)}）と違う"
            if different
            else ""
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
    """定理ごとの、Lean の答え。答えが無ければ、その理由の文。questions は、定理の名前 → （Rust から変換した関数、仕様の名前）。"""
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
            f'#print_proof "{password}" "{theorem}" "{function}" "Specifications.{specification}"'
            for theorem, (function, specification) in asked.items()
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
    answer: dict, function: str, specification: str, modules: set[str]
) -> list[str]:
    """定理があっても、実装が仕様どおりであることの証明になっていない理由。"""
    reasons = []
    if not answer["mentionsFunction"]:
        reasons.append(f"定理の式に、Rust から変換した関数 {function} が出てこない")
    elif answer["functionModule"] not in modules:
        reasons.append(f"{function} が、Aeneas が出した Lean のものでない")
    if not answer["mentionsSpecification"]:
        reasons.append(f"定理の式に、仕様 Specifications.{specification} が出てこない")
    others = [axiom for axiom in answer["axioms"] if axiom not in STANDARD_AXIOMS]
    if "sorryAx" in others:
        reasons.append("証明に sorry が残っている")
    if others := [axiom for axiom in others if axiom != "sorryAx"]:
        reasons.append(
            f"{'、'.join(STANDARD_AXIOMS)} のほかの公理に頼る: {'、'.join(others)}"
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
    crate_name = next(
        package["name"].replace("-", "_")
        for package in metadata["packages"]
        if package["id"] == metadata["resolve"]["root"]
    )
    direct, locked = external_crates(metadata)
    modules, different = convert_again(crate, crate_name)
    texts = {
        path: path.read_text(encoding="utf-8") for path in (crate / "src").rglob("*.rs")
    }
    library = [
        {"name": part, "found": part.split(".")[0] in direct}
        for part in declarations.library_names()
    ]
    checks = {name: unchecked(name, "") for name in files}
    questions = {
        name: (
            generated_name(crate, crate_name, files[name], codes[name]["name"]),
            check["specification"],
        )
        for name, check in checks.items()
    }
    answers = ask_lean(
        {checks[name]["theoremName"]: question for name, question in questions.items()}
    )
    used: dict[str, set[str]] = {}
    for name, check in checks.items():
        answer = answers[check["theoremName"]]
        reasons = [different] if different else []
        if isinstance(answer, str):
            reasons.append(answer)
        else:
            reasons += unproved_reasons(answer, *questions[name], modules)
            check["statement"] = answer["statement"]
            check["definitions"] = [definition_text(d) for d in answer["definitions"]]
            check["axioms"] = answer["axioms"]
        check["specificationCheck"] = code_specification.specification_check(
            library, check["specification"]
        )
        check["convertedAgain"] = not different
        check["unprovedReasons"] = reasons
        named = {
            part.split(".")[0]
            for part in code_specification.library_parts(check["specification"])
        }
        used[name] = crates_in(
            (texts[path] for path in reached_files(texts, files[name])), direct
        ) | {shown for part, shown in direct.items() if part in named}
    # main.rs などだけが使い、どの実装のものか決まらないクレートは、すべての実装に付ける
    others = crates_in(texts.values(), direct).difference(*used.values())
    for name, check in checks.items():
        check["crates"] = sorted(used[name] | others)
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
