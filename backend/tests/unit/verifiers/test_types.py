"""型の検証の確かめ。Lean は呼ばない。仕様の型は、MNIST の仕様 S から Lean が出したもの。"""

import pytest

from airas.verifiers.formalization_faithfulness.types import check_function
from airas.verifiers.shared import declared_specification
from airas.verifiers.shared.declared_specification import read_interfaces

LEAN_OUTPUT = """Specifications.lean:1:0: info: SPECIFICATION_INTERFACE pw Specifications.loadSpec {"input":{"a":[],"c":"ByteArray","inductive":true},"output":{"a":[],"c":"Specifications.LoadedData","inductive":true}}
info: SPECIFICATION_INTERFACE pw Specifications.preprocessSpec {"input":{"a":[{"a":[],"c":"UInt8","inductive":true}],"c":"Specifications.NdArray","inductive":true},"output":{"a":[{"a":[],"c":"Float32","inductive":true}],"c":"Specifications.NdArray","inductive":true}}
info: SPECIFICATION_INTERFACE pw Specifications.initializeSpec {"input":{"a":[],"c":"PUnit","inductive":true},"output":{"a":[],"c":"Specifications.Model","inductive":true}}
info: SPECIFICATION_INTERFACE pw Specifications.fitSpec {"input":{"a":[{"a":[],"c":"Specifications.Model","inductive":true},{"a":[{"a":[{"a":[],"c":"Float32","inductive":true}],"c":"Specifications.NdArray","inductive":true},{"a":[{"a":[],"c":"UInt8","inductive":true}],"c":"Specifications.NdArray","inductive":true}],"c":"Prod","inductive":true}],"c":"Prod","inductive":true},"output":{"a":[],"c":"Specifications.Model","inductive":true}}
info: SPECIFICATION_INTERFACE pw Specifications.predictSpec {"input":{"a":[{"a":[],"c":"Specifications.Model","inductive":true},{"a":[{"a":[],"c":"Float32","inductive":true}],"c":"Specifications.NdArray","inductive":true}],"c":"Prod","inductive":true},"output":{"a":[{"a":[],"c":"Nat","inductive":true}],"c":"List","inductive":true}}
info: SPECIFICATION_INTERFACE pw Specifications.metricSpec {"input":{"a":[{"a":[{"a":[],"c":"Nat","inductive":true}],"c":"List","inductive":true},{"a":[{"a":[],"c":"Nat","inductive":true}],"c":"List","inductive":true}],"c":"Prod","inductive":true},"output":{"a":[],"c":"Rat","inductive":true}}
info: SPECIFICATION_INTERFACE other Specifications.fakeSpec {"input":{"a":[],"c":"Nat"},"output":{"a":[],"c":"Nat"}}"""
SPECS = read_interfaces(LEAN_OUTPUT, "pw")

ANNOTATED = """from dataclasses import dataclass
from fractions import Fraction

import numpy as np
import torch
from jaxtyping import Float32, UInt8

Images = UInt8[np.ndarray, "n 28 28"]


@dataclass
class LoadedData:
    train_images: Images


def load_dataset(content: bytes) -> LoadedData:
    ...


def preprocess_images(images: Images) -> Float32[np.ndarray, "n 784"]:
    ...


def initialize_model(seed: int) -> torch.nn.Sequential:
    ...


def train_model(model: torch.nn.Sequential, features: Float32[np.ndarray, "n 784"], labels: UInt8[np.ndarray, "n"],
                epochs: int, batch_size: int, learning_rate: float, seed: int) -> torch.nn.Sequential:
    ...


def predict_labels(model: "torch.nn.Sequential", features: Float32[np.ndarray, "n 784"]) -> list[int]:
    ...


def compute_accuracy(predicted_labels: list[int], true_labels: list[int]) -> Fraction:
    ...
"""
INPUTS = {
    "load_dataset": ["content"],
    "preprocess_images": ["images"],
    "initialize_model": [],
    "train_model": ["model", "features", "labels"],
    "predict_labels": ["model", "features"],
    "compute_accuracy": ["predicted_labels", "true_labels"],
}
PAIRS = [
    ("loadSpec", "load_dataset"),
    ("preprocessSpec", "preprocess_images"),
    ("initializeSpec", "initialize_model"),
    ("fitSpec", "train_model"),
    ("predictSpec", "predict_labels"),
    ("metricSpec", "compute_accuracy"),
]


def check(spec, function, source=ANNOTATED, inputs=None):
    return check_function(
        SPECS[spec], source, function, INPUTS[function] if inputs is None else inputs
    )


