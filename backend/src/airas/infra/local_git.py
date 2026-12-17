from __future__ import annotations

import re
import subprocess
from pathlib import Path


def _run(repo_root: Path, *args: str) -> subprocess.CompletedProcess[bytes] | None:
    try:
        return subprocess.run(
            ["git", "-C", str(repo_root), *args], capture_output=True, timeout=30
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def _text(repo_root: Path, *args: str) -> str | None:
    result = _run(repo_root, *args)
    if result is None or result.returncode != 0:
        return None
    return result.stdout.decode("utf-8", errors="replace").strip()


def _checked(repo_root: Path, *args: str) -> bytes:
    """失敗したら例外を出す。検証器は、読めなかったことを「無い」として先へ進んではいけない。"""
    return subprocess.run(
        ["git", "-C", str(repo_root), *args], check=True, capture_output=True
    ).stdout


def tree_hash(repo_root: Path, commit: str) -> str:
    return _checked(repo_root, "rev-parse", f"{commit}^{{tree}}").decode().strip()


def last_commit_touching(repo_root: Path, commit: str, repo_path: str) -> str:
    """commit から遡って、repo_path を最後に変えた commit。"""
    return (
        _checked(repo_root, "log", "-1", "--format=%H", commit, "--", repo_path)
        .decode()
        .strip()
    )


def fetch_branch(repo_root: Path, branch: str) -> None:
    """origin のブランチを origin/<branch> に取り込む。"""
    _checked(
        repo_root,
        "fetch",
        "--quiet",
        "origin",
        f"+refs/heads/{branch}:refs/remotes/origin/{branch}",
    )


def commit_subjects(repo_root: Path, reference: str) -> list[str]:
    """reference までの commit の件名。古い順。"""
    return (
        _checked(repo_root, "log", "--reverse", "--format=%s", reference)
        .decode()
        .splitlines()
    )


def archive(repo_root: Path, reference: str) -> bytes:
    """reference のファイル一式（tar）。"""
    return _checked(repo_root, "archive", reference)


def commit_is_ancestor(repo_root: Path, commit_hash: str) -> bool:
    # Ancestry, not mere existence: a commit on an unrelated local branch
    # "exists" but is not code this branch carries.
    result = _run(repo_root, "merge-base", "--is-ancestor", commit_hash, "HEAD")
    return result is not None and result.returncode == 0


def remote_origin_url(repo_root: Path) -> str | None:
    return _text(repo_root, "remote", "get-url", "origin")


def head_commit(repo_root: Path) -> str | None:
    return _text(repo_root, "rev-parse", "HEAD")


def is_tracked(repo_root: Path, path: Path) -> bool:
    return bool(_text(repo_root, "ls-files", "--", str(path)))


def current_branch(repo_root: Path) -> str | None:
    branch = _text(repo_root, "rev-parse", "--abbrev-ref", "HEAD")
    return None if branch in (None, "HEAD") else branch  # HEAD = detached


def root_commit(repo_root: Path) -> str | None:
    roots = (
        text.splitlines()
        if (text := _text(repo_root, "rev-list", "--max-parents=0", "HEAD"))
        else []
    )
    return (
        roots[0] if len(roots) == 1 else None
    )  # several roots: merged-in history, no single origin


def paths_changed_between(
    repo_root: Path, commit_a: str, commit_b: str, paths: tuple[str, ...]
) -> list[str] | None:
    text = _text(repo_root, "diff", "--name-only", commit_a, commit_b, "--", *paths)
    return text.splitlines() if text is not None else None


def path_exists_at_commit(repo_root: Path, commit: str, repo_path: str) -> bool:
    result = _run(repo_root, "cat-file", "-e", f"{commit}:{repo_path}")
    return result is not None and result.returncode == 0


def differs_from_commit(repo_root: Path, commit: str, repo_path: str) -> bool:
    """The working tree's tracked files under `repo_path` against `commit`."""
    result = _run(repo_root, "diff", "--quiet", commit, "--", repo_path)
    return result is None or result.returncode != 0


def is_shallow(repo_root: Path) -> bool:
    return _text(repo_root, "rev-parse", "--is-shallow-repository") == "true"


def file_bytes_at_commit(
    repo_root: Path, commit_hash: str, repo_path: str
) -> bytes | None:
    result = _run(repo_root, "show", f"{commit_hash}:{repo_path}")
    if result is None or result.returncode != 0:
        return None

    return bytes(result.stdout)


def files_at_commit(
    repo_root: Path, commit_hash: str, repo_paths: list[str]
) -> list[str] | None:
    text = _text(
        repo_root, "ls-tree", "-r", "--name-only", commit_hash, "--", *repo_paths
    )
    return None if text is None else [line for line in text.splitlines() if line]


def commits_touching(repo_root: Path, repo_path: str) -> list[str] | None:
    log = _text(repo_root, "log", "--format=%H", "--", repo_path)
    if log is None:
        return None

    return [line for line in log.splitlines() if line]


def commits_with_parents(
    repo_root: Path, repo_path: str
) -> list[tuple[str, list[str]]] | None:
    # --full-history: the default path walk follows one parent of a merge that
    # is treesame to it and never lists the other, so a version reached only
    # through that parent drops out (git merge -s ours). Keep every merge with
    # all its parents; the caller compares along those edges.
    log = _text(repo_root, "log", "--full-history", "--format=%H %P", "--", repo_path)
    if log is None:
        return None

    edges = []
    for line in log.splitlines():
        if line:
            commit, *parents = line.split()
            edges.append((commit, parents))
    return edges


def commit_paths(repo_root: Path, paths: list[str], message: str) -> str:
    """Commit exactly `paths` (anything else staged is left alone). Unchanged
    paths answer the current HEAD — already committed is what callers care
    about."""
    status = _run(repo_root, "status", "--porcelain", "--", *paths)
    if status is None or status.returncode != 0:
        raise RuntimeError(f"git status failed under {repo_root}: is it a clone?")
    if not status.stdout.strip():
        return _text(repo_root, "rev-parse", "HEAD") or ""
    add = _run(repo_root, "add", "--", *paths)
    commit = (
        _run(repo_root, "commit", "-m", message, "--", *paths)
        if add and add.returncode == 0
        else None
    )
    if commit is None or commit.returncode != 0:
        raise RuntimeError(
            "files were written but git commit failed — the record must live "
            "in a git clone with a commit identity configured"
        )
    return _text(repo_root, "rev-parse", "HEAD") or ""


def restore_paths(repo_root: Path, paths: list[str]) -> None:
    """Put `paths` back to what HEAD holds: tracked files are checked out,
    untracked ones (and untracked files under a directory) are removed."""
    tracked = _text(repo_root, "ls-files", "--", *paths)
    if tracked:
        _run(repo_root, "checkout", "--", *tracked.split("\n"))
    _run(repo_root, "clean", "-fdq", "--", *paths)
    # git clean leaves the directories it emptied
    for path in paths:
        parent = (repo_root / path).parent
        while parent != repo_root and parent.is_dir() and not any(parent.iterdir()):
            parent.rmdir()
            parent = parent.parent


def normalize_git_url(url: str) -> str:
    url = url.strip().removesuffix(".git")
    match = re.match(r"git@([^:]+):(.+)$", url) or re.match(
        r"ssh://(?:[^@/]+@)?([^/:]+)(?::\d+)?/(.+)$", url
    )
    if match:
        url = f"https://{match.group(1)}/{match.group(2)}"
    return url.lower().rstrip("/")
