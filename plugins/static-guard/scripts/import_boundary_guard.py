"""Declarative Python AST import-boundary guard for static-guard."""

from __future__ import annotations

import ast
from collections.abc import Callable, Sequence
from fnmatch import fnmatchcase
from functools import lru_cache
from pathlib import Path, PurePosixPath
import re

from guard_models import (
    FileReport,
    Finding,
    ImportBoundaryRule,
    StaticGuardPolicy,
    filter_new_findings,
)
from hexagonal_presets import (
    SCANNABLE_IMPORT_SUFFIXES,
    extract_swift_imports,
    is_scannable_import_file,
)


def _normalize_rel_path(raw: str) -> str:
    cleaned = raw.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned


@lru_cache(maxsize=256)
def _compile_path_glob(pattern: str) -> re.Pattern[str]:
    tokens = re.split(r"(\*\*/|/\*\*$|\*\*|\*|\?)", pattern)
    mapping = {
        "**/": "(?:.+/)?",
        "/**": "/.+",
        "**": ".*",
        "*": "[^/]*",
        "?": "[^/]",
    }
    parts = [mapping.get(tok, re.escape(tok)) for tok in tokens if tok]
    return re.compile("^" + "".join(parts) + "$")


def _match_path_glob(rel_path: str, pattern: str) -> bool:
    norm_path = _normalize_rel_path(rel_path)
    norm_pat = _normalize_rel_path(pattern)
    if not norm_path or not norm_pat:
        return False
    if "*" not in norm_pat and "?" not in norm_pat:
        base = norm_pat.rstrip("/")
        if not base:
            return False
        if norm_pat.endswith("/"):
            return norm_path.startswith(f"{base}/")
        return norm_path == base or norm_path.startswith(f"{base}/")
    return bool(_compile_path_glob(norm_pat).match(norm_path))


def _matches_module_pattern(target: str, pattern: str) -> bool:
    if "*" in pattern or "?" in pattern:
        segments = target.split(".")
        prefixes = (".".join(segments[:idx]) for idx in range(1, len(segments) + 1))
        return any(fnmatchcase(prefix, pattern) for prefix in prefixes)
    return target == pattern or target.startswith(f"{pattern}.")


def _resolve_import_from(rel_path: str, module: str | None, level: int) -> str:
    pkg_parts = PurePosixPath(_normalize_rel_path(rel_path)).parts[:-1]
    if pkg_parts and pkg_parts[0] == "src":
        pkg_parts = pkg_parts[1:]
    up = level - 1
    if up > len(pkg_parts):
        return module or ""
    base_parts = list(pkg_parts[: len(pkg_parts) - up])
    if module:
        base_parts.extend(module.split("."))
    return ".".join(base_parts)


def _extract_from_targets(node: ast.ImportFrom, rel_path: str) -> list[tuple[int, str]]:
    base = (
        _resolve_import_from(rel_path, node.module, node.level)
        if node.level > 0
        else (node.module or "")
    )
    results: list[tuple[int, str]] = []
    for alias in node.names:
        target = base if alias.name == "*" else (f"{base}.{alias.name}" if base else alias.name)
        if target:
            results.append((node.lineno, target))
    return results


def extract_python_imports(source: str, rel_path: str) -> list[tuple[int, str]]:
    """Parse Python source via stdlib AST and return sorted (line, dotted_target) pairs."""
    try:
        tree = ast.parse(source, filename=rel_path)
    except SyntaxError:
        return []

    imports: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.extend((node.lineno, alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imports.extend(_extract_from_targets(node, rel_path))
    return sorted(imports)


_ExtractorFn = Callable[[str, str], list[tuple[int, str]]]
_EXTRACTORS: dict[str, _ExtractorFn] = {
    ".py": lambda src, rel: extract_python_imports(src, rel),
    ".swift": lambda src, _rel: extract_swift_imports(src),
}


def _matching_rules(
    rel_path: str, rules: Sequence[ImportBoundaryRule]
) -> list[ImportBoundaryRule]:
    return [
        rule
        for rule in rules
        if any(_match_path_glob(rel_path, pat) for pat in rule.files)
    ]


def _check_rule_against_import(
    rule: ImportBoundaryRule, line_no: int, target: str
) -> Finding | None:
    if any(_matches_module_pattern(target, pat) for pat in rule.allow):
        return None
    for pat in rule.forbid:
        if _matches_module_pattern(target, pat):
            suffix = f" ({rule.reason})" if rule.reason else ""
            return Finding(
                guard="import-boundary",
                line=line_no,
                code=rule.name,
                message=f"Forbidden import '{target}' matches '{pat}'{suffix}.",
            )
    return None


def _scan_source(
    rel_path: str, source: str, rules: Sequence[ImportBoundaryRule]
) -> list[Finding]:
    active_rules = _matching_rules(rel_path, rules)
    if not active_rules:
        return []
    extractor = _EXTRACTORS[PurePosixPath(rel_path).suffix.lower()]
    findings: list[Finding] = []
    for line_no, target in extractor(source, rel_path):
        for rule in active_rules:
            hit = _check_rule_against_import(rule, line_no, target)
            if hit is not None:
                findings.append(hit)
    return findings


def check_import_boundaries(
    rel_path: str,
    current_source: str,
    baseline_source: str | None,
    policy: StaticGuardPolicy,
) -> tuple[Finding, ...]:
    """Check one Python or Swift file for newly introduced import-boundary violations."""
    if not policy.import_boundary_guard or not policy.import_boundaries:
        return ()
    if PurePosixPath(rel_path).suffix.lower() not in SCANNABLE_IMPORT_SUFFIXES:
        return ()
    current = _scan_source(rel_path, current_source, policy.import_boundaries)
    if baseline_source is None:
        return tuple(current)
    baseline = _scan_source(rel_path, baseline_source, policy.import_boundaries)
    return filter_new_findings(current, baseline)


def scan_repo_import_boundaries(
    repo_root: Path, policy: StaticGuardPolicy
) -> list[FileReport]:
    """Scan all visible Python and Swift files in repo_root against import-boundary rules."""
    if (
        not policy.enabled
        or not policy.import_boundary_guard
        or not policy.import_boundaries
    ):
        return []
    resolved_root = repo_root.resolve()
    reports: list[FileReport] = []
    for path in sorted(resolved_root.rglob("*")):
        if not is_scannable_import_file(path, resolved_root):
            continue
        try:
            source = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        rel_path = path.relative_to(resolved_root).as_posix()
        findings = check_import_boundaries(rel_path, source, None, policy)
        if findings:
            reports.append(FileReport(rel_path=rel_path, findings=findings))
    return reports


__all__ = [
    "check_import_boundaries",
    "extract_python_imports",
    "extract_swift_imports",
    "scan_repo_import_boundaries",
]
