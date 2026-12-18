import argparse
import asyncio
import json
import os
import re
import sys
from pathlib import Path
from typing import get_args

from airas.core.types.latex import LATEX_TEMPLATE_NAME
from airas.core.types.research_trace import DerivedFromRepository
from airas.research.agent_session.agent_state import (
    load_agent_state,
    neutral_messages,
    pointer_from_hook,
    read_pointer,
    render_handoff,
    restore_claude_session,
    write_pointer,
)
from airas.research.agent_session.codex_hooks import install_codex_hooks
from airas.research.agent_session.loop import loop
from airas.research.agent_session.research_trace import (
    capture,
    is_experiment_repository,
    record_access,
    record_step,
    write_derived_from,
)
from airas.research.usecases.publication.build_paper import build_paper
from airas.research.usecases.publication.detect_templates import (
    detect_templates,
    paper_directories,
)

# "AIRAS" on a phone keypad (per ITU-T E.161); a high port to avoid the
# crowded 8000 range.


def _run_mcp() -> None:
    from airas.research.mcp.server import main as mcp_main

    mcp_main()


def _paper_templates(args: argparse.Namespace) -> list[str]:
    # A main.tex under a template this version cannot handle must never be
    # ignored — not as "no paper", and not because a known template sits
    # beside it: the gate would wave through a paper it never read. Only a
    # repository with no main.tex at all has nothing to do yet.
    known = detect_templates(args.local_path)
    unknown = [d for d in paper_directories(args.local_path) if d not in known]
    if unknown:
        print(f"Unsupported LaTeX template: {', '.join(unknown)}", file=sys.stderr)
        sys.exit(1)
    return args.template or known


def _run_publish_paper(args: argparse.Namespace) -> None:
    templates = _paper_templates(args)
    if not templates:
        print("No paper to build: nothing under .research/latex/ has a main.tex")
        sys.exit(0)

    out = Path(args.output_dir).expanduser().resolve()
    reports = [
        build_paper(args.local_path, template, str(out / f"{template}.pdf"))
        for template in templates
    ]
    print(json.dumps([r.model_dump() for r in reports], indent=2, ensure_ascii=False))
    sys.exit(0 if all(r.ok for r in reports) else 1)


def _parse_identifier_list(value: str) -> list[str]:
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as e:
        raise argparse.ArgumentTypeError("Expected a JSON array of identifiers") from e

    if not isinstance(parsed, list) or any(not isinstance(v, str) for v in parsed):
        raise argparse.ArgumentTypeError("Expected a JSON array of identifiers")

    return parsed


def _run_fetch_literature(args: argparse.Namespace) -> None:
    # 関数内で import: どちらも読み込み時に HTTP セッションや PDF 処理系を用意するので、
    # ツール呼び出しのたびに起動する hook など他のサブコマンドを重くしない
    from airas.research.mcp.context import (
        _arxiv_client,
        _openalex_client,
        _records_index,
        _search_index,
        _semantic_scholar_client,
    )
    from airas.research.usecases.literature.fetch_literature import fetch_literature
    from airas.research.usecases.literature.search_papers import parse_sources

    asyncio.run(
        fetch_literature(
            args.query,
            Path(args.output_dir),
            sources=parse_sources(args.sources),
            max_results_per_source=args.max_results_per_source,
            year=args.year,
            openalex_semantic=args.openalex_semantic,
            openalex_client=_openalex_client(),
            semantic_scholar_client=_semantic_scholar_client(),
            arxiv_client=_arxiv_client(),
            airas_db_index=_search_index,
            airas_records_index=_records_index,
            arxiv_ids=args.arxiv_ids,
            dois=args.dois,
        )
    )


def _run_import_literature_from_artifact(args: argparse.Namespace) -> None:
    from airas.research.usecases.literature.import_literature_from_artifact import (
        import_literature_from_artifact,
    )

    imported = import_literature_from_artifact(
        args.local_path, Path(args.artifact_dir), args.workflow_run_id
    )
    print(json.dumps(imported, indent=2, ensure_ascii=False))


