"""Deterministic ATDD spec, DSL-leak, and Swift blanket-catch integrity checks."""

from __future__ import annotations

import ast
from fnmatch import fnmatch
from pathlib import PurePosixPath
import re

from guard_models import Finding


_SPEC_GLOBS = ("*.feature", "Tests/Specs/**", "tests/specs/**", "*Spec.swift", "*Specs.swift")
_DSL_GLOBS = ("Tests/Dsl/**", "tests/dsl/**", "*DSL.swift", "*_dsl.py")
_SWIFT_TEST_DRIVER_GLOBS = (
    "Tests/**",
    "UITests/**",
    "**/Tests/**",
    "*Tests.swift",
    "*Spec.swift",
    "*Specs.swift",
    "*Driver*.swift",
)

_COMPOUND_AND_RE = re.compile(r"\band\b", re.IGNORECASE)
_FEATURE_SCENARIO_RE = re.compile(r"^\s*Scenario(?: Outline)?:\s*(.+)$")
_SWIFT_TEST_DESC_RE = re.compile(r'@Test\(\s*"([^"]+)"')
_SWIFT_EMPTY_CATCH_RE = re.compile(r"\bcatch\b[^{]*\{\s*\}")
_SWIFT_BLANKET_CATCH_RE = re.compile(r"(?:^|\})\s*catch\s*\{")

_DSL_LEAK_TOKENS = (
    "URLSession",
    "URLRequest",
    "HTTPURLResponse",
    "SwiftUI",
    "UIKit",
    "AppKit",
    "XCUIApplication",
    "JSONDecoder",
    "JSONEncoder",
    "requests.",
    "httpx.",
    "urllib.",
    "aiohttp",
    "playwright",
    "selenium",
    "json.loads",
    "json.dumps",
    "http://",
    "https://",
    "status_code",
    "statusCode",
)


def _norm(rel_path: str) -> str:
    return PurePosixPath(rel_path).as_posix().removeprefix("./")


def _match_single_glob(normalized: str, name: str, pat: str) -> bool:
    if "/" not in pat:
        return fnmatch(name, pat)
    if pat.startswith("**/"):
        return fnmatch(normalized, pat[3:]) or fnmatch(normalized, pat)
    if pat.endswith("/**"):
        return normalized == pat[:-3] or normalized.startswith(pat[:-2])
    return fnmatch(normalized, pat)


def _matches_any(rel_path: str, globs: tuple[str, ...]) -> bool:
    normalized = _norm(rel_path)
    name = PurePosixPath(normalized).name
    return any(_match_single_glob(normalized, name, pat) for pat in globs)


def is_spec_path(rel_path: str) -> bool:
    """Return True for acceptance specification files (.feature, Specs/)."""
    return _matches_any(rel_path, _SPEC_GLOBS)


def is_dsl_path(rel_path: str) -> bool:
    """Return True for ATDD DSL files."""
    return _matches_any(rel_path, _DSL_GLOBS)


def is_swift_test_or_driver_path(rel_path: str) -> bool:
    """Return True for Swift test and driver files."""
    return _norm(rel_path).lower().endswith(".swift") and _matches_any(
        rel_path, _SWIFT_TEST_DRIVER_GLOBS
    )


def _is_added(line_no: int, added: set[int] | None) -> bool:
    return added is None or line_no in added


def _strip_comment_and_strings(line: str, suffix: str) -> str:
    comment = "#" if suffix == ".py" else "//"
    without_comment = line.split(comment, 1)[0]
    return re.sub(r'"(?:\\.|[^"\\])*"', '""', without_comment)


def _check_feature_specs(source: str, added: set[int] | None) -> list[Finding]:
    hits: list[Finding] = []
    for line_no, raw in enumerate(source.splitlines(), start=1):
        match = _FEATURE_SCENARIO_RE.match(raw)
        if match and _is_added(line_no, added) and _COMPOUND_AND_RE.search(match.group(1)):
            hits.append(
                Finding("test-integrity", line_no, "spec-compound-and", "Scenario title contains compound 'and'; split into single-concept specs.")
            )
    return hits


def _check_swift_specs(source: str, added: set[int] | None) -> list[Finding]:
    hits: list[Finding] = []
    for line_no, raw in enumerate(source.splitlines(), start=1):
        match = _SWIFT_TEST_DESC_RE.search(raw.split("//", 1)[0])
        if match and _is_added(line_no, added) and _COMPOUND_AND_RE.search(match.group(1)):
            hits.append(
                Finding("test-integrity", line_no, "spec-compound-and", "Swift @Test description contains compound 'and'; split into single-concept specs.")
            )
    return hits


def _python_spec_is_compound(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    if "_and_" in fn.name.lower():
        return True
    doc = ast.get_docstring(fn)
    first_line = doc.splitlines()[0] if doc else ""
    return bool(_COMPOUND_AND_RE.search(first_line))


def _check_python_specs(source: str, added: set[int] | None) -> list[Finding]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    return [
        Finding("test-integrity", node.lineno, "spec-compound-and", f"Spec `{node.name}` contains compound 'and'; split into single-concept specs.")
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name.startswith("test_")
        and _is_added(node.lineno, added)
        and _python_spec_is_compound(node)
    ]


def _check_dsl_leaks(rel_path: str, source: str, added: set[int] | None) -> list[Finding]:
    suffix = PurePosixPath(rel_path).suffix.lower()
    if suffix not in {".swift", ".py"}:
        return []
    comment = "#" if suffix == ".py" else "//"
    hits: list[Finding] = []
    for line_no, raw in enumerate(source.splitlines(), start=1):
        if not _is_added(line_no, added):
            continue
        code = raw.split(comment, 1)[0]
        hit = next((tok for tok in _DSL_LEAK_TOKENS if tok in code), None)
        if hit is not None:
            hits.append(
                Finding("test-integrity", line_no, "dsl-leak", f"DSL references transport/UI detail `{hit}`.")
            )
    return hits


def _check_swift_blanket_catch(source: str, added: set[int] | None) -> list[Finding]:
    hits: list[Finding] = []
    for line_no, raw in enumerate(source.splitlines(), start=1):
        if not _is_added(line_no, added):
            continue
        clean = _strip_comment_and_strings(raw, ".swift")
        if _SWIFT_EMPTY_CATCH_RE.search(clean):
            continue
        if _SWIFT_BLANKET_CATCH_RE.search(clean):
            hits.append(
                Finding("test-integrity", line_no, "test-blanket-catch", "Added blanket Swift `catch {` in test or driver; assert specific error type.")
            )
    return hits


def check_atdd_integrity(
    rel_path: str,
    current_source: str,
    added_lines: set[int] | None,
) -> tuple[Finding, ...]:
    """Run compound-spec, DSL-leak, and Swift blanket-catch checks."""
    suffix = PurePosixPath(rel_path).suffix.lower()
    findings: list[Finding] = []
    if is_spec_path(rel_path):
        if suffix == ".feature":
            findings.extend(_check_feature_specs(current_source, added_lines))
        elif suffix == ".swift":
            findings.extend(_check_swift_specs(current_source, added_lines))
        elif suffix == ".py":
            findings.extend(_check_python_specs(current_source, added_lines))
    if is_dsl_path(rel_path):
        findings.extend(_check_dsl_leaks(rel_path, current_source, added_lines))
    if is_swift_test_or_driver_path(rel_path):
        findings.extend(_check_swift_blanket_catch(current_source, added_lines))
    return tuple(findings)


__all__ = [
    "check_atdd_integrity",
    "is_dsl_path",
    "is_spec_path",
    "is_swift_test_or_driver_path",
]
