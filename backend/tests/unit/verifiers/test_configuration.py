"""構成の検証の確かめ。Lean は呼ばない。構成の行は、論文 4（MNIST）と論文 5（SciGym）の仕様から、Lean（#print_configuration）が出したもの。"""

from airas.verification._shared.declared_specification import read_configurations
from airas.verification.verifiers.formalization_faithfulness.configuration import (
    check_configuration,
    snake_case,
    split_configuration,
)

LEAN_OUTPUT = r"""Specifications.lean:1:0: info: SPECIFICATION_CONFIGURATION pw Specifications.preprocessSpec {"fields":[["divisor",{"text":"255"}],["convertType",{"a":[],"library":"numpy.ndarray.astype"}]]}
info: SPECIFICATION_CONFIGURATION pw Specifications.initializeSpec {"fields":[["layers",{"list":[{"a":["784","128"],"library":"torch.nn.Linear"},{"a":[],"library":"torch.nn.ReLU"},{"a":["128","10"],"library":"torch.nn.Linear"}]}],["seedGenerator",{"a":[],"library":"torch.manual_seed"}],["seed",{"text":"0"}]]}
info: SPECIFICATION_CONFIGURATION pw Specifications.fitSpec {"fields":[["optimizer",{"a":["1 / 10"],"library":"torch.optim.SGD"}],["gradient",{"a":[],"library":"torch.Tensor.backward"}],["lossFunction",{"a":[],"library":"torch.nn.CrossEntropyLoss"}],["permutation",{"a":[],"library":"torch.randperm"}],["seedGenerator",{"a":[],"library":"torch.manual_seed"}],["epochCount",{"text":"3"}],["batchSize",{"text":"64"}],["seed",{"text":"0"}]]}
info: SPECIFICATION_CONFIGURATION pw Specifications.metricSpec {"text":"PUnit.unit"}
info: SPECIFICATION_CONFIGURATION pw Specifications.readPartialSpec {"fields":[["inputFolder",{"text":"\"data/inputs\""}],["fileName",{"text":"\"partial.xml\""}],["readText",{"a":[],"library":"pathlib.Path.read_text"}]]}
info: SPECIFICATION_CONFIGURATION pw Specifications.createPromptSpec {"fields":[["read",{"fields":[["inputFolder",{"text":"\"data/inputs\""}],["fileName",{"text":"\"partial.xml\""}],["readText",{"a":[],"library":"pathlib.Path.read_text"}]]}],["template",{"text":"Specifications.PROMPT_TEMPLATE"}],["placeholder",{"text":"\"{partial_model}\""}]]}
info: SPECIFICATION_CONFIGURATION pw Specifications.evaluateSpec {"fields":[["readQuestion",{"a":[],"library":"scigym.data.question.Question.__init__"}],["trajectoryError",{"a":[],"library":"scigym.eval.Evaluator.__call__"}]]}
info: SPECIFICATION_CONFIGURATION pw Specifications.brokenSpec error unknown constant 'Specifications.brokenSpec'
info: SPECIFICATION_CONFIGURATION other Specifications.fakeSpec {"text":"0"}"""
CONFIGURATIONS = read_configurations(LEAN_OUTPUT, "pw")
ENVIRONMENT = {"OMP_NUM_THREADS", "LLM_BASE_URL"}


def check(name: str, source: str, function: str) -> dict:
    return check_configuration(
        CONFIGURATIONS[name], source, "src/experiment.py", function, ENVIRONMENT
    )


def test_reads_only_lines_with_the_password_and_lean_errors():
    assert set(CONFIGURATIONS) == {
        "preprocessSpec",
        "initializeSpec",
        "fitSpec",
        "metricSpec",
        "readPartialSpec",
        "createPromptSpec",
        "evaluateSpec",
        "brokenSpec",
    }
    assert CONFIGURATIONS["brokenSpec"] == {
        "error": "unknown constant 'Specifications.brokenSpec'"
    }
    assert check("brokenSpec", "def f():\n    pass\n", "f")["violations"] == [
        "Lean で、仕様の構成を読めない（unknown constant 'Specifications.brokenSpec'）"
    ]


def test_splits_components_layers_and_settings():
    assert split_configuration(CONFIGURATIONS["initializeSpec"]) == (
        ["torch.nn.Linear", "torch.nn.ReLU", "torch.nn.Linear", "torch.manual_seed"],
        [["torch.nn.Linear", "torch.nn.ReLU", "torch.nn.Linear"]],
        ["seed"],
    )
    # 入れ子の構造体の欄は、平らに並べる。定義の名前（PROMPT_TEMPLATE）も、設定値
    assert split_configuration(CONFIGURATIONS["createPromptSpec"]) == (
        ["pathlib.Path.read_text"],
        [],
        ["inputFolder", "fileName", "template", "placeholder"],
    )
    assert split_configuration(CONFIGURATIONS["metricSpec"]) == ([], [], [])
    assert [
        snake_case(name)
        for name in ("epochCount", "seed", "maxTokens", "timeoutSeconds")
    ] == ["epoch_count", "seed", "max_tokens", "timeout_seconds"]


