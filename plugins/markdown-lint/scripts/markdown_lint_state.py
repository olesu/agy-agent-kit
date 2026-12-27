"""Scratch-state persistence for tracking failing Markdown files across hook events."""

from __future__ import annotations

from collections.abc import Mapping
import json
import os
from pathlib import Path
from typing import cast


STATE_FILENAME = ".markdown_lint_state.json"


def _state_file_path(artifact_dir: object) -> Path | None:
    if not isinstance(artifact_dir, str) or not artifact_dir.strip():
        return None
    return Path(os.path.expanduser(artifact_dir.strip())) / "scratch" / STATE_FILENAME


def _load_state(state_path: Path) -> dict[str, object]:
    if not state_path.is_file():
        return {}
    try:
        data: object = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): v for k, v in cast(dict[object, object], data).items()}


def _extract_failing_dict(entry: object) -> dict[str, str]:
    if not isinstance(entry, dict):
        return {}
    raw_failing = cast(dict[object, object], entry).get("failing")
    if not isinstance(raw_failing, dict):
        return {}
    return {
        k: v
        for k, v in cast(dict[object, object], raw_failing).items()
        if isinstance(k, str) and isinstance(v, str)
    }


def _save_state(state_path: Path, state: Mapping[str, object]) -> None:
    cleaned = {
        conv_id: {"failing": failing}
        for conv_id, entry in state.items()
        if (failing := _extract_failing_dict(entry))
    }

    try:
        if not cleaned:
            if state_path.exists():
                state_path.unlink()
            return
        state_path.parent.mkdir(parents=True, exist_ok=True)
        _ = state_path.write_text(json.dumps(cleaned, indent=2) + "\n", encoding="utf-8")
    except OSError:
        return


def conversation_failing_map(
    payload: Mapping[str, object],
) -> tuple[Path | None, str | None, dict[str, object], dict[str, str]]:
    """Return (state_path, conversation_id, full_state, failing_files_map)."""
    state_path = _state_file_path(payload.get("artifactDirectoryPath"))
    conv_id = payload.get("conversationId")
    if state_path is None or not isinstance(conv_id, str) or not conv_id.strip():
        return None, None, {}, {}

    state = _load_state(state_path)
    return state_path, conv_id, state, _extract_failing_dict(state.get(conv_id))


def record_failing(
    payload: Mapping[str, object], file_path: Path, workspace_root: Path
) -> None:
    """Record file_path as failing markdownlint for the current conversation."""
    state_path, conv_id, state, failing = conversation_failing_map(payload)
    if state_path is None or conv_id is None:
        return
    failing[str(file_path.resolve())] = str(workspace_root.resolve())
    state[conv_id] = {"failing": failing}
    _save_state(state_path, state)


def clear_failing(payload: Mapping[str, object], file_path: Path) -> None:
    """Remove file_path from tracked failing files for the current conversation."""
    state_path, conv_id, state, failing = conversation_failing_map(payload)
    if state_path is None or conv_id is None:
        return
    key = str(file_path.resolve())
    if key not in failing:
        return
    _ = failing.pop(key, None)
    if failing:
        state[conv_id] = {"failing": failing}
    else:
        _ = state.pop(conv_id, None)
    _save_state(state_path, state)


def sync_remaining(
    state_path: Path,
    conv_id: str,
    state: dict[str, object],
    failing: Mapping[str, str],
    remaining: dict[str, str],
) -> None:
    """Persist updated failing map only when it changed."""
    if remaining == failing:
        return
    if remaining:
        state[conv_id] = {"failing": remaining}
    else:
        _ = state.pop(conv_id, None)
    _save_state(state_path, state)


__all__ = [
    "STATE_FILENAME",
    "clear_failing",
    "conversation_failing_map",
    "record_failing",
    "sync_remaining",
]
