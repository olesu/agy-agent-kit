"""Comment-aware detection of newly added inline complexity suppressions."""

from __future__ import annotations

import io
import re
import tokenize
from typing import Literal

from complexity_models import SuppressionHit


Language = Literal["python", "swift"]

_HUNK_HEADER_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")

_PY_NOQA_BARE_RE = re.compile(r"#\s*noqa\s*(?:$|(?!:))", re.IGNORECASE)
_PY_NOQA_CODES_RE = re.compile(
    r"#\s*noqa:\s*[^\n]*\b(C901|PLR0911|PLR0912|PLR0913|PLR0915)\b",
    re.IGNORECASE,
)
_PY_COMPLEXIPY_RE = re.compile(r"#\s*complexipy:\s*ignore\b", re.IGNORECASE)
_PY_PYLINT_RE = re.compile(
    r"#\s*pylint:\s*disable=[^\n]*\btoo-many-(branches|returns|statements|arguments)\b",
    re.IGNORECASE,
)
_PY_SUPPRESSION_PATTERNS = (
    _PY_NOQA_BARE_RE,
    _PY_NOQA_CODES_RE,
    _PY_COMPLEXIPY_RE,
    _PY_PYLINT_RE,
)

_SWIFT_DISABLE_RE = re.compile(
    r"swiftlint:disable(?::(?:next|this|previous))?\s+[^\n]*\b"
    + r"(cyclomatic_complexity|nesting|function_body_length|all)\b"
)


def _match_python_comment(comment: str) -> str | None:
    stripped = comment.strip()
    for pattern in _PY_SUPPRESSION_PATTERNS:
        if pattern.search(stripped):
            return stripped
    return None


def _scan_python_suppressions(source: str) -> tuple[SuppressionHit, ...]:
    hits: list[SuppressionHit] = []
    try:
        tokens = tokenize.generate_tokens(io.StringIO(source).readline)
        for tok in tokens:
            if tok.type != tokenize.COMMENT:
                continue
            directive = _match_python_comment(tok.string)
            if directive is not None:
                hits.append(SuppressionHit(line=tok.start[0], directive=directive))
    except (tokenize.TokenError, IndentationError):
        return ()
    return tuple(hits)


def _advance_string(line: str, idx: int) -> tuple[int, bool]:
    if line[idx] == "\\" and idx + 1 < len(line):
        return idx + 2, True
    if line[idx] == '"':
        return idx + 1, False
    return idx + 1, True


def _extract_swift_line_comments(
    line: str,
    in_block: bool,
) -> tuple[list[str], bool]:
    comments: list[str] = []
    in_string = False
    idx = 0
    length = len(line)
    while idx < length:
        if in_block:
            end = line.find("*/", idx)
            if end == -1:
                comments.append(line[idx:])
                return comments, True
            comments.append(line[idx:end])
            idx = end + 2
            in_block = False
        elif in_string:
            idx, in_string = _advance_string(line, idx)
        else:
            idx, in_block, in_string, span = _scan_swift_code_char(line, idx)
            if span is not None:
                comments.append(span)
                if not in_block:
                    break
    return comments, in_block


def _scan_swift_code_char(
    line: str,
    idx: int,
) -> tuple[int, bool, bool, str | None]:
    two = line[idx : idx + 2]
    if two == "//":
        return len(line), False, False, line[idx + 2 :]
    if two == "/*":
        return idx + 2, True, False, None
    if line[idx] == '"':
        return idx + 1, False, True, None
    return idx + 1, False, False, None


def _scan_swift_suppressions(source: str) -> tuple[SuppressionHit, ...]:
    hits: list[SuppressionHit] = []
    in_block = False
    for line_no, line in enumerate(source.splitlines(), start=1):
        comments, in_block = _extract_swift_line_comments(line, in_block)
        for comment in comments:
            match = _SWIFT_DISABLE_RE.search(comment)
            if match:
                hits.append(SuppressionHit(line=line_no, directive=match.group(0).strip()))
                break
    return tuple(hits)


def find_file_suppressions(source: str, language: Language) -> tuple[SuppressionHit, ...]:
    """Return all inline complexity-suppression comments in source."""
    if language == "python":
        return _scan_python_suppressions(source)
    return _scan_swift_suppressions(source)


def parse_added_line_numbers(diff_text: str) -> set[int]:
    """Parse added/modified new-file line numbers from unified diff text."""
    added: set[int] = set()
    new_line = 0
    for line in diff_text.splitlines():
        match = _HUNK_HEADER_RE.match(line)
        if match:
            new_line = int(match.group(1))
            continue
        if line.startswith("+++") or line.startswith("---"):
            continue
        if line.startswith("+"):
            added.add(new_line)
            new_line += 1
        elif not line.startswith("-"):
            new_line += 1
    return added


def find_added_suppressions(
    diff_text: str | None,
    current_source: str,
    language: Language,
) -> tuple[SuppressionHit, ...]:
    """Return suppression comments on added lines (or whole file if untracked)."""
    all_hits = find_file_suppressions(current_source, language)
    if diff_text is None:
        return all_hits
    added_lines = parse_added_line_numbers(diff_text)
    if not added_lines:
        return ()
    return tuple(hit for hit in all_hits if hit.line in added_lines)
