#!/usr/bin/env python3
"""Antigravity PostToolUse and Stop hook enforcing complexity ceilings and ratchets."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Mapping, Sequence
import json
from pathlib import Path
import subprocess
import sys
from typing import Any, TextIO

sys.dont_write_bytecode = True

_SCRIPTS_DIR = Path(__file__).resolve().parent
PLUGIN_ROOT = _SCRIPTS_DIR.parent
_LIB_DIR = PLUGIN_ROOT / "lib"
for _path in (str(_SCRIPTS_DIR), str(_LIB_DIR)):
    if Path(_path).is_dir() and _path not in sys.path:
        sys.path.insert(0, _path)

from agent_kit_common import load_repo_config, resolve_git_binary  # noqa: E402
from complexity_evaluator import evaluate_file_complexity, format_evaluation  # noqa: E402
from complexity_models import (  # noqa: E402
    FileEvaluation,
    Language,
    is_test_path,
    load_policy,
)
from hook_state import (  # noqa: E402
    STATE_FILENAME,
    conversation_failing_map,
    extract_edited_path,
    find_matching_workspace,
    is_inside,
    opt_str,
    opt_str_list,
    sync_remaining_state,
    update_failing,
)
from python_complexity import analyze_python_source  # noqa: E402
from ruff_runner import run_ruff_complexity  # noqa: E402
from suppression_check import find_added_suppressions  # noqa: E402
from swift_complexity import analyze_swift_source  # noqa: E402


SUPPORTED_SUFFIXES = {".py": "python", ".swift": "swift"}
CheckFileFn = Callable[[Path, Path], FileEvaluation | None]

__all__ = [
    "STATE_FILENAME",
    "check_file",
    "detect_language",
    "extract_edited_path",
    "find_matching_workspace",
    "handle_hook_event",
    "handle_post_tool_use",
    "handle_stop",
    "main",
]


def detect_language(path: Path) -> Language | None:
    """Return 'python' or 'swift' for supported source paths, else None."""
    lang = SUPPORTED_SUFFIXES.get(path.suffix.lower())
    if lang == "python":
        return "python"
    if lang == "swift":
        return "swift"
    return None


def _run_git_raw(args: list[str], cwd: Path) -> tuple[int, str]:
    proc = subprocess.run(
        [resolve_git_binary(), *args],
        cwd=cwd,
        text=True,
        capture_output=True,
        check=False,
    )
    return proc.returncode, proc.stdout


def read_git_baseline(workspace_root: Path, rel_path: str) -> str | None:
    """Return exact HEAD contents of rel_path, or None if missing/untracked."""
    code, stdout = _run_git_raw(["show", f"HEAD:{rel_path}"], workspace_root)
    return stdout if code == 0 else None


def read_git_diff(workspace_root: Path, rel_path: str) -> str | None:
    """Return zero-context unified diff against HEAD, or None if unavailable."""
    code, stdout = _run_git_raw(["diff", "-U0", "HEAD", "--", rel_path], workspace_root)
    return stdout if code == 0 else None


def _relative_posix(file_path: Path, workspace_root: Path) -> str:
    return file_path.resolve().relative_to(workspace_root.resolve()).as_posix()


def check_file(file_path: Path, workspace_root: Path) -> FileEvaluation | None:
    """Analyze a single Python or Swift file against HEAD and repo policy."""
    language = detect_language(file_path)
    if language is None or not file_path.is_file():
        return None
    try:
        policy = load_policy(load_repo_config(workspace_root))
    except ValueError:
        return None
    if not policy.enabled:
        return None

    rel_path = _relative_posix(file_path, workspace_root)
    try:
        current_source = file_path.read_text(encoding="utf-8")
    except OSError:
        return None

    baseline_source = read_git_baseline(workspace_root, rel_path)
    diff_text = None if baseline_source is None else read_git_diff(workspace_root, rel_path)
    return _evaluate_sources(
        language=language,
        rel_path=rel_path,
        workspace_root=workspace_root,
        current_source=current_source,
        baseline_source=baseline_source,
        diff_text=diff_text,
        policy=policy,
    )


def _evaluate_sources(
    *,
    language: Language,
    rel_path: str,
    workspace_root: Path,
    current_source: str,
    baseline_source: str | None,
    diff_text: str | None,
    policy: Any,
) -> FileEvaluation:
    if language == "python":
        current = analyze_python_source(current_source)
        baseline = (
            analyze_python_source(baseline_source) if baseline_source is not None else None
        )
        thresholds = policy.thresholds_for(
            is_test=is_test_path(rel_path, policy.test_path_globs),
            language="python",
        )
        extra = run_ruff_complexity(
            current_source, baseline_source, rel_path, workspace_root, max_cc=thresholds.max_cc
        )
    else:
        current = analyze_swift_source(current_source, filename=rel_path)
        baseline = (
            analyze_swift_source(baseline_source, filename=rel_path)
            if baseline_source is not None
            else None
        )
        extra = ()

    suppressions = find_added_suppressions(diff_text, current_source, language)
    return evaluate_file_complexity(
        rel_path=rel_path,
        current=current,
        baseline=baseline,
        added_suppressions=suppressions,
        extra_violations=extra,
        policy=policy,
        language=language,
    )


def _is_supported_file(path: Path | None) -> bool:
    return path is not None and detect_language(path) is not None and path.is_file()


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
    """Handle PostToolUse hook event for Python and Swift file edits."""
    target = _resolve_post_tool_target(payload)
    if target is None:
        return {}
    file_path, workspace_root = target

    evaluation = check_file_fn(file_path, workspace_root)
    if evaluation is None or not evaluation.violations:
        update_failing(payload, file_path, None)
        return {}

    update_failing(payload, file_path, workspace_root)
    return {
        "overwriteResult": (
            "Edit saved, but complexity-guard reported violations that must be fixed:\n\n"
            + format_evaluation(evaluation)
        )
    }


def _recheck_tracked(
    failing: dict[str, str],
    check_file_fn: CheckFileFn,
) -> tuple[dict[str, str], list[str]]:
    remaining: dict[str, str] = {}
    blocks: list[str] = []
    for raw_file in sorted(failing):
        file_path = Path(raw_file)
        workspace_root = Path(failing[raw_file])
        if not file_path.is_file() or not is_inside(file_path, workspace_root):
            continue
        evaluation = check_file_fn(file_path, workspace_root)
        if evaluation is None or not evaluation.violations:
            continue
        remaining[raw_file] = failing[raw_file]
        blocks.append(format_evaluation(evaluation))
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
            "Complexity violations remain in edited file(s). "
            "Simplify them before finishing:\n\n" + "\n\n".join(blocks)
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


def _run_cli_check(
    files: Sequence[str],
    repo_root: Path,
    stdout: TextIO,
    check_file_fn: CheckFileFn,
) -> int:
    resolved_repo = repo_root.resolve()
    reports: list[str] = []
    for raw in files:
        candidate = Path(raw)
        target = (
            candidate.resolve()
            if candidate.is_absolute()
            else (resolved_repo / candidate).resolve()
        )
        if not is_inside(target, resolved_repo):
            continue
        evaluation = check_file_fn(target, resolved_repo)
        if evaluation is not None and evaluation.violations:
            reports.append(format_evaluation(evaluation))
    if reports:
        stdout.write("\n\n".join(reports) + "\n")
        return 1
    return 0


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
    """Run either hook JSON mode (stdin/stdout) or CLI `--check` mode."""
    args_list = list(sys.argv[1:] if argv is None else argv)
    in_stream = sys.stdin if stdin is None else stdin
    out_stream = sys.stdout if stdout is None else stdout
    if not args_list:
        return _run_hook_stdin(in_stream, out_stream)

    parser = argparse.ArgumentParser(description="Check Python and Swift complexity.")
    parser.add_argument("--check", nargs="+", required=True, help="Files to check.")
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="Repository root.")
    parsed = parser.parse_args(args_list)
    return _run_cli_check(parsed.check, parsed.repo, out_stream, check_file_fn)


if __name__ == "__main__":
    raise SystemExit(main())
