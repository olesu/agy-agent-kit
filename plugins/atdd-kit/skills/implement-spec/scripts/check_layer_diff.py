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
from typing import Any

sys.dont_write_bytecode = True

_SCRIPT_DIR = Path(__file__).resolve().parent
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


@dataclass(frozen=True)
class ModeSpec:
    """Canonical definition for a single ATDD work-item mode."""

    name: str
    aliases: tuple[str, ...]
    default_layers: tuple[str, ...]


MODE_SPECS: tuple[ModeSpec, ...] = (
    ModeSpec(
        name="vertical",
        aliases=(),
        default_layers=("dsl", "driver", "domain", "ui", "composition", "unit_tests"),
    ),
    ModeSpec(
        name="adapter",
        aliases=("adapter integration", "adapter-integration", "adapter_integration"),
        default_layers=("adapters", "composition", "adapter_tests", "unit_tests"),
    ),
    ModeSpec(
        name="e2e",
        aliases=(),
        default_layers=("e2e", "ui", "composition"),
    ),
    ModeSpec(
        name="tidy",
        aliases=(),
        default_layers=(
            "dsl",
            "driver",
            "domain",
            "adapters",
            "ui",
            "composition",
            "unit_tests",
            "adapter_tests",
            "e2e",
        ),
    ),
)


def _build_mode_aliases(specs: tuple[ModeSpec, ...]) -> dict[str, str]:
    """Build normalized alias lookup mapping bare and bracketed names to canonical modes."""
    aliases: dict[str, str] = {}
    for spec in specs:
        for raw in (spec.name, *spec.aliases):
            aliases[raw] = spec.name
            aliases[f"[{raw}]"] = spec.name
    return aliases


VALID_MODES: tuple[str, ...] = tuple(spec.name for spec in MODE_SPECS)

MODE_ALIASES: dict[str, str] = _build_mode_aliases(MODE_SPECS)

DEFAULT_MODES: dict[str, tuple[str, ...]] = {
    spec.name: spec.default_layers for spec in MODE_SPECS
}

DEFAULT_PROTECTED_EXTRA = (
    ".swiftlint.yml",
    ".swiftlint*.yml",
    ".markdownlint.json",
    ".markdownlint-cli2.*",
    ".agents/project.json",
    "scripts/verify.sh",
    "scripts/verify.py",
    "verify.sh",
)


@dataclass(frozen=True)
class GateConfig:
    """Resolved layer globs, mode allow-list, and protected-path patterns."""

    layers: dict[str, tuple[str, ...]]
    modes: dict[str, tuple[str, ...]]
    protected_paths: tuple[str, ...]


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


def normalize_mode(raw: str) -> str:
    """Normalize a work-item mode string into one of VALID_MODES."""
    if not isinstance(raw, str):
        raise ValueError(f"Mode must be a string, got {type(raw).__name__}")
    collapsed = re.sub(r"\s+", " ", raw.strip().lower())
    canonical = MODE_ALIASES.get(collapsed)
    if canonical is None:
        raise ValueError(
            f"Unsupported work-item mode '{raw}'; expected one of {VALID_MODES}."
        )
    return canonical


def normalize_rel_path(raw: str) -> str:
    """Normalize a repository-relative path or glob pattern to clean POSIX form."""
    cleaned = raw.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned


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


def _clean_rel_dir(config: Mapping[str, Any], key: str, default: str) -> str:
    raw = config.get(key)
    if isinstance(raw, str) and raw.strip():
        cleaned = normalize_rel_path(raw).rstrip("/")
        if cleaned:
            return cleaned
    return default


def default_gate_config(repo_config: Mapping[str, Any] | None = None) -> GateConfig:
    """Build default Hexagonal layers, modes, and protected paths from repo config."""
    cfg = repo_config or {}
    specs_dir = _clean_rel_dir(cfg, "specs_dir", "Tests/Specs")
    dsl_dir = _clean_rel_dir(cfg, "dsl_dir", "Tests/Dsl")
    driver_dir = _clean_rel_dir(cfg, "driver_dir", "Tests/Driver")
    sources_dir = _clean_rel_dir(cfg, "sources_dir", "Sources")

    specs_parent = Path(specs_dir).parent.as_posix()
    tests_root = specs_parent if specs_parent not in ("", ".") else "Tests"
    raw_e2e_dir = _clean_rel_dir(cfg, "e2e_dir", "")
    e2e_globs: tuple[str, ...] = (
        (f"{raw_e2e_dir}/**",)
        if raw_e2e_dir
        else (f"{tests_root}/E2ETests/**", f"{tests_root}/*E2ETests/**")
    )

    layers: dict[str, tuple[str, ...]] = {
        "specs": (f"{specs_dir}/**",),
        "dsl": (f"{dsl_dir}/**",),
        "driver": (f"{driver_dir}/**",),
        "domain": (f"{sources_dir}/Domain/**",),
        "adapters": (f"{sources_dir}/Adapters/**",),
        "ui": (f"{sources_dir}/UI/**",),
        "composition": (f"{sources_dir}/*",),
        "adapter_tests": (
            f"{tests_root}/AdapterTests/**",
            f"{tests_root}/*AdapterTests/**",
            f"{tests_root}/IntegrationTests/**",
            f"{tests_root}/*IntegrationTests/**",
        ),
        "unit_tests": (
            f"{tests_root}/UnitTests/**",
            f"{tests_root}/*UnitTests/**",
            f"{tests_root}/DomainTests/**",
            f"{tests_root}/UITests/**",
        ),
        "e2e": e2e_globs,
    }
    protected_paths = (f"{specs_dir}/**", *DEFAULT_PROTECTED_EXTRA)
    return GateConfig(
        layers=layers,
        modes=dict(DEFAULT_MODES),
        protected_paths=protected_paths,
    )


