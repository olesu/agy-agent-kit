"""CLI argument parsing and output formatting for external TODO checklists."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
import io
from pathlib import Path
import sys
from typing import cast

from agent_kit_common import GitRunner, to_file_uri
import todo_markdown


LintRunner = Callable[[Path], tuple[int, str]]


@dataclass(frozen=True, slots=True)
class TodoCliArgs:
    """Typed CLI arguments parsed for todo_store."""

    write: bool
    add: str | None
    remove: str | None
    detail: tuple[str, ...]
    repo: Path
    drive_dir: Path | None
    todo_file: str | None
    input: Path | None
    dry_run: bool
    skip_markdownlint: bool


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Read and write external project TODO checklists."
    )
    mode = parser.add_mutually_exclusive_group()
    _ = mode.add_argument(
        "--read",
        action="store_true",
        help="Read the external TODO checklist (default).",
    )
    _ = mode.add_argument(
        "--write",
        action="store_true",
        help="Write the external TODO checklist from --input or stdin.",
    )
    _ = mode.add_argument(
        "--add",
        metavar="TITLE",
        default=None,
        help="Atomically append a single TODO item with the given title.",
    )
    _ = mode.add_argument(
        "--remove",
        metavar="MATCH",
        default=None,
        help="Atomically remove the single TODO item matching MATCH.",
    )
    _ = parser.add_argument(
        "--detail",
        action="append",
        default=[],
        help="Indented sub-bullet detail for --add (repeatable).",
    )
    _ = parser.add_argument(
        "--repo",
        type=Path,
        default=Path.cwd(),
        help="Repository root for .agents/project.json and repo-isolation guard.",
    )
    _ = parser.add_argument(
        "--drive-dir",
        type=Path,
        default=None,
        help="Explicit external docs folder (overrides env and .agents/project.json).",
    )
    _ = parser.add_argument(
        "--todo-file",
        default=None,
        help="Override TODO filename (defaults to .agents/project.json todo_file or todo.md).",
    )
    _ = parser.add_argument(
        "--input",
        type=Path,
        default=None,
        help="Input markdown file for --write (reads stdin if omitted).",
    )
    _ = parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and print target path + URI without writing.",
    )
    _ = parser.add_argument(
        "--skip-markdownlint",
        action="store_true",
        help="Skip running markdownlint-cli2 after writing.",
    )
    return parser


def _opt_str(data: Mapping[str, object], key: str) -> str | None:
    val = data.get(key)
    return val if isinstance(val, str) else None


def _opt_path(data: Mapping[str, object], key: str) -> Path | None:
    val = data.get(key)
    return val if isinstance(val, Path) else None


def _str_tuple(data: Mapping[str, object], key: str) -> tuple[str, ...]:
    val = data.get(key)
    if not isinstance(val, list):
        return ()
    return tuple(item for item in cast(list[object], val) if isinstance(item, str))


def _to_cli_args(ns: argparse.Namespace) -> TodoCliArgs:
    data: dict[str, object] = vars(ns)
    repo = _opt_path(data, "repo")
    return TodoCliArgs(
        write=bool(data.get("write", False)),
        add=_opt_str(data, "add"),
        remove=_opt_str(data, "remove"),
        detail=_str_tuple(data, "detail"),
        repo=repo if repo is not None else Path.cwd(),
        drive_dir=_opt_path(data, "drive_dir"),
        todo_file=_opt_str(data, "todo_file"),
        input=_opt_path(data, "input"),
        dry_run=bool(data.get("dry_run", False)),
        skip_markdownlint=bool(data.get("skip_markdownlint", False)),
    )


def parse_args(argv: list[str] | None = None) -> TodoCliArgs:
    """Parse CLI arguments into a typed TodoCliArgs instance."""
    return _to_cli_args(_build_parser().parse_args(argv))


def _print_errors(errors: Sequence[str]) -> int:
    for err in errors:
        print(f"ERROR: {err}", file=sys.stderr)
    return 1


def _report_save_result(
    target: Path | None,
    errors: Sequence[str],
    *,
    dry_run: bool,
    extra_line: str | None = None,
) -> int:
    if errors:
        return _print_errors(errors)
    assert target is not None
    prefix = "Dry run" if dry_run else "Saved"
    print(f"{prefix}: {target}")
    print(f"URI: {to_file_uri(target)}")
    if extra_line:
        print(extra_line)
    return 0


def _cli_write(
    args: TodoCliArgs,
    *,
    save_fn: Callable[..., tuple[Path | None, list[str]]],
    git_runner: GitRunner,
    lint_runner: LintRunner,
    stdin_stream: io.TextIOBase | None,
) -> int:
    if args.input is not None:
        try:
            content = args.input.read_text(encoding="utf-8")
        except OSError as exc:
            return _print_errors([f"Failed to read input file {args.input}: {exc}"])
    else:
        stream = stdin_stream if stdin_stream is not None else sys.stdin
        content = stream.read()

    target, errors = save_fn(
        content=content,
        repo_root=args.repo,
        drive_dir=args.drive_dir,
        todo_file=args.todo_file,
        dry_run=args.dry_run,
        skip_markdownlint=args.skip_markdownlint,
        git_runner=git_runner,
        lint_runner=lint_runner,
    )
    return _report_save_result(target, errors, dry_run=args.dry_run)


def _cli_add(
    args: TodoCliArgs,
    *,
    add_fn: Callable[..., tuple[Path | None, list[str]]],
    git_runner: GitRunner,
    lint_runner: LintRunner,
) -> int:
    title = args.add or ""
    target, errors = add_fn(
        title=title,
        details=args.detail,
        repo_root=args.repo,
        drive_dir=args.drive_dir,
        todo_file=args.todo_file,
        dry_run=args.dry_run,
        skip_markdownlint=args.skip_markdownlint,
        git_runner=git_runner,
        lint_runner=lint_runner,
    )
    extra = f"Added: {todo_markdown.normalize_title(title)}"
    return _report_save_result(target, errors, dry_run=args.dry_run, extra_line=extra)


def _cli_remove(
    args: TodoCliArgs,
    *,
    remove_fn: Callable[..., tuple[Path | None, str | None, list[str]]],
    git_runner: GitRunner,
    lint_runner: LintRunner,
) -> int:
    target, removed_title, errors = remove_fn(
        match=args.remove or "",
        repo_root=args.repo,
        drive_dir=args.drive_dir,
        todo_file=args.todo_file,
        dry_run=args.dry_run,
        skip_markdownlint=args.skip_markdownlint,
        git_runner=git_runner,
        lint_runner=lint_runner,
    )
    extra = f"Removed: {removed_title}" if removed_title is not None else None
    return _report_save_result(target, errors, dry_run=args.dry_run, extra_line=extra)


def _cli_read(
    args: TodoCliArgs,
    *,
    read_fn: Callable[..., tuple[Path | None, str | None, list[str]]],
    git_runner: GitRunner,
) -> int:
    target, content, errors = read_fn(
        repo_root=args.repo,
        drive_dir=args.drive_dir,
        todo_file=args.todo_file,
        git_runner=git_runner,
    )
    if errors:
        return _print_errors(errors)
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


def run_cli(
    argv: list[str] | None = None,
    *,
    read_fn: Callable[..., tuple[Path | None, str | None, list[str]]],
    save_fn: Callable[..., tuple[Path | None, list[str]]],
    add_fn: Callable[..., tuple[Path | None, list[str]]],
    remove_fn: Callable[..., tuple[Path | None, str | None, list[str]]],
    git_runner: GitRunner,
    lint_runner: LintRunner,
    stdin_stream: io.TextIOBase | None = None,
) -> int:
    """Dispatch parsed CLI arguments to the corresponding storage operation."""
    args = parse_args(argv)
    if args.write:
        return _cli_write(
            args,
            save_fn=save_fn,
            git_runner=git_runner,
            lint_runner=lint_runner,
            stdin_stream=stdin_stream,
        )
    if args.add is not None:
        return _cli_add(
            args, add_fn=add_fn, git_runner=git_runner, lint_runner=lint_runner
        )
    if args.remove is not None:
        return _cli_remove(
            args, remove_fn=remove_fn, git_runner=git_runner, lint_runner=lint_runner
        )
    return _cli_read(args, read_fn=read_fn, git_runner=git_runner)


__all__ = ["LintRunner", "TodoCliArgs", "parse_args", "run_cli"]
