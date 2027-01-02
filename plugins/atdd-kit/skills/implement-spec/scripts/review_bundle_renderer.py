"""Markdown rendering and CLI summary formatting for ATDD pre-review bundles."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from review_routing import ReviewRouting


def _format_routing_lines(
    routing: ReviewRouting,
    *,
    mode: str,
    gate_passed: bool,
    bundle_path: Path | None = None,
) -> list[str]:
    gate_label = "PASS" if gate_passed else "FAIL"
    refactor_flag = str(routing.needs_refactorer).lower()
    atdd_flag = str(routing.needs_atdd_reviewer).lower()
    lines = [
        f"- Mode: `{mode}`",
        f"- Gate: `{gate_label}`",
        f"- Total churn: `{routing.total_churn}` lines",
        f"- `needs_refactorer`: `{refactor_flag}` ({routing.refactorer_reason})",
        f"- `needs_atdd_reviewer`: `{atdd_flag}` ({routing.atdd_reviewer_reason})",
        (
            f"- `atdd_reviewer_model`: `{routing.atdd_reviewer_model}` "
            + f"({routing.atdd_reviewer_model_reason})"
        ),
        (
            f"- `code_reviewer_model`: `{routing.code_reviewer_model}` "
            + f"({routing.code_reviewer_reason})"
        ),
    ]
    if bundle_path is not None:
        lines.append(f"- Bundle: `{bundle_path}`")
    if routing.files_by_layer:
        lines.append("- Files by layer:")
        for layer, paths in routing.files_by_layer.items():
            formatted = ", ".join(f"`{path}`" for path in paths)
            lines.append(f"  - `{layer}`: {formatted}")
    return lines


def format_routing_summary(
    routing: ReviewRouting,
    *,
    mode: str,
    gate_passed: bool,
    bundle_path: Path | None = None,
) -> str:
    """Format a compact routing summary suitable for CLI stdout."""
    summary_lines = _format_routing_lines(
        routing,
        mode=mode,
        gate_passed=gate_passed,
        bundle_path=bundle_path,
    )
    return "\n".join(["=== PRE-REVIEW ROUTING ===", *summary_lines])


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
    routing_lines = _format_routing_lines(
        routing,
        mode=mode,
        gate_passed=gate_passed,
    )
    lines = [
        "# Pre-Review Bundle",
        "",
        "## Routing Decision",
        "",
        *routing_lines,
        "",
        "## Layer-Diff Gate",
        "",
        "```text",
        gate_report.rstrip() or "(empty)",
        "```",
        "",
        "## Diff Stat",
        "",
        "```text",
        diff_stat.rstrip() or "(none)",
        "```",
        "",
        "## Mechanical Test Changes (--stat)",
        "",
        "```text",
        test_stat.rstrip() or "(inlined below or none)",
        "```",
        "",
        "## Inline Diff",
        "",
        "```diff",
        inline_diff.rstrip() or "(none)",
        "```",
        "",
        "## Untracked Files",
    ]
    if not untracked_contents:
        lines.extend(["", "(none)"])
    else:
        for rel_path, body in sorted(untracked_contents.items()):
            lines.extend(["", f"### `{rel_path}`", "", "```text", body.rstrip("\n"), "```"])
    return "\n".join(lines).rstrip() + "\n"


__all__ = ["format_routing_summary", "render_review_bundle"]
