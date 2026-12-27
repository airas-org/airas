"""命令の入口。実験リポジトリの一番上で動かす。

python -m airas.verification observe_experiment full|sanity  宣言（Declarations.lean の declaredCommit）が指定する commit を取り出し、その中身だけで実験を実行し、観測したものを run-output/ に集める
python -m airas.verification copy_lean_files                 辞書とコードの仕様のテンプレートと判定のコマンドを、verification/lean に写す（宣言のファイルが import する）
python -m airas.verification convert_rust                    リポジトリの一番上の Rust のクレートを Lean に変換して verification/lean/Generated に書き、自作の関数ごとの判定（証明が必要、受け入れる、分けてください など）を出す
python -m airas.verification build_declarations <根の T>  宣言とターゲット主張をビルドし、検証の前の木（記録に依る節は未検証）を verification/judgement.json に書く
python -m airas.verification verify_experiment full|sanity <リポジトリ> <実験の run の番号> <根の T> <LLM as a judge の LLM> <工程をつなぐファイル>
    記録の組み立て（検証を起動した実験の run の artifact と artifact の外の事実を集める）→ Lean 以外の検証とビルドを同時に →
    記録の全体を verification/values.json に書く → Lean の検証（Lean が values.json を読み、根の T の木を判定して verification/judgement.json に書く）。
    宣言の値（論文の \\decl{鍵} が引く）を verification/declared.json に書く
python -m airas.verification build_paper <原稿>  論文の埋め込みの定義、埋め込んだ値、開発用の版を、原稿の隣に書く
python -m airas.verification verify_paper <リポジトリ> <原稿> <LLM as a judge の LLM> <根の T>
    論文のビルドの run と判定の結果から PaperCheck を作り、記録に足して verification/paper_values.json に書き、PaperClaims.lean の根の T の木を判定する
"""

import importlib
import sys

# 実験の実行が検証器を読み込まないよう、命令のモジュールだけを import する
COMMANDS = {
    "observe_experiment": ("entrypoints.observe_experiment", "run"),
    "copy_lean_files": ("declarations", "write_mechanism_files"),
    "convert_rust": (
        "verifiers.formalization_faithfulness.conversion",
        "convert_rust",
    ),
    "build_declarations": ("entrypoints.verify_experiment", "build_declarations"),
    "verify_experiment": ("entrypoints.verify_experiment", "verify"),
    "build_paper": ("entrypoints.build_paper", "build"),
    "verify_paper": ("entrypoints.verify_paper", "verify"),
}

if __name__ == "__main__":
    module, function = COMMANDS[sys.argv[1]]
    command = getattr(importlib.import_module(f"airas.verification.{module}"), function)
    command(*sys.argv[2:])
