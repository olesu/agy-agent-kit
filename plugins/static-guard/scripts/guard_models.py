"""Data models, policy loading, diff parsing, and formatting for static-guard."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import re
from typing import Any


_HUNK_HEADER_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
DEFAULT_RUFF_SELECT = "F,B,BLE,S110,S112,E722"
DEFAULT_CLONE_EXCLUDE_GLOBS: tuple[str, ...] = (
    "**/vendor/**",
    "**/vendored/**",
    "plugins/*/lib/**",
)


@dataclass(frozen=True, slots=True)
class Finding:
    """A single static analysis finding emitted by one guard."""

    guard: str
    line: int
    code: str
    message: str
    blocking: bool = True


@dataclass(frozen=True, slots=True)
class FileReport:
    """Aggregated static-guard findings for a single source file."""

    rel_path: str
    findings: tuple[Finding, ...]

    @property
    def blocking_findings(self) -> tuple[Finding, ...]:
        """Return only findings that block Stop and CLI exit codes."""
        return tuple(item for item in self.findings if item.blocking)


@dataclass(frozen=True, slots=True)
class StaticGuardPolicy:
    """Effective static-guard policy resolved from defaults and project config."""

    enabled: bool = True
    shell_guard: bool = True
    swiftlint_guard: bool = True
    python_lint_guard: bool = True
    python_type_guard: bool = True
    test_integrity_guard: bool = True
    secret_guard: bool = True
    config_tamper_guard: bool = True
    clone_guard: bool = True
    clone_min_lines: int = 12
    clone_exclude_globs: tuple[str, ...] = DEFAULT_CLONE_EXCLUDE_GLOBS
    python_ruff_select: str = DEFAULT_RUFF_SELECT
    block_inline_disables: bool = True


_BOOL_FIELDS: tuple[str, ...] = (
    "enabled",
    "shell_guard",
    "swiftlint_guard",
    "python_lint_guard",
    "python_type_guard",
    "test_integrity_guard",
    "secret_guard",
    "config_tamper_guard",
    "clone_guard",
    "block_inline_disables",
)


def _parse_bool(raw: Mapping[str, Any], key: str, default: bool) -> bool:
    if key not in raw:
        return default
    val = raw[key]
    if not isinstance(val, bool):
        raise ValueError(f"static_guard.{key} must be a boolean")
    return val


def _parse_str(raw: Mapping[str, Any], key: str, default: str) -> str:
    if key not in raw:
        return default
    val = raw[key]
    if not isinstance(val, str) or not val.strip():
        raise ValueError(f"static_guard.{key} must be a non-empty string")
    return val.strip()


def _parse_int(raw: Mapping[str, Any], key: str, default: int, *, minimum: int = 1) -> int:
    if key not in raw:
        return default
    val = raw[key]
    if isinstance(val, bool) or not isinstance(val, int) or val < minimum:
        raise ValueError(f"static_guard.{key} must be an integer >= {minimum}")
    return val


def _parse_globs(
    raw: Mapping[str, Any], key: str, default: tuple[str, ...]
) -> tuple[str, ...]:
    if key not in raw:
        return default
    val = raw[key]
    if not isinstance(val, list) or not all(
        isinstance(p, str) and p.strip() for p in val
    ):
        raise ValueError(f"static_guard.{key} must be a list of non-empty strings")
    return tuple(p.strip() for p in val)


def load_policy(repo_config: Mapping[str, Any]) -> StaticGuardPolicy:
    """Load StaticGuardPolicy from `.agents/project.json` `static_guard` section."""
    defaults = StaticGuardPolicy()
    raw = repo_config.get("static_guard")
    if raw is None:
        return defaults
    if not isinstance(raw, Mapping):
        raise ValueError("static_guard config must be a JSON object")

    bool_kwargs = {
        key: _parse_bool(raw, key, getattr(defaults, key)) for key in _BOOL_FIELDS
    }
    ruff_select = _parse_str(raw, "python_ruff_select", defaults.python_ruff_select)
    clone_min = _parse_int(raw, "clone_min_lines", defaults.clone_min_lines, minimum=4)
    clone_excludes = _parse_globs(
        raw, "clone_exclude_globs", defaults.clone_exclude_globs
    )
    return StaticGuardPolicy(
        python_ruff_select=ruff_select,
        clone_min_lines=clone_min,
        clone_exclude_globs=clone_excludes,
        **bool_kwargs,
    )


def parse_added_line_numbers(diff_text: str) -> set[int]:
    """Parse added/modified new-file line numbers from unified diff text."""
    added: set[int] = set()
    new_line = 0
    for line in diff_text.splitlines():
        match = _HUNK_HEADER_RE.match(line)
        if match:
            new_line = int(match.group(1))
            continue
        if line.startswith("+++") or line.startswith("---"):
            continue
        if line.startswith("+"):
            added.add(new_line)
            new_line += 1
        elif not line.startswith("-"):
            new_line += 1
    return added


def filter_new_findings(
    current: Sequence[Finding],
    baseline: Sequence[Finding],
) -> tuple[Finding, ...]:
    """Subtract matching baseline findings so untouched legacy issues stay silent."""
    remaining = Counter((f.guard, f.code, f.message) for f in baseline)
    fresh: list[Finding] = []
    for item in current:
        key = (item.guard, item.code, item.message)
        if remaining[key] > 0:
            remaining[key] -= 1
            continue
        fresh.append(item)
    return tuple(fresh)


def format_report(report: FileReport) -> str:
    """Format a FileReport as concise, actionable diagnostic lines."""
    lines = [f"{report.rel_path}:"]
    for item in report.findings:
        tag = "" if item.blocking else " [warning]"
        lines.append(
            f"  line {item.line} [{item.guard}/{item.code}]{tag} {item.message}"
        )
    return "\n".join(lines)
