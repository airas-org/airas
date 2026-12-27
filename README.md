<!-- Title Image Placeholder -->
# AIRAS - an open-source project for research automation

![Airas Logo](https://i.imgur.com/BNFAt17.png)

<p align="center">
  <a href="https://pypi.org/project/airas/">
    <img src="https://img.shields.io/pypi/v/airas" alt="PyPI" />
  </a>
  <a href="https://github.com/airas-org/airas/blob/main/LICENSE">
    <img src="https://img.shields.io/badge/License-MIT-green.svg" alt="MIT License" />
  </a>
  <a href="https://discord.gg/ktumZQP3Tp">
    <img src="https://img.shields.io/badge/Discord-Join%20Us-7289da?logo=discord&logoColor=white" alt="Discord" />
  </a>
</p>

AIRAS is open-source software for automated research. It gives a coding agent (Claude Code, Cursor, or any MCP client) what it needs to take a research topic through literature, hypothesis, experiment, and paper, and it verifies the research mechanically: the claims are written in Lean before the one full run, the run is observed and judged in the research repository's workflows, and the paper may state only what was judged, with every value embedded from the judgement.

AIRAS ships as one PyPI package (`airas`) that provides:

- an **MCP server** with the tools the flow needs (paper search, the research repository, its workflow runs and their outputs),
- a **Claude Code plugin** that bundles the server with the `auto-research` workflow skills,
- the **verification mechanism** (`python -m airas.verification`), which the research repository's workflows run: it executes and observes the experiment, assembles the record, and judges the claims in Lean.

Currently, it focuses on the automation of machine learning research.

## Quick Start

No clone, no Docker. Only [uv](https://docs.astral.sh/uv/) is required; `uvx` fetches the package on first run.

### 1. Install

AIRAS is meant to be driven from **Claude Code** through its plugin, which installs the MCP server together with the `auto-research` workflow skills:

```
/plugin marketplace add airas-org/airas
/plugin install airas@airas
```

To try the development version, add `airas-org/airas#develop` as the marketplace instead.

The MCP server can also be used on its own, without the skills. In Claude Code:

```bash
claude mcp add airas -- uvx airas
```

In any other MCP client, add it to the client's MCP configuration (e.g. `.mcp.json`):

```json
{
  "mcpServers": {
    "airas": {
      "command": "uvx",
      "args": ["airas"]
    }
  }
}
```

**Upgrading.** `uvx` keeps the version it fetched the first time, so an existing install does not move to a new release on its own. Run `uv cache clean airas` (or `uvx airas@latest`) once to pick up the latest version.

### 2. Configure credentials

Credentials live in `~/.airas/credentials.json` and are re-read on every tool call, so you can create or edit the file at any time:

```bash
mkdir -p ~/.airas
cat > ~/.airas/credentials.json <<'EOF'
{
  "GH_PERSONAL_ACCESS_TOKEN": "ghp_...",
  "RIKYU_API_KEY": "..."
}
EOF
chmod 600 ~/.airas/credentials.json
```

| Key | Purpose |
| --- | --- |
| `GH_PERSONAL_ACCESS_TOKEN` | Required. Creates the research repository and starts and reads its workflow runs (`repo` + `workflow` scopes, admin on the repository). It stays on your machine: the repository's workflows use their own token. |
| `RIKYU_API_KEY` or `VERCEL_AI_GATEWAY_API_KEY` | The key of the LLM that judges in the verification: `rikyu/kimi-k3.1-pro` by default, or the model set in the repository variable `LLM_JUDGE_MODEL`. |
| Keys of the LLMs the experiment calls, and `RIKYU_HOST`, `RIKYU_USER`, `RIKYU_SSH_KEY`, `RIKYU_KNOWN_HOSTS` when the experiment runs on RIKYU | Read by the repository's workflows. |

`set_github_actions_secrets` copies every key in the file except `GH_PERSONAL_ACCESS_TOKEN` into the research repository's Actions secrets.

### 3. Start a research

In Claude Code, run:

```
/airas:setup-repository
```

It creates the research repository, clones it, and tells you to open the clone as a new conversation. The agent log is recorded from the first tool call of that conversation. There, give the topic:

```
/airas:auto-research <what to research>
```

## The auto-research flow

`auto-research` owns only the order of the steps. Each step is its own skill, so you can also ask for a single step in plain words.

| Step | Skill | What it leaves |
| --- | --- | --- |
| 0 | `setup-repository` | A research repository created from [airas-template](https://github.com/airas-org/airas-template), its secrets set, and a clone to open as the research conversation. |
| 1 | `search-papers` | The papers the research uses, found through the AIRAS search tools and listed under `literature` in `verification/execution.json`. |
| 2 | `generate-hypothesis` | One main claim and the experiment that decides it, agreed with you. |
| 3 | `declare-research` | The target claims (`verification/lean/TargetClaims.lean`) and the declarations (`verification/lean/Declarations.lean`) in Lean, agreed with you and built by the repository's `build_declarations` workflow. |
| 4 | `write-experiment-code` | The experiment code (`src/`), its run settings (`verification/execution.json`), and the declarations naming that commit. |
| 5 | `run-experiments` | Sanity runs until their verification passes, your go-ahead, the full run, and its verification's output committed as it came; while nodes are left unverified, their decomposition and another full run. |
| 6 | `write-paper` | The paper (`paper/main.tex`) and its claims (`verification/lean/PaperClaims.lean`), built and verified, and the PDF. |

### What the flow guarantees

- **Claims before the run.** The target claims are written in Lean on top of a dictionary of reliability conditions for ML research, and the declarations name the commit of the experiment code. A change to either after a full run needs another full run.
- **Full runs are counted.** The full run may be dispatched again, for example after an unverified node has been decomposed. Every full run stays in the repository's history, the failed ones too, and their number is passed to the verification.
- **The verification runs in the repository's workflows.** It starts by itself after each successful experiment run and paper build, reads the run's artifact, and judges every claim as true, false, or unverified. A claim is unverified when nothing gave it a truth value: it is not decomposed yet, its formula cannot be computed, or it rests on `sorry`, on an axiom other than the fixed ones, or on code swapped in at run time. A false or unverified claim is reported as it is.
- **The agent log is recorded.** A hook in the research repository pushes every tool call of the research conversation to its `agent-log` branch, and the verification checks it (for example, that the agent never saw the evaluation data, and that the papers came from the search tools or from you).
- **The paper states only what was judged.** Every sentence points to a node of the judged claims, a false node is stated in the negative, and every value is embedded from the declarations or the judgement, never typed.
- **Artifacts are kept.** Every run's artifacts are copied to the repository's `artifacts` branch.

### Execution platforms

The research repository's workflows choose where they run from repository variables. The experiment runs on a GitHub Actions runner (`EXPERIMENT_MACHINE=runner`, the default; the runner label in `EXPERIMENT_RUNNER`, a GitHub-hosted runner by default) or on RIKYU through Slurm over SSH (`EXPERIMENT_MACHINE=rikyu`, the runner in `RIKYU_RUNNER`). The verification and the paper build run on `RUNNER` (a GitHub-hosted runner by default). `examples/execution/` in the template shows the run settings, including an inference server for an experiment that calls a local LLM.

## Companion repositories

| Repository | Role |
| --- | --- |
| [airas-template](https://github.com/airas-org/airas-template) | The template every research repository is created from. It ships the workflows that run the experiment, the verification, and the paper build, and the hook that records the agent log. |
| [airas-papers-db](https://github.com/airas-org/airas-papers-db) | A curated database of papers from top conferences that the agent can search through `search_papers`, alongside OpenAlex, Semantic Scholar, and arXiv. |

## MCP tools

| Step | Tools |
| --- | --- |
| `setup-repository` | `prepare_repository`, `set_github_actions_secrets` |
| `search-papers` | `search_papers` |
| `write-experiment-code` | `get_workflow_runs`, `get_experiment_run_status`, `download_workflow_artifacts` |
| `run-experiments` | `dispatch_experiment`, `get_workflow_runs`, `get_experiment_run_status`, `download_workflow_artifacts`, `cancel_experiment`, `rerun_verification` |
| `write-paper` | `dispatch_paper_build`, `get_workflow_runs`, `get_experiment_run_status`, `download_workflow_artifacts` |

The server also offers `retrieve_models`, `retrieve_datasets`, `search_huggingface_hub`, `get_library_docs`, `render_diagram`, and `get_available_llms`.

## CLI

```bash
uvx airas    # MCP server on stdio (default)
```

The research repository's workflows run the verification mechanism as `python -m airas.verification <observe_experiment|verify_experiment|build_paper|verify_paper>`, with the airas version pinned in `verification/airas_version.txt`.

## Development

```bash
cd backend
uv sync
uv run airas
```

Lint and type checks are wired through `pre-commit` (`pre-commit install` once per clone). See [CONTRIBUTING.md](.github/CONTRIBUTING.md).

## Roadmap

AIRAS is developed in stages. Reliability comes first: an automated research pipeline is only worth scaling once its outputs can be trusted and reproduced.

**1. Reliability (in progress).** The record now guarantees that every number in the paper traces back to a declared run and its outputs, that each claim's verdict is derived from the criterion it declared before running, and CI enforces it. That covers the paper but not everything upstream of it: experiment code that games a benchmark, leaks test data, or deviates from the design still passes the gate. Closing that gap, from the experiment code and evaluation inputs back to the design, is the current focus.

- [x] Preregistration: claims, criteria, and predicted results frozen in git before any experiment runs
- [x] Append-only research record with numbers realized from run outputs and verified in CI
- [ ] Integrity of the experiment code and evaluation itself (benchmark hacking, data leakage, design deviation)

**2. Reproducibility.** When an agent drives the research, the agent's trajectory is part of the method. Keeping it, and being able to replay the workflow from it, is a necessary condition for a reproducible result.

- [ ] Persist the agent trajectory alongside the repository state
- [ ] Replay a research workflow from its recorded trajectory

**3. Research quality.** Once reliability and reproducibility are in place, raise the quality of the research itself: better hypotheses, stronger experimental designs, and more rigorous analysis.

**In parallel: other fields.** Machine learning is the first target because experiments are code. Alongside the stages above we are collaborating with other domains, such as life sciences, robotics, and materials science, to extend the same integrity model to their workflows.

## Contact

We aim to build an operating system for automated research that enables humanity to discover scientific breakthroughs it has not yet reached.

If you are interested in this topic, please feel free to contact us at <a href="mailto:ulti4929@gmail.com">ulti4929@gmail.com</a>.

## About AutoRes

This OSS is developed as part of the [AutoRes](https://www.autores.one/english) project.

## License

This project is licensed under the MIT License.
See the [LICENSE](./LICENSE) file for details.

## Contributions

By contributing to this project, you agree that your contributions are subject to the Contributor License Agreement (CLA) and may be used, modified, redistributed, and relicensed by the project owner, including for commercial, enterprise, and SaaS offerings.

See [CLA.md](.github/CLA.md) for details.

## Related projects

- [AI-Research-SKILLs](https://github.com/Orchestra-Research/AI-Research-SKILLs) (Orchestra Research, MIT) — a library of library-specific ML engineering skills. AIRAS's experiment template installs it on code-generation runners so agents get framework-level guidance (fine-tuning, distributed training, inference); AIRAS's `get_library_docs` MCP tool complements it by pointing agents at each library's living documentation (`llms.txt` endpoints).

## Citation

If you use AIRAS in your research, please cite as follows:

```
@software{airas2025,
  author = {Toma Tanaka, Takumi Matsuzawa, Yuki Yoshino, Ilya Horiguchi, Shiro Takagi, Ryutaro Yamauchi, Wataru Kumagai},
  title = {AIRAS},
  year = {2025},
  publisher = {GitHub},
  url = {https://github.com/airas-org/airas}
}
```
