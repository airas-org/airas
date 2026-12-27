from mcp.server.fastmcp import FastMCP

INSTRUCTIONS = """\
AIRAS tools for carrying out a research whose claims are verified \
mechanically (the Lean-first flow). When the AIRAS skills are installed, \
start from the `auto-research` skill: it gives the order of the steps, and \
sends a conversation that is not inside a research repository to \
`setup-repository` first.

Rules that hold through a whole research, in every step:

- The full run may be run again. Every full run stays in the repository's history, the failed and stopped ones too, \
and their number is passed to the verification. Never delete or hide a run.
- Change the declarations (`Declarations.lean`, `TargetClaims.lean`), the \
workflows, the hook settings and the pinned version of the verification \
mechanism (`verification/airas_version.txt`) only before a full run is \
dispatched. A change after it needs another full run.
- Never look at the contents of the data used for evaluation. Try things out \
on the synthetic data of the sanity run.
- Experiments, verification and the paper build run in the repository's \
workflows. A result produced on the local machine is not evidence.
- Do not bring the full run's `run-output` to the local machine. Only the \
verification's output and the paper's artifact are brought back.
- Never read or print the value of a key. Keys live in the repository's \
secrets.
- Report false results, values that could not be obtained and unverified \
nodes as they are. Do not change a declaration or a condition afterwards to \
make a false one true. An unverified node may be decomposed further and \
judged by another full run.
- When adding or changing a Lean proposition, show the formula to the user.
- The papers a research rests on come from this server's search tools. \
Other web searches are allowed; the agent log records them.
- Verification (`verify_experiment`, `verify_paper`) starts by itself after a \
successful experiment run or paper build. Do not start it. When it ends \
without its output (it failed or was stopped), re-run it with \
`rerun_verification`: that verifies the same run again and is not another \
full run.
"""

mcp = FastMCP("airas", instructions=INSTRUCTIONS)
