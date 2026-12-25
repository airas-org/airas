"""値の範囲の検証の確かめ。Lean は呼ばない。範囲の行は、論文 4 の metricSpec と、試しの仕様から、Lean（#print_implementations）が出したもの。"""

from airas.verification._shared.declared_specification import (
    read_implementations,
    read_interfaces,
)
from airas.verification.verifiers.formalization_faithfulness.types import check_function
from airas.verification.verifiers.formalization_faithfulness.value_range import (
    compare_ranges,
)

LEAN_OUTPUT = """DECLARED_IMPLEMENTATION pw {"file":"src/steps.py","inputs":[],"name":"metricSpec","ranges":{"input":[{"arguments":["predicted","actual"],"text":"predicted.length = actual.length"},{"arguments":["predicted"],"bounds":[{"bound":"1","kind":"min_length"}],"text":"predicted ≠ []"}],"output":[{"arguments":["result"],"bounds":[{"bound":"0","kind":"ge"},{"bound":"1","kind":"le"}],"text":"result ∈ Set.Icc 0 1"}]},"specification":"metricSpec"}
DECLARED_IMPLEMENTATION pw {"file":"src/steps.py","inputs":[],"name":"preprocessSpec","ranges":{"input":[{"arguments":["images"],"text":"∃ count, images.shape = [count, 28, 28]"}],"output":[{"arguments":["result"],"text":"∃ count, result.shape = [count, 784]"},{"arguments":["result"],"text":"∀ value ∈ result.values, 0 ≤ value ∧ value ≤ 1"}]},"specification":"preprocessSpec"}
DECLARED_IMPLEMENTATION pw {"file":"src/steps.py","inputs":[],"name":"comparisons","ranges":{"input":[{"arguments":["count"],"bounds":[{"bound":"1","kind":"ge"}],"text":"1 ≤ count"},{"arguments":["rate"],"bounds":[{"bound":"1 / 2","kind":"lt"}],"text":"rate < 1 / 2"},{"arguments":["scale"],"bounds":[{"bound":"0.5","kind":"ge"}],"text":"scale ≥ 0.5"},{"arguments":["scale"],"bounds":[{"bound":"-1","kind":"gt"}],"text":"-1 < scale"}],"output":[]},"specification":"comparisons"}
DECLARED_IMPLEMENTATION pw {"file":"src/steps.py","inputs":[],"name":"configured","ranges":{"input":[{"arguments":["x"],"bounds":[{"bound":"Specifications.configured.configuration.maximum","kind":"le"}],"text":"x ≤ Specifications.configured.configuration.maximum"}],"output":[]},"specification":"configured"}
DECLARED_IMPLEMENTATION pw {"file":"src/steps.py","inputs":[],"name":"reversed","ranges":{"error":"仕様の入力を、3 個の引数に分けられない"},"specification":"reversed"}
DECLARED_IMPLEMENTATION other {"file":"src/steps.py","inputs":[],"name":"fakeSpec","ranges":{"input":[],"output":[]},"specification":"fakeSpec"}"""
RANGES = {
    name: implementation["ranges"]
    for name, implementation in read_implementations(LEAN_OUTPUT, "pw").items()
}

METRIC = """from typing import Annotated

from pydantic import Field, validate_call


@validate_call(validate_return=True)
def compute_accuracy(predicted: Annotated[list[int], Field(min_length=1)], actual: list[int]) -> Annotated[float, Field(ge=0, le=1)]:
    return sum(p == a for p, a in zip(predicted, actual)) / len(predicted)
"""


def check_metric(source: str) -> dict:
    return compare_ranges(
        RANGES["metricSpec"], source, "compute_accuracy", ["predicted", "actual"]
    )


def test_reads_only_lines_with_the_password():
    assert set(RANGES) == {
        "metricSpec",
        "preprocessSpec",
        "comparisons",
        "configured",
        "reversed",
    }
    assert RANGES["reversed"] == {"error": "仕様の入力を、3 個の引数に分けられない"}


def test_same_bounds_pass_and_relations_are_listed_as_not_checked():
    result = check_metric(METRIC)
    assert result["verdict"] == "pass", result
    assert result["notChecked"] == [
        "predicted.length = actual.length（引数どうしの関係）"
    ]


def test_validate_call_with_validate_return_is_required():
    assert (
        "付いていない"
        in check_metric(METRIC.replace("@validate_call(validate_return=True)\n", ""))[
            "reason"
        ]
    )
    assert (
        "付いていない"
        in check_metric(
            METRIC.replace("@validate_call(validate_return=True)", "@validate_call")
        )["reason"]
    )
    assert (
        "付いていない"
        in check_metric(
            METRIC.replace("validate_return=True", "validate_return=False")
        )["reason"]
    )


def test_import_aliases_and_quoted_annotations():
    source = METRIC.replace(
        "from pydantic import Field, validate_call",
        "import pydantic\nfrom pydantic import validate_call as checked",
    )
    source = source.replace("@validate_call(", "@checked(").replace(
        "Field(", "pydantic.Field("
    )
    source = source.replace(
        "-> Annotated[float, pydantic.Field(ge=0, le=1)]",
        '-> "Annotated[float, pydantic.Field(ge=0, le=1)]"',
    )
    assert check_metric(source)["verdict"] == "pass"
    assert (
        check_metric(
            source.replace("import pydantic\n", "import pydantic as p\n").replace(
                "pydantic.Field", "p.Field"
            )
        )["verdict"]
        == "pass"
    )


