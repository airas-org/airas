---
name: write-experiment-code
description: Write the experiment code (`src/`) and its run settings (`verification/execution.json`) for an AIRAS research, prove that the Rust code computes what the specifications say, commit them, and point the declarations at that commit. Use after the target claims are written, and whenever a sanity run's verification shows the code or its proof must change (never after the full run).
---

# Write the experiment code

The run checks out the commit named by `declaredCommit`, prepares the
data, runs `command` from `verification/execution.json` and observes it
at the OS level. The verification reads the functions that the
declarations and the specifications name, so the code implements
exactly what the target claims say.

Write the code in Rust unless the user asks for Python. The steps below
are the same for both; before the first one, read the file of the
language, which says how each step is done in it:

- Rust: [rust.md](rust.md)
- Python: [python.md](python.md)

1. **Write `src/`.** The run sets `RUN_MODE` to `sanity` or `full`. A
   sanity run replaces each dataset at its `path` with synthetic data of
   the same shape, so the code must run on that too. For a table
   (`kind: "parquet"`), write a script that makes a small synthetic
   table with the same columns as the real one, and commit the script
   and the table with the code. Make it from the documented format only,
   never from the real data.
   Pass a function the data it works on as a list, a row or a file. A
   number or a string passed directly is recorded as a setting, not as
   an input.
2. **Pin the environment**, so that `setup_command` installs it from the
   lock file.
3. **Write `verification/execution.json`**: `language` (the language of
   the code you write and of the code that launches it), the commands,
   `code_paths`, the datasets and their synthetic sanity data, the
   outputs, and the inference server or LLM proxy when the experiment
   calls an LLM. The examples and the meaning of every field are in
   `examples/execution/`.
   Write the `location` of a dataset that holds test data only with the
   Write or Edit tool: the verification counts any other tool call whose
   arguments contain it (a shell command, a fetch, a subagent's prompt)
   as an access to the test data, and the agent log cannot be rewritten.
4. **Commit and push, and check the code against the specifications** as
   the language's file says. Never change a specification to make the
   code pass.
5. **Point the declarations at the commit**: put the full sha of the
   commit that holds the finished code in `declaredCommit` in
   `Declarations.lean` and commit again. Every later change to the code
   moves `declaredCommit` the same way.

**Output**: the code, its proofs (Rust), the environment and
`execution.json` in one commit, and the declarations naming it.
