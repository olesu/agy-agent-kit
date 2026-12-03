#!/usr/bin/env python3
"""Install, inspect, or uninstall agent-kit into ~/.gemini/config/."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import unittest


REPO_ROOT = Path(__file__).resolve().parent
MARKER_FILENAME = ".agent-kit-managed"
MANIFEST_FILENAME = ".agent-kit-manifest.json"
IGNORED_NAMES = {"__pycache__", ".DS_Store"}
IGNORED_SUFFIXES = (".pyc", ".pyo")


@dataclass(frozen=True)
class InstallTarget:
    """Represents one skill, agent, or plugin mapping from repo to ~/.gemini/config."""

    kind: str
    source: Path
    destination: Path
    is_dir: bool


def discover_targets(repo_root: Path, gemini_dir: Path) -> list[InstallTarget]:
    """Discover all skills, agents, and plugins to install into <gemini_dir>/config."""
    targets: list[InstallTarget] = []
    config_dir = gemini_dir / "config"

    skills_dir = repo_root / "skills"
    if skills_dir.is_dir():
        for entry in sorted(skills_dir.iterdir()):
            if entry.is_dir() and (entry / "SKILL.md").is_file():
                targets.append(
                    InstallTarget(
                        kind="skill",
                        source=entry.resolve(),
                        destination=config_dir / "skills" / entry.name,
                        is_dir=True,
                    )
                )

    agents_dir = repo_root / "agents"
    if agents_dir.is_dir():
        for entry in sorted(agents_dir.glob("*.md")):
            if entry.is_file():
                targets.append(
                    InstallTarget(
                        kind="agent",
                        source=entry.resolve(),
                        destination=config_dir / "agents" / entry.name,
                        is_dir=False,
                    )
                )

    plugins_dir = repo_root / "plugins"
    if plugins_dir.is_dir():
        for entry in sorted(plugins_dir.iterdir()):
            if entry.is_dir() and (entry / "plugin.json").is_file():
                targets.append(
                    InstallTarget(
                        kind="plugin",
                        source=entry.resolve(),
                        destination=config_dir / "plugins" / entry.name,
                        is_dir=True,
                    )
                )

    return targets


def _resolved_symlink_target(path: Path) -> Path | None:
    if not path.is_symlink():
        return None
    raw = Path(os.readlink(path))
    if not raw.is_absolute():
        raw = path.parent / raw
    return raw.resolve()


def _is_inside_repo(path: Path, repo_root: Path) -> bool:
    try:
        return path.resolve().is_relative_to(repo_root.resolve())
    except OSError:
        return False


def _ignore_copy_entries(_directory: str, names: list[str]) -> set[str]:
    return {
        name
        for name in names
        if name in IGNORED_NAMES or name.endswith(IGNORED_SUFFIXES)
    }


def _compute_dir_digest(source_dir: Path, common_lib: Path | None) -> str:
    hasher = hashlib.sha256()
    for path in sorted(p for p in source_dir.rglob("*") if p.is_file()):
        if any(part in IGNORED_NAMES for part in path.parts):
            continue
        if path.name == MARKER_FILENAME or path.suffix in IGNORED_SUFFIXES:
            continue
        rel = path.relative_to(source_dir).as_posix()
        hasher.update(rel.encode("utf-8"))
        hasher.update(b"\0")
        hasher.update(path.read_bytes())
        hasher.update(b"\0")

    if common_lib is not None and common_lib.is_file():
        hasher.update(b"lib/agent_kit_common.py\0")
        hasher.update(common_lib.read_bytes())
        hasher.update(b"\0")

    return hasher.hexdigest()


def _compute_file_digest(source_file: Path) -> str:
    return hashlib.sha256(source_file.read_bytes()).hexdigest()


def _read_marker(dest_dir: Path) -> dict[str, object] | None:
    marker_path = dest_dir / MARKER_FILENAME
    if not marker_path.is_file():
        return None
    try:
        data = json.loads(marker_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _manifest_path(gemini_dir: Path) -> Path:
    return gemini_dir / "config" / MANIFEST_FILENAME


def _read_manifest(gemini_dir: Path) -> dict[str, object]:
    path = _manifest_path(gemini_dir)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_manifest(gemini_dir: Path, data: dict[str, object]) -> None:
    path = _manifest_path(gemini_dir)
    if not data or (not data.get("agents")):
        if path.exists():
            path.unlink()
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _common_lib_for_target(repo_root: Path, target: InstallTarget) -> Path | None:
    if (target.source / "lib" / "agent_kit_common.py").is_file():
        return None
    candidate = repo_root / "lib" / "agent_kit_common.py"
    if target.is_dir and candidate.is_file() and list(target.source.rglob("*.py")):
        return candidate
    return None


def _copy_target_dir(
    target: InstallTarget, repo_root: Path, digest: str
) -> None:
    if target.destination.is_symlink():
        target.destination.unlink()
    elif target.destination.exists():
        shutil.rmtree(target.destination)

    target.destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        target.source,
        target.destination,
        ignore=_ignore_copy_entries,
    )

    common_lib = _common_lib_for_target(repo_root, target)
    if common_lib is not None:
        dest_lib = target.destination / "lib" / "agent_kit_common.py"
        dest_lib.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(common_lib, dest_lib)

    marker = {
        "repo_root": str(repo_root.resolve()),
        "source": str(target.source),
        "mode": "copy",
        "digest": digest,
    }
    (target.destination / MARKER_FILENAME).write_text(
        json.dumps(marker, indent=2) + "\n", encoding="utf-8"
    )


def _is_managed_copy_dir(dest: Path, repo_root: Path) -> bool:
    marker = _read_marker(dest)
    if marker is None:
        return False
    src = marker.get("source")
    return isinstance(src, str) and _is_inside_repo(Path(src), repo_root)


def _is_managed_copy_agent(
    dest: Path, manifest: dict[str, object], repo_root: Path
) -> dict[str, object] | None:
    agents = manifest.get("agents")
    if not isinstance(agents, dict):
        return None
    entry = agents.get(dest.name)
    if not isinstance(entry, dict):
        return None
    src = entry.get("source")
    if isinstance(src, str) and _is_inside_repo(Path(src), repo_root):
        return entry
    return None


def check_status(
    repo_root: Path = REPO_ROOT,
    gemini_dir: Path = Path.home() / ".gemini",
) -> tuple[bool, list[str], list[str]]:
    """Inspect current symlink or managed copy state without modifying files."""
    targets = discover_targets(repo_root, gemini_dir)
    manifest = _read_manifest(gemini_dir)
    lines: list[str] = []
    errors: list[str] = []
    synced = True

    for target in targets:
        dest = target.destination
        if dest.is_symlink():
            actual = _resolved_symlink_target(dest)
            if actual == target.source:
                lines.append(f"[ok]       {target.kind} (symlink): {dest} -> {target.source}")
            else:
                synced = False
                lines.append(
                    f"[drift]    {target.kind}: {dest} -> {actual} (expected {target.source})"
                )
        elif target.is_dir and dest.is_dir():
            marker = _read_marker(dest)
            if marker is None:
                synced = False
                lines.append(f"[conflict] {target.kind}: {dest} exists (unmanaged directory)")
            else:
                expected_digest = _compute_dir_digest(
                    target.source, _common_lib_for_target(repo_root, target)
                )
                if marker.get("digest") == expected_digest:
                    lines.append(f"[ok]       {target.kind} (copy): {dest}")
                else:
                    synced = False
                    lines.append(f"[outdated] {target.kind} (copy): {dest}")
        elif not target.is_dir and dest.is_file():
            entry = _is_managed_copy_agent(dest, manifest, repo_root)
            if entry is None:
                synced = False
                lines.append(f"[conflict] {target.kind}: {dest} exists (unmanaged file)")
            else:
                expected_digest = _compute_file_digest(target.source)
                actual_digest = _compute_file_digest(dest)
                if entry.get("digest") == expected_digest and actual_digest == expected_digest:
                    lines.append(f"[ok]       {target.kind} (copy): {dest}")
                else:
                    synced = False
                    lines.append(f"[outdated] {target.kind} (copy): {dest}")
        elif dest.exists():
            synced = False
            lines.append(f"[conflict] {target.kind}: {dest} exists")
        else:
            synced = False
            lines.append(f"[missing]  {target.kind}: {dest} -> {target.source}")

    return synced, lines, errors


def install_targets(
    repo_root: Path = REPO_ROOT,
    gemini_dir: Path = Path.home() / ".gemini",
    *,
    mode: str = "symlink",
    dry_run: bool = False,
    force: bool = False,
) -> tuple[int, list[str], list[str]]:
    """Install skills, agents, and plugins into <gemini_dir>/config/."""
    if mode not in ("symlink", "copy"):
        return 1, [], [f"Unsupported install mode '{mode}' (use 'symlink' or 'copy')."]

    targets = discover_targets(repo_root, gemini_dir)
    manifest = _read_manifest(gemini_dir)
    manifest_changed = False
    lines: list[str] = []
    errors: list[str] = []
    prefix = "[dry-run] " if dry_run else ""

    for target in targets:
        dest = target.destination
        if mode == "symlink":
            if dest.is_symlink():
                actual = _resolved_symlink_target(dest)
                if actual == target.source:
                    lines.append(f"[up to date] {target.kind}: {dest} -> {target.source}")
                    continue
                if not force:
                    errors.append(
                        f"Conflicting symlink at {dest} -> {actual} (pass --force to replace)"
                    )
                    continue
                lines.append(f"{prefix}[replace]    {target.kind}: {dest} -> {target.source}")
                if not dry_run:
                    dest.unlink()
                    dest.symlink_to(target.source)
            elif target.is_dir and dest.is_dir() and _is_managed_copy_dir(dest, repo_root):
                lines.append(f"{prefix}[switch]     {target.kind}: {dest} -> {target.source}")
                if not dry_run:
                    shutil.rmtree(dest)
                    dest.symlink_to(target.source)
            elif not target.is_dir and dest.is_file() and _is_managed_copy_agent(dest, manifest, repo_root):
                lines.append(f"{prefix}[switch]     {target.kind}: {dest} -> {target.source}")
                if not dry_run:
                    dest.unlink()
                    dest.symlink_to(target.source)
                    agents_map = manifest.get("agents")
                    if isinstance(agents_map, dict):
                        agents_map.pop(dest.name, None)
                        manifest_changed = True
            elif dest.exists():
                errors.append(
                    f"Cannot overwrite unmanaged target at {dest}; remove or move it manually."
                )
            else:
                lines.append(f"{prefix}[link]       {target.kind}: {dest} -> {target.source}")
                if not dry_run:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.symlink_to(target.source)
            continue

        # mode == "copy"
        if target.is_dir:
            digest = _compute_dir_digest(
                target.source, _common_lib_for_target(repo_root, target)
            )
            if dest.is_symlink():
                actual = _resolved_symlink_target(dest)
                if actual != target.source and not force:
                    errors.append(
                        f"Conflicting symlink at {dest} -> {actual} (pass --force to replace)"
                    )
                    continue
                lines.append(f"{prefix}[copy]       {target.kind}: {dest}")
                if not dry_run:
                    _copy_target_dir(target, repo_root, digest)
            elif dest.is_dir():
                marker = _read_marker(dest)
                if marker is None:
                    errors.append(
                        f"Cannot overwrite unmanaged directory at {dest}; remove or move it manually."
                    )
                    continue
                if marker.get("digest") == digest:
                    lines.append(f"[up to date] {target.kind}: {dest}")
                    continue
                lines.append(f"{prefix}[update]     {target.kind}: {dest}")
                if not dry_run:
                    _copy_target_dir(target, repo_root, digest)
            elif dest.exists():
                errors.append(
                    f"Cannot overwrite unmanaged file at {dest}; remove or move it manually."
                )
            else:
                lines.append(f"{prefix}[copy]       {target.kind}: {dest}")
                if not dry_run:
                    _copy_target_dir(target, repo_root, digest)
        else:
            digest = _compute_file_digest(target.source)
            if dest.is_symlink():
                actual = _resolved_symlink_target(dest)
                if actual != target.source and not force:
                    errors.append(
                        f"Conflicting symlink at {dest} -> {actual} (pass --force to replace)"
                    )
                    continue
                lines.append(f"{prefix}[copy]       {target.kind}: {dest}")
                if not dry_run:
                    dest.unlink()
                    shutil.copy2(target.source, dest)
                    agents_map = manifest.setdefault("agents", {})
                    if isinstance(agents_map, dict):
                        agents_map[dest.name] = {
                            "source": str(target.source),
                            "digest": digest,
                        }
                        manifest_changed = True
            elif dest.is_file():
                entry = _is_managed_copy_agent(dest, manifest, repo_root)
                if entry is None:
                    errors.append(
                        f"Cannot overwrite unmanaged file at {dest}; remove or move it manually."
                    )
                    continue
                if entry.get("digest") == digest and _compute_file_digest(dest) == digest:
                    lines.append(f"[up to date] {target.kind}: {dest}")
                    continue
                lines.append(f"{prefix}[update]     {target.kind}: {dest}")
                if not dry_run:
                    shutil.copy2(target.source, dest)
                    entry["digest"] = digest
                    manifest_changed = True
            elif dest.exists():
                errors.append(
                    f"Cannot overwrite unmanaged target at {dest}; remove or move it manually."
                )
            else:
                lines.append(f"{prefix}[copy]       {target.kind}: {dest}")
                if not dry_run:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(target.source, dest)
                    agents_map = manifest.setdefault("agents", {})
                    if isinstance(agents_map, dict):
                        agents_map[dest.name] = {
                            "source": str(target.source),
                            "digest": digest,
                        }
                        manifest_changed = True

    if manifest_changed and not dry_run:
        _write_manifest(gemini_dir, manifest)

    return (1 if errors else 0), lines, errors


def uninstall_targets(
    repo_root: Path = REPO_ROOT,
    gemini_dir: Path = Path.home() / ".gemini",
    *,
    dry_run: bool = False,
) -> tuple[int, list[str], list[str]]:
    """Remove only symlinks or managed copies originating from repo_root."""
    targets = discover_targets(repo_root, gemini_dir)
    manifest = _read_manifest(gemini_dir)
    manifest_changed = False
    lines: list[str] = []
    errors: list[str] = []
    prefix = "[dry-run] " if dry_run else ""

    for target in targets:
        dest = target.destination
        if dest.is_symlink():
            actual = _resolved_symlink_target(dest)
            if actual is not None and _is_inside_repo(actual, repo_root):
                lines.append(f"{prefix}[unlink]     {target.kind}: {dest}")
                if not dry_run:
                    dest.unlink()
            else:
                lines.append(
                    f"[skip]       {target.kind}: {dest} points outside {repo_root}"
                )
        elif target.is_dir and dest.is_dir():
            if _is_managed_copy_dir(dest, repo_root):
                lines.append(f"{prefix}[remove]     {target.kind}: {dest}")
                if not dry_run:
                    shutil.rmtree(dest)
            else:
                lines.append(f"[skip]       {target.kind}: {dest} is unmanaged")
        elif not target.is_dir and dest.is_file():
            if _is_managed_copy_agent(dest, manifest, repo_root) is not None:
                lines.append(f"{prefix}[remove]     {target.kind}: {dest}")
                if not dry_run:
                    dest.unlink()
                    agents_map = manifest.get("agents")
                    if isinstance(agents_map, dict):
                        agents_map.pop(dest.name, None)
                        manifest_changed = True
            else:
                lines.append(f"[skip]       {target.kind}: {dest} is unmanaged")
        elif dest.exists():
            lines.append(f"[skip]       {target.kind}: {dest} is unmanaged")
        else:
            lines.append(f"[absent]     {target.kind}: {dest}")

    if manifest_changed and not dry_run:
        _write_manifest(gemini_dir, manifest)

    return 0, lines, errors


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Install, check, or uninstall agent-kit into ~/.gemini/config/."
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--status",
        action="store_true",
        help="Check installation status (exit 0 if synced, 1 if missing/drifted).",
    )
    mode_group.add_argument(
        "--uninstall",
        action="store_true",
        help="Remove agent-kit symlinks or managed copies.",
    )
    mode_group.add_argument(
        "--test",
        action="store_true",
        help="Run installer unit tests.",
    )
    parser.add_argument(
        "--mode",
        choices=("symlink", "copy"),
        default="symlink",
        help="Install mode: symlink (default) or copy.",
    )
    parser.add_argument(
        "--gemini-dir",
        type=Path,
        default=Path.home() / ".gemini",
        help="Target Gemini home directory (default: ~/.gemini).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned filesystem changes without applying them.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Replace conflicting existing symlinks (never deletes unmanaged files).",
    )
    return parser.parse_args(argv)


def main(
    argv: list[str] | None = None,
    *,
    repo_root: Path = REPO_ROOT,
) -> int:
    """CLI entry point."""
    args = parse_args(argv)
    if args.test:
        tests_dir = repo_root / "tests"
        suite = unittest.defaultTestLoader.discover(
            start_dir=str(tests_dir), pattern="test_install.py"
        )
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        return 0 if result.wasSuccessful() else 1

    if args.status:
        synced, lines, errors = check_status(repo_root, args.gemini_dir)
        code = 0 if synced and not errors else 1
    elif args.uninstall:
        code, lines, errors = uninstall_targets(
            repo_root, args.gemini_dir, dry_run=args.dry_run
        )
    else:
        code, lines, errors = install_targets(
            repo_root,
            args.gemini_dir,
            mode=args.mode,
            dry_run=args.dry_run,
            force=args.force,
        )

    for line in lines:
        print(line)
    for err in errors:
        print(f"ERROR: {err}", file=sys.stderr)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
