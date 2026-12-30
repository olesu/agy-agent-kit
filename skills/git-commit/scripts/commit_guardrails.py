"""Message, path, and complexity-guard validation helpers for git_commit."""

from __future__ import annotations

from collections.abc import Callable
from fnmatch import fnmatch
from pathlib import Path
import re
import subprocess
import sys
from typing import Any, cast

from agent_kit_common import load_repo_config


CONVENTIONAL_COMMIT_RE = re.compile(
    r"^(feat|fix|refactor|test|chore|docs|style|perf|build|ci)"
    + r"(\([a-z0-9][a-z0-9._/-]*\))?!?: .+"
)

BLOCKED_PATH_TOKENS = {".", "./", "-A", "--all"}
BLOCKED_PATH_PARTS = {"__pycache__", ".DS_Store"}
BLOCKED_SUFFIXES = (".pyc", ".pyo")
COMPLEXITY_SOURCE_SUFFIXES = frozenset({".py", ".swift"})
BINARY_SUFFIXES = frozenset(
    {
        ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".zip", ".gz",
        ".tar", ".pyc", ".pyo", ".so", ".dylib", ".o", ".a", ".sqlite", ".db",
        ".woff", ".woff2", ".ttf",
    }
)
_COMPLEXITY_REL = Path("plugins") / "complexity-guard" / "scripts" / "complexity_guard_hook.py"
_STATIC_REL = Path("plugins") / "static-guard" / "scripts" / "static_guard_hook.py"

ComplexityChecker = Callable[[Path, list[str]], list[str]]
ScriptResolver = Callable[[Path], Path | None]


def validate_commit_message(subject: str) -> str | None:
    """Validate Conventional Commit single-line subject format and length."""
    stripped = subject.strip()
    if not stripped:
        return "Commit subject cannot be empty."
    if "\n" in stripped or "\r" in stripped:
        return "Commit subject must be a single line (use --body for details)."
    if len(stripped) > 100:
        return f"Commit subject exceeds 100 characters ({len(stripped)})."
    if not CONVENTIONAL_COMMIT_RE.match(stripped):
        return (
            "Commit subject must follow Conventional Commits, e.g. "
            "'feat(scope): summary' or 'chore: summary'."
        )
    return None


def _append_non_empty(target: list[str], items: object) -> None:
    if not isinstance(items, list):
        return
    for item in cast(list[object], items):
        if isinstance(item, str) and item.strip():
            target.append(item.strip())


def normalize_blocked_globs(
    repo_root: Path, extra_globs: list[str] | None = None
) -> list[str]:
    """Combine repo-configured blocked_commit_globs with CLI overrides."""
    globs: list[str] = []
    config = load_repo_config(repo_root)
    _append_non_empty(globs, config.get("blocked_commit_globs", []))
    _append_non_empty(globs, extra_globs)
    return globs


def _match_blocked_glob(path: Path, globs: list[str]) -> str | None:
    normalized = path.as_posix()
    for pattern in globs:
        if fnmatch(path.name, pattern) or fnmatch(normalized, pattern):
            return pattern
    return None


def _validate_single_path(raw: str, globs: list[str]) -> list[str]:
    if raw in BLOCKED_PATH_TOKENS or raw.startswith("-"):
        return [f"Disallowed path argument '{raw}': pass explicit file paths."]
    errors: list[str] = []
    path = Path(raw)
    if any(part in BLOCKED_PATH_PARTS for part in path.parts):
        errors.append(f"Blocked cache/system artifact path: '{raw}'")
    if path.suffix in BLOCKED_SUFFIXES:
        errors.append(f"Blocked Python bytecode file: '{raw}'")
    pattern = _match_blocked_glob(path, globs)
    if pattern is not None:
        errors.append(
            f"Blocked path '{raw}' matching blocked_commit_globs pattern '{pattern}'."
        )
    return errors


def validate_paths(
    paths: list[str], *, blocked_globs: list[str] | None = None
) -> list[str]:
    """Validate explicit paths against wildcard tokens, cache artifacts, and blocked globs."""
    if not paths:
        return ["At least one explicit file path must be provided after '--'."]
    globs = blocked_globs or []
    errors: list[str] = []
    for raw in paths:
        errors.extend(_validate_single_path(raw, globs))
    return errors


def _resolve_plugin_script(
    repo_root: Path, rel_path: Path, *, home_dir: Path | None = None
) -> Path | None:
    base_home = home_dir if home_dir is not None else Path.home()
    for candidate in (repo_root / rel_path, base_home / ".gemini" / "config" / rel_path):
        if candidate.is_file():
            return candidate
    return None


def resolve_complexity_guard_script(
    repo_root: Path, *, home_dir: Path | None = None
) -> Path | None:
    """Locate complexity_guard_hook.py in repo_root or global ~/.gemini/config."""
    return _resolve_plugin_script(repo_root, _COMPLEXITY_REL, home_dir=home_dir)


def resolve_static_guard_script(
    repo_root: Path, *, home_dir: Path | None = None
) -> Path | None:
    """Locate static_guard_hook.py in repo_root or global ~/.gemini/config."""
    return _resolve_plugin_script(repo_root, _STATIC_REL, home_dir=home_dir)


def _filter_targets(
    repo_root: Path,
    paths: list[str],
    *,
    include: frozenset[str] | None = None,
    exclude: frozenset[str] = frozenset(),
) -> list[str]:
    resolved_repo = repo_root.resolve()
    targets: list[str] = []
    for raw in paths:
        candidate = Path(raw)
        suffix = candidate.suffix.lower()
        if (include is not None and suffix not in include) or suffix in exclude:
            continue
        full = candidate.resolve() if candidate.is_absolute() else (resolved_repo / candidate).resolve()
        if full.is_file() and full.is_relative_to(resolved_repo):
            targets.append(raw)
    return targets


def _run_guard_script(
    label: str,
    repo_root: Path,
    targets: list[str],
    script_resolver: ScriptResolver,
    runner: Callable[..., Any],
) -> list[str]:
    if not targets:
        return []
    script = script_resolver(repo_root)
    if script is None:
        return []
    proc = runner(
        [sys.executable, "-B", str(script), "--repo", str(repo_root), "--check", *targets],
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode == 0:
        return []
    detail = "\n".join(
        part for part in (proc.stdout.strip(), proc.stderr.strip()) if part
    )
    return [f"{label} blocked commit:\n{detail}"]


def check_commit_complexity(
    repo_root: Path,
    paths: list[str],
    *,
    script_resolver: ScriptResolver = resolve_complexity_guard_script,
    runner: Callable[..., Any] = subprocess.run,
) -> list[str]:
    """Run complexity-guard on existing Python/Swift commit targets when installed."""
    targets = _filter_targets(repo_root, paths, include=COMPLEXITY_SOURCE_SUFFIXES)
    return _run_guard_script("Complexity guard", repo_root, targets, script_resolver, runner)


def check_commit_static_guards(
    repo_root: Path,
    paths: list[str],
    *,
    script_resolver: ScriptResolver = resolve_static_guard_script,
    runner: Callable[..., Any] = subprocess.run,
) -> list[str]:
    """Run static-guard on existing non-binary commit targets when installed."""
    targets = _filter_targets(repo_root, paths, exclude=BINARY_SUFFIXES)
    return _run_guard_script("Static guard", repo_root, targets, script_resolver, runner)