def _run_hook(args: argparse.Namespace) -> None:
    if args.hook_command == "install":
        print(install_codex_hooks())
        return

    payload = json.load(sys.stdin)
    payload.setdefault("plugin_root", os.environ.get("CLAUDE_PLUGIN_ROOT"))
    fresh = pointer_from_hook(args.harness, payload)
    if args.hook_command == "session-start":
        write_pointer(fresh)
        return
    if not is_experiment_repository(fresh.cwd):
        return
    # The pointer from session-start carries model and plugin root; later
    # events fall back to what they carry themselves.
    pointer = read_pointer(fresh.cwd) or fresh
    tool_input = payload.get("tool_input") or {}
    if args.hook_command == "step":
        if step := tool_input.get("skill"):
            record_step(fresh.cwd, pointer, step)
    elif args.hook_command == "access":
        # Read carries the path; a Bash command is scanned for paths under
        # the sources directory.
        paths = [tool_input["file_path"]] if tool_input.get("file_path") else []
        paths += re.findall(
            r"\.research/sources/[^\s'\"]+", tool_input.get("command") or ""
        )
        record_access(fresh.cwd, pointer, paths)
    else:
        capture(fresh.cwd, pointer)


def _run_session(args: argparse.Namespace) -> None:
    state, state_path = load_agent_state(args.local_path, args.session_id)
    if args.session_command == "export":
        messages = neutral_messages(args.local_path, state)
        print(json.dumps(messages, indent=2, ensure_ascii=False))
        return

    if args.derived_from:
        repository, _, commit = args.derived_from.rpartition("@")
        if not commit:
            raise SystemExit("--derived-from must be [REPOSITORY@]COMMIT")
        write_derived_from(
            args.local_path,
            DerivedFromRepository(
                repository=repository or None,
                commit=commit,
                session_id=state.session.session_id,
            ),
        )
    if args.to == "claude":
        session_id, project = restore_claude_session(args.local_path, state)
        print(
            f"restored {state_path.name} into {project}\n"
            f"cd {Path(args.local_path).resolve()} && claude --resume {session_id}",
        )
    else:
        handoff = Path(args.local_path) / ".research" / "sessions" / "handoff.md"
        handoff.write_text(
            render_handoff(state, neutral_messages(args.local_path, state))
        )
        print(f"wrote {handoff}\nstart the harness in the clone and give it this file")


