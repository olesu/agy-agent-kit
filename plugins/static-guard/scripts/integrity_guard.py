"""Test-integrity guard blocking skips, tautologies, swallowed errors, and empty tests."""

from __future__ import annotations

import ast
from fnmatch import fnmatch
from pathlib import PurePosixPath
import re

from atdd_integrity_checks import check_atdd_integrity
from guard_models import Finding, StaticGuardPolicy, parse_added_line_numbers


DEFAULT_TEST_PATH_GLOBS: tuple[str, ...] = (
    "tests/**",
    "Tests/**",
    "UITests/**",
    "**/tests/**",
    "**/Tests/**",
    "*_test.py",
    "test_*.py",
    "*Tests.swift",
    "*Spec.swift",
    "*Specs.swift",
)

_PY_SKIP_DECORATORS = frozenset(
    {
        "unittest.skip",
        "unittest.skipIf",
        "unittest.skipUnless",
        "pytest.mark.skip",
        "pytest.mark.skipif",
        "pytest.mark.xfail",
        "skip",
        "skipIf",
        "skipUnless",
    }
)
_PY_SKIP_CALLS = frozenset({"skipTest", "pytest.skip"})
_PY_ASSERT_KEYWORDS = ("assert", "expect", "verify", "check", "raises")
_SWIFT_SKIP_RE = re.compile(r"\bXCTSkip\b|@Test\(\s*\.disabled|\.disabled\(")
_SWIFT_TAUTOLOGY_RE = re.compile(
    r"#expect\(\s*true\s*\)|XCTAssertTrue\(\s*true\s*\)|"
    + r"XCTAssertFalse\(\s*false\s*\)|XCTAssert\(\s*true\s*\)"
)
_SWIFT_EMPTY_CATCH_RE = re.compile(r"\bcatch\b[^{]*\{\s*\}")


def _match_glob(rel_path: str, pattern: str) -> bool:
    name = PurePosixPath(rel_path).name
    if "/" not in pattern:
        return fnmatch(name, pattern) or fnmatch(rel_path, pattern)
    if pattern.startswith("**/"):
        return fnmatch(rel_path, pattern[3:]) or fnmatch(rel_path, pattern)
    if pattern.endswith("/**"):
        prefix = pattern[:-3]
        return rel_path == prefix or rel_path.startswith(prefix + "/")
    return fnmatch(rel_path, pattern)


def is_test_path(rel_path: str) -> bool:
    """Return True if rel_path matches any default test-file pattern."""
    normalized = PurePosixPath(rel_path).as_posix().removeprefix("./")
    return any(_match_glob(normalized, pat) for pat in DEFAULT_TEST_PATH_GLOBS)


def _line_is_added(line: int, added_lines: set[int] | None) -> bool:
    return added_lines is None or line in added_lines


def _dotted_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _dotted_name(node.value)
        return f"{parent}.{node.attr}" if parent else node.attr
    if isinstance(node, ast.Call):
        return _dotted_name(node.func)
    return ""


def _py_skip_findings(
    fn: ast.FunctionDef | ast.AsyncFunctionDef, added: set[int] | None
) -> list[Finding]:
    hits: list[Finding] = []
    for deco in fn.decorator_list:
        name = _dotted_name(deco)
        if name in _PY_SKIP_DECORATORS and _line_is_added(deco.lineno, added):
            hits.append(
                Finding("test-integrity", deco.lineno, "test-skip", f"Added skip decorator @{name}.")
            )
    return hits


def _is_bool_constant(node: ast.AST, expected: bool) -> bool:
    return isinstance(node, ast.Constant) and node.value is expected


def _are_identical_constants(lhs: ast.AST, rhs: ast.AST) -> bool:
    return (
        isinstance(lhs, ast.Constant)
        and isinstance(rhs, ast.Constant)
        and lhs.value == rhs.value
        and type(lhs.value) is type(rhs.value)
    )


def _is_tautology_call(node: ast.Call) -> bool:
    name = _dotted_name(node.func).rsplit(".", 1)[-1]
    if name == "assertTrue" and len(node.args) == 1:
        return _is_bool_constant(node.args[0], True)
    if name == "assertFalse" and len(node.args) == 1:
        return _is_bool_constant(node.args[0], False)
    if name == "assertEqual" and len(node.args) == 2:
        return _are_identical_constants(node.args[0], node.args[1])
    return False


