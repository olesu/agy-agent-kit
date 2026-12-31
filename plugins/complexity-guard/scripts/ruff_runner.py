"""Optional Ruff runner for diff-filtered Python complexity rules."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any, cast

from complexity_models import Violation


HOMEBREW_RUFF = Path("/opt/homebrew/bin/ruff")
RUFF_RULES = "PLR0912,PLR0911,PLR0915"


def _is_executable_file(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


def resolve_ruff_binary(
    workspace_root: Path | None = None, homebrew_bin: Path = HOMEBREW_RUFF
) -> str | None:
    """Resolve ruff from workspace .venv/bin, PATH, or Homebrew fallback."""
    venv_ruff = workspace_root / ".venv" / "bin" / "ruff" if workspace_root else None
    if venv_ruff is not None and _is_executable_file(venv_ruff):
        return str(venv_ruff)
    return shutil.which("ruff") or (str(homebrew_bin) if _is_executable_file(homebrew_bin) else None)


def _pick_ruff_binary(
    binary_resolver: Callable[[], str | None] | None, workspace_root: Path
) -> str | None:
    return binary_resolver() if binary_resolver is not None else resolve_ruff_binary(workspace_root)


def _run_ruff_json(
    binary: str,
    source: str,
    rel_path: str,
    workspace_root: Path,
    runner: Callable[..., Any],
) -> list[dict[str, Any]]:
    proc = runner(
        [
            binary,
            "check",
            "--select",
            RUFF_RULES,
            "--output-format",
            "json",
            "--stdin-filename",
            rel_path,
            "-",
        ],
        input=source,
        cwd=workspace_root,
        text=True,
        capture_output=True,
        check=False,
    )
    stdout = getattr(proc, "stdout", "")
    if not isinstance(stdout, str) or not stdout.strip():
        return []
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    return _filter_dict_entries(cast(list[object], data))


def _filter_dict_entries(entries: list[object]) -> list[dict[str, Any]]:
    return [cast(dict[str, Any], item) for item in entries if isinstance(item, dict)]


def _diag_key(entry: dict[str, Any]) -> tuple[str, str]:
    code = str(entry.get("code") or "")
    message = str(entry.get("message") or "")
    return (code, message)


def _diag_line(entry: dict[str, Any]) -> int:
    loc = entry.get("location")
    if isinstance(loc, dict):
        row = cast(dict[str, Any], loc).get("row")
        if isinstance(row, int):
            return row
    return 1


def _filter_new_diagnostics(
    current: list[dict[str, Any]],
    baseline: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    remaining = Counter(_diag_key(entry) for entry in baseline)
    fresh: list[dict[str, Any]] = []
    for entry in current:
        key = _diag_key(entry)
        if remaining[key] > 0:
            remaining[key] -= 1
            continue
        fresh.append(entry)
    return fresh


def run_ruff_complexity(
    current_source: str,
    baseline_source: str | None,
    rel_path: str,
    workspace_root: Path,
    *,
    max_cc: int,
    binary_resolver: Callable[[], str | None] | None = None,
    runner: Callable[..., Any] = subprocess.run,
) -> tuple[Violation, ...]:
    """Run Ruff PLR complexity checks and return only newly introduced violations."""
    del max_cc
    binary = _pick_ruff_binary(binary_resolver, workspace_root)
    if not binary:
        return ()

    current_diags = _run_ruff_json(binary, current_source, rel_path, workspace_root, runner)
    if not current_diags:
        return ()
    baseline_diags = (
        _run_ruff_json(binary, baseline_source, rel_path, workspace_root, runner)
        if baseline_source is not None
        else []
    )
    fresh = _filter_new_diagnostics(current_diags, baseline_diags)
    return tuple(
        Violation(
            kind="ruff",
            symbol=str(entry.get("code") or "ruff"),
            line=_diag_line(entry),
            message=str(entry.get("message") or "Ruff complexity violation."),
        )
        for entry in fresh
    )
