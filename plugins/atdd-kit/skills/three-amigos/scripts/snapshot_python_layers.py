"""Layer-diff-gate-aware Python source grouping for Three Amigos snapshots."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from fnmatch import fnmatchcase
from pathlib import Path
import re
from typing import Any, cast

from snapshot_python_source import (
    extract_python_sources_map,
    find_python_files,
    resolve_source_layers,
    summarize_python_source,
)

_ACRONYMS = {"api": "API", "cli": "CLI", "http": "HTTP", "mcp": "MCP", "ui": "UI"}
_LEADING_DOT_SLASH_RE = re.compile(r"^(?:\./)+")


def _norm_glob(raw: str) -> str:
    return _LEADING_DOT_SLASH_RE.sub("", raw.strip().replace("\\", "/"))


def _string_tuple(raw: object) -> tuple[str, ...]:
    if not isinstance(raw, list):
        return ()
    return tuple(
        filter(None, (_norm_glob(item) for item in cast(list[object], raw) if isinstance(item, str)))
    )


def _merge_layer_mapping(
    target: dict[str, tuple[str, ...]],
    raw_map: object,
    allowed_keys: frozenset[str],
) -> None:
    if not isinstance(raw_map, Mapping):
        return
    layer_map = cast(Mapping[object, object], raw_map)
    for key in allowed_keys & layer_map.keys():
        parsed = _string_tuple(layer_map[key])
        if parsed:
            target[key] = tuple(dict.fromkeys((*target.get(key, ()), *parsed)))


def resolve_configured_source_globs(
    config: Mapping[str, Any] | None,
    source_layers: tuple[str, ...],
) -> dict[str, tuple[str, ...]] | None:
    """Extract source-layer globs from layer_diff_gate config, if present."""
    if not isinstance(config, Mapping):
        return None
    gate = config.get("layer_diff_gate")
    if not isinstance(gate, Mapping):
        return None
    allowed = frozenset((*source_layers, "composition"))
    resolved: dict[str, tuple[str, ...]] = {}
    gate_map = cast(Mapping[str, object], gate)
    _merge_layer_mapping(resolved, gate_map.get("layers"), allowed)
    _merge_layer_mapping(resolved, gate_map.get("extra_layers"), allowed)
    return resolved or None


def _step_wildcard(path_segs: tuple[str, ...], pat_segs: tuple[str, ...]) -> bool:
    return bool(path_segs) and _match_segments(path_segs[1:], pat_segs)


def _match_segments(path_segs: tuple[str, ...], pat_segs: tuple[str, ...]) -> bool:
    if not pat_segs:
        return not path_segs
    head, rest = pat_segs[0], pat_segs[1:]
    if head == "**":
        return _match_segments(path_segs, rest) or _step_wildcard(path_segs, pat_segs)
    return bool(path_segs) and fnmatchcase(path_segs[0], head) and _match_segments(path_segs[1:], rest)


def _matches_pattern(rel_path: str, pattern: str) -> bool:
    if "*" not in pattern and "?" not in pattern:
        base = pattern.rstrip("/")
        return bool(base) and (rel_path == base or rel_path.startswith(f"{base}/"))
    return _match_segments(tuple(rel_path.split("/")), tuple(pattern.split("/")))


def _glob_rank(pattern: str) -> tuple[int, int, int, int]:
    first_wild = [pattern.find(tok) for tok in ("*", "?") if tok in pattern]
    prefix_len = min(first_wild, default=len(pattern))
    return (prefix_len, int("**" not in pattern), int(not first_wild), len(pattern))


def _matching_rank(rel_path: str, patterns: Sequence[str]) -> tuple[int, int, int, int] | None:
    ranks = [_glob_rank(pat) for pat in patterns if _matches_pattern(rel_path, pat)]
    return max(ranks, default=None)


def _assign_source_layer(
    rel_path: str,
    layer_globs: Mapping[str, tuple[str, ...]],
) -> str:
    ranked = [
        (rank, name)
        for name, patterns in layer_globs.items()
        if (rank := _matching_rank(rel_path, patterns)) is not None
    ]
    return max(ranked, default=(None, "composition"))[1]


def _layer_title(layer: str) -> str:
    if layer == "composition":
        return "Composition Root"
    segments = [
        _ACRONYMS.get(part.lower(), part.replace("_", " ").replace("-", " ").title())
        for part in layer.split("/")
    ]
    return " / ".join(segments)


def summarize_python_files(files: Sequence[Path], repo_root: Path) -> list[str]:
    """Summarize Python source files, skipping empty __init__.py modules."""
    entries: list[str] = []
    for path in files:
        summary = summarize_python_source(path)
        if path.name == "__init__.py" and not summary:
            continue
        entries.append(f"- `{path.relative_to(repo_root).as_posix()}`")
        entries.extend(summary)
    return entries


def _render_module_group(heading: str, files: Sequence[Path], repo_root: Path) -> list[str]:
    return [f"### {heading}", *(summarize_python_files(files, repo_root) or ["- (none)"])]


def extract_python_sources_for_config(
    repo_root: Path,
    sources_rel: str,
    config: Mapping[str, Any],
) -> list[str]:
    """Summarize Python sources grouped by layer_diff_gate globs when configured."""
    layers = resolve_source_layers(config)
    layer_globs = resolve_configured_source_globs(config, layers)
    if layer_globs is None:
        return extract_python_sources_map(repo_root, sources_rel, source_layers=layers)

    sources_dir = repo_root / sources_rel
    if not sources_dir.is_dir():
        return [f"({sources_rel} directory not found)"]

    ordered_layers = (*layers, "composition")
    buckets: dict[str, list[Path]] = {name: [] for name in ordered_layers}
    for path in find_python_files(sources_dir):
        rel = path.relative_to(repo_root).as_posix()
        buckets[_assign_source_layer(rel, layer_globs)].append(path)

    lines: list[str] = []
    for name in ordered_layers:
        lines.extend(_render_module_group(_layer_title(name), buckets[name], repo_root))
    return lines


__all__ = [
    "extract_python_sources_for_config",
    "resolve_configured_source_globs",
    "summarize_python_files",
]
