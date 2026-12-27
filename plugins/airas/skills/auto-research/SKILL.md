---
name: auto-research
description: Run one AIRAS research from start to finish in the Lean-first flow (literature, hypothesis, declarations and target claims in Lean, experiment code, the full run, verification, paper). This skill holds only the order of the steps and how to keep the user oriented; each step's how-to lives in its own skill. Use when the user wants to do, continue or check on a research ("run a research on …", "研究を進めて", "続きをやって", "今どこ？", "次は何？"), even when they name no command.
---

# AIRAS research

This file owns the **order** of the steps and nothing else. Each step's
how-to is in its own skill: invoke that skill on entering the step and
follow it. What must hold through the whole research, whatever the step,
is in the AIRAS MCP server's instructions and is not repeated here.

## Before the first step

1. **Check that this conversation is inside a research repository**: the
   project folder has `verification/airas_version.txt` and a git
   `origin`. If not, do not start: invoke `setup-repository`, which
   creates the repository and tells the user how to reopen the
   conversation inside it.
2. **Check that the agent log is being recorded.** The hook set in
   `.claude/settings.json` runs before every tool call and never stops a
   call when it fails; it appends failures to the error log named in
   that file. After your first tool call, read the end of that log. If
   this conversation added lines, stop and tell the user.
3. **Find where the research stands** ("To resume" under the steps
   table) and tell the user in two or three lines: what is already
   done, which step comes next, and what that step will need from
   them.

## Steps

Run the steps in order.

| # | Skill | Leaves behind |
|---|---|---|
| 1 | `search-papers` | the literature the research rests on, found through the AIRAS search tools |
| 2 | `generate-hypothesis` | the main claim to test, stated to the user |
| 3 | `declare-research` | `verification/lean/TargetClaims.lean` and `verification/lean/Declarations.lean`, committed and built by `build_declarations` |
| 4 | `write-experiment-code` | `src/`, for Rust the proofs that it computes what the specifications say (built by `convert_and_prove`), `verification/execution.json` and the pinned environment in one commit; that commit's sha in the declaration's `declaredCommit`; the declaration committed again |
| 5 | `run-experiments` | sanity runs until their verification passes, the full run, and its verification's output (`verification/judgement.json` and the files that come with it) committed as it came; while nodes are left unverified, their decomposition and another full run; the verification starts by itself after each successful run |
| 6 | `write-paper` | `paper/main.tex` and `verification/lean/PaperClaims.lean`, the paper built (its verification starts by itself), the verification's output (`verification/paper_judgement.json`) committed as it came, and the PDF handed to the user |

To resume, find the first step whose files are missing. Steps 1 and 2
leave no file: when the target claims do not exist yet, start from
step 1 unless the user says the literature or the hypothesis is already
settled.

Going back:

- Steps 1–3 loop freely: a hypothesis the literature does not settle
  sends you back to the search, and a claim that cannot be written sends
  you back to the hypothesis.
- Steps 3–4 and the sanity runs of step 5 loop until a sanity run and
  its verification go through. Every change to the code moves
  `declaredCommit`, so the declaration is committed again each time.
- **After a full run**, the nodes its verification left unverified go
  back to step 3 to be decomposed, and the full run is dispatched again
  (`run-experiments` says how). While a run or its verification is going
  on, nothing from steps 3–4 changes.

## Keeping the user oriented

The user should never need to know a step's name or command.

- On entering a step, say in one line which step it is and what it will
  produce. On leaving it, say what was produced and which step is next,
  then go on without waiting.
- When the user asks what they can do, or seems unsure how to go on,
  tell them the two commands that are enough: `/airas:setup-repository`
  to start a new research, and `/airas:auto-research` to carry out or
  continue the one in this folder. Any single step can also be asked for
  in plain words.
- When the research is finished, say so. If the user wants a follow-up
  that builds on it, point them to `/airas:setup-repository`.
