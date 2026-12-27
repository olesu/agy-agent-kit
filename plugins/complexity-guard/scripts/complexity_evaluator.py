"""Legacy-safe complexity and structural evaluation and formatting."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol, TypeVar

from complexity_models import (
    ComplexityPolicy, FileEvaluation, FileMetrics, FunctionMetric, Language,
    SuppressionHit, Thresholds, TypeMetric, Violation, is_test_path,
)


class _NamedMetric(Protocol):
    @property
    def name(self) -> str: ...


_T = TypeVar("_T", bound=_NamedMetric)


def _index_by_name(items: Sequence[_T]) -> dict[tuple[str, int], _T]:
    counts: dict[str, int] = {}
    indexed: dict[tuple[str, int], _T] = {}
    for item in items:
        idx = counts.get(item.name, 0)
        counts[item.name] = idx + 1
        indexed[(item.name, idx)] = item
    return indexed


def _check_single_metric(
    *,
    label: str,
    symbol: str,
    line: int,
    new_val: int,
    old_val: int | None,
    ceiling: int,
    ratchet_floor: int,
) -> Violation | None:
    if old_val is None:
        if new_val > ceiling:
            return Violation(
                kind="ceiling",
                symbol=symbol,
                line=line,
                message=f"{label} is {new_val} (max {ceiling} for new/modified {symbol}).",
            )
        return None
    if new_val <= old_val:
        return None
    if new_val > ceiling:
        return Violation(
            kind="ceiling",
            symbol=symbol,
            line=line,
            message=f"{label} increased {old_val} -> {new_val} (max {ceiling}).",
        )
    if old_val >= ratchet_floor:
        return Violation(
            kind="ratchet",
            symbol=symbol,
            line=line,
            message=(
                f"{label} increased {old_val} -> {new_val} "
                f"(ratchet blocks increases at >= {ratchet_floor})."
            ),
        )
    return None


def _evaluate_function(
    fn: FunctionMetric,
    base_fn: FunctionMetric | None,
    thresholds: Thresholds,
) -> list[Violation]:
    found: list[Violation] = []
    cc_violation = _check_single_metric(
        label="cyclomatic complexity",
        symbol=fn.name,
        line=fn.line,
        new_val=fn.cyclomatic,
        old_val=base_fn.cyclomatic if base_fn is not None else None,
        ceiling=thresholds.max_cc,
        ratchet_floor=thresholds.ratchet_floor,
    )
    if cc_violation is not None:
        found.append(cc_violation)

    if fn.cognitive is not None:
        old_cog = base_fn.cognitive if base_fn is not None else None
        cog_violation = _check_single_metric(
            label="cognitive complexity",
            symbol=fn.name,
            line=fn.line,
            new_val=fn.cognitive,
            old_val=old_cog,
            ceiling=thresholds.max_cognitive,
            ratchet_floor=thresholds.cognitive_ratchet_floor,
        )
        if cog_violation is not None:
            found.append(cog_violation)
    return found


def _evaluate_type(
    ty: TypeMetric,
    base_ty: TypeMetric | None,
    thresholds: Thresholds,
) -> list[Violation]:
    found: list[Violation] = []
    wmc_violation = _check_single_metric(
        label="type WMC",
        symbol=ty.name,
        line=ty.line,
        new_val=ty.wmc,
        old_val=base_ty.wmc if base_ty is not None else None,
        ceiling=thresholds.max_type_wmc,
        ratchet_floor=thresholds.type_wmc_ratchet_floor,
    )
    if wmc_violation is not None:
        found.append(wmc_violation)

    methods_violation = _check_single_metric(
        label="type method count",
        symbol=ty.name,
        line=ty.line,
        new_val=ty.method_count,
        old_val=base_ty.method_count if base_ty is not None else None,
        ceiling=thresholds.max_type_methods,
        ratchet_floor=thresholds.type_methods_ratchet_floor,
    )
    if methods_violation is not None:
        found.append(methods_violation)
    return found


def _count_substantive_types(metrics: FileMetrics | None) -> int:
    if metrics is None:
        return 0
    return sum(1 for ty in metrics.types if ty.substantive)


def _check_substantive_types(
    current: FileMetrics,
    baseline: FileMetrics | None,
    thresholds: Thresholds,
) -> Violation | None:
    new_count = _count_substantive_types(current)
    if new_count <= thresholds.max_types:
        return None
    if baseline is None:
        return Violation(
            kind="ceiling",
            symbol="<file>",
            line=1,
            message=(
                f"substantive top-level types is {new_count} "
                f"(max {thresholds.max_types})."
            ),
        )
    old_count = _count_substantive_types(baseline)
    if new_count > old_count:
        return Violation(
            kind="ceiling",
            symbol="<file>",
            line=1,
            message=(
                f"substantive top-level types increased {old_count} -> {new_count} "
                f"(max {thresholds.max_types})."
            ),
        )
    return None


def _evaluate_file_structure(
    current: FileMetrics,
    baseline: FileMetrics | None,
    thresholds: Thresholds,
) -> list[Violation]:
    found: list[Violation] = []
    type_violation = _check_substantive_types(current, baseline, thresholds)
    if type_violation is not None:
        found.append(type_violation)

    file_cc_violation = _check_single_metric(
        label="file total CC",
        symbol="<file>",
        line=1,
        new_val=current.total_cyclomatic,
        old_val=baseline.total_cyclomatic if baseline is not None else None,
        ceiling=thresholds.max_file_cc,
        ratchet_floor=thresholds.file_cc_ratchet_floor,
    )
    if file_cc_violation is not None:
        found.append(file_cc_violation)

    nloc_violation = _check_single_metric(
        label="file code lines",
        symbol="<file>",
        line=1,
        new_val=current.code_lines,
        old_val=baseline.code_lines if baseline is not None else None,
        ceiling=thresholds.max_code_lines,
        ratchet_floor=thresholds.code_lines_ratchet_floor,
    )
    if nloc_violation is not None:
        found.append(nloc_violation)
    return found


def _format_delta(label: str, new_val: int, old_val: int | None) -> str:
    if old_val is None:
        return f"{label}: {new_val} (new file)"
    diff = new_val - old_val
    sign = f"+{diff}" if diff > 0 else str(diff)
    return f"{label}: {old_val} -> {new_val} ({sign})"


def _build_delta_summary(
    current: FileMetrics | None, baseline: FileMetrics | None
) -> str:
    if current is None:
        return "file total CC: unavailable"
    parts = [
        _format_delta(
            "file total CC",
            current.total_cyclomatic,
            baseline.total_cyclomatic if baseline is not None else None,
        )
    ]
    if current.code_lines > 0:
        old_lines = baseline.code_lines if baseline is not None else None
        parts.append(_format_delta("code lines", current.code_lines, old_lines))
    return "; ".join(parts)


def _evaluate_metrics(
    current: FileMetrics,
    baseline: FileMetrics | None,
    thresholds: Thresholds,
) -> list[Violation]:
    violations: list[Violation] = []
    cur_fns = _index_by_name(current.functions)
    base_fns = _index_by_name(baseline.functions) if baseline is not None else {}
    for key, fn in cur_fns.items():
        violations.extend(_evaluate_function(fn, base_fns.get(key), thresholds))

    cur_types = _index_by_name(current.types)
    base_types = _index_by_name(baseline.types) if baseline is not None else {}
    for key, ty in cur_types.items():
        violations.extend(_evaluate_type(ty, base_types.get(key), thresholds))

    violations.extend(_evaluate_file_structure(current, baseline, thresholds))
    return violations


def evaluate_file_complexity(
    rel_path: str,
    current: FileMetrics | None,
    baseline: FileMetrics | None,
    added_suppressions: Sequence[SuppressionHit],
    extra_violations: Sequence[Violation],
    policy: ComplexityPolicy,
    *,
    language: Language = "python",
) -> FileEvaluation:
    """Evaluate metrics, suppressions, and extra violations against policy."""
    is_test = is_test_path(rel_path, policy.test_path_globs)
    thresholds = policy.thresholds_for(is_test=is_test, language=language)
    violations: list[Violation] = []

    if current is not None:
        violations.extend(_evaluate_metrics(current, baseline, thresholds))

    if policy.block_inline_disables:
        for hit in added_suppressions:
            violations.append(
                Violation(
                    kind="suppression",
                    symbol="<inline>",
                    line=hit.line,
                    message=f"Added inline suppression is blocked: {hit.directive}",
                )
            )

    violations.extend(extra_violations)
    return FileEvaluation(
        rel_path=rel_path,
        is_test=is_test,
        violations=tuple(violations),
        delta_summary=_build_delta_summary(current, baseline),
    )


def format_evaluation(evaluation: FileEvaluation) -> str:
    """Format a FileEvaluation as concise, human- and agent-actionable lines."""
    category = "test" if evaluation.is_test else "prod"
    header = f"{evaluation.rel_path} ({category}; {evaluation.delta_summary}):"
    lines = [header]
    for item in evaluation.violations:
        lines.append(
            f"  line {item.line} [{item.kind}] {item.symbol}: {item.message}"
        )
    return "\n".join(lines)
