#!/usr/bin/env python3
"""Scoped git inspection and Conventional Commit helper with guardrails."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

sys.dont_write_bytecode = True

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))
for _parent in _SCRIPT_DIR.parents:
    _lib_dir = _parent / "lib"
    if (_lib_dir / "agent_kit_common.py").is_file():
        if str(_lib_dir) not in sys.path:
            sys.path.insert(0, str(_lib_dir))
        break

from agent_kit_common import (  # noqa: E402
    GitRunner,
    resolve_git_binary,
    run_git,
)
from commit_guardrails import (  # noqa: E402
    CONVENTIONAL_COMMIT_RE,
    ComplexityChecker,
    check_commit_complexity,
    check_commit_static_guards,
    normalize_blocked_globs,
    validate_commit_message,
    validate_paths,
)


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


def _validate_commit_request(
    repo_root: Path,
    subject: str,
    paths: list[str],
    *,
    blocked_globs: list[str] | None,
    complexity_checker: ComplexityChecker,
    static_checker: ComplexityChecker,
) -> list[str]:
    errors: list[str] = []
    msg_error = validate_commit_message(subject)
    if msg_error:
        errors.append(msg_error)
    effective_globs = (
        blocked_globs
        if blocked_globs is not None
        else normalize_blocked_globs(repo_root)
    )
    errors.extend(validate_paths(paths, blocked_globs=effective_globs))
    if not errors:
        errors.extend(complexity_checker(repo_root, paths))
        errors.extend(static_checker(repo_root, paths))
    return errors


def _collect_post_commit_lines(
    repo_root: Path, commit_out: str, git_runner: GitRunner
) -> tuple[list[str], list[str]]:
    errors: list[str] = []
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


def commit_files(
    repo_root: Path,
    subject: str,
    paths: list[str],
    *,
    body: str | None = None,
    dry_run: bool = False,
    blocked_globs: list[str] | None = None,
    git_runner: GitRunner = run_git,
    complexity_checker: ComplexityChecker = check_commit_complexity,
    static_checker: ComplexityChecker = check_commit_static_guards,
) -> tuple[list[str], list[str]]:
    """Validate message, paths, complexity, and static guards, then commit."""
    errors = _validate_commit_request(
        repo_root,
        subject,
        paths,
        blocked_globs=blocked_globs,
        complexity_checker=complexity_checker,
        static_checker=static_checker,
    )
    if errors:
        return [], errors

    commit_args = ["commit", "-m", subject.strip()]
    if body and body.strip():
        commit_args.extend(["-m", body.strip()])

    if dry_run:
        return [
            "=== DRY RUN ===",
            f"Would run: git add -- {' '.join(paths)}",
            f"Would run: git {' '.join(commit_args)}",
        ], []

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
        return [], [f"git commit failed ({code}): {err or commit_out}"]

    return _collect_post_commit_lines(repo_root, commit_out, git_runner)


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


def _run_commit_cli(
    args: argparse.Namespace,
    git_runner: GitRunner,
    complexity_checker: ComplexityChecker,
    static_checker: ComplexityChecker,
) -> tuple[list[str], list[str]]:
    try:
        blocked_globs = normalize_blocked_globs(args.repo, args.block_glob)
    except ValueError as exc:
        return [], [str(exc)]
    return commit_files(
        args.repo,
        args.message,
        args.files,
        body=args.body,
        dry_run=args.dry_run,
        blocked_globs=blocked_globs,
        git_runner=git_runner,
        complexity_checker=complexity_checker,
        static_checker=static_checker,
    )


def main(
    argv: list[str] | None = None,
    *,
    git_runner: GitRunner = run_git,
    complexity_checker: ComplexityChecker = check_commit_complexity,
    static_checker: ComplexityChecker = check_commit_static_guards,
) -> int:
    """CLI entry point."""
    args = parse_args(argv)
    if args.inspect:
        lines, errors = inspect_repo(args.repo, git_runner=git_runner)
    elif args.message is not None:
        lines, errors = _run_commit_cli(args, git_runner, complexity_checker, static_checker)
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
    "check_commit_complexity",
    "check_commit_static_guards",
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