def _is_empty_handler(handler: ast.ExceptHandler) -> bool:
    if len(handler.body) != 1:
        return False
    stmt = handler.body[0]
    if isinstance(stmt, ast.Pass):
        return True
    return isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and stmt.value.value is Ellipsis


def _has_assertion(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for node in ast.walk(fn):
        if isinstance(node, ast.Assert):
            return True
        if isinstance(node, ast.Call):
            lowered = _dotted_name(node.func).lower()
            if any(word in lowered for word in _PY_ASSERT_KEYWORDS):
                return True
    return False


def _inspect_py_call(node: ast.Call, lineno: int) -> list[Finding]:
    name = _dotted_name(node.func)
    if name in _PY_SKIP_CALLS or name.endswith(".skipTest"):
        return [Finding("test-integrity", lineno, "test-skip", f"Added skip call `{name}`.")]
    if _is_tautology_call(node):
        return [Finding("test-integrity", lineno, "test-tautology", f"Added tautological assertion `{name}`.")]
    return []


def _inspect_py_node(node: ast.AST, added: set[int] | None) -> list[Finding]:
    lineno = getattr(node, "lineno", 0)
    if not _line_is_added(lineno, added):
        return []
    if isinstance(node, ast.Assert) and _is_bool_constant(node.test, True):
        return [Finding("test-integrity", lineno, "test-tautology", "Added tautological `assert True`.")]
    if isinstance(node, ast.Call):
        return _inspect_py_call(node, lineno)
    if isinstance(node, ast.ExceptHandler) and _is_empty_handler(node):
        return [Finding("test-integrity", lineno, "test-swallow", "Swallowed exception inside test body.")]
    return []


def _check_python_test_func(
    fn: ast.FunctionDef | ast.AsyncFunctionDef, added: set[int] | None
) -> list[Finding]:
    findings = _py_skip_findings(fn, added)
    if _line_is_added(fn.lineno, added) and not _has_assertion(fn):
        findings.append(
            Finding("test-integrity", fn.lineno, "test-no-assert", f"Test `{fn.name}` has no assertion.")
        )
    for node in ast.walk(fn):
        findings.extend(_inspect_py_node(node, added))
    return findings


def _check_python_tests(source: str, added: set[int] | None) -> tuple[Finding, ...]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return ()
    findings: list[Finding] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
            findings.extend(_check_python_test_func(node, added))
    return tuple(findings)


def _strip_swift_line(line: str) -> str:
    without_comment = line.split("//", 1)[0]
    return re.sub(r'"(?:\\.|[^"\\])*"', '""', without_comment)


def _check_swift_tests(source: str, added: set[int] | None) -> tuple[Finding, ...]:
    findings: list[Finding] = []
    for line_no, raw in enumerate(source.splitlines(), start=1):
        if not _line_is_added(line_no, added):
            continue
        clean = _strip_swift_line(raw)
        if _SWIFT_SKIP_RE.search(clean):
            findings.append(Finding("test-integrity", line_no, "test-skip", "Added skipped/disabled Swift test."))
        if _SWIFT_TAUTOLOGY_RE.search(clean):
            findings.append(Finding("test-integrity", line_no, "test-tautology", "Added tautological Swift assertion."))
        if _SWIFT_EMPTY_CATCH_RE.search(clean):
            findings.append(Finding("test-integrity", line_no, "test-swallow", "Added empty catch block in Swift test."))
    return tuple(findings)


def check_test_integrity(
    rel_path: str,
    current_source: str,
    diff_text: str | None,
    policy: StaticGuardPolicy,
) -> tuple[Finding, ...]:
    """Check added lines in test, spec, DSL, and driver files for integrity violations."""
    if not policy.test_integrity_guard:
        return ()
    added = parse_added_line_numbers(diff_text) if diff_text is not None else None
    findings = list(check_atdd_integrity(rel_path, current_source, added))
    if is_test_path(rel_path):
        suffix = PurePosixPath(rel_path).suffix.lower()
        if suffix == ".py":
            findings.extend(_check_python_tests(current_source, added))
        elif suffix == ".swift":
            findings.extend(_check_swift_tests(current_source, added))
    return tuple(findings)
