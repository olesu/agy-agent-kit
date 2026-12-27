"""Single-behavior unit tests for opt-in markdown-lint autofix policy."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import markdown_lint_hook


def _post_tool_payload(workspace: Path, artifact_dir: Path, file_path: Path) -> dict[str, object]:
    return {
        "hookEventName": "PostToolUse",
        "conversationId": "conv-1",
        "workspacePaths": [str(workspace)],
        "artifactDirectoryPath": str(artifact_dir),
        "cwd": str(workspace),
        "toolCall": {
            "id": "toolu_1",
            "name": "edit_file",
            "args": {"Path": str(file_path)},
        },
    }


def _setup_autofix_workspace(root: Path, content: str) -> tuple[Path, Path, Path]:
    ws = root / "repo"
    art = root / "artifacts"
    (ws / ".agents").mkdir(parents=True)
    art.mkdir()
    _ = (ws / ".markdownlint.json").write_text("{}\n", encoding="utf-8")
    _ = (ws / ".agents" / "project.json").write_text(
        json.dumps({"markdown_lint": {"autofix": True}}), encoding="utf-8"
    )
    md = ws / "DOC.md"
    _ = md.write_text(content, encoding="utf-8")
    return ws, art, md


class MarkdownLintAutofixTests(unittest.TestCase):
    def test_is_autofix_enabled_defaults_false_and_reads_project_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            self.assertFalse(markdown_lint_hook.is_autofix_enabled(ws))
            (ws / ".agents").mkdir()
            _ = (ws / ".agents" / "project.json").write_text(
                json.dumps({"markdown_lint": {"autofix": True}}), encoding="utf-8"
            )
            self.assertTrue(markdown_lint_hook.is_autofix_enabled(ws))
            _ = (ws / ".agents" / "project.json").write_text("{bad", encoding="utf-8")
            self.assertFalse(markdown_lint_hook.is_autofix_enabled(ws))

    def test_lint_markdown_file_appends_fix_flag_when_requested(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            md = ws / "NOTE.md"
            _ = md.write_text("# Note\n", encoding="utf-8")
            captured: list[list[str]] = []

            def fake_runner(
                cmd: list[str], **_kwargs: object
            ) -> subprocess.CompletedProcess[str]:
                captured.append(cmd)
                return subprocess.CompletedProcess(cmd, 0, "", "")

            code, out = markdown_lint_hook.lint_markdown_file(
                md,
                ws,
                fix=True,
                binary_resolver=lambda: "/bin/markdownlint-cli2",
                runner=fake_runner,
            )
            self.assertEqual((code, out), (0, ""))
            self.assertEqual(captured, [["/bin/markdownlint-cli2", "NOTE.md", "--fix"]])

    def test_post_tool_use_autofix_clears_state_and_reports_applied_fixes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws, art, md = _setup_autofix_workspace(Path(tmp), "# Title   \n")

            def fake_fix(path: Path, _ws: Path) -> tuple[int, str]:
                _ = path.write_text("# Title\n", encoding="utf-8")
                return 0, ""

            resp = markdown_lint_hook.handle_post_tool_use(
                _post_tool_payload(ws, art, md),
                lint_fn=lambda _p, _w: (1, "MD009 trailing spaces"),
                fix_fn=fake_fix,
            )
            self.assertIn("resolved auto-fixable", str(resp["overwriteResult"]))
            state_file = art / "scratch" / markdown_lint_hook.STATE_FILENAME
            self.assertFalse(state_file.exists())

    def test_post_tool_use_autofix_reports_remaining_unfixable_violations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws, art, md = _setup_autofix_workspace(Path(tmp), "# Title   \n")

            def fake_fix(path: Path, _ws: Path) -> tuple[int, str]:
                _ = path.write_text("# Title\n", encoding="utf-8")
                return 1, "DOC.md:1 MD013 line-length"

            resp = markdown_lint_hook.handle_post_tool_use(
                _post_tool_payload(ws, art, md),
                lint_fn=lambda _p, _w: (1, "MD009 + MD013"),
                fix_fn=fake_fix,
            )
            self.assertIn("applied safe formatting fixes", str(resp["overwriteResult"]))
            self.assertIn("MD013 line-length", str(resp["overwriteResult"]))
            state_file = art / "scratch" / markdown_lint_hook.STATE_FILENAME
            self.assertTrue(state_file.is_file())

    def test_post_tool_use_autofix_skips_fix_when_file_already_clean(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws, art, md = _setup_autofix_workspace(Path(tmp), "# Clean\n")
            fix_calls: list[Path] = []

            def fake_fix(path: Path, _ws: Path) -> tuple[int, str]:
                fix_calls.append(path)
                return 0, ""

            resp = markdown_lint_hook.handle_post_tool_use(
                _post_tool_payload(ws, art, md),
                lint_fn=lambda _p, _w: (0, ""),
                fix_fn=fake_fix,
            )
            self.assertEqual(resp, {})
            self.assertEqual(fix_calls, [])

    def test_stop_hook_never_runs_autofix_even_when_enabled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws, art, md = _setup_autofix_workspace(Path(tmp), "# Bad\n")
            fix_calls: list[Path] = []
            _ = markdown_lint_hook.handle_post_tool_use(
                _post_tool_payload(ws, art, md),
                lint_fn=lambda _p, _w: (1, "MD013"),
            )

            def fake_fix(path: Path, _ws: Path) -> tuple[int, str]:
                fix_calls.append(path)
                return 0, ""

            resp = markdown_lint_hook.handle_hook_event(
                {
                    "hookEventName": "Stop",
                    "conversationId": "conv-1",
                    "artifactDirectoryPath": str(art),
                    "terminationReason": "NO_TOOL_CALL",
                    "continuationActive": False,
                },
                lint_fn=lambda _p, _w: (1, "MD013"),
                fix_fn=fake_fix,
            )
            self.assertEqual(resp.get("decision"), "continue")
            self.assertEqual(fix_calls, [])


if __name__ == "__main__":
    unittest.main()
