"""torch のテンソルとモデルの観測の確かめ。torch の入った Python（環境変数 TORCH_PYTHON）で、見られる側を動かす。無ければ飛ばす。"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

TARGET = Path(__file__).parent / "os_trace_target"
PYTHON = os.environ.get("TORCH_PYTHON", "")


@pytest.mark.skipif(not PYTHON, reason="torch の入った Python（TORCH_PYTHON）が無い")
def test_tensors_and_models_are_read_like_inside_the_process(tmp_path):
    output = tmp_path / "observed_writes.json"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "airas.verification.observation_and_record.observers.os_trace",
            "--output",
            str(output),
            "--process-id-file",
            str(tmp_path / "process_id"),
            "--watch",
            str(tmp_path / "results"),
            "--language",
            "python",
            "--code",
            str(TARGET),
            "--",
            PYTHON,
            str(TARGET / "torch_experiment.py"),
        ],
        cwd=tmp_path,
        check=True,
    )
    calls = {
        call["function"].split(".")[-1]: call
        for call in json.loads(output.read_text())["calls"]
    }
    expected = json.loads((tmp_path / "expected.json").read_text())
    double = calls["double"]["arguments"]
    assert [double["values"]["sha256"], double["values"]["rows"]] == expected["values"]
    assert double["values"]["dtype"] == "int64" and double["values"]["shape"] == [3]
    assert [double["matrix"]["sha256"], double["matrix"]["rows"]] == expected["matrix"]
    # 隙間なく並ばない（転置した）テンソルは、形だけ
    assert double["view"]["shape"] == [3, 4] and "sha256" not in double["view"]
    assert calls["double"]["returned"]["sha256"] == expected["doubled"]
    # numpy の配列と、それと同じバイト列の torch のテンソルは、同じ SHA-256
    same = calls["same"]["arguments"]
    assert (
        same["array"]["sha256"] == same["tensor"]["sha256"]
        and same["array"]["rows"] == same["tensor"]["rows"]
    )
    model = calls["make_model"]["returned"]
    assert [model["sha256"], model["layers"]] == expected["model"] and model[
        "training"
    ] is True
    assert model["layers"] == [
        {"kind": "Linear", "size": [4, 3]},
        {"kind": "ReLU", "size": []},
        {"kind": "Linear", "size": [3, 2]},
    ]
    # 推論の前後: 重みは同じ、モードは、関数の中の eval で変わる
    before, after = (
        calls["predict"]["arguments"]["model"],
        calls["predict"]["argumentsAfter"]["model"],
    )
    assert before["sha256"] == after["sha256"] == expected["model"][0]
    assert before["training"] is True and after["training"] is False
