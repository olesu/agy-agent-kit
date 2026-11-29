#!/opt/homebrew/bin/python3
"""Install, inspect, or uninstall agent-kit symlinks and skills.json registration."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import sys
import unittest


REPO_ROOT = Path(__file__).resolve().parent


@dataclass(frozen=True)
class LinkTarget:
    """Represents a single symlink mapping from repo source to ~/.gemini destination."""

    kind: str
    source: Path
    destination: Path


def discover_links(repo_root: Path, gemini_dir: Path) -> list[LinkTarget]:
    """Discover all skills, agents, and plugins to link into gemini_dir."""
    links: list[LinkTarget] = []

    skills_dir = repo_root / "skills"
    if skills_dir.is_dir():
        for entry in sorted(skills_dir.iterdir()):
            if entry.is_dir() and (entry / "SKILL.md").is_file():
                links.append(
                    LinkTarget(
                        kind="skill",
                        source=entry.resolve(),
                        destination=gemini_dir / "shared" / "skills" / entry.name,
                    )
                )

    agents_dir = repo_root / "agents"
    if agents_dir.is_dir():
        for entry in sorted(agents_dir.glob("*.md")):
            if entry.is_file():
                links.append(
                    LinkTarget(
                        kind="agent",
                        source=entry.resolve(),
                        destination=gemini_dir / "config" / "agents" / entry.name,
                    )
                )

    plugins_dir = repo_root / "plugins"
    if plugins_dir.is_dir():
        for entry in sorted(plugins_dir.iterdir()):
            if entry.is_dir() and (entry / "plugin.json").is_file():
                links.append(
                    LinkTarget(
                        kind="plugin",
                        source=entry.resolve(),
                        destination=gemini_dir / "shared" / "plugins" / entry.name,
                    )
                )

    return links


def skills_entry_path(gemini_dir: Path) -> str:
    """Return the path string to register in skills.json."""
    default_gemini = (Path.home() / ".gemini").resolve()
    if gemini_dir.resolve() == default_gemini:
        return "~/.gemini/shared/skills"
    return str(gemini_dir.resolve() / "shared" / "skills")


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


def _read_skills_json(skills_json_path: Path) -> tuple[dict[str, object], list[str]]:
    if not skills_json_path.exists():
        return {}, []
    try:
        data = json.loads(skills_json_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {}, [f"Invalid JSON in {skills_json_path}: {exc}"]
    if not isinstance(data, dict):
        return {}, [f"{skills_json_path} must contain a JSON object."]
    entries = data.get("entries")
    if entries is not None and not isinstance(entries, list):
        return {}, [f"{skills_json_path} 'entries' must be an array."]
    return data, []


def _skills_json_has_entry(data: dict[str, object], target_entry: str, gemini_dir: Path) -> bool:
    entries = data.get("entries")
    if not isinstance(entries, list):
        return False
    expected_abs = (gemini_dir / "shared" / "skills").resolve()
    for item in entries:
        if not isinstance(item, dict):
            continue
        raw_path = item.get("path")
        if not isinstance(raw_path, str):
            continue
        if raw_path == target_entry:
            return True
        if Path(os.path.expanduser(raw_path)).resolve() == expected_abs:
            return True
    return False


def check_status(
    repo_root: Path = REPO_ROOT,
    gemini_dir: Path = Path.home() / ".gemini",
) -> tuple[bool, list[str], list[str]]:
    """Inspect current symlink and skills.json registration state without modifying files."""
    links = discover_links(repo_root, gemini_dir)
    lines: list[str] = []
    errors: list[str] = []
    synced = True

    for link in links:
        dest = link.destination
        if dest.is_symlink():
            target = _resolved_symlink_target(dest)
            if target == link.source:
                lines.append(f"[ok]      {link.kind}: {dest} -> {link.source}")
            else:
                synced = False
                lines.append(
                    f"[drift]   {link.kind}: {dest} -> {target} (expected {link.source})"
                )
        elif dest.exists():
            synced = False
            lines.append(
                f"[conflict] {link.kind}: {dest} exists as non-symlink"
            )
        else:
            synced = False
            lines.append(f"[missing] {link.kind}: {dest} -> {link.source}")

    skills_json_path = gemini_dir / "config" / "skills.json"
    expected_entry = skills_entry_path(gemini_dir)
    data, read_errors = _read_skills_json(skills_json_path)
    if read_errors:
        synced = False
        errors.extend(read_errors)
    elif not skills_json_path.exists():
        synced = False
        lines.append(f"[missing] skills.json: {skills_json_path} (needs {expected_entry})")
    elif _skills_json_has_entry(data, expected_entry, gemini_dir):
        lines.append(f"[ok]      skills.json: {skills_json_path} includes {expected_entry}")
    else:
        synced = False
        lines.append(f"[missing] skills.json: {skills_json_path} lacks {expected_entry}")

    return synced, lines, errors


def install_links(
    repo_root: Path = REPO_ROOT,
    gemini_dir: Path = Path.home() / ".gemini",
    *,
    dry_run: bool = False,
    force: bool = False,
) -> tuple[int, list[str], list[str]]:
    """Create symlinks and merge skills.json entry cleanly and idempotently."""
    links = discover_links(repo_root, gemini_dir)
    lines: list[str] = []
    errors: list[str] = []
    prefix = "[dry-run] " if dry_run else ""

    for link in links:
        dest = link.destination
        if dest.is_symlink():
            target = _resolved_symlink_target(dest)
            if target == link.source:
                lines.append(f"[up to date] {link.kind}: {dest} -> {link.source}")
                continue
            if not force:
                errors.append(
                    f"Conflicting symlink at {dest} -> {target} (pass --force to replace)"
                )
                continue
            lines.append(f"{prefix}[replace]    {link.kind}: {dest} -> {link.source}")
            if not dry_run:
                dest.unlink()
                dest.symlink_to(link.source)
        elif dest.exists():
            errors.append(
                f"Cannot overwrite non-symlink at {dest}; move or remove it manually."
            )
        else:
            lines.append(f"{prefix}[link]       {link.kind}: {dest} -> {link.source}")
            if not dry_run:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.symlink_to(link.source)

    skills_json_path = gemini_dir / "config" / "skills.json"
    expected_entry = skills_entry_path(gemini_dir)
    data, read_errors = _read_skills_json(skills_json_path)
    if read_errors:
        errors.extend(read_errors)
    elif _skills_json_has_entry(data, expected_entry, gemini_dir):
        lines.append(f"[up to date] skills.json: {skills_json_path} ({expected_entry})")
    else:
        action = "update" if skills_json_path.exists() else "create"
        lines.append(f"{prefix}[{action}]     skills.json: {skills_json_path} (+ {expected_entry})")
        if not dry_run:
            existing_entries = data.get("entries")
            entries_list: list[object] = list(existing_entries) if isinstance(existing_entries, list) else []
            entries_list.append({"path": expected_entry})
            updated = dict(data)
            updated["entries"] = entries_list
            skills_json_path.parent.mkdir(parents=True, exist_ok=True)
            skills_json_path.write_text(
                json.dumps(updated, indent=2) + "\n", encoding="utf-8"
            )

    return (1 if errors else 0), lines, errors


def uninstall_links(
    repo_root: Path = REPO_ROOT,
    gemini_dir: Path = Path.home() / ".gemini",
    *,
    dry_run: bool = False,
) -> tuple[int, list[str], list[str]]:
    """Remove only symlinks pointing inside repo_root and remove this repo's skills.json entry."""
    links = discover_links(repo_root, gemini_dir)
    lines: list[str] = []
    errors: list[str] = []
    prefix = "[dry-run] " if dry_run else ""

    for link in links:
        dest = link.destination
        if dest.is_symlink():
            target = _resolved_symlink_target(dest)
            if target is not None and _is_inside_repo(target, repo_root):
                lines.append(f"{prefix}[unlink]     {link.kind}: {dest}")
                if not dry_run:
                    dest.unlink()
            else:
                lines.append(
                    f"[skip]       {link.kind}: {dest} points outside {repo_root}"
                )
        elif dest.exists():
            lines.append(f"[skip]       {link.kind}: {dest} is not a symlink")
        else:
            lines.append(f"[absent]     {link.kind}: {dest}")

    skills_json_path = gemini_dir / "config" / "skills.json"
    if not skills_json_path.exists():
        lines.append(f"[absent]     skills.json: {skills_json_path}")
        return 0, lines, errors

    data, read_errors = _read_skills_json(skills_json_path)
    if read_errors:
        errors.extend(read_errors)
        return 1, lines, errors

    expected_entry = skills_entry_path(gemini_dir)
    expected_abs = (gemini_dir / "shared" / "skills").resolve()
    entries = data.get("entries")
    if isinstance(entries, list):
        filtered: list[object] = []
        removed = False
        for item in entries:
            if isinstance(item, dict) and isinstance(item.get("path"), str):
                raw_path = item["path"]
                if (
                    raw_path == expected_entry
                    or Path(os.path.expanduser(raw_path)).resolve() == expected_abs
                ):
                    removed = True
                    continue
            filtered.append(item)

        if removed:
            lines.append(
                f"{prefix}[remove]     skills.json: removed {expected_entry} from {skills_json_path}"
            )
            if not dry_run:
                updated = dict(data)
                if filtered:
                    updated["entries"] = filtered
                else:
                    updated.pop("entries", None)
                skills_json_path.write_text(
                    json.dumps(updated, indent=2) + "\n", encoding="utf-8"
                )
        else:
            lines.append(
                f"[up to date] skills.json: {expected_entry} not present in {skills_json_path}"
            )

    return 0, lines, errors


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Install, check, or uninstall agent-kit links in ~/.gemini."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--status",
        action="store_true",
        help="Check symlink and skills.json status (exit 0 if synced, 1 if missing/drifted).",
    )
    mode.add_argument(
        "--uninstall",
        action="store_true",
        help="Remove agent-kit symlinks and skills.json registration.",
    )
    mode.add_argument(
        "--test",
        action="store_true",
        help="Run installer unit tests.",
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
        help="Replace conflicting existing symlinks (never deletes non-symlinks).",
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
        code, lines, errors = uninstall_links(
            repo_root, args.gemini_dir, dry_run=args.dry_run
        )
    else:
        code, lines, errors = install_links(
            repo_root,
            args.gemini_dir,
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
