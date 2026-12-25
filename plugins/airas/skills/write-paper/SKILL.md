---
name: write-paper
description: Write the paper of an AIRAS research (`paper/main.tex`, JSAI format) and its paper claims (`verification/lean/PaperClaims.lean`) from the judged target claims, build the paper, and commit the paper verification's output. Use after the full run's verification output is committed.
---

# Write the paper

1. **Start from the template**: copy `paper/templates/jsai/main.tex`
   and `paper/templates/jsai/jsaiac.sty` into `paper/`.
2. **Write the paper** by `AGENTS.md` (論文の書き方). Every sentence
   points to one node of the judged tree, and every value is embedded
   (`\decl{key}` from `verification/declared.json`, `\val{key}` from
   `verification/values.json`; `\val[metricDigits]{key}` shows as a
   decimal a value held as the integer `value × 10^metricDigits`).
3. **Write `verification/lean/PaperClaims.lean`** (`import Declarations`):
   the commit that committed `verification/judgement.json`
   (`JudgedTargetClaims`), the paper (`DeclaredPaper` with
   `paper/main.tex` and the main claim `T0`), a `c` applying
   `C_WritesPaper` to them, and the root `TP`, the conjunction of the `c`s.
   Show the user its Lean.
4. **Build**: commit and push, then `dispatch_paper_build`. When the
   build succeeds, `verify_paper` starts by itself on it.
5. `download_workflow_artifacts` on the build run: `paper/review.pdf`
   numbers every sentence and shows in red those whose node cannot be
   found. Fix and build again until none is red.
6. When `verify_paper (build_paper)` finishes, `download_workflow_artifacts`
   on it and commit the files as they came. Report the verdict of `TP`
   and every failing check as it is, and give the user the absolute path
   of `paper/main.pdf`.

**Output**: the paper and its claims committed, the paper verification's
output committed as it came, and the PDF handed to the user.