FOLLOWING = """import numpy as np
import torch


def preprocess_images(images, divisor):
    return (images / divisor).astype(np.float32)


def initialize_model(seed):
    torch.manual_seed(seed)
    return torch.nn.Sequential(torch.nn.Linear(784, 128), torch.nn.ReLU(), torch.nn.Linear(128, 10))


def train_model(model, features, labels, epoch_count, batch_size, learning_rate, seed):
    torch.manual_seed(seed)
    optimizer = torch.optim.SGD(model.parameters(), lr=learning_rate)
    loss_function = torch.nn.CrossEntropyLoss()
    for _ in range(epoch_count):
        order = torch.randperm(len(features))
        for start in range(0, len(features), batch_size):
            batch = order[start:start + batch_size]
            optimizer.zero_grad()
            loss_function(model(features[batch]), labels[batch]).backward()
            optimizer.step()


def compute_accuracy(predicted, actual):
    return float(sum(p == a for p, a in zip(predicted, actual)) / len(predicted))
"""


def test_code_following_the_configuration_has_no_violations():
    for name, function in [
        ("preprocessSpec", "preprocess_images"),
        ("initializeSpec", "initialize_model"),
        ("fitSpec", "train_model"),
        ("metricSpec", "compute_accuracy"),
    ]:
        assert check(name, FOLLOWING, function)["violations"] == [], name


def test_undetermined_calls_literals_and_library_constants_go_to_the_judge():
    assert check("preprocessSpec", FOLLOWING, "preprocess_images")[
        "forwardedToJudge"
    ] == [
        "呼び先が決まらない: (images / divisor).astype（preprocess_images:6）",
        "ライブラリの定数: numpy.float32（preprocess_images:6）",
        "部品 numpy.ndarray.astype は、名前（astype）だけで照合した。型が決まらない",
    ]
    assert (
        "数のリテラル: 784（initialize_model:11）"
        in check("initializeSpec", FOLLOWING, "initialize_model")["forwardedToJudge"]
    )
    forwarded = check("fitSpec", FOLLOWING, "train_model")["forwardedToJudge"]
    assert "呼び先が決まらない: loss_function（train_model:23）" in forwarded
    assert (
        "部品 torch.Tensor.backward は、名前（backward）だけで照合した。型が決まらない"
        in forwarded
    )
    assert not [item for item in forwarded if item.startswith("数のリテラル")]


def test_literals_other_than_minus_one_zero_and_one_go_to_the_judge():
    source = """def preprocess_images(images, divisor):
    return images.reshape(-1, 1)[0] / divisor * 0.98 - 2
"""
    numbers = [
        item
        for item in check("preprocessSpec", source, "preprocess_images")[
            "forwardedToJudge"
        ]
        if item.startswith("数")
    ]
    assert sorted(numbers) == [
        "数のリテラル: 0.98（preprocess_images:2）",
        "数のリテラル: 2（preprocess_images:2）",
    ]


def test_library_outside_the_configuration():
    source = """from sklearn.preprocessing import scale


def preprocess_images(images, divisor):
    return scale(images).astype("float32") / divisor
"""
    assert check("preprocessSpec", source, "preprocess_images")["violations"] == [
        "ライブラリ: 構成に無いライブラリ sklearn（sklearn.preprocessing.scale、preprocess_images:5）",
        "逆向き: 構成に無い部品 sklearn.preprocessing.scale（preprocess_images:5）",
    ]


def test_component_not_called_and_component_outside_the_configuration():
    source = FOLLOWING.replace("torch.optim.SGD(", "torch.optim.Adam(")
    assert check("fitSpec", source, "train_model")["violations"] == [
        "逆向き: 構成に無い部品 torch.optim.Adam（train_model:16）",
        "部品: 構成の torch.optim.SGD を、呼んでいない",
    ]


def test_layer_order():
    source = FOLLOWING.replace(
        "torch.nn.Linear(784, 128), torch.nn.ReLU(), ", "torch.nn.Linear(784, 128), "
    )
    assert check("initializeSpec", source, "initialize_model")["violations"] == [
        "部品: 構成の torch.nn.ReLU を、呼んでいない",
        "層の並び: 構成は torch.nn.Linear → torch.nn.ReLU → torch.nn.Linear、コードは torch.nn.Linear → torch.nn.Linear",
    ]
    unknown = """import torch


def initialize_model(seed):
    torch.manual_seed(seed)
    layers = [torch.nn.Linear(784, 128), torch.nn.ReLU(), torch.nn.Linear(128, 10)]
    return torch.nn.Sequential(*layers)
"""
    result = check("initializeSpec", unknown, "initialize_model")
    assert result["violations"] == []
    assert (
        "層の並びが、実行前に決まらない（initialize_model:7）"
        in result["forwardedToJudge"]
    )
    missing = unknown.replace("return torch.nn.Sequential(*layers)", "return layers")
    assert check("initializeSpec", missing, "initialize_model")["violations"] == [
        "層の並び: torch.nn.Sequential を呼んでいない"
    ]


