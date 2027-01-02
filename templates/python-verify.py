#!/usr/bin/env python3
"""Starter verification script for Python Hexagonal / ATDD repositories."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tomllib
from typing import cast

sys.dont_write_bytecode = True

CommandRunner = Callable[[Sequence[str], Path], subprocess.CompletedProcess[str]]
WhichFn = Callable[[str], str | None]

_PROJECT_PATH_KEYS: tuple[str, ...] = (
    "specs_dir",
    "dsl_dir",
    "driver_dir",
    "steps_dir",
    "doubles_dir",
    "sources_dir",
    "e2e_dir",
)
_PLUGIN_ROOT = Path.home() / ".gemini" / "config" / "plugins"
_DEFAULT_LAYER_DIFF_GATE = (
    _PLUGIN_ROOT / "atdd-kit/skills/implement-spec/scripts/check_layer_diff.py"
)
_DEFAULT_COMPLEXITY_GUARD = _PLUGIN_ROOT / "complexity-guard/scripts/complexity_guard_hook.py"
_DEFAULT_STATIC_GUARD = _PLUGIN_ROOT / "static-guard/scripts/static_guard_hook.py"
_UNITTEST_ZERO_RE = re.compile(r"\bRan 0 tests\b")


@dataclass(frozen=True, slots=True)
class VerifyConfig:
    """Resolved CLI flags and plugin paths for one verification run."""

    fast: bool
    target: str | None
    test_filter: str | None
    verbose: bool
    mode: str | None
    allow_protected: tuple[str, ...]
    repo_root: Path
    layer_diff_gate: Path
    complexity_guard: Path
    static_guard: Path


def _default_runner(cmd: Sequence[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(list(cmd), cwd=cwd, text=True, capture_output=True, check=False)


def _format_output(proc: subprocess.CompletedProcess[str]) -> str:
    return "\n".join(filter(None, (proc.stdout.rstrip("\n"), proc.stderr.rstrip("\n"))))


def run_step(
    label: str,
    cmd: Sequence[str],
    *,
    cwd: Path,
    verbose: bool,
    runner: CommandRunner,
) -> subprocess.CompletedProcess[str]:
    """Run a verification command and print concise status output."""
    proc = runner(cmd, cwd)
    output = _format_output(proc)
    if proc.returncode != 0:
        print(f"FAIL: {label} (exit {proc.returncode})", file=sys.stderr)
        if output:
            print(output, file=sys.stderr)
        return proc
    if verbose and output:
        print(output)
    print(f"OK: {label}")
    return proc


def _fallback_file(fallback: str | None) -> str | None:
    if fallback and Path(fallback).is_file():
        return fallback
    return None


def _resolve_tool(
    name: str, repo_root: Path, which: WhichFn, fallback: str | None = None
) -> str | None:
    venv_bin = repo_root / ".venv" / "bin" / name
    if venv_bin.is_file() and os.access(venv_bin, os.X_OK):
        return str(venv_bin)
    return which(name) or _fallback_file(fallback)


def _plugin_script_path(env: Mapping[str, str], var: str, default: Path) -> Path:
    raw = env.get(var, "").strip()
    return Path(raw).expanduser() if raw else default


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Verify Python lint, types, docs, ATDD boundaries, and tests."
    )
    parser.add_argument(
        "--fast", action="store_true", help="Skip pyright, pylint, and tests/e2e."
    )
    parser.add_argument("--target", default=None, help="Test path or tests/<name> shorthand.")
    parser.add_argument("--filter", dest="test_filter", default=None, help="Test -k filter.")
    parser.add_argument("--verbose", action="store_true", help="Show output for passing steps.")
    parser.add_argument(
        "--mode", default=None, help="ATDD Layer-Diff mode (defaults to ATDD_MODE)."
    )
    parser.add_argument(
        "--allow-protected",
        action="append",
        default=[],
        help="Explicitly approved protected path/glob (repeatable; requires --mode).",
    )
    return parser


def parse_args(
    argv: Sequence[str] | None, *, env: Mapping[str, str], repo_root: Path
) -> VerifyConfig:
    """Parse CLI arguments and environment overrides into VerifyConfig."""
    parsed = _build_parser().parse_args(argv)
    mode = (parsed.mode or env.get("ATDD_MODE", "")).strip() or None
    allow_protected = tuple(parsed.allow_protected)
    if allow_protected and mode is None:
        print("ERROR: --allow-protected requires --mode", file=sys.stderr)
        raise SystemExit(2)
    return VerifyConfig(
        fast=parsed.fast,
        target=parsed.target,
        test_filter=parsed.test_filter,
        verbose=parsed.verbose,
        mode=mode,
        allow_protected=allow_protected,
        repo_root=repo_root,
        layer_diff_gate=_plugin_script_path(env, "LAYER_DIFF_GATE", _DEFAULT_LAYER_DIFF_GATE),
        complexity_guard=_plugin_script_path(env, "COMPLEXITY_GUARD", _DEFAULT_COMPLEXITY_GUARD),
        static_guard=_plugin_script_path(env, "STATIC_GUARD", _DEFAULT_STATIC_GUARD),
    )


def verify_project_paths(repo_root: Path) -> int:
    """Validate that configured directories in .agents/project.json exist."""
    project_json = repo_root / ".agents" / "project.json"
    if not project_json.is_file():
        return 0
    try:
        data = json.loads(project_json.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: failed to read {project_json}: {exc}", file=sys.stderr)
        return 1
    if not isinstance(data, Mapping):
        print(f"ERROR: {project_json} must be a JSON object", file=sys.stderr)
        return 1
    for key in _PROJECT_PATH_KEYS:
        raw = cast(Mapping[str, object], data).get(key)
        if isinstance(raw, str) and not (repo_root / raw.strip()).is_dir():
            print(f"ERROR: .agents/project.json {key} '{raw}' does not exist", file=sys.stderr)
            return 1
    print("OK: project paths")
    return 0


def _resolve_target_path(repo_root: Path, target: str) -> str:
    if (repo_root / target).exists():
        return target
    nested = f"tests/{target}"
    if (repo_root / nested).exists():
        return nested
    return target


def _build_pytest_cmd(
    repo_root: Path, pytest_bin: str, resolved_target: str | None, *, fast: bool
) -> list[str]:
    cmd = [pytest_bin, "-q"]
    if resolved_target:
        cmd.append(resolved_target)
    elif fast and (repo_root / "tests" / "e2e").is_dir():
        cmd.append("--ignore=tests/e2e")
    return cmd


def build_test_command(
    repo_root: Path,
    *,
    fast: bool,
    target: str | None,
    test_filter: str | None,
    which: WhichFn,
    python_exe: str = sys.executable,
) -> tuple[str, list[str]]:
    """Build either a pytest command or a unittest discovery fallback."""
    pytest_bin = _resolve_tool("pytest", repo_root, which)
    resolved_target = _resolve_target_path(repo_root, target) if target else None
    if pytest_bin:
        kind, cmd = "pytest", _build_pytest_cmd(repo_root, pytest_bin, resolved_target, fast=fast)
    else:
        kind = "unittest"
        cmd = [
            python_exe,
            "-B",
            "-m",
            "unittest",
            "discover",
            "-s",
            resolved_target or "tests",
        ]
    if test_filter:
        cmd.extend(["-k", test_filter])
    return kind, cmd


def run_python_tests(cfg: VerifyConfig, *, which: WhichFn, runner: CommandRunner) -> int:
    """Run pytest or unittest and fail if zero tests were executed."""
    kind, cmd = build_test_command(
        cfg.repo_root, fast=cfg.fast, target=cfg.target, test_filter=cfg.test_filter, which=which
    )
    proc = run_step(f"{kind} tests", cmd, cwd=cfg.repo_root, verbose=cfg.verbose, runner=runner)
    output = _format_output(proc)
    zero_tests = (
        kind == "pytest" and (proc.returncode == 5 or "no tests ran" in output.lower())
    ) or (kind == "unittest" and bool(_UNITTEST_ZERO_RE.search(output)))
    if zero_tests:
        print(f"ERROR: {kind} executed 0 tests", file=sys.stderr)
        return proc.returncode or 1
    return proc.returncode


def _pylint_args(repo_root: Path) -> list[str] | None:
    try:
        data = tomllib.loads((repo_root / "pyproject.toml").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return None
    tool = data.get("tool")
    if isinstance(tool, Mapping) and cast(Mapping[str, object], tool).get("pylint"):
        return ["--recursive=y", "src" if (repo_root / "src").is_dir() else "."]
    return None


def _run_optional_tool(
    label: str,
    bin_name: str,
    args: Sequence[str] | None,
    cfg: VerifyConfig,
    *,
    which: WhichFn,
    runner: CommandRunner,
    fallback: str | None = None,
) -> int:
    if args is None:
        return 0
    binary = _resolve_tool(bin_name, cfg.repo_root, which, fallback=fallback)
    if binary is None:
        print(f"SKIP: {label} (not installed)")
        return 0
    proc = run_step(
        label,
        [binary, *args],
        cwd=cfg.repo_root,
        verbose=cfg.verbose,
        runner=runner,
    )
    return proc.returncode


def _run_optional_plugin(
    label: str,
    script: Path,
    args: Sequence[str],
    cfg: VerifyConfig,
    *,
    runner: CommandRunner,
) -> int:
    if not script.is_file():
        print(f"SKIP: {label} (not installed: {script})")
        return 0
    cmd = [sys.executable, "-B", str(script), *args]
    return run_step(label, cmd, cwd=cfg.repo_root, verbose=cfg.verbose, runner=runner).returncode


def _run_layer_diff(cfg: VerifyConfig, *, runner: CommandRunner) -> int:
    if cfg.mode is None:
        return 0
    if not cfg.layer_diff_gate.is_file():
        print(f"ERROR: Layer-Diff Gate script not found: {cfg.layer_diff_gate}", file=sys.stderr)
        return 1
    cmd = [sys.executable, "-B", str(cfg.layer_diff_gate), "--mode", cfg.mode, "--repo", "."]
    for pattern in cfg.allow_protected:
        cmd.extend(["--allow-protected", pattern])
    return run_step(
        f"layer-diff gate ({cfg.mode})", cmd, cwd=cfg.repo_root, verbose=cfg.verbose, runner=runner
    ).returncode


def _build_checks(
    cfg: VerifyConfig,
    *,
    which: WhichFn,
    runner: CommandRunner,
) -> list[Callable[[], int]]:
    checks: list[Callable[[], int]] = [
        lambda: _run_optional_tool("ruff", "ruff", ["check", "."], cfg, which=which, runner=runner),
    ]
    if not cfg.fast:
        checks.extend(
            [
                lambda: _run_optional_tool(
                    "pyright", "pyright", [], cfg, which=which, runner=runner
                ),
                lambda: _run_optional_tool(
                    "pylint",
                    "pylint",
                    _pylint_args(cfg.repo_root),
                    cfg,
                    which=which,
                    runner=runner,
                ),
            ]
        )
    checks.extend(
        [
            lambda: _run_optional_tool(
                "markdownlint",
                "markdownlint-cli2",
                ["**/*.md"],
                cfg,
                which=which,
                runner=runner,
                fallback="/opt/homebrew/bin/markdownlint-cli2",
            ),
            lambda: verify_project_paths(cfg.repo_root),
            lambda: _run_layer_diff(cfg, runner=runner),
            lambda: _run_optional_plugin(
                "complexity guard (changed files)",
                cfg.complexity_guard,
                ["--check-changed", "--repo", "."],
                cfg,
                runner=runner,
            ),
            lambda: _run_optional_plugin(
                "static guard (changed files)",
                cfg.static_guard,
                ["--check-changed", "--repo", "."],
                cfg,
                runner=runner,
            ),
            lambda: _run_optional_plugin(
                "static guard (import boundaries)",
                cfg.static_guard,
                ["--check-import-boundaries", "--repo", "."],
                cfg,
                runner=runner,
            ),
            lambda: run_python_tests(cfg, which=which, runner=runner),
        ]
    )
    return checks


def main(
    argv: Sequence[str] | None = None,
    *,
    runner: CommandRunner = _default_runner,
    which: WhichFn = shutil.which,
    env: Mapping[str, str] | None = None,
    repo_root: Path | None = None,
) -> int:
    """Execute all configured Python ATDD verification steps."""
    active_env = env if env is not None else os.environ
    root = repo_root if repo_root is not None else Path.cwd()
    cfg = parse_args(argv, env=active_env, repo_root=root)

    for step in _build_checks(cfg, which=which, runner=runner):
        code = step()
        if code != 0:
            return code
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