def _validate_string_list(raw: Any, label: str) -> tuple[str, ...]:
    if not isinstance(raw, list) or not all(
        isinstance(item, str) and item.strip() for item in raw
    ):
        raise ValueError(f"{label} must be an array of non-empty strings.")
    return tuple(normalize_rel_path(item) for item in raw)


def _parse_layer_map(raw_layers: Any, label: str) -> dict[str, tuple[str, ...]]:
    """Validate and parse a JSON object mapping layer names to glob lists."""
    if not isinstance(raw_layers, dict):
        raise ValueError(f"'{label}' must be a JSON object.")
    parsed_layers: dict[str, tuple[str, ...]] = {}
    for layer_name, patterns in raw_layers.items():
        if not isinstance(layer_name, str) or not layer_name.strip():
            raise ValueError(f"Layer names in '{label}' must be non-empty strings.")
        parsed_layers[layer_name.strip()] = _validate_string_list(
            patterns, f"{label}['{layer_name}']"
        )
    return parsed_layers


def resolve_gate_config(repo_config: Mapping[str, Any] | None = None) -> GateConfig:
    """Resolve GateConfig by merging optional `layer_diff_gate` overrides with defaults."""
    defaults = default_gate_config(repo_config)
    cfg = repo_config or {}
    raw_gate = cfg.get("layer_diff_gate")
    if raw_gate is None:
        return defaults
    if not isinstance(raw_gate, dict):
        raise ValueError(
            "Invalid 'layer_diff_gate' in .agents/project.json: must be a JSON object."
        )

    layers = dict(defaults.layers)
    custom_layers_provided = "layers" in raw_gate and raw_gate["layers"] is not None
    if custom_layers_provided:
        layers = _parse_layer_map(raw_gate["layers"], "layer_diff_gate.layers")

    if "extra_layers" in raw_gate and raw_gate["extra_layers"] is not None:
        extra_layers = _parse_layer_map(
            raw_gate["extra_layers"], "layer_diff_gate.extra_layers"
        )
        for layer_name, patterns in extra_layers.items():
            existing = layers.get(layer_name, ())
            layers[layer_name] = tuple(dict.fromkeys((*existing, *patterns)))

    protected_paths = defaults.protected_paths
    if "protected_paths" in raw_gate and raw_gate["protected_paths"] is not None:
        protected_paths = _validate_string_list(
            raw_gate["protected_paths"], "layer_diff_gate.protected_paths"
        )

    modes = dict(defaults.modes)
    if custom_layers_provided:
        modes = {
            mode_name: tuple(name for name in allowed if name in layers)
            for mode_name, allowed in modes.items()
        }
    if "modes" in raw_gate and raw_gate["modes"] is not None:
        raw_modes = raw_gate["modes"]
        if not isinstance(raw_modes, dict):
            raise ValueError("'layer_diff_gate.modes' must be a JSON object.")
        parsed_modes: dict[str, tuple[str, ...]] = {}
        for mode_key, layer_list in raw_modes.items():
            if not isinstance(mode_key, str) or not mode_key.strip():
                raise ValueError("Mode names in 'layer_diff_gate.modes' must be non-empty strings.")
            norm_mode = normalize_mode(mode_key)
            raw_layer_names = layer_list
            if not isinstance(raw_layer_names, list) or not all(
                isinstance(item, str) and item.strip() for item in raw_layer_names
            ):
                raise ValueError(
                    f"layer_diff_gate.modes['{mode_key}'] must be an array of non-empty strings."
                )
            resolved_names = tuple(item.strip() for item in raw_layer_names)
            unknown = [name for name in resolved_names if name not in layers]
            if unknown:
                raise ValueError(
                    f"layer_diff_gate.modes['{mode_key}'] references unknown layer(s): {unknown}"
                )
            parsed_modes[norm_mode] = resolved_names
        modes.update(parsed_modes)

    return GateConfig(layers=layers, modes=modes, protected_paths=protected_paths)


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
        "--staged",
        action="store_true",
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


if __name__ == "__main__":
    raise SystemExit(main())
