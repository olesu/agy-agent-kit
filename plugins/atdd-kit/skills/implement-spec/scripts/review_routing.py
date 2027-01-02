"""Pure routing and bundle formatting logic for ATDD pre-review bundles."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Literal

import check_layer_diff


PRODUCTION_LAYERS = frozenset({"domain", "adapters", "ui", "composition", "e2e"})
ATDD_LAYERS = frozenset({"specs", "dsl", "driver", "steps", "test_doubles"})
MECHANICAL_TEST_LAYERS = frozenset({"unit_tests", "adapter_tests"})
TEST_ROOT_BASENAMES = frozenset({"conftest.py", "TestEnvironment.swift"})

REFACTOR_TRIVIAL_MAX_LINES = 30
TEST_STAT_FILE_THRESHOLD = 4
TEST_STAT_LINE_THRESHOLD = 120
INHERIT_CHURN_THRESHOLD = 200
INHERIT_INLINE_FILE_THRESHOLD = 6
ATDD_INHERIT_CHURN_THRESHOLD = 150
ATDD_INHERIT_FILE_THRESHOLD = 4

ReviewerModel = Literal["flash", "inherit"]


@dataclass(frozen=True, slots=True)
class FileChurn:
    """Line churn and tracking state for one changed repository path."""

    added: int
    deleted: int
    is_untracked: bool = False

    @property
    def total(self) -> int:
        """Return combined added and deleted line count."""
        return self.added + self.deleted


@dataclass(frozen=True, slots=True)
class ReviewRouting:
    """Deterministic subagent routing and diff-partitioning decisions."""

    needs_refactorer: bool
    refactorer_reason: str
    needs_atdd_reviewer: bool
    atdd_reviewer_reason: str
    atdd_reviewer_model: ReviewerModel
    atdd_reviewer_model_reason: str
    code_reviewer_model: ReviewerModel
    code_reviewer_reason: str
    files_by_layer: dict[str, tuple[str, ...]]
    inline_diff_files: tuple[str, ...]
    stat_only_test_files: tuple[str, ...]
    untracked_files: tuple[str, ...]
    total_churn: int


def _parse_stat_count(raw: str) -> int:
    return int(raw) if raw.isdigit() else 0


def parse_numstat(output: str) -> dict[str, tuple[int, int]]:
    """Parse `git diff --numstat` output into normalized path -> (added, deleted)."""
    counts: dict[str, tuple[int, int]] = {}
    for line in output.splitlines():
        parts = line.split("\t", 2)
        if len(parts) != 3:
            continue
        norm = check_layer_diff.normalize_rel_path(parts[2])
        if not norm:
            continue
        added = _parse_stat_count(parts[0])
        deleted = _parse_stat_count(parts[1])
        prev_add, prev_del = counts.get(norm, (0, 0))
        counts[norm] = (prev_add + added, prev_del + deleted)
    return counts


def _group_by_layer(
    decisions: tuple[check_layer_diff.FileDecision, ...],
) -> dict[str, tuple[str, ...]]:
    grouped: dict[str, list[str]] = {}
    for decision in decisions:
        grouped.setdefault(decision.layer, []).append(decision.path)
    return {layer: tuple(sorted(paths)) for layer, paths in sorted(grouped.items())}


def _decide_refactorer(
    mode: str,
    decisions: tuple[check_layer_diff.FileDecision, ...],
    files_by_layer: Mapping[str, tuple[str, ...]],
    total_churn: int,
) -> tuple[bool, str]:
    if mode == "tidy":
        return False, "tidy mode"
    if not decisions:
        return False, "no changed files"
    prod_layers = sorted(layer for layer in files_by_layer if layer in PRODUCTION_LAYERS)
    if not prod_layers:
        return False, "no production layer files changed"
    if len(decisions) == 1 and total_churn <= REFACTOR_TRIVIAL_MAX_LINES:
        return False, f"single-file trivial diff ({total_churn} <= {REFACTOR_TRIVIAL_MAX_LINES} lines)"
    joined = ", ".join(prod_layers)
    return True, f"production layer changes ({joined}; {len(decisions)} files, {total_churn} lines)"


def _is_atdd_decision(decision: check_layer_diff.FileDecision) -> bool:
    if decision.layer in ATDD_LAYERS:
        return True
    pattern = decision.pattern or ""
    return decision.layer == "protected:approved" and "spec" in pattern.lower()


def _is_test_composition_root(path: str) -> bool:
    name = PurePosixPath(path).name
    return name in TEST_ROOT_BASENAMES or name.endswith("TestEnvironment.swift")


def _decide_atdd_reviewer(
    decisions: tuple[check_layer_diff.FileDecision, ...],
) -> tuple[bool, str]:
    matched = [decision for decision in decisions if _is_atdd_decision(decision)]
    if not matched:
        return False, "no specs, DSL, driver, or step files changed"
    if all(_is_test_composition_root(decision.path) for decision in matched):
        return False, "only test composition root or fixture wiring changed"
    layers = ", ".join(sorted({decision.layer for decision in matched}))
    return True, f"ATDD layer changes ({layers})"


def _partition_files(
    decisions: tuple[check_layer_diff.FileDecision, ...],
    churn_by_file: Mapping[str, FileChurn],
    *,
    test_stat_file_threshold: int,
    test_stat_line_threshold: int,
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    untracked: list[str] = []
    tracked_tests: list[str] = []
    tracked_other: list[str] = []
    for decision in decisions:
        churn = churn_by_file.get(decision.path, FileChurn(0, 0))
        if churn.is_untracked:
            untracked.append(decision.path)
        elif decision.layer in MECHANICAL_TEST_LAYERS:
            tracked_tests.append(decision.path)
        else:
            tracked_other.append(decision.path)

    test_churn = sum(churn_by_file.get(p, FileChurn(0, 0)).total for p in tracked_tests)
    split_tests = (
        len(tracked_tests) >= test_stat_file_threshold
        or test_churn >= test_stat_line_threshold
    )
    if split_tests:
        return tuple(sorted(tracked_other)), tuple(sorted(tracked_tests)), tuple(sorted(untracked))
    return tuple(sorted((*tracked_other, *tracked_tests))), (), tuple(sorted(untracked))


def _decide_atdd_reviewer_model(
    decisions: tuple[check_layer_diff.FileDecision, ...],
    churn_by_file: Mapping[str, FileChurn],
) -> tuple[ReviewerModel, str]:
    atdd_paths = [d.path for d in decisions if _is_atdd_decision(d)]
    atdd_churn = sum(churn_by_file.get(p, FileChurn(0, 0)).total for p in atdd_paths)
    if atdd_churn >= ATDD_INHERIT_CHURN_THRESHOLD:
        return "inherit", f"large ATDD diff ({atdd_churn} >= {ATDD_INHERIT_CHURN_THRESHOLD} lines)"
    if len(atdd_paths) >= ATDD_INHERIT_FILE_THRESHOLD:
        return "inherit", f"multi-file ATDD diff ({len(atdd_paths)} >= {ATDD_INHERIT_FILE_THRESHOLD} ATDD files)"
    return "flash", "focused ATDD diff"


def _decide_code_reviewer_model(
    files_by_layer: Mapping[str, tuple[str, ...]],
    inline_count: int,
    total_churn: int,
) -> tuple[ReviewerModel, str]:
    if "adapters" in files_by_layer:
        return "inherit", "adapter/boundary changes"
    if total_churn >= INHERIT_CHURN_THRESHOLD:
        return "inherit", f"large diff ({total_churn} >= {INHERIT_CHURN_THRESHOLD} lines)"
    if inline_count >= INHERIT_INLINE_FILE_THRESHOLD:
        return "inherit", f"multi-file diff ({inline_count} >= {INHERIT_INLINE_FILE_THRESHOLD} inline files)"
    return "flash", "focused diff"


def compute_review_routing(
    result: check_layer_diff.LayerDiffResult,
    churn_by_file: Mapping[str, FileChurn],
    *,
    test_stat_file_threshold: int = TEST_STAT_FILE_THRESHOLD,
    test_stat_line_threshold: int = TEST_STAT_LINE_THRESHOLD,
) -> ReviewRouting:
    """Compute layer grouping, subagent routing, and inline vs --stat partitioning."""
    files_by_layer = _group_by_layer(result.decisions)
    total_churn = sum(
        churn_by_file.get(decision.path, FileChurn(0, 0)).total
        for decision in result.decisions
    )
    needs_refactorer, refactorer_reason = _decide_refactorer(
        result.mode, result.decisions, files_by_layer, total_churn
    )
    needs_atdd, atdd_reason = _decide_atdd_reviewer(result.decisions)
    atdd_model, atdd_model_reason = _decide_atdd_reviewer_model(result.decisions, churn_by_file)
    inline_files, stat_test_files, untracked_files = _partition_files(
        result.decisions, churn_by_file,
        test_stat_file_threshold=test_stat_file_threshold,
        test_stat_line_threshold=test_stat_line_threshold,
    )
    model, model_reason = _decide_code_reviewer_model(files_by_layer, len(inline_files), total_churn)
    return ReviewRouting(
        needs_refactorer=needs_refactorer, refactorer_reason=refactorer_reason,
        needs_atdd_reviewer=needs_atdd, atdd_reviewer_reason=atdd_reason,
        atdd_reviewer_model=atdd_model, atdd_reviewer_model_reason=atdd_model_reason,
        code_reviewer_model=model, code_reviewer_reason=model_reason,
        files_by_layer=files_by_layer, inline_diff_files=inline_files,
        stat_only_test_files=stat_test_files, untracked_files=untracked_files,
        total_churn=total_churn,
    )


def _format_routing_lines(
    routing: ReviewRouting,
    *,
    mode: str,
    gate_passed: bool,
    bundle_path: Path | None = None,
) -> list[str]:
    lines = [
        f"- Mode: `{mode}`",
        f"- Gate: `{'PASS' if gate_passed else 'FAIL'}`",
        f"- Total churn: `{routing.total_churn}` lines",
        f"- `needs_refactorer`: `{str(routing.needs_refactorer).lower()}` ({routing.refactorer_reason})",
        f"- `needs_atdd_reviewer`: `{str(routing.needs_atdd_reviewer).lower()}` ({routing.atdd_reviewer_reason})",
        f"- `atdd_reviewer_model`: `{routing.atdd_reviewer_model}` ({routing.atdd_reviewer_model_reason})",
        f"- `code_reviewer_model`: `{routing.code_reviewer_model}` ({routing.code_reviewer_reason})",
    ]
    if bundle_path is not None:
        lines.append(f"- Bundle: `{bundle_path}`")
    if routing.files_by_layer:
        lines.append("- Files by layer:")
        for layer, paths in routing.files_by_layer.items():
            lines.append(f"  - `{layer}`: {', '.join(f'`{p}`' for p in paths)}")
    return lines


def format_routing_summary(
    routing: ReviewRouting,
    *,
    mode: str,
    gate_passed: bool,
    bundle_path: Path | None = None,
) -> str:
    """Format a compact routing summary suitable for CLI stdout."""
    header = ["=== PRE-REVIEW ROUTING ==="]
    return "\n".join([*header, *_format_routing_lines(routing, mode=mode, gate_passed=gate_passed, bundle_path=bundle_path)])


def render_review_bundle(
    *,
    mode: str,
    gate_report: str,
    gate_passed: bool,
    routing: ReviewRouting,
    diff_stat: str,
    inline_diff: str,
    test_stat: str,
    untracked_contents: Mapping[str, str],
) -> str:
    """Render the complete shared markdown bundle for review subagents."""
    lines = [
        "# Pre-Review Bundle", "", "## Routing Decision", "",
        *_format_routing_lines(routing, mode=mode, gate_passed=gate_passed),
        "", "## Layer-Diff Gate", "", "```text", gate_report.rstrip() or "(empty)", "```",
        "", "## Diff Stat", "", "```text", diff_stat.rstrip() or "(none)", "```",
        "", "## Mechanical Test Changes (--stat)", "", "```text",
        test_stat.rstrip() or "(inlined below or none)", "```",
        "", "## Inline Diff", "", "```diff", inline_diff.rstrip() or "(none)", "```",
        "", "## Untracked Files",
    ]
    if not untracked_contents:
        lines.extend(["", "(none)"])
    else:
        for rel_path, body in sorted(untracked_contents.items()):
            lines.extend(["", f"### `{rel_path}`", "", "```text", body.rstrip("\n"), "```"])
    return "\n".join(lines).rstrip() + "\n"


__all__ = [
    "ATDD_INHERIT_CHURN_THRESHOLD", "ATDD_INHERIT_FILE_THRESHOLD", "ATDD_LAYERS",
    "INHERIT_CHURN_THRESHOLD", "INHERIT_INLINE_FILE_THRESHOLD",
    "MECHANICAL_TEST_LAYERS", "PRODUCTION_LAYERS", "REFACTOR_TRIVIAL_MAX_LINES",
    "TEST_ROOT_BASENAMES", "TEST_STAT_FILE_THRESHOLD", "TEST_STAT_LINE_THRESHOLD",
    "FileChurn", "ReviewerModel", "ReviewRouting", "compute_review_routing",
    "format_routing_summary", "parse_numstat", "render_review_bundle",
]
