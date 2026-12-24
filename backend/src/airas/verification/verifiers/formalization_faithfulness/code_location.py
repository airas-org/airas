"""コードの場所の検査。仕様 S の location が指すファイルと関数が、宣言した commit にあるかを見る。

ファイルは、記録の組み立てが GitHub から読んだ、宣言した commit のもの。関数は、実行せずに、構文木で、ファイルの一番上の段から探す。
"""

from airas.verification._shared import declared_specification
from airas.verification.verifiers import _code_reading as code_reading


def code_location_check(
    sources: dict[str, str | None], specification_name: str
) -> bool:
    """仕様の location が指すファイルが、宣言した commit にあり、その一番上の段に、指した関数があるか。

    location を Lean で読めない、ファイルが無い、Python として読めない、関数が無いときは、無いとする。"""
    location = declared_specification.locations()[specification_name]
    # 取れなかったファイル（通信、権限）は sources に無いので、無いとはせず、値を取れないままにする
    if "error" in location or sources[location["file"]] is None:
        return False
    try:
        code, source = declared_specification.declared_code(sources, specification_name)
        return code_reading.read_code(source, code["path"], code["name"]) is not None
    except SyntaxError:
        return False