def _run_loop(args: argparse.Namespace) -> None:
    loop(
        args.resume_repo,
        args.workdir,
        owner=args.owner,
        plugin_dir=args.plugin_dir,
        policy_file=args.policy,
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="airas",
        description="AIRAS: automated AI research toolkit",
    )
    subparsers = parser.add_subparsers(dest="command")

    hook = subparsers.add_parser(
        "hook", help="Harness hook entry points (Claude Code / Codex hooks.json)"
    )
    hook_commands = hook.add_subparsers(dest="hook_command", required=True)
    for name, help_text in (
        ("session-start", "SessionStart: record where the live session is"),
        ("step", "PostToolUse(Skill): record the step the agent entered"),
        ("access", "PostToolUse(Read|Bash): record registered source files read"),
        ("capture", "Stop: capture the agent state and commit a fork point"),
    ):
        sub = hook_commands.add_parser(name, help=f"{help_text} (hook JSON on stdin)")
        sub.add_argument("--harness", choices=["claude", "codex"], required=True)
    hook_commands.add_parser(
        "install", help="Write ~/.codex/hooks.json and enable Codex hooks"
    )

    session = subparsers.add_parser(
        "session", help="Export or restore the agent state stored at a fork point"
    )
    session_commands = session.add_subparsers(dest="session_command", required=True)
    for name, help_text in (
        ("export", "Print the session as harness-neutral messages (JSON)"),
        ("import", "Rebuild a resumable session from the clone's agent state"),
    ):
        sub = session_commands.add_parser(name, help=help_text)
        sub.add_argument("--local-path", default=".", help="Clone of the fork point")
        sub.add_argument(
            "--session-id", help="Which stored session (default: the latest)"
        )
        if name == "import":
            sub.add_argument(
                "--to",
                choices=["claude", "prompt"],
                default="claude",
                help="claude: resumable Claude Code session; prompt: handoff.md",
            )
            sub.add_argument(
                "--derived-from",
                metavar="[REPOSITORY@]COMMIT",
                help="Record this clone as forked from that fork point",
            )

    loop_cmd = subparsers.add_parser(
        "loop",
        help=(
            "Run one unattended research session: resume the given experiment "
            "repository, or start a new research when none is given"
        ),
    )
    loop_cmd.add_argument(
        "--resume-repo", default="", help="Experiment repository URL to continue"
    )
    loop_cmd.add_argument("--workdir", default=".", help="Where the clone lives")
    loop_cmd.add_argument(
        "--owner", default="auto-res2", help="Owner for new experiment repositories"
    )
    loop_cmd.add_argument("--plugin-dir", help="airas plugin directory for Claude Code")
    loop_cmd.add_argument(
        "--policy",
        default=".github/airas-loop-policy.md",
        help="Operational choices handed to the agent every session",
    )

    subparsers.add_parser("mcp", help="Run the MCP server on stdio (default)")

    fetch = subparsers.add_parser(
        "fetch-literature",
        help=(
            "Search papers or look up identifiers and fetch text and registry metadata "
            "into <output-dir>/<k>/ — what fetch_literature.yml uploads as its artifact"
        ),
    )
    fetch.add_argument("--query", help="Search query (exclusive with identifiers)")
    fetch.add_argument(
        "--arxiv-ids",
        type=_parse_identifier_list,
        help='JSON array of raw arXiv IDs, e.g. ["1706.03762v7"]',
    )
    fetch.add_argument(
        "--dois",
        type=_parse_identifier_list,
        help='JSON array of raw DOIs, e.g. ["10.18653/v1/N18-3011"]',
    )
    fetch.add_argument(
        "--output-dir", required=True, help="Directory to write the results into"
    )
    fetch.add_argument(
        "--sources",
        default="all",
        help='Comma-separated search sources, or "all" (default)',
    )
    fetch.add_argument(
        "--max-results-per-source", type=int, default=5, help="Default: 5"
    )
    fetch.add_argument("--year", help='Publication year, "2024" or "2020-2024"')
    fetch.add_argument(
        "--openalex-semantic",
        action="store_true",
        help="Embedding search on openalex (requires OPENALEX_API_KEY)",
    )

    import_literature = subparsers.add_parser(
        "import-literature-from-artifact",
        help=(
            "Copy what fetch-literature wrote into new .research/sources/<id>/ "
            "directories and record the run in .research/sources/.provenance.json"
        ),
    )
    import_literature.add_argument(
        "--artifact-dir", required=True, help="The directory fetch-literature wrote"
    )
    import_literature.add_argument(
        "--workflow-run-id",
        required=True,
        help="The fetch_literature.yml run whose artifact that directory is",
    )
    import_literature.add_argument(
        "--local-path",
        default=".",
        help="Experiment repository checkout to import into (default: .)",
    )

    publish = subparsers.add_parser(
        "publish-paper",
        help=(
            "Build the paper's PDF for publishing — the paper gate "
            "(verify-paper) already verified its values"
        ),
    )
    publish.add_argument(
        "--local-path",
        default=".",
        help="Experiment repository checkout to build (default: .)",
    )
    publish.add_argument(
        "--template",
        action="append",
        choices=get_args(LATEX_TEMPLATE_NAME),
        help=(
            "LaTeX template to build (repeatable); default: every known "
            "template under .research/latex/ that has a main.tex"
        ),
    )
    publish.add_argument(
        "--output-dir",
        default="paper-artifact",
        help="Where the built PDFs go",
    )

    args = parser.parse_args()

    if args.command == "hook":
        _run_hook(args)
    elif args.command == "session":
        _run_session(args)
    elif args.command == "publish-paper":
        _run_publish_paper(args)
    elif args.command == "fetch-literature":
        _run_fetch_literature(args)
    elif args.command == "import-literature-from-artifact":
        _run_import_literature_from_artifact(args)
    elif args.command == "loop":
        _run_loop(args)
    else:
        # No subcommand (or `mcp`): stdio MCP server, the historical default.
        _run_mcp()


if __name__ == "__main__":
    main()
