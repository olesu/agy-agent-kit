"""Python ATDD layer extractors (pytest/unittest specs, DSL, Protocol drivers)."""

from __future__ import annotations

import ast
from pathlib import Path

from snapshot_python_source import (
    extract_python_sources_map,
    find_python_files,
    first_docstring_line,
    format_function_signature,
    is_protocol_class,
    is_testcase_class,
    parse_python_module,
    public_methods,
)


def _format_callable_entry(indent: str, name: str, doc: str | None) -> str:
    if doc:
        return f'{indent}- `{name}()`: "{doc}"'
    return f"{indent}- `{name}()`"


def _is_test_function(
    stmt: ast.stmt,
) -> bool:
    return (
        isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef))
        and stmt.name.startswith("test_")
    )


def _is_public_function(stmt: ast.stmt) -> bool:
    return (
        isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef))
        and not stmt.name.startswith("_")
    )


def _collect_class_test_entries(cls: ast.ClassDef) -> list[str]:
    return [
        _format_callable_entry("    ", stmt.name, first_docstring_line(stmt))
        for stmt in cls.body
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef))
        and _is_test_function(stmt)
    ]


def _extract_class_spec_entries(cls: ast.ClassDef) -> list[str]:
    is_tc = is_testcase_class(cls)
    if not is_tc and not cls.name.startswith("Test"):
        return []
    method_entries = _collect_class_test_entries(cls)
    if not is_tc and not method_entries:
        return []
    label = "unittest" if is_tc else "pytest"
    cls_doc = first_docstring_line(cls)
    suffix = f' — "{cls_doc}"' if cls_doc else ""
    return [f"  - `class {cls.name}` ({label}){suffix}", *method_entries]


def _extract_spec_stmt_entries(stmt: ast.stmt) -> list[str]:
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) and _is_test_function(stmt):
        return [_format_callable_entry("  ", stmt.name, first_docstring_line(stmt))]
    if isinstance(stmt, ast.ClassDef):
        return _extract_class_spec_entries(stmt)
    return []


def _extract_spec_module(path: Path, repo_root: Path) -> list[str]:
    rel = path.relative_to(repo_root).as_posix()
    module, error = parse_python_module(path)
    if error is not None or module is None:
        return [f"- `{rel}` — (parse error: {error})"]

    entries: list[str] = []
    for stmt in module.body:
        entries.extend(_extract_spec_stmt_entries(stmt))

    if not entries:
        return []
    mod_doc = first_docstring_line(module)
    suffix = f' — "{mod_doc}"' if mod_doc else ""
    return [f"- `{rel}`{suffix}", *entries]


def extract_python_spec_entries(repo_root: Path, specs_dir: Path) -> list[str]:
    """Return extracted pytest/unittest entries for Python files under specs_dir."""
    lines: list[str] = []
    for path in find_python_files(specs_dir):
        lines.extend(_extract_spec_module(path, repo_root))
    return lines


def extract_python_specs(
    repo_root: Path, specs_rel: str = "tests/specs"
) -> list[str]:
    """Extract pytest and unittest specs from Python files under specs_rel."""
    specs_dir = repo_root / specs_rel
    if not specs_dir.is_dir():
        return [f"({specs_rel} directory not found)"]
    return extract_python_spec_entries(repo_root, specs_dir) or [
        "(no Python spec files found)"
    ]


def _extract_dsl_class_block(cls: ast.ClassDef, rel: str) -> list[str]:
    methods = [
        f"  - `{format_function_signature(method, drop_self=True)}`"
        for method in public_methods(cls)
    ]
    return [f"- `{cls.name}` (`{rel}`):", *methods]


def _record_dsl_stmt(
    stmt: ast.stmt, rel: str, classes: list[str], functions: list[str]
) -> None:
    if isinstance(stmt, ast.ClassDef) and not stmt.name.startswith("_"):
        classes.extend(_extract_dsl_class_block(stmt, rel))
    elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) and _is_public_function(stmt):
        functions.append(f"  - `{format_function_signature(stmt)}`")


def _extract_dsl_module(path: Path, repo_root: Path) -> list[str]:
    rel = path.relative_to(repo_root).as_posix()
    module, error = parse_python_module(path)
    if error is not None or module is None:
        return [f"- `{rel}` — (parse error: {error})"]

    lines: list[str] = []
    functions: list[str] = []
    for stmt in module.body:
        _record_dsl_stmt(stmt, rel, lines, functions)

    if functions:
        lines.extend([f"- `{rel}` (functions):", *functions])
    return lines


def extract_python_dsl_surface(
    repo_root: Path, dsl_rel: str = "tests/dsl"
) -> list[str]:
    """Extract public classes and top-level functions from Python DSL files."""
    dsl_dir = repo_root / dsl_rel
    if not dsl_dir.is_dir():
        return [f"({dsl_rel} directory not found)"]

    lines: list[str] = []
    for path in find_python_files(dsl_dir):
        lines.extend(_extract_dsl_module(path, repo_root))
    return lines or ["(no DSL classes found)"]


def _extract_driver_module(path: Path, repo_root: Path) -> list[str]:
    rel = path.relative_to(repo_root).as_posix()
    module, error = parse_python_module(path)
    if error is not None or module is None:
        return [f"- `{rel}` — (parse error: {error})"]

    proto_lines: list[str] = []
    for stmt in module.body:
        if isinstance(stmt, ast.ClassDef) and is_protocol_class(stmt):
            proto_lines.append(f"  - `protocol {stmt.name}`")
            for method in public_methods(stmt):
                proto_lines.append(
                    f"    - `{format_function_signature(method, drop_self=True)}`"
                )

    if not proto_lines:
        return []
    return [f"- `{rel}`:", *proto_lines]


def extract_python_driver_protocols(
    repo_root: Path, driver_rel: str = "tests/driver"
) -> list[str]:
    """Extract typing.Protocol driver definitions from Python files under driver_rel."""
    driver_dir = repo_root / driver_rel
    if not driver_dir.is_dir():
        return [f"({driver_rel} directory not found)"]

    lines: list[str] = []
    for path in find_python_files(driver_dir):
        lines.extend(_extract_driver_module(path, repo_root))
    return lines or ["(no Protocol drivers found)"]


__all__ = [
    "extract_python_driver_protocols",
    "extract_python_dsl_surface",
    "extract_python_sources_map",
    "extract_python_spec_entries",
    "extract_python_specs",
    "find_python_files",
]
