#!/usr/bin/env python3
"""Read-only context snapshotter for Three Amigos specification workshops."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Mapping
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
    DRIVE_ATDD_GLOB,
    GitRunner,
    GlobFn,
    load_repo_config,
    resolve_drive_folders,
    run_git,
    to_file_uri,
)

import glob as _glob  # noqa: E402


SUITE_RE = re.compile(r'@Suite\("([^"]+)"\)')
TEST_RE = re.compile(r'@Test\("([^"]+)"\)')
FUNC_NAME_RE = re.compile(r"\bfunc\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(")
STRUCT_RE = re.compile(r"\bstruct\s+([A-Za-z_][A-Za-z0-9_]*)\b")
PUBLIC_DSL_STRUCT_RE = re.compile(r"\bpublic\s+struct\s+([A-Za-z_][A-Za-z0-9_]*DSL)\b")
PUBLIC_PROTOCOL_RE = re.compile(r"\bpublic\s+protocol\s+([A-Za-z_][A-Za-z0-9_]*)\b")
TOP_LEVEL_TYPE_RE = re.compile(
    r"^(?:(?:@[A-Za-z_][A-Za-z0-9_]*(?:\([^)]*\))?|"
    r"public|internal|open|final|nonisolated)\s+)*"
    r"(protocol|struct|class|enum|actor)\s+([A-Za-z_][A-Za-z0-9_]*)\b"
)
ENUM_CASE_RE = re.compile(r"^case\s+(.+)$")
NESTED_PUBLIC_ENUM_RE = re.compile(
    r"^(?:(?:nonisolated|public)\s+)*public\s+enum\s+([A-Za-z_][A-Za-z0-9_]*)\b"
)
PRIVATE_MODIFIER_RE = re.compile(r"\b(?:private|fileprivate)\b")
SOURCE_LOC_PARAM_RE = re.compile(
    r",?\s*sourceLocation:\s*SourceLocation\s*=\s*#_sourceLocation"
)

VALID_PROFILES = ("generic", "swift-hexagonal")


def resolve_config_path(
    repo_root: Path, config: Mapping[str, Any], key: str, default: str
) -> tuple[Path, str]:
    raw = config.get(key)
    rel_str = raw.strip() if isinstance(raw, str) and raw.strip() else default
    candidate = Path(rel_str)
    resolved = candidate if candidate.is_absolute() else repo_root / candidate
    return resolved, rel_str


def _normalize_signature(raw: str) -> str:
    collapsed = re.sub(r"\s+", " ", raw.strip())
    collapsed = collapsed.replace("( ", "(").replace(" )", ")").replace(" ,", ",")
    collapsed = SOURCE_LOC_PARAM_RE.sub("", collapsed)
    collapsed = re.sub(r"\(\s*,\s*", "(", collapsed)
    collapsed = re.sub(r"\s+", " ", collapsed).strip()
    return collapsed


def _collect_func_signature(lines: list[str], start_idx: int) -> tuple[str, int]:
    """Collect a possibly multi-line Swift func signature up to '{' or EOL."""
    parts: list[str] = []
    paren_depth = 0
    saw_paren = False
    idx = start_idx

    while idx < len(lines):
        line = lines[idx].strip()
        parts.append(line)
        for ch in line:
            if ch == "(":
                paren_depth += 1
                saw_paren = True
            elif ch == ")":
                paren_depth -= 1
            elif ch == "{" and (not saw_paren or paren_depth <= 0):
                joined = " ".join(parts)
                before_brace = joined.split("{", 1)[0].strip()
                return _normalize_signature(before_brace), idx
        if saw_paren and paren_depth <= 0 and "{" not in line:
            return _normalize_signature(" ".join(parts)), idx
        idx += 1

    return _normalize_signature(" ".join(parts)), len(lines) - 1


def find_swift_files(directory: Path) -> list[Path]:
    """Return sorted .swift files recursively, skipping hidden subtrees."""
    return sorted(
        path
        for path in directory.rglob("*.swift")
        if path.is_file()
        and not any(
            part.startswith(".")
            for part in path.relative_to(directory).parts
        )
    )


def extract_specs(
    repo_root: Path, specs_rel: str = "Tests/Specs"
) -> list[str]:
    """Extract @Suite and @Test scenarios from Swift spec files."""
    specs_dir = repo_root / specs_rel
    if not specs_dir.is_dir():
        return [f"({specs_rel} directory not found)"]

    lines: list[str] = []
    for path in find_swift_files(specs_dir):
        text = path.read_text(encoding="utf-8")
        file_lines = text.splitlines()
        suite_match = SUITE_RE.search(text)
        struct_match = STRUCT_RE.search(text)
        rel = path.relative_to(repo_root).as_posix()
        suite_desc = suite_match.group(1) if suite_match else "(no @Suite)"
        struct_name = struct_match.group(1) if struct_match else path.stem
        lines.append(f"- `{rel}` — `@Suite(\"{suite_desc}\")` `struct {struct_name}`")

        pending_test_desc: str | None = None
        for file_line in file_lines:
            test_match = TEST_RE.search(file_line)
            if test_match:
                pending_test_desc = test_match.group(1)
                continue
            if pending_test_desc is not None:
                func_match = FUNC_NAME_RE.search(file_line)
                if func_match:
                    lines.append(
                        f"  - `{func_match.group(1)}()`: \"{pending_test_desc}\""
                    )
                    pending_test_desc = None
                elif file_line.strip() and not file_line.strip().startswith("@"):
                    pending_test_desc = None

    return lines or ["(no spec files found)"]


def extract_dsl_surface(
    repo_root: Path, dsl_rel: str = "Tests/Dsl"
) -> list[str]:
    """Extract public DSL methods from Swift DSL files."""
    dsl_dir = repo_root / dsl_rel
    if not dsl_dir.is_dir():
        return [f"({dsl_rel} directory not found)"]

    lines: list[str] = []
    for path in find_swift_files(dsl_dir):
        file_lines = path.read_text(encoding="utf-8").splitlines()
        rel = path.relative_to(repo_root).as_posix()
        current_dsl: str | None = None
        brace_depth = 0
        dsl_depth: int | None = None
        methods: list[str] = []

        idx = 0
        while idx < len(file_lines):
            stripped = file_lines[idx].strip()
            if current_dsl is None:
                match = PUBLIC_DSL_STRUCT_RE.search(stripped)
                if match:
                    current_dsl = match.group(1)
                    dsl_depth = brace_depth
            if current_dsl is not None and dsl_depth is not None:
                if brace_depth == dsl_depth + 1 and re.match(
                    r"^public\s+func\s+", stripped
                ):
                    sig, end_idx = _collect_func_signature(file_lines, idx)
                    sig_no_public = re.sub(r"^public\s+", "", sig)
                    methods.append(sig_no_public)
                    for span_idx in range(idx, end_idx + 1):
                        brace_depth += file_lines[span_idx].count("{")
                        brace_depth -= file_lines[span_idx].count("}")
                    idx = end_idx + 1
                    if brace_depth <= dsl_depth:
                        lines.append(f"- `{current_dsl}` (`{rel}`):")
                        for method in methods:
                            lines.append(f"  - `{method}`")
                        current_dsl = None
                        dsl_depth = None
                        methods = []
                    continue

            brace_depth += stripped.count("{") - stripped.count("}")
            if current_dsl is not None and dsl_depth is not None and brace_depth <= dsl_depth:
                lines.append(f"- `{current_dsl}` (`{rel}`):")
                for method in methods:
                    lines.append(f"  - `{method}`")
                current_dsl = None
                dsl_depth = None
                methods = []
            idx += 1

    return lines or ["(no DSL structs found)"]


def extract_driver_protocols(
    repo_root: Path, driver_rel: str = "Tests/Driver"
) -> list[str]:
    """Extract driver protocols and methods from DriverProtocols.swift."""
    proto_file = repo_root / driver_rel / "DriverProtocols.swift"
    if not proto_file.is_file():
        return [f"({driver_rel}/DriverProtocols.swift not found)"]

    file_lines = proto_file.read_text(encoding="utf-8").splitlines()
    lines: list[str] = [f"- `{driver_rel}/DriverProtocols.swift`:"]
    current_proto: str | None = None
    brace_depth = 0
    proto_depth: int | None = None

    idx = 0
    while idx < len(file_lines):
        stripped = file_lines[idx].strip()
        if current_proto is None:
            match = PUBLIC_PROTOCOL_RE.search(stripped)
            if match:
                current_proto = match.group(1)
                proto_depth = brace_depth
                lines.append(f"  - `protocol {current_proto}`")
        elif proto_depth is not None and brace_depth == proto_depth + 1:
            if stripped.startswith("func ") or " func " in stripped:
                sig, end_idx = _collect_func_signature(file_lines, idx)
                lines.append(f"    - `{sig}`")
                idx = end_idx + 1
                continue

        brace_depth += stripped.count("{") - stripped.count("}")
        if current_proto is not None and proto_depth is not None and brace_depth <= proto_depth:
            current_proto = None
            proto_depth = None
        idx += 1

    return lines


def _strip_comments_and_strings(line: str, state: dict[str, object]) -> str:
    """Replace Swift comments and string contents with spaces while keeping braces accurate."""
    out: list[str] = []
    i = 0
    n = len(line)
    in_block_comment = bool(state["block_comment"])
    in_string = bool(state["in_string"])
    interp_parens: list[int] = state["interp_parens"]  # type: ignore[assignment]

    while i < n:
        ch = line[i]
        nxt = line[i + 1] if i + 1 < n else ""

        if in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                out.extend([" ", " "])
                i += 2
            else:
                out.append(" ")
                i += 1
            continue

        if in_string:
            if ch == "\\":
                if nxt == "(":
                    interp_parens.append(1)
                    in_string = False
                    out.extend([" ", " "])
                    i += 2
                else:
                    out.extend([" ", " "] if i + 1 < n else [" "])
                    i += 2
            elif ch == '"':
                in_string = False
                out.append(" ")
                i += 1
            else:
                out.append(" ")
                i += 1
            continue

        if ch == "/" and nxt == "/":
            break
        if ch == "/" and nxt == "*":
            in_block_comment = True
            out.extend([" ", " "])
            i += 2
            continue
        if ch == '"':
            in_string = True
            out.append(" ")
            i += 1
            continue
        if interp_parens:
            if ch == "(":
                interp_parens[-1] += 1
            elif ch == ")":
                interp_parens[-1] -= 1
                if interp_parens[-1] == 0:
                    interp_parens.pop()
                    in_string = True
                    out.append(" ")
                    i += 1
                    continue

        out.append(ch)
        i += 1

    state["block_comment"] = in_block_comment
    state["in_string"] = in_string
    return "".join(out)


def _summarize_swift_source(path: Path) -> list[str]:
    """Summarize non-private types and public/protocol members in a Swift source file."""
    file_lines = path.read_text(encoding="utf-8").splitlines()
    state: dict[str, object] = {
        "block_comment": False,
        "in_string": False,
        "interp_parens": [],
    }
    summaries: list[str] = []
    brace_depth = 0
    active_kind: str | None = None
    active_depth: int | None = None

    idx = 0
    while idx < len(file_lines):
        raw_line = file_lines[idx]
        code_line = _strip_comments_and_strings(raw_line, state)
        clean_stripped = code_line.strip()

        if brace_depth == 0 and clean_stripped and not PRIVATE_MODIFIER_RE.search(clean_stripped):
            type_match = TOP_LEVEL_TYPE_RE.match(clean_stripped)
            if type_match:
                active_kind = type_match.group(1)
                type_name = type_match.group(2)
                active_depth = 0
                summaries.append(f"  - `{active_kind} {type_name}`")
        elif active_depth is not None and brace_depth == active_depth + 1 and clean_stripped:
            if active_kind == "enum":
                case_match = ENUM_CASE_RE.match(clean_stripped)
                if case_match:
                    summaries.append(f"    - `case {case_match.group(1)}`")

            nested_enum = NESTED_PUBLIC_ENUM_RE.match(clean_stripped)
            if nested_enum:
                summaries.append(f"    - `enum {nested_enum.group(1)}`")

            is_func = (
                active_kind == "protocol"
                and re.match(r"^(?:nonisolated\s+)?func\s+", clean_stripped)
            ) or bool(
                re.match(
                    r"^(?:nonisolated\s+|static\s+|mutating\s+)*public\s+(?:nonisolated\s+|static\s+|mutating\s+)*func\s+",
                    clean_stripped,
                )
            )
            if not is_func and active_kind != "protocol":
                is_func = bool(
                    re.match(
                        r"^(?:public|nonisolated\s+public)\s+func\s+",
                        clean_stripped,
                    )
                )
            if is_func:
                sig, end_idx = _collect_func_signature(file_lines, idx)
                sig = re.sub(r"\b(?:public|nonisolated)\s+", "", sig).strip()
                summaries.append(f"    - `{sig}`")
                brace_depth += code_line.count("{") - code_line.count("}")
                for span_idx in range(idx + 1, end_idx + 1):
                    span_code = _strip_comments_and_strings(file_lines[span_idx], state)
                    brace_depth += span_code.count("{") - span_code.count("}")
                if brace_depth <= active_depth:
                    active_kind = None
                    active_depth = None
                idx = end_idx + 1
                continue

        brace_depth += code_line.count("{") - code_line.count("}")
        if active_depth is not None and brace_depth <= active_depth:
            active_kind = None
            active_depth = None
        idx += 1

    return summaries


def extract_sources_map(
    repo_root: Path, sources_rel: str = "Sources"
) -> list[str]:
    """Summarize Hexagonal layers under sources_rel (Domain, Adapters, UI, root)."""
    sources_dir = repo_root / sources_rel
    if not sources_dir.is_dir():
        return [f"({sources_rel} directory not found)"]

    sections = [
        (
            f"Domain (`{sources_rel}/Domain/`)",
            find_swift_files(sources_dir / "Domain")
            if (sources_dir / "Domain").is_dir()
            else [],
        ),
        (
            f"Adapters (`{sources_rel}/Adapters/`)",
            find_swift_files(sources_dir / "Adapters")
            if (sources_dir / "Adapters").is_dir()
            else [],
        ),
        (
            f"UI (`{sources_rel}/UI/`)",
            find_swift_files(sources_dir / "UI")
            if (sources_dir / "UI").is_dir()
            else [],
        ),
        (
            f"Composition Root (`{sources_rel}/`)",
            sorted(sources_dir.glob("*.swift")),
        ),
    ]

    lines: list[str] = []
    for title, files in sections:
        lines.append(f"### {title}")
        if not files:
            lines.append("- (none)")
            continue
        for path in files:
            rel = path.relative_to(repo_root).as_posix()
            lines.append(f"- `{rel}`")
            lines.extend(_summarize_swift_source(path))
    return lines


def list_directory_files(repo_root: Path, rel_dir: str) -> list[str]:
    """List sorted non-hidden files under rel_dir for generic repo snapshots."""
    target = repo_root / rel_dir
    if not target.is_dir():
        return [f"({rel_dir} directory not found)"]

    files = sorted(
        p
        for p in target.rglob("*")
        if p.is_file()
        and not any(part.startswith(".") or part == "__pycache__" for part in p.parts)
    )
    if not files:
        return ["- (none)"]
    return [f"- `{p.relative_to(repo_root).as_posix()}`" for p in files]


def collect_existing_workshops(
    drive_glob: str = DRIVE_ATDD_GLOB,
    *,
    drive_dir: Path | None = None,
    repo_root: Path = Path.cwd(),
    repo_config: Mapping[str, Any] | None = None,
    git_runner: GitRunner = run_git,
    env: Mapping[str, str] | None = None,
    glob_fn: GlobFn = _glob.glob,
) -> tuple[list[str], list[str]]:
    """List existing three-amigos-*.md workshop docs in external ATDD docs dir."""
    errors: list[str] = []
    folders = resolve_drive_folders(
        drive_glob,
        drive_dir=drive_dir,
        repo_root=repo_root,
        repo_config=repo_config,
        git_runner=git_runner,
        env=env,
        glob_fn=glob_fn,
    )
    if not folders:
        target = str(drive_dir) if drive_dir is not None else drive_glob
        errors.append(f"ATDD Drive folder not found or inaccessible: {target}")
        return [], errors

    workshop_files = sorted(
        f
        for folder in folders
        for f in folder.iterdir()
        if f.is_file() and f.name.startswith("three-amigos-") and f.suffix == ".md"
    )
    if not workshop_files:
        return ["- (none)"], errors

    lines: list[str] = []
    for doc in workshop_files:
        try:
            first_h1 = next(
                (
                    line[2:].strip()
                    for line in doc.read_text(encoding="utf-8").splitlines()
                    if line.startswith("# ")
                ),
                "(untitled)",
            )
        except OSError as exc:
            errors.append(f"Failed to read {doc}: {exc}")
            continue
        lines.append(f"- `{doc.name}` — {first_h1} ({to_file_uri(doc)})")

    return lines, errors


def build_snapshot(
    repo_root: Path,
    *,
    profile: str | None = None,
    include_drive: bool = True,
    drive_glob: str = DRIVE_ATDD_GLOB,
    drive_dir: Path | None = None,
    git_runner: GitRunner = run_git,
) -> tuple[str, list[str]]:
    """Assemble the markdown context snapshot for Three Amigos."""
    config = load_repo_config(repo_root)
    raw_profile = profile or config.get("snapshot_profile") or "generic"
    if raw_profile not in VALID_PROFILES:
        raise ValueError(
            f"Unsupported snapshot profile '{raw_profile}'; expected one of {VALID_PROFILES}"
        )

    _, specs_rel = resolve_config_path(repo_root, config, "specs_dir", "Tests/Specs")
    _, dsl_rel = resolve_config_path(repo_root, config, "dsl_dir", "Tests/Dsl")
    _, driver_rel = resolve_config_path(repo_root, config, "driver_dir", "Tests/Driver")
    _, sources_rel = resolve_config_path(repo_root, config, "sources_dir", "Sources")

    if raw_profile == "swift-hexagonal":
        sections: list[str] = [
            "# Three Amigos Context Snapshot",
            "",
            f"## Existing Specs (`{specs_rel}/`)",
            *extract_specs(repo_root, specs_rel),
            "",
            f"## Existing DSL Surface (`{dsl_rel}/`)",
            *extract_dsl_surface(repo_root, dsl_rel),
            "",
            f"## Driver Protocols (`{driver_rel}/`)",
            *extract_driver_protocols(repo_root, driver_rel),
            "",
            f"## Hexagonal Source Map (`{sources_rel}/`)",
            *extract_sources_map(repo_root, sources_rel),
        ]
    else:
        sections = [
            "# Three Amigos Context Snapshot",
            "",
            f"## Specs (`{specs_rel}/`)",
            *list_directory_files(repo_root, specs_rel),
            "",
            f"## DSL (`{dsl_rel}/`)",
            *list_directory_files(repo_root, dsl_rel),
            "",
            f"## Drivers (`{driver_rel}/`)",
            *list_directory_files(repo_root, driver_rel),
            "",
            f"## Sources (`{sources_rel}/`)",
            *list_directory_files(repo_root, sources_rel),
        ]

    errors: list[str] = []
    if include_drive:
        workshop_lines, drive_errors = collect_existing_workshops(
            drive_glob=drive_glob,
            drive_dir=drive_dir,
            repo_root=repo_root,
            repo_config=config,
            git_runner=git_runner,
        )
        errors.extend(drive_errors)
        if workshop_lines:
            sections.extend(["", "## Existing Drive Workshops", *workshop_lines])

    return "\n".join(sections), errors


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Snapshot specs, DSL, drivers, sources, and Drive workshops."
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path.cwd(),
        help="Repository root (default: current directory).",
    )
    parser.add_argument(
        "--profile",
        choices=VALID_PROFILES,
        default=None,
        help="Snapshot profile (overrides .agents/project.json snapshot_profile).",
    )
    parser.add_argument(
        "--drive-dir",
        type=Path,
        default=None,
        help="Explicit ATDD docs folder (overrides env, .agents/project.json, and default glob).",
    )
    parser.add_argument(
        "--no-drive",
        action="store_true",
        help="Skip external workshop lookup.",
    )
    return parser.parse_args(argv)


def main(
    argv: list[str] | None = None,
    *,
    drive_glob: str = DRIVE_ATDD_GLOB,
    git_runner: GitRunner = run_git,
) -> int:
    """CLI entry point."""
    args = parse_args(argv)
    try:
        snapshot, errors = build_snapshot(
            args.repo,
            profile=args.profile,
            include_drive=not args.no_drive,
            drive_glob=drive_glob,
            drive_dir=args.drive_dir,
            git_runner=git_runner,
        )
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(snapshot)
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
