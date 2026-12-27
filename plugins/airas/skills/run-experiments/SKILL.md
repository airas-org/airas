---
name: run-experiments
description: Run an AIRAS research's experiment in its repository workflows (sanity runs and their automatic verification until they pass, then the full run, repeated while nodes are left unverified) and commit each full run's verification output as it came. Use when the code and the declarations are committed and the next thing is to run, check on, or collect a run.
---

# Run the experiments

The owner and the repository come from the clone's `origin`. A run
executes the commit named by `declaredCommit`, so push first. When an
experiment run succeeds, the `verify_experiment` workflow starts by itself on it.
When a verification ends without its output (it failed or was stopped),
re-run it with `rerun_verification`: it verifies the same run again and
is not another full run.

## Sanity runs

1. `dispatch_experiment` with `mode="sanity"`.
2. Follow it with `get_workflow_runs` between other work: first
   `run_experiment sanity`, then `verify_experiment (run_experiment sanity)`. When
   a run fails, `get_experiment_run_status` gives the end of each failed
   job's log.
3. When the verification finishes, `download_workflow_artifacts` on it.
   Read `verification/judgement.json`: which nodes are false or
   unverified, and why (`verification/values_errors.json` lists the
   values that could not be obtained). Commit these files as they came.
4. Fix the code (`write-experiment-code`) or the declarations
   (`declare-research`) and run again, until nothing fails because of
   the code or the declarations.

## Before the full run

Show the user the last sanity verification: the verdict of `T0` and of
each `c`, with the reason for each false or unverified one.

## Full run

1. `dispatch_experiment` with `mode="full"`. If it fails or stops,
   report to the user before dispatching it again.
2. When `verify_experiment (run_experiment full)` finishes,
   `download_workflow_artifacts` on it and commit the files as they
   came.
3. Report the judgement as it is: the verdict of the main claim, and
   every false or unverified node with its reason.

## Unverified nodes

A node is unverified when nothing gave it a truth value: its proof is
not written yet (`sorry`), its formula cannot be computed, or it rests
on something the verification does not accept in place of a proof or a
computation (the node's reason names it). Every node above it is
unverified too.

1. Show the user the unverified nodes with their reasons.
2. Decompose each one as `declare-research` says, and show the Lean.
3. Run the sanity runs again and then the full run again.

A node that cannot be decomposed stays unverified, and so does the main
claim. Report it as it is.

**Output**: each full run's verification output, committed as it came.
