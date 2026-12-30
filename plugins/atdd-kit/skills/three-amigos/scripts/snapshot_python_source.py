"""Python stdlib AST helpers and source layer summarization for Three Amigos snapshots."""

from __future__ import annotations

import ast
from collections.abc import Mapping
import copy
from pathlib import Path
from typing import Any, cast

DEFAULT_PYTHON_SOURCE_LAYERS: tuple[str, ...] = ("domain", "adapters", "ui")
_UPPERCASE_LAYER_NAMES: dict[str, str] = {
    "api": "API",
    "cli": "CLI",
    "http": "HTTP",
    "mcp": "MCP",
    "ui": "UI",
}
_TESTCASE_BASE_NAMES = frozenset({"TestCase", "IsolatedAsyncioTestCase"})
_ENUM_BASE_NAMES = frozenset({"Enum", "IntEnum", "StrEnum", "Flag", "IntFlag"})


def _is_visible_python_file(path: Path, base_dir: Path) -> bool:
    if not path.is_file():
        return False
    parts = path.relative_to(base_dir).parts
    return not any(part.startswith(".") or part == "__pycache__" for part in parts)


def find_python_files(directory: Path) -> list[Path]:
    """Return sorted .py files recursively, skipping hidden dirs and __pycache__."""
    return sorted(
        path
        for path in directory.rglob("*.py")
        if _is_visible_python_file(path, directory)
    )


def parse_python_module(path: Path) -> tuple[ast.Module | None, str | None]:
    """Parse a Python source file into an AST or return a formatted error string."""
    try:
        source = path.read_text(encoding="utf-8")
        return ast.parse(source, filename=str(path)), None
    except (OSError, SyntaxError) as exc:
        return None, f"{type(exc).__name__}: {exc}"


def first_docstring_line(
    node: ast.AsyncFunctionDef | ast.FunctionDef | ast.ClassDef | ast.Module,
) -> str | None:
    """Return the first non-empty stripped line of node's docstring, if any."""
    doc = ast.get_docstring(node)
    if not doc:
        return None
    for line in doc.splitlines():
        cleaned = line.strip()
        if cleaned:
            return cleaned
    return None


def _strip_leading_receiver(args: ast.arguments) -> ast.arguments:
    cloned = copy.copy(args)
    if cloned.posonlyargs and cloned.posonlyargs[0].arg in {"self", "cls"}:
        cloned.posonlyargs = cloned.posonlyargs[1:]
    elif cloned.args and cloned.args[0].arg in {"self", "cls"}:
        cloned.args = cloned.args[1:]
    return cloned


def format_function_signature(
    node: ast.FunctionDef | ast.AsyncFunctionDef, *, drop_self: bool = False
) -> str:
    """Format a Python function/method signature via ast.unparse."""
    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    args = _strip_leading_receiver(node.args) if drop_self else node.args
    rendered_args = ast.unparse(args)
    ret = f" -> {ast.unparse(node.returns)}" if node.returns is not None else ""
    return f"{prefix} {node.name}({rendered_args}){ret}"


def _unwrap_base_name(base: ast.expr) -> str | None:
    target = base.value if isinstance(base, ast.Subscript) else base
    if isinstance(target, ast.Name):
        return target.id
    if isinstance(target, ast.Attribute):
        return target.attr
    return None


def is_protocol_class(node: ast.ClassDef) -> bool:
    """Return True if node directly inherits from typing.Protocol (or Protocol[...])."""
    return any(_unwrap_base_name(base) == "Protocol" for base in node.bases)


def is_testcase_class(node: ast.ClassDef) -> bool:
    """Return True if node directly inherits from unittest.TestCase / IsolatedAsyncioTestCase."""
    return any(_unwrap_base_name(base) in _TESTCASE_BASE_NAMES for base in node.bases)


def public_methods(node: ast.ClassDef) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    """Return direct public methods (not starting with '_') defined on node."""
    return [
        stmt
        for stmt in node.body
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef))
        and not stmt.name.startswith("_")
    ]


def _is_dataclass(node: ast.ClassDef) -> bool:
    for decorator in node.decorator_list:
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        if _unwrap_base_name(target) == "dataclass":
            return True
    return False


def _is_enum_class(node: ast.ClassDef) -> bool:
    return any(_unwrap_base_name(base) in _ENUM_BASE_NAMES for base in node.bases)


