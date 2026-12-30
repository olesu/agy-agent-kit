"""Swift ATDD layer extractors (specs, DSL, driver protocols) for Three Amigos snapshots."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re

from snapshot_swift_source import (
    SwiftLexerState,
    collect_func_signature,
    extract_sources_map,
    find_swift_files,
    strip_comments_and_strings,
)

SUITE_RE = re.compile(r'@Suite\("([^"]+)"\)')
TEST_RE = re.compile(r'@Test\("([^"]+)"\)')
FUNC_NAME_RE = re.compile(r"\bfunc\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(")
STRUCT_RE = re.compile(r"\bstruct\s+([A-Za-z_][A-Za-z0-9_]*)\b")
PUBLIC_DSL_STRUCT_RE = re.compile(r"\bpublic\s+struct\s+([A-Za-z_][A-Za-z0-9_]*DSL)\b")
PUBLIC_FUNC_DECL_RE = re.compile(r"^public\s+func\s+")
LEADING_PUBLIC_RE = re.compile(r"^public\s+")
PROTOCOL_DECL_RE = re.compile(
    r"^(?:(?:@[A-Za-z_][A-Za-z0-9_]*(?:\([^)]*\))?|"
    + r"public|internal|nonisolated)\s+)*"
    + r"protocol\s+([A-Za-z_][A-Za-z0-9_]*)\b"
)


@dataclass
class _DslScanState:
    """Tracks the active Swift DSL struct while scanning lines."""

    current_dsl: str | None = None
    brace_depth: int = 0
    dsl_depth: int | None = None
    methods: list[str] = field(default_factory=list[str])


def _extract_test_entries(file_lines: list[str]) -> list[str]:
    entries: list[str] = []
    pending_test_desc: str | None = None
    for file_line in file_lines:
        test_match = TEST_RE.search(file_line)
        if test_match:
            pending_test_desc = test_match.group(1)
            continue
        if pending_test_desc is None:
            continue
        func_match = FUNC_NAME_RE.search(file_line)
        if func_match:
            entries.append(f'  - `{func_match.group(1)}()`: "{pending_test_desc}"')
            pending_test_desc = None
        elif file_line.strip() and not file_line.strip().startswith("@"):
            pending_test_desc = None
    return entries


def _extract_spec_file(path: Path, repo_root: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    suite_match = SUITE_RE.search(text)
    struct_match = STRUCT_RE.search(text)
    rel = path.relative_to(repo_root).as_posix()
    suite_desc = suite_match.group(1) if suite_match else "(no @Suite)"
    struct_name = struct_match.group(1) if struct_match else path.stem
    header = f'- `{rel}` — `@Suite("{suite_desc}")` `struct {struct_name}`'
    return [header, *_extract_test_entries(text.splitlines())]


def extract_specs(
    repo_root: Path, specs_rel: str = "Tests/Specs"
) -> list[str]:
    """Extract @Suite and @Test scenarios from Swift spec files."""
    specs_dir = repo_root / specs_rel
    if not specs_dir.is_dir():
        return [f"({specs_rel} directory not found)"]

    lines: list[str] = []
    for path in find_swift_files(specs_dir):
        lines.extend(_extract_spec_file(path, repo_root))
    return lines or ["(no spec files found)"]


def _format_dsl_block(dsl_name: str, rel: str, methods: list[str]) -> list[str]:
    return [f"- `{dsl_name}` (`{rel}`):", *(f"  - `{method}`" for method in methods)]


def _flush_dsl_if_closed(
    state: _DslScanState, rel: str, lines: list[str]
) -> None:
    if (
        state.current_dsl is not None
        and state.dsl_depth is not None
        and state.brace_depth <= state.dsl_depth
    ):
        lines.extend(_format_dsl_block(state.current_dsl, rel, state.methods))
        state.current_dsl = None
        state.dsl_depth = None
        state.methods = []


def _is_dsl_public_method(state: _DslScanState, stripped: str) -> bool:
    return (
        state.current_dsl is not None
        and state.dsl_depth is not None
        and state.brace_depth == state.dsl_depth + 1
        and bool(PUBLIC_FUNC_DECL_RE.match(stripped))
    )


def _extract_dsl_file(path: Path, repo_root: Path) -> list[str]:
    file_lines = path.read_text(encoding="utf-8").splitlines()
    rel = path.relative_to(repo_root).as_posix()
    state = _DslScanState()
    lines: list[str] = []

    idx = 0
    while idx < len(file_lines):
        stripped = file_lines[idx].strip()
        if state.current_dsl is None:
            match = PUBLIC_DSL_STRUCT_RE.search(stripped)
            if match:
                state.current_dsl = match.group(1)
                state.dsl_depth = state.brace_depth

        if _is_dsl_public_method(state, stripped):
            sig, end_idx = collect_func_signature(file_lines, idx)
            state.methods.append(LEADING_PUBLIC_RE.sub("", sig))
            for span_idx in range(idx, end_idx + 1):
                state.brace_depth += file_lines[span_idx].count("{")
                state.brace_depth -= file_lines[span_idx].count("}")
            _flush_dsl_if_closed(state, rel, lines)
            idx = end_idx + 1
            continue

        state.brace_depth += stripped.count("{") - stripped.count("}")
        _flush_dsl_if_closed(state, rel, lines)
        idx += 1

    return lines


def extract_dsl_surface(
    repo_root: Path, dsl_rel: str = "Tests/Dsl"
) -> list[str]:
    """Extract public DSL methods from Swift DSL files."""
    dsl_dir = repo_root / dsl_rel
    if not dsl_dir.is_dir():
        return [f"({dsl_rel} directory not found)"]

    lines: list[str] = []
    for path in find_swift_files(dsl_dir):
        lines.extend(_extract_dsl_file(path, repo_root))
    return lines or ["(no DSL structs found)"]


@dataclass
class _ProtocolScanState:
    """Tracks the active Swift protocol while scanning lines."""

    current_proto: str | None = None
    brace_depth: int = 0
    proto_depth: int | None = None


def _is_protocol_method_line(state: _ProtocolScanState, stripped: str) -> bool:
    if state.proto_depth is None or state.brace_depth != state.proto_depth + 1:
        return False
    return stripped.startswith("func ") or " func " in stripped


def _try_enter_protocol(
    state: _ProtocolScanState, stripped: str, lines: list[str]
) -> None:
    if state.current_proto is not None or state.brace_depth != 0:
        return
    match = PROTOCOL_DECL_RE.match(stripped)
    if match:
        state.current_proto = match.group(1)
        state.proto_depth = state.brace_depth
        lines.append(f"  - `protocol {state.current_proto}`")


def _reset_protocol_if_closed(state: _ProtocolScanState) -> None:
    if (
        state.current_proto is not None
        and state.proto_depth is not None
        and state.brace_depth <= state.proto_depth
    ):
        state.current_proto = None
        state.proto_depth = None


def _advance_protocol_braces(
    state: _ProtocolScanState,
    file_lines: list[str],
    code_line: str,
    start_idx: int,
    end_idx: int,
    lexer: SwiftLexerState,
) -> None:
    delta = code_line.count("{") - code_line.count("}")
    for pos in range(start_idx + 1, end_idx + 1):
        clean = strip_comments_and_strings(file_lines[pos], lexer)
        delta += clean.count("{") - clean.count("}")
    state.brace_depth += delta
    _reset_protocol_if_closed(state)


def _extract_protocol_lines(file_lines: list[str]) -> list[str]:
    lines: list[str] = []
    state = _ProtocolScanState()
    lexer = SwiftLexerState()

    idx = 0
    while idx < len(file_lines):
        code_line = strip_comments_and_strings(file_lines[idx], lexer)
        stripped = code_line.strip()
        _try_enter_protocol(state, stripped, lines)
        if state.current_proto is not None and _is_protocol_method_line(state, stripped):
            sig, end_idx = collect_func_signature(file_lines, idx)
            lines.append(f"    - `{sig}`")
            _advance_protocol_braces(state, file_lines, code_line, idx, end_idx, lexer)
            idx = end_idx + 1
            continue

        _advance_protocol_braces(state, file_lines, code_line, idx, idx, lexer)
        idx += 1

    return lines


def _extract_driver_file(path: Path, repo_root: Path) -> list[str]:
    file_lines = path.read_text(encoding="utf-8").splitlines()
    proto_lines = _extract_protocol_lines(file_lines)
    if not proto_lines:
        return []
    rel = path.relative_to(repo_root).as_posix()
    return [f"- `{rel}`:", *proto_lines]


def extract_driver_protocols(
    repo_root: Path, driver_rel: str = "Tests/Driver"
) -> list[str]:
    """Extract driver protocols and methods from all Swift files under driver_rel."""
    driver_dir = repo_root / driver_rel
    if not driver_dir.is_dir():
        return [f"({driver_rel} directory not found)"]

    lines: list[str] = []
    for path in find_swift_files(driver_dir):
        lines.extend(_extract_driver_file(path, repo_root))
    return lines or ["(no driver protocols found)"]


__all__ = [
    "extract_driver_protocols",
    "extract_dsl_surface",
    "extract_sources_map",
    "extract_specs",
    "find_swift_files",
]
