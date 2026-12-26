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
            if args == ["stash", "show", "--stat", "stash@{0}"]:
                return (0, " Spec1.swift | 12 +++++++-----", "")
            raise AssertionError(f"Unexpected git args: {args}")

        lines, errors = collect_atdd_status.collect_git_state(
            Path("/repo"), git_runner=fake_git
        )

        self.assertEqual(errors, [])
        self.assertEqual(
            calls,
            [["status", "-s"], ["stash", "list"], ["stash", "show", "--stat", "stash@{0}"]],
        )
        joined = "\n".join(lines)
        self.assertIn("M GEMINI.md", joined)
        self.assertIn("--- stash@{0} ---", joined)
        self.assertIn("Spec1.swift", joined)

    def test_collect_drive_docs_summarizes_completed_and_archived_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            atdd_dir = root / "ATDD"
            (repo / ".agents").mkdir(parents=True)
            atdd_dir.mkdir(parents=True)
            (repo / ".agents" / "project.json").write_text(
                json.dumps({"docs_dir": str(atdd_dir)}),
                encoding="utf-8",
            )

            (atdd_dir / "todo.md").write_text("- [ ] Open TODO\n", encoding="utf-8")
            (atdd_dir / "backlog-done.md").write_text(
                "# Old Backlog\nFull old body\n", encoding="utf-8"
            )
            (atdd_dir / "archive-notes.md").write_text(
                "# Archived Notes\nSecret archive detail\n", encoding="utf-8"
            )
            (atdd_dir / "three-amigos-finished.md").write_text(
                "# Finished Workshop\n- [x] Slice 1\n- [x] Slice 2\n",
                encoding="utf-8",
            )
            (atdd_dir / "three-amigos-status-completed.md").write_text(
                "# Status Done Workshop\nStatus: Completed\nBody detail\n",
                encoding="utf-8",
            )
            (atdd_dir / "three-amigos-active.md").write_text(
                "# Active Workshop\n- [x] Slice 1\n- [ ] Slice 2\n",
                encoding="utf-8",
            )
            (atdd_dir / "three-amigos-table.md").write_text(
                "# Table Workshop\n| # | Scenario |\n|---|---|\n",
                encoding="utf-8",
            )

            lines, errors = collect_atdd_status.collect_drive_docs(
                drive_dir=atdd_dir, repo_root=repo
            )
            self.assertEqual(errors, [])
            joined = "\n".join(lines)
            self.assertIn("Open TODO", joined)
            self.assertIn("Slice 2", joined)
            self.assertIn("Table Workshop", joined)
            self.assertIn("=== COMPLETED / ARCHIVED ATDD DOCS (SUMMARIZED) ===", joined)
            self.assertIn("`backlog-done.md` — Old Backlog (archived filename)", joined)
            self.assertIn("`archive-notes.md` — Archived Notes (archived filename)", joined)
            self.assertIn(
                "`three-amigos-finished.md` — Finished Workshop (completed: 2/2 checklist items checked)",
                joined,
            )
            self.assertIn(
                "`three-amigos-status-completed.md` — Status Done Workshop (completed status)",
                joined,
            )
            self.assertNotIn("Full old body", joined)
            self.assertNotIn("Secret archive detail", joined)
            self.assertNotIn("Body detail", joined)

            full_lines, full_errors = collect_atdd_status.collect_drive_docs(
                drive_dir=atdd_dir, repo_root=repo, include_completed=True
            )
            self.assertEqual(full_errors, [])
            full_joined = "\n".join(full_lines)
            self.assertNotIn("SUMMARIZED", full_joined)
            self.assertIn("Full old body", full_joined)
            self.assertIn("Body detail", full_joined)

    def test_collect_spec_index_extracts_nested_swift_specs_and_generic_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "swift-repo"
            atdd_dir = root / "ATDD"
            (repo / ".agents").mkdir(parents=True)
            (repo / "Tests" / "Specs" / "Auth").mkdir(parents=True)
            atdd_dir.mkdir(parents=True)
            (atdd_dir / "todo.md").write_text("- [ ] Open\n", encoding="utf-8")
            (repo / ".agents" / "project.json").write_text(
                json.dumps({"docs_dir": str(atdd_dir), "snapshot_profile": "swift-hexagonal"}),
                encoding="utf-8",
            )
            (repo / "Tests" / "Specs" / "Auth" / "LoginSpecs.swift").write_text(
                '@Suite("Auth: Login")\nstruct LoginSpecs {\n'
                '    @Test("User logs in")\n    func logsIn() async {}\n}\n',
                encoding="utf-8",
            )

            stdout = io.StringIO()
            stderr = io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = collect_atdd_status.main(
                    ["--repo", str(repo)],
                    git_runner=lambda args, _cwd: (0, "", ""),
                )
            self.assertEqual(code, 0, msg=stderr.getvalue())
            out = stdout.getvalue()
            self.assertIn("=== SPEC INDEX (Tests/Specs/) ===", out)
            self.assertIn("Tests/Specs/Auth/LoginSpecs.swift", out)
            self.assertIn('@Suite("Auth: Login")', out)
            self.assertIn('`logsIn()`: "User logs in"', out)

            generic_repo = root / "generic-repo"
            (generic_repo / "specs" / "sub").mkdir(parents=True)
            (generic_repo / ".agents").mkdir(parents=True)
            (generic_repo / ".agents" / "project.json").write_text(
                json.dumps({"specs_dir": "specs", "snapshot_profile": "generic"}),
                encoding="utf-8",
            )
            (generic_repo / "specs" / "sub" / "checkout.spec.ts").write_text(
                "// spec\n", encoding="utf-8"
            )
            generic_index = "\n".join(collect_atdd_status.collect_spec_index(generic_repo))
            self.assertIn("=== SPEC INDEX (specs/) ===", generic_index)
            self.assertIn("specs/sub/checkout.spec.ts", generic_index)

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

    def test_collect_spec_index_uses_python_hexagonal_default_specs_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / ".agents").mkdir()
            (repo / "tests" / "specs").mkdir(parents=True)
            (repo / ".agents" / "project.json").write_text(
                json.dumps({"snapshot_profile": "python-hexagonal"}), encoding="utf-8"
            )
            (repo / "tests" / "specs" / "test_orders.py").write_text(
                'def test_places_order() -> None:\n    """Places a valid order."""\n',
                encoding="utf-8",
            )
            index = "\n".join(collect_atdd_status.collect_spec_index(repo))

        self.assertIn("=== SPEC INDEX (tests/specs/) ===", index)
        self.assertIn('`test_places_order()`: "Places a valid order."', index)

    def test_collect_spec_index_extracts_gherkin_feature_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "Tests" / "Specs").mkdir(parents=True)
            (repo / "Tests" / "Specs" / "billing.feature").write_text(
                "Feature: Billing\n"
                "  Scenario: Send invoice\n"
                "  Scenario Outline: Apply discount\n",
                encoding="utf-8",
            )
            index = "\n".join(collect_atdd_status.collect_spec_index(repo))

        self.assertIn("`Feature: Billing`", index)
        self.assertIn('`Scenario`: "Send invoice"', index)
        self.assertIn('`Scenario Outline`: "Apply discount"', index)

    def test_collect_spec_index_combines_feature_and_python_specs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / ".agents").mkdir()
            (repo / "tests" / "specs").mkdir(parents=True)
            (repo / ".agents" / "project.json").write_text(
                json.dumps({"snapshot_profile": "python-hexagonal"}), encoding="utf-8"
            )
            (repo / "tests" / "specs" / "cart.feature").write_text(
                "Feature: Cart\n  Scenario: Adds item\n", encoding="utf-8"
            )
            (repo / "tests" / "specs" / "test_cart.py").write_text(
                "def test_adds_item() -> None:\n    pass\n", encoding="utf-8"
            )
            (repo / "tests" / "specs" / "conftest.py").write_text(
                "def helper() -> None:\n    pass\n", encoding="utf-8"
            )
            index = "\n".join(collect_atdd_status.collect_spec_index(repo))

        self.assertIn("`Feature: Cart`", index)
        self.assertIn("`test_adds_item()`", index)
        self.assertNotIn("conftest.py", index)

    def test_collect_spec_index_auto_detects_python_specs_without_profile(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "Tests" / "Specs").mkdir(parents=True)
            (repo / "Tests" / "Specs" / "test_auth.py").write_text(
                "def test_logs_in() -> None:\n    pass\n", encoding="utf-8"
            )
            index = "\n".join(collect_atdd_status.collect_spec_index(repo))

        self.assertIn("=== SPEC INDEX (Tests/Specs/) ===", index)
        self.assertIn("`test_logs_in()`", index)

    def test_collect_spec_index_generic_mixed_feature_and_other_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "Tests" / "Specs").mkdir(parents=True)
            (repo / "Tests" / "Specs" / "search.feature").write_text(
                "Feature: Search\n  Scenario: Finds match\n", encoding="utf-8"
            )
            (repo / "Tests" / "Specs" / "checkout.spec.ts").write_text(
                "// spec\n", encoding="utf-8"
            )
            index = "\n".join(collect_atdd_status.collect_spec_index(repo))

        self.assertEqual(index.count("Tests/Specs/search.feature"), 1)
        self.assertIn("`Feature: Search`", index)
        self.assertIn("Tests/Specs/checkout.spec.ts", index)


if __name__ == "__main__":
    unittest.main()
