#!/usr/bin/env python3
"""Local stdio MCP server exposing project-kit tools without terminal sandbox limits."""

from __future__ import annotations

from collections.abc import Mapping
import json
from pathlib import Path
import sys
from typing import Any, TextIO

sys.dont_write_bytecode = True

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
for _rel_path in (
    PLUGIN_ROOT / "lib",
    PLUGIN_ROOT / "skills" / "todo" / "scripts",
):
    if _rel_path.is_dir() and str(_rel_path) not in sys.path:
        sys.path.insert(0, str(_rel_path))

from agent_kit_common import (  # noqa: E402
    GitRunner,
    run_git,
    run_markdownlint,
    to_file_uri,
)
import todo_store  # noqa: E402


SERVER_INFO = {"name": "project-kit", "version": "0.1.0"}
DEFAULT_PROTOCOL_VERSION = "2025-03-26"

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "read_todo",
        "description": (
            "Read the external project TODO checklist configured in "
            ".agents/project.json (docs_dir and optional todo_file)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "repo_path": {
                    "type": "string",
                    "description": "Absolute path to the active repository root.",
                },
                "drive_dir": {
                    "type": "string",
                    "description": "Optional explicit external docs folder override.",
                },
                "todo_file": {
                    "type": "string",
                    "description": "Optional TODO .md filename overriding todo_file.",
                },
            },
            "required": ["repo_path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "save_todo",
        "description": (
            "Write the external project TODO checklist configured in "
            ".agents/project.json and run markdownlint-cli2."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "repo_path": {
                    "type": "string",
                    "description": "Absolute path to the active repository root.",
                },
                "content": {
                    "type": "string",
                    "description": "Full updated markdown content for the TODO checklist.",
                },
                "drive_dir": {
                    "type": "string",
                    "description": "Optional explicit external docs folder override.",
                },
                "todo_file": {
                    "type": "string",
                    "description": "Optional TODO .md filename overriding todo_file.",
                },
                "dry_run": {
                    "type": "boolean",
                    "default": False,
                    "description": "Validate and return target path + URI without writing.",
                },
                "skip_markdownlint": {
                    "type": "boolean",
                    "default": False,
                    "description": "Skip running markdownlint-cli2 after writing.",
                },
            },
            "required": ["repo_path", "content"],
            "additionalProperties": False,
        },
    },
]

VALID_TOOL_NAMES = {tool["name"] for tool in TOOL_DEFINITIONS}