def test_settings_must_be_arguments_of_the_step_function():
    source = FOLLOWING.replace(
        "epoch_count, batch_size,", "epochs, batch_size,"
    ).replace("range(epoch_count)", "range(epochs)")
    assert check("fitSpec", source, "train_model")["violations"] == [
        "設定値: 構成の epochCount に当たる引数 epoch_count が、train_model に無い"
    ]
    nested = """from pathlib import Path


def create_prompt(instance, input_folder, file_name, template, placeholder):
    return template.replace(placeholder, (Path(input_folder) / instance / file_name).read_text())
"""
    assert check("createPromptSpec", nested, "create_prompt")["violations"] == []


def test_calls_outside_the_configuration_and_environment_variables():
    source = """import os

import numpy as np


def clip(images):
    return np.clip(images, 0, 200)


def preprocess_images(images, divisor):
    threads = os.environ["THREADS"]
    allowed = os.environ["OMP_NUM_THREADS"], os.getenv("LLM_BASE_URL")
    name = "HOME"
    home = os.environ.get(name)
    copied = dict(os.environ)
    return clip(images).astype(np.float32) / divisor
"""
    assert check("preprocessSpec", source, "preprocess_images")["violations"] == [
        "逆向き: 構成に無い環境変数 THREADS（preprocess_images:11）",
        "逆向き: 読む環境変数の名前が決まらない（preprocess_images:14）",
        "逆向き: 環境変数を、まとめて読む（preprocess_images:15）",
        "逆向き: 構成に無い部品 numpy.clip（clip:7）",
    ]


def test_constructors_methods_of_made_classes_and_calls_of_values():
    source = """from pathlib import Path

from scigym.data.question import Question
from scigym.eval import Evaluator


def read_partial_model(instance, input_folder, file_name):
    return Path(input_folder, instance, file_name).read_text()


def evaluate_model(instance):
    question = Question(instance, "fully_observable")
    evaluator = Evaluator()
    return evaluator(question)
"""
    assert check("readPartialSpec", source, "read_partial_model") == {
        "violations": [],
        "forwardedToJudge": [],
    }
    result = check("evaluateSpec", source, "evaluate_model")
    assert result["violations"] == [
        "逆向き: 構成に無い部品 scigym.eval.Evaluator（evaluate_model:13）"
    ]
    assert result["forwardedToJudge"] == [
        "呼び先が決まらない: evaluator（evaluate_model:14）",
        "部品 scigym.eval.Evaluator.__call__ は、名前（__call__）だけで照合した。型が決まらない",
    ]


def test_dynamic_access_is_a_violation():
    source = """import importlib
import pickle

import numpy as np


def preprocess_images(images, divisor, name):
    module = importlib.import_module("numpy")
    scale = getattr(np, name)
    fixed = getattr(np, "float32")
    restored = pickle.loads(images)
    eval("1")
    original = preprocess_images.__wrapped__
    return images.astype(fixed) / divisor
"""
    violations = check("preprocessSpec", source, "preprocess_images")["violations"]
    assert violations == [
        "前提: importlib.import_module（preprocess_images:8）",
        "前提: 名前を組み立てる getattr（preprocess_images:9）",
        "前提: pickle.loads（preprocess_images:11）",
        "前提: eval を呼ぶ（preprocess_images:12）",
        "前提: __wrapped__ を使う（preprocess_images:13）",
    ]


def test_exception_types_in_except_are_not_library_constants():
    source = """import urllib.error
import urllib.request


def ask(url):
    try:
        return urllib.request.urlopen(url).read()
    except urllib.error.URLError:
        raise
"""
    configuration = {
        "fields": [["send", {"a": [], "library": "urllib.request.urlopen"}]]
    }
    assert check_configuration(
        configuration, source, "src/experiment.py", "ask", ENVIRONMENT
    ) == {
        "violations": [],
        "forwardedToJudge": [
            "呼び先が決まらない: urllib.request.urlopen(url).read（ask:7）"
        ],
    }


def test_missing_function():
    assert check("preprocessSpec", FOLLOWING, "missing")["violations"] == [
        "関数 missing が無い"
    ]


def test_pairs_and_list_items_are_values_of_their_field():
    pair = {
        "fields": [
            ["fst", {"string": "a"}],
            ["snd", {"fields": [["fst", {"string": ""}], ["snd", {"number": 0.0}]]}],
        ]
    }
    configuration = {
        "fields": [
            ["variants", {"list": [pair, pair]}],
            ["limits", pair],
            ["seed", {"number": 0}],
        ]
    }
    assert split_configuration(configuration) == (
        [],
        [],
        ["variants", "limits", "seed"],
    )