def test_different_missing_and_extra_bounds_fail():
    result = check_metric(METRIC.replace("Field(ge=0, le=1)", "Field(ge=0)"))
    assert (
        result["verdict"] == "fail"
        and "返り値: 仕様は ge=0, le=1、コードは ge=0" in result["reason"]
    )
    result = check_metric(
        METRIC.replace("Field(min_length=1)", "Field(min_length=1, le=10)")
    )
    assert (
        "predicted: 仕様は min_length=1、コードは le=10, min_length=1"
        in result["reason"]
    )
    result = check_metric(
        METRIC.replace("Annotated[list[int], Field(min_length=1)]", "list[int]")
    )
    assert "predicted: 仕様は min_length=1、コードは なし" in result["reason"]


def test_constraints_the_verifier_does_not_compare_fail():
    result = check_metric(
        METRIC.replace("Field(min_length=1)", "Field(min_length=1, max_length=5)")
    )
    assert "predicted: 比べない Field の欄 max_length=5" in result["reason"]
    result = check_metric(METRIC.replace("Field(ge=0, le=1)", "Field(ge=LOWER, le=1)"))
    assert "比べない Field の欄 ge=LOWER" in result["reason"]


def test_other_metadata_and_descriptions_are_ignored():
    source = METRIC.replace(
        "from pydantic import Field, validate_call",
        "from pydantic import AfterValidator, Field, validate_call",
    )
    source = source.replace(
        "Field(ge=0, le=1)]",
        'Field(ge=0, le=1, description="正解率"), AfterValidator(round)]',
    )
    assert check_metric(source)["verdict"] == "pass"


def test_numbers_are_compared_as_exact_fractions():
    source = """from typing import Annotated
from pydantic import Field, validate_call

@validate_call(validate_return=True)
def run(count: Annotated[int, Field(ge=1)], rate: Annotated[float, Field(lt=0.5)], scale: Annotated[float, Field(ge=0.5, gt=-1)]) -> int:
    ...
"""
    assert (
        compare_ranges(
            RANGES["comparisons"], source, "run", ["count", "rate", "scale"]
        )["verdict"]
        == "pass"
    )
    assert (
        compare_ranges(
            RANGES["comparisons"],
            source.replace("lt=0.5", "lt=0.4"),
            "run",
            ["count", "rate", "scale"],
        )["verdict"]
        == "fail"
    )


def test_ranges_that_need_custom_validators_are_not_checked():
    source = """from pydantic import validate_call

@validate_call(validate_return=True)
def preprocess_images(images, divisor):
    ...
"""
    result = compare_ranges(
        RANGES["preprocessSpec"], source, "preprocess_images", ["images"]
    )
    assert result["verdict"] == "pass"
    assert result["notChecked"] == [
        "∃ count, images.shape = [count, 28, 28]（カスタムバリデータが要る）",
        "∃ count, result.shape = [count, 784]（カスタムバリデータが要る）",
        "∀ value ∈ result.values, 0 ≤ value ∧ value ≤ 1（カスタムバリデータが要る）",
    ]


def test_bounds_that_are_not_numbers_are_not_checked():
    source = "from pydantic import validate_call\n\n@validate_call(validate_return=True)\ndef clip(x):\n    ...\n"
    result = compare_ranges(RANGES["configured"], source, "clip", ["x"])
    assert result["verdict"] == "pass"
    assert result["notChecked"] == [
        "x ≤ Specifications.configured.configuration.maximum（境界が数でない）"
    ]


def test_missing_function_argument_or_lean_error_fail():
    assert (
        check_metric(METRIC.replace("def compute_accuracy", "def accuracy"))["reason"]
        == "関数 compute_accuracy が無い"
    )
    assert (
        "関数に、引数 actual が無い"
        in check_metric(METRIC.replace(", actual: list[int]", ""))["reason"]
    )
    result = compare_ranges(
        RANGES["reversed"], METRIC, "compute_accuracy", ["a", "b", "c"]
    )
    assert (
        result["reason"]
        == "Lean で、仕様の範囲を読めない（仕様の入力を、3 個の引数に分けられない）"
    )


def test_type_check_reads_the_type_inside_annotated():
    interface = read_interfaces(
        'info: SPECIFICATION_INTERFACE pw Specifications.metricSpec {"input":{"a":[{"a":[{"a":[],"c":"Nat","inductive":true}],"c":"List","inductive":true},{"a":[{"a":[],"c":"Nat","inductive":true}],"c":"List","inductive":true}],"c":"Prod","inductive":true},"output":{"a":[],"c":"Float","inductive":true}}',
        "pw",
    )["metricSpec"]
    assert (
        check_function(interface, METRIC, "compute_accuracy", ["predicted", "actual"])[
            "verdict"
        ]
        == "pass"
    )
