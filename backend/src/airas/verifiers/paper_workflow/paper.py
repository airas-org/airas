"""論文の作成と照合。論文の原稿の文は、\\target{<節>}{<文>}（偽の節を指す文は \\negtarget{<節>}{<文>}）で、ターゲット主張の木の節を 1 つ指す。
節は、判定の木（verification/judgement.json）の、根からの名前の並び（T0/T3/C8）。同じ名前の兄弟は、2 つ目から [2] のように番号を付ける。
記録の値は \\val{<鍵>} で埋め込む。鍵は、判定の値（verification/values.json）の欄をたどる名前（outputs.meanProposed.0 など）。（名前、値）の組の並びは、名前で引く。
宣言の値は \\decl{<鍵>} で埋め込む。鍵は、宣言の値（verification/declared.json。Declarations.lean の、名前空間の外にある値の定義）の欄をたどる名前（model.revision など）。
鍵の先頭の名前（宣言の名前）は、文が指す節の下の T か C の Lean の式に出てこなければならない（PaperCheck の unboundDeclaredValues）。
ビルド（build）は、原稿の隣に、埋め込みの定義（values.tex）、埋め込んだ値の SHA-256（embedded.json）、開発用の版（review.tex と values_review.tex）を書く。
開発用の版は、文ごとに番号を振り、指す節が決まらないときと、木に無いときだけ、赤にする（真と偽は黒）。
照合（paper_check）は、論文のビルドの run の artifact と、その commit の原稿、判定の結果から、Lean の PaperCheck の値を作る。
"""

import hashlib
import json
import re
from fractions import Fraction
from pathlib import Path

from airas.infra import local_git

from ..agent_log.agent_log import rewrite_count
from ..constants import (
    DECLARATIONS,
    DECLARED,
    JUDGEMENT,
    MAIN_BRANCH,
    PAPER_ARTIFACT,
    PAPER_BUILD_WORKFLOW,
    PAPER_CHECK,
    PAPER_CLAIMS_MODULE,
    PAPER_JUDGEMENT,
    RELIABILITY_CONDITIONS,
    TARGET_CLAIMS,
    VALUES,
)
from ..declarations import write_mechanism_files
from ..lean import verify_with_lean, write_lean_files
from ..llm_as_a_judge import llm_judge
from ..shared import github

