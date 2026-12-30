"""Workspace matching, scratch-state tracking, and raw git helpers for static-guard."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
import json
import os
from pathlib import Path
import subprocess
from typing import Any, cast

from agent_kit_common import resolve_git_binary


PATH_ARG_KEYS = ("Path", "TargetFile", "path", "target_file", "file_path")
STATE_FILENAME = ".static_guard_state.json"

GitRawRunner = Callable[[list[str], Path], tuple[int, str]]


def opt_str(value: object) -> str | None:
    """Return value if it is a str, else None."""
    return value if isinstance(value, str) else None


def opt_str_list(value: object) -> tuple[str, ...]:
    """Return string items if value is a list, else an empty tuple."""
    if not isinstance(value, list):
        return ()
    return tuple(item for item in cast(list[object], value) if isinstance(item, str))


def _non_empty_str(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _resolve_raw_path(raw_path: str, cwd: str | None) -> Path | None:
    candidate = Path(os.path.expanduser(raw_path))
    if not candidate.is_absolute():
        if not isinstance(cwd, str) or not cwd.strip():
            return None
        candidate = Path(os.path.expanduser(cwd.strip())) / candidate
    try:
        return candidate.resolve()
    except OSError:
        return None


def extract_edited_path(
    tool_call: Mapping[str, Any], cwd: str | None
) -> Path | None:
    """Extract and resolve the target file path from a tool call payload."""
    args = tool_call.get("args")
    if not isinstance(args, Mapping):
        return None
    args_map = cast(Mapping[str, Any], args)
    for key in PATH_ARG_KEYS:
        val = _non_empty_str(args_map.get(key))
        if val is not None:
            return _resolve_raw_path(val, cwd)
    return None


def is_inside(path: Path, parent: Path) -> bool:
    """Return True if path resolves inside parent (inclusive)."""
    try:
        return path.resolve().is_relative_to(parent.resolve())
    except OSError:
        return False


def _workspace_candidates(
    workspace_paths: Sequence[str], cwd: str | None
) -> list[Path]:
    candidates = [
        Path(os.path.expanduser(raw.strip()))
        for raw in workspace_paths
        if raw.strip()
    ]
    cwd_clean = _non_empty_str(cwd)
    if not candidates and cwd_clean is not None:
        candidates.append(Path(os.path.expanduser(cwd_clean)))
    return candidates


def find_matching_workspace(
    path: Path,
    workspace_paths: Sequence[str],
    artifact_dir: str | None,
    cwd: str | None = None,
) -> Path | None:
    """Return the deepest workspace root containing path, excluding artifacts."""
    art_clean = _non_empty_str(artifact_dir)
    if art_clean is not None and is_inside(path, Path(os.path.expanduser(art_clean))):
        return None
    matches: list[Path] = []
    for root in _workspace_candidates(workspace_paths, cwd):
        if is_inside(path, root):
            try:
                matches.append(root.resolve())
            except OSError:
                continue
    return max(matches, key=lambda p: len(p.parts)) if matches else None


def _run_git_raw(args: list[str], cwd: Path) -> tuple[int, str]:
    proc = subprocess.run(
        [resolve_git_binary(), *args],
        cwd=cwd,
        text=True,
        capture_output=True,
        check=False,
    )
    return proc.returncode, proc.stdout


def read_git_baseline(
    workspace_root: Path, rel_path: str, *, git_raw_runner: GitRawRunner = _run_git_raw
) -> str | None:
    """Return exact HEAD contents of rel_path, or None if missing/untracked."""
    code, stdout = git_raw_runner(["show", f"HEAD:{rel_path}"], workspace_root)
    return stdout if code == 0 else None


def read_git_diff(
    workspace_root: Path, rel_path: str, *, git_raw_runner: GitRawRunner = _run_git_raw
) -> str | None:
    """Return zero-context unified diff against HEAD, or None if unavailable."""
    code, stdout = git_raw_runner(
        ["diff", "-U0", "HEAD", "--", rel_path], workspace_root
    )
    return stdout if code == 0 else None


def _parse_porcelain_z_paths(raw: str) -> list[str]:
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
        if status not in {"D ", " D", "DD"} and path:
            paths.append(path)
    return paths


def collect_changed_files(
    repo_root: Path,
    excluded_suffixes: frozenset[str],
    *,
    git_raw_runner: GitRawRunner = _run_git_raw,
) -> list[Path]:
    """Return sorted existing changed/untracked non-binary files."""
    resolved_repo = repo_root.resolve()
    code, stdout = git_raw_runner(
        ["status", "--porcelain", "-z", "-uall"], resolved_repo
    )
    if code != 0:
        return []
    found: set[Path] = set()
    for rel in _parse_porcelain_z_paths(stdout):
        candidate = (resolved_repo / rel).resolve()
        if (
            candidate.suffix.lower() not in excluded_suffixes
            and "__pycache__" not in candidate.parts
            and candidate.is_file()
            and is_inside(candidate, resolved_repo)
        ):
            found.add(candidate)
    return sorted(found)


def _state_file_path(artifact_dir: Any) -> Path | None:
    art_clean = _non_empty_str(artifact_dir)
    if art_clean is None:
        return None
    return Path(os.path.expanduser(art_clean)) / "scratch" / STATE_FILENAME


def _load_state(state_path: Path) -> dict[str, Any]:
    if not state_path.is_file():
        return {}
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return cast(dict[str, Any], data) if isinstance(data, dict) else {}


def _save_state(state_path: Path, state: Mapping[str, Any]) -> None:
    cleaned: dict[str, dict[str, dict[str, str]]] = {}
    for cid, entry in state.items():
        failing = _extract_failing(entry)
        if failing:
            cleaned[cid] = {"failing": failing}
    try:
        if not cleaned:
            state_path.unlink(missing_ok=True)
            return
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(cleaned, indent=2) + "\n", encoding="utf-8")
    except OSError:
        return


def _extract_failing(entry: object) -> dict[str, str]:
    raw = cast(dict[str, Any], entry).get("failing") if isinstance(entry, dict) else None
    if not isinstance(raw, dict):
        return {}
    return {
        k: v
        for k, v in cast(dict[object, object], raw).items()
        if isinstance(k, str) and isinstance(v, str)
    }


def conversation_failing_map(
    payload: Mapping[str, Any],
) -> tuple[Path | None, str | None, dict[str, Any], dict[str, str]]:
    """Load the tracked failing-files map for the payload's conversation."""
    state_path = _state_file_path(payload.get("artifactDirectoryPath"))
    conv_id = _non_empty_str(payload.get("conversationId"))
    if state_path is None or conv_id is None:
        return None, None, {}, {}
    state = _load_state(state_path)
    return state_path, conv_id, state, _extract_failing(state.get(conv_id))


def update_failing(
    payload: Mapping[str, Any], file_path: Path, workspace_root: Path | None
) -> None:
    """Record or clear a tracked failing file for the payload's conversation."""
    state_path, conv_id, state, failing = conversation_failing_map(payload)
    if state_path is None or conv_id is None:
        return
    key = str(file_path.resolve())
    if workspace_root is not None:
        failing[key] = str(workspace_root.resolve())
    elif key not in failing:
        return
    else:
        failing.pop(key, None)
    state[conv_id] = {"failing": failing} if failing else {}
    _save_state(state_path, state)


def sync_remaining_state(
    state_path: Path,
    conv_id: str,
    state: dict[str, Any],
    failing: dict[str, str],
    remaining: dict[str, str],
) -> None:
    """Persist updated failing-files map when Stop re-check changed entries."""
    if remaining == failing:
        return
    state[conv_id] = {"failing": remaining} if remaining else {}
    _save_state(state_path, state)
