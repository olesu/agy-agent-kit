#!/usr/bin/env python3
"""Scoped git inspection and Conventional Commit helper with guardrails."""

from __future__ import annotations

import argparse
from fnmatch import fnmatch
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True

_SCRIPT_DIR = Path(__file__).resolve().parent
for _parent in _SCRIPT_DIR.parents:
    _lib_dir = _parent / "lib"
    if (_lib_dir / "agent_kit_common.py").is_file():
        if str(_lib_dir) not in sys.path:
            sys.path.insert(0, str(_lib_dir))
        break

from agent_kit_common import (  # noqa: E402
    GitRunner,
    load_repo_config,
    resolve_git_binary,
    run_git,
)


CONVENTIONAL_COMMIT_RE = re.compile(
    r"^(feat|fix|refactor|test|chore|docs|style|perf|build|ci)"
    r"(\([a-z0-9][a-z0-9._/-]*\))?!?: .+"
)

BLOCKED_PATH_TOKENS = {".", "./", "-A", "--all"}
BLOCKED_PATH_PARTS = {"__pycache__", ".DS_Store"}
BLOCKED_SUFFIXES = (".pyc", ".pyo")


def validate_commit_message(subject: str) -> str | None:
    """Validate Conventional Commit single-line subject format and length."""
    stripped = subject.strip()
    if not stripped:
        return "Commit subject cannot be empty."
    if "\n" in stripped or "\r" in stripped:
        return "Commit subject must be a single line (use --body for details)."
    if len(stripped) > 100:
        return f"Commit subject exceeds 100 characters ({len(stripped)})."
    if not CONVENTIONAL_COMMIT_RE.match(stripped):
        return (
            "Commit subject must follow Conventional Commits, e.g. "
            "'feat(scope): summary' or 'chore: summary'."
        )
    return None


def _normalize_blocked_globs(
    repo_root: Path, extra_globs: list[str] | None = None
) -> list[str]:
    globs: list[str] = []
    config = load_repo_config(repo_root)
    raw_globs = config.get("blocked_commit_globs", [])
    if isinstance(raw_globs, list):
        for item in raw_globs:
            if isinstance(item, str) and item.strip():
                globs.append(item.strip())
    if extra_globs:
        for item in extra_globs:
            if item.strip():
                globs.append(item.strip())
    return globs


def validate_paths(
    paths: list[str], *, blocked_globs: list[str] | None = None
) -> list[str]:
    """Validate explicit paths against wildcard tokens, cache artifacts, and blocked globs."""
    errors: list[str] = []
    if not paths:
        return ["At least one explicit file path must be provided after '--'."]

    globs = blocked_globs or []
    for raw in paths:
        if raw in BLOCKED_PATH_TOKENS or raw.startswith("-"):
            errors.append(
                f"Disallowed path argument '{raw}': pass explicit file paths."
            )
            continue
        p = Path(raw)
        if any(part in BLOCKED_PATH_PARTS for part in p.parts):
            errors.append(f"Blocked cache/system artifact path: '{raw}'")
        if p.suffix in BLOCKED_SUFFIXES:
            errors.append(f"Blocked Python bytecode file: '{raw}'")
        normalized = p.as_posix()
        for pattern in globs:
            if fnmatch(p.name, pattern) or fnmatch(normalized, pattern):
                errors.append(
                    f"Blocked path '{raw}' matching blocked_commit_globs pattern '{pattern}'."
                )
                break

    return errors


def inspect_repo(
    repo_root: Path, git_runner: GitRunner = run_git
) -> tuple[list[str], list[str]]:
    """Collect git status, diff stats, and recent commit log for repo_root."""
    errors: list[str] = []
    lines: list[str] = ["=== GIT INSPECT ==="]

    queries: list[tuple[str, list[str], str]] = [
        ("git status -s:", ["status", "-s"], "(clean)"),
        ("git diff --stat:", ["diff", "--stat"], "(none)"),
        ("git diff --cached --stat:", ["diff", "--cached", "--stat"], "(none)"),
        ("git log -n 5 --oneline:", ["log", "-n", "5", "--oneline"], "(no commits)"),
    ]

    for label, args, empty_text in queries:
        code, out, err = git_runner(args, repo_root)
        lines.append(f"\n{label}")
        if code != 0:
            errors.append(f"git {' '.join(args)} failed ({code}): {err}")
        else:
            lines.append(out if out else empty_text)

    return lines, errors


