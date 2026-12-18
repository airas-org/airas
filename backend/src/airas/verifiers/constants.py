"""研究リポジトリ、run の artifact、GitHub の名前の約束。書く側と読む側が、ここの同じ名前を使う。"""

from pathlib import Path

RELIABILITY_CONDITIONS = Path(__file__).parents[1] / "core" / "reliability_conditions"

VERIFICATION = Path("verification")
LEAN = VERIFICATION / "lean"
DECLARATIONS = LEAN / "Declarations.lean"
TARGET_CLAIMS = LEAN / "TargetClaims.lean"
PAPER_CLAIMS_MODULE = "PaperClaims"
OBSERVATIONS_LEAN = LEAN / "Observations.lean"
CHECKS_LEAN = LEAN / "Checks.lean"
VALUES_LEAN = LEAN / "Values.lean"
EXECUTION_CONFIG = VERIFICATION / "execution.json"
VALUES = VERIFICATION / "values.json"
VALUES_ERRORS = VERIFICATION / "values_errors.json"
JUDGEMENT = VERIFICATION / "judgement.json"
DECLARED = VERIFICATION / "declared.json"
PAPER_CHECK = VERIFICATION / "paper_check.json"
PAPER_JUDGEMENT = VERIFICATION / "paper_judgement.json"

EXECUTION = Path("execution")
RUN_OUTPUT = Path("run-output")

PREPARED_FILE = "prepared.json"
OBSERVED_OPERATIONS_FILE = "observed_operations.json"
LLM_EXCHANGES_FILE = "llm_exchanges.jsonl"
USAGE_FILE = "usage.json"
CODE_FILE = "code.json"
ENVIRONMENT_FILE = "environment.json"
REPOSITORY_COMMIT_FILE = "repository_commit.json"
LITERATURE_FILE = "literature.json"
INFERENCE_SERVER_FILE = "inference_server.json"
INFERENCE_SERVER_LOG_FILE = "inference_server.log"
LIBRARY_NAMES_FILE = "library_names.json"
REMOTE_RUN_FILE = "remote_run.json"
METRICS_FILE = "outputs/results/metrics.json"

EXPERIMENT_WORKFLOW = "run_experiment.yml"
PAPER_BUILD_WORKFLOW = "build_paper.yml"
RUN_OUTPUT_ARTIFACT = "run-output"
PAPER_ARTIFACT = "paper"
JUDGEMENT_ARTIFACT = "judgement"
PAPER_JUDGEMENT_ARTIFACT = "paper-judgement"
MAIN_BRANCH = "main"
AGENT_LOG_BRANCH = "agent-log"

THREAD_COUNT_VARIABLES = ["OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"]
SEARCH_TOOL_PREFIX = "mcp__airas__search"

# 記録（Record）の欄のうち、Lean 以外の検証器の結果の欄。記録の組み立て（assemble_record.Builder.build）には入れず、verify_without_lean が、その後に、ビルドと同時に作る
CHECK_FIELDS = (
    "codeChecks",
    "promptTemplateChecks",
    "extractionChecks",
    "runValueChecks",
    "agentLog",
    "trainingChecks",
    "interactionChecks",
    "modelStates",
    "selectiveChecks",
    "paperCheck",
    "paperJudgements",
    "literatureJudgements",
    "literatureComparisons",
)