TARGET = re.compile(r"\\(neg)?target\{([^{}]+)\}\{((?:[^{}]|\{[^{}]*\})*)\}")
VALUE = re.compile(r"\\val\{([^{}]+)\}")
DECLARED_VALUE = re.compile(r"\\decl\{([^{}]+)\}")
NUMBER = re.compile(r"[0-9０-９]+")
# Lean の定義の本体（行頭の def から、次の行頭の字まで）と、名前（. の後の欄の名前は除く）
LEAN_DEFINITION = re.compile(r"^def (\w+)[^\n]*?:=(.*?)(?=^\S|\Z)", re.M | re.S)
LEAN_NAME = re.compile(r"(?<![\w.'])[A-Za-z_][\w']*")
# 本文から外すもの: コメント、参考文献の環境、文でない命令と、その引数
COMMENT = re.compile(r"(?<!\\)%.*$", re.M)
ABSTRACT = re.compile(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", re.S)
BIBLIOGRAPHY = re.compile(
    r"\\begin\{thebibliography\}.*?\\end\{thebibliography\}", re.S
)
STRUCTURAL = re.compile(
    r"\\(?:begin|end|section\*?|subsection\*?|cite|ref|label|maketitle|input|vspace|hspace)(?:\[[^\]]*\])?(?:\{[^{}]*\})*"
)
CONDITION = re.compile(
    r"/-- ((?:(?!-/).)*?) -/\s*abbrev (\w+) \(record : Record\)", re.S
)
DECIMALS = 4
SENTENCE_INSTRUCTION = """You check the sentences of a research paper against the target claims they point to.
The target claims are written in Lean 4, with the declared values they use. The Lean source is shown without its comments: a node says only what its
Lean expression and the values say. Each sentence points to one node of the claim tree: a target claim (a definition named T…), or a condition
(a definition named C…, which applies one reliability-condition definition to this study's arguments). The node is named by its path from the root,
for example T0/T3/C8.
For each node you are given its verdict (true, false, or undetermined). A sentence that points to a false node must state the negation.
The values embedded in a sentence come from the record the claims were judged on, or from the declarations (declared values: the values of the
definitions in Declarations.lean); each sentence lists them with their keys.
Decide for each sentence whether it says what its node says (with the values embedded), and nothing that the node does not say.
Answer with one JSON object and nothing else, with one entry per sentence number: {"1": {"verdict": "...", "reason": "..."}, ...}.
Each verdict is "pass", "fail", or "inconclusive". Leave the reason empty for pass."""


def lean_without_comments(text: str) -> str:
    """Lean のソースから、コメント（-- の行末まで、/- -/ の入れ子）を外す。文字列と文字の中は、そのまま残す。"""
    result, index, depth = [], 0, 0
    while index < len(text):
        pair = text[index : index + 2]
        if depth:
            depth += {"/-": 1, "-/": -1}.get(pair, 0)
            index += 2 if pair in ("/-", "-/") else 1
        elif pair == "/-":
            depth, index = 1, index + 2
        elif pair == "--":
            index = text.find("\n", index) if "\n" in text[index:] else len(text)
        elif text[index] == '"':
            end = index + 1
            while end < len(text) and text[end] != '"':
                end += 2 if text[end] == "\\" else 1
            result.append(text[index : end + 1])
            index = end + 1
        else:
            result.append(text[index])
            index += 1
    return re.sub(r"\n\s*\n+", "\n\n", "".join(result)).strip() + "\n"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def tree_nodes(node: dict, prefix: str = "") -> dict[str, dict]:
    """判定の木の、節（T と C）の名前の並び → 節。"""
    path = f"{prefix}/{node['name']}" if prefix else node["name"]
    nodes = {path: node}
    seen: dict[str, int] = {}
    for child in node["children"]:
        if child["kind"] not in ("T", "C"):
            continue
        seen[child["name"]] = seen.get(child["name"], 0) + 1
        named = child | {
            "name": child["name"]
            + (f"[{seen[child['name']]}]" if seen[child["name"]] > 1 else "")
        }
        nodes |= tree_nodes(named, path)
    return nodes


def _names_under(node: dict) -> set[str]:
    """節と、その下の T と C の名前（兄弟の番号を外したもの）。"""
    return {node["name"].split("[")[0]} | {
        name
        for child in node["children"]
        if child["kind"] in ("T", "C")
        for name in _names_under(child)
    }


def unbound_declared_values(
    pointed: list[tuple[str, str, bool]], tree: dict, target_claims: str
) -> list[tuple[str, str]]:
    """宣言の値の埋め込み（文、鍵）のうち、文が指す節の下の T と C の Lean の式に、鍵の先頭の名前（宣言の名前）が出てこないもの。"""
    used = {
        match[1]: set(LEAN_NAME.findall(match[2]))
        for match in LEAN_DEFINITION.finditer(lean_without_comments(target_claims))
    }
    nodes = tree_nodes(tree)
    unbound = []
    for text, node, _ in pointed:
        names = (
            set().union(*(used.get(name, set()) for name in _names_under(nodes[node])))
            if node in nodes
            else set()
        )
        unbound += [
            (text, key)
            for key in DECLARED_VALUE.findall(text)
            if key.split(".")[0] not in names
        ]
    return unbound


def node_verdicts(node: dict, prefix: str = "") -> dict[str, str]:
    """判定の木の、節（T と C）の名前の並びと、判定。"""
    return {path: child["verdict"] for path, child in tree_nodes(node, prefix).items()}


def value_text(values: dict, key: str) -> str:
    """鍵の値の、論文に書く文字。整数でない数は、小数点以下 4 桁。"""
    value = values
    for part in key.split("."):
        if isinstance(value, dict):
            value = value[part]
        elif part.isdigit():
            value = value[int(part)]
        else:
            value = next(
                item[1]
                for item in value
                if isinstance(item, list) and item and item[0] == part
            )
    if (
        isinstance(value, str)
        and re.fullmatch(r"-?\d+(?:/\d+)?", value)
        or isinstance(value, (int, float))
        and not isinstance(value, bool)
    ):
        number = Fraction(value)
        return (
            str(number.numerator)
            if number.denominator == 1
            else f"{float(number):.{DECIMALS}f}"
        )
    return str(value)


def _body(source: str) -> str:
    """本文（要旨と、document の中）。コメントと参考文献を除く。題は入れない。"""
    head, _, rest = COMMENT.sub("", source).partition("\\begin{document}")
    abstract = ABSTRACT.search(head)
    return BIBLIOGRAPHY.sub(
        "",
        (abstract[1] if abstract else "") + "\n" + rest.split("\\end{document}", 1)[0],
    )


def embedded_keys(source: str) -> list[str]:
    """原稿（コメントを除く）が埋め込む、記録の値の鍵。"""
    return sorted(set(VALUE.findall(COMMENT.sub("", source))))


def declared_keys(source: str) -> list[str]:
    """原稿（コメントを除く）が埋め込む、宣言の値の鍵。"""
    return sorted(set(DECLARED_VALUE.findall(COMMENT.sub("", source))))


def embedded_texts(source: str, values: dict, declared: dict) -> dict[str, str]:
    """埋め込みの名前（記録の値は鍵、宣言の値は decl: と鍵）→ 論文に書く文字。記録の値が先で、それぞれ鍵の順。"""
    return {key: value_text(values, key) for key in embedded_keys(source)} | {
        f"decl:{key}": value_text(declared, key) for key in declared_keys(source)
    }


def sentences(source: str) -> list[tuple[str, str, bool]]:
    """原稿の、節を指す文（文、節、否定の形か）。"""
    return [
        (match[3].strip(), match[2], bool(match[1]))
        for match in TARGET.finditer(_body(source))
    ]


def unpointed_sentences(source: str) -> list[str]:
    """本文のうち、節を指す文の外にある文字（見出し、図表の命令などを除く）。"""
    rest = STRUCTURAL.sub(" ", TARGET.sub(" ", _body(source)))
    rest = re.sub(r"\\[A-Za-z]+\*?|[{}~\\]", " ", rest)
    return [part.strip() for part in re.split(r"[。．\n]", rest) if part.strip()]


def written_numbers(source: str) -> list[str]:
    """本文の、埋め込み以外で書かれた数（節の名前と、文でない命令の中を除く）。"""
    body = TARGET.sub(lambda match: " " + match[3] + " ", _body(source))
    return NUMBER.findall(
        VALUE.sub(" ", DECLARED_VALUE.sub(" ", STRUCTURAL.sub(" ", body)))
    )


def _tex(text: str) -> str:
    return "".join(
        {
            "\\": "\\textbackslash{}",
            "{": "\\{",
            "}": "\\}",
            "$": "\\$",
            "&": "\\&",
            "#": "\\#",
            "_": "\\_",
            "%": "\\%",
        }.get(character, character)
        for character in text
    )


def build(source_path: str) -> None:
    """埋め込みの定義と、埋め込んだ値と、開発用の版を書く。"""
    source_file = Path(source_path)
    source = source_file.read_text(encoding="utf-8")
    values = json.loads(VALUES.read_text(encoding="utf-8"))
    declared = (
        json.loads(DECLARED.read_text(encoding="utf-8"))
        if declared_keys(source)
        else {}
    )
    verdicts = node_verdicts(json.loads(JUDGEMENT.read_text(encoding="utf-8")))
    texts = embedded_texts(source, values, declared)
    definitions = [
        "\\newcommand{\\val}[1]{\\csname val@#1\\endcsname}",
        "\\newcommand{\\decl}[1]{\\csname decl@#1\\endcsname}",
    ]
    definitions += [
        f"\\expandafter\\def\\csname {name.replace('decl:', 'decl@', 1) if name.startswith('decl:') else 'val@' + name}\\endcsname{{{_tex(text)}}}"
        for name, text in texts.items()
    ]
    (source_file.parent / "values.tex").write_text(
        "\n".join(
            definitions
            + ["\\newcommand{\\target}[2]{#2}", "\\newcommand{\\negtarget}[2]{#2}"]
        )
        + "\n",
        encoding="utf-8",
    )
    review = definitions + [
        "\\usepackage[dvipdfmx]{color}",
        "\\newcounter{sentence}",
        "\\newcommand{\\target}[2]{\\stepcounter{sentence}{\\color{\\csname color@#1\\endcsname}#2}\\textsuperscript{\\tiny\\thesentence}}",
        "\\let\\negtarget\\target",
    ]
    review += [
        f"\\expandafter\\def\\csname color@{node}\\endcsname{{{'black' if verdict in ('true', 'false') else 'red'}}}"
        for node, verdict in verdicts.items()
    ]
    review += [
        f"\\expandafter\\def\\csname color@{node}\\endcsname{{red}}"
        for _, node, _ in sentences(source)
        if node not in verdicts
    ]
    (source_file.parent / "values_review.tex").write_text(
        "\n".join(review) + "\n", encoding="utf-8"
    )
    (source_file.parent / "review.tex").write_text(
        source.replace("\\input{values}", "\\input{values_review}"), encoding="utf-8"
    )
    (source_file.parent / "embedded.json").write_text(
        json.dumps(
            [[key, _sha(text)] for key, text in texts.items()], ensure_ascii=False
        )
        + "\n",
        encoding="utf-8",
    )


def _file_at_commit(commit: str, path: str) -> str:
    """手元のリポジトリの、その commit のファイルの中身。"""
    content = local_git.file_bytes_at_commit(Path("."), commit, path)
    if content is None:
        raise ValueError(f"commit {commit} に {path} が無い")
    return content.decode()


def _latest_build(repository: str) -> dict:
    runs = github.workflow_runs(repository, PAPER_BUILD_WORKFLOW, "success", 1)
    if not runs:
        raise ValueError("成功した論文のビルドの run が無い")
    return runs[0]


def tree_definitions(node: dict) -> set[str]:
    """判定の木の C が引数を渡した、ML研究の信頼性条件の定義の名前。"""
    return ({node["definition"]} if node["kind"] == "C" else set()) | {
        name for child in node["children"] for name in tree_definitions(child)
    }


def condition_definitions(names: set[str]) -> str:
    """ML研究の信頼性条件の定義の説明（定義の doc コメント）。"""
    text = (RELIABILITY_CONDITIONS / "MlReliabilityConditions.lean").read_text(
        encoding="utf-8"
    )
    return "\n".join(
        f"{name}: {' '.join(doc.split())}"
        for doc, name in CONDITION.findall(text)
        if name in names
    )


def sentence_judgements(
    model: str,
    pointed: list[tuple[str, str, bool]],
    verdicts: dict[str, str],
    definitions: set[str],
    values: dict,
    declared: dict,
    claims: str,
) -> list[dict]:
    """文ごとの、LLM の判定（文、判定、理由）。文の埋め込みは、値に置き換え、鍵と値の並びも添えて見せる。"""

    def shown(text: str) -> str:
        embedded = [f"{key} = {value_text(values, key)}" for key in VALUE.findall(text)]
        embedded += [
            f"{key} = {value_text(declared, key)} (declared)"
            for key in DECLARED_VALUE.findall(text)
        ]
        replaced = DECLARED_VALUE.sub(
            lambda match: value_text(declared, match[1]),
            VALUE.sub(lambda match: value_text(values, match[1]), text),
        )
        return replaced + (
            f" (embedded values: {', '.join(embedded)})" if embedded else ""
        )

    question = (
        f"Target claims and declarations (Lean 4):\n\n{claims}\n\nReliability-condition definitions applied by the conditions (C) in the tree:\n\n"
        f"{condition_definitions(definitions)}\n\nVerdicts of the nodes:\n\n"
        + "\n".join(f"{node}: {verdict}" for node, verdict in verdicts.items())
        + "\n\nSentences:\n\n"
        + "\n".join(
            f"{number}. [{node}] {shown(text)}"
            for number, (text, node, _) in enumerate(pointed, 1)
        )
    )
    answer = llm_judge.read_answer(
        llm_judge._answer(model, SENTENCE_INSTRUCTION, question),
        tuple(str(n) for n in range(1, len(pointed) + 1)),
    )
    return [
        {
            "sentence": text,
            "verdict": viewpoint["verdict"],
            "reason": viewpoint["reason"],
        }
        for (text, _, _), viewpoint in zip(pointed, answer["viewpoints"], strict=False)
    ]


def paper_check(
    repository: str, source_path: str, model: str
) -> tuple[dict, list[dict]]:
    """Lean の PaperCheck の値と、文ごとの LLM の判定。"""
    build_run = _latest_build(repository)
    commit = build_run["head_sha"]
    archive = github._artifact(repository, build_run["id"], PAPER_ARTIFACT)
    name = Path(source_path).name
    built_source = archive.read(name).decode()
    source = _file_at_commit(commit, source_path)
    judged_commit = local_git.last_commit_touching(
        Path("."), commit, JUDGEMENT.as_posix()
    )
    values = json.loads(_file_at_commit(judged_commit, VALUES.as_posix()))
    declared = (
        json.loads(_file_at_commit(judged_commit, DECLARED.as_posix()))
        if declared_keys(source)
        else {}
    )
    tree = json.loads(_file_at_commit(judged_commit, JUDGEMENT.as_posix()))
    verdicts = node_verdicts(tree)
    pointed = sentences(source)
    activities = github.branch_activities(repository, MAIN_BRANCH)
    check = {
        "source": source_path,
        "buildCommit": commit,
        "sourceMatchesBuildCommit": built_source == source,
        "judgedCommit": judged_commit,
        "sentences": [(text, node) for text, node, _ in pointed],
        "unpointedSentences": unpointed_sentences(source)
        + [text for text, node, _ in pointed if node not in verdicts],
        "embeddedValueChecksums": [
            tuple(pair) for pair in json.loads(archive.read("embedded.json"))
        ],
        "judgedValueChecksums": [
            (name, _sha(text))
            for name, text in embedded_texts(source, values, declared).items()
        ],
        "unboundDeclaredValues": unbound_declared_values(
            pointed, tree, _file_at_commit(judged_commit, TARGET_CLAIMS.as_posix())
        ),
        "writtenNumbers": written_numbers(source),
        "falseNodes": sorted(
            node for node, verdict in verdicts.items() if verdict == "false"
        ),
        "negatedSentences": [text for text, _, negated in pointed if negated],
        "mainRewriteCount": rewrite_count(activities),
    }
    claims = "\n\n".join(
        lean_without_comments(_file_at_commit(judged_commit, path.as_posix()))
        for path in (DECLARATIONS, TARGET_CLAIMS)
    )
    return check, sentence_judgements(
        model, pointed, verdicts, tree_definitions(tree), values, declared, claims
    )


def verify(repository: str, source_path: str, model: str, root: str) -> None:
    """論文の検証の workflow（verify_paper.yml）。照合の結果を記録に足して、PaperClaims.lean の根の T の木を判定する。"""
    write_mechanism_files()
    check, judgements = paper_check(repository, source_path, model)
    paper_fields = {"paperCheck": check, "paperJudgements": judgements}
    record = json.loads(VALUES.read_text(encoding="utf-8")) | paper_fields
    write_lean_files.write_lean(record, write_lean_files.write_observations(record))
    PAPER_CHECK.write_text(
        json.dumps(paper_fields, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    judged = verify_with_lean.verify_with_lean(root, PAPER_CLAIMS_MODULE)
    PAPER_JUDGEMENT.write_text(
        json.dumps(judged, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    print(f"{root}: {judged['verdict']}")
