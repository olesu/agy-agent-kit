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
import subprocess
import sys
from typing import Any, Protocol, cast
import unittest


REPO_ROOT = Path(__file__).resolve().parent
DEFAULT_GEMINI_DIR = Path.home() / ".gemini"
MARKER_FILENAME = ".agent-kit-managed"
MANIFEST_FILENAME = ".agent-kit-manifest.json"
IGNORED_NAMES = {"__pycache__", ".DS_Store"}
IGNORED_SUFFIXES = (".pyc", ".pyo")
_UNSET: Any = object()


class PluginCli(Protocol):
    """Plugin CLI abstraction for listing, installing, and uninstalling plugins."""

    def list_installed(self) -> set[str] | None: ...

    def install(self, source: Path, name: str, *, already_installed: bool) -> tuple[int, str]: ...

    def uninstall(self, name: str) -> tuple[int, str]: ...


class AgyPluginCli:
    """Delegates plugin installation and removal to the `agy plugin` CLI."""

    def __init__(self, binary: str = "agy") -> None:
        self.binary = binary

    def _run(self, args: list[str]) -> tuple[int, str, str]:
        proc = subprocess.run(
            [self.binary, *args],
            text=True,
            capture_output=True,
            check=False,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()

    def list_installed(self) -> set[str] | None:
        code, stdout, _ = self._run(["plugin", "list", "--json"])
        if code != 0 or not stdout:
            return None
        try:
            data = json.loads(stdout)
        except json.JSONDecodeError:
            return None
        if not isinstance(data, list):
            return None

        installed: set[str] = set()
        for entry in cast(list[object], data):
            if not isinstance(entry, dict):
                continue
            path_val = cast(dict[str, Any], entry).get("path")
            if isinstance(path_val, str) and path_val:
                installed.add(Path(path_val).name)
            name_val = cast(dict[str, Any], entry).get("name")
            if isinstance(name_val, str) and name_val:
                installed.add(name_val)
        return installed

    def install(
        self, source: Path, name: str, *, already_installed: bool
    ) -> tuple[int, str]:
        code, out, err = self._run(["plugin", "install", str(source)])
        if code == 0:
            return 0, out or err
        if already_installed:
            u_code, u_out, u_err = self._run(["plugin", "uninstall", name])
            if u_code != 0:
                detail = "\n".join(p for p in (err, out, u_err, u_out) if p)
                return u_code, detail
            code2, out2, err2 = self._run(["plugin", "install", str(source)])
            return code2, "\n".join(p for p in (err2, out2) if p)
        return code, "\n".join(p for p in (err, out) if p)

    def uninstall(self, name: str) -> tuple[int, str]:
        code, out, err = self._run(["plugin", "uninstall", name])
        return code, "\n".join(p for p in (err, out) if p)


def _default_plugin_cli(gemini_dir: Path) -> PluginCli | None:
    try:
        is_default_home = gemini_dir.resolve() == DEFAULT_GEMINI_DIR.resolve()
    except OSError:
        return None
    if is_default_home:
        binary = shutil.which("agy")
        if binary:
            return AgyPluginCli(binary)
    return None


def _resolve_plugin_cli(gemini_dir: Path, plugin_cli: Any) -> PluginCli | None:
    if plugin_cli is _UNSET:
        return _default_plugin_cli(gemini_dir)
    return plugin_cli


@dataclass(frozen=True)
class InstallTarget:
    """Represents one skill, agent, rule, or plugin mapping from repo to ~/.gemini/config."""

    kind: str
    source: Path
    destination: Path
    is_dir: bool


def discover_targets(repo_root: Path, gemini_dir: Path) -> list[InstallTarget]:
    """Discover all skills, agents, rules, and plugins to install into <gemini_dir>/config."""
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

    rules_file = repo_root / "rules" / "GEMINI.md"
    if rules_file.is_file():
        targets.append(
            InstallTarget(
                kind="rule",
                source=rules_file.resolve(),
                destination=config_dir / "GEMINI.md",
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
    return cast(dict[str, object], data) if isinstance(data, dict) else None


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
    return cast(dict[str, object], data) if isinstance(data, dict) else {}


def _write_manifest(gemini_dir: Path, data: dict[str, object]) -> None:
    path = _manifest_path(gemini_dir)
    cleaned: dict[str, object] = {
        key: value
        for key, value in data.items()
        if not (isinstance(value, dict) and not value)
    }
    if not cleaned:
        if path.exists():
            path.unlink()
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cleaned, indent=2) + "\n", encoding="utf-8")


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


def _manifest_section(target: InstallTarget) -> str:
    return f"{target.kind}s"


def _get_managed_file_entry(
    target: InstallTarget, manifest: dict[str, object], repo_root: Path
) -> dict[str, object] | None:
    entries = manifest.get(_manifest_section(target))
    if not isinstance(entries, dict):
        return None
    entry = cast(dict[str, object], entries).get(target.destination.name)
    if not isinstance(entry, dict):
        return None
    src = cast(dict[str, object], entry).get("source")
    if isinstance(src, str) and _is_inside_repo(Path(src), repo_root):
        return cast(dict[str, object], entry)
    return None


def _set_managed_file_entry(
    target: InstallTarget, manifest: dict[str, object], digest: str
) -> None:
    section = _manifest_section(target)
    entries = manifest.get(section)
    if not isinstance(entries, dict):
        entries = {}
        manifest[section] = entries
    entries[target.destination.name] = {
        "source": str(target.source),
        "digest": digest,
    }


def _pop_managed_file_entry(
    target: InstallTarget, manifest: dict[str, object]
) -> bool:
    entries = manifest.get(_manifest_section(target))
    if isinstance(entries, dict) and target.destination.name in entries:
        cast(dict[str, object], entries).pop(target.destination.name, None)
        return True
    return False


def _make_agy_installed_lookup(plugin_cli: PluginCli | None):
    cached: dict[str, set[str] | None] = {}

    def _lookup() -> set[str] | None:
        if plugin_cli is None:
            return None
        if "value" not in cached:
            cached["value"] = plugin_cli.list_installed()
        return cached["value"]

    return _lookup


def check_status(
    repo_root: Path = REPO_ROOT,
    gemini_dir: Path = DEFAULT_GEMINI_DIR,
    *,
    plugin_cli: Any = _UNSET,
) -> tuple[bool, list[str], list[str]]:
    """Inspect current symlink, managed copy, or agy plugin state without modifying files."""
    targets = discover_targets(repo_root, gemini_dir)
    manifest = _read_manifest(gemini_dir)
    active_cli = _resolve_plugin_cli(gemini_dir, plugin_cli)
    get_agy_installed = _make_agy_installed_lookup(active_cli)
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
                if target.kind == "plugin" and active_cli is not None:
                    installed = get_agy_installed()
                    if installed is None:
                        synced = False
                        errors.append(
                            f"Failed to query installed plugins via agy CLI for {dest}"
                        )
                        lines.append(
                            f"[conflict] {target.kind}: {dest} exists (unable to verify agy status)"
                        )
                    elif dest.name in installed:
                        expected_digest = _compute_dir_digest(
                            target.source, _common_lib_for_target(repo_root, target)
                        )
                        if _compute_dir_digest(dest, None) == expected_digest:
                            lines.append(f"[ok]       {target.kind} (agy): {dest}")
                        else:
                            synced = False
                            lines.append(f"[outdated] {target.kind} (agy): {dest}")
                    else:
                        synced = False
                        lines.append(
                            f"[conflict] {target.kind}: {dest} exists (unmanaged directory)"
                        )
                else:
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
            entry = _get_managed_file_entry(target, manifest, repo_root)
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


def _install_plugin_via_cli(
    target: InstallTarget,
    repo_root: Path,
    plugin_cli: PluginCli,
    get_agy_installed: Any,
    *,
    dry_run: bool,
    force: bool,
    prefix: str,
    lines: list[str],
    errors: list[str],
) -> None:
    dest = target.destination
    expected_digest = _compute_dir_digest(
        target.source, _common_lib_for_target(repo_root, target)
    )

    if dest.is_symlink():
        actual = _resolved_symlink_target(dest)
        if actual != target.source and not force:
            errors.append(
                f"Conflicting symlink at {dest} -> {actual} (pass --force to replace)"
            )
            return
        lines.append(f"{prefix}[install]    {target.kind} (agy): {dest}")
        if not dry_run:
            dest.unlink()
            code, detail = plugin_cli.install(
                target.source, dest.name, already_installed=False
            )
            if code != 0:
                errors.append(
                    f"agy plugin install failed for {target.source}: {detail or code}"
                )
        return

    if dest.is_dir():
        if _is_managed_copy_dir(dest, repo_root):
            lines.append(f"{prefix}[update]     {target.kind} (agy): {dest}")
            if not dry_run:
                shutil.rmtree(dest)
                code, detail = plugin_cli.install(
                    target.source, dest.name, already_installed=False
                )
                if code != 0:
                    errors.append(
                        f"agy plugin install failed for {target.source}: {detail or code}"
                    )
            return

        installed = get_agy_installed()
        if installed is None:
            errors.append(f"Failed to query installed plugins via agy CLI for {dest}")
            return
        if dest.name not in installed:
            errors.append(
                f"Cannot overwrite unmanaged directory at {dest}; remove or move it manually."
            )
            return
        if _compute_dir_digest(dest, None) == expected_digest:
            lines.append(f"[up to date] {target.kind} (agy): {dest}")
            return
        lines.append(f"{prefix}[update]     {target.kind} (agy): {dest}")
        if not dry_run:
            code, detail = plugin_cli.install(
                target.source, dest.name, already_installed=True
            )
            if code != 0:
                errors.append(
                    f"agy plugin install failed for {target.source}: {detail or code}"
                )
        return

    if dest.exists():
        errors.append(
            f"Cannot overwrite unmanaged file at {dest}; remove or move it manually."
        )
        return

    lines.append(f"{prefix}[install]    {target.kind} (agy): {dest}")
    if not dry_run:
        code, detail = plugin_cli.install(
            target.source, dest.name, already_installed=False
        )
        if code != 0:
            errors.append(
                f"agy plugin install failed for {target.source}: {detail or code}"
            )


def install_targets(
    repo_root: Path = REPO_ROOT,
    gemini_dir: Path = DEFAULT_GEMINI_DIR,
    *,
    mode: str = "copy",
    dry_run: bool = False,
    force: bool = False,
    plugin_cli: Any = _UNSET,
) -> tuple[int, list[str], list[str]]:
    """Install skills, agents, rules, and plugins into <gemini_dir>/config/."""
    if mode not in ("symlink", "copy"):
        return 1, [], [f"Unsupported install mode '{mode}' (use 'symlink' or 'copy')."]

    targets = discover_targets(repo_root, gemini_dir)
    manifest = _read_manifest(gemini_dir)
    active_cli = _resolve_plugin_cli(gemini_dir, plugin_cli)
    get_agy_installed = _make_agy_installed_lookup(active_cli)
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
            elif not target.is_dir and dest.is_file() and _get_managed_file_entry(target, manifest, repo_root):
                lines.append(f"{prefix}[switch]     {target.kind}: {dest} -> {target.source}")
                if not dry_run:
                    dest.unlink()
                    dest.symlink_to(target.source)
                    if _pop_managed_file_entry(target, manifest):
                        manifest_changed = True
            elif not target.is_dir and dest.is_file():
                if not force:
                    errors.append(
                        f"Cannot overwrite unmanaged file at {dest}; remove or move it manually, or pass --force to replace."
                    )
                    continue
                lines.append(f"{prefix}[replace]    {target.kind}: {dest} -> {target.source}")
                if not dry_run:
                    dest.unlink()
                    dest.symlink_to(target.source)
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
        if target.kind == "plugin" and active_cli is not None:
            _install_plugin_via_cli(
                target,
                repo_root,
                active_cli,
                get_agy_installed,
                dry_run=dry_run,
                force=force,
                prefix=prefix,
                lines=lines,
                errors=errors,
            )
            continue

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
                    _set_managed_file_entry(target, manifest, digest)
                    manifest_changed = True
            elif dest.is_file():
                entry = _get_managed_file_entry(target, manifest, repo_root)
                if entry is None:
                    if not force:
                        errors.append(
                            f"Cannot overwrite unmanaged file at {dest}; remove or move it manually, or pass --force to replace."
                        )
                        continue
                    lines.append(f"{prefix}[replace]    {target.kind}: {dest}")
                    if not dry_run:
                        shutil.copy2(target.source, dest)
                        _set_managed_file_entry(target, manifest, digest)
                        manifest_changed = True
                    continue
                if entry.get("digest") == digest and _compute_file_digest(dest) == digest:
                    lines.append(f"[up to date] {target.kind}: {dest}")
                    continue
                lines.append(f"{prefix}[update]     {target.kind}: {dest}")
                if not dry_run:
                    shutil.copy2(target.source, dest)
                    _set_managed_file_entry(target, manifest, digest)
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
                    _set_managed_file_entry(target, manifest, digest)
                    manifest_changed = True

    if manifest_changed and not dry_run:
        _write_manifest(gemini_dir, manifest)

    return (1 if errors else 0), lines, errors


def uninstall_targets(
    repo_root: Path = REPO_ROOT,
    gemini_dir: Path = DEFAULT_GEMINI_DIR,
    *,
    dry_run: bool = False,
    plugin_cli: Any = _UNSET,
) -> tuple[int, list[str], list[str]]:
    """Remove symlinks, managed copies, or agy-installed plugins originating from repo_root."""
    targets = discover_targets(repo_root, gemini_dir)
    manifest = _read_manifest(gemini_dir)
    active_cli = _resolve_plugin_cli(gemini_dir, plugin_cli)
    get_agy_installed = _make_agy_installed_lookup(active_cli)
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
            elif (
                target.kind == "plugin"
                and _read_marker(dest) is None
                and active_cli is not None
            ):
                installed = get_agy_installed()
                if installed is None:
                    errors.append(
                        f"Failed to query installed plugins via agy CLI for {dest}"
                    )
                    lines.append(
                        f"[skip]       {target.kind}: {dest} (unable to verify agy status)"
                    )
                elif dest.name in installed:
                    lines.append(f"{prefix}[uninstall]  {target.kind} (agy): {dest}")
                    if not dry_run:
                        code, detail = active_cli.uninstall(dest.name)
                        if code != 0:
                            errors.append(
                                f"agy plugin uninstall failed for {dest.name}: {detail or code}"
                            )
                else:
                    lines.append(f"[skip]       {target.kind}: {dest} is unmanaged")
            else:
                lines.append(f"[skip]       {target.kind}: {dest} is unmanaged")
        elif not target.is_dir and dest.is_file():
            if _get_managed_file_entry(target, manifest, repo_root) is not None:
                lines.append(f"{prefix}[remove]     {target.kind}: {dest}")
                if not dry_run:
                    dest.unlink()
                    if _pop_managed_file_entry(target, manifest):
                        manifest_changed = True
            else:
                lines.append(f"[skip]       {target.kind}: {dest} is unmanaged")
        elif dest.exists():
            lines.append(f"[skip]       {target.kind}: {dest} is unmanaged")
        else:
            lines.append(f"[absent]     {target.kind}: {dest}")

    if manifest_changed and not dry_run:
        _write_manifest(gemini_dir, manifest)

    return (1 if errors else 0), lines, errors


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
        default="copy",
        help="Install mode: copy (default) or symlink.",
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
        help="Replace conflicting symlinks and unmanaged files (never deletes unmanaged directories).",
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
