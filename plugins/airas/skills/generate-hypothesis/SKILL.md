---
name: generate-hypothesis
description: Settle the one main claim an AIRAS research tests, from the literature found by search-papers, and agree it with the user before anything is declared. Use after the literature search, or when the user wants to change what the research claims.
---

# Generate the hypothesis

The research verifies one main claim, the root `T0` of its target
claims. This step settles it in words; `declare-research` writes it in
Lean.

1. **Draft the main claim**: one sentence whose truth one experiment
   decides. Use only words the experiment's record can settle (a value,
   a comparison, a count); pin words such as "better" or "robust" to a
   metric and a threshold, or leave them out.
2. **Say what decides it**, in a few lines: the data, the method and
   what it is compared with, the metric and the threshold, the number of
   runs, what would make the claim false, and the papers it builds on.
3. **Show it to the user and wait.** Change it until they agree. Go back
   to `search-papers` when the literature does not support or settle it.

**Output**: the main claim and its experiment, agreed with the user (no
file).
