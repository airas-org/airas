"""論文の原稿の印（\\target、\\val、\\decl）の読み方と、埋め込む値の文字。論文のビルドと照合が、同じ取り方で読むために共有する。

原稿の文は、\\target{<節>}{<文>}（偽の節を指す文は \\negtarget{<節>}{<文>}）で、ターゲット主張の木の節を 1 つ指す。
節は、判定の木（verification/judgement.json）の、根からの名前の並び（T0/T3/c8）。同じ名前の兄弟は、2 つ目から [2] のように番号を付ける。
記録の値は \\val{<鍵>} で埋め込む。鍵は、判定の値（verification/values.json）の欄をたどる名前（outputs.meanProposed.0 など）。（名前、値）の組の並びは、名前で引く。
整数で持つ小数の値（値 × 10^桁数）は、\\val[<桁数の宣言の鍵>]{<鍵>} で埋め込む。
宣言の値は \\decl{<鍵>} で埋め込む。鍵は、宣言の値（verification/declared.json。Declarations.lean の、名前空間の外にある値の定義）の欄をたどる名前（model.revision など）。
"""

import hashlib
import re
from fractions import Fraction

TARGET = re.compile(r"\\(neg)?target\{([^{}]+)\}\{((?:[^{}]|\{[^{}]*\})*)\}")
VALUE = re.compile(r"\\val(?:\[([^\[\]{}]+)\])?\{([^{}]+)\}")
DECLARED_VALUE = re.compile(r"\\decl\{([^{}]+)\}")
# 本文から外すもの: コメントと、参考文献の環境
COMMENT = re.compile(r"(?<!\\)%.*$", re.M)
ABSTRACT = re.compile(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", re.S)
BIBLIOGRAPHY = re.compile(
    r"\\begin\{thebibliography\}.*?\\end\{thebibliography\}", re.S
)
DECIMALS = 4


def text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def named_children(node: dict) -> list[dict]:
    """節の下の T と C。名前の無い式の節（「または」などで項を分けたもの）は、その下の T と C を、この節の下のものとして挙げる。"""
    return [
        named
        for child in node["children"]
        for named in ([child] if child["kind"] in ("T", "C") else named_children(child))
    ]


def tree_nodes(node: dict, prefix: str = "") -> dict[str, dict]:
    """判定の木の、節（T と C）の名前の並び → 節。"""
    path = f"{prefix}/{node['name']}" if prefix else node["name"]
    nodes = {path: node}
    seen: dict[str, int] = {}
    for child in named_children(node):
        seen[child["name"]] = seen.get(child["name"], 0) + 1
        named = child | {
            "name": child["name"]
            + (f"[{seen[child['name']]}]" if seen[child["name"]] > 1 else "")
        }
        nodes |= tree_nodes(named, path)
    return nodes


def node_verdicts(node: dict, prefix: str = "") -> dict[str, str]:
    """判定の木の、節（T と C）の名前の並びと、判定。"""
    return {path: child["verdict"] for path, child in tree_nodes(node, prefix).items()}


def value_text(values: dict, key: str, digits: int = 0) -> str:
    """鍵の値の、論文に書く文字。整数でない数は、小数点以下 4 桁。digits は、整数で持つ小数の桁数。"""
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
        number = Fraction(value) / 10**digits
        return (
            str(number.numerator)
            if number.denominator == 1
            else f"{float(number):.{DECIMALS}f}"
        )
    return str(value)


def manuscript_body(source: str) -> str:
    """本文（要旨と、document の中）。コメントと参考文献を除く。題は入れない。"""
    head, _, rest = COMMENT.sub("", source).partition("\\begin{document}")
    abstract = ABSTRACT.search(head)
    return BIBLIOGRAPHY.sub(
        "",
        (abstract[1] if abstract else "") + "\n" + rest.split("\\end{document}", 1)[0],
    )


def embedded_keys(source: str) -> list[tuple[str, str]]:
    """原稿（コメントを除く）が埋め込む、記録の値の、桁数の宣言の鍵（無ければ空）と、鍵。"""
    return sorted(set(VALUE.findall(COMMENT.sub("", source))))


def declared_keys(source: str) -> list[str]:
    """原稿（コメントを除く）が埋め込む、宣言の値の鍵。"""
    return sorted(set(DECLARED_VALUE.findall(COMMENT.sub("", source))))


def recorded_text(values: dict, declared: dict, digits: str, key: str) -> str:
    """記録の値の、論文に書く文字。digits は、桁数の宣言の鍵（無ければ空）。"""
    return value_text(values, key, int(value_text(declared, digits)) if digits else 0)


def embedded_texts(source: str, values: dict, declared: dict) -> dict[str, str]:
    """埋め込みの名前（記録の値は val: と桁数の宣言の鍵と : と鍵、宣言の値は decl: と鍵）→ 論文に書く文字。記録の値が先で、それぞれ鍵の順。"""
    return {
        f"val:{digits}:{key}": recorded_text(values, declared, digits, key)
        for digits, key in embedded_keys(source)
    } | {f"decl:{key}": value_text(declared, key) for key in declared_keys(source)}


def sentences(source: str) -> list[tuple[str, str, bool]]:
    """原稿の、節を指す文（文、節、否定の形か）。"""
    return [
        (match[3].strip(), match[2], bool(match[1]))
        for match in TARGET.finditer(manuscript_body(source))
    ]
