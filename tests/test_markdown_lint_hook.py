"""Unit and subprocess tests for plugins/markdown-lint."""

from __future__ import annotations

import io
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
PLUGIN_ROOT = REPO_ROOT / "plugins" / "markdown-lint"
HOOK_SCRIPTS_DIR = PLUGIN_ROOT / "scripts"
sys.path.insert(0, str(HOOK_SCRIPTS_DIR))

import markdown_lint_hook  # noqa: E402


class MarkdownLintHookTests(unittest.TestCase):
    def _post_tool_payload(
        self,
        *,
        workspace: Path,
        artifact_dir: Path,
        file_path: str | Path,
        arg_key: str = "Path",
        tool_name: str = "edit_file",
        error: str = "",
        conversation_id: str = "conv-1",
    ) -> dict[str, object]:
        payload: dict[str, object] = {
            "hookEventName": "PostToolUse",
            "conversationId": conversation_id,
            "workspacePaths": [str(workspace)],
            "artifactDirectoryPath": str(artifact_dir),
            "cwd": str(workspace),
            "toolCall": {
                "id": "toolu_1",
                "name": tool_name,
                "args": {arg_key: str(file_path)},
            },
        }
        if error:
            payload["error"] = error
        return payload

    def test_skips_non_markdown_and_errored_tool_calls(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            workspace = root / "repo"
            artifact_dir = root / "artifacts"
            workspace.mkdir()
            (workspace / ".markdownlint.json").write_text("{}\n", encoding="utf-8")
            py_file = workspace / "app.py"
            py_file.write_text("print(1)\n", encoding="utf-8")
            md_file = workspace / "README.md"
            md_file.write_text("# Hi\n", encoding="utf-8")

            calls: list[tuple[Path, Path]] = []

            def fake_lint(path: Path, ws: Path) -> tuple[int, str]:
                calls.append((path, ws))
                return 0, ""

            self.assertEqual(
                markdown_lint_hook.handle_hook_event(
                    self._post_tool_payload(
                        workspace=workspace,
                        artifact_dir=artifact_dir,
                        file_path=py_file,
                    ),
                    lint_fn=fake_lint,
                ),
                {},
            )
            self.assertEqual(
                markdown_lint_hook.handle_hook_event(
                    self._post_tool_payload(
                        workspace=workspace,
                        artifact_dir=artifact_dir,
                        file_path=md_file,
                        error="exit status 1",
                    ),
                    lint_fn=fake_lint,
                ),
                {},
            )
            self.assertEqual(calls, [])

    def test_skips_artifacts_external_paths_and_unconfigured_workspaces(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            workspace = root / "repo"
            artifact_dir = root / "artifacts"
            outside = root / "outside"
            for d in (workspace, artifact_dir, outside):
                d.mkdir()

            # 1. Workspace without markdownlint config
            ws_md = workspace / "README.md"
            ws_md.write_text("# Unconfigured\n", encoding="utf-8")
            # 2. Artifact markdown file (even if inside a tree with config)
            (artifact_dir / ".markdownlint.json").write_text("{}\n", encoding="utf-8")
            art_md = artifact_dir / "plan.md"
            art_md.write_text("# Plan\n", encoding="utf-8")
            # 3. External markdown file outside workspacePaths
            (outside / ".markdownlint.json").write_text("{}\n", encoding="utf-8")
            ext_md = outside / "notes.md"
            ext_md.write_text("# Outside\n", encoding="utf-8")

            calls: list[tuple[Path, Path]] = []

            def fake_lint(path: Path, ws: Path) -> tuple[int, str]:
                calls.append((path, ws))
                return 0, ""

            for target in (ws_md, art_md, ext_md):
                res = markdown_lint_hook.handle_hook_event(
                    self._post_tool_payload(
                        workspace=workspace,
                        artifact_dir=artifact_dir,
                        file_path=target,
                    ),
                    lint_fn=fake_lint,
                )
                self.assertEqual(res, {})

            self.assertEqual(calls, [])

    def test_lints_configured_root_and_nested_configs_and_tracks_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            workspace = root / "repo"
            nested = workspace / "docs"
            artifact_dir = root / "artifacts"
            nested.mkdir(parents=True)
            artifact_dir.mkdir()
            (workspace / ".markdownlint.json").write_text("{}\n", encoding="utf-8")
            (nested / ".markdownlint-cli2.jsonc").write_text("{}\n", encoding="utf-8")

            root_md = workspace / "README.md"
            root_md.write_text("# Root\n", encoding="utf-8")
            nested_md = nested / "guide.markdown"
            nested_md.write_text("# Guide\n", encoding="utf-8")

            seen: list[tuple[Path, Path]] = []

            def failing_lint(path: Path, ws: Path) -> tuple[int, str]:
                seen.append((path, ws))
                return 1, "README.md:1 MD013/line-length Line length"

            # Supports TargetFile relative to cwd
            res_fail = markdown_lint_hook.handle_hook_event(
                self._post_tool_payload(
                    workspace=workspace,
                    artifact_dir=artifact_dir,
                    file_path="README.md",
                    arg_key="TargetFile",
                    tool_name="write_to_file",
                ),
                lint_fn=failing_lint,
            )
            self.assertIn("overwriteResult", res_fail)
            self.assertIn("README.md", res_fail["overwriteResult"])
            self.assertIn("MD013/line-length", res_fail["overwriteResult"])
            self.assertEqual(seen, [(root_md.resolve(), workspace.resolve())])

            state_file = artifact_dir / "scratch" / markdown_lint_hook.STATE_FILENAME
            self.assertTrue(state_file.is_file())

            # Nested .markdown also triggers lint and passes cleanly
            seen.clear()

            def passing_lint(path: Path, ws: Path) -> tuple[int, str]:
                seen.append((path, ws))
                return 0, ""

            res_ok = markdown_lint_hook.handle_hook_event(
                self._post_tool_payload(
                    workspace=workspace,
                    artifact_dir=artifact_dir,
                    file_path=nested_md,
                ),
                lint_fn=passing_lint,
            )
            self.assertEqual(res_ok, {})
            self.assertEqual(seen, [(nested_md.resolve(), workspace.resolve())])

            # Fixing README.md clears scratch state
            res_fixed = markdown_lint_hook.handle_hook_event(
                self._post_tool_payload(
                    workspace=workspace,
                    artifact_dir=artifact_dir,
                    file_path=root_md,
                ),
                lint_fn=passing_lint,
            )
            self.assertEqual(res_fixed, {})
            self.assertFalse(state_file.exists())

    def test_stop_hook_enforces_unfixed_files_and_guards_loops(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            workspace = root / "repo"
            artifact_dir = root / "artifacts"
            workspace.mkdir()
            artifact_dir.mkdir()
            (workspace / ".markdownlint.json").write_text("{}\n", encoding="utf-8")
            bad_md = workspace / "BAD.md"
            bad_md.write_text("# Bad\n", encoding="utf-8")

            # Empty state -> {}
            self.assertEqual(
                markdown_lint_hook.handle_hook_event(
                    {
                        "hookEventName": "Stop",
                        "conversationId": "conv-1",
                        "artifactDirectoryPath": str(artifact_dir),
                        "terminationReason": "NO_TOOL_CALL",
                        "continuationActive": False,
                    },
                    lint_fn=lambda _p, _w: (1, "should not run"),
                ),
                {},
            )

            # Record failure via PostToolUse
            markdown_lint_hook.handle_hook_event(
                self._post_tool_payload(
                    workspace=workspace,
                    artifact_dir=artifact_dir,
                    file_path=bad_md,
                ),
                lint_fn=lambda _p, _w: (1, "BAD.md:1 MD013 line length"),
            )

            # Non-NO_TOOL_CALL -> {} without linting
            self.assertEqual(
                markdown_lint_hook.handle_hook_event(
                    {
                        "hookEventName": "Stop",
                        "conversationId": "conv-1",
                        "artifactDirectoryPath": str(artifact_dir),
                        "terminationReason": "USER_CANCELED",
                        "continuationActive": False,
                    },
                    lint_fn=lambda _p, _w: (1, "should not run"),
                ),
                {},
            )

            # continuationActive=True -> {} loop guard without linting
            self.assertEqual(
                markdown_lint_hook.handle_hook_event(
                    {
                        "hookEventName": "Stop",
                        "conversationId": "conv-1",
                        "artifactDirectoryPath": str(artifact_dir),
                        "terminationReason": "NO_TOOL_CALL",
                        "continuationActive": True,
                    },
                    lint_fn=lambda _p, _w: (1, "should not run"),
                ),
                {},
            )

            # Real Stop check with still-failing file -> decision: continue
            stop_cont = markdown_lint_hook.handle_hook_event(
                {
                    "hookEventName": "Stop",
                    "conversationId": "conv-1",
                    "artifactDirectoryPath": str(artifact_dir),
                    "terminationReason": "NO_TOOL_CALL",
                    "continuationActive": False,
                },
                lint_fn=lambda _p, _w: (1, "BAD.md:1 MD013 line length"),
            )
            self.assertEqual(stop_cont["decision"], "continue")
            self.assertIn("BAD.md", stop_cont["reason"])
            self.assertIn("MD013", stop_cont["reason"])

            # Fixed externally -> Stop returns {} and clears state
            stop_clear = markdown_lint_hook.handle_hook_event(
                {
                    "hookEventName": "Stop",
                    "conversationId": "conv-1",
                    "artifactDirectoryPath": str(artifact_dir),
                    "terminationReason": "NO_TOOL_CALL",
                    "continuationActive": False,
                },
                lint_fn=lambda _p, _w: (0, ""),
            )
            self.assertEqual(stop_clear, {})
            state_file = artifact_dir / "scratch" / markdown_lint_hook.STATE_FILENAME
            self.assertFalse(state_file.exists())

            # Deleted tracked file -> Stop returns {} and clears state
            markdown_lint_hook.handle_hook_event(
                self._post_tool_payload(
                    workspace=workspace,
                    artifact_dir=artifact_dir,
                    file_path=bad_md,
                ),
                lint_fn=lambda _p, _w: (1, "BAD.md:1 MD013 line length"),
            )
            bad_md.unlink()
            stop_deleted = markdown_lint_hook.handle_hook_event(
                {
                    "hookEventName": "Stop",
                    "conversationId": "conv-1",
                    "artifactDirectoryPath": str(artifact_dir),
                    "terminationReason": "NO_TOOL_CALL",
                    "continuationActive": False,
                },
                lint_fn=lambda _p, _w: (1, "should not run"),
            )
            self.assertEqual(stop_deleted, {})
            self.assertFalse(state_file.exists())

    def test_missing_binary_and_malformed_stdin_fail_open(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / "repo"
            ws.mkdir()
            md = ws / "README.md"
            md.write_text("# Hi\n", encoding="utf-8")

            code, out = markdown_lint_hook.lint_markdown_file(
                md, ws, binary_resolver=lambda: None
            )
            self.assertEqual((code, out), (0, ""))

        for bad_input in ("", "{not json", "[]"):
            out_buf = io.StringIO()
            rc = markdown_lint_hook.main(io.StringIO(bad_input), out_buf)
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(out_buf.getvalue()), {})

    def test_subprocess_isolated_plugin_and_zero_pycache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            isolated_plugin = root / "isolated-markdown-lint"
            shutil.copytree(
                PLUGIN_ROOT,
                isolated_plugin,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )

            # Put a deterministic fake markdownlint-cli2 ahead of PATH
            fake_bin_dir = root / "bin"
            fake_bin_dir.mkdir()
            fake_bin = fake_bin_dir / "markdownlint-cli2"
            fake_bin.write_text(
                "#!/bin/sh\n"
                'if grep -q "LINT_FAIL" "$1"; then\n'
                '  echo "$1:1:1 error MD013/line-length Line length [Expected: 80]" >&2\n'
                "  exit 1\n"
                "fi\n"
                "exit 0\n",
                encoding="utf-8",
            )
            fake_bin.chmod(0o755)

            workspace = root / "workspace"
            artifact_dir = root / "artifacts"
            workspace.mkdir()
            artifact_dir.mkdir()
            (workspace / ".markdownlint.json").write_text("{}\n", encoding="utf-8")
            ok_md = workspace / "OK.md"
            ok_md.write_text("# Clean\n", encoding="utf-8")
            bad_md = workspace / "BAD.md"
            bad_md.write_text("# LINT_FAIL\n", encoding="utf-8")

            env = os.environ.copy()
            env["PATH"] = f"{fake_bin_dir}:{env.get('PATH', '')}"

            def run_hook(payload: dict[str, object]) -> dict[str, object]:
                proc = subprocess.run(
                    [sys.executable, "-B", "./scripts/markdown_lint_hook.py"],
                    cwd=isolated_plugin,
                    input=json.dumps(payload),
                    text=True,
                    capture_output=True,
                    check=False,
                    env=env,
                )
                self.assertEqual(proc.returncode, 0, msg=proc.stderr)
                return json.loads(proc.stdout)

            clean_resp = run_hook(
                self._post_tool_payload(
                    workspace=workspace,
                    artifact_dir=artifact_dir,
                    file_path=ok_md,
                )
            )
            self.assertEqual(clean_resp, {})

            fail_resp = run_hook(
                self._post_tool_payload(
                    workspace=workspace,
                    artifact_dir=artifact_dir,
                    file_path=bad_md,
                )
            )
            self.assertIn("overwriteResult", fail_resp)
            self.assertIn("BAD.md", fail_resp["overwriteResult"])
            self.assertIn("MD013/line-length", fail_resp["overwriteResult"])

            stop_resp = run_hook(
                {
                    "hookEventName": "Stop",
                    "conversationId": "conv-1",
                    "artifactDirectoryPath": str(artifact_dir),
                    "terminationReason": "NO_TOOL_CALL",
                    "continuationActive": False,
                }
            )
            self.assertEqual(stop_resp.get("decision"), "continue")
            self.assertIn("BAD.md", stop_resp.get("reason", ""))

            self.assertEqual(list(isolated_plugin.rglob("__pycache__")), [])

    def test_executable_script_hygiene(self) -> None:
        script = PLUGIN_ROOT / "scripts" / "markdown_lint_hook.py"
        first_line = script.read_text(encoding="utf-8").splitlines()[0]
        self.assertEqual(first_line, "#!/usr/bin/env python3")
        mode = stat.S_IMODE(os.stat(script).st_mode)
        self.assertEqual(mode & 0o111, 0o111, msg=f"{script} missing exec bits")

    def test_hooks_and_dogfood_config_valid(self) -> None:
        hooks = json.loads((PLUGIN_ROOT / "hooks.json").read_text(encoding="utf-8"))
        spec = hooks["markdown-lint"]
        self.assertEqual(
            spec["PostToolUse"][0]["hooks"][0]["command"],
            "python3 -B ./scripts/markdown_lint_hook.py",
        )
        self.assertEqual(
            spec["Stop"][0]["command"],
            "python3 -B ./scripts/markdown_lint_hook.py",
        )

        dogfood = json.loads(
            (REPO_ROOT / ".agents" / "plugins.json").read_text(encoding="utf-8")
        )
        self.assertEqual(dogfood["entries"][0]["path"], "plugins")
        self.assertIn("markdown-lint", dogfood["entries"][0]["include_only"])


if __name__ == "__main__":
    unittest.main()
