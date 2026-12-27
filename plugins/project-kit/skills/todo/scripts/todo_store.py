#!/usr/bin/env python3
"""Read and write external project TODO checklists safely outside the repo."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import glob as _glob
import io
from pathlib import Path
import sys
from typing import Any

import todo_cli
from todo_cli import LintRunner, TodoCliArgs
import todo_markdown

sys.dont_write_bytecode = True

_SCRIPT_DIR = Path(__file__).resolve().parent
for _parent in _SCRIPT_DIR.parents:
    _lib_dir = _parent / "lib"
    if (_lib_dir / "agent_kit_common.py").is_file():
        if str(_lib_dir) not in sys.path:
            sys.path.insert(0, str(_lib_dir))
        break

from agent_kit_common import (
    GitRunner,
    GlobFn,
    lint_external_markdown,
    load_repo_config,
    resolve_drive_folders,
    resolve_todo_filename,
    run_git,
    run_markdownlint,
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
            + "Set 'docs_dir' in .agents/project.json (or pass drive_dir)."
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
    lint_runner: LintRunner = run_markdownlint,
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
        lint_code, lint_output = lint_external_markdown(target, repo_root, lint_runner)
        if lint_code != 0:
            msg = f"markdownlint-cli2 failed ({lint_code}) for {target}"
            if lint_output:
                msg = f"{msg}:\n{lint_output}"
            return target, [msg]

    return target, []


def add_todo_item(
    *,
    title: str,
    details: Sequence[str] = (),
    repo_root: Path,
    drive_dir: Path | None = None,
    todo_file: str | None = None,
    dry_run: bool = False,
    skip_markdownlint: bool = False,
    git_runner: GitRunner = run_git,
    lint_runner: LintRunner = run_markdownlint,
    env: Mapping[str, str] | None = None,
) -> tuple[Path | None, list[str]]:
    """Atomically append one formatted TODO item without caller-side full rewrite."""
    target, existing_content, errors = read_todo(
        repo_root=repo_root,
        drive_dir=drive_dir,
        todo_file=todo_file,
        git_runner=git_runner,
        env=env,
    )
    if errors:
        return None, errors

    try:
        updated = todo_markdown.add_todo_item_markdown(
            existing_content, title=title, details=details
        )
    except ValueError as exc:
        return target, [str(exc)]

    return save_todo(
        content=updated,
        repo_root=repo_root,
        drive_dir=drive_dir,
        todo_file=todo_file,
        dry_run=dry_run,
        skip_markdownlint=skip_markdownlint,
        git_runner=git_runner,
        lint_runner=lint_runner,
        env=env,
    )


def remove_todo_item(
    *,
    match: str,
    repo_root: Path,
    drive_dir: Path | None = None,
    todo_file: str | None = None,
    dry_run: bool = False,
    skip_markdownlint: bool = False,
    git_runner: GitRunner = run_git,
    lint_runner: LintRunner = run_markdownlint,
    env: Mapping[str, str] | None = None,
) -> tuple[Path | None, str | None, list[str]]:
    """Atomically remove the single matching TODO item from the checklist."""
    target, existing_content, errors = read_todo(
        repo_root=repo_root,
        drive_dir=drive_dir,
        todo_file=todo_file,
        git_runner=git_runner,
        env=env,
    )
    if errors:
        return None, None, errors
    if existing_content is None:
        return target, None, [f"TODO file does not exist: {target}"]

    try:
        updated, removed_title = todo_markdown.remove_todo_item_markdown(
            existing_content, match=match
        )
    except ValueError as exc:
        return target, None, [str(exc)]

    saved_path, save_errors = save_todo(
        content=updated,
        repo_root=repo_root,
        drive_dir=drive_dir,
        todo_file=todo_file,
        dry_run=dry_run,
        skip_markdownlint=skip_markdownlint,
        git_runner=git_runner,
        lint_runner=lint_runner,
        env=env,
    )
    return saved_path, removed_title, save_errors


def parse_args(argv: list[str] | None = None) -> TodoCliArgs:
    """Parse CLI arguments."""
    return todo_cli.parse_args(argv)


def main(
    argv: list[str] | None = None,
    *,
    git_runner: GitRunner = run_git,
    lint_runner: LintRunner = run_markdownlint,
    stdin_stream: io.TextIOBase | None = None,
) -> int:
    """CLI entry point."""
    return todo_cli.run_cli(
        argv,
        read_fn=read_todo,
        save_fn=save_todo,
        add_fn=add_todo_item,
        remove_fn=remove_todo_item,
        git_runner=git_runner,
        lint_runner=lint_runner,
        stdin_stream=stdin_stream,
    )


if __name__ == "__main__":
    raise SystemExit(main())
