"""Cross-check active workshops and TODO paths against specs and git stashes."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
import re
from typing import Literal

from agent_kit_common import (
    DRIVE_ATDD_GLOB,
    GitRunner,
    load_repo_config,
    resolve_drive_folders,
    resolve_todo_filename,
    run_git,
    to_file_uri,
)
import workshop_parser


BACKTICK_RE = re.compile(r"`([^`]+)`")
CoverageStatus = Literal["Implemented", "Stashed WIP", "Missing"]


@dataclass(frozen=True, slots=True)
class TodoPathCheck:
    """Existence check result for a repo-relative path referenced in todo.md."""

    path: str
    exists: bool


@dataclass(frozen=True, slots=True)
class CrossCheckItem:
    """Scenario pre-cross-check status against spec index and git stashes."""

    workshop: str
    scenario: str
    target_spec: str
    status: CoverageStatus


def _is_repo_path_token(token: str) -> bool:
    clean = token.strip()
    bad_chars = ("*", "?", " ", "<", ">", "{", "}")
    return (
        "/" in clean
        and "://" not in clean
        and not clean.startswith(("/", "~"))
        and not any(ch in clean for ch in bad_chars)
    )


def _open_todo_lines(todo_content: str) -> list[str]:
    kept: list[str] = []
    in_open = False
    for line in todo_content.splitlines():
        if workshop_parser.UNCHECKED_LINE_RE.match(line):
            in_open = True
        elif workshop_parser.CHECKED_LINE_RE.match(line) or (
            line.strip() and not line.startswith((" ", "\t"))
        ):
            in_open = False
        if in_open:
            kept.append(line)
    return kept


def extract_todo_referenced_paths(todo_content: str) -> tuple[str, ...]:
    """Extract sorted unique repo-relative file paths from unchecked TODO items."""
    paths = {
        match.strip().rstrip("/")
        for line in _open_todo_lines(todo_content)
        for match in BACKTICK_RE.findall(line)
        if _is_repo_path_token(match)
    }
    return tuple(sorted(paths))


def check_todo_paths(repo_root: Path, todo_content: str) -> tuple[TodoPathCheck, ...]:
    """Check whether each repo-relative path referenced in unchecked TODOs exists."""
    return tuple(
        TodoPathCheck(path=rel, exists=(repo_root / rel).exists())
        for rel in extract_todo_referenced_paths(todo_content)
    )


def _classify_scenario(
    scenario: workshop_parser.ScenarioRow, index_blob: str, all_stashed: Sequence[str]
) -> CoverageStatus:
    name_norm = scenario.name.strip().lower()
    if name_norm and name_norm in index_blob:
        return "Implemented"
    if scenario.target_spec:
        target = scenario.target_spec.lower()
        target_name = PurePosixPath(scenario.target_spec).name.lower()
        if any(PurePosixPath(p).name.lower() == target_name or target in p.lower() for p in all_stashed):
            return "Stashed WIP"
    return "Missing"


def _check_single_workshop(
    ws: workshop_parser.ParsedWorkshop, index_blob: str, all_stashed: Sequence[str]
) -> tuple[list[CrossCheckItem], bool]:
    statuses: list[CoverageStatus] = [
        _classify_scenario(row, index_blob, all_stashed) for row in ws.scenarios
    ]
    ws_items = [
        CrossCheckItem(ws.filename, row.name, row.target_spec, st)
        for row, st in zip(ws.scenarios, statuses, strict=True)
    ]
    is_ready = bool(statuses) and not ws.unchecked_tasks and set(statuses) == {"Implemented"}
    return ws_items, is_ready


def cross_check_workshops(
    workshops: Sequence[workshop_parser.ParsedWorkshop],
    spec_index_lines: Sequence[str],
    stashed_files: Mapping[str, Sequence[str]],
) -> tuple[list[CrossCheckItem], list[str]]:
    """Classify scenario rows against spec index and stashed file lists."""
    index_blob = "\n".join(spec_index_lines).lower()
    all_stashed = [path for files in stashed_files.values() for path in files]
    items: list[CrossCheckItem] = []
    ready_to_close: list[str] = []
    for ws in workshops:
        ws_items, is_ready = _check_single_workshop(ws, index_blob, all_stashed)
        items.extend(ws_items)
        if is_ready:
            ready_to_close.append(ws.filename)
    return items, ready_to_close


def _format_scenario_row(item: CrossCheckItem) -> str:
    suffix = f" (`{item.target_spec}`)" if item.target_spec else ""
    return f"- [{item.status}] `{item.workshop}`: {item.scenario}{suffix}"


def _format_stash_row(ref: str, files: Sequence[str]) -> str:
    joined = ", ".join(f"`{path}`" for path in files) or "(none)"
    return f"- `{ref}`: {joined}"


def _format_path_row(check: TodoPathCheck) -> str:
    return f"- [{'exists' if check.exists else 'missing'}] `{check.path}`"


def _flatten_sections(sections: Sequence[tuple[str, list[str]]]) -> list[str]:
    out: list[str] = []
    for heading, rows in sections:
        if rows:
            out.extend((heading, *rows))
    return out


def format_cross_check_section(
    items: Sequence[CrossCheckItem],
    ready_to_close: Sequence[str],
    todo_paths: Sequence[TodoPathCheck],
    stashed_files: Mapping[str, Sequence[str]],
) -> list[str]:
    """Format the pre-cross-check summary section, or [] when nothing applies."""
    sections = (
        ("Scenarios:", [_format_scenario_row(item) for item in items]),
        ("Ready to close:", [f"- `{name}`" for name in ready_to_close]),
        ("Stashed files:", [_format_stash_row(ref, files) for ref, files in stashed_files.items()]),
        ("TODO referenced paths:", [_format_path_row(check) for check in todo_paths]),
    )
    body = _flatten_sections(sections)
    return ["\n=== PRE-CROSS-CHECK SUMMARY ===", *body] if body else []


def collect_stashed_files(
    repo_root: Path, git_runner: GitRunner = run_git
) -> dict[str, tuple[str, ...]]:
    """Return {stash_ref: (changed_paths...)} using `git stash show --name-only`."""
    code, stash_out, _ = git_runner(["stash", "list"], repo_root)
    if code != 0 or not stash_out:
        return {}
    result: dict[str, tuple[str, ...]] = {}
    for entry in stash_out.splitlines():
        ref = entry.split(":", 1)[0].strip()
        f_code, f_out, _ = git_runner(["stash", "show", "--name-only", ref], repo_root)
        if f_code == 0:
            result[ref] = tuple(line.strip() for line in f_out.splitlines() if line.strip())
    return result


def _is_active_workshop(md_file: Path, content: str, todo_filename: str) -> bool:
    if not md_file.name.startswith("three-amigos-"):
        return False
    return workshop_parser.classify_completed_doc(md_file, content, todo_filename=todo_filename) is None


def _scan_docs(
    repo_root: Path, folders: list[Path], todo_filename: str
) -> tuple[list[workshop_parser.ParsedWorkshop], list[TodoPathCheck]]:
    md_files = sorted(f for folder in folders for f in folder.iterdir() if f.is_file() and f.suffix == ".md")
    workshops: list[workshop_parser.ParsedWorkshop] = []
    todo_checks: list[TodoPathCheck] = []
    for md_file in md_files:
        content = md_file.read_text(encoding="utf-8")
        if md_file.name == todo_filename:
            todo_checks.extend(check_todo_paths(repo_root, content))
        elif _is_active_workshop(md_file, content, todo_filename):
            workshops.append(workshop_parser.parse_active_workshop(md_file.name, to_file_uri(md_file), content))
    return workshops, todo_checks


def collect_pre_cross_check(
    repo_root: Path,
    *,
    drive_glob: str = DRIVE_ATDD_GLOB,
    drive_dir: Path | None = None,
    repo_config: Mapping[str, object] | None = None,
    spec_index_lines: Sequence[str] = (),
    git_runner: GitRunner = run_git,
) -> list[str]:
    """Cross-check active workshops and TODO paths against specs and git stashes."""
    config = repo_config if repo_config is not None else load_repo_config(repo_root)
    folders = resolve_drive_folders(
        drive_glob, drive_dir=drive_dir, repo_root=repo_root,
        repo_config=config, git_runner=git_runner,
    )
    active_workshops, todo_checks = _scan_docs(repo_root, folders, resolve_todo_filename(config))
    stashed_files = collect_stashed_files(repo_root, git_runner=git_runner)
    items, ready = cross_check_workshops(active_workshops, spec_index_lines, stashed_files)
    return format_cross_check_section(items, ready, todo_checks, stashed_files)


__all__ = [
    "CoverageStatus",
    "CrossCheckItem",
    "TodoPathCheck",
    "check_todo_paths",
    "collect_pre_cross_check",
    "collect_stashed_files",
    "cross_check_workshops",
    "extract_todo_referenced_paths",
    "format_cross_check_section",
]
