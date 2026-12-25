"""Copy-paste / clone guard detecting newly duplicated multi-line code blocks."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from fnmatch import fnmatch
from pathlib import PurePosixPath

from guard_models import Finding, StaticGuardPolicy, parse_added_line_numbers


CLONE_SOURCE_SUFFIXES = frozenset({".py", ".swift", ".sh", ".bash"})
_DELIMITERS = frozenset({"{", "}", "(", ")", "[", "]", "),", "},", "],", '"""', "'''"})
_COMMENT_PREFIXES: dict[str, tuple[str, ...]] = {
    ".py": ("#",),
    ".sh": ("#",),
    ".bash": ("#",),
    ".swift": ("//", "/*", "*"),
}
_IMPORT_PREFIXES: dict[str, tuple[str, ...]] = {
    ".py": ("import ", "from "),
    ".swift": ("import ",),
}


def _match_glob(rel_path: str, pattern: str) -> bool:
    if pattern.startswith("**/"):
        return fnmatch(rel_path, pattern[3:]) or fnmatch(rel_path, pattern)
    if pattern.endswith("/**"):
        return fnmatch(rel_path, pattern[:-3]) or fnmatch(rel_path, pattern[:-2] + "*")
    return fnmatch(rel_path, pattern)


def is_clone_excluded(rel_path: str, globs: Sequence[str]) -> bool:
    """Return True if rel_path matches any clone-exclusion glob."""
    normalized = PurePosixPath(rel_path).as_posix().removeprefix("./")
    return any(_match_glob(normalized, pat) for pat in globs)


def _should_skip_line(stripped: str, suffix: str) -> bool:
    if not stripped or stripped in _DELIMITERS:
        return True
    if stripped.startswith(_COMMENT_PREFIXES.get(suffix, ())):
        return True
    return stripped.startswith(_IMPORT_PREFIXES.get(suffix, ()))


def normalize_code_lines(source: str, suffix: str) -> list[tuple[int, str]]:
    """Return (line_no, normalized_text) pairs skipping blanks, comments, and imports."""
    entries: list[tuple[int, str]] = []
    for line_no, raw in enumerate(source.splitlines(), start=1):
        stripped = raw.strip()
        if _should_skip_line(stripped, suffix):
            continue
        entries.append((line_no, " ".join(stripped.split())))
    return entries


def _window_touches_added(
    entries: list[tuple[int, str]],
    start_idx: int,
    win: int,
    added: set[int] | None,
) -> bool:
    if added is None:
        return True
    return any(entries[k][0] in added for k in range(start_idx, start_idx + win))


def _window_key(entries: list[tuple[int, str]], start_idx: int, win: int) -> tuple[str, ...]:
    return tuple(entries[k][1] for k in range(start_idx, start_idx + win))


def _find_internal_clones(
    entries: list[tuple[int, str]], win: int, added: set[int] | None
) -> list[Finding]:
    seen: dict[tuple[str, ...], int] = {}
    findings: list[Finding] = []
    idx = 0
    limit = len(entries) - win + 1
    while idx < limit:
        key = _window_key(entries, idx, win)
        first_idx = seen.get(key)
        if first_idx is None:
            seen[key] = idx
            idx += 1
            continue
        if idx >= first_idx + win and _window_touches_added(entries, idx, win, added):
            line_no = entries[idx][0]
            first_line = entries[first_idx][0]
            findings.append(
                Finding(
                    "clone",
                    line_no,
                    "duplicate-block",
                    f"Duplicated {win}-line block (first seen at line {first_line}).",
                )
            )
            idx += win
            continue
        idx += 1
    return findings


def _index_peer_windows(
    rel_path: str,
    peer_sources: Mapping[str, str],
    suffix: str,
    win: int,
) -> dict[tuple[str, ...], tuple[str, int]]:
    norm_self = PurePosixPath(rel_path).as_posix().removeprefix("./")
    index: dict[tuple[str, ...], tuple[str, int]] = {}
    for peer_rel, peer_src in peer_sources.items():
        norm_peer = PurePosixPath(peer_rel).as_posix().removeprefix("./")
        if norm_peer == norm_self:
            continue
        peer_entries = normalize_code_lines(peer_src, suffix)
        for idx in range(len(peer_entries) - win + 1):
            key = _window_key(peer_entries, idx, win)
            index.setdefault(key, (norm_peer, peer_entries[idx][0]))
    return index


def _find_cross_file_clones(
    entries: list[tuple[int, str]],
    rel_path: str,
    peer_sources: Mapping[str, str],
    suffix: str,
    win: int,
    added: set[int] | None,
) -> list[Finding]:
    peer_index = _index_peer_windows(rel_path, peer_sources, suffix, win)
    if not peer_index:
        return []
    findings: list[Finding] = []
    idx = 0
    limit = len(entries) - win + 1
    while idx < limit:
        match = peer_index.get(_window_key(entries, idx, win))
        if match is not None and _window_touches_added(entries, idx, win, added):
            peer_rel, peer_line = match
            findings.append(
                Finding(
                    "clone",
                    entries[idx][0],
                    "cross-file-clone",
                    f"Duplicated {win}-line block also in {peer_rel}:{peer_line}.",
                )
            )
            idx += win
            continue
        idx += 1
    return findings


def check_clones(
    rel_path: str,
    current_source: str,
    diff_text: str | None,
    policy: StaticGuardPolicy,
    *,
    peer_sources: Mapping[str, str] | None = None,
) -> tuple[Finding, ...]:
    """Detect newly introduced internal and cross-file duplicate code blocks."""
    if not policy.clone_guard:
        return ()
    suffix = PurePosixPath(rel_path).suffix.lower()
    if suffix not in CLONE_SOURCE_SUFFIXES:
        return ()
    if is_clone_excluded(rel_path, policy.clone_exclude_globs):
        return ()
    entries = normalize_code_lines(current_source, suffix)
    win = policy.clone_min_lines
    if len(entries) < win:
        return ()
    added = parse_added_line_numbers(diff_text) if diff_text is not None else None
    findings = _find_internal_clones(entries, win, added)
    if peer_sources:
        findings.extend(
            _find_cross_file_clones(entries, rel_path, peer_sources, suffix, win, added)
        )
    return tuple(findings)
