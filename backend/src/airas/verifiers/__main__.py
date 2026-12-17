"""命令の入口。実験リポジトリの一番上で動かす。

python -m airas.verifiers run full|sanity      宣言（Declarations.lean の declaredCommit）が指定する commit を取り出し、その中身だけで実験を実行する
python -m airas.verifiers execute full|sanity  データを用意し、実験を実行し、観測したものを run-output/ に集める
python -m airas.verifiers lean                 辞書と仕様のテンプレートと判定のコマンドを、verification/lean に写す（宣言のファイルが import する）
python -m airas.verifiers verify full|sanity <リポジトリ> <根の T> <LLM as a judge の LLM> <工程をつなぐファイル>
    記録の組み立て（実験の run の artifact と artifact の外の事実を集め、verification/lean/Observations.lean に書く）→
    Lean 以外の検証（Checks.lean に書く）とビルドを同時に → Lean の検証（Values.lean で 1 つの記録にまとめ、根の T の木を判定して verification/judgement.json に書く）。
    宣言の値（論文の \\decl{鍵} が引く）を verification/declared.json に書く
python -m airas.verifiers paper_build <原稿>  論文の埋め込みの定義、埋め込んだ値、開発用の版を、原稿の隣に書く
python -m airas.verifiers paper_verify <リポジトリ> <原稿> <LLM as a judge の LLM> <根の T>
    論文のビルドの run と判定の結果から PaperCheck を作り、記録に足して、PaperClaims.lean の根の T の木を判定する
"""

import importlib
import sys

# 実験の実行が検証器を読み込まないよう、命令のモジュールだけを import する
COMMANDS = {
    "run": ("experiment_workflow.run", "run"),
    "execute": ("experiment_workflow.run", "execute"),
    "lean": ("declarations", "write_mechanism_files"),
    "verify": ("verification_workflow.verify", "verify"),
    "paper_build": ("paper_workflow.paper", "build"),
    "paper_verify": ("paper_workflow.paper", "verify"),
}

if __name__ == "__main__":
    module, function = COMMANDS[sys.argv[1]]
    command = getattr(importlib.import_module(f"airas.verifiers.{module}"), function)
    command(*sys.argv[2:])
