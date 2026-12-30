"""Shell script static analysis guard: bash -n, shellcheck, and disable blocking."""

from __future__ import annotations

from collections.abc import Callable
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any, cast

from guard_models import (
    Finding,
    StaticGuardPolicy,
    filter_new_findings,
    parse_added_line_numbers,
)


HOMEBREW_SHELLCHECK = Path("/opt/homebrew/bin/shellcheck")
_BASH_LINE_RE = re.compile(r": line (\d+):")
_DISABLE_RE = re.compile(r"^\s*#\s*shellcheck\s+disable=")


def resolve_shellcheck_binary(homebrew_bin: Path = HOMEBREW_SHELLCHECK) -> str | None:
    """Resolve shellcheck from PATH or Homebrew fallback."""
    binary = shutil.which("shellcheck")
    if binary:
        return binary
    if homebrew_bin.is_file() and os.access(homebrew_bin, os.X_OK):
        return str(homebrew_bin)
    return None


def resolve_bash_binary() -> str:
    """Resolve bash from PATH or macOS `/bin/bash`."""
    return shutil.which("bash") or "/bin/bash"


def _run_bash_syntax_check(
    file_path: Path, bash_bin: str, runner: Callable[..., Any]
) -> tuple[Finding, ...]:
    proc = runner(
        [bash_bin, "-n", str(file_path)],
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode == 0:
        return ()
    detail = (proc.stderr or proc.stdout or "syntax error").strip()
    match = _BASH_LINE_RE.search(detail)
    line = int(match.group(1)) if match else 1
    return (Finding(guard="shell", line=line, code="bash-n", message=detail),)


def _run_shellcheck_json(
    binary: str, source: str, runner: Callable[..., Any]
) -> list[Finding]:
    proc = runner(
        [binary, "--format=json", "-"],
        input=source,
        text=True,
        capture_output=True,
        check=False,
    )
    stdout = getattr(proc, "stdout", "")
    if not isinstance(stdout, str) or not stdout.strip():
        return []
    try:
        entries = json.loads(stdout)
    except json.JSONDecodeError:
        return []
    if not isinstance(entries, list):
        return []
    return _entries_to_findings(cast(list[object], entries))


def _entries_to_findings(entries: list[object]) -> list[Finding]:
    findings: list[Finding] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        entry_map = cast(dict[str, Any], entry)
        line = entry_map.get("line")
        code = entry_map.get("code")
        msg = entry_map.get("message")
        if isinstance(line, int) and isinstance(code, int) and isinstance(msg, str):
            findings.append(Finding(guard="shell", line=line, code=f"SC{code}", message=msg))
    return findings


def _find_added_disables(
    current_source: str, diff_text: str | None
) -> tuple[Finding, ...]:
    added = parse_added_line_numbers(diff_text) if diff_text is not None else None
    hits: list[Finding] = []
    for line_no, line in enumerate(current_source.splitlines(), start=1):
        if added is not None and line_no not in added:
            continue
        if _DISABLE_RE.match(line):
            hits.append(
                Finding(
                    guard="shell",
                    line=line_no,
                    code="shellcheck-disable",
                    message=f"Added inline suppression is blocked: {line.strip()}",
                )
            )
    return tuple(hits)


def check_shell_file(
    file_path: Path,
    current_source: str,
    baseline_source: str | None,
    diff_text: str | None,
    policy: StaticGuardPolicy,
    *,
    bash_resolver: Callable[[], str] = resolve_bash_binary,
    shellcheck_resolver: Callable[[], str | None] = resolve_shellcheck_binary,
    runner: Callable[..., Any] = subprocess.run,
) -> tuple[Finding, ...]:
    """Run bash -n, diff-filtered shellcheck, and inline-disable checks."""
    if not policy.shell_guard:
        return ()
    findings: list[Finding] = []
    findings.extend(_run_bash_syntax_check(file_path, bash_resolver(), runner))

    sc_bin = shellcheck_resolver()
    if sc_bin is not None:
        current_sc = _run_shellcheck_json(sc_bin, current_source, runner)
        baseline_sc = (
            _run_shellcheck_json(sc_bin, baseline_source, runner)
            if baseline_source is not None
            else []
        )
        findings.extend(filter_new_findings(current_sc, baseline_sc))

    if policy.block_inline_disables:
        findings.extend(_find_added_disables(current_source, diff_text))
    return tuple(findings)
