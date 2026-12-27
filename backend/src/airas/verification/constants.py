"""研究リポジトリ、run の artifact、GitHub の名前の約束。書く側と読む側が、ここの同じ名前を使う。"""

from pathlib import Path

from airas.core.research_paths import VERIFICATION

RELIABILITY_CONDITIONS = Path(__file__).parent / "definitions"

LEAN = VERIFICATION / "lean"
DECLARATIONS = LEAN / "Declarations.lean"
TARGET_CLAIMS = LEAN / "TargetClaims.lean"
PAPER_CLAIMS_MODULE = "PaperClaims"
# Rust の実験コードを Aeneas が変換した Lean と、それが仕様どおりであることの証明。どちらも LEAN の下のフォルダで、モジュールの名前の根でもある
GENERATED_MODULE = "Generated"
PROOFS_MODULE = "Proofs"
EXECUTION_CONFIG = VERIFICATION / "execution.json"
VALUES = VERIFICATION / "values.json"
VALUES_ERRORS = VERIFICATION / "values_errors.json"
JUDGEMENT = VERIFICATION / "judgement.json"
DECLARED = VERIFICATION / "declared.json"
PAPER_CHECK = VERIFICATION / "paper_check.json"
PAPER_JUDGEMENT = VERIFICATION / "paper_judgement.json"
PAPER_VALUES = VERIFICATION / "paper_values.json"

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

RUN_OUTPUT_ARTIFACT = "run-output"
AGENT_LOG_BRANCH = "agent-log"

THREAD_COUNT_VARIABLES = ["OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"]
SEARCH_TOOL_PREFIX = "mcp__airas__search"

# 記録（Record）の欄のうち、Lean 以外の検証器の結果の欄。記録の組み立て（assemble_record.Builder.build）には入れず、検証の流れ（entrypoints/verify_experiment.py の verify_without_lean）が、その後に、ビルドと同時に作る
CHECK_FIELDS = (
    "codeChecks",
    "proofs",
    "lockedCrates",
    "promptTemplateChecks",
    "extractionChecks",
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
