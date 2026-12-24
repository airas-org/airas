from airas.verification._shared.declared_specification import read_locations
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


def test_read_locations_reads_the_code_location_and_the_reason_when_lean_cannot_read_it():
    # 行は、論文 5 の仕様を新しい形に書き直したものと、字面でない書き方の仕様から、#print_location が出したもの
    output = """Specifications.lean:310:0: info: SPECIFICATION_LOCATION abc Specifications.createPromptSpec {"file":"src/scigym_once.py","function":"create_prompt","inputs":["instance"]}
info: SPECIFICATION_LOCATION abc Specifications.notLiteralSpec error Specifications.CodeLocation.file が、文字の字面でない
info: SPECIFICATION_LOCATION other Specifications.askSpec {"file":"src/other.py","function":"ask_model","inputs":[]}"""
    assert read_locations(output, "abc") == {
        "createPromptSpec": {
            "file": "src/scigym_once.py",
            "function": "create_prompt",
            "inputs": ["instance"],
        },
        "notLiteralSpec": {
            "error": "Specifications.CodeLocation.file が、文字の字面でない"
        },
    }
