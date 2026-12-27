"""Unit and stdio integration tests for plugins/project-kit."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

import project_mcp_server


REPO_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ROOT = REPO_ROOT / "plugins" / "project-kit"


class ProjectMcpServerTests(unittest.TestCase):
    def test_protocol_handshake_ping_notifications_and_errors(self) -> None:
        init_resp = project_mcp_server.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-03-26"},
            }
        )
        assert init_resp is not None
        self.assertEqual(init_resp["id"], 1)
        self.assertEqual(init_resp["result"]["protocolVersion"], "2025-03-26")
        self.assertEqual(init_resp["result"]["serverInfo"]["name"], "project-kit")
        self.assertIn("tools", init_resp["result"]["capabilities"])

        ping_resp = project_mcp_server.handle_message(
            {"jsonrpc": "2.0", "id": 2, "method": "ping"}
        )
        assert ping_resp is not None
        self.assertEqual(ping_resp["result"], {})

        self.assertIsNone(
            project_mcp_server.handle_message(
                {"jsonrpc": "2.0", "method": "notifications/initialized"}
            )
        )

        list_resp = project_mcp_server.handle_message(
            {"jsonrpc": "2.0", "id": 3, "method": "tools/list"}
        )
        assert list_resp is not None
        names = [t["name"] for t in list_resp["result"]["tools"]]
        self.assertEqual(
            names, ["read_todo", "save_todo", "add_todo_item", "remove_todo_item"]
        )

        unknown_method = project_mcp_server.handle_message(
            {"jsonrpc": "2.0", "id": 4, "method": "resources/list"}
        )
        assert unknown_method is not None
        self.assertEqual(unknown_method["error"]["code"], -32601)

        unknown_tool = project_mcp_server.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {"name": "nonexistent", "arguments": {}},
            }
        )
        assert unknown_tool is not None
        self.assertEqual(unknown_tool["error"]["code"], -32602)

    def test_read_and_save_todo_with_custom_and_default_todo_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            docs_dir = root / "My Drive" / "Agent-Kit"
            (repo / ".agents").mkdir(parents=True)
            docs_dir.mkdir(parents=True)
            (repo / ".agents" / "project.json").write_text(
                json.dumps(
                    {
                        "docs_dir": str(docs_dir),
                        "todo_file": "agent-kit-todo.md",
                    }
                ),
                encoding="utf-8",
            )

            # Missing file returns Exists: false without error
            missing_resp = project_mcp_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 10,
                    "method": "tools/call",
                    "params": {
                        "name": "read_todo",
                        "arguments": {"repo_path": str(repo)},
                    },
                }
            )
            assert missing_resp is not None
            self.assertFalse(missing_resp["result"]["isError"])
            missing_text = missing_resp["result"]["content"][0]["text"]
            self.assertIn("Exists: false", missing_text)
            self.assertIn("agent-kit-todo.md", missing_text)
            self.assertIn("My%20Drive/Agent-Kit/agent-kit-todo.md", missing_text)

            # dry_run validates without writing
            dry_resp = project_mcp_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 11,
                    "method": "tools/call",
                    "params": {
                        "name": "save_todo",
                        "arguments": {
                            "repo_path": str(repo),
                            "content": "# Agent-Kit TODO\n\n- [ ] First task\n",
                            "dry_run": True,
                            "skip_markdownlint": True,
                        },
                    },
                }
            )
            assert dry_resp is not None
            self.assertFalse(dry_resp["result"]["isError"])
            self.assertIn("Dry run:", dry_resp["result"]["content"][0]["text"])
            self.assertFalse((docs_dir / "agent-kit-todo.md").exists())

            # Real write + lint_runner success
            save_resp = project_mcp_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 12,
                    "method": "tools/call",
                    "params": {
                        "name": "save_todo",
                        "arguments": {
                            "repo_path": str(repo),
                            "content": "# Agent-Kit TODO\n\n- [ ] First task\n",
                        },
                    },
                },
                lint_runner=lambda _path: (0, ""),
            )
            assert save_resp is not None
            self.assertFalse(save_resp["result"]["isError"])
            self.assertIn("Saved:", save_resp["result"]["content"][0]["text"])
            self.assertTrue((docs_dir / "agent-kit-todo.md").is_file())

            # Read back saved file
            read_resp = project_mcp_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 13,
                    "method": "tools/call",
                    "params": {
                        "name": "read_todo",
                        "arguments": {"repo_path": str(repo)},
                    },
                }
            )
            assert read_resp is not None
            self.assertFalse(read_resp["result"]["isError"])
            read_text = read_resp["result"]["content"][0]["text"]
            self.assertIn("Exists: true", read_text)
            self.assertIn("- [ ] First task", read_text)

            # Default todo_file falls back to todo.md when omitted
            (repo / ".agents" / "project.json").write_text(
                json.dumps({"docs_dir": str(docs_dir)}),
                encoding="utf-8",
            )
            default_save = project_mcp_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 14,
                    "method": "tools/call",
                    "params": {
                        "name": "save_todo",
                        "arguments": {
                            "repo_path": str(repo),
                            "content": "# TODO\n\n- [ ] Default\n",
                            "skip_markdownlint": True,
                        },
                    },
                }
            )
            assert default_save is not None
            self.assertFalse(default_save["result"]["isError"])
            self.assertTrue((docs_dir / "todo.md").is_file())

    def test_error_paths_unconfigured_inside_repo_invalid_filename_and_lint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            inside_docs = repo / "docs"
            outside_docs = root / "docs"
            repo.mkdir()
            inside_docs.mkdir()
            outside_docs.mkdir()

            # Unconfigured docs_dir fails instead of falling back to Documents/ATDD
            unconfigured = project_mcp_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 20,
                    "method": "tools/call",
                    "params": {
                        "name": "read_todo",
                        "arguments": {"repo_path": str(repo)},
                    },
                }
            )
            assert unconfigured is not None
            self.assertTrue(unconfigured["result"]["isError"])
            self.assertIn(".agents/project.json", unconfigured["result"]["content"][0]["text"])

            # Inside-repo path is refused
            inside = project_mcp_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 21,
                    "method": "tools/call",
                    "params": {
                        "name": "save_todo",
                        "arguments": {
                            "repo_path": str(repo),
                            "drive_dir": str(inside_docs),
                            "content": "# Bad\n",
                        },
                    },
                }
            )
            assert inside is not None
            self.assertTrue(inside["result"]["isError"])
            self.assertIn("inside repository", inside["result"]["content"][0]["text"])

            # Invalid todo_file is rejected
            for bad_name in ("../escape.md", "notes.txt"):
                bad_resp = project_mcp_server.handle_message(
                    {
                        "jsonrpc": "2.0",
                        "id": 22,
                        "method": "tools/call",
                        "params": {
                            "name": "read_todo",
                            "arguments": {
                                "repo_path": str(repo),
                                "drive_dir": str(outside_docs),
                                "todo_file": bad_name,
                            },
                        },
                    }
                )
                assert bad_resp is not None
                self.assertTrue(bad_resp["result"]["isError"], msg=bad_name)
                self.assertIn("Invalid todo_file", bad_resp["result"]["content"][0]["text"])

            # Failing lint_runner propagates error
            lint_fail = project_mcp_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 23,
                    "method": "tools/call",
                    "params": {
                        "name": "save_todo",
                        "arguments": {
                            "repo_path": str(repo),
                            "drive_dir": str(outside_docs),
                            "content": "# TODO\n\n- [ ] Item\n",
                        },
                    },
                },
                lint_runner=lambda _path: (1, "MD013 line-length"),
            )
            assert lint_fail is not None
            self.assertTrue(lint_fail["result"]["isError"])
            self.assertIn("markdownlint-cli2 failed", lint_fail["result"]["content"][0]["text"])

    def test_stdio_subprocess_isolated_plugin_and_zero_pycache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            isolated_plugin = root / "isolated-project-kit"
            shutil.copytree(
                PLUGIN_ROOT,
                isolated_plugin,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )

            repo = root / "workspace"
            docs_dir = root / "drive"
            (repo / ".agents").mkdir(parents=True)
            docs_dir.mkdir(parents=True)
            (repo / ".agents" / "project.json").write_text(
                json.dumps(
                    {
                        "docs_dir": str(docs_dir),
                        "todo_file": "agent-kit-todo.md",
                    }
                ),
                encoding="utf-8",
            )
            (docs_dir / "agent-kit-todo.md").write_text(
                "# Agent-Kit TODO\n\n- [ ] Subprocess check\n", encoding="utf-8"
            )

            requests = "\n".join(
                [
                    json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": 1,
                            "method": "initialize",
                            "params": {"protocolVersion": "2025-03-26"},
                        }
                    ),
                    json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                    json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
                    json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": 3,
                            "method": "tools/call",
                            "params": {
                                "name": "read_todo",
                                "arguments": {"repo_path": str(repo)},
                            },
                        }
                    ),
                ]
            ) + "\n"

            server_path = isolated_plugin / "scripts" / "project_mcp_server.py"
            proc = subprocess.run(
                [sys.executable, str(server_path)],
                input=requests,
                text=True,
                capture_output=True,
                check=False,
                cwd=root,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            lines = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
            self.assertEqual(len(lines), 3)
            self.assertEqual(lines[0]["id"], 1)
            self.assertEqual(lines[1]["id"], 2)
            self.assertEqual(len(lines[1]["result"]["tools"]), 4)
            self.assertEqual(lines[2]["id"], 3)
            self.assertFalse(lines[2]["result"]["isError"])
            self.assertIn("Subprocess check", lines[2]["result"]["content"][0]["text"])
            self.assertEqual(list(isolated_plugin.rglob("__pycache__")), [])

    def _call_tool(
        self, name: str, arguments: dict[str, object], *, req_id: int = 1
    ) -> tuple[bool, str]:
        resp = project_mcp_server.handle_message(
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            },
            lint_runner=lambda _path: (0, ""),
        )
        assert resp is not None
        result = resp["result"]
        return bool(result["isError"]), str(result["content"][0]["text"])

    def _setup_repo(self, root: Path) -> tuple[Path, Path]:
        repo = root / "repo"
        docs_dir = root / "docs"
        (repo / ".agents").mkdir(parents=True)
        docs_dir.mkdir(parents=True)
        (repo / ".agents" / "project.json").write_text(
            json.dumps({"docs_dir": str(docs_dir)}), encoding="utf-8"
        )
        return repo, docs_dir

    def test_add_todo_item_creates_and_appends_without_full_rewrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, docs_dir = self._setup_repo(Path(tmp))
            is_error, text = self._call_tool(
                "add_todo_item",
                {
                    "repo_path": str(repo),
                    "title": "Add atomic operations",
                    "details": ["Avoid whole-file rewrites"],
                },
            )
            self.assertFalse(is_error)
            self.assertIn("Added: Add atomic operations", text)
            saved = (docs_dir / "todo.md").read_text(encoding="utf-8")
            self.assertIn("- [ ] **Add atomic operations**", saved)
            self.assertIn("  - Avoid whole-file rewrites", saved)

    def test_add_todo_item_rejects_invalid_details_type(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, _ = self._setup_repo(Path(tmp))
            is_error, text = self._call_tool(
                "add_todo_item",
                {"repo_path": str(repo), "title": "Valid", "details": [123]},
            )
            self.assertTrue(is_error)
            self.assertIn("details", text)

    def test_add_todo_item_rejects_duplicate_title(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, docs_dir = self._setup_repo(Path(tmp))
            (docs_dir / "todo.md").write_text(
                "# TODO\n\n- [ ] **Existing task**\n", encoding="utf-8"
            )
            is_error, text = self._call_tool(
                "add_todo_item",
                {"repo_path": str(repo), "title": "existing task"},
            )
            self.assertTrue(is_error)
            self.assertIn("Duplicate TODO item", text)

    def test_remove_todo_item_removes_unique_match_and_inserts_placeholder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, docs_dir = self._setup_repo(Path(tmp))
            (docs_dir / "todo.md").write_text(
                "# TODO\n\n- [ ] **Only task**\n  - Detail\n", encoding="utf-8"
            )
            is_error, text = self._call_tool(
                "remove_todo_item",
                {"repo_path": str(repo), "match": "only"},
            )
            self.assertFalse(is_error)
            self.assertIn("Removed: Only task", text)
            saved = (docs_dir / "todo.md").read_text(encoding="utf-8")
            self.assertIn("(No open TODOs)", saved)

    def test_remove_todo_item_rejects_missing_and_ambiguous_match(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, docs_dir = self._setup_repo(Path(tmp))
            (docs_dir / "todo.md").write_text(
                "# TODO\n\n- [ ] **Fix alpha**\n- [ ] **Fix beta**\n", encoding="utf-8"
            )
            missing_err, missing_text = self._call_tool(
                "remove_todo_item",
                {"repo_path": str(repo), "match": "gamma"},
            )
            self.assertTrue(missing_err)
            self.assertIn("No TODO item matched", missing_text)

            ambig_err, ambig_text = self._call_tool(
                "remove_todo_item",
                {"repo_path": str(repo), "match": "fix"},
            )
            self.assertTrue(ambig_err)
            self.assertIn("Ambiguous match", ambig_text)

    def test_executable_script_hygiene(self) -> None:
        scripts = [
            PLUGIN_ROOT / "scripts" / "project_mcp_server.py",
            PLUGIN_ROOT / "skills" / "todo" / "scripts" / "todo_store.py",
        ]
        for script in scripts:
            first_line = script.read_text(encoding="utf-8").splitlines()[0]
            self.assertEqual(first_line, "#!/usr/bin/env python3", msg=str(script))
            mode = stat.S_IMODE(os.stat(script).st_mode)
            self.assertEqual(mode & 0o111, 0o111, msg=f"{script} missing exec bits")


if __name__ == "__main__":
    unittest.main()
