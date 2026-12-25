"""コードの場所の検査。実装の宣言が指すファイルと、関数（クラスのメソッド）が、宣言した commit にあるかを見る。

ファイルは、記録の組み立てが GitHub から読んだ、宣言した commit のもの。関数は、実行せずに、構文木で探す。
"""

from airas.verification._shared import declared_specification
from airas.verification.verifiers import _code_reading as code_reading


def code_location_check(
    sources: dict[str, str | None], implementation_name: str
) -> bool:
    """実装の宣言が指すファイルが、宣言した commit にあり、その中に、指した関数があるか。ファイルが無い、Python として読めないときは、無いとする。"""
    path = declared_specification.implementations()[implementation_name]["file"]
    # 取れなかったファイル（通信、権限）は sources に無いので、無いとはせず、値を取れないままにする
    if sources[path] is None:
        return False
    code, source = declared_specification.declared_code(sources, implementation_name)
    try:
        return code_reading.read_code(source, code["path"], code["name"]) is not None
    except SyntaxError:
        return False
