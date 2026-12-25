"""CLI argument parsing and changed-file discovery for complexity-guard."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence
from pathlib import Path
import subprocess
from typing import TextIO

from agent_kit_common import resolve_git_binary
from complexity_evaluator import format_evaluation
from complexity_models import FileEvaluation
from hook_state import is_inside


SUPPORTED_SUFFIXES = frozenset({".py", ".swift"})
CheckFileFn = Callable[[Path, Path], FileEvaluation | None]
GitRawRunner = Callable[[list[str], Path], tuple[int, str]]


def _default_git_raw_runner(args: list[str], cwd: Path) -> tuple[int, str]:
    proc = subprocess.run(
        [resolve_git_binary(), *args],
        cwd=cwd,
        text=True,
        capture_output=True,
        check=False,
    )
    return proc.returncode, proc.stdout


def _is_deleted_status(status: str) -> bool:
    return status == "D " or status == " D" or status == "DD"


def parse_porcelain_z_paths(raw: str) -> list[str]:
    """Parse `git status --porcelain -z -uall` output into live relative paths."""
    tokens = raw.split("\0")
    paths: list[str] = []
    idx = 0
    while idx < len(tokens):
        entry = tokens[idx]
        idx += 1
        if len(entry) < 4:
            continue
        status = entry[:2]
        path = entry[3:]
        if status[0] in {"R", "C"} and idx < len(tokens):
            idx += 1
        if not _is_deleted_status(status) and path:
            paths.append(path)
    return paths


def _is_supported_source_file(candidate: Path, repo_root: Path) -> bool:
    if candidate.suffix.lower() not in SUPPORTED_SUFFIXES:
        return False
    if "__pycache__" in candidate.parts or not candidate.is_file():
        return False
    return is_inside(candidate, repo_root)


def collect_changed_source_files(
    repo_root: Path,
    *,
    git_raw_runner: GitRawRunner = _default_git_raw_runner,
) -> list[Path]:
    """Return sorted existing `.py`/`.swift` files changed in git status."""
    resolved_repo = repo_root.resolve()
    code, stdout = git_raw_runner(
        ["status", "--porcelain", "-z", "-uall"], resolved_repo
    )
    if code != 0:
        return []
    found: set[Path] = set()
    for rel in parse_porcelain_z_paths(stdout):
        candidate = (resolved_repo / rel).resolve()
        if _is_supported_source_file(candidate, resolved_repo):
            found.add(candidate)
    return sorted(found)


def _format_reports(
    targets: Sequence[Path],
    resolved_repo: Path,
    check_file_fn: CheckFileFn,
) -> list[str]:
    reports: list[str] = []
    for target in targets:
        if not is_inside(target, resolved_repo):
            continue
        evaluation = check_file_fn(target, resolved_repo)
        if evaluation is not None and evaluation.violations:
            reports.append(format_evaluation(evaluation))
    return reports


def _emit_reports(reports: list[str], stdout: TextIO) -> int:
    if reports:
        stdout.write("\n\n".join(reports) + "\n")
        return 1
    return 0


def run_cli_check(
    files: Sequence[str],
    repo_root: Path,
    stdout: TextIO,
    check_file_fn: CheckFileFn,
) -> int:
    """Check explicit file paths and emit violations on stdout."""
    resolved_repo = repo_root.resolve()
    targets = [
        Path(raw).resolve()
        if Path(raw).is_absolute()
        else (resolved_repo / raw).resolve()
        for raw in files
    ]
    return _emit_reports(_format_reports(targets, resolved_repo, check_file_fn), stdout)


def run_cli_check_changed(
    repo_root: Path,
    stdout: TextIO,
    check_file_fn: CheckFileFn,
    *,
    git_raw_runner: GitRawRunner = _default_git_raw_runner,
) -> int:
    """Check all changed/untracked `.py`/`.swift` files in repo_root."""
    resolved_repo = repo_root.resolve()
    targets = collect_changed_source_files(resolved_repo, git_raw_runner=git_raw_runner)
    return _emit_reports(_format_reports(targets, resolved_repo, check_file_fn), stdout)


def run_cli(
    args_list: Sequence[str],
    stdout: TextIO,
    check_file_fn: CheckFileFn,
) -> int:
    """Parse CLI arguments and run `--check` or `--check-changed`."""
    parser = argparse.ArgumentParser(description="Check Python and Swift complexity.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", nargs="+", help="Explicit files to check.")
    group.add_argument(
        "--check-changed",
        action="store_true",
        help="Check changed and untracked Python/Swift files via git status.",
    )
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="Repository root.")
    parsed = parser.parse_args(args_list)
    if parsed.check_changed:
        return run_cli_check_changed(parsed.repo, stdout, check_file_fn)
    return run_cli_check(parsed.check, parsed.repo, stdout, check_file_fn)
