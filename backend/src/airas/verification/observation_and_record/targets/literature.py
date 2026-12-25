"""文献の照合。宣言した文献（arXiv の識別子と版、または github:<所有者>/<リポジトリ>@<commit>）の原稿（e-print）かリポジトリの tar を取得し、宣言した記載が、宣言した場所にあるかを確かめる。

記載は、表の 1 行と、その表の見出しの 1 行を、原稿の TeX のまま引用して宣言する。値は、見出しの列（column の文字を含むセル）と同じ位置の、行のセル。

宣言した記載（Declarations.lean の DeclaredEntry）の読み取り: 場所は「<識別子と版>/<アーカイブの中のパス>#L<始めの行>-L<終わりの行>」。
その行を、実験の実行が取得して artifact に置いた原稿から読み、空白を 1 つにまとめてつなぐ。読んだ文が宣言した記載と一致するかは、Lean が比べる。
LLM as a judge は、読んだ文（宣言した記載ではない）が、宣言した意味を支えるかを判定する。
"""

import gzip
import hashlib
import io
import json
import re
import tarfile
import urllib.request

from airas.verification import declarations
from airas.verification.constants import DECLARATIONS, RUN_OUTPUT

LOCATION = re.compile(
    r"^(?P<source>github:[^/]+/[^/@]+@[0-9a-f]{40}|[^/]+)/(?P<path>.+)#L(?P<first>\d+)-L(?P<last>\d+)$"
)
SINGLE_FILE = "main.tex"


def literature_file_name(source: str) -> str:
    """文献のファイルの、artifact の literature/ の中での名前。"""
    return re.sub(r"[^\w.-]", "_", source)


def parse_location(location: str) -> tuple[str, str, int, int]:
    match = LOCATION.match(location)
    if match is None:
        raise ValueError(f"記載の場所の形が違う: {location}")
    return match["source"], match["path"], int(match["first"]), int(match["last"])


def archive_files(source: str, data: bytes) -> dict[str, bytes]:
    """原稿の中のファイル。tar でなければ、1 ファイルの TeX（gzip なら、ほどいたもの）を main.tex とする。
    GitHub の tar は、いちばん上のフォルダ（<リポジトリ>-<commit>）を、パスから除く。"""
    top = 1 if source.startswith("github:") else 0
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as archive:
            return {
                "/".join(member.name.split("/")[top:]): archive.extractfile(
                    member
                ).read()
                for member in archive.getmembers()
                if member.isfile()
            }
    except tarfile.ReadError:
        return {SINGLE_FILE: gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data}


def entry_content(files: dict[str, bytes], path: str, first: int, last: int) -> str:
    lines = files[path].decode(errors="replace").splitlines()[first - 1 : last]
    return " ".join(" ".join(lines).split())


def declared_entries() -> list[dict]:
    """宣言した記載の、場所、記載、意味。宣言への問い合わせ（declarations.answers）の Lean が出す。"""
    if not declarations.ENTRY.findall(DECLARATIONS.read_text(encoding="utf-8")):
        return []
    return json.loads(declarations.tagged("DECLARED_ENTRIES"))


def fetch_literature(literature: list[dict]) -> list[dict]:
    """宣言した文献（execution.json の literature。識別子と版 source、取得元 url）を取得し、artifact の literature/ に置く。
    記録は、識別子と版、取得元、ファイルの SHA-256。"""
    records = []
    for entry in literature:
        request = urllib.request.Request(
            entry["url"], headers={"User-Agent": "lean-first-verification"}
        )
        with urllib.request.urlopen(request, timeout=300) as response:
            data = response.read()
        path = RUN_OUTPUT / "literature" / literature_file_name(entry["source"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        records.append(
            {
                "source": entry["source"],
                "location": entry["url"],
                "checksum": hashlib.sha256(data).hexdigest(),
            }
        )
    return records
