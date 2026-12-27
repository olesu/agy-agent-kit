#!/usr/bin/env python3
"""Local stdio MCP server exposing project-kit tools without terminal sandbox limits."""

from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import Any, TextIO, cast

sys.dont_write_bytecode = True

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
for _rel_path in (
    PLUGIN_ROOT / "lib",
    PLUGIN_ROOT / "scripts",
    PLUGIN_ROOT / "skills" / "todo" / "scripts",
):
    if _rel_path.is_dir() and str(_rel_path) not in sys.path:
        sys.path.insert(0, str(_rel_path))

from agent_kit_common import GitRunner, run_git, run_markdownlint
from project_mcp_tools import TOOL_DEFINITIONS, VALID_TOOL_NAMES, call_tool
from todo_cli import LintRunner


SERVER_INFO = {"name": "project-kit", "version": "0.1.0"}
DEFAULT_PROTOCOL_VERSION = "2025-03-26"


def _jsonrpc_result(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_error(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": code, "message": message},
    }


def _as_dict(value: object) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    raw_items = cast(dict[object, object], value)
    return {str(key): item for key, item in raw_items.items()}


def handle_message(
    msg: object,
    *,
    git_runner: GitRunner = run_git,
    lint_runner: LintRunner = run_markdownlint,
) -> dict[str, Any] | None:
    """Dispatch a single decoded JSON-RPC 2.0 request or notification."""
    request = _as_dict(msg)
    if request is None:
        return _jsonrpc_error(None, -32600, "Invalid Request")

    if "id" not in request:
        return None

    req_id = request["id"]
    method = request.get("method")
    if not isinstance(method, str):
        return _jsonrpc_error(req_id, -32600, "Invalid Request")

    raw_params = request.get("params")
    params = {} if raw_params is None else _as_dict(raw_params)
    if params is None:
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

        raw_arguments = params.get("arguments")
        arguments = {} if raw_arguments is None else _as_dict(raw_arguments)
        if arguments is None:
            return _jsonrpc_error(
                req_id, -32602, "Tool 'arguments' must be an object."
            )

        result = call_tool(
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
    lint_runner: LintRunner = run_markdownlint,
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
