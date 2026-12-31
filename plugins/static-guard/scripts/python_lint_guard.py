"""Python static analysis guard: ruff bug/safety checks, optional pyright, type-ignore block."""

from __future__ import annotations

from collections.abc import Callable
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tokenize
from typing import Any, cast

from guard_models import (
    Finding,
    StaticGuardPolicy,
    filter_new_findings,
    parse_added_line_numbers,
)


HOMEBREW_RUFF = Path("/opt/homebrew/bin/ruff")
HOMEBREW_PYRIGHT = Path("/opt/homebrew/bin/pyright")
_TYPE_IGNORE_RE = re.compile(r"#\s*(type|pyright):\s*ignore\b", re.IGNORECASE)


def _resolve_python_tool(
    name: str, workspace_root: Path | None, homebrew_bin: Path
) -> str | None:
    if workspace_root is not None:
        venv_bin = workspace_root / ".venv" / "bin" / name
        if venv_bin.is_file() and os.access(venv_bin, os.X_OK):
            return str(venv_bin)
    found = shutil.which(name)
    if found:
        return found
    if homebrew_bin.is_file() and os.access(homebrew_bin, os.X_OK):
        return str(homebrew_bin)
    return None


def resolve_ruff_binary(
    workspace_root: Path | None = None, homebrew_bin: Path = HOMEBREW_RUFF
) -> str | None:
    """Resolve ruff from workspace .venv/bin, PATH, or Homebrew fallback."""
    return _resolve_python_tool("ruff", workspace_root, homebrew_bin)


def resolve_pyright_binary(
    workspace_root: Path | None = None, homebrew_bin: Path = HOMEBREW_PYRIGHT
) -> str | None:
    """Resolve pyright from workspace .venv/bin, PATH, or Homebrew fallback."""
    return _resolve_python_tool("pyright", workspace_root, homebrew_bin)


def _pick_binary(
    resolver: Callable[[], str | None] | None,
    default: Callable[[Path], str | None],
    workspace_root: Path,
) -> str | None:
    return resolver() if resolver is not None else default(workspace_root)


def _run_ruff_json(
    binary: str,
    select: str,
    source: str,
    rel_path: str,
    workspace_root: Path,
    runner: Callable[..., Any],
) -> list[Finding]:
    proc = runner(
        [
            binary,
            "check",
            "--select",
            select,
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
        entries = json.loads(stdout)
    except json.JSONDecodeError:
        return []
    if not isinstance(entries, list):
        return []
    return _ruff_entries_to_findings(cast(list[object], entries))


def _ruff_entries_to_findings(entries: list[object]) -> list[Finding]:
    findings: list[Finding] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        entry_map = cast(dict[str, Any], entry)
        loc = entry_map.get("location")
        line = (
            cast(dict[str, Any], loc)["row"]
            if isinstance(loc, dict) and isinstance(cast(dict[str, Any], loc).get("row"), int)
            else 1
        )
        code = str(entry_map.get("code") or "ruff")
        message = str(entry_map.get("message") or "Ruff violation.")
        findings.append(Finding(guard="ruff", line=line, code=code, message=message))
    return findings


def _parse_pyright_findings(raw_json: str, added_lines: set[int] | None) -> tuple[Finding, ...]:
    try:
        data = json.loads(raw_json)
    except json.JSONDecodeError:
        return ()
    diags = cast(dict[str, Any], data).get("generalDiagnostics") if isinstance(data, dict) else None
    if not isinstance(diags, list):
        return ()
    findings: list[Finding] = []
    for diag in cast(list[object], diags):
        finding = _pyright_diag_to_finding(diag, added_lines)
        if finding is not None:
            findings.append(finding)
    return tuple(findings)


def _pyright_line_number(diag: dict[str, Any]) -> int:
    range_info = diag.get("range")
    start = cast(dict[str, Any], range_info).get("start") if isinstance(range_info, dict) else None
    line_zero = cast(dict[str, Any], start).get("line") if isinstance(start, dict) else None
    return line_zero + 1 if isinstance(line_zero, int) else 1


def _pyright_diag_to_finding(diag: object, added_lines: set[int] | None) -> Finding | None:
    if not isinstance(diag, dict):
        return None
    diag_map = cast(dict[str, Any], diag)
    if diag_map.get("severity") != "error":
        return None
    line = _pyright_line_number(diag_map)
    if added_lines is not None and line not in added_lines:
        return None
    rule = diag_map.get("rule")
    code = str(rule) if isinstance(rule, str) and rule else "error"
    msg = str(diag_map.get("message") or "Pyright error.")
    return Finding(guard="pyright", line=line, code=code, message=msg)


def _run_pyright(
    binary: str,
    rel_path: str,
    workspace_root: Path,
    added_lines: set[int] | None,
    runner: Callable[..., Any],
) -> tuple[Finding, ...]:
    proc = runner(
        [binary, "--outputjson", rel_path],
        cwd=workspace_root,
        text=True,
        capture_output=True,
        check=False,
    )
    stdout = getattr(proc, "stdout", "")
    if not isinstance(stdout, str) or not stdout.strip():
        return ()
    return _parse_pyright_findings(stdout, added_lines)


def _find_type_ignores(
    current_source: str, added_lines: set[int] | None
) -> tuple[Finding, ...]:
    hits: list[Finding] = []
    try:
        tokens = tokenize.generate_tokens(io.StringIO(current_source).readline)
        for tok in tokens:
            if tok.type != tokenize.COMMENT:
                continue
            line_no = tok.start[0]
            if added_lines is not None and line_no not in added_lines:
                continue
            if _TYPE_IGNORE_RE.search(tok.string):
                hits.append(
                    Finding(
                        guard="python",
                        line=line_no,
                        code="type-ignore",
                        message=f"Added inline suppression is blocked: {tok.string.strip()}",
                    )
                )
    except (tokenize.TokenError, IndentationError):
        return ()
    return tuple(hits)


def check_python_file(
    rel_path: str,
    workspace_root: Path,
    current_source: str,
    baseline_source: str | None,
    diff_text: str | None,
    policy: StaticGuardPolicy,
    *,
    ruff_resolver: Callable[[], str | None] | None = None,
    pyright_resolver: Callable[[], str | None] | None = None,
    runner: Callable[..., Any] = subprocess.run,
) -> tuple[Finding, ...]:
    """Run diff-filtered ruff, optional pyright, and inline type-ignore checks."""
    findings: list[Finding] = []
    added_lines = parse_added_line_numbers(diff_text) if diff_text is not None else None

    if policy.python_lint_guard:
        ruff_bin = _pick_binary(ruff_resolver, resolve_ruff_binary, workspace_root)
        if ruff_bin is not None:
            current_ruff = _run_ruff_json(
                ruff_bin, policy.python_ruff_select, current_source, rel_path, workspace_root, runner
            )
            base_ruff = (
                _run_ruff_json(
                    ruff_bin, policy.python_ruff_select, baseline_source, rel_path, workspace_root, runner
                )
                if baseline_source is not None
                else []
            )
            findings.extend(filter_new_findings(current_ruff, base_ruff))

    if policy.python_type_guard:
        pyright_bin = _pick_binary(pyright_resolver, resolve_pyright_binary, workspace_root)
        if pyright_bin is not None:
            findings.extend(_run_pyright(pyright_bin, rel_path, workspace_root, added_lines, runner))

    if policy.block_inline_disables:
        findings.extend(_find_type_ignores(current_source, added_lines))
    return tuple(findings)