def _class_kind_label(node: ast.ClassDef) -> str:
    if is_protocol_class(node):
        return "protocol"
    if _is_dataclass(node):
        return "dataclass"
    if _is_enum_class(node):
        return "enum"
    return "class"


def _summarize_class(node: ast.ClassDef) -> list[str]:
    lines = [f"  - `{_class_kind_label(node)} {node.name}`"]
    for method in public_methods(node):
        lines.append(f"    - `{format_function_signature(method, drop_self=True)}`")
    return lines


def summarize_python_source(path: Path) -> list[str]:
    """Summarize public top-level classes and functions in a Python source file."""
    module, error = parse_python_module(path)
    if error is not None or module is None:
        return [f"  - (parse error: {error})"]

    summaries: list[str] = []
    for stmt in module.body:
        if isinstance(stmt, ast.ClassDef) and not stmt.name.startswith("_"):
            summaries.extend(_summarize_class(stmt))
        elif (
            isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef))
            and not stmt.name.startswith("_")
        ):
            summaries.append(f"  - `{format_function_signature(stmt)}`")
    return summaries


def _validate_layer_entry(entry: object) -> str:
    if not isinstance(entry, str):
        raise ValueError(
            "Invalid 'source_layers' in .agents/project.json: "
            + "each entry must be a non-empty string."
        )
    cleaned = entry.strip().strip("/")
    if not cleaned:
        raise ValueError(
            "Invalid 'source_layers' in .agents/project.json: "
            + "layer names must not be empty."
        )
    return cleaned


def resolve_source_layers(
    config: Mapping[str, Any] | None,
) -> tuple[str, ...]:
    """Resolve configured source layer subdirs, defaulting to domain/adapters/ui."""
    if not config or "source_layers" not in config or config["source_layers"] is None:
        return DEFAULT_PYTHON_SOURCE_LAYERS
    raw_layers = config["source_layers"]
    if not isinstance(raw_layers, list) or not raw_layers:
        raise ValueError(
            "Invalid 'source_layers' in .agents/project.json: "
            + "must be a non-empty array of strings."
        )
    return tuple(_validate_layer_entry(item) for item in cast(list[object], raw_layers))


def _format_layer_heading(layer: str) -> str:
    parts: list[str] = []
    for part in layer.split("/"):
        lower = part.lower()
        parts.append(
            _UPPERCASE_LAYER_NAMES.get(
                lower, part.replace("_", " ").replace("-", " ").title()
            )
        )
    return " / ".join(parts)


def _format_source_section(
    title: str, files: list[Path], repo_root: Path
) -> list[str]:
    entries: list[str] = []
    for path in files:
        summary = summarize_python_source(path)
        if path.name == "__init__.py" and not summary:
            continue
        rel = path.relative_to(repo_root).as_posix()
        entries.append(f"- `{rel}`")
        entries.extend(summary)
    return [f"### {title}", *(entries or ["- (none)"])]


def extract_python_sources_map(
    repo_root: Path,
    sources_rel: str = "src",
    *,
    source_layers: tuple[str, ...] | None = None,
) -> list[str]:
    """Summarize configured Hexagonal Python layers and root composition files."""
    sources_dir = repo_root / sources_rel
    if not sources_dir.is_dir():
        return [f"({sources_rel} directory not found)"]

    layers = source_layers if source_layers is not None else DEFAULT_PYTHON_SOURCE_LAYERS
    lines: list[str] = []
    for layer in layers:
        layer_dir = sources_dir / layer
        files = find_python_files(layer_dir) if layer_dir.is_dir() else []
        title = f"{_format_layer_heading(layer)} (`{sources_rel}/{layer}/`)"
        lines.extend(_format_source_section(title, files, repo_root))

    root_files = sorted(p for p in sources_dir.glob("*.py") if p.is_file())
    lines.extend(
        _format_source_section(
            f"Composition Root (`{sources_rel}/`)", root_files, repo_root
        )
    )
    return lines


__all__ = [
    "DEFAULT_PYTHON_SOURCE_LAYERS",
    "extract_python_sources_map",
    "find_python_files",
    "first_docstring_line",
    "format_function_signature",
    "is_protocol_class",
    "is_testcase_class",
    "parse_python_module",
    "public_methods",
    "resolve_source_layers",
    "summarize_python_source",
]
