"""Unit tests for whats-next collect_atdd_status.py."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = (
    REPO_ROOT
    / "plugins"
    / "atdd-kit"
    / "skills"
    / "whats-next"
    / "scripts"
)
sys.path.insert(0, str(SCRIPTS_DIR))

import collect_atdd_status  # noqa: E402


class CollectAtddStatusTests(unittest.TestCase):
    def test_collect_drive_docs_reads_sorted_md_and_skips_non_md(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            atdd_dir = Path(tmp) / "GoogleDrive-user@example.com" / "My Drive" / "ATDD"
            atdd_dir.mkdir(parents=True)
            (atdd_dir / "z-notes.md").write_text("# Notes\nLine 1\n", encoding="utf-8")
            (atdd_dir / "a-todo.md").write_text("- [ ] Task\n", encoding="utf-8")
            (atdd_dir / "ignore.gdoc").write_text("stub", encoding="utf-8")
            (atdd_dir / "subdir.md").mkdir()

            lines, errors = collect_atdd_status.collect_drive_docs(
                str(Path(tmp) / "GoogleDrive-*" / "My Drive" / "ATDD"),
                repo_root=Path(tmp),
            )

        self.assertEqual(errors, [])
        joined = "\n".join(lines)
        self.assertIn("=== GOOGLE DRIVE ATDD MARKDOWN FILES ===", joined)
        self.assertIn("TODO_FILE: todo.md", joined)
        self.assertNotIn("ignore.gdoc", joined)
        self.assertNotIn("subdir.md", joined)
        self.assertIn("My%20Drive/ATDD/a-todo.md", joined)
        self.assertLess(joined.index("a-todo.md"), joined.index("z-notes.md"))

    def test_collect_drive_docs_uses_project_json_docs_dir_and_todo_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            atdd_dir = root / "custom-atdd"
            (repo / ".agents").mkdir(parents=True)
            atdd_dir.mkdir(parents=True)
            (atdd_dir / "atdd-todo.md").write_text("- [ ] From config\n", encoding="utf-8")
            (repo / ".agents" / "project.json").write_text(
                json.dumps({"docs_dir": str(atdd_dir), "todo_file": "atdd-todo.md"}),
                encoding="utf-8",
            )

            stdout = io.StringIO()
            stderr = io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = collect_atdd_status.main(
                    ["--drive-only", "--repo", str(repo)],
                    drive_glob="/nonexistent/ATDD",
                )

        self.assertEqual(code, 0)
        self.assertEqual(stderr.getvalue(), "")
        self.assertIn("TODO_FILE: atdd-todo.md", stdout.getvalue())
        self.assertIn("From config", stdout.getvalue())

    def test_collect_git_state_clean_and_dirty_with_stashes(self) -> None:
        calls: list[list[str]] = []

        def fake_git(args: list[str], cwd: Path) -> tuple[int, str, str]:
            calls.append(args)
            if args == ["status", "-s"]:
                return (0, " M GEMINI.md", "")
            if args == ["stash", "list"]:
                return (0, "stash@{0}: WIP on main: spec 1", "")
            if args == ["stash", "show", "-p", "stash@{0}"]:
                return (0, "diff --git a/Spec1.swift b/Spec1.swift", "")
            raise AssertionError(f"Unexpected git args: {args}")

        lines, errors = collect_atdd_status.collect_git_state(
            Path("/repo"), git_runner=fake_git
        )

        self.assertEqual(errors, [])
        self.assertEqual(
            calls,
            [["status", "-s"], ["stash", "list"], ["stash", "show", "-p", "stash@{0}"]],
        )
        joined = "\n".join(lines)
        self.assertIn("M GEMINI.md", joined)
        self.assertIn("--- stash@{0} ---", joined)
        self.assertIn("Spec1.swift", joined)

    def test_main_returns_exit_code_1_on_missing_drive_and_git_failure(self) -> None:
        def failing_git(args: list[str], cwd: Path) -> tuple[int, str, str]:
            return (1, "", "git failed")

        stdout = io.StringIO()
        stderr = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            missing_glob = str(Path(tmp) / "missing")
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = collect_atdd_status.main(
                    ["--repo", tmp],
                    drive_glob=missing_glob,
                    git_runner=failing_git,
                )

        self.assertEqual(code, 1)
        err_text = stderr.getvalue()
        self.assertIn("ERROR: ATDD Drive folder not found", err_text)
        self.assertIn("ERROR: git status -s failed (1): git failed", err_text)


if __name__ == "__main__":
    unittest.main()