def test_reads_interfaces_only_from_lines_with_the_password():
    assert set(SPECS) == {spec for spec, _ in PAIRS}
    assert SPECS["loadSpec"]["output"] == {
        "a": [],
        "c": "Specifications.LoadedData",
        "inductive": True,
    }


def test_annotations_that_are_the_chosen_types_pass():
    for spec, function in PAIRS:
        assert check(spec, function) == {"verdict": "pass", "reason": ""}, function


def test_a_type_defined_in_the_specification_needs_a_class_of_the_same_name():
    assert (
        check(
            "loadSpec", "load_dataset", ANNOTATED.replace("-> LoadedData:", "-> tuple:")
        )["verdict"]
        == "fail"
    )
    renamed = ANNOTATED.replace("class LoadedData:", "class Config:").replace(
        "-> LoadedData:", "-> Config:"
    )
    result = check("loadSpec", "load_dataset", renamed)
    assert result["verdict"] == "fail" and "LoadedData" in result["reason"]
    # 同じ名前でも、class 文で定義していなければ（別名なら）、fail
    aliased = ANNOTATED.replace(
        "@dataclass\nclass LoadedData:\n    train_images: Images\n",
        "LoadedData = dict\n",
    )
    assert check("loadSpec", "load_dataset", aliased)["verdict"] == "fail"


def test_an_annotation_that_is_not_the_chosen_type_fails():
    source = ANNOTATED.replace(
        '-> Float32[np.ndarray, "n 784"]:\n    ...\n\n\ndef initialize',
        '-> Float64[np.ndarray, "n 784"]:\n    ...\n\n\ndef initialize',
    )
    source = source.replace(
        "from jaxtyping import Float32, UInt8",
        "from jaxtyping import Float32, Float64, UInt8",
    )
    result = check("preprocessSpec", "preprocess_images", source)
    assert result["verdict"] == "fail"
    assert "返り値" in result["reason"] and "Float64" in result["reason"]
    # 極小でない型（Module）も、選んだ型ではないので fail
    assert (
        check(
            "initializeSpec",
            "initialize_model",
            ANNOTATED.replace(
                "-> torch.nn.Sequential:\n    ...\n\n\ndef train",
                "-> torch.nn.Module:\n    ...\n\n\ndef train",
            ),
        )["verdict"]
        == "fail"
    )
    # ML の仕様が ℚ のまま、コードが float だと fail
    assert (
        check(
            "metricSpec",
            "compute_accuracy",
            ANNOTATED.replace("-> Fraction:", "-> float:"),
        )["verdict"]
        == "fail"
    )


def test_anything_outside_the_table_fails():
    plain = "def preprocess_images(images):\n    return images\n"
    assert check("preprocessSpec", "preprocess_images", plain) == {
        "verdict": "fail",
        "reason": "images: 注釈が無い。返り値: 注釈が無い",
    }
    for annotation in ["np.ndarray", 'Float[np.ndarray, "n 28 28"]', "Any", "MyArray"]:
        source = f'import numpy as np\nfrom typing import Any\nfrom jaxtyping import Float, Float32\n\ndef preprocess_images(images: {annotation}) -> Float32[np.ndarray, "n 784"]:\n    ...\n'
        assert (
            check("preprocessSpec", "preprocess_images", source)["verdict"] == "fail"
        ), annotation
    unreadable = {
        "input": {"x": "(n : ℕ) → Fin n"},
        "output": {"c": "PUnit", "a": [], "inductive": True},
    }
    assert (
        check_function(unreadable, "def f(g: int) -> None:\n    ...\n", "f", ["g"])[
            "verdict"
        ]
        == "fail"
    )


def test_all_failing_parts_are_given_as_reasons():
    source = 'import numpy as np\nfrom jaxtyping import Float64\n\ndef preprocess_images(images) -> Float64[np.ndarray, "n 784"]:\n    ...\n'
    reason = check("preprocessSpec", "preprocess_images", source)["reason"]
    assert reason.startswith("images: 注釈が無い。返り値: ") and "Float64" in reason


def test_type_aliases_are_compared_by_their_content():
    wrong = ANNOTATED.replace(
        'Images = UInt8[np.ndarray, "n 28 28"]',
        'Images = Float32[np.ndarray, "n 28 28"]',
    )
    assert check("preprocessSpec", "preprocess_images", wrong)["verdict"] == "fail"
    annotated_alias = ANNOTATED.replace(
        "Images = UInt8", "from typing import TypeAlias\nImages: TypeAlias = UInt8"
    )
    assert (
        check("preprocessSpec", "preprocess_images", annotated_alias)["verdict"]
        == "pass"
    )
    looping = (
        "Images = Images\n\ndef preprocess_images(images: Images) -> Images:\n    ...\n"
    )
    assert check("preprocessSpec", "preprocess_images", looping)["verdict"] == "fail"


