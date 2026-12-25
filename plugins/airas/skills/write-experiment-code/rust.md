# Rust

The rules for the code and its proofs (what goes in `src/lib.rs` and
what in `src/main.rs`, which crates to use, the names of the theorems,
the axioms a proof may use) are in `AGENTS.md` (実験コードの書き方).
This file holds only how the steps of `SKILL.md` are done.

## 1. Code

`src/main.rs` is the entry point and connects the steps. Call every
function the declarations name directly from `src/main.rs`: a function
of `src/lib.rs` called only from another one there is not observed.

## 2. Environment

The dependencies are in `Cargo.toml` and `Cargo.lock`. Leave the crate's
name, `[profile.release]` and `rust-toolchain.toml` as the template has
them: the conversion to Lean and the observation of the calls rest on
them. `Cargo.lock` comes back from the `prove` workflow (step 4).

## 3. Run settings

Start from `examples/execution/rust_on_runner.json`.

## 4. Proof

The `prove` workflow starts by itself on a push that changes the Rust,
the converted Lean or the proofs. It builds the Rust, converts it to
Lean with Aeneas and builds the proofs. Nothing is built on the local
machine.

1. Push the code. Find the run with `get_workflow_runs` and follow it
   with `get_experiment_run_status`, which gives the end of the log when
   it fails.
2. If the Rust does not compile or Aeneas cannot convert it, change the
   Rust and push again.
3. Bring the converted Lean back with `download_workflow_artifacts` on
   that run: it writes `Cargo.lock` and `verification/lean/Generated/`.
   They are there even when the run failed at the proofs. Commit them
   as they came.
4. Write the proofs about the converted functions in
   `verification/lean/Proofs/` and push.
5. When the run fails, read the reason, fix the Rust or the proof and
   push. After a change to the Rust, take the converted Lean again (3).
   Repeat until the run succeeds.

The commit `declaredCommit` names (step 5 of `SKILL.md`) holds the
`Cargo.lock`, the converted Lean and the proofs of the run that
succeeded.
