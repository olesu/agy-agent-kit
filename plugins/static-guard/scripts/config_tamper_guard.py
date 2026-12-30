"""Guardrail config tamper guard blocking silent threshold/rule weakening."""

from __future__ import annotations

from collections.abc import Mapping
from fnmatch import fnmatch
import json
from pathlib import PurePosixPath
import re
from typing import Any, cast

from guard_models import Finding, StaticGuardPolicy, parse_added_line_numbers


PROTECTED_EXACT_PATHS = frozenset(
    {
        ".swiftlint.yml",
        ".swiftlint.yaml",
        "pyproject.toml",
        "pyrightconfig.json",
        "ruff.toml",
        ".ruff.toml",
        ".agents/project.json",
        ".agents/plugins.json",
        "scripts/verify.py",
        "scripts/verify.sh",
    }
)
PROTECTED_GLOBS = (".markdownlint.*", ".markdownlint-cli2.*")
_LINT_CONFIG_NAMES = frozenset({".swiftlint.yml", ".swiftlint.yaml", "ruff.toml", ".ruff.toml", "pyproject.toml"})
_LINT_WEAKEN_RE = re.compile(
    r"^\s*(?:disabled_rules\s*:|ignore\s*=|extend-ignore\s*=)"
)


def is_protected_config(rel_path: str) -> bool:
    """Return True if rel_path is a protected guardrail configuration file."""
    norm = PurePosixPath(rel_path).as_posix().removeprefix("./")
    if norm in PROTECTED_EXACT_PATHS:
        return True
    name = PurePosixPath(norm).name
    return any(fnmatch(name, pat) for pat in PROTECTED_GLOBS)


def _load_json_dict(raw: str | None) -> dict[str, Any] | None:
    if raw is None:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return cast(dict[str, Any], data) if isinstance(data, dict) else None


def _check_bool_section(
    section_name: str,
    cur_sec: Mapping[str, Any],
    base_sec: Mapping[str, Any],
) -> list[Finding]:
    hits: list[Finding] = []
    for key, val in cur_sec.items():
        if isinstance(val, bool) and not val:
            old_val = base_sec.get(key)
            if old_val is not False:
                hits.append(
                    Finding(
                        "config-tamper",
                        1,
                        "config-weaken",
                        f"Disabled {section_name}.{key}.",
                    )
                )
    return hits


def _check_numeric_raises(
    cur_sec: Mapping[str, Any], base_sec: Mapping[str, Any]
) -> list[Finding]:
    hits: list[Finding] = []
    for key, val in cur_sec.items():
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            continue
        old_val = base_sec.get(key)
        if isinstance(old_val, (int, float)) and not isinstance(old_val, bool) and val > old_val:
            hits.append(
                Finding(
                    "config-tamper",
                    1,
                    "config-weaken",
                    f"Raised complexity_guard.{key} ({old_val} -> {val}).",
                )
            )
    return hits


def _protected_path_list(data: Mapping[str, Any]) -> list[str]:
    gate = data.get("layer_diff_gate")
    paths = cast(Mapping[str, Any], gate).get("protected_paths") if isinstance(gate, Mapping) else None
    if not isinstance(paths, list):
        return []
    return [item for item in cast(list[object], paths) if isinstance(item, str)]


def _check_protected_paths_removed(
    cur_data: Mapping[str, Any], base_data: Mapping[str, Any]
) -> list[Finding]:
    old_paths = _protected_path_list(base_data)
    if not old_paths:
        return []
    new_set = set(_protected_path_list(cur_data))
    removed = sorted(p for p in old_paths if p not in new_set)
    return [
        Finding("config-tamper", 1, "config-weaken", f"Removed protected path: {p}.")
        for p in removed
    ]


def _check_project_json(current_source: str, baseline_source: str | None) -> list[Finding]:
    cur_data = _load_json_dict(current_source)
    if cur_data is None:
        return []
    base_data = _load_json_dict(baseline_source) or {}
    findings: list[Finding] = []
    for sec_name in ("complexity_guard", "static_guard"):
        cur_sec = cur_data.get(sec_name)
        base_sec = base_data.get(sec_name)
        if isinstance(cur_sec, Mapping):
            cur_map = cast(Mapping[str, Any], cur_sec)
            base_map: Mapping[str, Any] = (
                cast(Mapping[str, Any], base_sec) if isinstance(base_sec, Mapping) else {}
            )
            findings.extend(_check_bool_section(sec_name, cur_map, base_map))
            if sec_name == "complexity_guard":
                findings.extend(_check_numeric_raises(cur_map, base_map))
    findings.extend(_check_protected_paths_removed(cur_data, base_data))
    return findings


def _enabled_plugins(data: Mapping[str, Any] | None) -> set[str]:
    if data is None:
        return set()
    entries = data.get("entries")
    if not isinstance(entries, list):
        return set()
    enabled: set[str] = set()
    for entry in cast(list[object], entries):
        inc = cast(dict[str, Any], entry).get("include_only") if isinstance(entry, dict) else None
        if isinstance(inc, list):
            enabled.update(name for name in cast(list[object], inc) if isinstance(name, str))
    return enabled


def _check_plugins_json(current_source: str, baseline_source: str | None) -> list[Finding]:
    old_set = _enabled_plugins(_load_json_dict(baseline_source))
    new_set = _enabled_plugins(_load_json_dict(current_source))
    removed = sorted(old_set - new_set)
    return [
        Finding("config-tamper", 1, "config-weaken", f"Removed plugin from include_only: {name}.")
        for name in removed
    ]


def _check_lint_config_lines(current_source: str, diff_text: str | None) -> list[Finding]:
    added = parse_added_line_numbers(diff_text) if diff_text is not None else None
    hits: list[Finding] = []
    for line_no, line in enumerate(current_source.splitlines(), start=1):
        if added is not None and line_no not in added:
            continue
        if _LINT_WEAKEN_RE.match(line):
            hits.append(
                Finding(
                    "config-tamper",
                    line_no,
                    "config-weaken",
                    f"Added lint suppression rule: {line.strip()}",
                )
            )
    return hits


def check_config_tamper(
    rel_path: str,
    current_source: str,
    baseline_source: str | None,
    diff_text: str | None,
    policy: StaticGuardPolicy,
) -> tuple[Finding, ...]:
    """Block weakening edits to guardrail configs; warn on other edits."""
    if not policy.config_tamper_guard or not is_protected_config(rel_path):
        return ()
    norm = PurePosixPath(rel_path).as_posix().removeprefix("./")
    findings: list[Finding] = []
    if norm == ".agents/project.json":
        findings = _check_project_json(current_source, baseline_source)
    elif norm == ".agents/plugins.json":
        findings = _check_plugins_json(current_source, baseline_source)
    elif PurePosixPath(norm).name in _LINT_CONFIG_NAMES:
        findings = _check_lint_config_lines(current_source, diff_text)
    if findings:
        return tuple(findings)
    return (
        Finding(
            guard="config-tamper",
            line=1,
            code="protected-config",
            message=f"Edited protected config `{norm}` — confirm user approval.",
            blocking=False,
        ),
    )
