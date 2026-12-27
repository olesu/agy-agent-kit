"""Pure markdown parsing, formatting, and atomic item edits for TODO checklists."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import re
import textwrap


EMPTY_PLACEHOLDER = "(No open TODOs)"
TASK_LINE_RE = re.compile(r"^- \[[ xX]\]\s+(.*)$")
LEADING_TASK_PREFIX_RE = re.compile(r"^-\s*\[[ xX]\]\s*")
LEADING_BULLET_RE = re.compile(r"^-\s+")
SUB_BULLET_RE = re.compile(r"^\s+-\s+")


@dataclass(frozen=True, slots=True)
class TodoItem:
    """Single top-level checklist item and its exact markdown lines."""

    title: str
    raw_lines: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class TodoDocument:
    """Structured view of a markdown TODO checklist."""

    prefix_lines: tuple[str, ...]
    items: tuple[TodoItem, ...]
    suffix_lines: tuple[str, ...]


def normalize_title(raw: str) -> str:
    """Strip task prefixes, collapse whitespace, and unwrap outer bold markers."""
    cleaned = LEADING_TASK_PREFIX_RE.sub("", raw.strip())
    collapsed = " ".join(cleaned.split())
    if len(collapsed) >= 4 and collapsed.startswith("**") and collapsed.endswith("**"):
        inner = collapsed[2:-2].strip()
        if inner:
            return inner
    return collapsed


def _extract_item_title(raw_lines: Sequence[str]) -> str:
    first_match = TASK_LINE_RE.match(raw_lines[0])
    parts = [first_match.group(1).strip() if first_match else raw_lines[0].strip()]
    for line in raw_lines[1:]:
        stripped = line.strip()
        if not stripped or SUB_BULLET_RE.match(line):
            break
        parts.append(stripped)
    return normalize_title(" ".join(parts))


def _trim_outer_blanks(lines: Sequence[str]) -> list[str]:
    start = 0
    end = len(lines)
    while start < end and not lines[start].strip():
        start += 1
    while end > start and not lines[end - 1].strip():
        end -= 1
    return list(lines[start:end])


def _consume_task_block(lines: list[str], start: int) -> tuple[TodoItem, int]:
    block = [lines[start]]
    idx = start + 1
    while idx < len(lines):
        line = lines[idx]
        if not line.startswith((" ", "\t")):
            break
        block.append(line)
        idx += 1
    return TodoItem(title=_extract_item_title(block), raw_lines=tuple(block)), idx


def parse_todo_document(content: str) -> TodoDocument:
    """Parse markdown into prefix lines, top-level task items, and suffix lines."""
    lines = content.splitlines()
    prefix: list[str] = []
    items: list[TodoItem] = []
    suffix: list[str] = []

    idx = 0
    while idx < len(lines) and TASK_LINE_RE.match(lines[idx]) is None:
        prefix.append(lines[idx])
        idx += 1

    while idx < len(lines):
        if TASK_LINE_RE.match(lines[idx]) is not None:
            item, idx = _consume_task_block(lines, idx)
            items.append(item)
            continue
        if not lines[idx].strip() and idx + 1 < len(lines) and TASK_LINE_RE.match(lines[idx + 1]):
            idx += 1
            continue
        suffix.extend(lines[idx:])
        break

    return TodoDocument(
        prefix_lines=tuple(prefix),
        items=tuple(items),
        suffix_lines=tuple(suffix),
    )


def format_todo_item(
    title: str,
    details: Sequence[str] = (),
    *,
    line_length: int = 80,
) -> tuple[str, ...]:
    """Format a bold checklist item and indented sub-bullets wrapped to line_length."""
    clean_title = normalize_title(title)
    if not clean_title:
        raise ValueError("TODO item title must not be empty.")

    lines = textwrap.wrap(
        f"**{clean_title}**",
        width=line_length,
        initial_indent="- [ ] ",
        subsequent_indent="  ",
        break_long_words=False,
        break_on_hyphens=False,
    )
    for detail in details:
        clean_detail = " ".join(LEADING_BULLET_RE.sub("", detail.strip()).split())
        if not clean_detail:
            continue
        lines.extend(
            textwrap.wrap(
                clean_detail,
                width=line_length,
                initial_indent="  - ",
                subsequent_indent="    ",
                break_long_words=False,
                break_on_hyphens=False,
            )
        )
    return tuple(lines)


def _prepare_prefix(prefix_lines: tuple[str, ...], default_heading: str) -> list[str]:
    kept = [line for line in prefix_lines if line.strip() != EMPTY_PLACEHOLDER]
    trimmed = _trim_outer_blanks(kept)
    return trimmed if trimmed else [default_heading]


def render_todo_document(
    doc: TodoDocument, *, default_heading: str = "# TODO"
) -> str:
    """Render a TodoDocument back to normalized, markdownlint-friendly markdown."""
    prefix = _prepare_prefix(doc.prefix_lines, default_heading)
    output = [*prefix, ""]
    if doc.items:
        for item in doc.items:
            output.extend(item.raw_lines)
    else:
        output.append(EMPTY_PLACEHOLDER)

    suffix = _trim_outer_blanks(doc.suffix_lines)
    if suffix:
        output.extend(["", *suffix])

    return "\n".join(output).rstrip() + "\n"


def add_todo_item_markdown(
    content: str | None,
    *,
    title: str,
    details: Sequence[str] = (),
    default_heading: str = "# TODO",
) -> str:
    """Append a formatted TODO item, rejecting case-insensitive duplicate titles."""
    clean_title = normalize_title(title)
    raw_lines = format_todo_item(title, details)

    if content is None or not content.strip():
        doc = TodoDocument(prefix_lines=(default_heading, ""), items=(), suffix_lines=())
    else:
        doc = parse_todo_document(content)

    needle = clean_title.lower()
    for existing in doc.items:
        if normalize_title(existing.title).lower() == needle:
            raise ValueError(f"Duplicate TODO item: '{clean_title}' already exists.")

    updated = TodoDocument(
        prefix_lines=doc.prefix_lines,
        items=(*doc.items, TodoItem(title=clean_title, raw_lines=raw_lines)),
        suffix_lines=doc.suffix_lines,
    )
    return render_todo_document(updated, default_heading=default_heading)


def _item_matches(item: TodoItem, needle: str) -> bool:
    if needle in item.title.lower():
        return True
    return needle in "\n".join(item.raw_lines).lower()


def _find_single_match_index(items: tuple[TodoItem, ...], query: str) -> int:
    needle = query.lower()
    matched = [idx for idx, item in enumerate(items) if _item_matches(item, needle)]
    if not matched:
        raise ValueError(f"No TODO item matched '{query}'.")
    if len(matched) > 1:
        titles = ", ".join(items[idx].title for idx in matched)
        raise ValueError(
            f"Ambiguous match '{query}' matched {len(matched)} items: {titles}. "
            + "Use a more specific substring."
        )
    return matched[0]


def remove_todo_item_markdown(content: str, *, match: str) -> tuple[str, str]:
    """Remove the single TODO item matching a case-insensitive substring query."""
    query = match.strip()
    if not query:
        raise ValueError("Remove match query must not be empty.")

    doc = parse_todo_document(content)
    drop_idx = _find_single_match_index(doc.items, query)
    removed = doc.items[drop_idx]
    remaining = doc.items[:drop_idx] + doc.items[drop_idx + 1 :]
    updated = TodoDocument(
        prefix_lines=doc.prefix_lines,
        items=remaining,
        suffix_lines=doc.suffix_lines,
    )
    return render_todo_document(updated), removed.title


__all__ = [
    "EMPTY_PLACEHOLDER",
    "TodoDocument",
    "TodoItem",
    "add_todo_item_markdown",
    "format_todo_item",
    "normalize_title",
    "parse_todo_document",
    "remove_todo_item_markdown",
    "render_todo_document",
]
