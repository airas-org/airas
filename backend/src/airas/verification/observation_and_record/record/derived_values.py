"""記録の組み立て（assemble_record.Builder）が集めた呼び出しと、宣言から計算する値。検証器ではない（Lean が判定する欄の値を作る）。

- 相互作用の照合（interactionChecks）は、Declarations.lean の DeclaredInteraction の関数の呼び出しごと。環境は、environmentArgument の引数の値の SHA-256。
  入力は、inputsArgument の引数の値（行、または行の並び）の、（項目の名前、数）。
- 学習の照合（trainingChecks）は、Declarations.lean の DeclaredTraining の関数の呼び出しごと。データは、配列の引数の SHA-256。
  エポックごとの行は、その呼び出しの中の epochFunction の呼び出しごとの、配列の引数の行の SHA-256。
- 推論の前後のモデル（modelStates）は、Declarations.lean の DeclaredInference の関数の呼び出しごとの、引数のモデルの、
  入口と戻る時点の重みの SHA-256 と、戻る時点のモード（train か eval。読めなければ空）。引数にモデルが無い呼び出しは、数えない。
- プロンプトのひな形の照合は、引数 template と placeholder を受ける関数ごと。データの行のどれかの値を、印に入れたものと、書いたプロンプトを比べる。
- 取り出しの照合は、ファイルを書く関数ごと。書いたファイルのどの行も、その呼び出しに渡されたもの（読んだファイル、文字列の値）の中にあるか。
"""

import jinja2

from airas.verification import declarations
from airas.verification.observation_and_record.record.assemble_record import (
    Builder,
    _arrays,
    _chat_template_environment,
    _numbers,
    _readable,
    _server_config,
    _text_values,
    observed_value,
)


def chat_template_mismatches(server: dict | None, exchanges: list[dict]) -> int:
    """成功したやりとりのうち、chat template をメッセージに当てたものが、推論サーバーが受け取ったプロンプトと違うものの数。"""
    if server is None:
        return 0
    config = _server_config()
    template = server.get(
        "chatTemplate", server["queries"].get("props", {}).get("chat_template", "")
    )
    compiled = _chat_template_environment().from_string(template)
    mismatched = 0
    for exchange in exchanges:
        if exchange["status"] != 200:
            continue
        try:
            rendered = compiled.render(
                messages=exchange["_messages"],
                add_generation_prompt=True,
                **config.get("template_variables", {}),
            )
        except jinja2.TemplateError:
            rendered = None
        mismatched += rendered != exchange["_verbosePrompt"]
    return mismatched


def interaction_checks(calls: list[dict], raw: list[dict]) -> list[dict]:
    checks = []
    for declared in declarations.declared_values(
        "DeclaredInteraction",
        {
            "function": "function.name",
            "environment": "environmentArgument",
            "inputs": "inputsArgument",
        },
    ):
        for call, original in zip(calls, raw, strict=False):
            if call["function"] != declared["function"]:
                continue
            arguments = original.get("arguments") or {}
            environment = arguments.get(declared["environment"])
            if environment is None or not _readable(environment):
                raise ValueError(
                    f"{declared['function']} の環境の値（引数 {declared['environment']}）が読めない"
                )
            checks.append(
                {
                    "function": declared["function"],
                    "environment": observed_value(environment)["checksum"],
                    "inputs": _numbers(arguments.get(declared["inputs"])),
                }
            )
    return checks


def model_states(calls: list[dict], raw: list[dict]) -> list[dict]:
    states = []
    for declared in declarations.declared_values(
        "DeclaredInference", {"function": "function.name"}
    ):
        for call, original in zip(calls, raw, strict=False):
            if call["function"] != declared["function"]:
                continue
            after = original.get("argumentsAfter") or {}
            states += [
                {
                    "function": declared["function"],
                    "before": value.get("sha256", ""),
                    "after": after.get(name, {}).get("sha256", ""),
                    "mode": {True: "train", False: "eval"}.get(
                        after.get(name, {}).get("training"), ""
                    ),
                }
                for name, value in (original.get("arguments") or {}).items()
                if value and "layers" in value
            ]
    return states


