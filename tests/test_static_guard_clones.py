"""Focused unit tests for copy-paste / clone detection in static-guard."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "plugins" / "static-guard" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import clone_guard  # noqa: E402
import guard_models as models  # noqa: E402


def _block(prefix: str, count: int) -> str:
    return "\n".join(f"{prefix}_{idx} = process(item_{idx})" for idx in range(count))


class CloneGuardTests(unittest.TestCase):
    def test_detects_internal_duplicate_block_once(self) -> None:
        body = _block("val", 6)
        src = f"{body}\nsep = 0\n{body}\n"
        policy = models.StaticGuardPolicy(clone_min_lines=6)
        findings = clone_guard.check_clones("src/app.py", src, None, policy)
        self.assertEqual([(f.code, f.line) for f in findings], [("duplicate-block", 8)])

    def test_ignores_untouched_baseline_duplication(self) -> None:
        body = _block("val", 6)
        src = f"{body}\nsep = 1\n{body}\n"
        diff = "@@ -7,1 +7,1 @@\n-sep = 0\n+sep = 1\n"
        policy = models.StaticGuardPolicy(clone_min_lines=6)
        self.assertEqual(clone_guard.check_clones("src/app.py", src, diff, policy), ())

    def test_detects_cross_file_clone_with_peer_location(self) -> None:
        body = _block("step", 5)
        peer = f"header = 1\n{body}\n"
        cur = f"intro = 2\n{body}\n"
        policy = models.StaticGuardPolicy(clone_min_lines=5)
        findings = clone_guard.check_clones(
            "src/b.py", cur, None, policy, peer_sources={"src/a.py": peer}
        )
        self.assertEqual([f.code for f in findings], ["cross-file-clone"])
        self.assertIn("src/a.py:2", findings[0].message)

    def test_normalization_skips_blanks_comments_imports_and_delimiters(self) -> None:
        src = "\nimport os\nfrom sys import path\n# note\n{\n  x   =   1\n}\n"
        entries = clone_guard.normalize_code_lines(src, ".py")
        self.assertEqual(entries, [(6, "x = 1")])

    def test_skips_excluded_globs_and_non_source_suffixes(self) -> None:
        body = _block("val", 6)
        src = f"{body}\n{body}\n"
        policy = models.StaticGuardPolicy(clone_min_lines=6)
        self.assertEqual(
            clone_guard.check_clones("plugins/foo/lib/agent_kit_common.py", src, None, policy),
            (),
        )
        self.assertEqual(clone_guard.check_clones("docs/notes.md", src, None, policy), ())

    def test_load_policy_overrides_clone_min_lines(self) -> None:
        policy = models.load_policy({"static_guard": {"clone_min_lines": 8}})
        self.assertEqual(policy.clone_min_lines, 8)
        with self.assertRaises(ValueError):
            models.load_policy({"static_guard": {"clone_min_lines": 2}})


if __name__ == "__main__":
    unittest.main()
