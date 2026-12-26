#!/usr/bin/env python3
"""Read-only context snapshotter for Three Amigos specification workshops."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Mapping
from dataclasses import dataclass
import glob as _glob
from pathlib import Path
import sys
from typing import Any

sys.dont_write_bytecode = True

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))
for _parent in _SCRIPT_DIR.parents:
    _lib_dir = _parent / "lib"
    if (_lib_dir / "agent_kit_common.py").is_file():
        if str(_lib_dir) not in sys.path:
            sys.path.insert(0, str(_lib_dir))
        break

from agent_kit_common import (
    DRIVE_ATDD_GLOB,
    GitRunner,
    GlobFn,
    load_repo_config,
    resolve_drive_folders,
    run_git,
    to_file_uri,
)
import snapshot_gherkin
from snapshot_python import (
    extract_python_driver_protocols,
    extract_python_dsl_surface,
    extract_python_spec_entries,
    extract_python_specs,
)
import snapshot_python_source
from snapshot_swift import (
    extract_driver_protocols,
    extract_dsl_surface,
    extract_sources_map,
    extract_specs,
    find_swift_files,
)

LayerExtractor = Callable[[Path, str, Mapping[str, Any]], list[str]]


@dataclass(frozen=True, slots=True)
class ProfilePaths:
    """Default layer directories for a snapshot profile."""

    specs_dir: str
    dsl_dir: str
    driver_dir: str
    sources_dir: str


@dataclass(frozen=True, slots=True)
class ProfileExtractor:
    """Pluggable section headings, defaults, and extractors for one profile."""

    name: str
    default_paths: ProfilePaths
    specs_heading: str
    dsl_heading: str
    driver_heading: str
    sources_heading: str
    extract_specs: LayerExtractor
    extract_dsl: LayerExtractor
    extract_drivers: LayerExtractor
    extract_sources: LayerExtractor


_SWIFT_DEFAULT_PATHS = ProfilePaths("Tests/Specs", "Tests/Dsl", "Tests/Driver", "Sources")
_PYTHON_DEFAULT_PATHS = ProfilePaths("tests/specs", "tests/dsl", "tests/driver", "src")


def resolve_config_path(
    repo_root: Path, config: Mapping[str, Any], key: str, default: str
) -> tuple[Path, str]:
    """Resolve a repo-relative or absolute path from `.agents/project.json`."""
    raw = config.get(key)
    rel_str = raw.strip() if isinstance(raw, str) and raw.strip() else default
    candidate = Path(rel_str)
    resolved = candidate if candidate.is_absolute() else repo_root / candidate
    return resolved, rel_str


def _is_visible_repo_file(path: Path) -> bool:
    return path.is_file() and not any(
        part.startswith(".") or part == "__pycache__" for part in path.parts
    )


def list_directory_files(repo_root: Path, rel_dir: str) -> list[str]:
    """List sorted non-hidden files under rel_dir for generic repo snapshots."""
    target = repo_root / rel_dir
    if not target.is_dir():
        return [f"({rel_dir} directory not found)"]

    files = sorted(p for p in target.rglob("*") if _is_visible_repo_file(p))
    if not files:
        return ["- (none)"]
    return [f"- `{p.relative_to(repo_root).as_posix()}`" for p in files]


def _adapt_layer(fn: Callable[[Path, str], list[str]]) -> LayerExtractor:
    return lambda repo_root, rel_dir, _config: fn(repo_root, rel_dir)


def _make_specs_extractor(
    rest_fn: Callable[[Path, Path, str], list[str]], empty_msg: str
) -> LayerExtractor:
    def _extract(repo_root: Path, specs_rel: str, _config: Mapping[str, Any]) -> list[str]:
        specs_dir = repo_root / specs_rel
        if not specs_dir.is_dir():
            return [f"({specs_rel} directory not found)"]
        features = snapshot_gherkin.extract_feature_entries(repo_root, specs_dir)
        return [*features, *rest_fn(repo_root, specs_dir, specs_rel)] or [empty_msg]

    return _extract


def _non_feature_files(repo_root: Path, specs_dir: Path, _specs_rel: str) -> list[str]:
    return [
        f"- `{p.relative_to(repo_root).as_posix()}`"
        for p in sorted(specs_dir.rglob("*"))
        if _is_visible_repo_file(p) and p.suffix != ".feature"
    ]


def _extract_python_sources(repo_root: Path, sources_rel: str, config: Mapping[str, Any]) -> list[str]:
    layers = snapshot_python_source.resolve_source_layers(config)
    return snapshot_python_source.extract_python_sources_map(repo_root, sources_rel, source_layers=layers)


_LIST_LAYER = _adapt_layer(list_directory_files)

PROFILE_EXTRACTORS: dict[str, ProfileExtractor] = {
    "generic": ProfileExtractor(
        "generic", _SWIFT_DEFAULT_PATHS, "Specs", "DSL", "Drivers", "Sources",
        _make_specs_extractor(_non_feature_files, "- (none)"),
        _LIST_LAYER, _LIST_LAYER, _LIST_LAYER,
    ),
    "swift-hexagonal": ProfileExtractor(
        "swift-hexagonal", _SWIFT_DEFAULT_PATHS,
        "Existing Specs", "Existing DSL Surface", "Driver Protocols", "Hexagonal Source Map",
        _make_specs_extractor(lambda r, d, s: extract_specs(r, s) if find_swift_files(d) else [], "(no spec files found)"),
        _adapt_layer(extract_dsl_surface), _adapt_layer(extract_driver_protocols), _adapt_layer(extract_sources_map),
    ),
    "python-hexagonal": ProfileExtractor(
        "python-hexagonal", _PYTHON_DEFAULT_PATHS,
        "Existing Specs", "Existing DSL Surface", "Driver Protocols", "Hexagonal Source Map",
        _make_specs_extractor(lambda r, d, _s: extract_python_spec_entries(r, d), "(no spec files found)"),
        _adapt_layer(extract_python_dsl_surface), _adapt_layer(extract_python_driver_protocols), _extract_python_sources,
    ),
}

VALID_PROFILES: tuple[str, ...] = tuple(PROFILE_EXTRACTORS)


def get_profile_extractor(profile: str) -> ProfileExtractor:
    """Return the registered ProfileExtractor for profile or raise ValueError."""
    extractor = PROFILE_EXTRACTORS.get(profile)
    if extractor is None:
        raise ValueError(
            f"Unsupported snapshot profile '{profile}'; expected one of {VALID_PROFILES}"
        )
    return extractor


def _read_workshop_title(doc: Path) -> str:
    return next(
        (
            line[2:].strip()
            for line in doc.read_text(encoding="utf-8").splitlines()
            if line.startswith("# ")
        ),
        "(untitled)",
    )


def _list_workshop_docs(folders: list[Path]) -> list[Path]:
    return sorted(
        f
        for folder in folders
        for f in folder.iterdir()
        if f.is_file() and f.name.startswith("three-amigos-") and f.suffix == ".md"
    )


def collect_existing_workshops(
    drive_glob: str = DRIVE_ATDD_GLOB,
    *,
    drive_dir: Path | None = None,
    repo_root: Path | None = None,
    repo_config: Mapping[str, Any] | None = None,
    git_runner: GitRunner = run_git,
    env: Mapping[str, str] | None = None,
    glob_fn: GlobFn = _glob.glob,
) -> tuple[list[str], list[str]]:
    """List existing three-amigos-*.md workshop docs in external ATDD docs dir."""
    errors: list[str] = []
    resolved_repo = repo_root if repo_root is not None else Path.cwd()
    folders = resolve_drive_folders(
        drive_glob,
        drive_dir=drive_dir,
        repo_root=resolved_repo,
        repo_config=repo_config,
        git_runner=git_runner,
        env=env,
        glob_fn=glob_fn,
    )
    if not folders:
        target = str(drive_dir) if drive_dir is not None else drive_glob
        errors.append(f"ATDD Drive folder not found or inaccessible: {target}")
        return [], errors

    workshop_files = _list_workshop_docs(folders)
    if not workshop_files:
        return ["- (none)"], errors

    lines: list[str] = []
    for doc in workshop_files:
        try:
            first_h1 = _read_workshop_title(doc)
        except OSError as exc:
            errors.append(f"Failed to read {doc}: {exc}")
            continue
        lines.append(f"- `{doc.name}` — {first_h1} ({to_file_uri(doc)})")

    return lines, errors


def build_snapshot(
    repo_root: Path,
    *,
    profile: str | None = None,
    include_drive: bool = True,
    drive_glob: str = DRIVE_ATDD_GLOB,
    drive_dir: Path | None = None,
    git_runner: GitRunner = run_git,
) -> tuple[str, list[str]]:
    """Assemble the markdown context snapshot for Three Amigos."""
    config = load_repo_config(repo_root)
    raw_profile = profile or config.get("snapshot_profile") or "generic"
    extractor = get_profile_extractor(raw_profile)
    defaults = extractor.default_paths

    _, specs_rel = resolve_config_path(repo_root, config, "specs_dir", defaults.specs_dir)
    _, dsl_rel = resolve_config_path(repo_root, config, "dsl_dir", defaults.dsl_dir)
    _, driver_rel = resolve_config_path(repo_root, config, "driver_dir", defaults.driver_dir)
    _, sources_rel = resolve_config_path(repo_root, config, "sources_dir", defaults.sources_dir)

    sections: list[str] = [
        "# Three Amigos Context Snapshot",
        "",
        f"## {extractor.specs_heading} (`{specs_rel}/`)",
        *extractor.extract_specs(repo_root, specs_rel, config),
        "",
        f"## {extractor.dsl_heading} (`{dsl_rel}/`)",
        *extractor.extract_dsl(repo_root, dsl_rel, config),
        "",
        f"## {extractor.driver_heading} (`{driver_rel}/`)",
        *extractor.extract_drivers(repo_root, driver_rel, config),
        "",
        f"## {extractor.sources_heading} (`{sources_rel}/`)",
        *extractor.extract_sources(repo_root, sources_rel, config),
    ]

    errors: list[str] = []
    if include_drive:
        workshop_lines, drive_errors = collect_existing_workshops(
            drive_glob=drive_glob,
            drive_dir=drive_dir,
            repo_root=repo_root,
            repo_config=config,
            git_runner=git_runner,
        )
        errors.extend(drive_errors)
        if workshop_lines:
            sections.extend(["", "## Existing Drive Workshops", *workshop_lines])

    return "\n".join(sections), errors


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(description="Snapshot specs, DSL, drivers, sources, and Drive workshops.")
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="Repository root (default: current directory).")
    parser.add_argument("--profile", choices=VALID_PROFILES, default=None, help="Snapshot profile (overrides .agents/project.json snapshot_profile).")
    parser.add_argument("--drive-dir", type=Path, default=None, help="Explicit ATDD docs folder (overrides env, .agents/project.json, and default glob).")
    parser.add_argument("--no-drive", action="store_true", help="Skip external workshop lookup.")
    return parser.parse_args(argv)


def main(
    argv: list[str] | None = None,
    *,
    drive_glob: str = DRIVE_ATDD_GLOB,
    git_runner: GitRunner = run_git,
) -> int:
    """CLI entry point."""
    args = parse_args(argv)
    try:
        snapshot, errors = build_snapshot(
            args.repo,
            profile=args.profile,
            include_drive=not args.no_drive,
            drive_glob=drive_glob,
            drive_dir=args.drive_dir,
            git_runner=git_runner,
        )
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(snapshot)
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    return 0


__all__ = [
    "PROFILE_EXTRACTORS", "VALID_PROFILES", "ProfileExtractor", "ProfilePaths",
    "build_snapshot", "collect_existing_workshops", "extract_driver_protocols",
    "extract_dsl_surface", "extract_python_driver_protocols", "extract_python_dsl_surface",
    "extract_python_specs", "extract_sources_map", "extract_specs", "find_swift_files",
    "get_profile_extractor", "list_directory_files", "main", "parse_args", "resolve_config_path",
]


if __name__ == "__main__":
    raise SystemExit(main())
