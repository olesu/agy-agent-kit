#!/usr/bin/env python3
"""Local stdio MCP server exposing atdd-kit tools without terminal sandbox limits."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
import sys
from typing import Any, TextIO

sys.dont_write_bytecode = True

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
for _rel_path in (
    PLUGIN_ROOT / "lib",
    PLUGIN_ROOT / "skills" / "implement-spec" / "scripts",
    PLUGIN_ROOT / "skills" / "three-amigos" / "scripts",
    PLUGIN_ROOT / "skills" / "whats-next" / "scripts",
):
    if _rel_path.is_dir() and str(_rel_path) not in sys.path:
        sys.path.insert(0, str(_rel_path))

from agent_kit_common import (  # noqa: E402
    DRIVE_ATDD_GLOB,
    GitRunner,
    load_repo_config,
    run_git,
    run_markdownlint,
    to_file_uri,
)
import check_layer_diff  # noqa: E402
import collect_atdd_status  # noqa: E402
import save_workshop_doc  # noqa: E402
import snapshot_context  # noqa: E402


SERVER_INFO = {"name": "atdd-kit", "version": "0.1.0"}
DEFAULT_PROTOCOL_VERSION = "2025-03-26"

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "snapshot_context",
        "description": (
            "Snapshot existing acceptance specs, DSL surface, driver protocols, "
            "hexagonal source layout, and external Three Amigos workshops."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "repo_path": {
                    "type": "string",
                    "description": "Absolute path to the active repository root.",
                },
                "profile": {
                    "type": "string",
                    "enum": list(snapshot_context.VALID_PROFILES),
                    "description": (
                        "Optional snapshot profile overriding .agents/project.json "
                        "snapshot_profile."
                    ),
                },
                "include_drive": {
                    "type": "boolean",
                    "default": True,
                    "description": "Include existing Drive workshop summaries.",
                },
                "drive_dir": {
                    "type": "string",
                    "description": "Optional explicit external ATDD docs folder override.",
                },
                "include_completed": {
                    "type": "boolean",
                    "default": False,
                    "description": (
                        "Include full bodies of completed workshops and "
                        "*-done/archive files instead of 1-line summaries."
                    ),
                },
            },
            "required": ["repo_path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "save_workshop_doc",
        "description": (
            "Validate Three Amigos workshop markdown and write it to the "
            "external ATDD docs folder (never inside the repository)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "repo_path": {
                    "type": "string",
                    "description": "Absolute path to the active repository root.",
                },
                "slug": {
                    "type": "string",
                    "description": (
                        "Kebab-case feature slug (e.g. 'refresh-credit' -> "
                        "three-amigos-refresh-credit.md)."
                    ),
                },
                "content": {
                    "type": "string",
                    "description": "Full finalized workshop markdown content.",
                },
                "drive_dir": {
                    "type": "string",
                    "description": "Optional explicit external ATDD docs folder override.",
                },
                "required_layers": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Optional architectural layer strings overriding "
                        ".agents/project.json required_layers."
                    ),
                },
                "overwrite": {
                    "type": "boolean",
                    "default": False,
                    "description": "Allow overwriting an existing workshop file.",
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
            "required": ["repo_path", "slug", "content"],
            "additionalProperties": False,
        },
    },
    {
        "name": "collect_atdd_status",
        "description": (
            "Collect external ATDD markdown documents (TODO checklist, "
            "three-amigos-*.md) and git working tree/stash state."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "repo_path": {
                    "type": "string",
                    "description": "Absolute path to the active repository root.",
                },
                "drive_only": {
                    "type": "boolean",
                    "default": False,
                    "description": "Only read external ATDD markdown docs.",
                },
                "git_only": {
                    "type": "boolean",
                    "default": False,
                    "description": "Only inspect git status and stashes.",
                },
                "drive_dir": {
                    "type": "string",
                    "description": "Optional explicit external ATDD docs folder override.",
                },
                "include_completed": {
                    "type": "boolean",
                    "default": False,
                    "description": (
                        "Include full bodies of completed workshops and "
                        "*-done/archive files instead of 1-line summaries."
                    ),
                },
            },
            "required": ["repo_path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "check_layer_diff",
        "description": (
            "Validate git diff file paths against the declared ATDD work-item "
            "mode (vertical, adapter, tidy) and protected paths."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "repo_path": {
                    "type": "string",
                    "description": "Absolute path to the active repository root.",
                },
                "mode": {
                    "type": "string",
                    "enum": list(check_layer_diff.VALID_MODES),
                    "description": "Declared work-item mode (vertical, adapter, or tidy).",
                },
                "base": {
                    "type": "string",
                    "description": "Optional git base ref/commit for diff comparison.",
                },
                "staged_only": {
                    "type": "boolean",
                    "default": False,
                    "description": "Check staged index changes only.",
                },
                "allow_protected": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Optional explicit user-approved protected paths or globs."
                    ),
                },
                "files": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Optional explicit repo-relative file paths to evaluate "
                        "instead of running git."
                    ),
                },
            },
            "required": ["repo_path", "mode"],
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


def _optional_drive_dir(arguments: Mapping[str, Any]) -> tuple[Path | None, str | None]:
    raw = arguments.get("drive_dir")
    if raw is None:
        return None, None
    if not isinstance(raw, str) or not raw.strip():
        return None, "Argument 'drive_dir' must be a non-empty string."
    return Path(raw), None


def _run_snapshot_context(
    repo_root: Path,
    arguments: Mapping[str, Any],
    *,
    drive_glob: str,
    git_runner: GitRunner,
) -> dict[str, Any]:
    profile = arguments.get("profile")
    if profile is not None and not isinstance(profile, str):
        return _tool_result("Argument 'profile' must be a string.", is_error=True)

    include_drive = arguments.get("include_drive", True)
    if not isinstance(include_drive, bool):
        return _tool_result("Argument 'include_drive' must be a boolean.", is_error=True)

    drive_dir, err = _optional_drive_dir(arguments)
    if err is not None:
        return _tool_result(err, is_error=True)

    snapshot, errors = snapshot_context.build_snapshot(
        repo_root,
        profile=profile,
        include_drive=include_drive,
        drive_glob=drive_glob,
        drive_dir=drive_dir,
        git_runner=git_runner,
    )
    if errors:
        error_block = "\n".join(f"ERROR: {item}" for item in errors)
        combined = f"{snapshot}\n\n{error_block}" if snapshot else error_block
        return _tool_result(combined, is_error=True)
    return _tool_result(snapshot, is_error=False)


def _run_save_workshop_doc(
    repo_root: Path,
    arguments: Mapping[str, Any],
    *,
    drive_glob: str,
    git_runner: GitRunner,
    lint_runner: Any,
) -> dict[str, Any]:
    slug = arguments.get("slug")
    if not isinstance(slug, str) or not slug.strip():
        return _tool_result("Missing required string argument 'slug'.", is_error=True)

    content = arguments.get("content")
    if not isinstance(content, str):
        return _tool_result("Missing required string argument 'content'.", is_error=True)

    drive_dir, err = _optional_drive_dir(arguments)
    if err is not None:
        return _tool_result(err, is_error=True)

    raw_layers = arguments.get("required_layers")
    required_layers: list[str] | None = None
    if raw_layers is not None:
        if not isinstance(raw_layers, list) or not all(
            isinstance(item, str) for item in raw_layers
        ):
            return _tool_result(
                "Argument 'required_layers' must be an array of strings.",
                is_error=True,
            )
        required_layers = raw_layers

    overwrite = arguments.get("overwrite", False)
    dry_run = arguments.get("dry_run", False)
    skip_markdownlint = arguments.get("skip_markdownlint", False)
    for flag_name, flag_val in (
        ("overwrite", overwrite),
        ("dry_run", dry_run),
        ("skip_markdownlint", skip_markdownlint),
    ):
        if not isinstance(flag_val, bool):
            return _tool_result(
                f"Argument '{flag_name}' must be a boolean.", is_error=True
            )

    target, errors = save_workshop_doc.save_workshop_doc(
        slug=slug,
        content=content,
        repo_root=repo_root,
        drive_glob=drive_glob,
        drive_dir=drive_dir,
        required_layers=required_layers,
        overwrite=overwrite,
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


def _run_collect_atdd_status(
    repo_root: Path,
    arguments: Mapping[str, Any],
    *,
    drive_glob: str,
    git_runner: GitRunner,
) -> dict[str, Any]:
    drive_only = arguments.get("drive_only", False)
    git_only = arguments.get("git_only", False)
    if not isinstance(drive_only, bool) or not isinstance(git_only, bool):
        return _tool_result(
            "Arguments 'drive_only' and 'git_only' must be booleans.",
            is_error=True,
        )
    if drive_only and git_only:
        return _tool_result(
            "Arguments 'drive_only' and 'git_only' are mutually exclusive.",
            is_error=True,
        )

    include_completed = arguments.get("include_completed", False)
    if not isinstance(include_completed, bool):
        return _tool_result(
            "Argument 'include_completed' must be a boolean.", is_error=True
        )

    drive_dir, err = _optional_drive_dir(arguments)
    if err is not None:
        return _tool_result(err, is_error=True)

    all_lines: list[str] = []
    all_errors: list[str] = []
    config: dict[str, Any] = {}

    if not git_only:
        config = load_repo_config(repo_root)
        drive_lines, drive_errors = collect_atdd_status.collect_drive_docs(
            drive_glob=drive_glob,
            drive_dir=drive_dir,
            repo_root=repo_root,
            repo_config=config,
            git_runner=git_runner,
            include_completed=include_completed,
        )
        all_lines.extend(drive_lines)
        all_errors.extend(drive_errors)

    if not drive_only:
        git_lines, git_errors = collect_atdd_status.collect_git_state(
            repo_root, git_runner=git_runner
        )
        all_lines.extend(git_lines)
        all_errors.extend(git_errors)

    if not drive_only and not git_only:
        all_lines.extend(
            collect_atdd_status.collect_spec_index(repo_root, repo_config=config)
        )

    body = "\n".join(all_lines)
    if all_errors:
        error_block = "\n".join(f"ERROR: {item}" for item in all_errors)
        combined = f"{body}\n\n{error_block}" if body else error_block
        return _tool_result(combined, is_error=True)
    return _tool_result(body, is_error=False)


def _optional_string_list(
    arguments: Mapping[str, Any], key: str
) -> tuple[list[str] | None, str | None]:
    raw = arguments.get(key)
    if raw is None:
        return None, None
    if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
        return None, f"Argument '{key}' must be an array of strings."
    return list(raw), None


def _run_check_layer_diff(
    repo_root: Path,
    arguments: Mapping[str, Any],
    *,
    git_runner: GitRunner,
) -> dict[str, Any]:
    mode = arguments.get("mode")
    if not isinstance(mode, str) or not mode.strip():
        return _tool_result("Missing required string argument 'mode'.", is_error=True)

    base = arguments.get("base")
    if base is not None and (not isinstance(base, str) or not base.strip()):
        return _tool_result(
            "Argument 'base' must be a non-empty string.", is_error=True
        )

    staged_only = arguments.get("staged_only", False)
    if not isinstance(staged_only, bool):
        return _tool_result(
            "Argument 'staged_only' must be a boolean.", is_error=True
        )

    allow_protected, err = _optional_string_list(arguments, "allow_protected")
    if err is not None:
        return _tool_result(err, is_error=True)

    files, err = _optional_string_list(arguments, "files")
    if err is not None:
        return _tool_result(err, is_error=True)

    report, passed, errors = check_layer_diff.run_layer_diff_gate(
        repo_root,
        mode=mode,
        base=base.strip() if isinstance(base, str) else None,
        staged_only=staged_only,
        files=files,
        allow_protected=allow_protected,
        git_runner=git_runner,
    )
    if errors:
        error_block = "\n".join(f"ERROR: {item}" for item in errors)
        combined = f"{report}\n\n{error_block}" if report else error_block
        return _tool_result(combined, is_error=True)
    return _tool_result(report, is_error=not passed)


def _call_tool(
    name: str,
    arguments: Mapping[str, Any],
    *,
    drive_glob: str,
    git_runner: GitRunner,
    lint_runner: Any,
) -> dict[str, Any]:
    repo_root, repo_err = _validate_repo_path(arguments)
    if repo_err is not None or repo_root is None:
        return _tool_result(repo_err or "Invalid 'repo_path'.", is_error=True)

    try:
        if name == "snapshot_context":
            return _run_snapshot_context(
                repo_root,
                arguments,
                drive_glob=drive_glob,
                git_runner=git_runner,
            )
        if name == "save_workshop_doc":
            return _run_save_workshop_doc(
                repo_root,
                arguments,
                drive_glob=drive_glob,
                git_runner=git_runner,
                lint_runner=lint_runner,
            )
        if name == "collect_atdd_status":
            return _run_collect_atdd_status(
                repo_root,
                arguments,
                drive_glob=drive_glob,
                git_runner=git_runner,
            )
        if name == "check_layer_diff":
            return _run_check_layer_diff(
                repo_root,
                arguments,
                git_runner=git_runner,
            )
    except ValueError as exc:
        return _tool_result(f"ERROR: {exc}", is_error=True)

    return _tool_result(f"Unknown tool: {name}", is_error=True)


def handle_message(
    msg: Any,
    *,
    drive_glob: str = DRIVE_ATDD_GLOB,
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
            drive_glob=drive_glob,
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
    drive_glob: str = DRIVE_ATDD_GLOB,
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
                drive_glob=drive_glob,
                git_runner=git_runner,
                lint_runner=lint_runner,
            )
        except Exception as exc:  # pragma: no cover - defensive stdio guard
            print(f"atdd-kit MCP internal error: {exc}", file=stderr)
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
