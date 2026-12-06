#!/usr/bin/env python3
"""Read and write external project TODO checklists safely outside the repo."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
import glob as _glob
import io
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

from agent_kit_common import (  # noqa: E402
    GitRunner,
    GlobFn,
    load_repo_config,
    resolve_drive_folders,
    resolve_todo_filename,
    run_git,
    run_markdownlint,
    to_file_uri,
)


def resolve_todo_path(
    *,
    repo_root: Path,
    drive_dir: Path | None = None,
    repo_config: Mapping[str, Any] | None = None,
    todo_file: str | None = None,
    git_runner: GitRunner = run_git,
    env: Mapping[str, str] | None = None,
    glob_fn: GlobFn = _glob.glob,
) -> Path:
    """Resolve and guard the external TODO checklist path."""
    config = repo_config if repo_config is not None else load_repo_config(repo_root)
    filename = resolve_todo_filename(config, override=todo_file)
    folders = resolve_drive_folders(
        None,
        drive_dir=drive_dir,
        repo_root=repo_root,
        repo_config=config,
        git_runner=git_runner,
        env=env,
        glob_fn=glob_fn,
    )
    if not folders:
        raise FileNotFoundError(
            "External docs folder not configured or not found. "
            "Set 'docs_dir' in .agents/project.json (or pass drive_dir)."
        )

    target = folders[0] / filename
    resolved_target = target.resolve()
    resolved_repo = repo_root.resolve()
    if resolved_target.is_relative_to(resolved_repo):
        raise ValueError(
            f"Refusing to access TODO checklist inside repository: {resolved_target}"
        )
    return target


def read_todo(
    *,
    repo_root: Path,
    drive_dir: Path | None = None,
    todo_file: str | None = None,
    git_runner: GitRunner = run_git,
    env: Mapping[str, str] | None = None,
) -> tuple[Path | None, str | None, list[str]]:
    """Read the external TODO checklist if present, returning (path, content, errors)."""
    try:
        target = resolve_todo_path(
            repo_root=repo_root,
            drive_dir=drive_dir,
            todo_file=todo_file,
            git_runner=git_runner,
            env=env,
        )
    except (FileNotFoundError, ValueError) as exc:
        return None, None, [str(exc)]

    if target.is_dir():
        return None, None, [f"TODO path is a directory: {target}"]

    if not target.exists():
        return target, None, []

    try:
        content = target.read_text(encoding="utf-8")
    except OSError as exc:
        return target, None, [f"Failed to read {target}: {exc}"]

    return target, content, []


def save_todo(
    *,
    content: str,
    repo_root: Path,
    drive_dir: Path | None = None,
    todo_file: str | None = None,
    dry_run: bool = False,
    skip_markdownlint: bool = False,
    git_runner: GitRunner = run_git,
    lint_runner: Any = run_markdownlint,
    env: Mapping[str, str] | None = None,
) -> tuple[Path | None, list[str]]:
    """Write the external TODO checklist and optionally run markdownlint-cli2."""
    if not content.strip():
        return None, ["TODO checklist content is empty."]

    try:
        target = resolve_todo_path(
            repo_root=repo_root,
            drive_dir=drive_dir,
            todo_file=todo_file,
            git_runner=git_runner,
            env=env,
        )
    except (FileNotFoundError, ValueError) as exc:
        return None, [str(exc)]

    if target.is_dir():
        return None, [f"TODO path is a directory: {target}"]

    if dry_run:
        return target, []

    normalized_text = content.rstrip() + "\n"
    try:
        target.write_text(normalized_text, encoding="utf-8")
    except OSError as exc:
        return None, [f"Failed to write {target}: {exc}"]

    if not skip_markdownlint:
        lint_code, lint_output = lint_runner(target)
        if lint_code != 0:
            msg = f"markdownlint-cli2 failed ({lint_code}) for {target}"
            if lint_output:
                msg = f"{msg}:\n{lint_output}"
            return target, [msg]

    return target, []


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Read and write external project TODO checklists."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--read",
        action="store_true",
        help="Read the external TODO checklist (default).",
    )
    mode.add_argument(
        "--write",
        action="store_true",
        help="Write the external TODO checklist from --input or stdin.",
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path.cwd(),
        help="Repository root for .agents/project.json and repo-isolation guard.",
    )
    parser.add_argument(
        "--drive-dir",
        type=Path,
        default=None,
        help="Explicit external docs folder (overrides env and .agents/project.json).",
    )
    parser.add_argument(
        "--todo-file",
        default=None,
        help="Override TODO filename (defaults to .agents/project.json todo_file or todo.md).",
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=None,
        help="Input markdown file for --write (reads stdin if omitted).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and print target path + URI without writing.",
    )
    parser.add_argument(
        "--skip-markdownlint",
        action="store_true",
        help="Skip running markdownlint-cli2 after writing.",
    )
    return parser.parse_args(argv)


def main(
    argv: list[str] | None = None,
    *,
    git_runner: GitRunner = run_git,
    lint_runner: Any = run_markdownlint,
    stdin_stream: io.TextIOBase | None = None,
) -> int:
    """CLI entry point."""
    args = parse_args(argv)

    if args.write:
        if args.input is not None:
            try:
                content = args.input.read_text(encoding="utf-8")
            except OSError as exc:
                print(
                    f"ERROR: Failed to read input file {args.input}: {exc}",
                    file=sys.stderr,
                )
                return 1
        else:
            stream = stdin_stream if stdin_stream is not None else sys.stdin
            content = stream.read()

        target, errors = save_todo(
            content=content,
            repo_root=args.repo,
            drive_dir=args.drive_dir,
            todo_file=args.todo_file,
            dry_run=args.dry_run,
            skip_markdownlint=args.skip_markdownlint,
            git_runner=git_runner,
            lint_runner=lint_runner,
        )
        if errors:
            for err in errors:
                print(f"ERROR: {err}", file=sys.stderr)
            return 1
        assert target is not None
        prefix = "Dry run" if args.dry_run else "Saved"
        print(f"{prefix}: {target}")
        print(f"URI: {to_file_uri(target)}")
        return 0

    target, content, errors = read_todo(
        repo_root=args.repo,
        drive_dir=args.drive_dir,
        todo_file=args.todo_file,
        git_runner=git_runner,
    )
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    assert target is not None
    print(f"File: {target}")
    print(f"URI: {to_file_uri(target)}")
    if content is None:
        print("Exists: false")
        print("\n(TODO file does not exist yet; run --write to create it.)")
    else:
        print("Exists: true")
        print()
        print(content.rstrip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
