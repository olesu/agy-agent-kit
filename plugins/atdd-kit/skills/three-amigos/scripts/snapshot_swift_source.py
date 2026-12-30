"""Swift source file scanning and member summarization for Three Amigos snapshots."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re

TOP_LEVEL_TYPE_RE = re.compile(
    r"^(?:(?:@[A-Za-z_][A-Za-z0-9_]*(?:\([^)]*\))?|"
    + r"public|internal|open|final|nonisolated)\s+)*"
    + r"(protocol|struct|class|enum|actor)\s+([A-Za-z_][A-Za-z0-9_]*)\b"
)
ENUM_CASE_RE = re.compile(r"^case\s+(.+)$")
NESTED_PUBLIC_ENUM_RE = re.compile(
    r"^(?:(?:nonisolated|public)\s+)*public\s+enum\s+([A-Za-z_][A-Za-z0-9_]*)\b"
)
PRIVATE_MODIFIER_RE = re.compile(r"\b(?:private|fileprivate)\b")
SOURCE_LOC_PARAM_RE = re.compile(
    r",?\s*sourceLocation:\s*SourceLocation\s*=\s*#_sourceLocation"
)
PROTOCOL_FUNC_RE = re.compile(r"^(?:nonisolated\s+)?func\s+")
PUBLIC_FUNC_RE = re.compile(
    r"^(?:nonisolated\s+|static\s+|mutating\s+)*public\s+"
    + r"(?:nonisolated\s+|static\s+|mutating\s+)*func\s+"
)
PUBLIC_OR_NONISOLATED_FUNC_RE = re.compile(
    r"^(?:public|nonisolated\s+public)\s+func\s+"
)
PUBLIC_PREFIX_RE = re.compile(r"\b(?:public|nonisolated)\s+")


@dataclass
class SwiftLexerState:
    """Tracks multi-line Swift comment, string, and interpolation state."""

    block_comment: bool = False
    in_string: bool = False
    interp_parens: list[int] = field(default_factory=list[int])


@dataclass
class _SourceScanState:
    """Tracks active Swift top-level type while walking source lines."""

    lexer: SwiftLexerState = field(default_factory=SwiftLexerState)
    brace_depth: int = 0
    active_kind: str | None = None
    active_depth: int | None = None


def _is_visible_swift_file(path: Path, base_dir: Path) -> bool:
    if not path.is_file():
        return False
    return not any(
        part.startswith(".") for part in path.relative_to(base_dir).parts
    )


def find_swift_files(directory: Path) -> list[Path]:
    """Return sorted .swift files recursively, skipping hidden subtrees."""
    return sorted(
        path
        for path in directory.rglob("*.swift")
        if _is_visible_swift_file(path, directory)
    )


def normalize_signature(raw: str) -> str:
    """Collapse whitespace and remove trailing SourceLocation defaults."""
    collapsed = re.sub(r"\s+", " ", raw.strip())
    collapsed = collapsed.replace("( ", "(").replace(" )", ")").replace(" ,", ",")
    collapsed = SOURCE_LOC_PARAM_RE.sub("", collapsed)
    collapsed = re.sub(r"\(\s*,\s*", "(", collapsed)
    return re.sub(r"\s+", " ", collapsed).strip()


def _scan_signature_line(
    line: str, paren_depth: int, saw_paren: bool
) -> tuple[int, bool, bool]:
    for ch in line:
        if ch == "(":
            paren_depth += 1
            saw_paren = True
        elif ch == ")":
            paren_depth -= 1
        elif ch == "{" and (not saw_paren or paren_depth <= 0):
            return paren_depth, saw_paren, True
    return paren_depth, saw_paren, False


def collect_func_signature(lines: list[str], start_idx: int) -> tuple[str, int]:
    """Collect a possibly multi-line Swift func signature up to '{' or EOL."""
    parts: list[str] = []
    paren_depth = 0
    saw_paren = False

    for idx in range(start_idx, len(lines)):
        line = lines[idx].strip()
        parts.append(line)
        paren_depth, saw_paren, hit_brace = _scan_signature_line(
            line, paren_depth, saw_paren
        )
        if hit_brace:
            before_brace = " ".join(parts).split("{", 1)[0].strip()
            return normalize_signature(before_brace), idx
        if saw_paren and paren_depth <= 0 and "{" not in line:
            return normalize_signature(" ".join(parts)), idx

    return normalize_signature(" ".join(parts)), len(lines) - 1


def _consume_block_comment(
    line: str, idx: int, state: SwiftLexerState
) -> tuple[str, int]:
    nxt = line[idx + 1] if idx + 1 < len(line) else ""
    if line[idx] == "*" and nxt == "/":
        state.block_comment = False
        return "  ", idx + 2
    return " ", idx + 1


def _consume_string_char(
    line: str, idx: int, state: SwiftLexerState
) -> tuple[str, int]:
    ch = line[idx]
    nxt = line[idx + 1] if idx + 1 < len(line) else ""
    if ch == "\\" and nxt == "(":
        state.interp_parens.append(1)
        state.in_string = False
        return "  ", idx + 2
    if ch == "\\":
        padding = "  " if idx + 1 < len(line) else " "
        return padding, idx + 2
    if ch == '"':
        state.in_string = False
    return " ", idx + 1


def _consume_interp_paren(ch: str, state: SwiftLexerState) -> str | None:
    if not state.interp_parens:
        return None
    if ch == "(":
        state.interp_parens[-1] += 1
        return ch
    if ch == ")":
        state.interp_parens[-1] -= 1
        if state.interp_parens[-1] == 0:
            state.interp_parens.pop()
            state.in_string = True
            return " "
    return None


def _consume_code_char(
    line: str, idx: int, state: SwiftLexerState
) -> tuple[str, int, bool]:
    ch = line[idx]
    nxt = line[idx + 1] if idx + 1 < len(line) else ""
    if ch == "/" and nxt == "/":
        return "", len(line), True
    if ch == "/" and nxt == "*":
        state.block_comment = True
        return "  ", idx + 2, False
    if ch == '"':
        state.in_string = True
        return " ", idx + 1, False
    interp_chunk = _consume_interp_paren(ch, state)
    if interp_chunk is not None:
        return interp_chunk, idx + 1, False
    return ch, idx + 1, False


def strip_comments_and_strings(line: str, state: SwiftLexerState) -> str:
    """Replace Swift comments and string contents with spaces while keeping braces accurate."""
    out: list[str] = []
    idx = 0
    length = len(line)
    while idx < length:
        if state.block_comment:
            chunk, idx = _consume_block_comment(line, idx, state)
        elif state.in_string:
            chunk, idx = _consume_string_char(line, idx, state)
        else:
            chunk, idx, stop_line = _consume_code_char(line, idx, state)
            if stop_line:
                break
        out.append(chunk)
    return "".join(out)


def _is_public_or_protocol_func(
    active_kind: str | None, clean_stripped: str
) -> bool:
    if active_kind == "protocol" and PROTOCOL_FUNC_RE.match(clean_stripped):
        return True
    if PUBLIC_FUNC_RE.match(clean_stripped):
        return True
    return active_kind != "protocol" and bool(
        PUBLIC_OR_NONISOLATED_FUNC_RE.match(clean_stripped)
    )


def _reset_if_exited(scan: _SourceScanState) -> None:
    if scan.active_depth is not None and scan.brace_depth <= scan.active_depth:
        scan.active_kind = None
        scan.active_depth = None


def _try_enter_top_level_type(
    clean_stripped: str, scan: _SourceScanState, summaries: list[str]
) -> None:
    if not clean_stripped or PRIVATE_MODIFIER_RE.search(clean_stripped):
        return
    type_match = TOP_LEVEL_TYPE_RE.match(clean_stripped)
    if type_match is None:
        return
    scan.active_kind = type_match.group(1)
    scan.active_depth = 0
    summaries.append(f"  - `{scan.active_kind} {type_match.group(2)}`")


def _record_type_member(
    file_lines: list[str],
    idx: int,
    code_line: str,
    scan: _SourceScanState,
    summaries: list[str],
) -> int:
    clean_stripped = code_line.strip()
    if scan.active_kind == "enum":
        case_match = ENUM_CASE_RE.match(clean_stripped)
        if case_match:
            summaries.append(f"    - `case {case_match.group(1)}`")

    nested_enum = NESTED_PUBLIC_ENUM_RE.match(clean_stripped)
    if nested_enum:
        summaries.append(f"    - `enum {nested_enum.group(1)}`")

    if not _is_public_or_protocol_func(scan.active_kind, clean_stripped):
        scan.brace_depth += code_line.count("{") - code_line.count("}")
        _reset_if_exited(scan)
        return idx + 1

    sig, end_idx = collect_func_signature(file_lines, idx)
    clean_sig = PUBLIC_PREFIX_RE.sub("", sig).strip()
    summaries.append(f"    - `{clean_sig}`")
    scan.brace_depth += code_line.count("{") - code_line.count("}")
    for span_idx in range(idx + 1, end_idx + 1):
        span_code = strip_comments_and_strings(file_lines[span_idx], scan.lexer)
        scan.brace_depth += span_code.count("{") - span_code.count("}")
    _reset_if_exited(scan)
    return end_idx + 1


def summarize_swift_source(path: Path) -> list[str]:
    """Summarize non-private types and public/protocol members in a Swift source file."""
    file_lines = path.read_text(encoding="utf-8").splitlines()
    scan = _SourceScanState()
    summaries: list[str] = []

    idx = 0
    while idx < len(file_lines):
        code_line = strip_comments_and_strings(file_lines[idx], scan.lexer)
        clean_stripped = code_line.strip()
        if scan.brace_depth == 0:
            _try_enter_top_level_type(clean_stripped, scan, summaries)
        elif (
            scan.active_depth is not None
            and scan.brace_depth == scan.active_depth + 1
            and clean_stripped
        ):
            idx = _record_type_member(file_lines, idx, code_line, scan, summaries)
            continue
        scan.brace_depth += code_line.count("{") - code_line.count("}")
        _reset_if_exited(scan)
        idx += 1

    return summaries


def _list_layer_swift_files(layer_dir: Path) -> list[Path]:
    return find_swift_files(layer_dir) if layer_dir.is_dir() else []


def extract_sources_map(
    repo_root: Path, sources_rel: str = "Sources"
) -> list[str]:
    """Summarize Hexagonal layers under sources_rel (Domain, Adapters, UI, root)."""
    sources_dir = repo_root / sources_rel
    if not sources_dir.is_dir():
        return [f"({sources_rel} directory not found)"]

    sections = [
        (f"Domain (`{sources_rel}/Domain/`)", _list_layer_swift_files(sources_dir / "Domain")),
        (f"Adapters (`{sources_rel}/Adapters/`)", _list_layer_swift_files(sources_dir / "Adapters")),
        (f"UI (`{sources_rel}/UI/`)", _list_layer_swift_files(sources_dir / "UI")),
        (f"Composition Root (`{sources_rel}/`)", sorted(sources_dir.glob("*.swift"))),
    ]

    lines: list[str] = []
    for title, files in sections:
        lines.append(f"### {title}")
        if not files:
            lines.append("- (none)")
            continue
        for path in files:
            rel = path.relative_to(repo_root).as_posix()
            lines.append(f"- `{rel}`")
            lines.extend(summarize_swift_source(path))
    return lines
