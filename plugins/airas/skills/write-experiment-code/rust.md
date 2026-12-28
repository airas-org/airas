# Rust

The rules for the code and its proofs (parts, wrappers and connections,
the three forms of a theorem, which crates to use and to declare, the names of
the theorems, the axioms a proof may use) are in `AGENTS.md`
(実験コードの書き方).
This file holds only how the steps of `SKILL.md` are done.

## 1. Code

The specification says only what the study does, step by step. It knows
nothing of the Rust, the proof, or which functions Lean cannot see. The
specification and the form of the theorem are fixed: when a proof does
not go through because the Rust differs from the specification, change
the Rust.

A part computes without calling an outside function. A connection calls
parts and outside functions in order: a part directly, an outside
function through a `trait` whose methods take `&mut self`. The proof of
a connection shows which outside functions are called, in which order
and with which values, and that the value it returns is the one the
specification makes from the same answers. It says nothing about what
the outside functions return.

Put the implementation of the trait in a file reachable from
`src/lib.rs`. Each of its methods is a wrapper: it passes the arguments
it received, in the same order, to one outside function and returns its
result. It calls no function of your own. When Aeneas converts a
wrapper, prove that it only passes (step 4). A wrapper Aeneas cannot
convert is checked mechanically instead. The LLM judge reads every
wrapper.

A function that calls wrappers is a connection, whatever its size: a
loop that asks a model until it is done, and the function that joins
all the steps (`run` in `src/pipeline.rs`, for example). Prove the
small ones first and use their theorems in the proof of the one that
calls them. The top one returns the values of the results file.
`src/main.rs` holds nothing else: it calls that function and writes
what it returned.

The observation records the calls written in the experiment code: every
function of your own files, and the functions of external crates they
call directly (named as Rust names them, for example
`pyo3::types::dict::{impl}::set_item`). It does not record the standard
library, or calls made inside a crate. Of a crate's function, or a
function called inside `src/lib.rs`, it keeps the first 100 calls; it
keeps every call when the function's name is written in
`Declarations.lean` or `TargetClaims.lean`.

A function that returns a value with decimals (a metric, a mean) returns
the integer `value × 10^digits`, with the digits the specification
declares, and the results file holds that integer. Compute with more
digits inside and round once, at the end. Do not compute with `f64`:
Aeneas cannot convert it.

## 2. Environment

The dependencies are in `Cargo.toml` and `Cargo.lock`. Leave the crate's
name, `[profile.release]` and `rust-toolchain.toml` as the template has
them: the conversion to Lean and the observation of the calls rest on
them. `Cargo.lock` comes back from the `convert_and_prove` workflow (step 4).

When the build needs more than `cargo build` (an embedded Python and
its packages, for example), write the preparation as a script, give it
as `setup_command`, and make the build step of `convert_and_prove.yml` run
`cargo update --workspace` and then the same script.

## 3. Run settings

Start from `examples/execution/rust_on_runner.json`.

## 4. Proof

The `convert_and_prove` workflow starts by itself on a push that changes the Rust,
the converted Lean or the proofs. It builds the Rust, converts it to
Lean with Aeneas and builds the proofs. Nothing is built on the local
machine.

1. Push the code. Find the run with `get_workflow_runs` and follow it
   with `get_experiment_run_status`, which gives the end of the log when
   it fails.
2. If the Rust does not compile, change it and push again. The step
   "Rust を Lean に変換する" prints a verdict for each of your
   functions. Change the Rust of those marked 分けてください or
   書き方が原因. When an outside function is what Aeneas cannot convert,
   move the call into a function that does nothing else: one that
   passes the arguments it received, in the same order, to that one
   outside function and returns its result is accepted (受け入れる).
   An accepted function is not proved, and the tree lists it.
3. Bring the converted Lean back with `download_workflow_artifacts` on
   that run: it writes `Cargo.lock` and `verification/lean/Generated/`.
   They are there even when the run failed at the proofs. Commit them
   as they came.
4. Write the proofs about the converted functions in
   `verification/lean/Proofs/` and push. A theorem has one of three
   forms (`ProofForms.lean`); in another form it is unverified.
   - A part:
     `Specifications.ImplementationContract <specification> <converted function> <input> <agreement>`.
     The agreement is `Specifications.Exactly <read>`, or
     `Specifications.Within <digits> <read>` for a value with decimals
     (the difference is at most one unit of the last digit).
   - A wrapper (the method `send` of `src/ask.rs` has the theorem
     `Proofs.ask.send_interface`):
     `Specifications.InterfaceContract <converted method> <converted outside function>`.
     Both are written as bare names. It holds when the method passes
     what it received after `self`, in the same order, and returns the
     result with `self` unchanged; the proof is then `fun _ _ => rfl`,
     with one `_` for `self` and one for each argument. A wrapper
     without this theorem is listed in the tree as accepted without
     proof.
   - A connection:
     `Specifications.PipelineContract <converted function> <behavior of the specification> <agreement>`.
     The proof file lists the functions Lean cannot see, and stands
     `Specifications.callOpaqueFunction` in for each of them on both
     sides: in an implementation of the converted trait, and in the
     operations of the specification. The theorem starts from any
     history and says the state after it (the history, and what the
     functions will return next) equals the specification's, so the
     theorem of a smaller connection applies inside the
     proof of the one that calls it; apply the theorem of each part and
     each smaller connection in the order the Rust calls them. Name the
     crates the trait's implementation calls in the `crates` of the
     implementation's declaration.

   In a file that imports Aeneas, `name` is a keyword: do not use it as
   a variable.
5. When the run fails, read the reason, fix the Rust or the proof and
   push. After a change to the Rust, take the converted Lean again (3).
   Repeat until the run succeeds.

The commit `declaredCommit` names (step 5 of `SKILL.md`) holds the
`Cargo.lock`, the converted Lean and the proofs of the run that
succeeded.