def _jsonrpc_result(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_error(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": code, "message": message},
    }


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


def _run_read_todo(
    repo_root: Path,
    arguments: Mapping[str, Any],
    *,
    git_runner: GitRunner,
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
            "(TODO file does not exist yet; call save_todo to create it.)",
            is_error=False,
        )

    return _tool_result(
        f"File: {target}\nURI: {to_file_uri(target)}\nExists: true\n\n"
        f"{content.rstrip()}",
        is_error=False,
    )


def _run_save_todo(
    repo_root: Path,
    arguments: Mapping[str, Any],
    *,
    git_runner: GitRunner,
    lint_runner: Any,
) -> dict[str, Any]:
    content = arguments.get("content")
    if not isinstance(content, str):
        return _tool_result("Missing required string argument 'content'.", is_error=True)

    raw_drive_dir, err = _optional_nonempty_str(arguments, "drive_dir")
    if err is not None:
        return _tool_result(err, is_error=True)

    todo_file, err = _optional_nonempty_str(arguments, "todo_file")
    if err is not None:
        return _tool_result(err, is_error=True)

    dry_run = arguments.get("dry_run", False)
    skip_markdownlint = arguments.get("skip_markdownlint", False)
    for flag_name, flag_val in (
        ("dry_run", dry_run),
        ("skip_markdownlint", skip_markdownlint),
    ):
        if not isinstance(flag_val, bool):
            return _tool_result(
                f"Argument '{flag_name}' must be a boolean.", is_error=True
            )

    drive_dir = Path(raw_drive_dir) if raw_drive_dir is not None else None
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
    if errors:
        return _tool_result("\n".join(f"ERROR: {item}" for item in errors), is_error=True)

    assert target is not None
    prefix = "Dry run" if dry_run else "Saved"
    return _tool_result(
        f"{prefix}: {target}\nURI: {to_file_uri(target)}", is_error=False
    )


def _call_tool(
    name: str,
    arguments: Mapping[str, Any],
    *,
    git_runner: GitRunner,
    lint_runner: Any,
) -> dict[str, Any]:
    repo_root, repo_err = _validate_repo_path(arguments)
    if repo_err is not None or repo_root is None:
        return _tool_result(repo_err or "Invalid 'repo_path'.", is_error=True)

    try:
        if name == "read_todo":
            return _run_read_todo(repo_root, arguments, git_runner=git_runner)
        if name == "save_todo":
            return _run_save_todo(
                repo_root,
                arguments,
                git_runner=git_runner,
                lint_runner=lint_runner,
            )
    except ValueError as exc:
        return _tool_result(f"ERROR: {exc}", is_error=True)

    return _tool_result(f"Unknown tool: {name}", is_error=True)


def handle_message(
    msg: Any,
    *,
    git_runner: GitRunner = run_git,
    lint_runner: Any = run_markdownlint,
) -> dict[str, Any] | None:
    """Dispatch a single decoded JSON-RPC 2.0 request or notification."""
    if not isinstance(msg, dict):
        return _jsonrpc_error(None, -32600, "Invalid Request")

    if "id" not in msg:
        return None

    req_id = msg["id"]
    method = msg.get("method")
    if not isinstance(method, str):
        return _jsonrpc_error(req_id, -32600, "Invalid Request")

    params = msg.get("params")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        return _jsonrpc_error(req_id, -32602, "Invalid params")

    if method == "initialize":
        pv = params.get("protocolVersion")
        protocol_version = (
            pv if isinstance(pv, str) and pv else DEFAULT_PROTOCOL_VERSION
        )
        return _jsonrpc_result(
            req_id,
            {
                "protocolVersion": protocol_version,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            },
        )

    if method == "ping":
        return _jsonrpc_result(req_id, {})

    if method == "tools/list":
        return _jsonrpc_result(req_id, {"tools": TOOL_DEFINITIONS})

    if method == "tools/call":
        tool_name = params.get("name")
        if not isinstance(tool_name, str) or tool_name not in VALID_TOOL_NAMES:
            return _jsonrpc_error(req_id, -32602, f"Unknown tool: {tool_name}")

        arguments = params.get("arguments")
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            return _jsonrpc_error(
                req_id, -32602, "Tool 'arguments' must be an object."
            )

        result = _call_tool(
            tool_name,
            arguments,
            git_runner=git_runner,
            lint_runner=lint_runner,
        )
        return _jsonrpc_result(req_id, result)

    return _jsonrpc_error(req_id, -32601, f"Method not found: {method}")


def serve(
    stdin: TextIO = sys.stdin,
    stdout: TextIO = sys.stdout,
    stderr: TextIO = sys.stderr,
    *,
    git_runner: GitRunner = run_git,
    lint_runner: Any = run_markdownlint,
) -> int:
    """Run the newline-delimited JSON-RPC 2.0 MCP server loop over stdio."""
    for raw_line in stdin:
        line = raw_line.strip()
        if not line:
            continue

        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            err_resp = _jsonrpc_error(None, -32700, f"Parse error: {exc}")
            stdout.write(json.dumps(err_resp) + "\n")
            stdout.flush()
            continue

        try:
            response = handle_message(
                msg,
                git_runner=git_runner,
                lint_runner=lint_runner,
            )
        except Exception as exc:  # pragma: no cover - defensive stdio guard
            print(f"project-kit MCP internal error: {exc}", file=stderr)
            if isinstance(msg, dict) and "id" in msg:
                response = _jsonrpc_error(msg["id"], -32603, f"Internal error: {exc}")
            else:
                response = None

        if response is not None:
            stdout.write(json.dumps(response) + "\n")
            stdout.flush()

    return 0


if __name__ == "__main__":
    raise SystemExit(serve())
