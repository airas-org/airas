---
name: declare-research
description: Write the target claims (`verification/lean/TargetClaims.lean`) and the declarations (`verification/lean/Declarations.lean`) of an AIRAS research in Lean, from the main claim. Use after the hypothesis is settled, and when a sanity run's verification shows a claim or a declaration must change (never after the full run).
---

# Declare the research

The verification judges the root `T0` of the target claims against the
record of the experiment run. Write the claims first, top down; the
experiment code then implements what they name.

1. **Copy the definitions of the reliability conditions** into
   `verification/lean/` (they are not committed; the verification
   copies its own):
   `uv run --quiet --no-project --python 3.12 --with-requirements verification/airas_version.txt python -m airas.verification copy_lean_files`.
   `MlReliabilityConditions.lean` defines the operations an ML research
   performs (`C_…`, such as `C_Trains`), each as a conjunction of
   reliability conditions.
2. **Write `TargetClaims.lean`** (`import Declarations`). `T0` is the
   main claim. Split it into `T`s until every branch ends in `c`s. A `c`
   (named `c1`, `c2`, …) applies one of those definitions to this
   research's arguments (`def c1 (record : Record) : Prop := C_… record …`);
   a `T` combines the `T`s and `c`s under it with `B_…` and `A_…`
   formulas. Do not write
   as a `T` what a single `C_…`, `B_…` or `A_…` can state: "x and y
   match" is `B_Matches x y`, so it goes directly into the formula of
   the `T` that needs it, not into a `T` of its own (not
   `def T5 … := B_Matches x y`). Every `c` and `T` takes only the
   record. A `T` that is not proved yet keeps its proposition, and its
   proof is left as `sorry`
   (`theorem T4.proof (record : Record) : T4 record := sorry`): the
   verification leaves it, and every node above it, unverified.
3. **Write `Declarations.lean`**: the values the research declares
   (`opaque` until decided), the specifications (in
   `namespace Specifications`; a specification's `behavior` is the
   logic, written in Lean, that gives the output from the configuration
   and the input), the implementations (`DeclaredImplementation`: the
   name and the file of the function or the method, its arguments that
   are the specification's input, the name of the specification it
   implements, and in `crates` the outside crates its proof may rely
   on, as few as possible; several implementations may point at one
   specification),
   the library parts the code uses
   (`axiom Library.<name>`), and `declaredCommit`, which
   `write-experiment-code` fills in.
   Define what a step computes (a metric, a mean) in a Lean file under
   `verification/lean/Specifications/`, import it in
   `Declarations.lean`, and call it by name from `behavior`.
   The code returns a value with decimals as the integer
   `value × 10^digits`. Define the digits once
   (`def metricDigits : ℕ := 18`), outside the namespace, and give them
   as the `configuration` of the specification; the `behavior` stays the
   formula itself. Write a threshold for such a value as
   `threshold * 10 ^ metricDigits`.
   A specification written for this research has `origin := ""`. One
   taken from another repository has the location it was taken from
   (`github:<owner>/<repository>@<commit>/<path>#L<first>-L<last>`).
   Declare that repository as literature, the same location as an entry
   of the kind `code`, and its use as `C_UsesEntry` with the purpose
   `specification` and the value `Specifications.<name>.origin`.
   Declare also the function that connects the steps, with a
   specification whose `behavior` composes the steps' definitions, and
   state it with `C_ConnectsSteps`. Every `T0` contains that `c`.
4. Follow `AGENTS.md` (宣言の書き方).
5. Show the user the Lean of `T0` and of every `c`, and commit and push
   these files.
6. The push starts the `build_declarations` workflow by itself. It builds
   the Lean and proves the tree without a record, so every node that
   rests on the record comes out unverified. Follow it with
   `get_workflow_runs`; when it fails, fix the Lean and push again.
   Do not build the Lean on the local machine: whether it compiles is
   checked by this workflow.

**Output**: `TargetClaims.lean`, `Declarations.lean` and `Specifications/`, committed, and built by `build_declarations`.
