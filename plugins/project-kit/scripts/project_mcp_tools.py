"""Tool schemas and request handlers for the project-kit MCP server."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, cast

from agent_kit_common import GitRunner, to_file_uri
from todo_cli import LintRunner
import todo_markdown
import todo_store


def _base_location_properties() -> dict[str, Any]:
    return {
        "repo_path": {"type": "string", "description": "Absolute path to the active repository root."},
        "drive_dir": {"type": "string", "description": "Optional explicit external docs folder override."},
        "todo_file": {"type": "string", "description": "Optional TODO .md filename overriding todo_file."},
    }


def _write_tool_schema(extra_properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    properties = {
        **_base_location_properties(),
        **extra_properties,
        "dry_run": {"type": "boolean", "default": False, "description": "Validate without writing."},
        "skip_markdownlint": {"type": "boolean", "default": False, "description": "Skip markdownlint-cli2."},
    }
    return {
        "type": "object",
        "properties": properties,
        "required": ["repo_path", *required],
        "additionalProperties": False,
    }


TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "read_todo",
        "description": "Read the external project TODO checklist configured in .agents/project.json.",
        "inputSchema": {
            "type": "object",
            "properties": _base_location_properties(),
            "required": ["repo_path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "save_todo",
        "description": "Write the external project TODO checklist and run markdownlint-cli2.",
        "inputSchema": _write_tool_schema(
            {"content": {"type": "string", "description": "Full updated markdown content."}},
            ["content"],
        ),
    },
    {
        "name": "add_todo_item",
        "description": "Atomically append one formatted TODO item and run markdownlint-cli2.",
        "inputSchema": _write_tool_schema(
            {
                "title": {"type": "string", "description": "Concise one-line TODO item title."},
                "details": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional indented sub-bullet detail lines.",
                },
            },
            ["title"],
        ),
    },
    {
        "name": "remove_todo_item",
        "description": "Atomically remove the single matching TODO item and run markdownlint-cli2.",
        "inputSchema": _write_tool_schema(
            {"match": {"type": "string", "description": "Case-insensitive substring matching one item."}},
            ["match"],
        ),
    },
]

VALID_TOOL_NAMES = {tool["name"] for tool in TOOL_DEFINITIONS}

ToolHandler = Callable[[Path, Mapping[str, Any], GitRunner, LintRunner], dict[str, Any]]


def _tool_result(text: str, *, is_error: bool = False) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": text}],
        "isError": is_error,
    }


def _validate_repo_path(arguments: Mapping[str, Any]) -> tuple[Path | None, str | None]:
    raw_repo = arguments.get("repo_path")
    if not isinstance(raw_repo, str) or not raw_repo.strip():
        return None, "Missing required string argument 'repo_path'."
    repo_root = Path(raw_repo).expanduser()
    if not repo_root.is_dir():
        return None, f"Repository directory not found: {repo_root}"
    return repo_root, None


def _optional_nonempty_str(
    arguments: Mapping[str, Any], key: str
) -> tuple[str | None, str | None]:
    raw = arguments.get(key)
    if raw is None:
        return None, None
    if not isinstance(raw, str) or not raw.strip():
        return None, f"Argument '{key}' must be a non-empty string."
    return raw, None


def _parse_write_options(
    arguments: Mapping[str, Any],
) -> tuple[Path | None, str | None, bool, bool, str | None]:
    raw_drive_dir, err = _optional_nonempty_str(arguments, "drive_dir")
    if err is not None:
        return None, None, False, False, err

    todo_file, err = _optional_nonempty_str(arguments, "todo_file")
    if err is not None:
        return None, None, False, False, err

    dry_run = arguments.get("dry_run", False)
    skip_markdownlint = arguments.get("skip_markdownlint", False)
    for flag_name, flag_val in (
        ("dry_run", dry_run),
        ("skip_markdownlint", skip_markdownlint),
    ):
        if not isinstance(flag_val, bool):
            return None, None, False, False, f"Argument '{flag_name}' must be a boolean."

    drive_dir = Path(raw_drive_dir) if raw_drive_dir is not None else None
    return drive_dir, todo_file, dry_run, skip_markdownlint, None


def _parse_details(arguments: Mapping[str, Any]) -> tuple[list[str], str | None]:
    raw = arguments.get("details")
    if raw is None:
        return [], None
    if not isinstance(raw, list):
        return [], "Argument 'details' must be an array of strings."
    raw_items = cast(list[object], raw)
    details = [item for item in raw_items if isinstance(item, str)]
    if len(details) != len(raw_items):
        return [], "Argument 'details' must be an array of strings."
    return details, None


def _finalize_write_result(
    target: Path | None,
    errors: list[str],
    *,
    dry_run: bool,
    extra_line: str | None = None,
) -> dict[str, Any]:
    if errors:
        return _tool_result("\n".join(f"ERROR: {item}" for item in errors), is_error=True)
    assert target is not None
    prefix = "Dry run" if dry_run else "Saved"
    text = f"{prefix}: {target}\nURI: {to_file_uri(target)}"
    if extra_line:
        text = f"{text}\n{extra_line}"
    return _tool_result(text, is_error=False)


def _run_read_todo(
    repo_root: Path,
    arguments: Mapping[str, Any],
    git_runner: GitRunner,
    _lint_runner: LintRunner,
) -> dict[str, Any]:
    raw_drive_dir, err = _optional_nonempty_str(arguments, "drive_dir")
    if err is not None:
        return _tool_result(err, is_error=True)

    todo_file, err = _optional_nonempty_str(arguments, "todo_file")
    if err is not None:
        return _tool_result(err, is_error=True)

    drive_dir = Path(raw_drive_dir) if raw_drive_dir is not None else None
    target, content, errors = todo_store.read_todo(
        repo_root=repo_root,
        drive_dir=drive_dir,
        todo_file=todo_file,
        git_runner=git_runner,
    )
    if errors:
        return _tool_result("\n".join(f"ERROR: {item}" for item in errors), is_error=True)

    assert target is not None
    if content is None:
        return _tool_result(
            f"File: {target}\nURI: {to_file_uri(target)}\nExists: false\n\n"
            + "(TODO file does not exist yet; call save_todo to create it.)",
            is_error=False,
        )

    return _tool_result(
        f"File: {target}\nURI: {to_file_uri(target)}\nExists: true\n\n"
        + f"{content.rstrip()}",
        is_error=False,
    )


def _run_save_todo(
    repo_root: Path,
    arguments: Mapping[str, Any],
    git_runner: GitRunner,
    lint_runner: LintRunner,
) -> dict[str, Any]:
    content = arguments.get("content")
    if not isinstance(content, str):
        return _tool_result("Missing required string argument 'content'.", is_error=True)

    drive_dir, todo_file, dry_run, skip_markdownlint, err = _parse_write_options(arguments)
    if err is not None:
        return _tool_result(err, is_error=True)

    target, errors = todo_store.save_todo(
        content=content,
        repo_root=repo_root,
        drive_dir=drive_dir,
        todo_file=todo_file,
        dry_run=dry_run,
        skip_markdownlint=skip_markdownlint,
        git_runner=git_runner,
        lint_runner=lint_runner,
    )
    return _finalize_write_result(target, errors, dry_run=dry_run)


def _run_add_todo_item(
    repo_root: Path,
    arguments: Mapping[str, Any],
    git_runner: GitRunner,
    lint_runner: LintRunner,
) -> dict[str, Any]:
    title = arguments.get("title")
    if not isinstance(title, str) or not title.strip():
        return _tool_result("Missing required string argument 'title'.", is_error=True)

    details, detail_err = _parse_details(arguments)
    if detail_err is not None:
        return _tool_result(detail_err, is_error=True)

    drive_dir, todo_file, dry_run, skip_markdownlint, err = _parse_write_options(arguments)
    if err is not None:
        return _tool_result(err, is_error=True)

    target, errors = todo_store.add_todo_item(
        title=title,
        details=details,
        repo_root=repo_root,
        drive_dir=drive_dir,
        todo_file=todo_file,
        dry_run=dry_run,
        skip_markdownlint=skip_markdownlint,
        git_runner=git_runner,
        lint_runner=lint_runner,
    )
    extra = f"Added: {todo_markdown.normalize_title(title)}"
    return _finalize_write_result(target, errors, dry_run=dry_run, extra_line=extra)


def _run_remove_todo_item(
    repo_root: Path,
    arguments: Mapping[str, Any],
    git_runner: GitRunner,
    lint_runner: LintRunner,
) -> dict[str, Any]:
    match = arguments.get("match")
    if not isinstance(match, str) or not match.strip():
        return _tool_result("Missing required string argument 'match'.", is_error=True)

    drive_dir, todo_file, dry_run, skip_markdownlint, err = _parse_write_options(arguments)
    if err is not None:
        return _tool_result(err, is_error=True)

    target, removed_title, errors = todo_store.remove_todo_item(
        match=match,
        repo_root=repo_root,
        drive_dir=drive_dir,
        todo_file=todo_file,
        dry_run=dry_run,
        skip_markdownlint=skip_markdownlint,
        git_runner=git_runner,
        lint_runner=lint_runner,
    )
    extra = f"Removed: {removed_title}" if removed_title is not None else None
    return _finalize_write_result(target, errors, dry_run=dry_run, extra_line=extra)


_TOOL_HANDLERS: dict[str, ToolHandler] = {
    "read_todo": _run_read_todo,
    "save_todo": _run_save_todo,
    "add_todo_item": _run_add_todo_item,
    "remove_todo_item": _run_remove_todo_item,
}


def call_tool(
    name: str,
    arguments: Mapping[str, Any],
    *,
    git_runner: GitRunner,
    lint_runner: LintRunner,
) -> dict[str, Any]:
    """Validate repo_path and dispatch a project-kit tool call."""
    repo_root, repo_err = _validate_repo_path(arguments)
    if repo_err is not None or repo_root is None:
        return _tool_result(repo_err or "Invalid 'repo_path'.", is_error=True)

    handler = _TOOL_HANDLERS.get(name)
    if handler is None:
        return _tool_result(f"Unknown tool: {name}", is_error=True)

    try:
        return handler(repo_root, arguments, git_runner, lint_runner)
    except ValueError as exc:
        return _tool_result(f"ERROR: {exc}", is_error=True)


__all__ = ["TOOL_DEFINITIONS", "VALID_TOOL_NAMES", "call_tool"]
