"""振る舞いの検証（実行前）の確かめ。実験コードは、実行しない。"""

from airas.verification.verifiers.formalization_faithfulness.behavior import (
    check_behavior,
)


def violations(source: str, function: str = "step") -> list[str]:
    return check_behavior(source, "src/experiment.py", function)["violations"]


def test_except_must_raise_or_put_the_error_into_the_output():
    source = """import logging


def raises(problems):
    for problem in problems:
        try:
            evaluate(problem)
        except ValueError as error:
            logging.warning(error)
            raise RuntimeError(problem) from error


def kept(problems):
    results, failures = [], {}
    for problem in problems:
        try:
            results.append(evaluate(problem))
        except ValueError as error:
            failures[problem] = repr(error)
            continue
    return results, failures


def kept_in_parts(problem):
    try:
        return evaluate(problem)
    except ValueError as error:
        message = {"problem": problem, "error": f"{type(error).__name__}: {error}"}
        return message


def returned(problem):
    try:
        return evaluate(problem)
    except ValueError as error:
        return repr(error)
"""
    for function in ("raises", "kept", "kept_in_parts", "returned"):
        assert violations(source, function) == [], function


def test_except_that_drops_the_error():
    source = """import logging


def swallowed(problems):
    scores = []
    for problem in problems:
        try:
            scores.append(evaluate(problem))
        except RuntimeError:
            pass
    return scores


def replaced(model, images):
    try:
        accuracy = evaluate(model, images)
    except ValueError:
        accuracy = 0.0
    return accuracy


def logged(problems):
    results = []
    for problem in problems:
        try:
            results.append(evaluate(problem))
        except ValueError as error:
            logging.warning(error)
            continue
    return results


def message_only(problem):
    try:
        return evaluate(problem)
    except ValueError as error:
        return str(error)


def one_branch(problem, strict):
    try:
        return evaluate(problem)
    except ValueError as error:
        if strict:
            raise
        return None
"""
    for function, line in [
        ("swallowed", 9),
        ("replaced", 17),
        ("logged", 27),
        ("message_only", 36),
        ("one_branch", 43),
    ]:
        assert violations(source, function) == [
            f"try … except: except の道が、raise も、例外の値を出力に入れることも通らない（{function}:{line}）"
        ], function


def test_failure_decided_from_results():
    source = """def step(model, images, baseline, seeds):
    if len(images) == 0:
        raise ValueError("画像が無い")
    score = evaluate(model, images)
    if score < 0.5:
        raise ValueError("収束しなかった")
    assert evaluate(model, images) > 0
    failures = {}
    for seed in seeds:
        accuracy = train(seed)
        if accuracy < baseline:
            failures[seed] = repr(RuntimeError("基準より低い"))
    return score, failures
"""
    assert violations(source) == [
        "結果を見てから失敗にする: 失敗にする条件に、工程の結果から来た値が入る（step:6）",
        "結果を見てから失敗にする: 失敗にする条件に、工程の結果から来た値が入る（step:7）",
        "結果を見てから失敗にする: 失敗にする条件に、工程の結果から来た値が入る（step:12）",
    ]


def test_return_break_and_continue_in_finally():
    source = """def step(problems):
    results = []
    for problem in problems:
        try:
            results.append(evaluate(problem))
        finally:
            for retry in range(3):
                break
            if not results:
                continue
    try:
        return results
    finally:
        return []
"""
    assert violations(source) == [
        "finally: finally の中の continue（step:10）",
        "finally: finally の中の return（step:14）",
    ]


def test_suppress_and_exit_returning_true():
    source = """import contextlib
from contextlib import suppress


class Quiet:
    def __enter__(self):
        return self

    def __exit__(self, kind, value, traceback):
        return True


class Loud:
    def __enter__(self):
        return self

    def __exit__(self, kind, value, traceback):
        return False


def step(problem):
    with suppress(ValueError):
        evaluate(problem)
    with contextlib.suppress(KeyError), Loud():
        evaluate(problem)
    with Quiet():
        return evaluate(problem)
"""
    assert violations(source) == [
        "with suppress の類: __exit__ が真を返すクラス experiment.Quiet（step:26）",
        "with suppress の類: contextlib.suppress（step:22）",
        "with suppress の類: contextlib.suppress（step:24）",
    ]


def test_exit_functions():
    source = """import os
import sys
from sys import exit as stop


def step(score):
    if score is None:
        sys.exit(1)
    os._exit(0)
    stop(1)
    quit()
    os.abort()
    return score
"""
    assert violations(source) == [
        "途中で終わる関数: sys.exit（step:8）",
        "途中で終わる関数: os._exit（step:9）",
        "途中で終わる関数: sys.exit（step:10）",
        "途中で終わる関数: quit（step:11）",
        "途中で終わる関数: os.abort（step:12）",
    ]


def test_functions_that_silence_warnings():
    source = """import warnings

import numpy as np


def step(values):
    warnings.filterwarnings("ignore")
    warnings.simplefilter(action="ignore", category=RuntimeWarning)
    warnings.simplefilter("error")
    np.seterr(all="ignore")
    with np.errstate(divide="ignore"):
        return values / 0
"""
    assert violations(source) == [
        "警告を消す関数: warnings.filterwarnings（step:7）",
        "警告を消す関数: warnings.simplefilter（step:8）",
        "警告を消す関数: numpy.seterr（step:10）",
        "警告を消す関数: numpy.errstate（step:11）",
    ]


def test_global_variables():
    source = """CACHE = {}
calls = 0
SETTINGS = type("Settings", (), {"rate": 1})


def step(key, value):
    global calls
    calls += 1
    CACHE[key] = value
    del CACHE["old"]
    SETTINGS.rate += 1
    local = {}
    local[key] = value

    def inner():
        CACHE = {}
        CACHE[key] = value
    return local
"""
    assert violations(source) == [
        "グローバル変数: global 文（calls、step:7）",
        "グローバル変数: モジュールの変数 CACHE を変える（step:9）",
        "グローバル変数: モジュールの変数 CACHE を変える（step:10）",
        "グローバル変数: モジュールの変数 SETTINGS を変える（step:11）",
    ]


def test_environment_variables():
    source = """import os
from os import environ


def step(device):
    os.environ["CUDA_VISIBLE_DEVICES"] = device
    del environ["OPENAI_BASE_URL"]
    os.environ.update({"A": "1"})
    os.environ.setdefault("B", "2")
    os.putenv("C", "3")
    os.unsetenv("D")
    return os.environ["HOME"]
"""
    assert violations(source) == [
        "環境変数: os.environ を変える（step:6）",
        "環境変数: os.environ を変える（step:7）",
        "環境変数: os.environ.update（step:8）",
        "環境変数: os.environ.setdefault（step:9）",
        "環境変数: os.putenv（step:10）",
        "環境変数: os.unsetenv（step:11）",
    ]


def test_helpers_called_from_the_step_are_checked_and_others_are_not():
    source = """import sys


def helper(value):
    sys.exit(value)


def unrelated():
    sys.exit(2)


class Runner:
    def run(self):
        eval("1")


def step(value):
    helper(value)
    return Runner().run()
"""
    assert violations(source) == [
        "前提: eval を呼ぶ（Runner.run:14）",
        "途中で終わる関数: sys.exit（helper:5）",
    ]


def test_missing_function():
    assert violations("x = 1\n") == ["関数 step が無い"]
