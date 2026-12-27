#!/usr/bin/env python3
"""Antigravity PostToolUse and Stop hook enforcing markdownlint-cli2 on .md edits."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import TextIO, cast

sys.dont_write_bytecode = True

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
for _rel in (PLUGIN_ROOT / "lib", PLUGIN_ROOT / "scripts"):
    if _rel.is_dir() and str(_rel) not in sys.path:
        sys.path.insert(0, str(_rel))

from agent_kit_common import load_repo_config, resolve_markdownlint_binary
from markdown_lint_state import (
    STATE_FILENAME,
    clear_failing,
    conversation_failing_map,
    record_failing,
    sync_remaining,
)


MARKDOWN_SUFFIXES = (".md", ".markdown")
MARKDOWNLINT_CONFIG_NAMES = (
    ".markdownlint.json", ".markdownlint.jsonc",
    ".markdownlint.yaml", ".markdownlint.yml",
    ".markdownlint-cli2.jsonc", ".markdownlint-cli2.yaml",
    ".markdownlint-cli2.cjs", ".markdownlint-cli2.mjs",
)
PATH_ARG_KEYS = ("Path", "TargetFile", "path", "target_file", "file_path")

LintRunner = Callable[[Path, Path], tuple[int, str]]


def extract_edited_path(
    tool_call: Mapping[str, object], cwd: str | None
) -> Path | None:
    """Extract and resolve the target file path from a tool call payload."""
    args = tool_call.get("args")
    if not isinstance(args, Mapping):
        return None
    args_map = cast(Mapping[str, object], args)

    raw_path = ""
    for key in PATH_ARG_KEYS:
        val = args_map.get(key)
        if isinstance(val, str) and val.strip():
            raw_path = val.strip()
            break
    if not raw_path:
        return None

    candidate = Path(os.path.expanduser(raw_path))
    if not candidate.is_absolute():
        if not isinstance(cwd, str) or not cwd.strip():
            return None
        candidate = Path(os.path.expanduser(cwd.strip())) / candidate

    try:
        return candidate.resolve()
    except OSError:
        return None


def is_markdown_path(path: Path) -> bool:
    """Return True if path has a Markdown file extension."""
    return path.suffix.lower() in MARKDOWN_SUFFIXES


def is_inside(path: Path, parent: Path) -> bool:
    """Return True if path resolves inside parent (inclusive)."""
    try:
        return path.resolve().is_relative_to(parent.resolve())
    except OSError:
        return False


def find_matching_workspace(
    path: Path,
    workspace_paths: Sequence[str],
    artifact_dir: str | None,
    cwd: str | None = None,
) -> Path | None:
    """Return the deepest workspace root containing path, excluding artifacts."""
    if isinstance(artifact_dir, str) and artifact_dir.strip():
        if is_inside(path, Path(os.path.expanduser(artifact_dir.strip()))):
            return None

    candidates = [
        Path(os.path.expanduser(raw.strip()))
        for raw in workspace_paths
        if raw.strip()
    ]
    if not candidates and isinstance(cwd, str) and cwd.strip():
        candidates.append(Path(os.path.expanduser(cwd.strip())))

    matches: list[Path] = []
    for root in candidates:
        if is_inside(path, root):
            try:
                matches.append(root.resolve())
            except OSError:
                continue

    if not matches:
        return None
    return max(matches, key=lambda p: len(p.parts))


def has_markdownlint_config(file_path: Path, workspace_root: Path) -> bool:
    """Return True if any markdownlint config exists between file_path and workspace_root."""
    try:
        resolved_root = workspace_root.resolve()
        current = file_path.resolve().parent
    except OSError:
        return False

    while is_inside(current, resolved_root):
        for name in MARKDOWNLINT_CONFIG_NAMES:
            if (current / name).is_file():
                return True
        if current == resolved_root or current.parent == current:
            break
        current = current.parent
    return False


def is_autofix_enabled(workspace_root: Path) -> bool:
    """Return True only when .agents/project.json sets markdown_lint.autofix to true."""
    try:
        config = load_repo_config(workspace_root)
    except ValueError:
        return False
    section = config.get("markdown_lint")
    if not isinstance(section, Mapping):
        return False
    return cast(Mapping[str, object], section).get("autofix") is True


def lint_markdown_file(
    file_path: Path,
    workspace_root: Path,
    *,
    fix: bool = False,
    binary_resolver: Callable[[], str | None] = resolve_markdownlint_binary,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> tuple[int, str]:
    """Run markdownlint-cli2 from workspace_root on the relative file path."""
    binary = binary_resolver()
    if not binary:
        return 0, ""

    resolved_root = workspace_root.resolve()
    rel = file_path.resolve().relative_to(resolved_root).as_posix()
    cmd = [binary, rel]
    if fix:
        cmd.append("--fix")
    proc = runner(
        cmd,
        cwd=resolved_root,
        text=True,
        capture_output=True,
        check=False,
    )
    combined = "\n".join(
        part for part in (proc.stdout.strip(), proc.stderr.strip()) if part
    )
    return proc.returncode, combined


def _run_autofix(file_path: Path, workspace_root: Path) -> tuple[int, str]:
    return lint_markdown_file(file_path, workspace_root, fix=True)


def _read_text_safe(file_path: Path) -> str | None:
    try:
        return file_path.read_text(encoding="utf-8")
    except OSError:
        return None


def _relative_display(file_path: Path, workspace_root: Path) -> str:
    try:
        return file_path.resolve().relative_to(workspace_root.resolve()).as_posix()
    except (OSError, ValueError):
        return str(file_path)


def _opt_str(mapping: Mapping[str, object], key: str) -> str | None:
    value = mapping.get(key)
    return value if isinstance(value, str) else None


def _extract_workspaces(payload: Mapping[str, object]) -> list[str]:
    raw_ws = payload.get("workspacePaths")
    return list(map(str, cast(list[object], raw_ws))) if isinstance(raw_ws, list) else []


def _resolve_post_tool_target(payload: Mapping[str, object]) -> tuple[Path, Path] | None:
    tool_call = payload.get("toolCall")
    if payload.get("error") or not isinstance(tool_call, Mapping):
        return None
    cwd = _opt_str(payload, "cwd")
    file_path = extract_edited_path(cast(Mapping[str, object], tool_call), cwd)
    if file_path is None or not (is_markdown_path(file_path) and file_path.is_file()):
        return None
    workspace_root = find_matching_workspace(
        file_path, _extract_workspaces(payload), _opt_str(payload, "artifactDirectoryPath"), cwd
    )
    if workspace_root is None or not has_markdownlint_config(file_path, workspace_root):
        return None
    return file_path, workspace_root


def _apply_autofix(
    payload: Mapping[str, object],
    file_path: Path,
    workspace_root: Path,
    active_fix: LintRunner,
) -> dict[str, object]:
    before = _read_text_safe(file_path)
    fix_code, fix_output = active_fix(file_path, workspace_root)
    after = _read_text_safe(file_path)
    changed = before is not None and after is not None and before != after
    rel_path = _relative_display(file_path, workspace_root)
    if fix_code == 0:
        clear_failing(payload, file_path)
        if not changed:
            return {}
        return {"overwriteResult": f"Edit saved to {rel_path}; markdownlint-cli2 --fix resolved auto-fixable formatting issues."}
    record_failing(payload, file_path, workspace_root)
    detail = fix_output or f"markdownlint-cli2 exited with status {fix_code}."
    note = "markdownlint-cli2 --fix applied safe formatting fixes, but violations remain" if changed else "markdownlint-cli2 reported violations"
    return {"overwriteResult": f"Edit saved to {rel_path}; {note} that must be fixed:\n\n{detail}"}


def handle_post_tool_use(
    payload: Mapping[str, object],
    *,
    lint_fn: LintRunner = lint_markdown_file,
    fix_fn: LintRunner | None = None,
) -> dict[str, object]:
    """Handle PostToolUse hook event for Markdown file edits."""
    resolved = _resolve_post_tool_target(payload)
    if resolved is None:
        return {}
    file_path, workspace_root = resolved

    code, output = lint_fn(file_path, workspace_root)
    if code == 0:
        clear_failing(payload, file_path)
        return {}

    active_fix = (
        fix_fn
        if fix_fn is not None
        else (_run_autofix if lint_fn is lint_markdown_file else None)
    )
    if active_fix is not None and is_autofix_enabled(workspace_root):
        return _apply_autofix(payload, file_path, workspace_root, active_fix)

    record_failing(payload, file_path, workspace_root)
    rel_path = _relative_display(file_path, workspace_root)
    detail = output or f"markdownlint-cli2 exited with status {code}."
    return {
        "overwriteResult": (
            f"Edit saved to {rel_path}, but markdownlint-cli2 reported "
            + f"violations that must be fixed:\n\n{detail}"
        )
    }


def handle_stop(
    payload: Mapping[str, object], *, lint_fn: LintRunner = lint_markdown_file
) -> dict[str, object]:
    """Handle Stop hook event by re-checking tracked failing Markdown files."""
    if payload.get("terminationReason") != "NO_TOOL_CALL":
        return {}
    if payload.get("continuationActive"):
        return {}

    state_path, conv_id, state, failing = conversation_failing_map(payload)
    if state_path is None or conv_id is None or not failing:
        return {}

    remaining: dict[str, str] = {}
    blocks: list[str] = []
    for raw_file in sorted(failing):
        file_path = Path(raw_file)
        workspace_root = Path(failing[raw_file])
        if (
            not file_path.is_file()
            or not is_inside(file_path, workspace_root)
            or not has_markdownlint_config(file_path, workspace_root)
        ):
            continue

        code, output = lint_fn(file_path, workspace_root)
        if code == 0:
            continue

        remaining[raw_file] = failing[raw_file]
        rel_path = _relative_display(file_path, workspace_root)
        detail = output or f"markdownlint-cli2 exited with status {code}."
        blocks.append(f"{rel_path}:\n{detail}")

    sync_remaining(state_path, conv_id, state, failing, remaining)
    if not blocks:
        return {}
    return {
        "decision": "continue",
        "reason": (
            "Markdown lint violations remain in edited file(s). "
            + "Fix them before finishing:\n\n"
            + "\n\n".join(blocks)
        ),
    }


def handle_hook_event(
    payload: Mapping[str, object],
    *,
    lint_fn: LintRunner = lint_markdown_file,
    fix_fn: LintRunner | None = None,
) -> dict[str, object]:
    """Dispatch an Antigravity lifecycle hook payload."""
    event = payload.get("hookEventName")
    if event == "PostToolUse":
        return handle_post_tool_use(payload, lint_fn=lint_fn, fix_fn=fix_fn)
    if event == "Stop":
        return handle_stop(payload, lint_fn=lint_fn)
    return {}


def _decode_payload_object(raw: str) -> dict[str, object] | None:
    if not raw:
        return None
    try:
        payload: object = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    return {str(k): v for k, v in cast(dict[object, object], payload).items()}


def main(stdin: TextIO | None = None, stdout: TextIO | None = None) -> int:
    """Read a hook JSON payload from stdin and emit a JSON response on stdout."""
    in_stream = stdin if stdin is not None else sys.stdin
    out_stream = stdout if stdout is not None else sys.stdout
    payload = _decode_payload_object(in_stream.read().strip())
    result = handle_hook_event(payload) if payload is not None else {}
    _ = out_stream.write(json.dumps(result) + "\n")
    return 0


__all__ = [
    "STATE_FILENAME", "extract_edited_path", "find_matching_workspace",
    "handle_hook_event", "handle_post_tool_use", "handle_stop",
    "has_markdownlint_config", "is_autofix_enabled", "is_inside",
    "is_markdown_path", "lint_markdown_file", "main",
]


if __name__ == "__main__":
    raise SystemExit(main())
