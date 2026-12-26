"""Unified multi-language spec-index dispatch for Three Amigos and What's Next."""

from __future__ import annotations

from pathlib import Path

import snapshot_gherkin
import snapshot_python
import snapshot_swift


def is_visible_repo_file(path: Path) -> bool:
    """Return True if path is a regular file outside hidden dirs and __pycache__."""
    return path.is_file() and not any(
        part.startswith(".") or part == "__pycache__" for part in path.parts
    )


def _swift_entries_if_any(
    repo_root: Path, specs_dir: Path, specs_rel: str
) -> list[str]:
    if not snapshot_swift.find_swift_files(specs_dir):
        return []
    return snapshot_swift.extract_specs(repo_root, specs_rel)


def _list_unparsed_files(
    repo_root: Path, specs_dir: Path, excluded_suffixes: set[str]
) -> list[str]:
    return [
        f"- `{p.relative_to(repo_root).as_posix()}`"
        for p in sorted(specs_dir.rglob("*"))
        if is_visible_repo_file(p) and p.suffix not in excluded_suffixes
    ]


def _extract_generic_index(
    repo_root: Path,
    specs_dir: Path,
    specs_rel: str,
    feature_entries: list[str],
) -> list[str]:
    swift_entries = _swift_entries_if_any(repo_root, specs_dir, specs_rel)
    py_entries = snapshot_python.extract_python_spec_entries(repo_root, specs_dir)
    excluded = {".feature"}
    if swift_entries:
        excluded.add(".swift")
    if py_entries:
        excluded.add(".py")
    other_files = _list_unparsed_files(repo_root, specs_dir, excluded)
    return [*feature_entries, *swift_entries, *py_entries, *other_files] or [
        "- (none)"
    ]


def extract_spec_index(
    repo_root: Path,
    specs_rel: str,
    *,
    profile: str = "generic",
) -> list[str]:
    """Extract a compact spec index across .feature, Swift, Python, or generic files."""
    specs_dir = repo_root / specs_rel
    if not specs_dir.is_dir():
        return [f"({specs_rel} directory not found)"]

    feature_entries = snapshot_gherkin.extract_feature_entries(repo_root, specs_dir)
    if profile == "swift-hexagonal":
        swift_entries = _swift_entries_if_any(repo_root, specs_dir, specs_rel)
        return [*feature_entries, *swift_entries] or ["(no spec files found)"]
    if profile == "python-hexagonal":
        py_entries = snapshot_python.extract_python_spec_entries(repo_root, specs_dir)
        return [*feature_entries, *py_entries] or ["(no spec files found)"]
    return _extract_generic_index(repo_root, specs_dir, specs_rel, feature_entries)


__all__ = [
    "extract_spec_index",
    "is_visible_repo_file",
]