def commit_files(
    repo_root: Path,
    subject: str,
    paths: list[str],
    *,
    body: str | None = None,
    dry_run: bool = False,
    blocked_globs: list[str] | None = None,
    git_runner: GitRunner = run_git,
) -> tuple[list[str], list[str]]:
    """Validate message and paths, then stage explicit paths and commit."""
    errors: list[str] = []

    msg_error = validate_commit_message(subject)
    if msg_error:
        errors.append(msg_error)

    effective_globs = (
        blocked_globs
        if blocked_globs is not None
        else _normalize_blocked_globs(repo_root)
    )
    errors.extend(validate_paths(paths, blocked_globs=effective_globs))
    if errors:
        return [], errors

    clean_subject = subject.strip()
    commit_args = ["commit", "-m", clean_subject]
    if body and body.strip():
        commit_args.extend(["-m", body.strip()])

    if dry_run:
        lines = [
            "=== DRY RUN ===",
            f"Would run: git add -- {' '.join(paths)}",
            f"Would run: git {' '.join(commit_args)}",
        ]
        return lines, []

    code, _, err = git_runner(["add", "--", *paths], repo_root)
    if code != 0:
        return [], [f"git add failed ({code}): {err}"]

    code, staged_out, err = git_runner(["diff", "--cached", "--name-only"], repo_root)
    if code != 0:
        return [], [f"git diff --cached failed ({code}): {err}"]
    if not staged_out.strip():
        return [], ["Nothing staged to commit after git add."]

    code, commit_out, err = git_runner(commit_args, repo_root)
    if code != 0:
        detail = err or commit_out
        return [], [f"git commit failed ({code}): {detail}"]

    lines = ["=== GIT COMMIT ==="]
    if commit_out:
        lines.append(commit_out)

    status_code, status_out, status_err = git_runner(["status", "-s"], repo_root)
    lines.append("\ngit status -s:")
    if status_code != 0:
        errors.append(f"git status -s failed ({status_code}): {status_err}")
    else:
        lines.append(status_out if status_out else "(clean)")

    log_code, log_out, log_err = git_runner(["log", "-1", "--stat"], repo_root)
    lines.append("\ngit log -1 --stat:")
    if log_code != 0:
        errors.append(f"git log -1 --stat failed ({log_code}): {log_err}")
    elif log_out:
        lines.append(log_out)

    return lines, errors


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Inspect repository state or create a scoped Conventional Commit."
    )
    parser.add_argument(
        "--inspect",
        action="store_true",
        help="Show status, diff stats, and recent commits.",
    )
    parser.add_argument("-m", "--message", help="Conventional Commit subject line.")
    parser.add_argument("--body", help="Optional commit body paragraph.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate message/paths and print planned git commands without executing.",
    )
    parser.add_argument(
        "--block-glob",
        action="append",
        default=[],
        help="Additional filename or path glob pattern to block from committing.",
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path.cwd(),
        help="Repository root (default: current directory).",
    )
    parser.add_argument(
        "files",
        nargs="*",
        help="Explicit file paths to stage and commit (required when committing).",
    )
    return parser.parse_args(argv)


def main(
    argv: list[str] | None = None,
    *,
    git_runner: GitRunner = run_git,
) -> int:
    """CLI entry point."""
    args = parse_args(argv)
    if args.inspect:
        lines, errors = inspect_repo(args.repo, git_runner=git_runner)
    elif args.message is not None:
        try:
            blocked_globs = _normalize_blocked_globs(args.repo, args.block_glob)
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        lines, errors = commit_files(
            args.repo,
            args.message,
            args.files,
            body=args.body,
            dry_run=args.dry_run,
            blocked_globs=blocked_globs,
            git_runner=git_runner,
        )
    else:
        print(
            "ERROR: Specify --inspect or -m <subject> -- <files...>.",
            file=sys.stderr,
        )
        return 1

    if lines:
        print("\n".join(lines))

    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    return 0


__all__ = [
    "CONVENTIONAL_COMMIT_RE",
    "commit_files",
    "inspect_repo",
    "main",
    "parse_args",
    "resolve_git_binary",
    "validate_commit_message",
    "validate_paths",
]


if __name__ == "__main__":
    raise SystemExit(main())
