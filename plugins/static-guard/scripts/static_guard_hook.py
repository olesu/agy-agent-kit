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
from guard_models import FileReport, StaticGuardPolicy, format_report, load_policy  # noqa: E402
from guard_state import (  # noqa: E402
    STATE_FILENAME,
    collect_changed_files,
    conversation_failing_map,
    extract_edited_path,
    find_matching_workspace,
    is_inside,
    opt_str,
    opt_str_list,
    read_git_baseline,
    read_git_diff,
    sync_remaining_state,
    update_failing,
)
from python_lint_guard import check_python_file  # noqa: E402
from shell_guard import check_shell_file  # noqa: E402
from swiftlint_guard import check_swift_file  # noqa: E402


SUPPORTED_SUFFIXES = frozenset({".sh", ".bash", ".swift", ".py"})
CheckFileFn = Callable[[Path, Path], FileReport | None]

__all__ = [
    "STATE_FILENAME",
    "check_file",
    "handle_hook_event",
    "handle_post_tool_use",
    "handle_stop",
    "main",
]


def _is_supported_file(path: Path | None) -> bool:
    return (
        path is not None
        and path.suffix.lower() in SUPPORTED_SUFFIXES
        and path.is_file()
    )


def _dispatch_guards(
    file_path: Path,
    rel_path: str,
    workspace_root: Path,
    policy: StaticGuardPolicy,
) -> FileReport | None:
    suffix = file_path.suffix.lower()
    if suffix == ".swift":
        findings = check_swift_file(file_path, workspace_root, policy)
        return FileReport(rel_path=rel_path, findings=findings)
    try:
        current_source = file_path.read_text(encoding="utf-8")
    except OSError:
        return None
    baseline_source = read_git_baseline(workspace_root, rel_path)
    diff_text = None if baseline_source is None else read_git_diff(workspace_root, rel_path)
    if suffix in {".sh", ".bash"}:
        findings = check_shell_file(
            file_path, current_source, baseline_source, diff_text, policy
        )
    else:
        findings = check_python_file(
            rel_path, workspace_root, current_source, baseline_source, diff_text, policy
        )
    return FileReport(rel_path=rel_path, findings=findings)


def check_file(file_path: Path, workspace_root: Path) -> FileReport | None:
    """Run applicable Stage 1 static guards on one source file."""
    if not _is_supported_file(file_path):
        return None
    try:
        policy = load_policy(load_repo_config(workspace_root))
    except ValueError:
        return None
    if not policy.enabled:
        return None
    rel_path = file_path.resolve().relative_to(workspace_root.resolve()).as_posix()
    return _dispatch_guards(file_path, rel_path, workspace_root, policy)


def _resolve_post_tool_target(payload: Mapping[str, Any]) -> tuple[Path, Path] | None:
    if payload.get("error"):
        return None
    tool_call = payload.get("toolCall")
    if not isinstance(tool_call, Mapping):
        return None
    cwd = opt_str(payload.get("cwd"))
    file_path = extract_edited_path(tool_call, cwd)
    if file_path is None or not _is_supported_file(file_path):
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
    """Handle PostToolUse hook event for Shell, Swift, and Python edits."""
    target = _resolve_post_tool_target(payload)
    if target is None:
        return {}
    file_path, workspace_root = target
    report = check_file_fn(file_path, workspace_root)
    if report is None or not report.findings:
        update_failing(payload, file_path, None)
        return {}
    update_failing(payload, file_path, workspace_root)
    return {
        "overwriteResult": (
            "Edit saved, but static-guard reported violations that must be fixed:\n\n"
            + format_report(report)
        )
    }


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
        if report is None or not report.findings:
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


def _run_targets(
    targets: Sequence[Path],
    repo_root: Path,
    stdout: TextIO,
    check_file_fn: CheckFileFn,
) -> int:
    resolved_repo = repo_root.resolve()
    reports: list[str] = []
    for target in targets:
        if not is_inside(target, resolved_repo):
            continue
        report = check_file_fn(target, resolved_repo)
        if report is not None and report.findings:
            reports.append(format_report(report))
    if reports:
        stdout.write("\n\n".join(reports) + "\n")
        return 1
    return 0


def _run_cli(
    args_list: Sequence[str], stdout: TextIO, check_file_fn: CheckFileFn
) -> int:
    parser = argparse.ArgumentParser(description="Run fast static analysis guards.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", nargs="+", help="Explicit files to check.")
    group.add_argument(
        "--check-changed",
        action="store_true",
        help="Check changed and untracked Shell/Swift/Python files via git status.",
    )
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="Repository root.")
    parsed = parser.parse_args(args_list)
    if parsed.check_changed:
        targets = collect_changed_files(parsed.repo, SUPPORTED_SUFFIXES)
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
