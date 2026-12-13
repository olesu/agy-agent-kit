#!/usr/bin/env python3
"""Read-only collector for external ATDD docs, spec index, and git state."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
import glob as _glob
from pathlib import Path
import re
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

from agent_kit_common import (  # noqa: E402
    DRIVE_ATDD_GLOB,
    GitRunner,
    GlobFn,
    load_repo_config,
    resolve_drive_folders,
    resolve_todo_filename,
    run_git,
    to_file_uri,
)
import snapshot_context  # noqa: E402


WORKSHOP_STATUS_DONE_RE = re.compile(
    r"(?im)^(?:[-*]\s*)?(?:\*\*)?status(?:\*\*)?:\s*(done|completed|archived)\b"
)
UNCHECKED_TASK_RE = re.compile(r"(?m)^\s*-\s*\[ \]")
CHECKED_TASK_RE = re.compile(r"(?m)^\s*-\s*\[[xX]\]")


def _extract_first_h1(content: str) -> str:
    for line in content.splitlines():
        if line.startswith("# "):
            return line[2:].strip() or "(untitled)"
    return "(untitled)"


def _classify_completed_doc(
    md_file: Path, content: str, *, todo_filename: str
) -> str | None:
    """Return a short reason if md_file is completed/archived, else None."""
    if md_file.name == todo_filename:
        return None

    stem_lower = md_file.stem.lower()
    if stem_lower.endswith(("-done", "-archive", "-archived")) or stem_lower.startswith(
        ("archive-", "archived-")
    ):
        return "archived filename"

    if md_file.name.startswith("three-amigos-"):
        if WORKSHOP_STATUS_DONE_RE.search(content):
            return "completed status"
        checked = len(CHECKED_TASK_RE.findall(content))
        unchecked = len(UNCHECKED_TASK_RE.findall(content))
        if checked > 0 and unchecked == 0:
            return f"completed: {checked}/{checked} checklist items checked"

    return None


def collect_drive_docs(
    drive_glob: str = DRIVE_ATDD_GLOB,
    *,
    drive_dir: Path | None = None,
    repo_root: Path = Path.cwd(),
    repo_config: Mapping[str, Any] | None = None,
    git_runner: GitRunner = run_git,
    env: Mapping[str, str] | None = None,
    glob_fn: GlobFn = _glob.glob,
    include_completed: bool = False,
) -> tuple[list[str], list[str]]:
    """Collect active markdown files and summarize completed/archived docs."""
    errors: list[str] = []
    lines: list[str] = []

    config = repo_config
    if config is None:
        try:
            config = load_repo_config(repo_root)
        except ValueError as exc:
            errors.append(str(exc))
            return lines, errors

    try:
        todo_filename = resolve_todo_filename(config)
    except ValueError as exc:
        errors.append(str(exc))
        return lines, errors

    folders = resolve_drive_folders(
        drive_glob,
        drive_dir=drive_dir,
        repo_root=repo_root,
        repo_config=config,
        git_runner=git_runner,
        env=env,
        glob_fn=glob_fn,
    )
    if not folders:
        target = str(drive_dir) if drive_dir is not None else drive_glob
        errors.append(
            f"ATDD Drive folder not found or inaccessible: {target}"
        )
        return lines, errors

    md_files = sorted(
        f
        for folder in folders
        for f in folder.iterdir()
        if f.is_file() and f.suffix == ".md"
    )
    if not md_files:
        errors.append(f"No .md files found under {[str(f) for f in folders]}")
        return lines, errors

    lines.append("=== GOOGLE DRIVE ATDD MARKDOWN FILES ===")
    lines.append(f"TODO_FILE: {todo_filename}")
    summarized: list[str] = []
    for md_file in md_files:
        try:
            content = md_file.read_text(encoding="utf-8")
        except OSError as exc:
            errors.append(f"Failed to read {md_file}: {exc}")
            continue

        reason = None if include_completed else _classify_completed_doc(
            md_file, content, todo_filename=todo_filename
        )
        if reason is not None:
            title = _extract_first_h1(content)
            summarized.append(
                f"- `{md_file.name}` — {title} ({reason}) ({to_file_uri(md_file)})"
            )
            continue

        lines.append(f"\n--- FILE: {md_file} ---")
        lines.append(f"URI: {to_file_uri(md_file)}")
        lines.append(content.rstrip())

    if summarized:
        lines.append("\n=== COMPLETED / ARCHIVED ATDD DOCS (SUMMARIZED) ===")
        lines.extend(summarized)

    return lines, errors


def collect_spec_index(
    repo_root: Path,
    *,
    repo_config: Mapping[str, Any] | None = None,
) -> list[str]:
    """Return a compact @Suite/@Test (or file) index for the repo's specs_dir."""
    config = repo_config if repo_config is not None else load_repo_config(repo_root)
    specs_path, specs_rel = snapshot_context.resolve_config_path(
        repo_root, config, "specs_dir", "Tests/Specs"
    )
    lines = ["", f"=== SPEC INDEX ({specs_rel}/) ==="]
    if not specs_path.is_dir():
        lines.append(f"({specs_rel} directory not found)")
        return lines

    profile = config.get("snapshot_profile") or "generic"
    if profile == "swift-hexagonal" or bool(snapshot_context.find_swift_files(specs_path)):
        lines.extend(snapshot_context.extract_specs(repo_root, specs_rel))
    else:
        lines.extend(snapshot_context.list_directory_files(repo_root, specs_rel))
    return lines


