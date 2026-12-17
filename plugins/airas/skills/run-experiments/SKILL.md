---
name: run-experiments
description: Run an AIRAS research's experiment in its repository workflows (sanity runs and their automatic verification until they pass, the user's go-ahead, then the one full run) and commit the full run's verification output as it came. Use when the code and the declarations are committed and the next thing is to run, check on, or collect a run.
---

# Run the experiments

The owner and the repository come from the clone's `origin`. A run
executes the commit named by `declaredCommit`, so push first. When an
experiment run succeeds, the `verify` workflow starts by itself on it.

## Sanity runs

1. `dispatch_experiment` with `mode="sanity"`.
2. Follow it with `get_workflow_runs` between other work: first
   `run_experiment sanity`, then `verify (run_experiment sanity)`. When
   a run fails, `get_experiment_run_status` gives the end of each failed
   job's log.
3. When the verification finishes, `download_workflow_artifacts` on it.
   Read `verification/judgement.json`: which nodes are false or
   unverifiable, and why (`verification/values_errors.json` lists the
   values that could not be obtained). Commit these files as they came.
4. Fix the code (`write-experiment-code`) or the declarations
   (`declare-research`) and run again, until nothing fails because of
   the code or the declarations.

## Before the full run

Show the user the last sanity verification: the verdict of `T0` and of
each `C`, with the reason for each false or unverifiable one. **Wait for
their go-ahead.**

## Full run

1. `dispatch_experiment` with `mode="full"`, once. If it fails or stops,
   do not dispatch it again: report to the user.
2. When `verify (run_experiment full)` finishes,
   `download_workflow_artifacts` on it and commit the files as they
   came.
3. Report the judgement as it is: the verdict of the main claim, and
   every false or unverifiable node with its reason.

**Output**: the full run's verification output, committed as it came.
