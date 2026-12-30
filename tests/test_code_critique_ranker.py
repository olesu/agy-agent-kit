"""Single-behavior unit tests for skills/code-critique/scripts/rank_candidates.py."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
from types import ModuleType
from typing import cast
import unittest


RANKER_PATH = Path(__file__).resolve().parents[1] / "skills" / "code-critique" / "scripts" / "rank_candidates.py"


def _load_ranker() -> ModuleType:
    spec = importlib.util.spec_from_file_location("code_critique_ranker", RANKER_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load {RANKER_PATH}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


ranker = _load_ranker()


def _make_summary(
    path: str,
    *,
    code_lines: int = 40,
    max_cc: int = 2,
    hotspot: float = 10.0,
    clean: float = 80.0,
) -> object:
    return ranker.FileMetricsSummary(
        path=path,
        code_lines=code_lines,
        max_cc=max_cc,
        total_cc=max_cc * 2,
        max_cognitive=1,
        func_count=3,
        clone_hits=0,
        churn_commits=1,
        hotspot_score=hotspot,
        clean_score=clean,
    )


class RankCandidatesTests(unittest.TestCase):
    def test_parse_git_churn_counts_normalized_paths(self) -> None:
        raw = "./src/a.py\nsrc\\b.py\nsrc/a.py\n\nsrc/a.py\n"
        self.assertEqual(ranker.parse_git_churn(raw), {"src/a.py": 3, "src/b.py": 1})

    def test_score_candidate_assigns_zero_clean_score_to_tiny_files(self) -> None:
        hotspot, clean = ranker.score_candidate(
            code_lines=10, max_cc=1, max_cognitive=0, func_count=1, clone_hits=0, churn_commits=0
        )
        self.assertGreater(hotspot, 0.0)
        self.assertEqual(clean, 0.0)

    def test_rank_candidates_orders_hotspots_above_clean_modules(self) -> None:
        ugly = _make_summary("ugly.py", max_cc=12, hotspot=90.0, clean=10.0)
        nice = _make_summary("nice.py", max_cc=2, hotspot=8.0, clean=99.0)
        hotspots, cleanest = ranker.rank_candidates([nice, ugly], top=1)
        self.assertEqual([hotspots[0].path], ["ugly.py"])
        self.assertEqual([cleanest[0].path], ["nice.py"])

    def test_format_markdown_report_respects_mode_filter(self) -> None:
        item = _make_summary("mod.py", hotspot=25.0, clean=75.0)
        ugly_only = ranker.format_markdown_report([item], [item], scanned_count=1, mode="ugly")
        self.assertIn("Hotspots", ugly_only)
        self.assertNotIn("Cleanest Modules", ugly_only)

        clean_only = ranker.format_markdown_report([item], [item], scanned_count=1, mode="beautiful")
        self.assertIn("Cleanest Modules", clean_only)
        self.assertNotIn("Hotspots", clean_only)

    def test_discover_source_files_skips_tests_and_hidden_dirs_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for rel in ("src/app.py", "tests/test_app.py", ".hidden/skip.py", "src/utils.swift"):
                target = root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                _ = target.write_text("", encoding="utf-8")
            found = [p.relative_to(root).as_posix() for p in ranker.discover_source_files(root)]
            self.assertEqual(found, ["src/app.py", "src/utils.swift"])

    def test_scan_repository_ranks_complex_duplicated_churned_file_as_top_hotspot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            src = repo / "src"
            src.mkdir()
            clean_lines = [
                "def add(a: int, b: int) -> int:",
                "    return a + b",
                "def sub(a: int, b: int) -> int:",
                "    return a - b",
                "def mul(a: int, b: int) -> int:",
                "    return a * b",
                "def div(a: int, b: int) -> float:",
                "    return a / b",
                "def neg(a: int) -> int:",
                "    return -a",
                "def square(a: int) -> int:",
                "    return a * a",
                "def cube(a: int) -> int:",
                "    return a * a * a",
                "def double(a: int) -> int:",
                "    return a * 2",
                "def halve(a: int) -> float:",
                "    return a / 2",
                "def clamp_low(a: int, low: int) -> int:",
                "    return low if a < low else a",
                "def clamp_high(a: int, high: int) -> int:",
                "    return high if a > high else a",
                "def is_even(a: int) -> bool:",
                "    return a % 2 == 0",
                "def is_odd(a: int) -> bool:",
                "    return a % 2 == 1",
            ]
            _ = (src / "clean.py").write_text("\n".join(clean_lines) + "\n", encoding="utf-8")
            dup_block = [f"        total += {i}" for i in range(13)]
            messy = "\n".join(
                [
                    "def complex_fn(x: int) -> int:",
                    "    total = 0",
                    "    if x > 0:",
                    *dup_block,
                    "    if x < 0:",
                    *dup_block,
                    "    return total",
                    "",
                ]
            )
            _ = (src / "messy.py").write_text(messy, encoding="utf-8")
            def _messy_git(_args: list[str], _cwd: Path) -> tuple[int, str, str]:
                return (0, "src/messy.py\nsrc/messy.py\n", "")

            items = ranker.scan_repository(
                repo,
                git_runner=_messy_git,
            )
            hotspots, cleanest = ranker.rank_candidates(items, top=2)
            self.assertEqual(hotspots[0].path, "src/messy.py")
            self.assertGreaterEqual(hotspots[0].clone_hits, 1)
            self.assertEqual(cleanest[0].path, "src/clean.py")

    def test_cli_json_output_and_executable_script_hygiene(self) -> None:
        first_line = RANKER_PATH.read_text(encoding="utf-8").splitlines()[0]
        self.assertEqual(first_line, "#!/usr/bin/env python3")
        self.assertEqual(stat.S_IMODE(os.stat(RANKER_PATH).st_mode) & 0o111, 0o111)
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _ = (repo / "mod.py").write_text("def a() -> int:\n    return 1\n", encoding="utf-8")
            buf = io.StringIO()
            def _empty_git(_args: list[str], _cwd: Path) -> tuple[int, str, str]:
                return (0, "", "")

            with contextlib.redirect_stdout(buf):
                code = ranker.main(
                    ["--repo", str(repo), "--json"],
                    git_runner=_empty_git,
                )
            self.assertEqual(code, 0)
            payload = cast(dict[str, object], json.loads(buf.getvalue()))
            self.assertEqual(payload["scanned_count"], 1)


if __name__ == "__main__":
    unittest.main()
