"""Unit tests for skills/git-commit/scripts/git_commit.py."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "skills" / "git-commit" / "scripts"))

import git_commit  # noqa: E402


class GitCommitTests(unittest.TestCase):
    def test_validate_commit_message_accepts_valid_subjects(self) -> None:
        self.assertIsNone(
            git_commit.validate_commit_message("feat(domain): add buffer calculation")
        )
        self.assertIsNone(
            git_commit.validate_commit_message("chore: ignore __pycache__")
        )
        self.assertIsNone(
            git_commit.validate_commit_message("refactor(ui)!: simplify state")
        )

    def test_validate_commit_message_rejects_invalid_subjects(self) -> None:
        self.assertIsNotNone(git_commit.validate_commit_message(""))
        self.assertIsNotNone(git_commit.validate_commit_message("   "))
        self.assertIsNotNone(git_commit.validate_commit_message("feat: line1\nline2"))
        self.assertIsNotNone(git_commit.validate_commit_message("wip: something"))
        self.assertIsNotNone(git_commit.validate_commit_message("feat:missing space"))
        self.assertIsNotNone(
            git_commit.validate_commit_message("chore: " + ("x" * 100))
        )

    def test_validate_paths_accepts_explicit_repo_files(self) -> None:
        self.assertEqual(
            git_commit.validate_paths(["GEMINI.md", ".agents/plugins.json"]),
            [],
        )

    def test_validate_paths_rejects_wildcards_junk_and_configured_globs(self) -> None:
        self.assertTrue(git_commit.validate_paths([]))
        self.assertTrue(git_commit.validate_paths(["."]))
        self.assertTrue(git_commit.validate_paths(["./"]))
        self.assertTrue(git_commit.validate_paths(["-A"]))
        self.assertTrue(
            git_commit.validate_paths([".agents/__pycache__/mod.cpython-315.pyc"])
        )
        self.assertTrue(git_commit.validate_paths(["Sources/.DS_Store"]))
        self.assertTrue(git_commit.validate_paths(["script.pyc"]))

        # Without blocked_globs, generic markdown files are allowed
        self.assertEqual(git_commit.validate_paths(["atdd-todo.md"]), [])

        # With blocked_globs configured, matching files are blocked
        globs = ["atdd-todo.md", "three-amigos-*.md"]
        self.assertTrue(git_commit.validate_paths(["atdd-todo.md"], blocked_globs=globs))
        self.assertTrue(
            git_commit.validate_paths(
                ["docs/three-amigos-new-story.md"], blocked_globs=globs
            )
        )

    def test_repo_config_blocked_commit_globs_and_cli_block_glob(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / ".agents").mkdir()
            (repo / ".agents" / "project.json").write_text(
                json.dumps({"blocked_commit_globs": ["atdd-todo.md", "notes/*.md"]}),
                encoding="utf-8",
            )

            def no_git(args: list[str], cwd: Path) -> tuple[int, str, str]:
                raise AssertionError("should not invoke git_runner when blocked")

            stdout = io.StringIO()
            stderr = io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = git_commit.main(
                    [
                        "--repo",
                        str(repo),
                        "-m",
                        "docs: add notes",
                        "--block-glob",
                        "scratch-*.txt",
                        "--",
                        "notes/wip.md",
                        "scratch-1.txt",
                    ],
                    git_runner=no_git,
                )

            self.assertEqual(code, 1)
            self.assertIn("notes/wip.md", stderr.getvalue())
            self.assertIn("scratch-1.txt", stderr.getvalue())

    def test_inspect_repo_collects_status_diff_and_log(self) -> None:
        calls: list[list[str]] = []

        def fake_git(args: list[str], cwd: Path) -> tuple[int, str, str]:
            calls.append(args)
            if args == ["status", "-s"]:
                return (0, " M GEMINI.md", "")
            if args == ["diff", "--stat"]:
                return (0, " GEMINI.md | 2 +-", "")
            if args == ["diff", "--cached", "--stat"]:
                return (0, "", "")
            if args == ["log", "-n", "5", "--oneline"]:
                return (0, "ce0f0a0 chore: ignore __pycache__ directories", "")
            raise AssertionError(f"Unexpected args: {args}")

        lines, errors = git_commit.inspect_repo(Path("/repo"), git_runner=fake_git)

        self.assertEqual(errors, [])
        self.assertEqual(len(calls), 4)
        joined = "\n".join(lines)
        self.assertIn("M GEMINI.md", joined)
        self.assertIn("(none)", joined)
        self.assertIn("ce0f0a0", joined)

    def test_commit_files_happy_path_and_body(self) -> None:
        calls: list[list[str]] = []

        def fake_git(args: list[str], cwd: Path) -> tuple[int, str, str]:
            calls.append(args)
            if args == ["add", "--", "GEMINI.md", ".gitignore"]:
                return (0, "", "")
            if args == ["diff", "--cached", "--name-only"]:
                return (0, "GEMINI.md\n.gitignore", "")
            if args == ["commit", "-m", "chore: update docs", "-m", "More context"]:
                return (0, "[main abc1234] chore: update docs", "")
            if args == ["status", "-s"]:
                return (0, "", "")
            if args == ["log", "-1", "--stat"]:
                return (0, "commit abc1234\n GEMINI.md | 1 +", "")
            raise AssertionError(f"Unexpected args: {args}")

        with tempfile.TemporaryDirectory() as tmp:
            lines, errors = git_commit.commit_files(
                Path(tmp),
                "chore: update docs",
                ["GEMINI.md", ".gitignore"],
                body="More context",
                git_runner=fake_git,
            )

        self.assertEqual(errors, [])
        self.assertEqual(len(calls), 5)
        joined = "\n".join(lines)
        self.assertIn("[main abc1234]", joined)
        self.assertIn("(clean)", joined)

    def test_commit_files_rejects_empty_staged_changes_and_dry_run(self) -> None:
        def nothing_staged(args: list[str], cwd: Path) -> tuple[int, str, str]:
            if args[:2] == ["add", "--"]:
                return (0, "", "")
            if args == ["diff", "--cached", "--name-only"]:
                return (0, "", "")
            raise AssertionError(f"Unexpected args: {args}")

        with tempfile.TemporaryDirectory() as tmp:
            _, errors = git_commit.commit_files(
                Path(tmp), "chore: noop", ["GEMINI.md"], git_runner=nothing_staged
            )
            self.assertEqual(errors, ["Nothing staged to commit after git add."])

            def no_git(args: list[str], cwd: Path) -> tuple[int, str, str]:
                raise AssertionError("dry-run must not invoke git_runner")

            lines, dry_errors = git_commit.commit_files(
                Path(tmp),
                "chore: dry run",
                ["GEMINI.md"],
                dry_run=True,
                git_runner=no_git,
            )
            self.assertEqual(dry_errors, [])
            self.assertIn("Would run: git add -- GEMINI.md", "\n".join(lines))


if __name__ == "__main__":
    unittest.main()