def collect_git_state(
    repo_root: Path, git_runner: GitRunner = run_git
) -> tuple[list[str], list[str]]:
    """Collect git working tree status and stash stat summaries for repo_root."""
    errors: list[str] = []
    lines: list[str] = ["\n=== GIT STATUS & STASHES ==="]

    code, status_out, status_err = git_runner(["status", "-s"], repo_root)
    if code != 0:
        errors.append(f"git status -s failed ({code}): {status_err}")
    else:
        lines.append("git status -s:")
        lines.append(status_out if status_out else "(clean)")

    code, stash_out, stash_err = git_runner(["stash", "list"], repo_root)
    if code != 0:
        errors.append(f"git stash list failed ({code}): {stash_err}")
    else:
        lines.append("\ngit stash list:")
        lines.append(stash_out if stash_out else "(none)")
        if stash_out:
            for entry in stash_out.splitlines():
                stash_ref = entry.split(":", 1)[0].strip()
                p_code, p_out, p_err = git_runner(
                    ["stash", "show", "--stat", stash_ref], repo_root
                )
                lines.append(f"\n--- {stash_ref} ---")
                if p_code != 0:
                    errors.append(
                        f"git stash show --stat {stash_ref} failed ({p_code}): {p_err}"
                    )
                else:
                    lines.append(p_out)

    return lines, errors


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Collect external ATDD markdown docs, spec index, and git state."
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--drive-only", action="store_true", help="Only read external ATDD docs."
    )
    group.add_argument(
        "--git-only", action="store_true", help="Only inspect git status and stashes."
    )
    parser.add_argument(
        "--include-completed",
        action="store_true",
        help="Include full bodies of completed workshops and *-done/archive files.",
    )
    parser.add_argument(
        "--drive-dir",
        type=Path,
        default=None,
        help="Explicit ATDD docs folder (overrides env, .agents/project.json, and default glob).",
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path.cwd(),
        help="Repository root for config and git inspection (default: current directory).",
    )
    return parser.parse_args(argv)


def main(
    argv: list[str] | None = None,
    *,
    drive_glob: str = DRIVE_ATDD_GLOB,
    git_runner: GitRunner = run_git,
) -> int:
    """CLI entry point."""
    args = parse_args(argv)

    all_lines: list[str] = []
    all_errors: list[str] = []
    config: dict[str, Any] = {}

    if not args.git_only:
        try:
            config = load_repo_config(args.repo)
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        drive_lines, drive_errors = collect_drive_docs(
            drive_glob=drive_glob,
            drive_dir=args.drive_dir,
            repo_root=args.repo,
            repo_config=config,
            git_runner=git_runner,
            include_completed=args.include_completed,
        )
        all_lines.extend(drive_lines)
        all_errors.extend(drive_errors)

    if not args.drive_only:
        git_lines, git_errors = collect_git_state(
            args.repo, git_runner=git_runner
        )
        all_lines.extend(git_lines)
        all_errors.extend(git_errors)

    if not args.drive_only and not args.git_only:
        all_lines.extend(collect_spec_index(args.repo, repo_config=config))

    if all_lines:
        print("\n".join(all_lines))

    if all_errors:
        for err in all_errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
