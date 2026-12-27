#!/usr/bin/env python3
"""Run unit tests, markdownlint, and strict Antigravity plugin validation."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import sys


REPO_ROOT = Path(__file__).resolve().parents[1]


def run_step(label: str, cmd: list[str], cwd: Path = REPO_ROOT) -> int:
    """Run a verification step and stream its output."""
    print(f"==> {label}: {' '.join(cmd)}")
    proc = subprocess.run(cmd, cwd=cwd, text=True, check=False)
    if proc.returncode != 0:
        print(f"FAILED ({proc.returncode}): {label}", file=sys.stderr)
    return proc.returncode


def _resolve_tool(name: str, fallback: str) -> str:
    return shutil.which(name) or fallback


def main() -> int:
    """Run all repository verification checks."""
    markdownlint_bin = _resolve_tool("markdownlint-cli2", "/opt/homebrew/bin/markdownlint-cli2")
    ruff_bin = _resolve_tool("ruff", "/opt/homebrew/bin/ruff")
    pyright_bin = _resolve_tool("pyright", "/opt/homebrew/bin/pyright")
    plugin_dirs = sorted(
        entry
        for entry in (REPO_ROOT / "plugins").iterdir()
        if entry.is_dir() and (entry / "plugin.json").is_file()
    )
    steps = [
        (
            "Ruff lint",
            [ruff_bin, "check", "."],
        ),
        (
            "Pyright type check",
            [pyright_bin],
        ),
        (
            "Python unit tests",
            [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-t", ".", "-v"],
        ),
        (
            "Complexity guard (changed files)",
            [
                sys.executable,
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
                sys.executable,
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
                sys.executable,
                "-B",
                "plugins/static-guard/scripts/static_guard_hook.py",
                "--check-import-boundaries",
                "--repo",
                ".",
            ],
        ),
        (
            "Markdown lint",
            [markdownlint_bin, "**/*.md"],
        ),
        *(
            (
                f"Antigravity plugin validation ({plugin_dir.name})",
                ["agy", "plugin", "validate", "--strict", f"plugins/{plugin_dir.name}"],
            )
            for plugin_dir in plugin_dirs
        ),
    ]

    for label, cmd in steps:
        code = run_step(label, cmd)
        if code != 0:
            return code

    print("\nAll agent-kit verification checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
