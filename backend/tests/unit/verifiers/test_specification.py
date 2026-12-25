import pytest

from airas.verification._shared.declared_specification import read_implementations
from airas.verification.verifiers.lean.code_specification import read_checks


def test_read_checks_reads_only_lines_with_the_password():
    output = """Specifications.lean:9:0: info: SPECIFICATION_CHECK abc Specifications.loadSpec built=true outside=[] library=[Specifications.Library.numpy.load]
info: SPECIFICATION_CHECK abc Specifications.brokenSpec built=false
info: SPECIFICATION_CHECK abc Specifications.ownSymbolSpec built=true outside=[Specifications.ownSymbol] library=[]
info: SPECIFICATION_CHECK other loadSpec built=true outside=[] library=[]"""
    assert read_checks(output, "abc") == {
        "loadSpec": {"built": True, "outside": [], "library": ["numpy.load"]},
        "brokenSpec": {"built": False, "outside": [], "library": []},
        "ownSymbolSpec": {
            "built": True,
            "outside": ["Specifications.ownSymbol"],
            "library": [],
        },
    }


def test_read_implementations_reads_the_declared_implementations_and_refuses_unclear_ones():
    line = 'DECLARED_IMPLEMENTATION {} {{"file":"{}","inputs":["values"],"name":"steps.average","ranges":{{}},"specification":"averageSpec"}}'
    same = line.format("abc", "src/steps.py")
    assert read_implementations(
        f"{same}\n{same}\n{line.format('other', 'src/other.py')}", "abc"
    ) == {
        "steps.average": {
            "file": "src/steps.py",
            "inputs": ["values"],
            "ranges": {},
            "specification": "averageSpec",
        }
    }
    with pytest.raises(ValueError, match="steps.average の宣言が 2 つ"):
        read_implementations(f"{same}\n{line.format('abc', 'src/other.py')}", "abc")
    with pytest.raises(ValueError, match="文字の字面でない"):
        read_implementations(
            "DECLARED_IMPLEMENTATION abc error x が、文字の字面でない", "abc"
        )
