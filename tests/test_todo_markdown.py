"""Single-behavior unit tests for todo_markdown and atomic todo_store CLI modes."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

import todo_markdown
import todo_store


class TodoMarkdownTests(unittest.TestCase):
    def test_add_item_creates_new_document_with_default_heading(self) -> None:
        result = todo_markdown.add_todo_item_markdown(
            None,
            title="Ship atomic edits",
            details=["Keep changes minimal"],
        )
        self.assertEqual(
            result,
            "# TODO\n\n- [ ] **Ship atomic edits**\n  - Keep changes minimal\n",
        )

    def test_add_item_replaces_empty_placeholder(self) -> None:
        existing = "# Agent-Kit TODO\n\n(No open TODOs)\n"
        result = todo_markdown.add_todo_item_markdown(existing, title="First task")
        self.assertNotIn("(No open TODOs)", result)
        self.assertEqual(result, "# Agent-Kit TODO\n\n- [ ] **First task**\n")

    def test_add_item_wraps_long_details_to_eighty_columns(self) -> None:
        detail = (
            "Ensure every wrapped sub-bullet line stays cleanly within eighty "
            + "characters so markdownlint passes on the first write."
        )
        lines = todo_markdown.format_todo_item("Wrap check", details=[detail])
        self.assertTrue(all(len(line) <= 80 for line in lines), msg=lines)
        self.assertTrue(lines[1].startswith("  - "))
        self.assertTrue(lines[2].startswith("    "))

    def test_add_item_preserves_existing_items_and_trailing_notes(self) -> None:
        existing = "\n".join(
            [
                "# Project TODO",
                "",
                "- [ ] **Alpha**",
                "  - Keep me",
                "",
                "## Notes",
                "Keep this note.",
                "",
            ]
        )
        result = todo_markdown.add_todo_item_markdown(existing, title="Beta")
        self.assertIn("- [ ] **Alpha**\n  - Keep me\n- [ ] **Beta**\n", result)
        self.assertTrue(result.endswith("\n\n## Notes\nKeep this note.\n"))

    def test_add_item_rejects_duplicate_title_case_insensitively(self) -> None:
        existing = "# TODO\n\n- [ ] **Audit Swift Drivers**\n"
        with self.assertRaisesRegex(ValueError, "Duplicate TODO item"):
            todo_markdown.add_todo_item_markdown(existing, title="audit swift drivers")

    def test_add_item_rejects_blank_title(self) -> None:
        with self.assertRaisesRegex(ValueError, "title must not be empty"):
            todo_markdown.add_todo_item_markdown("# TODO\n", title="  - [ ]   ")

    def test_remove_item_deletes_unique_match_and_keeps_others(self) -> None:
        existing = "\n".join(
            [
                "# TODO",
                "",
                "- [ ] **First item**",
                "  - First detail",
                "- [ ] **Second item**",
                "  - Second detail",
                "",
            ]
        )
        updated, removed = todo_markdown.remove_todo_item_markdown(
            existing, match="first detail"
        )
        self.assertEqual(removed, "First item")
        self.assertNotIn("First item", updated)
        self.assertNotIn("First detail", updated)
        self.assertIn("- [ ] **Second item**\n  - Second detail\n", updated)

    def test_remove_item_inserts_empty_placeholder_when_last_item_removed(self) -> None:
        existing = "# TODO\n\n- [ ] **Last item**\n"
        updated, removed = todo_markdown.remove_todo_item_markdown(
            existing, match="last"
        )
        self.assertEqual(removed, "Last item")
        self.assertEqual(updated, "# TODO\n\n(No open TODOs)\n")

    def test_remove_item_rejects_missing_match(self) -> None:
        existing = "# TODO\n\n- [ ] **Existing**\n"
        with self.assertRaisesRegex(ValueError, "No TODO item matched"):
            todo_markdown.remove_todo_item_markdown(existing, match="nonexistent")

    def test_remove_item_rejects_ambiguous_match(self) -> None:
        existing = "# TODO\n\n- [ ] **Refactor auth**\n- [ ] **Refactor billing**\n"
        with self.assertRaisesRegex(ValueError, "Ambiguous match"):
            todo_markdown.remove_todo_item_markdown(existing, match="refactor")


class TodoStoreCliAtomicTests(unittest.TestCase):
    def test_cli_add_and_remove_modes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            docs = root / "docs"
            (repo / ".agents").mkdir(parents=True)
            docs.mkdir()
            (repo / ".agents" / "project.json").write_text(
                json.dumps({"docs_dir": str(docs)}), encoding="utf-8"
            )

            add_out = io.StringIO()
            with contextlib.redirect_stdout(add_out):
                add_code = todo_store.main(
                    [
                        "--repo",
                        str(repo),
                        "--add",
                        "CLI task",
                        "--detail",
                        "Sub bullet",
                        "--skip-markdownlint",
                    ]
                )
            self.assertEqual(add_code, 0)
            self.assertIn("Added: CLI task", add_out.getvalue())
            content = (docs / "todo.md").read_text(encoding="utf-8")
            self.assertIn("- [ ] **CLI task**\n  - Sub bullet\n", content)

            rem_out = io.StringIO()
            with contextlib.redirect_stdout(rem_out):
                rem_code = todo_store.main(
                    [
                        "--repo",
                        str(repo),
                        "--remove",
                        "cli task",
                        "--skip-markdownlint",
                    ]
                )
            self.assertEqual(rem_code, 0)
            self.assertIn("Removed: CLI task", rem_out.getvalue())
            self.assertEqual(
                (docs / "todo.md").read_text(encoding="utf-8"),
                "# TODO\n\n(No open TODOs)\n",
            )

    def test_save_todo_autofixes_trivial_markdown_issues(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            docs = root / "docs"
            (repo / ".agents").mkdir(parents=True)
            docs.mkdir()
            (repo / ".agents" / "project.json").write_text(
                json.dumps({"docs_dir": str(docs)}), encoding="utf-8"
            )
            target, errors = todo_store.save_todo(
                content="# TODO   \n\n\n- [ ] **Item**   \n",
                repo_root=repo,
            )
            self.assertEqual(errors, [])
            assert target is not None
            saved = target.read_text(encoding="utf-8")
            self.assertEqual(saved, "# TODO\n\n- [ ] **Item**\n")


if __name__ == "__main__":
    unittest.main()
