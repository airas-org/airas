---
name: write-experiment-code
description: Write the experiment code (`src/`) and its run settings (`verification/execution.json`) for an AIRAS research, commit them, and point the declarations at that commit. Use after the target claims are written, and whenever a sanity run's verification shows the code must change (never after the full run).
---

# Write the experiment code

The run checks out the commit named by `declaredCommit`, prepares the
data, runs `command` from `verification/execution.json` and observes it
at the OS level. The verification reads the functions that the
declarations and the specifications name, so the code implements
exactly what the target claims say.

1. **Write `src/`**, with `src/run_experiment.py` as the entry point
   (the verify workflow names it). Follow `AGENTS.md` (実験コードの書き方).
   The run sets `RUN_MODE` to `sanity` or `full`. A sanity run replaces
   each dataset at its `path` with synthetic data of the same shape, so
   the code must run on that too. For a table (`kind: "parquet"`), write
   a script that makes a small synthetic table with the same columns as
   the real one, and commit the script and the table with the code. Make
   it from the documented format only, never from the real data.
2. **Pin the environment**: the dependencies in `pyproject.toml` and
   `uv.lock` (Python 3.12), installed by `setup_command` from the lock.
3. **Write `verification/execution.json`**: the commands, `code_paths`,
   the datasets and their synthetic sanity data, the outputs, and the
   inference server or LLM proxy when the experiment calls an LLM. The
   examples and the meaning of every field are in `examples/execution/`.
   Write the `location` of a dataset that holds test data only with the
   Write or Edit tool: the verification counts any other tool call whose
   arguments contain it (a shell command, a fetch, a subagent's prompt)
   as an access to the test data, and the agent log cannot be rewritten.
4. **Commit, then point the declarations at it**: put that commit's full
   sha in `declaredCommit` in `Declarations.lean` and commit again. Every
   later change to the code moves `declaredCommit` the same way.

**Output**: the code, the environment and `execution.json` in one
commit, and the declarations naming it.