def test_the_input_must_split_into_the_declared_arguments():
    assert (
        check("preprocessSpec", "preprocess_images", inputs=["images", "extra"])[
            "verdict"
        ]
        == "fail"
    )
    assert (
        check("fitSpec", "train_model", inputs=["model", "missing", "labels"])[
            "verdict"
        ]
        == "fail"
    )
    assert (
        check("initializeSpec", "initialize_model", inputs=["seed"])["verdict"]
        == "fail"
    )
    assert (
        check_function(SPECS["fitSpec"], ANNOTATED, "no_such_function", [])["verdict"]
        == "fail"
    )


def test_other_forms_of_the_chosen_types():
    unit = {"c": "PUnit", "a": [], "inductive": True}
    nat = {"c": "Nat", "a": [], "inductive": True}
    option = {"input": {"c": "Option", "a": [nat], "inductive": True}, "output": unit}
    for annotation in ["int | None", "Optional[int]", "None | int"]:
        source = (
            f"from typing import Optional\n\ndef f(x: {annotation}) -> None:\n    ...\n"
        )
        assert check_function(option, source, "f", ["x"])["verdict"] == "pass", (
            annotation
        )
    array = {
        "input": {"c": "Specifications.NdArray", "a": [{"c": "Float32", "a": []}]},
        "output": unit,
    }
    source = "import numpy\nfrom numpy.typing import NDArray\n\ndef f(x: NDArray[numpy.float32]) -> None:\n    ...\n"
    assert check_function(array, source, "f", ["x"])["verdict"] == "pass"
    function = {"input": {"pi": [nat, {"c": "Bool", "a": []}]}, "output": unit}
    source = "from collections.abc import Callable\n\ndef f(g: Callable[[int], bool]) -> None:\n    ...\n"
    assert check_function(function, source, "f", ["g"])["verdict"] == "pass"
    assert (
        check_function(
            function, source.replace("[[int], bool]", "[[int], int]"), "f", ["g"]
        )["verdict"]
        == "fail"
    )
    pair = {
        "input": unit,
        "output": {
            "c": "Prod",
            "a": [nat, {"c": "List", "a": [{"c": "String", "a": []}]}],
        },
    }
    assert (
        check_function(pair, "def f() -> tuple[int, list[str]]:\n    ...\n", "f", [])[
            "verdict"
        ]
        == "pass"
    )
    assert (
        check_function(pair, "def f() -> tuple[int, ...]:\n    ...\n", "f", [])[
            "verdict"
        ]
        == "fail"
    )


def test_reasons_show_the_types_readably():
    source = ANNOTATED.replace(
        "model: torch.nn.Sequential, features", "model: torch.nn.Module, features"
    )
    assert check("fitSpec", "train_model", source) == {
        "verdict": "fail",
        "reason": "model: 仕様は Model、注釈は torch.nn.Module（表で選んだ型ではない）",
    }


def test_the_code_location_is_read_from_the_behavior_of_the_specification(
    monkeypatch, tmp_path
):
    declared = tmp_path / "Declarations.lean"
    declared.write_text(
        f'def declaredCommit : String := "{"a" * 40}"\n', encoding="utf-8"
    )
    asked = []
    monkeypatch.setattr(declared_specification.declarations, "DECLARATIONS", declared)
    monkeypatch.setattr(
        declared_specification,
        "behaviors",
        lambda: {
            "askSpec": {
                "file": "src/steps.py",
                "function": "ask_model",
                "inputs": ["instance"],
            },
            "brokenSpec": {"error": "文字の字面でない"},
        },
    )

    def file_at_commit(*arguments):
        asked.append(arguments)
        return "def ask_model(instance): ..."

    monkeypatch.setattr(declared_specification.github, "file_at_commit", file_at_commit)
    code, source = declared_specification.declared_code("owner/study", "askSpec")
    assert code == {
        "path": "src/steps.py",
        "name": "ask_model",
        "inputs": ["instance"],
    } and source.startswith("def ask_model")
    assert asked == [("owner/study", "src/steps.py", "a" * 40)]
    with pytest.raises(ValueError, match="brokenSpec の振る舞いを読めない"):
        declared_specification.declared_code("owner/study", "brokenSpec")
