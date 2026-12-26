#!/usr/bin/env python3
"""Antigravity PostToolUse and Stop hook enforcing fast static analysis guards."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Mapping, Sequence
import json
from pathlib import Path
import sys
from typing import Any, TextIO

sys.dont_write_bytecode = True

_SCRIPTS_DIR = Path(__file__).resolve().parent
PLUGIN_ROOT = _SCRIPTS_DIR.parent
_LIB_DIR = PLUGIN_ROOT / "lib"
for _path in (str(_SCRIPTS_DIR), str(_LIB_DIR)):
    if Path(_path).is_dir() and _path not in sys.path:
        sys.path.insert(0, _path)

from agent_kit_common import load_repo_config  # noqa: E402
from guard_dispatch import BINARY_SUFFIXES, check_file, is_guardable_file  # noqa: E402
from guard_models import FileReport, format_report, load_policy  # noqa: E402
from guard_state import (  # noqa: E402
    STATE_FILENAME,
    collect_changed_files,
    conversation_failing_map,
    extract_edited_path,
    find_matching_workspace,
    is_inside,
    opt_str,
    opt_str_list,
    sync_remaining_state,
    update_failing,
)
from import_boundary_guard import scan_repo_import_boundaries  # noqa: E402


CheckFileFn = Callable[[Path, Path], FileReport | None]

__all__ = [
    "STATE_FILENAME",
    "check_file",
    "handle_hook_event",
    "handle_post_tool_use",
    "handle_stop",
    "main",
]


def _resolve_post_tool_target(payload: Mapping[str, Any]) -> tuple[Path, Path] | None:
    if payload.get("error"):
        return None
    tool_call = payload.get("toolCall")
    if not isinstance(tool_call, Mapping):
        return None
    cwd = opt_str(payload.get("cwd"))
    file_path = extract_edited_path(tool_call, cwd)
    if file_path is None or not is_guardable_file(file_path):
        return None
    workspace_root = find_matching_workspace(
        file_path,
        opt_str_list(payload.get("workspacePaths")),
        opt_str(payload.get("artifactDirectoryPath")),
        cwd,
    )
    return (file_path, workspace_root) if workspace_root is not None else None


def handle_post_tool_use(
    payload: Mapping[str, Any],
    *,
    check_file_fn: CheckFileFn = check_file,
) -> dict[str, Any]:
    """Handle PostToolUse hook event for all non-binary workspace file edits."""
    target = _resolve_post_tool_target(payload)
    if target is None:
        return {}
    file_path, workspace_root = target
    report = check_file_fn(file_path, workspace_root)
    if report is None or not report.findings:
        update_failing(payload, file_path, None)
        return {}
    if report.blocking_findings:
        update_failing(payload, file_path, workspace_root)
        heading = "Edit saved, but static-guard reported violations that must be fixed:\n\n"
    else:
        update_failing(payload, file_path, None)
        heading = "Edit saved; static-guard advisory:\n\n"
    return {"overwriteResult": heading + format_report(report)}


def _recheck_tracked(
    failing: dict[str, str], check_file_fn: CheckFileFn
) -> tuple[dict[str, str], list[str]]:
    remaining: dict[str, str] = {}
    blocks: list[str] = []
    for raw_file in sorted(failing):
        file_path = Path(raw_file)
        workspace_root = Path(failing[raw_file])
        if not file_path.is_file() or not is_inside(file_path, workspace_root):
            continue
        report = check_file_fn(file_path, workspace_root)
        if report is None or not report.blocking_findings:
            continue
        remaining[raw_file] = failing[raw_file]
        blocks.append(format_report(report))
    return remaining, blocks


def handle_stop(
    payload: Mapping[str, Any],
    *,
    check_file_fn: CheckFileFn = check_file,
) -> dict[str, Any]:
    """Handle Stop hook event by re-checking tracked failing source files."""
    if payload.get("terminationReason") != "NO_TOOL_CALL" or payload.get("continuationActive"):
        return {}
    state_path, conv_id, state, failing = conversation_failing_map(payload)
    if state_path is None or conv_id is None or not failing:
        return {}
    remaining, blocks = _recheck_tracked(failing, check_file_fn)
    sync_remaining_state(state_path, conv_id, state, failing, remaining)
    if not blocks:
        return {}
    return {
        "decision": "continue",
        "reason": (
            "Static analysis violations remain in edited file(s). "
            "Fix them before finishing:\n\n" + "\n\n".join(blocks)
        ),
    }


def handle_hook_event(
    payload: Mapping[str, Any],
    *,
    check_file_fn: CheckFileFn = check_file,
) -> dict[str, Any]:
    """Dispatch an Antigravity lifecycle hook payload."""
    event = payload.get("hookEventName")
    if event == "PostToolUse":
        return handle_post_tool_use(payload, check_file_fn=check_file_fn)
    if event == "Stop":
        return handle_stop(payload, check_file_fn=check_file_fn)
    return {}


def _collect_target_reports(
    targets: Sequence[Path],
    resolved_repo: Path,
    check_file_fn: CheckFileFn,
) -> tuple[list[str], bool]:
    reports: list[str] = []
    has_blocking = False
    for target in targets:
        if not is_inside(target, resolved_repo):
            continue
        report = check_file_fn(target, resolved_repo)
        if report is not None and report.findings:
            reports.append(format_report(report))
            has_blocking = has_blocking or bool(report.blocking_findings)
    return reports, has_blocking


def _run_targets(
    targets: Sequence[Path],
    repo_root: Path,
    stdout: TextIO,
    check_file_fn: CheckFileFn,
) -> int:
    reports, has_blocking = _collect_target_reports(
        targets, repo_root.resolve(), check_file_fn
    )
    if reports:
        stdout.write("\n\n".join(reports) + "\n")
    return 1 if has_blocking else 0


def _run_import_boundaries(repo_root: Path, stdout: TextIO) -> int:
    try:
        policy = load_policy(load_repo_config(repo_root))
    except ValueError as exc:
        sys.stderr.write(f"ERROR: {exc}\n")
        return 1
    reports = scan_repo_import_boundaries(repo_root.resolve(), policy)
    if reports:
        stdout.write("\n\n".join(format_report(r) for r in reports) + "\n")
    return 1 if any(r.blocking_findings for r in reports) else 0


def _run_cli(
    args_list: Sequence[str], stdout: TextIO, check_file_fn: CheckFileFn
) -> int:
    parser = argparse.ArgumentParser(description="Run fast static analysis guards.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", nargs="+", help="Explicit files to check.")
    group.add_argument(
        "--check-changed",
        action="store_true",
        help="Check changed and untracked non-binary files via git status.",
    )
    group.add_argument(
        "--check-import-boundaries",
        action="store_true",
        help="Scan all Python files in --repo against import_boundaries rules.",
    )
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="Repository root.")
    parsed = parser.parse_args(args_list)
    if parsed.check_import_boundaries:
        return _run_import_boundaries(parsed.repo, stdout)
    if parsed.check_changed:
        targets = collect_changed_files(parsed.repo, BINARY_SUFFIXES)
        return _run_targets(targets, parsed.repo, stdout, check_file_fn)
    resolved_repo = parsed.repo.resolve()
    targets = [
        Path(raw).resolve()
        if Path(raw).is_absolute()
        else (resolved_repo / raw).resolve()
        for raw in parsed.check
    ]
    return _run_targets(targets, resolved_repo, stdout, check_file_fn)


def _run_hook_stdin(stdin: TextIO, stdout: TextIO) -> int:
    raw = stdin.read().strip()
    result: dict[str, Any] = {}
    if raw:
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, dict):
            result = handle_hook_event(payload)
    stdout.write(json.dumps(result) + "\n")
    return 0


def main(
    argv: Sequence[str] | None = None,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    *,
    check_file_fn: CheckFileFn = check_file,
) -> int:
    """Run either hook JSON mode (stdin/stdout) or CLI mode."""
    args_list = list(sys.argv[1:] if argv is None else argv)
    in_stream = sys.stdin if stdin is None else stdin
    out_stream = sys.stdout if stdout is None else stdout
    if not args_list:
        return _run_hook_stdin(in_stream, out_stream)
    return _run_cli(args_list, out_stream, check_file_fn)


if __name__ == "__main__":
    raise SystemExit(main())
