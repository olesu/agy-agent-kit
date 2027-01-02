"""Structural scanner for Swift files: NLOC, top-level types, extensions, and WMC."""

from __future__ import annotations

from dataclasses import dataclass
import re

from complexity_models import FileMetrics, FunctionMetric, TypeMetric


_TYPE_DECL_RE = re.compile(
    r"^\s*(?:@[A-Za-z_][A-Za-z0-9_]*(?:\([^)]*\))?\s+)*"
    + r"(?:(?:public|internal|private|fileprivate|open|final|indirect|nonisolated)\s+)*"
    + r"(struct|class|actor|enum|extension)\s+([A-Za-z_][A-Za-z0-9_]*)"
)
_MEMBER_DECL_RE = re.compile(
    r"^\s*(?:@[A-Za-z_][A-Za-z0-9_]*(?:\([^)]*\))?\s+)*"
    + r"(?:(?:public|internal|private|fileprivate|open|override|static|class|final|"
    + r"mutating|nonmutating|nonisolated|required|convenience|async)\s+)*"
    + r"(?:func\s+[A-Za-z_][A-Za-z0-9_]*|init\??\s*[(<]|subscript\s*[(<])"
)


@dataclass(slots=True)
class _RawBlock:
    kind: str
    name: str
    line: int
    method_count: int = 0
    body_code_lines: int = 0


def _advance_swift_string(line: str, idx: int) -> tuple[int, bool]:
    if line[idx] == "\\" and idx + 1 < len(line):
        return idx + 2, True
    if line[idx] == '"':
        return idx + 1, False
    return idx + 1, True


def _strip_code_char(line: str, idx: int) -> tuple[int, bool, bool, str]:
    two = line[idx : idx + 2]
    if two == "//":
        return len(line), False, False, ""
    if two == "/*":
        return idx + 2, True, False, ""
    if line[idx] == '"':
        return idx + 1, False, True, ""
    return idx + 1, False, False, line[idx]


def _strip_swift_line(line: str, in_block: bool) -> tuple[str, bool]:
    out: list[str] = []
    in_string = False
    idx = 0
    length = len(line)
    while idx < length:
        if in_block:
            end = line.find("*/", idx)
            if end == -1:
                return "".join(out), True
            idx = end + 2
            in_block = False
        elif in_string:
            idx, in_string = _advance_swift_string(line, idx)
        else:
            idx, in_block, in_string, ch = _strip_code_char(line, idx)
            if ch:
                out.append(ch)
            elif line[idx : idx + 2] == "//" or idx == length:
                break
    return "".join(out), in_block


def strip_swift_comments_and_strings(source: str) -> list[str]:
    """Return source lines with comments and string literal bodies stripped."""
    stripped: list[str] = []
    in_block = False
    for line in source.splitlines():
        clean, in_block = _strip_swift_line(line, in_block)
        stripped.append(clean)
    return stripped


@dataclass(slots=True)
class _ScanState:
    depth: int = 0
    active: _RawBlock | None = None
    free_funcs: int = 0
    primaries: list[_RawBlock] | None = None
    extensions: list[_RawBlock] | None = None

    def __post_init__(self) -> None:
        if self.primaries is None:
            self.primaries = []
        if self.extensions is None:
            self.extensions = []


def _record_top_level(state: _ScanState, clean: str, line_no: int) -> None:
    type_match = _TYPE_DECL_RE.match(clean)
    if type_match is None:
        if _MEMBER_DECL_RE.match(clean):
            state.free_funcs += 1
        return
    block = _RawBlock(kind=type_match.group(1), name=type_match.group(2), line=line_no)
    target_list = state.extensions if block.kind == "extension" else state.primaries
    assert target_list is not None
    target_list.append(block)
    if "{" in clean:
        state.active = block


def _record_declaration(state: _ScanState, clean: str, line_no: int) -> None:
    if state.depth == 0:
        _record_top_level(state, clean, line_no)
        return
    if state.depth == 1 and state.active is not None and _MEMBER_DECL_RE.match(clean):
        state.active.method_count += 1


def _scan_swift_structure(stripped_lines: list[str]) -> _ScanState:
    state = _ScanState()
    for line_no, clean in enumerate(stripped_lines, start=1):
        has_code = bool(clean.strip())
        _record_declaration(state, clean, line_no)
        if has_code and state.active is not None and state.depth >= 1:
            state.active.body_code_lines += 1
        state.depth = max(state.depth + clean.count("{") - clean.count("}"), 0)
        if state.depth == 0:
            state.active = None
    return state


def _is_substantive_swift(block: _RawBlock) -> bool:
    if block.kind in {"class", "actor"}:
        return True
    return block.method_count >= 1 or block.body_code_lines > 25


def _merge_blocks(state: _ScanState) -> tuple[list[_RawBlock], int]:
    primaries = state.primaries or []
    extensions = state.extensions or []
    by_name = {block.name: block for block in primaries}
    unmatched_methods = 0
    for ext in extensions:
        target = by_name.get(ext.name)
        if target is not None:
            target.method_count += ext.method_count
            target.body_code_lines += ext.body_code_lines
        else:
            unmatched_methods += ext.method_count
    return primaries, unmatched_methods


def _compute_type_metrics(
    primaries: list[_RawBlock],
    branching_functions: tuple[FunctionMetric, ...],
) -> tuple[TypeMetric, ...]:
    metrics: list[TypeMetric] = []
    for block in primaries:
        prefix = f"{block.name}."
        matching = [fn for fn in branching_functions if fn.name.startswith(prefix)]
        straight_line = max(block.method_count - len(matching), 0)
        wmc = sum(fn.cyclomatic for fn in matching) + straight_line
        metrics.append(
            TypeMetric(
                name=block.name,
                line=block.line,
                wmc=wmc,
                method_count=block.method_count,
                substantive=_is_substantive_swift(block),
            )
        )
    return tuple(metrics)


def _compute_total_cyclomatic(
    branching_functions: tuple[FunctionMetric, ...],
    total_declared: int,
) -> int:
    if total_declared == 0 and not branching_functions:
        return 0
    return 1 + sum(fn.cyclomatic - 1 for fn in branching_functions)


def build_swift_file_metrics(
    source: str,
    branching_functions: tuple[FunctionMetric, ...],
) -> FileMetrics:
    """Combine SwiftLint branching metrics with structural Swift type and NLOC metrics."""
    stripped = strip_swift_comments_and_strings(source)
    code_lines = sum(1 for line in stripped if line.strip())
    state = _scan_swift_structure(stripped)
    primaries, unmatched_ext_methods = _merge_blocks(state)
    types = _compute_type_metrics(primaries, branching_functions)
    total_declared = (
        sum(block.method_count for block in primaries)
        + unmatched_ext_methods
        + state.free_funcs
    )
    total_cc = _compute_total_cyclomatic(branching_functions, total_declared)
    return FileMetrics(
        functions=branching_functions,
        total_cyclomatic=total_cc,
        types=types,
        code_lines=code_lines,
    )
