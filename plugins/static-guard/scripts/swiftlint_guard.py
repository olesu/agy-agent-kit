"""Config-driven SwiftLint edit-time static analysis guard."""

from __future__ import annotations

from collections.abc import Callable
import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any, cast

from guard_models import Finding, StaticGuardPolicy
from guard_state import is_inside


HOMEBREW_SWIFTLINT = Path("/opt/homebrew/bin/swiftlint")
DEFAULT_DEVELOPER_DIR = Path("/Applications/Xcode.app/Contents/Developer")
SWIFTLINT_CONFIG_NAMES = (".swiftlint.yml", ".swiftlint.yaml")


def resolve_swiftlint_binary(homebrew_bin: Path = HOMEBREW_SWIFTLINT) -> str | None:
    """Resolve swiftlint from PATH or Homebrew fallback."""
    binary = shutil.which("swiftlint")
    if binary:
        return binary
    if homebrew_bin.is_file() and os.access(homebrew_bin, os.X_OK):
        return str(homebrew_bin)
    return None


def has_swiftlint_config(file_path: Path, workspace_root: Path) -> bool:
    """Return True if a SwiftLint config exists between file_path and workspace_root."""
    try:
        resolved_root = workspace_root.resolve()
        current = file_path.resolve().parent
    except OSError:
        return False

    while is_inside(current, resolved_root):
        if any((current / name).is_file() for name in SWIFTLINT_CONFIG_NAMES):
            return True
        if current == resolved_root or current.parent == current:
            break
        current = current.parent
    return False


def _swiftlint_env() -> dict[str, str]:
    env = os.environ.copy()
    if not env.get("DEVELOPER_DIR") and DEFAULT_DEVELOPER_DIR.is_dir():
        env["DEVELOPER_DIR"] = str(DEFAULT_DEVELOPER_DIR)
    return env


def _parse_swiftlint_entries(raw_json: str) -> tuple[Finding, ...]:
    try:
        payload = json.loads(raw_json)
    except json.JSONDecodeError:
        return ()
    if not isinstance(payload, list):
        return ()
    findings: list[Finding] = []
    for entry in cast(list[object], payload):
        finding = _entry_to_finding(entry)
        if finding is not None:
            findings.append(finding)
    return tuple(findings)


def _entry_to_finding(entry: object) -> Finding | None:
    if not isinstance(entry, dict):
        return None
    entry_map = cast(dict[str, Any], entry)
    line = entry_map.get("line")
    rule_id = entry_map.get("rule_id")
    reason = entry_map.get("reason")
    if not isinstance(line, int) or not isinstance(reason, str):
        return None
    code = rule_id if isinstance(rule_id, str) and rule_id else "swiftlint"
    return Finding(guard="swiftlint", line=line, code=code, message=reason)


def check_swift_file(
    file_path: Path,
    workspace_root: Path,
    policy: StaticGuardPolicy,
    *,
    binary_resolver: Callable[[], str | None] = resolve_swiftlint_binary,
    runner: Callable[..., Any] = subprocess.run,
) -> tuple[Finding, ...]:
    """Run strict SwiftLint on a Swift file when workspace configures SwiftLint."""
    if not policy.swiftlint_guard:
        return ()
    if not has_swiftlint_config(file_path, workspace_root):
        return ()
    binary = binary_resolver()
    if binary is None:
        return ()

    resolved_root = workspace_root.resolve()
    rel = file_path.resolve().relative_to(resolved_root).as_posix()
    proc = runner(
        [
            binary,
            "lint",
            "--strict",
            "--quiet",
            "--no-cache",
            "--reporter",
            "json",
            rel,
        ],
        cwd=resolved_root,
        text=True,
        capture_output=True,
        check=False,
        env=_swiftlint_env(),
    )
    stdout = getattr(proc, "stdout", "")
    if not isinstance(stdout, str) or not stdout.strip():
        return ()
    return _parse_swiftlint_entries(stdout)
