#!/usr/bin/env python3
"""Read-only metrics-based candidate ranker for code-critique."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
import importlib
import json
from pathlib import Path
import subprocess
import sys
from types import ModuleType
from typing import Literal, cast


GitRunner = Callable[[list[str], Path], tuple[int, str, str]]
CritiqueMode = Literal["both", "ugly", "beautiful"]

_SOURCE_SUFFIXES = frozenset({".py", ".swift"})
_SKIP_DIRS = frozenset({"__pycache__", "node_modules", "build", "dist", "DerivedData"})
_TEST_DIRS = frozenset({"tests", "Tests", "UITests"})
_PLUGIN_SUBDIRS = (
    Path("plugins") / "complexity-guard" / "scripts",
    Path("plugins") / "static-guard" / "scripts",
    Path("lib"),
)


@dataclass(frozen=True, slots=True)
class FileMetricsSummary:
    """Combined complexity, clone, churn, and ranking scores for one source file."""

    path: str
    code_lines: int
    max_cc: int
    total_cc: int
    max_cognitive: int
    func_count: int
    clone_hits: int
    churn_commits: int
    hotspot_score: float
    clean_score: float


def parse_git_churn(log_output: str) -> dict[str, int]:
    """Count per-path commit appearances in `git log --format= --name-only` output."""
    counts: dict[str, int] = {}
    for line in log_output.splitlines():
        rel = line.strip().replace("\\", "/").removeprefix("./")
        if rel:
            counts[rel] = counts.get(rel, 0) + 1
    return counts


def score_candidate(
    *,
    code_lines: int,
    max_cc: int,
    max_cognitive: int,
    func_count: int,
    clone_hits: int,
    churn_commits: int,
) -> tuple[float, float]:
    """Compute (hotspot_score, clean_score) from file metrics and git churn."""
    base_hotspot = max_cc * 3.0 + max_cognitive * 2.0 + clone_hits * 12.0 + max(0, code_lines - 120) * 0.15
    hotspot = round(base_hotspot * (1.0 + min(churn_commits, 20) * 0.08), 1)
    if code_lines < 25 or func_count < 2:
        return hotspot, 0.0
    raw_clean = (
        100.0
        - max(0, max_cc - 3) * 8.0
        - max(0, max_cognitive - 4) * 5.0
        - clone_hits * 30.0
        - max(0, code_lines - 200) * 0.3
        + min(func_count, 8) * 1.5
    )
    return hotspot, max(0.0, round(raw_clean, 1))


def rank_candidates(
    items: Sequence[FileMetricsSummary], *, top: int = 5
) -> tuple[list[FileMetricsSummary], list[FileMetricsSummary]]:
    """Return top (hotspots, cleanest) candidate shortlists."""
    hotspots = sorted(
        (item for item in items if item.hotspot_score > 0),
        key=lambda i: (-i.hotspot_score, -i.max_cc, i.path),
    )[:top]
    cleanest = sorted(
        (item for item in items if item.clean_score > 0),
        key=lambda i: (-i.clean_score, i.max_cc, i.code_lines, i.path),
    )[:top]
    return hotspots, cleanest


def _format_table(title: str, rows: Sequence[FileMetricsSummary], attr: str) -> list[str]:
    lines = [f"## {title}", ""]
    if not rows:
        return [*lines, "(none)"]
    lines.extend(
        [
            "| File | Score | LOC | Max CC | Max Cog | Clones | Churn |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for row in rows:
        score = getattr(row, attr)
        lines.append(
            f"| `{row.path}` | {score:.1f} | {row.code_lines} | {row.max_cc} "
            + f"| {row.max_cognitive} | {row.clone_hits} | {row.churn_commits} |"
        )
    return lines


def format_markdown_report(
    hotspots: Sequence[FileMetricsSummary],
    cleanest: Sequence[FileMetricsSummary],
    *,
    scanned_count: int,
    mode: CritiqueMode = "both",
) -> str:
    """Format ranked hotspot and cleanest candidate tables as markdown."""
    sections = [f"# Code Critique Candidates ({scanned_count} files scanned)"]
    if mode in ("both", "ugly"):
        sections.extend(["", *_format_table("Hotspots (Ugly Candidates)", hotspots, "hotspot_score")])
    if mode in ("both", "beautiful"):
        sections.extend(["", *_format_table("Cleanest Modules (Beautiful Candidates)", cleanest, "clean_score")])
    return "\n".join(sections) + "\n"


def _is_test_rel(parts: tuple[str, ...], name: str) -> bool:
    if any(part in _TEST_DIRS for part in parts):
        return True
    return name.startswith("test_") or name.endswith(("_test.py", "Tests.swift", "Spec.swift", "Specs.swift"))


def _should_keep_file(path: Path, repo_root: Path, include_tests: bool) -> bool:
    if path.suffix.lower() not in _SOURCE_SUFFIXES or not path.is_file():
        return False
    parts = path.relative_to(repo_root).parts
    if any(part.startswith(".") or part in _SKIP_DIRS for part in parts):
        return False
    return include_tests or not _is_test_rel(parts, path.name)


def discover_source_files(
    repo_root: Path, *, scope: str | None = None, include_tests: bool = False
) -> list[Path]:
    """List visible Python and Swift source files under repo_root (or scope)."""
    base = repo_root / scope if scope else repo_root
    if not base.is_dir():
        return []
    return sorted(
        path for path in base.rglob("*") if _should_keep_file(path, repo_root, include_tests)
    )


def _default_git_runner(args: list[str], cwd: Path) -> tuple[int, str, str]:
    proc = subprocess.run(["git", *args], cwd=cwd, text=True, capture_output=True, check=False)
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def _ensure_plugin_paths(repo_root: Path) -> None:
    roots = (repo_root, *Path(__file__).resolve().parents, Path.home() / ".gemini" / "config")
    for root in roots:
        for sub in _PLUGIN_SUBDIRS:
            candidate = root / sub
            if candidate.is_dir() and str(candidate) not in sys.path:
                sys.path.insert(0, str(candidate))


def collect_git_churn(
    repo_root: Path, *, commits: int = 100, git_runner: GitRunner | None = None
) -> dict[str, int]:
    """Collect per-file commit churn over the most recent commits."""
    runner = git_runner or _default_git_runner
    code, stdout, _ = runner(
        ["-c", "core.quotepath=false", "log", "--format=", "--name-only", f"-n{commits}"],
        repo_root,
    )
    return parse_git_churn(stdout) if code == 0 else {}


def _analyze_complexity(
    path: Path, source: str, py_mod: object, swift_mod: object
) -> tuple[int, int, int, int, int] | None:
    fn_name = "analyze_python_source" if path.suffix.lower() == ".py" else "analyze_swift_source"
    mod = py_mod if path.suffix.lower() == ".py" else swift_mod
    analyzer = getattr(mod, fn_name)
    metrics = analyzer(source) if path.suffix.lower() == ".py" else analyzer(source, filename=path.name)
    if metrics is None:
        return None
    funcs = tuple(cast(Sequence[object], getattr(metrics, "functions", ())))
    max_cc = max((int(getattr(f, "cyclomatic", 0)) for f in funcs), default=0)
    max_cog = max((int(getattr(f, "cognitive", 0) or 0) for f in funcs), default=0)
    return int(getattr(metrics, "code_lines", 0)), max_cc, int(getattr(metrics, "total_cyclomatic", 0)), max_cog, len(funcs)


def _count_clones(
    rel: str, source: str, sources_by_rel: Mapping[str, str], clone_mod: ModuleType, policy: object
) -> int:
    findings = cast(Sequence[object], clone_mod.check_clones(rel, source, None, policy, peer_sources=sources_by_rel))
    return len(findings)


def _read_sources(repo_root: Path, files: Sequence[Path]) -> dict[str, str]:
    out: dict[str, str] = {}
    for path in files:
        try:
            out[path.relative_to(repo_root).as_posix()] = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
    return out


def scan_repository(
    repo_root: Path,
    *,
    scope: str | None = None,
    include_tests: bool = False,
    commits: int = 100,
    git_runner: GitRunner | None = None,
) -> list[FileMetricsSummary]:
    """Scan repository source files using complexity-guard, clone_guard, and git churn."""
    _ensure_plugin_paths(repo_root)
    py_mod = importlib.import_module("python_complexity")
    swift_mod = importlib.import_module("swift_complexity")
    clone_mod = importlib.import_module("clone_guard")
    policy_cls = cast(Callable[[], object], importlib.import_module("guard_models").StaticGuardPolicy)
    policy = policy_cls()

    sources = _read_sources(repo_root, discover_source_files(repo_root, scope=scope, include_tests=include_tests))
    churn = collect_git_churn(repo_root, commits=commits, git_runner=git_runner)
    summaries: list[FileMetricsSummary] = []
    for rel, source in sources.items():
        stats = _analyze_complexity(repo_root / rel, source, py_mod, swift_mod)
        if stats is None:
            continue
        code_lines, max_cc, total_cc, max_cog, func_count = stats
        clone_hits = _count_clones(rel, source, sources, clone_mod, policy)
        file_churn = churn.get(rel, 0)
        hotspot, clean = score_candidate(
            code_lines=code_lines, max_cc=max_cc, max_cognitive=max_cog,
            func_count=func_count, clone_hits=clone_hits, churn_commits=file_churn,
        )
        summaries.append(
            FileMetricsSummary(rel, code_lines, max_cc, total_cc, max_cog, func_count, clone_hits, file_churn, hotspot, clean)
        )
    return summaries


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Rank code-critique hotspot and clean candidates.")
    _ = parser.add_argument("--repo", type=Path, default=Path.cwd(), help="Repository root.")
    _ = parser.add_argument("--scope", default=None, help="Optional subdirectory relative to repo.")
    _ = parser.add_argument("--mode", choices=("both", "ugly", "beautiful"), default="both")
    _ = parser.add_argument("--top", type=int, default=5, help="Max candidates per list.")
    _ = parser.add_argument("--commits", type=int, default=100, help="Git history window for churn.")
    _ = parser.add_argument("--include-tests", action="store_true", help="Include test files.")
    _ = parser.add_argument("--json", dest="as_json", action="store_true", help="Emit JSON output.")
    return parser


def main(argv: Sequence[str] | None = None, *, git_runner: GitRunner | None = None) -> int:
    """CLI entry point."""
    ns: dict[str, object] = vars(_build_parser().parse_args(list(argv) if argv is not None else None))
    repo = cast(Path, ns["repo"]).expanduser().resolve()
    if not repo.is_dir():
        print(f"ERROR: Repository directory not found: {repo}", file=sys.stderr)
        return 1
    mode = cast(CritiqueMode, ns["mode"])
    items = scan_repository(
        repo,
        scope=cast(str | None, ns["scope"]),
        include_tests=bool(ns["include_tests"]),
        commits=int(cast(int, ns["commits"])),
        git_runner=git_runner,
    )
    hotspots, cleanest = rank_candidates(items, top=max(1, int(cast(int, ns["top"]))))
    if ns["as_json"]:
        print(json.dumps({"scanned_count": len(items), "hotspots": [asdict(i) for i in hotspots], "cleanest": [asdict(i) for i in cleanest]}, indent=2))
    else:
        print(format_markdown_report(hotspots, cleanest, scanned_count=len(items), mode=mode), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
