"""Comment-aware detection of newly added Python inline lint/type disables."""

from __future__ import annotations

import io
import re
import tokenize

from guard_models import Finding


_TYPE_IGNORE_RE = re.compile(r"#\s*(type|pyright):\s*ignore\b", re.IGNORECASE)
_RUFF_CODE_RE = re.compile(r"^([A-Z]+)([0-9]*)$")
_BARE_NOQA_RE = re.compile(r"#\s*noqa\s*(?:$|(?!:))", re.IGNORECASE)
_NOQA_CODES_RE = re.compile(
    r"#\s*noqa:\s*([A-Za-z0-9]+(?:\s*,\s*[A-Za-z0-9]+)*)",
    re.IGNORECASE,
)
_PYLINT_DISABLE_RE = re.compile(
    r"#\s*pylint:\s*disable(?:-(?:next|line))?=",
    re.IGNORECASE,
)


def _parse_ruff_selectors(select: str) -> tuple[tuple[str, str], ...]:
    selectors: list[tuple[str, str]] = []
    for part in select.split(","):
        match = _RUFF_CODE_RE.match(part.strip().upper())
        if match is not None:
            selectors.append((match.group(1), match.group(2)))
    return tuple(selectors)


def _code_matches_selectors(
    code: str, selectors: tuple[tuple[str, str], ...]
) -> bool:
    match = _RUFF_CODE_RE.match(code.strip().upper())
    if match is None:
        return False
    letters, digits = match.group(1), match.group(2)
    return any(
        sel_letters == "ALL"
        or (letters == sel_letters and digits.startswith(sel_digits))
        for sel_letters, sel_digits in selectors
    )


def _has_blocked_noqa(
    comment: str, selectors: tuple[tuple[str, str], ...]
) -> bool:
    if _BARE_NOQA_RE.search(comment):
        return True
    match = _NOQA_CODES_RE.search(comment)
    if match is None:
        return False
    return any(
        _code_matches_selectors(part, selectors)
        for part in match.group(1).split(",")
    )


def _comment_disable_codes(
    comment: str, selectors: tuple[tuple[str, str], ...]
) -> list[str]:
    codes: list[str] = []
    if _TYPE_IGNORE_RE.search(comment):
        codes.append("type-ignore")
    if _has_blocked_noqa(comment, selectors):
        codes.append("noqa-disable")
    if _PYLINT_DISABLE_RE.search(comment):
        codes.append("pylint-disable")
    return codes


def find_inline_disables(
    current_source: str,
    added_lines: set[int] | None,
    ruff_select: str,
) -> tuple[Finding, ...]:
    """Return findings for newly added inline type/noqa/pylint suppressions."""
    selectors = _parse_ruff_selectors(ruff_select)
    hits: list[Finding] = []
    try:
        tokens = tokenize.generate_tokens(io.StringIO(current_source).readline)
        for tok in tokens:
            if tok.type != tokenize.COMMENT:
                continue
            line_no = tok.start[0]
            if added_lines is not None and line_no not in added_lines:
                continue
            msg = f"Added inline suppression is blocked: {tok.string.strip()}"
            for code in _comment_disable_codes(tok.string, selectors):
                hits.append(
                    Finding(guard="python", line=line_no, code=code, message=msg)
                )
    except (tokenize.TokenError, IndentationError):
        return ()
    return tuple(hits)


__all__ = ["find_inline_disables"]
