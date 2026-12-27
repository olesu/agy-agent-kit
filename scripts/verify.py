#!/usr/bin/env python3
"""Run lint, type checks, unit tests, guards, markdownlint, and plugin validation."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence
from pathlib import Path
import re
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True

REPO_ROOT = Path(__file__).resolve().parents[1]
ZERO_TESTS_RE = re.compile(r"\bRan 0 tests\b")

CommandRunner = Callable[[Sequence[str], Path], subprocess.CompletedProcess[str]]
WhichFn = Callable[[str], str | None]


def _execute_cmd(cmd: Sequence[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(cmd),
        cwd=cwd,
        text=True,
        capture_output=True,
        check=False,
    )


def _combined_output(proc: subprocess.CompletedProcess[str]) -> str:
    chunks = [chunk.rstrip("\n") for chunk in (proc.stdout, proc.stderr) if chunk]
    return "\n".join(chunks)


def run_step(
    label: str,
    cmd: Sequence[str],
    *,
    cwd: Path = REPO_ROOT,
    verbose: bool = False,
    runner: CommandRunner = _execute_cmd,
) -> subprocess.CompletedProcess[str]:
    """Execute one verification step with quiet OK output unless verbose or failed."""
    proc = runner(cmd, cwd)
    output = _combined_output(proc)
    if proc.returncode != 0:
        print(f"FAIL: {label} (exit {proc.returncode})", file=sys.stderr)
        if output:
            print(output, file=sys.stderr)
        return proc
    if verbose and output:
        print(output)
    print(f"OK: {label}")
    return proc


def _resolve_tool(name: str, fallback: str, *, which: WhichFn = shutil.which) -> str:
    return which(name) or fallback


def _discover_plugins(repo_root: Path) -> list[Path]:
    plugins_dir = repo_root / "plugins"
    if not plugins_dir.is_dir():
        return []
    return sorted(
        item
        for item in plugins_dir.iterdir()
        if item.is_dir() and (item / "plugin.json").is_file()
    )


def build_steps(
    repo_root: Path,
    *,
    verbose: bool = False,
    which: WhichFn = shutil.which,
    python_exe: str = sys.executable,
) -> list[tuple[str, list[str]]]:
    """Assemble the ordered list of repository verification commands."""
    ruff_bin = _resolve_tool("ruff", "/opt/homebrew/bin/ruff", which=which)
    pyright_bin = _resolve_tool("pyright", "/opt/homebrew/bin/pyright", which=which)
    markdownlint_bin = _resolve_tool(
        "markdownlint-cli2", "/opt/homebrew/bin/markdownlint-cli2", which=which
    )
    unittest_cmd = [
        python_exe,
        "-B",
        "-m",
        "unittest",
        "discover",
        "-s",
        "tests",
        "-t",
        ".",
    ]
    if verbose:
        unittest_cmd.append("-v")

    steps: list[tuple[str, list[str]]] = [
        ("Ruff lint", [ruff_bin, "check", "."]),
        ("Pyright type check", [pyright_bin]),
        ("Python unit tests", unittest_cmd),
        (
            "Complexity guard (changed files)",
            [
                python_exe,
                "-B",
                "plugins/complexity-guard/scripts/complexity_guard_hook.py",
                "--check-changed",
                "--repo",
                ".",
            ],
        ),
        (
            "Static guard (changed files)",
            [
                python_exe,
                "-B",
                "plugins/static-guard/scripts/static_guard_hook.py",
                "--check-changed",
                "--repo",
                ".",
            ],
        ),
        (
            "Static guard (import boundaries)",
            [
                python_exe,
                "-B",
                "plugins/static-guard/scripts/static_guard_hook.py",
                "--check-import-boundaries",
                "--repo",
                ".",
            ],
        ),
        ("Markdown lint", [markdownlint_bin, "**/*.md"]),
    ]
    for plugin_dir in _discover_plugins(repo_root):
        steps.append(
            (
                f"Antigravity plugin validation ({plugin_dir.name})",
                ["agy", "plugin", "validate", "--strict", f"plugins/{plugin_dir.name}"],
            )
        )
    return steps


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI options for repository verification."""
    parser = argparse.ArgumentParser(
        description="Run agent-kit lint, type checks, tests, guards, and plugin validation."
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Show full output from passing checks and pass -v to unittest.",
    )
    return parser.parse_args(list(argv) if argv is not None else None)


def main(
    argv: Sequence[str] | None = None,
    *,
    runner: CommandRunner = _execute_cmd,
    which: WhichFn = shutil.which,
    repo_root: Path = REPO_ROOT,
) -> int:
    """Run all repository verification checks."""
    args = parse_args(argv)
    for label, cmd in build_steps(repo_root, verbose=args.verbose, which=which):
        proc = run_step(label, cmd, cwd=repo_root, verbose=args.verbose, runner=runner)
        if proc.returncode != 0:
            return proc.returncode
        if label == "Python unit tests" and ZERO_TESTS_RE.search(_combined_output(proc)):
            print("ERROR: unittest executed 0 tests", file=sys.stderr)
            return 1

    print("All agent-kit verification checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
