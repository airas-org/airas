"""論文の照合の事実。論文のビルドの run の artifact と、その commit の原稿、判定の結果から、Lean の PaperCheck の値を作る。

宣言の値の鍵の先頭の名前（宣言の名前）は、文が指す節の下の T か C の Lean の式に出てこなければならない（PaperCheck の unboundDeclaredValues）。
"""

import json
import re
from pathlib import Path

from airas.core.research_paths import MAIN_BRANCH, PAPER_ARTIFACT, PAPER_BUILD_WORKFLOW
from airas.infra import local_git
from airas.infra.github_client import GithubClient
from airas.verification._shared.paper_markup import (
    DECLARED_VALUE,
    TARGET,
    VALUE,
    declared_keys,
    embedded_keys,
    embedded_texts,
    manuscript_body,
    named_children,
    node_verdicts,
    sentences,
    text_sha256,
    tree_nodes,
)
from airas.verification.constants import (
    DECLARATIONS,
    DECLARED,
    JUDGEMENT,
    TARGET_CLAIMS,
    VALUES,
)
from airas.verification.observation_and_record.record import _artifacts

NUMBER = re.compile(r"[0-9０-９]+")
# Lean の定義の本体（行頭の def から、次の行頭の字まで）と、名前（. の後の欄の名前は除く）
LEAN_DEFINITION = re.compile(r"^def (\w+)[^\n]*?:=(.*?)(?=^\S|\Z)", re.M | re.S)
LEAN_NAME = re.compile(r"(?<![\w.'])[A-Za-z_][\w']*")
# 本文から外す、文でない命令と、その引数
STRUCTURAL = re.compile(
    r"\\(?:begin|end|section\*?|subsection\*?|cite|ref|label|maketitle|input|vspace|hspace)(?:\[[^\]]*\])?(?:\{[^{}]*\})*"
)


def _names_under(node: dict) -> set[str]:
    """節と、その下の T と C の名前（兄弟の番号を外したもの）。"""
    return {node["name"].split("[")[0]} | {
        name for child in named_children(node) for name in _names_under(child)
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


def unpointed_sentences(source: str) -> list[str]:
    """本文のうち、節を指す文の外にある文字（見出し、図表の命令などを除く）。"""
    rest = STRUCTURAL.sub(" ", TARGET.sub(" ", manuscript_body(source)))
    rest = re.sub(r"\\[A-Za-z]+\*?|[{}~\\]", " ", rest)
    return [part.strip() for part in re.split(r"[。．\n]", rest) if part.strip()]


def written_numbers(source: str) -> list[str]:
    """本文の、埋め込み以外で書かれた数（節の名前と、文でない命令の中を除く）。"""
    body = TARGET.sub(lambda match: " " + match[3] + " ", manuscript_body(source))
    return NUMBER.findall(
        VALUE.sub(" ", DECLARED_VALUE.sub(" ", STRUCTURAL.sub(" ", body)))
    )


def _file_at_commit(commit: str, path: str) -> str:
    """手元のリポジトリの、その commit のファイルの中身。"""
    content = local_git.file_bytes_at_commit(Path("."), commit, path)
    if content is None:
        raise ValueError(f"commit {commit} に {path} が無い")
    return content.decode()


def _latest_build(client: GithubClient, repository: str) -> dict:
    owner, name = repository.split("/")
    runs = client.list_workflow_runs_for_workflow(
        owner, name, PAPER_BUILD_WORKFLOW, MAIN_BRANCH, "success", 1
    )["workflow_runs"]
    if not runs:
        raise ValueError("成功した論文のビルドの run が無い")
    return runs[0]


def paper_check(
    client: GithubClient, repository: str, source_path: str
) -> tuple[dict, dict, list[dict]]:
    """Lean の PaperCheck の値（mainRewriteCount は除く）と、文の LLM の判定（sentence_judgements）に見せるものと、
    main ブランチの操作の記録（GitHub。書き換えの数は agent のログの検証器が数える）。client は検証のプロセスの入口が作ったもの。"""
    build_run = _latest_build(client, repository)
    commit = build_run["head_sha"]
    archive = _artifacts.artifact(client, repository, build_run["id"], PAPER_ARTIFACT)
    name = Path(source_path).name
    built_source = archive.read(name).decode()
    source = _file_at_commit(commit, source_path)
    judged_commit = local_git.last_commit_touching(
        Path("."), commit, JUDGEMENT.as_posix()
    )
    values = json.loads(_file_at_commit(judged_commit, VALUES.as_posix()))
    declared = (
        json.loads(_file_at_commit(judged_commit, DECLARED.as_posix()))
        if declared_keys(source) or any(digits for digits, _ in embedded_keys(source))
        else {}
    )
    tree = json.loads(_file_at_commit(judged_commit, JUDGEMENT.as_posix()))
    verdicts = node_verdicts(tree)
    pointed = sentences(source)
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
            (name, text_sha256(text))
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
    }
    claims = "\n\n".join(
        lean_without_comments(_file_at_commit(judged_commit, path.as_posix()))
        for path in (DECLARATIONS, TARGET_CLAIMS)
    )
    owner, name = repository.split("/")
    main_activities = client.list_repository_activity(owner, name, MAIN_BRANCH)
    return (
        check,
        {
            "pointed": pointed,
            "verdicts": verdicts,
            "definitions": tree_definitions(tree),
            "values": values,
            "declared": declared,
            "claims": claims,
        },
        main_activities,
    )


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


def tree_definitions(node: dict) -> set[str]:
    """判定の木の C が引数を渡した、ML研究の信頼性条件の定義の名前。"""
    return ({node["definition"]} if node["kind"] == "C" else set()) | {
        name for child in node["children"] for name in tree_definitions(child)
    }
