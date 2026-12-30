"""Language-agnostic Gherkin (.feature) spec extractor for Three Amigos snapshots."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re

FEATURE_RE = re.compile(r"^Feature:\s*(.*)$")
RULE_RE = re.compile(r"^Rule:\s*(.*)$")
SCENARIO_RE = re.compile(
    r"^(Scenario Outline|Scenario Template|Scenario):\s*(.*)$"
)


@dataclass
class _GherkinScanState:
    """Tracks active feature title, rule indentation, and doc-string state."""

    feature_title: str | None = None
    in_docstring: bool = False
    under_rule: bool = False
    entries: list[str] = field(default_factory=list[str])


def _is_visible_feature_file(path: Path, base_dir: Path) -> bool:
    if not path.is_file():
        return False
    return not any(
        part.startswith(".") for part in path.relative_to(base_dir).parts
    )


def find_feature_files(directory: Path) -> list[Path]:
    """Return sorted .feature files recursively, skipping hidden subtrees."""
    return sorted(
        path
        for path in directory.rglob("*.feature")
        if _is_visible_feature_file(path, directory)
    )


def _should_skip_line(stripped: str, state: _GherkinScanState) -> bool:
    if stripped.startswith('"""'):
        state.in_docstring = not state.in_docstring
        return True
    if state.in_docstring or not stripped:
        return True
    return stripped.startswith(("#", "@"))


def _parse_title(match: re.Match[str], group: int = 1) -> str:
    return match.group(group).strip() or "(untitled)"


def _record_gherkin_line(stripped: str, state: _GherkinScanState) -> None:
    if state.feature_title is None:
        feat_match = FEATURE_RE.match(stripped)
        if feat_match:
            state.feature_title = _parse_title(feat_match)
            return

    rule_match = RULE_RE.match(stripped)
    if rule_match:
        state.entries.append(f"  - `Rule: {_parse_title(rule_match)}`")
        state.under_rule = True
        return

    scen_match = SCENARIO_RE.match(stripped)
    if scen_match:
        indent = "    " if state.under_rule else "  "
        state.entries.append(
            f'{indent}- `{scen_match.group(1)}`: "{_parse_title(scen_match, 2)}"'
        )


def extract_feature_file(path: Path, repo_root: Path) -> list[str]:
    """Extract Feature, Rule, and Scenario headings from one .feature file."""
    state = _GherkinScanState()
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        stripped = raw_line.strip()
        if _should_skip_line(stripped, state):
            continue
        _record_gherkin_line(stripped, state)

    rel = path.relative_to(repo_root).as_posix()
    title = state.feature_title or "(untitled)"
    header = f"- `{rel}` — `Feature: {title}`"
    return [header, *state.entries]


def extract_feature_entries(repo_root: Path, specs_dir: Path) -> list[str]:
    """Return extracted lines for all .feature files under specs_dir."""
    lines: list[str] = []
    for path in find_feature_files(specs_dir):
        lines.extend(extract_feature_file(path, repo_root))
    return lines


def extract_feature_specs(
    repo_root: Path, specs_rel: str = "tests/specs"
) -> list[str]:
    """Extract Gherkin scenarios under specs_rel with directory fallbacks."""
    specs_dir = repo_root / specs_rel
    if not specs_dir.is_dir():
        return [f"({specs_rel} directory not found)"]
    return extract_feature_entries(repo_root, specs_dir) or [
        "(no .feature files found)"
    ]


__all__ = [
    "extract_feature_entries",
    "extract_feature_file",
    "extract_feature_specs",
    "find_feature_files",
]
