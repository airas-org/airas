from pathlib import Path

# Where an experiment run writes its results, relative to the repository
# root (and, during a run, to the working directory). Passed to the entry
# point as `results_dir=`.
RESULTS_DIR = ".research/results"

# The paper's canonical record: preregistered declarations plus the
# machine-computed results layer. One per repository, shared by every
# LaTeX template.
RECORD_FILENAME = "record.json"
RECORD_PATH = f".research/{RECORD_FILENAME}"
VERIFICATION_MD_PATH = ".research/verification.md"

# What a run writes into its .research/results/<run_id>/ directory, and the
# reserved directory name for cross-run aggregates.
METRICS_FILENAME = "metrics.json"
COMPARISON_KEY = "comparison"
COMPARISON_METRICS_FILENAME = "aggregated_metrics.json"
OBSERVED_FILENAME = "observed.json"

# The trusted layer the template ships and the agent may not edit: the
# Makefile every run goes through, and the observation hook it puts on
# PYTHONPATH so every Python process of a run writes what it loaded and called.
MAKEFILE_PATH = "Makefile"
HOOK_PATH = ".airas/sitecustomize.py"
TRUSTED_PATHS = (MAKEFILE_PATH, ".github", ".airas")

# The literature the research drew on: one directory per source holding
# the paper's text and/or its repository's snapshot (one page per file),
# which its quoted passages are checked against. Pages are separated by a
# form feed, as pdftotext does.
SOURCES_DIR = ".research/sources"
FULLTEXT_FILENAME = "fulltext.txt"
# What fetch_literature.yml wrote for a source besides its text: the search
# row as its source returned it, the search, how the text was fetched.
SOURCE_METADATA_FILENAME = "metadata.json"
# Which fetch_literature.yml run each .research/sources/<id>/ was imported from.
SOURCES_PROVENANCE_PATH = f"{SOURCES_DIR}/.provenance.json"
# The only workflow that writes .research/sources/.
FETCH_LITERATURE_WORKFLOW_PATH = ".github/workflows/fetch_literature.yml"


def fulltext_relpath(source_id: str) -> str:
    return f"{SOURCES_DIR}/{source_id}/{FULLTEXT_FILENAME}"


def repository_snapshot_relpath(repository_id: str) -> str:
    """'s1.r2' -> '.research/sources/s1/r2.txt'"""
    source_id, suffix = repository_id.split(".")
    return f"{SOURCES_DIR}/{source_id}/{suffix}.txt"


PAGE_SEPARATOR = "\f"
REFERENCES_BIB_FILENAME = "references.bib"

# The fork point: what an agent needs to resume the research from a commit.
# One directory per harness session holding the raw transcript, its neutral
# rendering and the harness configuration; one JSONL of step boundaries.
SESSIONS_DIR = ".research/sessions"
STEPS_PATH = ".research/trace/steps.jsonl"
DERIVED_FROM_PATH = ".research/derived_from.json"

# Method diagrams, by the current convention.
DIAGRAM_DIR = f"{RESULTS_DIR}/diagram"

# Diagrams used to live at the repository root instead. Kept for older
# repositories; remove in the next major release (see issue #913).
LEGACY_DIAGRAM_DIR = ".research/diagrams"


def repo_root(local_path: str) -> Path:
    return Path(local_path).expanduser().resolve()


def record_path(local_path: str) -> Path:
    return repo_root(local_path) / RECORD_PATH


# 研究リポジトリの workflow、artifact、ブランチの名前。agent の道具と信頼性の側の両方が使う
VERIFICATION = Path("verification")
EXPERIMENT_WORKFLOW = "run_experiment.yml"
PAPER_BUILD_WORKFLOW = "build_paper.yml"
VERIFY_EXPERIMENT_WORKFLOW = "verify_experiment.yml"
VERIFY_PAPER_WORKFLOW = "verify_paper.yml"
PAPER_ARTIFACT = "paper"
JUDGEMENT_ARTIFACT = "judgement"
PAPER_JUDGEMENT_ARTIFACT = "paper-judgement"
GENERATED_ARTIFACT = "generated"
MAIN_BRANCH = "main"
