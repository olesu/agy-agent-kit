"""Optional Python snapshot extras: BDD step definitions and test doubles."""

from __future__ import annotations

import ast
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from snapshot_python_layers import (
    extract_python_sources_for_config,
    resolve_configured_source_globs,
    summarize_python_files,
)
from snapshot_python_source import find_python_files, parse_python_module

_STEP_DECORATORS = frozenset({"given", "when", "then"})


def _config_str(config: Mapping[str, Any], key: str) -> str | None:
    raw = config.get(key)
    return raw.strip() if isinstance(raw, str) and raw.strip() else None


def _callee_name(func: ast.expr) -> str | None:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _const_str(node: ast.expr) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _step_arg_text(arg: ast.expr) -> str:
    direct = _const_str(arg)
    if direct is not None:
        return direct
    if isinstance(arg, ast.Call) and arg.args:
        wrapped = _const_str(arg.args[0])
        if wrapped is not None:
            return wrapped
    return ast.unparse(arg)


def _step_pattern_from_call(call: ast.Call) -> str | None:
    if call.args:
        return _step_arg_text(call.args[0])
    kw_val = next((kw.value for kw in call.keywords if kw.arg == "name"), None)
    return _step_arg_text(kw_val) if kw_val is not None else None


def _decorator_step_line(decorator: ast.expr) -> str | None:
    if not isinstance(decorator, ast.Call):
        return None
    name = _callee_name(decorator.func)
    pattern = _step_pattern_from_call(decorator) if name in _STEP_DECORATORS else None
    if name is None or pattern is None:
        return None
    return f"  - `{name.capitalize()}`: `{pattern}`"


def _collect_file_steps(module: ast.Module) -> list[str]:
    steps: list[str] = []
    for stmt in module.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            lines = (_decorator_step_line(dec) for dec in stmt.decorator_list)
            steps.extend(line for line in lines if line is not None)
    return steps


def extract_python_steps(
    repo_root: Path,
    steps_rel: str = "tests/steps",
) -> list[str]:
    """Extract pytest-bdd @given/@when/@then step patterns under steps_rel."""
    steps_dir = repo_root / steps_rel
    if not steps_dir.is_dir():
        return [f"({steps_rel} directory not found)"]

    lines: list[str] = []
    for path in find_python_files(steps_dir):
        rel = path.relative_to(repo_root).as_posix()
        module, error = parse_python_module(path)
        if error is not None or module is None:
            lines.append(f"- `{rel}` — (parse error: {error})")
            continue
        step_lines = _collect_file_steps(module)
        if step_lines:
            lines.extend([f"- `{rel}`:", *step_lines])
    return lines or ["(no step definitions found)"]


def extract_python_doubles(
    repo_root: Path,
    doubles_rel: str = "tests/doubles",
) -> list[str]:
    """Summarize test-double classes and helpers under doubles_rel."""
    doubles_dir = repo_root / doubles_rel
    if not doubles_dir.is_dir():
        return [f"({doubles_rel} directory not found)"]
    return summarize_python_files(find_python_files(doubles_dir), repo_root) or [
        "(no test doubles found)"
    ]


def _tests_root_from_config(config: Mapping[str, Any]) -> str:
    specs_rel = _config_str(config, "specs_dir") or "tests/specs"
    parent = Path(specs_rel).parent.as_posix()
    return "tests" if parent in ("", ".") else parent


def extract_python_extra_sections(
    repo_root: Path,
    config: Mapping[str, Any],
) -> list[str]:
    """Emit optional step-definition and test-double sections when configured or present."""
    tests_root = _tests_root_from_config(config)
    specs: tuple[tuple[str, str, str, Callable[[Path, str], list[str]]], ...] = (
        ("steps_dir", f"{tests_root}/steps", "Existing Step Definitions", extract_python_steps),
        ("doubles_dir", f"{tests_root}/doubles", "Existing Test Doubles", extract_python_doubles),
    )
    sections: list[str] = []
    for key, default_rel, heading, extractor in specs:
        explicit = _config_str(config, key)
        if explicit is None and not (repo_root / default_rel).is_dir():
            continue
        rel = explicit or default_rel
        sections.extend(["", f"## {heading} (`{rel}/`)", *extractor(repo_root, rel)])
    return sections


__all__ = [
    "extract_python_doubles",
    "extract_python_extra_sections",
    "extract_python_sources_for_config",
    "extract_python_steps",
    "resolve_configured_source_globs",
]
