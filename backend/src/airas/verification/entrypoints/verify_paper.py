"""論文の検証の workflow（verify_paper.yml）の工程の順。

照合の事実を集める → 文の LLM の判定 → 記録に足して Lean で判定する
"""

import json

from airas.verification.constants import (
    PAPER_CHECK,
    PAPER_CLAIMS_MODULE,
    PAPER_JUDGEMENT,
    VALUES,
)
from airas.verification.declarations import write_mechanism_files
from airas.verification.entrypoints._github_client import github_client
from airas.verification.observation_and_record.record import assemble_lean_files
from airas.verification.observation_and_record.record.paper import paper_check
from airas.verification.verifiers.agent_log.agent_log import rewrite_count
from airas.verification.verifiers.lean import judge
from airas.verification.verifiers.llm_as_a_judge.paper import sentence_judgements


def verify(repository: str, source_path: str, model: str, root: str) -> None:
    """論文の検証の workflow（verify_paper.yml）。照合の結果を記録に足して、PaperClaims.lean の根の T の木を判定する。"""
    write_mechanism_files()
    check, shown, main_activities = paper_check(
        github_client(), repository, source_path
    )
    check["mainRewriteCount"] = rewrite_count(main_activities)
    judgements = sentence_judgements(model, **shown)
    paper_fields = {"paperCheck": check, "paperJudgements": judgements}
    record = json.loads(VALUES.read_text(encoding="utf-8")) | paper_fields
    assemble_lean_files.write_lean(
        record, assemble_lean_files.write_observations(record)
    )
    PAPER_CHECK.write_text(
        json.dumps(paper_fields, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    judged = judge.verify_with_lean(root, PAPER_CLAIMS_MODULE)
    PAPER_JUDGEMENT.write_text(
        json.dumps(judged, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    print(f"{root}: {judged['verdict']}")
