"""Unit and stdio integration tests for plugins/atdd-kit/scripts/atdd_mcp_server.py."""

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


REPO_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ROOT = REPO_ROOT / "plugins" / "atdd-kit"
MCP_SCRIPTS_DIR = PLUGIN_ROOT / "scripts"
sys.path.insert(0, str(MCP_SCRIPTS_DIR))

import atdd_mcp_server  # noqa: E402


SAMPLE_WORKSHOP = """# Three Amigos Workshop Conclusions: Refresh Credit

## 1. Slice Sequence

1. `[Vertical]` Reload dashboard credit balance from the core service.

## 2. Existing Specs & Coverage Baseline

- `Tests/Specs/CreditSpecs.swift`

## 3. Finalized Business Rules & Decisions

- Refresh reloads balance from the core service.

## 4. Specification Checklist & Concrete Examples

| # | Scenario | Given | When | Then | Target Spec File |
|---|---|---|---|---|---|
| 1 | Refresh credit | `authenticated` | `opensDashboard` | `shows credit` | `CreditSpecs.swift` |

## 5. Architectural Placement Summary

- `Domain/`: `CreditService`
"""


class AtddMcpServerTests(unittest.TestCase):
    def test_protocol_handshake_ping_notifications_and_errors(self) -> None:
        init_resp = atdd_mcp_server.handle_message(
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
        self.assertEqual(init_resp["result"]["serverInfo"]["name"], "atdd-kit")
        self.assertIn("tools", init_resp["result"]["capabilities"])

        ping_resp = atdd_mcp_server.handle_message(
            {"jsonrpc": "2.0", "id": 2, "method": "ping"}
        )
        assert ping_resp is not None
        self.assertEqual(ping_resp["result"], {})

        # Notifications without id must not emit a response
        self.assertIsNone(
            atdd_mcp_server.handle_message(
                {"jsonrpc": "2.0", "method": "notifications/initialized"}
            )
        )

        list_resp = atdd_mcp_server.handle_message(
            {"jsonrpc": "2.0", "id": 3, "method": "tools/list"}
        )
        assert list_resp is not None
        names = [t["name"] for t in list_resp["result"]["tools"]]
        self.assertEqual(
            names,
            [
                "snapshot_context",
                "save_workshop_doc",
                "collect_atdd_status",
                "check_layer_diff",
            ],
        )
        tools_by_name = {t["name"]: t for t in list_resp["result"]["tools"]}
        self.assertNotIn(
            "include_completed",
            tools_by_name["snapshot_context"]["inputSchema"]["properties"],
        )
        self.assertIn(
            "include_completed",
            tools_by_name["collect_atdd_status"]["inputSchema"]["properties"],
        )
        expected_modes = list(atdd_mcp_server.check_layer_diff.VALID_MODES)
        expected_modes_csv = ", ".join(expected_modes)
        gate_tool = tools_by_name["check_layer_diff"]
        gate_mode_prop = gate_tool["inputSchema"]["properties"]["mode"]
        self.assertEqual(gate_mode_prop["enum"], expected_modes)
        self.assertIn(expected_modes_csv, gate_tool["description"])
        self.assertIn(expected_modes_csv, gate_mode_prop["description"])

        unknown_method = atdd_mcp_server.handle_message(
            {"jsonrpc": "2.0", "id": 4, "method": "resources/list"}
        )
        assert unknown_method is not None
        self.assertEqual(unknown_method["error"]["code"], -32601)

        unknown_tool = atdd_mcp_server.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {"name": "nonexistent", "arguments": {}},
            }
        )
        assert unknown_tool is not None
        self.assertEqual(unknown_tool["error"]["code"], -32602)

    def test_tools_call_snapshot_save_and_collect_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            drive = root / "drive"
            (repo / "Tests" / "Specs").mkdir(parents=True)
            (repo / "Tests" / "Specs" / "CreditSpecs.swift").write_text(
                '@Suite("Credit")\nstruct CreditSpecs {}\n', encoding="utf-8"
            )
            (repo / ".agents").mkdir(parents=True)
            (repo / ".agents" / "project.json").write_text(
                json.dumps({"docs_dir": str(drive), "required_layers": ["Domain/"]}),
                encoding="utf-8",
            )
            drive.mkdir(parents=True)
            (drive / "atdd-todo.md").write_text("- [ ] Verify credit\n", encoding="utf-8")

            # 1. snapshot_context
            snap_resp = atdd_mcp_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 10,
                    "method": "tools/call",
                    "params": {
                        "name": "snapshot_context",
                        "arguments": {"repo_path": str(repo)},
                    },
                }
            )
            assert snap_resp is not None
            self.assertFalse(snap_resp["result"]["isError"])
            snap_text = snap_resp["result"]["content"][0]["text"]
            self.assertIn("CreditSpecs.swift", snap_text)

            # 2. save_workshop_doc dry_run and real write
            dry_resp = atdd_mcp_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 11,
                    "method": "tools/call",
                    "params": {
                        "name": "save_workshop_doc",
                        "arguments": {
                            "repo_path": str(repo),
                            "slug": "refresh-credit",
                            "content": SAMPLE_WORKSHOP,
                            "dry_run": True,
                            "skip_markdownlint": True,
                        },
                    },
                }
            )
            assert dry_resp is not None
            self.assertFalse(dry_resp["result"]["isError"])
            self.assertIn("Dry run:", dry_resp["result"]["content"][0]["text"])
            self.assertFalse((drive / "three-amigos-refresh-credit.md").exists())

            save_resp = atdd_mcp_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 12,
                    "method": "tools/call",
                    "params": {
                        "name": "save_workshop_doc",
                        "arguments": {
                            "repo_path": str(repo),
                            "slug": "refresh-credit",
                            "content": SAMPLE_WORKSHOP,
                            "skip_markdownlint": True,
                        },
                    },
                },
                lint_runner=lambda _path: (0, ""),
            )
            assert save_resp is not None
            self.assertFalse(save_resp["result"]["isError"])
            self.assertIn("Saved:", save_resp["result"]["content"][0]["text"])
            self.assertTrue((drive / "three-amigos-refresh-credit.md").is_file())

            # Blocker and Split? tags fail cleanly as tool errors
            blocker_resp = atdd_mcp_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 13,
                    "method": "tools/call",
                    "params": {
                        "name": "save_workshop_doc",
                        "arguments": {
                            "repo_path": str(repo),
                            "slug": "blocked",
                            "content": SAMPLE_WORKSHOP + "\n[Blocker] Open question\n",
                        },
                    },
                }
            )
            assert blocker_resp is not None
            self.assertTrue(blocker_resp["result"]["isError"])
            self.assertIn("[Blocker]", blocker_resp["result"]["content"][0]["text"])

            split_resp = atdd_mcp_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 17,
                    "method": "tools/call",
                    "params": {
                        "name": "save_workshop_doc",
                        "arguments": {
                            "repo_path": str(repo),
                            "slug": "needs-split",
                            "content": SAMPLE_WORKSHOP + "\n[Split?] Split adapter\n",
                        },
                    },
                }
            )
            assert split_resp is not None
            self.assertTrue(split_resp["result"]["isError"])
            self.assertIn("[Split?]", split_resp["result"]["content"][0]["text"])

            # 3. collect_atdd_status
            def fake_git(args: list[str], cwd: Path) -> tuple[int, str, str]:
                if args == ["status", "-s"]:
                    return (0, " M Sources/Domain/Credit.swift", "")
                if args == ["stash", "list"]:
                    return (0, "", "")
                return (1, "", "unexpected")

            status_resp = atdd_mcp_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 14,
                    "method": "tools/call",
                    "params": {
                        "name": "collect_atdd_status",
                        "arguments": {"repo_path": str(repo)},
                    },
                },
                git_runner=fake_git,
            )
            assert status_resp is not None
            self.assertFalse(status_resp["result"]["isError"])
            status_text = status_resp["result"]["content"][0]["text"]
            self.assertIn("atdd-todo.md", status_text)
            self.assertIn("three-amigos-refresh-credit.md", status_text)
            self.assertIn("Credit.swift", status_text)
            self.assertIn("=== SPEC INDEX (Tests/Specs/) ===", status_text)
            self.assertIn('@Suite("Credit")', status_text)

            bad_include_completed = atdd_mcp_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 24,
                    "method": "tools/call",
                    "params": {
                        "name": "collect_atdd_status",
                        "arguments": {
                            "repo_path": str(repo),
                            "include_completed": "yes",
                        },
                    },
                }
            )
            assert bad_include_completed is not None
            self.assertTrue(bad_include_completed["result"]["isError"])

            # Mutually exclusive flags and missing repo_path return tool errors
            excl_resp = atdd_mcp_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 15,
                    "method": "tools/call",
                    "params": {
                        "name": "collect_atdd_status",
                        "arguments": {
                            "repo_path": str(repo),
                            "drive_only": True,
                            "git_only": True,
                        },
                    },
                }
            )
            assert excl_resp is not None
            self.assertTrue(excl_resp["result"]["isError"])

            missing_repo = atdd_mcp_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 16,
                    "method": "tools/call",
                    "params": {
                        "name": "snapshot_context",
                        "arguments": {"repo_path": str(root / "does-not-exist")},
                    },
                }
            )
            assert missing_repo is not None
            self.assertTrue(missing_repo["result"]["isError"])

            # 4. check_layer_diff pass, out-of-mode block, protected block, and approval
            def fake_gate_git(args: list[str], cwd: Path) -> tuple[int, str, str]:
                if args == ["-c", "core.quotepath=false", "diff", "--no-renames", "--name-only"]:
                    return (0, "Sources/Domain/Credit.swift\n", "")
                if args == ["-c", "core.quotepath=false", "diff", "--cached", "--no-renames", "--name-only"]:
                    return (0, "", "")
                if args == ["-c", "core.quotepath=false", "ls-files", "--others", "--exclude-standard"]:
                    return (0, "", "")
                return (1, "", "unexpected")

            gate_pass = atdd_mcp_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 18,
                    "method": "tools/call",
                    "params": {
                        "name": "check_layer_diff",
                        "arguments": {
                            "repo_path": str(repo),
                            "mode": "vertical",
                        },
                    },
                },
                git_runner=fake_gate_git,
            )
            assert gate_pass is not None
            self.assertFalse(gate_pass["result"]["isError"])
            self.assertIn("Status: PASS", gate_pass["result"]["content"][0]["text"])

            gate_out_of_mode = atdd_mcp_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 19,
                    "method": "tools/call",
                    "params": {
                        "name": "check_layer_diff",
                        "arguments": {
                            "repo_path": str(repo),
                            "mode": "vertical",
                            "files": ["Sources/Adapters/HttpCreditClient.swift"],
                        },
                    },
                }
            )
            assert gate_out_of_mode is not None
            self.assertTrue(gate_out_of_mode["result"]["isError"])
            self.assertIn(
                "OUT-OF-MODE:", gate_out_of_mode["result"]["content"][0]["text"]
            )

            gate_protected = atdd_mcp_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 20,
                    "method": "tools/call",
                    "params": {
                        "name": "check_layer_diff",
                        "arguments": {
                            "repo_path": str(repo),
                            "mode": "tidy",
                            "files": ["Tests/Specs/CreditSpecs.swift"],
                        },
                    },
                }
            )
            assert gate_protected is not None
            self.assertTrue(gate_protected["result"]["isError"])
            self.assertIn(
                "PROTECTED:", gate_protected["result"]["content"][0]["text"]
            )

            gate_approved = atdd_mcp_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 21,
                    "method": "tools/call",
                    "params": {
                        "name": "check_layer_diff",
                        "arguments": {
                            "repo_path": str(repo),
                            "mode": "tidy",
                            "files": ["Tests/Specs/CreditSpecs.swift"],
                            "allow_protected": ["Tests/Specs/CreditSpecs.swift"],
                        },
                    },
                }
            )
            assert gate_approved is not None
            self.assertFalse(gate_approved["result"]["isError"])
            self.assertIn("Status: PASS", gate_approved["result"]["content"][0]["text"])

            gate_bad_mode = atdd_mcp_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 22,
                    "method": "tools/call",
                    "params": {
                        "name": "check_layer_diff",
                        "arguments": {
                            "repo_path": str(repo),
                            "mode": "invalid-mode",
                            "files": [],
                        },
                    },
                }
            )
            assert gate_bad_mode is not None
            self.assertTrue(gate_bad_mode["result"]["isError"])

            gate_bad_arg = atdd_mcp_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 23,
                    "method": "tools/call",
                    "params": {
                        "name": "check_layer_diff",
                        "arguments": {
                            "repo_path": str(repo),
                            "mode": "vertical",
                            "staged_only": "yes",
                        },
                    },
                }
            )
            assert gate_bad_arg is not None
            self.assertTrue(gate_bad_arg["result"]["isError"])

    def test_stdio_subprocess_isolated_plugin_and_zero_pycache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Copy ONLY plugins/atdd-kit without outer repo lib/ to prove self-containment
            isolated_plugin = root / "isolated-atdd-kit"
            shutil.copytree(
                PLUGIN_ROOT,
                isolated_plugin,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )

            sample_repo = root / "workspace"
            (sample_repo / "Sources" / "Domain").mkdir(parents=True)
            (sample_repo / "Sources" / "Domain" / "Item.swift").write_text(
                "public struct Item {}\n", encoding="utf-8"
            )

            requests = "\n".join(
                [
                    "{bad json",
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
                                "name": "snapshot_context",
                                "arguments": {
                                    "repo_path": str(sample_repo),
                                    "include_drive": False,
                                },
                            },
                        }
                    ),
                ]
            ) + "\n"

            server_path = isolated_plugin / "scripts" / "atdd_mcp_server.py"
            # Run without -B on purpose to verify sys.dont_write_bytecode prevents __pycache__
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
            self.assertEqual(len(lines), 4)
            self.assertEqual(lines[0]["error"]["code"], -32700)
            self.assertEqual(lines[1]["id"], 1)
            self.assertEqual(lines[2]["id"], 2)
            self.assertEqual(len(lines[2]["result"]["tools"]), 4)
            self.assertEqual(lines[3]["id"], 3)
            self.assertFalse(lines[3]["result"]["isError"])
            self.assertIn("Sources/Domain/Item.swift", lines[3]["result"]["content"][0]["text"])

            # Assert zero __pycache__ created anywhere in isolated plugin
            self.assertEqual(list(isolated_plugin.rglob("__pycache__")), [])

    def test_executable_script_hygiene(self) -> None:
        scripts = [
            PLUGIN_ROOT / "scripts" / "atdd_mcp_server.py",
            PLUGIN_ROOT / "skills" / "implement-spec" / "scripts" / "check_layer_diff.py",
            PLUGIN_ROOT / "skills" / "three-amigos" / "scripts" / "snapshot_context.py",
            PLUGIN_ROOT / "skills" / "three-amigos" / "scripts" / "save_workshop_doc.py",
            PLUGIN_ROOT / "skills" / "whats-next" / "scripts" / "collect_atdd_status.py",
            REPO_ROOT / "skills" / "git-commit" / "scripts" / "git_commit.py",
        ]
        for script in scripts:
            first_line = script.read_text(encoding="utf-8").splitlines()[0]
            self.assertEqual(first_line, "#!/usr/bin/env python3", msg=str(script))
            mode = stat.S_IMODE(os.stat(script).st_mode)
            self.assertEqual(mode & 0o111, 0o111, msg=f"{script} missing exec bits")


if __name__ == "__main__":
    unittest.main()
