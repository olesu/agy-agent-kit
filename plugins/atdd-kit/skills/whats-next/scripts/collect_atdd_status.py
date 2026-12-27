#!/usr/bin/env python3
"""Read-only collector for external ATDD docs, spec index, and git state."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
import glob as _glob
from pathlib import Path
import sys
from typing import Any

sys.dont_write_bytecode = True

_SCRIPT_DIR = Path(__file__).resolve().parent
for _parent in _SCRIPT_DIR.parents:
    _lib_dir = _parent / "lib"
    if (_lib_dir / "agent_kit_common.py").is_file():
        if str(_lib_dir) not in sys.path:
            sys.path.insert(0, str(_lib_dir))
        break

_THREE_AMIGOS_SCRIPTS = _SCRIPT_DIR.parents[1] / "three-amigos" / "scripts"
if _THREE_AMIGOS_SCRIPTS.is_dir() and str(_THREE_AMIGOS_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_THREE_AMIGOS_SCRIPTS))

from agent_kit_common import (
    DRIVE_ATDD_GLOB, GitRunner, GlobFn, load_repo_config,
    resolve_drive_folders, resolve_repo_root, resolve_todo_filename, run_git,
    to_file_uri,
)
import atdd_cross_check
import snapshot_context
import workshop_parser


def _format_drive_entry(
    md_file: Path, content: str, *, todo_filename: str, include_completed: bool, summarized: list[str]
) -> list[str]:
    reason = None if include_completed else workshop_parser.classify_completed_doc(
        md_file, content, todo_filename=todo_filename
    )
    if reason is not None:
        title = workshop_parser.extract_first_h1(content)
        summarized.append(f"- `{md_file.name}` — {title} ({reason}) ({to_file_uri(md_file)})")
        return []
    if not include_completed and md_file.name.startswith("three-amigos-"):
        parsed = workshop_parser.parse_active_workshop(md_file.name, to_file_uri(md_file), content)
        return workshop_parser.format_parsed_workshop(parsed, md_file)
    return [f"\n--- FILE: {md_file} ---", f"URI: {to_file_uri(md_file)}", content.rstrip()]


def _list_md_files(folders: list[Path]) -> list[Path]:
    return sorted(
        f for folder in folders for f in folder.iterdir() if f.is_file() and f.suffix == ".md"
    )


def _load_drive_setup(
    drive_glob: str, drive_dir: Path | None, repo_root: Path,
    repo_config: Mapping[str, Any] | None, git_runner: GitRunner,
    env: Mapping[str, str] | None, glob_fn: GlobFn,
) -> tuple[str, list[Path], list[str]]:
    try:
        config = repo_config if repo_config is not None else load_repo_config(repo_root)
        todo_filename = resolve_todo_filename(config)
    except ValueError as exc:
        return "", [], [str(exc)]
    folders = resolve_drive_folders(
        drive_glob, drive_dir=drive_dir, repo_root=repo_root,
        repo_config=config, git_runner=git_runner, env=env, glob_fn=glob_fn,
    )
    if not folders:
        return "", [], [f"ATDD Drive folder not found or inaccessible: {drive_dir or drive_glob}"]
    md_files = _list_md_files(folders)
    return (todo_filename, md_files, []) if md_files else ("", [], [f"No .md files found under {[str(f) for f in folders]}"])


def collect_drive_docs(
    drive_glob: str = DRIVE_ATDD_GLOB,
    *,
    drive_dir: Path | None = None,
    repo_root: Path | None = None,
    repo_config: Mapping[str, Any] | None = None,
    git_runner: GitRunner = run_git,
    env: Mapping[str, str] | None = None,
    glob_fn: GlobFn = _glob.glob,
    include_completed: bool = False,
) -> tuple[list[str], list[str]]:
    """Collect active markdown files and summarize completed/archived docs."""
    todo_filename, md_files, errors = _load_drive_setup(
        drive_glob, drive_dir, resolve_repo_root(repo_root), repo_config, git_runner, env, glob_fn
    )
    if errors:
        return [], errors
    lines = ["=== GOOGLE DRIVE ATDD MARKDOWN FILES ===", f"TODO_FILE: {todo_filename}"]
    summarized: list[str] = []
    for md_file in md_files:
        try:
            content = md_file.read_text(encoding="utf-8")
        except OSError as exc:
            errors.append(f"Failed to read {md_file}: {exc}")
            continue
        lines.extend(
            _format_drive_entry(
                md_file, content, todo_filename=todo_filename,
                include_completed=include_completed, summarized=summarized,
            )
        )
    if summarized:
        lines.extend(["\n=== COMPLETED / ARCHIVED ATDD DOCS (SUMMARIZED) ===", *summarized])
    return lines, errors


def collect_spec_index(
    repo_root: Path, *, repo_config: Mapping[str, Any] | None = None
) -> list[str]:
    """Return a compact spec index across Swift, Python, .feature, or generic files."""
    config = repo_config if repo_config is not None else load_repo_config(repo_root)
    profile = config.get("snapshot_profile") or "generic"
    specs_default = snapshot_context.default_specs_dir(profile)
    specs_path, specs_rel = snapshot_context.resolve_config_path(
        repo_root, config, "specs_dir", specs_default
    )
    lines = ["", f"=== SPEC INDEX ({specs_rel}/) ==="]
    if not specs_path.is_dir():
        lines.append(f"({specs_rel} directory not found)")
        return lines
    lines.extend(snapshot_context.extract_spec_index(repo_root, specs_rel, profile=profile))
    return lines


def collect_git_state(
    repo_root: Path, git_runner: GitRunner = run_git
) -> tuple[list[str], list[str]]:
    """Collect git working tree status and stash stat summaries for repo_root."""
    errors: list[str] = []
    lines = ["\n=== GIT STATUS & STASHES ==="]
    code, status_out, status_err = git_runner(["status", "-s"], repo_root)
    if code != 0:
        errors.append(f"git status -s failed ({code}): {status_err}")
    else:
        lines.extend(["git status -s:", status_out or "(clean)"])
    code, stash_out, stash_err = git_runner(["stash", "list"], repo_root)
    if code != 0:
        errors.append(f"git stash list failed ({code}): {stash_err}")
        return lines, errors
    lines.extend(["\ngit stash list:", stash_out or "(none)"])
    for entry in stash_out.splitlines() if stash_out else ():
        stash_ref = entry.split(":", 1)[0].strip()
        p_code, p_out, p_err = git_runner(["stash", "show", "--stat", stash_ref], repo_root)
        lines.append(f"\n--- {stash_ref} ---")
        if p_code != 0:
            errors.append(f"git stash show --stat {stash_ref} failed ({p_code}): {p_err}")
        else:
            lines.append(p_out)
    return lines, errors


def collect_status(
    repo_root: Path,
    *,
    drive_only: bool = False,
    git_only: bool = False,
    include_completed: bool = False,
    drive_glob: str = DRIVE_ATDD_GLOB,
    drive_dir: Path | None = None,
    git_runner: GitRunner = run_git,
) -> tuple[list[str], list[str]]:
    """Orchestrate Drive docs, git state, spec index, and pre-cross-check summary."""
    all_lines: list[str] = []
    all_errors: list[str] = []
    config: dict[str, Any] = {}
    if not git_only:
        config = load_repo_config(repo_root)
        drive_lines, drive_errors = collect_drive_docs(
            drive_glob=drive_glob, drive_dir=drive_dir, repo_root=repo_root,
            repo_config=config, git_runner=git_runner, include_completed=include_completed,
        )
        all_lines.extend(drive_lines)
        all_errors.extend(drive_errors)
    if not drive_only:
        git_lines, git_errors = collect_git_state(repo_root, git_runner=git_runner)
        all_lines.extend(git_lines)
        all_errors.extend(git_errors)
    if not drive_only and not git_only:
        spec_lines = collect_spec_index(repo_root, repo_config=config)
        all_lines.extend(spec_lines)
        all_lines.extend(
            atdd_cross_check.collect_pre_cross_check(
                repo_root, drive_glob=drive_glob, drive_dir=drive_dir,
                repo_config=config, spec_index_lines=spec_lines, git_runner=git_runner,
            )
        )
    return all_lines, all_errors


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(description="Collect external ATDD docs, spec index, and git state.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--drive-only", action="store_true", help="Only read external ATDD docs.")
    group.add_argument("--git-only", action="store_true", help="Only inspect git status and stashes.")
    parser.add_argument("--include-completed", action="store_true", help="Include full bodies of completed/archived docs.")
    parser.add_argument("--drive-dir", type=Path, default=None, help="Explicit ATDD docs folder override.")
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="Repository root (default: cwd).")
    return parser.parse_args(argv)


def main(
    argv: list[str] | None = None, *, drive_glob: str = DRIVE_ATDD_GLOB, git_runner: GitRunner = run_git
) -> int:
    """CLI entry point."""
    args = parse_args(argv)
    try:
        all_lines, all_errors = collect_status(
            args.repo, drive_only=args.drive_only, git_only=args.git_only,
            include_completed=args.include_completed, drive_glob=drive_glob,
            drive_dir=args.drive_dir, git_runner=git_runner,
        )
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    if all_lines:
        print("\n".join(all_lines))
    for err in all_errors:
        print(f"ERROR: {err}", file=sys.stderr)
    return 1 if all_errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
