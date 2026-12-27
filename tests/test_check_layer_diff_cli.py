"""Focused unit tests for check_layer_diff.py CLI flags and staged alias."""

from __future__ import annotations

import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]
LIB_DIR = REPO_ROOT / "lib"
SCRIPTS_DIR = (
    REPO_ROOT
    / "plugins"
    / "atdd-kit"
    / "skills"
    / "implement-spec"
    / "scripts"
)
sys.path.insert(0, str(LIB_DIR))
sys.path.insert(0, str(SCRIPTS_DIR))

import check_layer_diff  # noqa: E402


class CheckLayerDiffCliTests(unittest.TestCase):
    def test_parse_args_defaults_staged_to_false(self) -> None:
        self.assertFalse(check_layer_diff.parse_args([]).staged)

    def test_parse_args_accepts_staged_flag(self) -> None:
        self.assertTrue(check_layer_diff.parse_args(["--staged"]).staged)

    def test_parse_args_accepts_staged_only_alias(self) -> None:
        self.assertTrue(check_layer_diff.parse_args(["--staged-only"]).staged)

    def test_main_forwards_staged_only_to_cached_git_diff(self) -> None:
        calls: list[list[str]] = []

        def fake_git(args: list[str], cwd: Path) -> tuple[int, str, str]:
            _ = cwd
            calls.append(args)
            return (0, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = check_layer_diff.main(
                    [
                        "--repo",
                        str(repo),
                        "--mode",
                        "vertical",
                        "--staged-only",
                    ],
                    git_runner=fake_git,
                )

        self.assertEqual(code, 0)
        self.assertIn("Scope: staged index", out.getvalue())
        self.assertEqual(
            calls,
            [
                [
                    "-c",
                    "core.quotepath=false",
                    "diff",
                    "--cached",
                    "--no-renames",
                    "--name-only",
                ]
            ],
        )


if __name__ == "__main__":
    unittest.main()
