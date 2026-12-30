#!/usr/bin/env python3
"""Validates and saves Three Amigos workshop conclusions to external ATDD docs."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
import glob as _glob
import io
from pathlib import Path
import re
import sys
from typing import Any, cast

sys.dont_write_bytecode = True

_SCRIPT_DIR = Path(__file__).resolve().parent
for _parent in _SCRIPT_DIR.parents:
    _lib_dir = _parent / "lib"
    if (_lib_dir / "agent_kit_common.py").is_file():
        if str(_lib_dir) not in sys.path:
            sys.path.insert(0, str(_lib_dir))
        break

from agent_kit_common import (
    DRIVE_ATDD_GLOB, GitRunner, GlobFn, lint_external_markdown,
    load_repo_config, resolve_drive_folders, resolve_repo_root, run_git,
    run_markdownlint, to_file_uri,
)


SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
HEADING_RE = re.compile(r"^#{2,3}\s+(.+)$")
H1_RE = re.compile(r"^#\s+\S")
BLOCKER_RE = re.compile(r"\[blocker\]", re.IGNORECASE)
SPLIT_RE = re.compile(r"\[split\?\]", re.IGNORECASE)


def normalize_slug(raw: str) -> str:
    """Validate a feature slug and return canonical 'three-amigos-<slug>.md'."""
    candidate = raw.strip()
    if not candidate or "/" in candidate or "\\" in candidate or ".." in candidate:
        raise ValueError(
            f"Invalid workshop slug '{raw}': must be kebab-case without paths."
        )

    if candidate.startswith("three-amigos-"):
        candidate = candidate[len("three-amigos-") :]
    if candidate.endswith(".md"):
        candidate = candidate[: -len(".md")]

    if not SLUG_RE.match(candidate):
        raise ValueError(
            f"Invalid workshop slug '{raw}': use lowercase letters, digits, and hyphens."
        )
    return f"three-amigos-{candidate}.md"


def validate_workshop_markdown(
    content: str,
    *,
    required_layers: list[str] | None = None,
) -> list[str]:
    """Verify workshop sections, Given/When/Then table, and no blockers/splits."""
    errors: list[str] = []
    stripped = content.strip()
    if not stripped:
        return ["Workshop markdown is empty."]

    lines = stripped.splitlines()
    if not any(H1_RE.match(line) for line in lines):
        errors.append("Missing top-level '# ' H1 title.")

    if BLOCKER_RE.search(stripped):
        errors.append("Unresolved '[Blocker]' tags remain; resolve before persisting.")

    if SPLIT_RE.search(stripped):
        errors.append("Unresolved '[Split?]' tags remain; resolve before persisting.")

    headings = [
        match.group(1).lower()
        for line in lines
        if (match := HEADING_RE.match(line.strip()))
    ]

    required_groups: list[tuple[str, tuple[str, ...]]] = [
        ("slice sequence", ("slice", "work item", "iteration")),
        ("existing specs / DSL baseline", ("existing", "baseline", "dsl", "coverage")),
        ("finalized rules / decisions", ("rule", "decision", "scope")),
        (
            "scenario checklist / examples",
            ("scenario", "checklist", "example", "specification"),
        ),
        ("architectural placement", ("architectural", "placement")),
    ]
    for label, keywords in required_groups:
        if not any(any(kw in heading for kw in keywords) for heading in headings):
            errors.append(f"Missing required section heading for {label}.")

    has_gwt_table = any(
        "|" in line and "given" in line.lower() and "then" in line.lower()
        for line in lines
    )
    if not has_gwt_table:
        errors.append(
            "Missing Given/When/Then scenario table (header row with Given and Then)."
        )

    for layer in required_layers or []:
        if layer and layer not in stripped:
            errors.append(
                f"Missing Hexagonal placement reference to '{layer}'."
            )

    return errors


def resolve_target_path(
    filename: str,
    *,
    drive_glob: str = DRIVE_ATDD_GLOB,
    drive_dir: Path | None = None,
    repo_root: Path | None = None,
    repo_config: Mapping[str, Any] | None = None,
    overwrite: bool = False,
    git_runner: GitRunner = run_git,
    env: Mapping[str, str] | None = None,
    glob_fn: GlobFn = _glob.glob,
) -> Path:
    """Resolve and guard the external ATDD target file path."""
    resolved_root = resolve_repo_root(repo_root)
    folders = resolve_drive_folders(
        drive_glob,
        drive_dir=drive_dir,
        repo_root=resolved_root,
        repo_config=repo_config,
        git_runner=git_runner,
        env=env,
        glob_fn=glob_fn,
    )
    if not folders:
        target_hint = str(drive_dir) if drive_dir is not None else drive_glob
        raise FileNotFoundError(
            f"ATDD Drive folder not found or inaccessible: {target_hint}"
        )

    target = folders[0] / filename
    resolved_target = target.resolve()
    resolved_repo = resolved_root.resolve()
    if resolved_target.is_relative_to(resolved_repo):
        raise ValueError(
            f"Refusing to write workshop doc inside repository: {resolved_target}"
        )

    if target.exists() and not overwrite:
        raise FileExistsError(
            f"Workshop file already exists (pass --overwrite to replace): {target}"
        )

    return target


def _effective_required_layers(
    config: Mapping[str, Any], cli_layers: list[str] | None
) -> list[str]:
    if cli_layers:
        return [item.strip() for item in cli_layers if item.strip()]
    raw = config.get("required_layers", [])
    if isinstance(raw, list):
        return [i.strip() for i in cast(list[object], raw) if isinstance(i, str) and i.strip()]
    return []


def save_workshop_doc(
    *,
    slug: str,
    content: str,
    repo_root: Path,
    drive_glob: str = DRIVE_ATDD_GLOB,
    drive_dir: Path | None = None,
    required_layers: list[str] | None = None,
    overwrite: bool = False,
    dry_run: bool = False,
    skip_markdownlint: bool = False,
    git_runner: GitRunner = run_git,
    lint_runner: Any = run_markdownlint,
) -> tuple[Path | None, list[str]]:
    """Validate workshop content and write it to the external ATDD folder."""
    config = load_repo_config(repo_root)
    layers = _effective_required_layers(config, required_layers)

    errors = validate_workshop_markdown(content, required_layers=layers)
    try:
        filename = normalize_slug(slug)
    except ValueError as exc:
        errors.append(str(exc))
        return None, errors

    if errors:
        return None, errors

    try:
        target = resolve_target_path(
            filename,
            drive_glob=drive_glob,
            drive_dir=drive_dir,
            repo_root=repo_root,
            repo_config=config,
            overwrite=overwrite,
            git_runner=git_runner,
        )
    except (FileNotFoundError, ValueError, FileExistsError) as exc:
        return None, [str(exc)]

    if dry_run:
        return target, []

    normalized_text = content.rstrip() + "\n"
    try:
        target.write_text(normalized_text, encoding="utf-8")
    except OSError as exc:
        return None, [f"Failed to write {target}: {exc}"]

    if not skip_markdownlint:
        lint_code, lint_output = lint_external_markdown(target, repo_root, lint_runner)
        if lint_code != 0:
            msg = f"markdownlint-cli2 failed ({lint_code}) for {target}"
            if lint_output:
                msg = f"{msg}:\n{lint_output}"
            return target, [msg]

    return target, []


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Validate and save Three Amigos workshop docs externally."
    )
    parser.add_argument(
        "--slug",
        required=True,
        help="Feature slug (e.g. 'refresh-credit' -> three-amigos-refresh-credit.md).",
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=None,
        help="Input markdown file (reads stdin if omitted).",
    )
    parser.add_argument(
        "--drive-dir",
        type=Path,
        default=None,
        help="Explicit ATDD docs folder (overrides env, .agents/project.json, and default glob).",
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path.cwd(),
        help="Repository root used to guard against writing docs inside the repo.",
    )
    parser.add_argument(
        "--require-layer",
        action="append",
        default=[],
        help="Required architectural layer string (overrides .agents/project.json required_layers).",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite an existing workshop file.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and print target path + URI without writing.",
    )
    parser.add_argument(
        "--skip-markdownlint",
        action="store_true",
        help="Skip running markdownlint-cli2 after writing.",
    )
    return parser.parse_args(argv)


def main(
    argv: list[str] | None = None,
    *,
    drive_glob: str = DRIVE_ATDD_GLOB,
    git_runner: GitRunner = run_git,
    lint_runner: Any = run_markdownlint,
    stdin_stream: io.TextIOBase | None = None,
) -> int:
    """CLI entry point."""
    args = parse_args(argv)

    if args.input is not None:
        try:
            content = args.input.read_text(encoding="utf-8")
        except OSError as exc:
            print(
                f"ERROR: Failed to read input file {args.input}: {exc}",
                file=sys.stderr,
            )
            return 1
    else:
        stream = stdin_stream if stdin_stream is not None else sys.stdin
        content = stream.read()

    try:
        target, errors = save_workshop_doc(
            slug=args.slug,
            content=content,
            repo_root=args.repo,
            drive_glob=drive_glob,
            drive_dir=args.drive_dir,
            required_layers=args.require_layer or None,
            overwrite=args.overwrite,
            dry_run=args.dry_run,
            skip_markdownlint=args.skip_markdownlint,
            git_runner=git_runner,
            lint_runner=lint_runner,
        )
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    assert target is not None
    prefix = "Dry run" if args.dry_run else "Saved"
    print(f"{prefix}: {target}")
    print(f"URI: {to_file_uri(target)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
