#!/usr/bin/env python3
"""Antigravity PostToolUse and Stop hook enforcing markdownlint-cli2 on .md edits."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any, TextIO

sys.dont_write_bytecode = True

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
_LIB_DIR = PLUGIN_ROOT / "lib"
if _LIB_DIR.is_dir() and str(_LIB_DIR) not in sys.path:
    sys.path.insert(0, str(_LIB_DIR))

from agent_kit_common import resolve_markdownlint_binary  # noqa: E402


MARKDOWN_SUFFIXES = (".md", ".markdown")
MARKDOWNLINT_CONFIG_NAMES = (
    ".markdownlint.json",
    ".markdownlint.jsonc",
    ".markdownlint.yaml",
    ".markdownlint.yml",
    ".markdownlint-cli2.jsonc",
    ".markdownlint-cli2.yaml",
    ".markdownlint-cli2.cjs",
    ".markdownlint-cli2.mjs",
)
PATH_ARG_KEYS = ("Path", "TargetFile", "path", "target_file", "file_path")
STATE_FILENAME = ".markdown_lint_state.json"

LintRunner = Callable[[Path, Path], tuple[int, str]]


def extract_edited_path(
    tool_call: Mapping[str, Any], cwd: str | None
) -> Path | None:
    """Extract and resolve the target file path from a tool call payload."""
    args = tool_call.get("args")
    if not isinstance(args, Mapping):
        return None

    raw_path = ""
    for key in PATH_ARG_KEYS:
        val = args.get(key)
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

    candidates: list[Path] = []
    if isinstance(workspace_paths, Sequence) and not isinstance(
        workspace_paths, (str, bytes)
    ):
        for raw in workspace_paths:
            if isinstance(raw, str) and raw.strip():
                candidates.append(Path(os.path.expanduser(raw.strip())))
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


def lint_markdown_file(
    file_path: Path,
    workspace_root: Path,
    *,
    binary_resolver: Callable[[], str | None] = resolve_markdownlint_binary,
    runner: Callable[..., Any] = subprocess.run,
) -> tuple[int, str]:
    """Run markdownlint-cli2 from workspace_root on the relative file path."""
    binary = binary_resolver()
    if not binary:
        return 0, ""

    resolved_root = workspace_root.resolve()
    rel = file_path.resolve().relative_to(resolved_root).as_posix()
    proc = runner(
        [binary, rel],
        cwd=resolved_root,
        text=True,
        capture_output=True,
        check=False,
    )
    combined = "\n".join(
        part for part in (proc.stdout.strip(), proc.stderr.strip()) if part
    )
    return proc.returncode, combined


def _state_file_path(artifact_dir: Any) -> Path | None:
    if not isinstance(artifact_dir, str) or not artifact_dir.strip():
        return None
    return Path(os.path.expanduser(artifact_dir.strip())) / "scratch" / STATE_FILENAME


def _load_state(state_path: Path) -> dict[str, Any]:
    if not state_path.is_file():
        return {}
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_state(state_path: Path, state: Mapping[str, Any]) -> None:
    cleaned: dict[str, Any] = {}
    for conv_id, entry in state.items():
        if isinstance(conv_id, str) and isinstance(entry, dict):
            failing = entry.get("failing")
            if isinstance(failing, dict) and failing:
                cleaned[conv_id] = {"failing": dict(failing)}

    try:
        if not cleaned:
            if state_path.exists():
                state_path.unlink()
            return
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(
            json.dumps(cleaned, indent=2) + "\n", encoding="utf-8"
        )
    except OSError:
        return


def _conversation_failing_map(
    payload: Mapping[str, Any],
) -> tuple[Path | None, str | None, dict[str, Any], dict[str, str]]:
    state_path = _state_file_path(payload.get("artifactDirectoryPath"))
    conv_id = payload.get("conversationId")
    if state_path is None or not isinstance(conv_id, str) or not conv_id.strip():
        return None, None, {}, {}

    state = _load_state(state_path)
    entry = state.get(conv_id)
    failing: dict[str, str] = {}
    if isinstance(entry, dict) and isinstance(entry.get("failing"), dict):
        for file_key, root_val in entry["failing"].items():
            if isinstance(file_key, str) and isinstance(root_val, str):
                failing[file_key] = root_val
    return state_path, conv_id, state, failing


def _record_failing(
    payload: Mapping[str, Any], file_path: Path, workspace_root: Path
) -> None:
    state_path, conv_id, state, failing = _conversation_failing_map(payload)
    if state_path is None or conv_id is None:
        return
    failing[str(file_path.resolve())] = str(workspace_root.resolve())
    state[conv_id] = {"failing": failing}
    _save_state(state_path, state)


def _clear_failing(payload: Mapping[str, Any], file_path: Path) -> None:
    state_path, conv_id, state, failing = _conversation_failing_map(payload)
    if state_path is None or conv_id is None:
        return
    key = str(file_path.resolve())
    if key not in failing:
        return
    failing.pop(key, None)
    if failing:
        state[conv_id] = {"failing": failing}
    else:
        state.pop(conv_id, None)
    _save_state(state_path, state)


def _relative_display(file_path: Path, workspace_root: Path) -> str:
    try:
        return file_path.resolve().relative_to(workspace_root.resolve()).as_posix()
    except (OSError, ValueError):
        return str(file_path)


def handle_post_tool_use(
    payload: Mapping[str, Any], *, lint_fn: LintRunner = lint_markdown_file
) -> dict[str, Any]:
    """Handle PostToolUse hook event for Markdown file edits."""
    if payload.get("error"):
        return {}

    tool_call = payload.get("toolCall")
    if not isinstance(tool_call, Mapping):
        return {}

    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else None
    file_path = extract_edited_path(tool_call, cwd)
    if file_path is None or not is_markdown_path(file_path) or not file_path.is_file():
        return {}

    raw_workspaces = payload.get("workspacePaths")
    workspaces: Sequence[str] = (
        raw_workspaces if isinstance(raw_workspaces, list) else []
    )
    artifact_dir = (
        payload.get("artifactDirectoryPath")
        if isinstance(payload.get("artifactDirectoryPath"), str)
        else None
    )
    workspace_root = find_matching_workspace(file_path, workspaces, artifact_dir, cwd)
    if workspace_root is None or not has_markdownlint_config(file_path, workspace_root):
        return {}

    code, output = lint_fn(file_path, workspace_root)
    if code == 0:
        _clear_failing(payload, file_path)
        return {}

    _record_failing(payload, file_path, workspace_root)
    rel_path = _relative_display(file_path, workspace_root)
    detail = output or f"markdownlint-cli2 exited with status {code}."
    return {
        "overwriteResult": (
            f"Edit saved to {rel_path}, but markdownlint-cli2 reported "
            f"violations that must be fixed:\n\n{detail}"
        )
    }


def handle_stop(
    payload: Mapping[str, Any], *, lint_fn: LintRunner = lint_markdown_file
) -> dict[str, Any]:
    """Handle Stop hook event by re-checking tracked failing Markdown files."""
    if payload.get("terminationReason") != "NO_TOOL_CALL":
        return {}
    if payload.get("continuationActive"):
        return {}

    state_path, conv_id, state, failing = _conversation_failing_map(payload)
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

    if remaining != failing:
        if remaining:
            state[conv_id] = {"failing": remaining}
        else:
            state.pop(conv_id, None)
        _save_state(state_path, state)

    if not blocks:
        return {}
    return {
        "decision": "continue",
        "reason": (
            "Markdown lint violations remain in edited file(s). "
            "Fix them before finishing:\n\n" + "\n\n".join(blocks)
        ),
    }


def handle_hook_event(
    payload: Mapping[str, Any], *, lint_fn: LintRunner = lint_markdown_file
) -> dict[str, Any]:
    """Dispatch an Antigravity lifecycle hook payload."""
    event = payload.get("hookEventName")
    if event == "PostToolUse":
        return handle_post_tool_use(payload, lint_fn=lint_fn)
    if event == "Stop":
        return handle_stop(payload, lint_fn=lint_fn)
    return {}


def main(
    stdin: TextIO | None = None, stdout: TextIO | None = None
) -> int:
    """Read a hook JSON payload from stdin and emit a JSON response on stdout."""
    in_stream = stdin if stdin is not None else sys.stdin
    out_stream = stdout if stdout is not None else sys.stdout

    raw = in_stream.read().strip()
    result: dict[str, Any] = {}
    if raw:
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, dict):
            result = handle_hook_event(payload)

    out_stream.write(json.dumps(result) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
