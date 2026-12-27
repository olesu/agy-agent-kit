#!/usr/bin/env python3
"""Deterministic Layer-Diff Gate validator for ATDD work-item modes."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
import os
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))
for _parent in _SCRIPT_DIR.parents:
    _lib_dir = _parent / "lib"
    if (_lib_dir / "agent_kit_common.py").is_file():
        if str(_lib_dir) not in sys.path:
            sys.path.insert(0, str(_lib_dir))
        break

from agent_kit_common import (  # noqa: E402
    GitRunner,
    load_repo_config,
    run_git,
)
from layer_diff_config import (  # noqa: E402
    DEFAULT_MODES,
    DEFAULT_PROTECTED_EXTRA,
    MODE_ALIASES,
    MODE_SPECS,
    VALID_MODES,
    GateConfig,
    ModeSpec,
    default_gate_config,
    normalize_mode,
    normalize_rel_path,
    resolve_gate_config,
)


@dataclass(frozen=True)
class FileDecision:
    """Evaluation outcome for a single changed repository path."""

    path: str
    status: str
    layer: str
    pattern: str | None = None
    reason: str | None = None


@dataclass(frozen=True)
class LayerDiffResult:
    """Full Layer-Diff Gate evaluation result."""

    mode: str
    allowed_layers: tuple[str, ...]
    decisions: tuple[FileDecision, ...]
    violations: tuple[str, ...]
    approved_protected: tuple[str, ...]

    @property
    def passed(self) -> bool:
        """Return True when zero violations were found."""
        return not self.violations


@lru_cache(maxsize=512)
def _compile_glob_regex(pattern: str) -> re.Pattern[str]:
    """Compile a path-aware glob pattern where `*` stays within one path segment."""
    parts: list[str] = ["^"]
    idx = 0
    length = len(pattern)

    while idx < length:
        if pattern.startswith("**/", idx):
            parts.append("(?:.+/)?")
            idx += 3
            continue
        if pattern.startswith("/**", idx) and idx + 3 == length:
            parts.append("/.+")
            idx += 3
            continue
        if pattern.startswith("**", idx):
            parts.append(".*")
            idx += 2
            continue
        ch = pattern[idx]
        if ch == "*":
            parts.append("[^/]*")
        elif ch == "?":
            parts.append("[^/]")
        else:
            parts.append(re.escape(ch))
        idx += 1

    parts.append("$")
    return re.compile("".join(parts))


def match_glob(path: str, pattern: str) -> bool:
    """Match a repo-relative POSIX path against a path-aware glob or directory prefix."""
    norm_path = normalize_rel_path(path)
    norm_pat = normalize_rel_path(pattern)
    if not norm_path or not norm_pat:
        return False

    if "*" not in norm_pat and "?" not in norm_pat:
        has_trailing_slash = norm_pat.endswith("/")
        base = norm_pat.rstrip("/")
        if not base:
            return False
        if has_trailing_slash:
            return norm_path.startswith(f"{base}/")
        return norm_path == base or norm_path.startswith(f"{base}/")

    return bool(_compile_glob_regex(norm_pat).match(norm_path))


def _pattern_specificity(pattern: str) -> tuple[int, int, int, int]:
    """Rank more specific patterns above broader catch-alls."""
    norm_pat = normalize_rel_path(pattern)
    wildcard_idx = len(norm_pat)
    for token in ("*", "?"):
        pos = norm_pat.find(token)
        if pos != -1 and pos < wildcard_idx:
            wildcard_idx = pos
    literal_prefix = norm_pat[:wildcard_idx]
    no_double_star = 0 if "**" in norm_pat else 1
    exact_literal = 1 if ("*" not in norm_pat and "?" not in norm_pat) else 0
    return (len(literal_prefix), no_double_star, exact_literal, len(norm_pat))


def _match_any_pattern(path: str, patterns: tuple[str, ...]) -> str | None:
    for pattern in patterns:
        if match_glob(path, pattern):
            return pattern
    return None


def evaluate_layer_diff(
    files: list[str],
    *,
    mode: str,
    gate_config: GateConfig,
    allow_protected: list[str] | None = None,
) -> LayerDiffResult:
    """Evaluate changed file paths against protected paths and allowed mode layers."""
    norm_mode = normalize_mode(mode)
    allowed_layers = gate_config.modes.get(norm_mode)
    if not allowed_layers:
        raise ValueError(f"Mode '{norm_mode}' has no allowed layers configured.")

    allow_patterns = tuple(
        normalize_rel_path(item)
        for item in (allow_protected or [])
        if isinstance(item, str) and item.strip()
    )
    unique_files = sorted(
        {
            normalize_rel_path(path)
            for path in files
            if isinstance(path, str) and normalize_rel_path(path)
        }
    )

    decisions: list[FileDecision] = []
    violations: list[str] = []
    approved_protected: list[str] = []

    for path in unique_files:
        protected_match = _match_any_pattern(path, gate_config.protected_paths)
        if protected_match is not None:
            approved_match = _match_any_pattern(path, allow_patterns)
            if approved_match is not None:
                approved_protected.append(path)
                decisions.append(
                    FileDecision(
                        path=path,
                        status="APPROVED",
                        layer="protected:approved",
                        pattern=protected_match,
                    )
                )
            else:
                reason = (
                    f"PROTECTED: '{path}' matches protected pattern "
                    f"'{protected_match}' (requires explicit user approval)"
                )
                violations.append(reason)
                decisions.append(
                    FileDecision(
                        path=path,
                        status="BLOCKED",
                        layer="protected",
                        pattern=protected_match,
                        reason=reason,
                    )
                )
            continue

        matches: list[tuple[tuple[int, int, int, int], str, str]] = []
        for layer_name, patterns in gate_config.layers.items():
            for pattern in patterns:
                if match_glob(path, pattern):
                    matches.append((_pattern_specificity(pattern), layer_name, pattern))

        if not matches:
            reason = (
                f"UNMAPPED: '{path}' does not match any configured layer "
                f"for mode '{norm_mode}'"
            )
            violations.append(reason)
            decisions.append(
                FileDecision(
                    path=path,
                    status="BLOCKED",
                    layer="unmapped",
                    reason=reason,
                )
            )
            continue

        best_spec = max(item[0] for item in matches)
        tied = [item for item in matches if item[0] == best_spec]
        disallowed = [item for item in tied if item[1] not in allowed_layers]

        if disallowed:
            _, bad_layer, bad_pattern = disallowed[0]
            allowed_display = ", ".join(allowed_layers)
            reason = (
                f"OUT-OF-MODE: '{path}' belongs to layer '{bad_layer}', "
                f"which is not allowed in mode '{norm_mode}' "
                f"(allowed: {allowed_display})"
            )
            violations.append(reason)
            decisions.append(
                FileDecision(
                    path=path,
                    status="BLOCKED",
                    layer=bad_layer,
                    pattern=bad_pattern,
                    reason=reason,
                )
            )
        else:
            _, win_layer, win_pattern = tied[0]
            decisions.append(
                FileDecision(
                    path=path,
                    status="ALLOWED",
                    layer=win_layer,
                    pattern=win_pattern,
                )
            )

    return LayerDiffResult(
        mode=norm_mode,
        allowed_layers=allowed_layers,
        decisions=tuple(decisions),
        violations=tuple(violations),
        approved_protected=tuple(approved_protected),
    )


def collect_changed_files(
    repo_root: Path,
    *,
    base: str | None = None,
    staged_only: bool = False,
    git_runner: GitRunner = run_git,
) -> tuple[list[str], list[str]]:
    """Collect changed and untracked repository files using `--no-renames`."""
    queries: list[list[str]] = []
    if base is not None:
        clean_base = base.strip()
        if clean_base.startswith("-"):
            raise ValueError(
                f"Invalid git base ref '{base}': must not start with '-'."
            )
        base = clean_base

    if base:
        if staged_only:
            queries.append(
                ["-c", "core.quotepath=false", "diff", "--cached", "--no-renames", "--name-only", base, "--"]
            )
        else:
            queries.append(
                ["-c", "core.quotepath=false", "diff", "--no-renames", "--name-only", base, "--"]
            )
            queries.append(
                ["-c", "core.quotepath=false", "ls-files", "--others", "--exclude-standard"]
            )
    elif staged_only:
        queries.append(
            ["-c", "core.quotepath=false", "diff", "--cached", "--no-renames", "--name-only"]
        )
    else:
        queries.append(
            ["-c", "core.quotepath=false", "diff", "--no-renames", "--name-only"]
        )
        queries.append(
            ["-c", "core.quotepath=false", "diff", "--cached", "--no-renames", "--name-only"]
        )
        queries.append(
            ["-c", "core.quotepath=false", "ls-files", "--others", "--exclude-standard"]
        )

    paths: set[str] = set()
    errors: list[str] = []
    for args in queries:
        code, stdout, stderr = git_runner(args, repo_root)
        if code != 0:
            detail = stderr or stdout or f"exit code {code}"
            errors.append(f"git {' '.join(args)} failed: {detail}")
            continue
        for line in stdout.splitlines():
            normalized = normalize_rel_path(line)
            if normalized:
                paths.add(normalized)

    return sorted(paths), errors


def format_report(result: LayerDiffResult, *, scope: str) -> str:
    """Format a deterministic human- and agent-readable Layer-Diff Gate report."""
    lines = [
        "=== LAYER-DIFF GATE ===",
        f"Mode: {result.mode}",
        f"Scope: {scope}",
        f"Allowed layers: {', '.join(result.allowed_layers)}",
    ]
    if result.approved_protected:
        lines.append(
            f"Approved protected overrides: {', '.join(result.approved_protected)}"
        )

    lines.append(f"Changed files ({len(result.decisions)}):")
    if not result.decisions:
        lines.append("- (none)")
    else:
        for decision in result.decisions:
            lines.append(
                f"- [{decision.status}] `{decision.path}` -> `{decision.layer}`"
            )

    if result.violations:
        lines.append(f"Violations ({len(result.violations)}):")
        for violation in result.violations:
            lines.append(f"- {violation}")

    lines.append(f"Status: {'PASS' if result.passed else 'FAIL'}")
    return "\n".join(lines)


def _describe_scope(
    *,
    base: str | None,
    staged_only: bool,
    files: list[str] | None,
) -> str:
    if files is not None:
        return "explicit --files"
    if base and staged_only:
        return f"staged diff vs {base}"
    if base:
        return f"working tree vs {base} + untracked"
    if staged_only:
        return "staged index"
    return "working tree + staged + untracked"


def run_layer_diff_gate(
    repo_root: Path,
    *,
    mode: str,
    base: str | None = None,
    staged_only: bool = False,
    files: list[str] | None = None,
    allow_protected: list[str] | None = None,
    git_runner: GitRunner = run_git,
) -> tuple[str, bool, list[str]]:
    """Load repo config, collect changed files, evaluate gate, and format report."""
    repo_config = load_repo_config(repo_root)
    gate_config = resolve_gate_config(repo_config)

    if files is not None:
        target_files = list(files)
        errors: list[str] = []
    else:
        target_files, errors = collect_changed_files(
            repo_root,
            base=base,
            staged_only=staged_only,
            git_runner=git_runner,
        )

    if errors:
        return "", False, errors

    result = evaluate_layer_diff(
        target_files,
        mode=mode,
        gate_config=gate_config,
        allow_protected=allow_protected,
    )
    scope = _describe_scope(base=base, staged_only=staged_only, files=files)
    report = format_report(result, scope=scope)
    return report, result.passed, []


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Validate git diff paths against ATDD work-item mode boundaries."
    )
    parser.add_argument(
        "--mode",
        default=None,
        help=f"Work-item mode ({' | '.join(VALID_MODES)}). Falls back to ATDD_MODE.",
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path.cwd(),
        help="Repository root (default: current directory).",
    )
    parser.add_argument(
        "--base",
        default=None,
        help="Optional git base ref/commit for diff comparison.",
    )
    parser.add_argument(
        "--staged", "--staged-only", dest="staged", action="store_true",
        help="Check staged index changes only.",
    )
    parser.add_argument(
        "--allow-protected",
        action="append",
        default=[],
        help="Explicitly approved protected path or glob (repeatable).",
    )
    parser.add_argument(
        "--files",
        nargs="+",
        default=None,
        help="Explicit repo-relative file paths to evaluate instead of running git.",
    )
    return parser.parse_args(argv)


def main(
    argv: list[str] | None = None,
    *,
    git_runner: GitRunner = run_git,
    env: Mapping[str, str] | None = None,
) -> int:
    """CLI entry point."""
    args = parse_args(argv)
    env_map = env if env is not None else os.environ
    raw_mode = args.mode if args.mode is not None else env_map.get("ATDD_MODE", "")
    if not raw_mode or not raw_mode.strip():
        print(
            f"ERROR: Missing required --mode ({' | '.join(VALID_MODES)}) or ATDD_MODE.",
            file=sys.stderr,
        )
        return 1

    repo_root = args.repo.expanduser()
    if not repo_root.is_dir():
        print(f"ERROR: Repository directory not found: {repo_root}", file=sys.stderr)
        return 1

    try:
        report, passed, errors = run_layer_diff_gate(
            repo_root,
            mode=raw_mode,
            base=args.base,
            staged_only=args.staged,
            files=args.files,
            allow_protected=args.allow_protected,
            git_runner=git_runner,
        )
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if report:
        print(report)
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    return 0 if passed else 1


__all__ = [
    "DEFAULT_MODES",
    "DEFAULT_PROTECTED_EXTRA",
    "MODE_ALIASES",
    "MODE_SPECS",
    "VALID_MODES",
    "FileDecision",
    "GateConfig",
    "LayerDiffResult",
    "ModeSpec",
    "collect_changed_files",
    "default_gate_config",
    "evaluate_layer_diff",
    "format_report",
    "main",
    "match_glob",
    "normalize_mode",
    "normalize_rel_path",
    "parse_args",
    "resolve_gate_config",
    "run_layer_diff_gate",
]


if __name__ == "__main__":
    raise SystemExit(main())