def training_checks(calls: list[dict], raw: list[dict]) -> list[dict]:
    checks = []
    for declared in declarations.declared_values(
        "DeclaredTraining", {"function": "function.name", "epoch": "epochFunction"}
    ):
        epochs: dict[int, list[list[str]]] = {}
        for index, call in enumerate(calls):
            if call["function"] != declared["epoch"]:
                continue
            # 外側をたどり、いちばん近い学習の関数の呼び出しに付ける
            outer = raw[index].get("parent")
            while (
                outer is not None and calls[outer]["function"] != declared["function"]
            ):
                outer = raw[outer].get("parent")
            if outer is not None:
                epochs.setdefault(outer, []).append(
                    [
                        row
                        for value in _arrays(raw[index].get("arguments") or {})
                        for row in value["rows"]
                    ]
                )
        checks += [
            {
                "function": declared["function"],
                "data": [
                    value["sha256"]
                    for value in _arrays(raw[index].get("arguments") or {})
                ],
                "epochRows": epochs.get(index, []),
            }
            for index, call in enumerate(calls)
            if call["function"] == declared["function"]
        ]
    return checks


def prompt_template_checks(
    builder: Builder, calls: list[dict], raw: list[dict]
) -> list[dict]:
    checks: dict[str, dict] = {}
    for call, original in zip(calls, raw, strict=False):
        arguments = original.get("arguments") or {}
        if not ({"template", "placeholder"} <= arguments.keys()):
            continue
        template, placeholder = (
            arguments["template"].get("value"),
            arguments["placeholder"].get("value"),
        )
        check = checks.setdefault(
            call["function"],
            {
                "template": template,
                "placeholder": placeholder,
                "pairs": [],
                "mismatched": [],
            },
        )
        texts = [
            text
            for key, value in arguments.items()
            if key not in ("template", "placeholder")
            for text in _text_values(value)
        ]
        for data, prompt in zip(call["arguments"], call["writes"], strict=False):
            check["pairs"].append(([data], prompt))
            written = builder.file_text(prompt["location"])
            if written is None or not any(
                written == template.replace(placeholder, text) for text in texts
            ):
                check["mismatched"].append(([data], prompt))
    return list(checks.values())


def extraction_checks(
    builder: Builder, calls: list[dict], raw: list[dict]
) -> list[dict]:
    checks: dict[str, dict] = {}
    for call, original in zip(calls, raw, strict=False):
        if not call["writes"]:
            continue
        check = checks.setdefault(
            call["function"],
            {"function": call["function"], "outputs": [], "fromInputs": []},
        )
        given = [
            text
            for value in (original.get("arguments") or {}).values()
            for text in _text_values(value)
        ]
        given += [
            text
            for value in call["reads"]
            if (text := builder.file_text(value["location"])) is not None
        ]
        for output in call["writes"]:
            check["outputs"].append(output)
            text = builder.file_text(output["location"])
            if text and all(
                any(line.strip() in source for source in given)
                for line in text.splitlines()
                if line.strip()
            ):
                check["fromInputs"].append(output)
    return list(checks.values())


def run_value_checks(
    calls: list[dict], metrics: dict, mode: str
) -> list[tuple[str, int]]:
    """集計の関数ごとに、本番の run の評価指標の値が、そのまま渡された run の数。値の並びが、出力の、ある評価指標の並びと同じなら、その run を数える。"""
    lists = [
        value
        for value in metrics.values()
        if isinstance(value, list) and value and not isinstance(value[0], bool)
    ]
    result: list[tuple[str, int]] = []
    for call in calls:
        numbers = [value["number"] for value in call["arguments"]]
        if (
            numbers
            and all(number is not None for number in numbers)
            and any(numbers == list(values) for values in lists)
        ):
            result.append((call["function"], 1 if mode == "full" else 0))
    return result
