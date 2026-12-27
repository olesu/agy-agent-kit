"""Pure parsing and completion classification for Three Amigos workshops."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
import re


WORKSHOP_STATUS_DONE_RE = re.compile(
    r"(?im)^(?:[-*]\s*)?(?:\*\*)?status(?:\*\*)?:\s*(done|completed|archived)\b"
)
HEADING_RE = re.compile(r"^#{2,3}\s+(.+)$")
UNCHECKED_LINE_RE = re.compile(r"^\s*-\s*\[ \]\s*(.+)$", re.MULTILINE)
CHECKED_LINE_RE = re.compile(r"^\s*-\s*\[[xX]\]", re.MULTILINE)
SLICE_TAG_RE = re.compile(r"`?\[(Vertical|Tidy|Adapter Integration|E2E)\]`?", re.IGNORECASE)
NUMBERED_OR_BULLET_RE = re.compile(r"^\s*(?:\d+\.|[-*])\s+(.+)$")
TABLE_SEP_RE = re.compile(r"^\|[\s:|-]+\|$")


@dataclass(frozen=True, slots=True)
class ScenarioRow:
    """One scenario entry parsed from a workshop markdown table."""

    name: str
    target_spec: str
    raw_row: str


@dataclass(frozen=True, slots=True)
class ParsedWorkshop:
    """Compact structural summary extracted from an active workshop doc."""

    filename: str
    title: str
    uri: str
    slices: tuple[str, ...]
    scenarios: tuple[ScenarioRow, ...]
    unchecked_tasks: tuple[str, ...]
    checked_count: int


def extract_first_h1(content: str) -> str:
    """Return the first top-level markdown heading, or '(untitled)'."""
    return next(
        (line[2:].strip() or "(untitled)" for line in content.splitlines() if line.startswith("# ")),
        "(untitled)",
    )


def classify_completed_doc(md_file: Path, content: str, *, todo_filename: str) -> str | None:
    """Return a short reason if md_file is completed/archived, else None."""
    if md_file.name == todo_filename:
        return None
    stem_lower = md_file.stem.lower()
    if stem_lower.endswith(("-done", "-archive", "-archived")) or stem_lower.startswith(
        ("archive-", "archived-")
    ):
        return "archived filename"
    if not md_file.name.startswith("three-amigos-"):
        return None
    if WORKSHOP_STATUS_DONE_RE.search(content):
        return "completed status"
    checked = len(CHECKED_LINE_RE.findall(content))
    unchecked = len(UNCHECKED_LINE_RE.findall(content))
    return f"completed: {checked}/{checked} checklist items checked" if checked > 0 and unchecked == 0 else None


def _column_index(cells: Sequence[str], keywords: tuple[str, ...], default: int) -> int:
    return next((i for i, cell in enumerate(cells) if any(k in cell for k in keywords)), default)


def _find_table_columns(header_cells: Sequence[str]) -> tuple[int, int] | None:
    lowered = [cell.lower() for cell in header_cells]
    joined = " ".join(lowered)
    if "scenario" not in joined and not ("given" in joined and "then" in joined):
        return None
    return _column_index(lowered, ("scenario",), 0), _column_index(lowered, ("spec", "file"), -1)


def _consume_table_rows(
    lines: Sequence[str], start: int, scen_idx: int, spec_idx: int
) -> tuple[list[ScenarioRow], int]:
    idx = start + int(start < len(lines) and TABLE_SEP_RE.match(lines[start].strip()) is not None)
    parsed: list[ScenarioRow] = []
    while idx < len(lines) and lines[idx].strip().startswith("|"):
        raw = lines[idx].strip()
        cells = raw.strip("|").split("|")
        name = cells[scen_idx].strip() if scen_idx < len(cells) else ""
        target = cells[spec_idx].strip("` ") if 0 <= spec_idx < len(cells) else ""
        if name:
            parsed.append(ScenarioRow(name=name, target_spec=target, raw_row=raw))
        idx += 1
    return parsed, idx


def _parse_scenario_tables(lines: Sequence[str]) -> tuple[ScenarioRow, ...]:
    rows: list[ScenarioRow] = []
    idx = 0
    while idx < len(lines):
        line = lines[idx].strip()
        cols = _find_table_columns([c.strip() for c in line.strip("|").split("|")]) if line.startswith("|") else None
        if cols is None:
            idx += 1
            continue
        table_rows, idx = _consume_table_rows(lines, idx + 1, cols[0], cols[1])
        rows.extend(table_rows)
    return tuple(rows)


def _extract_slice_text(line: str, in_slice: bool) -> str | None:
    if CHECKED_LINE_RE.match(line):
        return None
    item = NUMBERED_OR_BULLET_RE.match(line)
    return item.group(1).strip() if item and (in_slice or SLICE_TAG_RE.search(line)) else None


def _collect_slices(lines: Sequence[str]) -> tuple[str, ...]:
    in_slice = False
    found: dict[str, None] = {}
    for line in lines:
        heading = HEADING_RE.match(line.strip())
        if heading:
            lowered = heading.group(1).lower()
            in_slice = any(kw in lowered for kw in ("slice", "work item", "iteration"))
            continue
        text = _extract_slice_text(line, in_slice)
        if text is not None:
            found[text] = None
    return tuple(found)


def parse_active_workshop(filename: str, uri: str, content: str) -> ParsedWorkshop:
    """Extract title, slices, scenario rows, and unchecked tasks from a workshop doc."""
    lines = content.splitlines()
    unchecked = tuple(f"- [ ] {m.group(1).strip()}" for line in lines if (m := UNCHECKED_LINE_RE.match(line)))
    checked_count = sum(1 for line in lines if CHECKED_LINE_RE.match(line))
    return ParsedWorkshop(
        filename=filename,
        title=extract_first_h1(content),
        uri=uri,
        slices=_collect_slices(lines),
        scenarios=_parse_scenario_tables(lines),
        unchecked_tasks=unchecked,
        checked_count=checked_count,
    )


def format_parsed_workshop(parsed: ParsedWorkshop, full_path: Path) -> list[str]:
    """Render an active workshop as a concise summary without prose sections."""
    lines = [
        f"\n--- FILE: {full_path} ---",
        f"URI: {parsed.uri}",
        f"# {parsed.title}",
        "*(parsed active workshop summary)*",
    ]
    if parsed.slices:
        lines.extend(["\nSlices:", *(f"- {item}" for item in parsed.slices)])
    if parsed.scenarios:
        lines.extend(["\nScenarios:", *(f"- {r.name}" + (f" -> `{r.target_spec}`" if r.target_spec else "") for r in parsed.scenarios)])
    if parsed.unchecked_tasks:
        lines.extend(["\nUnchecked tasks:", *parsed.unchecked_tasks])
    return lines


__all__ = [
    "CHECKED_LINE_RE",
    "UNCHECKED_LINE_RE",
    "WORKSHOP_STATUS_DONE_RE",
    "ParsedWorkshop",
    "ScenarioRow",
    "classify_completed_doc",
    "extract_first_h1",
    "format_parsed_workshop",
    "parse_active_workshop",
]
