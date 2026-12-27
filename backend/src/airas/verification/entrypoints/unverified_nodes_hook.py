"""未検証の節の案内の hook。agent が応答を終えるとき（Claude Code と Codex の Stop、Gemini CLI の AfterAgent）に、agent の実行環境が呼ぶ。

最新の、成功した検証の run の artifact（judgement）を GitHub から読み、未検証の節があれば、節と理由を agent に返して、続けさせる。
案内は、検証の run 1 つにつき 1 回。

使い方: python -m airas.verification.entrypoints.unverified_nodes_hook（hook の入力は、標準入力の JSON）
"""

import io
import json
import logging
import os
import sys
import zipfile
from pathlib import Path

from airas.core.credentials import refresh_environment
from airas.core.research_paths import (
    JUDGEMENT_ARTIFACT,
    MAIN_BRANCH,
    VERIFY_EXPERIMENT_WORKFLOW,
)
from airas.verification.constants import JUDGEMENT
from airas.verification.entrypoints._github_client import github_client
from airas.verification.observation_and_record.observers.agent_log_hook import origin

# 案内を済ませた検証の run の番号（リポジトリごと）
ANNOUNCED = (
    Path.home() / ".cache" / "formal-first-verification" / "announced-verify-run"
)


def unverified_nodes(node: dict) -> list[str]:
    """木の、理由の付いた未検証の節。理由の無い未検証の節は、下の節が未検証なだけなので、除く。"""
    own = (
        [f"- {node['name']}: {node['reason']}"]
        if node["verdict"] == "unverified" and node["reason"]
        else []
    )
    return own + [
        line for child in node["children"] for line in unverified_nodes(child)
    ]


if __name__ == "__main__":
    # hook の標準エラーは、hook のエラーの記録に入る。通信の行（署名つきの URL を含む）を入れない
    logging.disable(logging.INFO)
    event = json.load(sys.stdin)
    # Codex は、プロジェクトの場所の環境変数を渡さない
    project = Path(os.environ.get("CLAUDE_PROJECT_DIR") or event["cwd"])
    owner, name = origin(project).removesuffix(".git").replace(":", "/").split("/")[-2:]
    refresh_environment()
    client = github_client()
    runs = client.list_workflow_runs_for_workflow(
        owner, name, VERIFY_EXPERIMENT_WORKFLOW, MAIN_BRANCH, "success", 1
    )["workflow_runs"]
    announced = ANNOUNCED / f"{owner}-{name}"
    if not runs or (announced.exists() and announced.read_text() == str(runs[0]["id"])):
        sys.exit()
    run = runs[0]
    [artifact] = [
        a
        for a in client.list_workflow_run_artifacts(owner, name, run["id"])["artifacts"]
        if a["name"] == JUDGEMENT_ARTIFACT
    ]
    archive = client.download_artifact_archive(owner, name, artifact["id"])
    tree = json.loads(zipfile.ZipFile(io.BytesIO(archive)).read(JUDGEMENT.name))
    announced.parent.mkdir(parents=True, exist_ok=True)
    announced.write_text(str(run["id"]))
    if nodes := unverified_nodes(tree):
        reason = "\n".join(
            [
                f"検証の run {run['id']}（{run['display_title']}）の結果に、未検証の節が {len(nodes)} 個ある。",
                *nodes,
                "利用者に示す。分解できる節は、式の了解をもらって分解し、試運転と本番をもう一度実行する。分解できない節は、未検証のまま報告する。",
            ]
        )
        print(json.dumps({"decision": "block", "reason": reason}, ensure_ascii=False))
