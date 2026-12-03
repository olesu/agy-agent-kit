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


def main() -> int:
    """Run all repository verification checks."""
    markdownlint_bin = shutil.which("markdownlint-cli2") or "/opt/homebrew/bin/markdownlint-cli2"
    steps = [
        (
            "Python unit tests",
            [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-v"],
        ),
        (
            "Markdown lint",
            [markdownlint_bin, "**/*.md"],
        ),
        (
            "Antigravity plugin validation",
            ["agy", "plugin", "validate", "--strict", "plugins/atdd-kit"],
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
