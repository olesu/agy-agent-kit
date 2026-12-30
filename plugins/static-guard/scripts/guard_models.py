"""Data models, policy loading, diff parsing, and formatting for static-guard."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import re
from typing import Any, cast

from hexagonal_presets import default_import_boundary_specs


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
class ImportBoundaryRule:
    """Declarative rule forbidding matching Python imports in matched files."""

    name: str
    files: tuple[str, ...]
    forbid: tuple[str, ...]
    allow: tuple[str, ...] = ()
    reason: str = ""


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
    import_boundary_guard: bool = True
    clone_min_lines: int = 12
    clone_exclude_globs: tuple[str, ...] = DEFAULT_CLONE_EXCLUDE_GLOBS
    python_ruff_select: str = DEFAULT_RUFF_SELECT
    block_inline_disables: bool = True
    import_boundaries: tuple[ImportBoundaryRule, ...] = ()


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
    "import_boundary_guard",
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
    if not isinstance(val, list):
        raise ValueError(f"static_guard.{key} must be a list of non-empty strings")
    result: list[str] = []
    for item in cast(list[object], val):
        if not isinstance(item, str) or not item.strip():
            raise ValueError(f"static_guard.{key} must be a list of non-empty strings")
        result.append(item.strip())
    return tuple(result)


def _parse_non_empty_list(
    raw: Mapping[str, Any],
    key: str,
    label: str,
    *,
    required: bool,
) -> tuple[str, ...]:
    val = raw.get(key)
    if val is None and not required:
        return ()
    if not isinstance(val, list) or (required and not val):
        raise ValueError(f"{label}.{key} must be a non-empty list of strings")
    return tuple(_validate_list_item(item, f"{label}.{key}") for item in cast(list[object], val))


def _normalize_boundary_paths(paths: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(item.replace("\\", "/").removeprefix("./") for item in paths)


def _validate_list_item(item: object, label: str) -> str:
    if not isinstance(item, str) or not item.strip():
        raise ValueError(f"{label} entries must be non-empty strings")
    return item.strip()


def _parse_optional_str(
    raw: Mapping[str, Any], key: str, label: str, *, allow_empty: bool, default: str
) -> str:
    val = raw.get(key)
    if val is None:
        return default
    if not isinstance(val, str) or (not allow_empty and not val.strip()):
        qual = "string" if allow_empty else "non-empty string"
        raise ValueError(f"{label}.{key} must be a {qual}")
    return val.strip()


def _parse_boundary_rule(raw_rule: object, idx: int) -> ImportBoundaryRule:
    label = f"import_boundaries[{idx}]"
    if not isinstance(raw_rule, Mapping):
        raise ValueError(f"{label} must be a JSON object")
    rule_map = cast(Mapping[str, Any], raw_rule)
    name = _parse_optional_str(
        rule_map, "name", label, allow_empty=False, default=f"rule-{idx}"
    )
    reason = _parse_optional_str(
        rule_map, "reason", label, allow_empty=True, default=""
    )
    files = _normalize_boundary_paths(
        _parse_non_empty_list(rule_map, "files", label, required=True)
    )
    forbid = _parse_non_empty_list(rule_map, "forbid", label, required=True)
    allow = _parse_non_empty_list(rule_map, "allow", label, required=False)
    return ImportBoundaryRule(
        name=name, files=files, forbid=forbid, allow=allow, reason=reason
    )


def _parse_import_boundaries(
    repo_config: Mapping[str, Any], raw_guard: Mapping[str, Any]
) -> tuple[ImportBoundaryRule, ...]:
    raw_rules = repo_config.get("import_boundaries")
    if raw_rules is None:
        raw_rules = raw_guard.get("import_boundaries")
    if raw_rules is None:
        return tuple(map(lambda spec: ImportBoundaryRule(spec[0], spec[1], spec[2], (), spec[3]), default_import_boundary_specs(repo_config)))
    if not isinstance(raw_rules, list):
        raise ValueError("import_boundaries must be a JSON array")
    return tuple(_parse_boundary_rule(item, idx) for idx, item in enumerate(cast(list[object], raw_rules)))


def load_policy(repo_config: Mapping[str, Any]) -> StaticGuardPolicy:
    """Load StaticGuardPolicy from `.agents/project.json` config sections."""
    defaults = StaticGuardPolicy()
    raw = repo_config.get("static_guard")
    if raw is not None and not isinstance(raw, Mapping):
        raise ValueError("static_guard config must be a JSON object")
    raw_map: Mapping[str, Any] = cast(Mapping[str, Any], raw) if raw is not None else {}

    bool_kwargs = {
        key: _parse_bool(raw_map, key, getattr(defaults, key)) for key in _BOOL_FIELDS
    }
    ruff_select = _parse_str(raw_map, "python_ruff_select", defaults.python_ruff_select)
    clone_min = _parse_int(raw_map, "clone_min_lines", defaults.clone_min_lines, minimum=4)
    clone_excludes = _parse_globs(
        raw_map, "clone_exclude_globs", defaults.clone_exclude_globs
    )
    boundaries = _parse_import_boundaries(repo_config, raw_map)
    return StaticGuardPolicy(
        python_ruff_select=ruff_select,
        clone_min_lines=clone_min,
        clone_exclude_globs=clone_excludes,
        import_boundaries=boundaries,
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
