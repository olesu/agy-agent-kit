#!/usr/bin/env python3
"""Build a shared pre-review bundle and deterministic subagent routing report."""

from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import json
import os
from pathlib import Path
import sys
from typing import cast

import check_layer_diff
from agent_kit_common import GitRunner, load_repo_config, run_git
import review_bundle_renderer
import review_routing


MAX_UNTRACKED_LINES = 400
_GIT_PREFIX = ("-c", "core.quotepath=false")


@dataclass(frozen=True, slots=True)
class BundleCliArgs:
    """Typed CLI arguments for prepare_review_bundle."""

    mode: str | None
    repo: Path
    base: str | None
    staged: bool
    allow_protected: tuple[str, ...]
    output: Path | None
    as_json: bool


def _validate_base(base: str | None) -> str | None:
    if base is None:
        return None
    clean = base.strip()
    if clean.startswith("-"):
        raise ValueError(f"Invalid git base ref '{base}': must not start with '-'.")
    return clean or None


def _run_git_text(
    repo_root: Path, args: list[str], git_runner: GitRunner, errors: list[str]
) -> str:
    code, stdout, stderr = git_runner([*_GIT_PREFIX, *args], repo_root)
    if code != 0:
        errors.append(f"git {' '.join(args)} failed: {stderr or stdout or f'exit code {code}'}")
        return ""
    return stdout


def _read_text_if_utf8(file_path: Path) -> tuple[str | None, str | None]:
    try:
        raw = file_path.read_bytes()
    except OSError as exc:
        return None, f"[unreadable: {exc}]"
    if b"\x00" in raw[:4096]:
        return None, "[binary file omitted]"
    try:
        return raw.decode("utf-8"), None
    except UnicodeDecodeError:
        return None, "[non-UTF-8 file omitted]"


def _diff_queries(base: str | None, staged_only: bool) -> list[list[str]]:
    if base:
        cached = ["--cached"] if staged_only else []
        return [["diff", *cached, "--no-renames", "--numstat", base, "--"]]
    if staged_only:
        return [["diff", "--cached", "--no-renames", "--numstat"]]
    return [
        ["diff", "--no-renames", "--numstat"],
        ["diff", "--cached", "--no-renames", "--numstat"],
    ]


def _collect_untracked_paths(
    repo_root: Path, staged_only: bool, git_runner: GitRunner, errors: list[str]
) -> list[str]:
    if staged_only:
        return []
    out = _run_git_text(
        repo_root,
        ["ls-files", "--others", "--exclude-standard"],
        git_runner,
        errors,
    )
    return sorted(
        {
            norm
            for line in out.splitlines()
            if (norm := check_layer_diff.normalize_rel_path(line))
        }
    )


def collect_git_diff_inputs(
    repo_root: Path,
    *,
    base: str | None = None,
    staged_only: bool = False,
    git_runner: GitRunner = run_git,
) -> tuple[list[str], list[str], dict[str, review_routing.FileChurn], list[str]]:
    """Collect changed paths, untracked paths, and per-file churn."""
    clean_base = _validate_base(base)
    tracked_counts: dict[str, tuple[int, int]] = {}
    errors: list[str] = []
    for query in _diff_queries(clean_base, staged_only):
        out = _run_git_text(repo_root, query, git_runner, errors)
        for path, (added, deleted) in review_routing.parse_numstat(out).items():
            prev_add, prev_del = tracked_counts.get(path, (0, 0))
            tracked_counts[path] = (prev_add + added, prev_del + deleted)

    untracked = _collect_untracked_paths(repo_root, staged_only, git_runner, errors)
    churn = {
        path: review_routing.FileChurn(added, deleted, is_untracked=False)
        for path, (added, deleted) in tracked_counts.items()
    }
    for rel in untracked:
        text, _ = _read_text_if_utf8(repo_root / rel)
        line_count = len(text.splitlines()) if text is not None else 0
        churn[rel] = review_routing.FileChurn(line_count, 0, is_untracked=True)
    return sorted({*tracked_counts, *untracked}), untracked, churn, errors


def _run_diff_cmd(
    repo_root: Path,
    extra_args: list[str],
    paths: Sequence[str],
    *,
    base: str | None,
    staged_only: bool,
    git_runner: GitRunner,
) -> str:
    suffix = ["--", *paths] if paths else ["--"]
    if base:
        cached = ["--cached"] if staged_only else []
        cmd = [*_GIT_PREFIX, "diff", *cached, "--no-renames", *extra_args, base, *suffix]
        return git_runner(cmd, repo_root)[1]
    if staged_only:
        cmd = [*_GIT_PREFIX, "diff", "--cached", "--no-renames", *extra_args, *suffix]
        return git_runner(cmd, repo_root)[1]
    if git_runner(["rev-parse", "--verify", "HEAD"], repo_root)[0] == 0:
        cmd = [*_GIT_PREFIX, "diff", "--no-renames", *extra_args, "HEAD", *suffix]
        return git_runner(cmd, repo_root)[1]
    unstaged_cmd = [*_GIT_PREFIX, "diff", "--no-renames", *extra_args, *suffix]
    staged_cmd = [*_GIT_PREFIX, "diff", "--cached", "--no-renames", *extra_args, *suffix]
    unstaged = git_runner(unstaged_cmd, repo_root)[1]
    staged = git_runner(staged_cmd, repo_root)[1]
    return "\n".join(filter(None, (staged, unstaged)))


def _read_untracked_preview(repo_root: Path, rel_path: str) -> str:
    text, note = _read_text_if_utf8(repo_root / rel_path)
    if note is not None or text is None:
        return note or ""
    lines = text.splitlines()
    if len(lines) <= MAX_UNTRACKED_LINES:
        return text
    remaining = len(lines) - MAX_UNTRACKED_LINES
    return "\n".join(lines[:MAX_UNTRACKED_LINES]) + f"\n... ({remaining} more lines truncated)"


def collect_bundle_diffs(
    repo_root: Path,
    routing: review_routing.ReviewRouting,
    *,
    base: str | None = None,
    staged_only: bool = False,
    git_runner: GitRunner = run_git,
) -> tuple[str, str, str, dict[str, str]]:
    """Collect diff stat, inline diff, test --stat, and untracked file contents."""
    clean_base = _validate_base(base)
    diff_stat = _run_diff_cmd(
        repo_root,
        ["--stat"],
        (),
        base=clean_base,
        staged_only=staged_only,
        git_runner=git_runner,
    )
    inline_diff = (
        _run_diff_cmd(
            repo_root,
            [],
            routing.inline_diff_files,
            base=clean_base,
            staged_only=staged_only,
            git_runner=git_runner,
        )
        if routing.inline_diff_files
        else ""
    )
    test_stat = (
        _run_diff_cmd(
            repo_root,
            ["--stat"],
            routing.stat_only_test_files,
            base=clean_base,
            staged_only=staged_only,
            git_runner=git_runner,
        )
        if routing.stat_only_test_files
        else ""
    )
    untracked_contents = {
        rel: _read_untracked_preview(repo_root, rel)
        for rel in routing.untracked_files
    }
    return diff_stat, inline_diff, test_stat, untracked_contents


def prepare_review_bundle(
    repo_root: Path,
    *,
    mode: str,
    base: str | None = None,
    staged_only: bool = False,
    allow_protected: list[str] | None = None,
    output_path: Path | None = None,
    git_runner: GitRunner = run_git,
) -> tuple[str, str, review_routing.ReviewRouting, bool, list[str]]:
    """Run Layer-Diff Gate, compute routing, and optionally write the bundle file."""
    gate_config = check_layer_diff.resolve_gate_config(load_repo_config(repo_root))
    all_paths, _untracked, churn, errors = collect_git_diff_inputs(
        repo_root, base=base, staged_only=staged_only, git_runner=git_runner
    )
    result = check_layer_diff.evaluate_layer_diff(
        all_paths,
        mode=mode,
        gate_config=gate_config,
        allow_protected=allow_protected,
    )
    scope = (
        "staged index"
        if staged_only
        else (f"diff vs {base}" if base else "working tree + staged + untracked")
    )
    gate_report = check_layer_diff.format_report(result, scope=scope)
    routing = review_routing.compute_review_routing(result, churn)
    diff_stat, inline_diff, test_stat, untracked_contents = collect_bundle_diffs(
        repo_root, routing, base=base, staged_only=staged_only, git_runner=git_runner
    )
    bundle_text = review_bundle_renderer.render_review_bundle(
        mode=result.mode,
        gate_report=gate_report,
        gate_passed=result.passed,
        routing=routing,
        diff_stat=diff_stat,
        inline_diff=inline_diff,
        test_stat=test_stat,
        untracked_contents=untracked_contents,
    )
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        _ = output_path.write_text(bundle_text, encoding="utf-8")
    summary_text = review_bundle_renderer.format_routing_summary(
        routing,
        mode=result.mode,
        gate_passed=result.passed,
        bundle_path=output_path,
    )
    return summary_text, bundle_text, routing, result.passed, errors


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run Layer-Diff Gate, route review subagents, and write a shared diff bundle."
    )
    _ = parser.add_argument("--mode", default=None, help="ATDD mode (falls back to ATDD_MODE).")
    _ = parser.add_argument("--repo", type=Path, default=Path.cwd(), help="Repository root.")
    _ = parser.add_argument("--base", default=None, help="Optional git base ref.")
    _ = parser.add_argument(
        "--staged",
        "--staged-only",
        dest="staged",
        action="store_true",
        help="Check staged changes only.",
    )
    _ = parser.add_argument(
        "--allow-protected",
        action="append",
        default=[],
        help="Approved protected path/glob.",
    )
    _ = parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Write markdown bundle to this file path.",
    )
    _ = parser.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="Emit routing decision as JSON.",
    )
    return parser


def _opt_str(data: Mapping[str, object], key: str) -> str | None:
    value = data.get(key)
    return value if isinstance(value, str) else None


def _opt_path(data: Mapping[str, object], key: str) -> Path | None:
    value = data.get(key)
    return value if isinstance(value, Path) else None


def parse_args(argv: Sequence[str] | None = None) -> BundleCliArgs:
    """Parse CLI arguments into a typed BundleCliArgs value."""
    arg_list = list(argv) if argv is not None else None
    data: dict[str, object] = vars(_build_parser().parse_args(arg_list))
    raw_allow = data.get("allow_protected")
    allow = (
        tuple(i for i in cast(list[object], raw_allow) if isinstance(i, str))
        if isinstance(raw_allow, list)
        else ()
    )
    repo = _opt_path(data, "repo")
    return BundleCliArgs(
        mode=_opt_str(data, "mode"),
        repo=repo if repo is not None else Path.cwd(),
        base=_opt_str(data, "base"),
        staged=bool(data.get("staged", False)),
        allow_protected=allow,
        output=_opt_path(data, "output"),
        as_json=bool(data.get("as_json", False)),
    )


def _routing_json(
    mode: str,
    gate_passed: bool,
    output_path: Path | None,
    routing: review_routing.ReviewRouting,
) -> str:
    payload = {
        "mode": mode,
        "gate_passed": gate_passed,
        "bundle_path": str(output_path) if output_path is not None else None,
        "needs_refactorer": routing.needs_refactorer,
        "refactorer_reason": routing.refactorer_reason,
        "needs_atdd_reviewer": routing.needs_atdd_reviewer,
        "atdd_reviewer_reason": routing.atdd_reviewer_reason,
        "atdd_reviewer_model": routing.atdd_reviewer_model,
        "atdd_reviewer_model_reason": routing.atdd_reviewer_model_reason,
        "code_reviewer_model": routing.code_reviewer_model,
        "code_reviewer_reason": routing.code_reviewer_reason,
        "files_by_layer": {k: list(v) for k, v in routing.files_by_layer.items()},
        "inline_diff_files": list(routing.inline_diff_files),
        "stat_only_test_files": list(routing.stat_only_test_files),
        "untracked_files": list(routing.untracked_files),
        "total_churn": routing.total_churn,
    }
    return json.dumps(payload, indent=2)


def _emit_output(
    args: BundleCliArgs,
    mode: str,
    summary: str,
    bundle: str,
    routing: review_routing.ReviewRouting,
    passed: bool,
) -> None:
    if args.as_json:
        normalized = check_layer_diff.normalize_mode(mode)
        print(_routing_json(normalized, passed, args.output, routing))
    elif args.output is not None:
        print(summary)
    else:
        print(bundle, end="")


def _validate_cli_inputs(args: BundleCliArgs, env: Mapping[str, str]) -> tuple[str, Path] | None:
    raw_mode = args.mode if args.mode is not None else env.get("ATDD_MODE", "")
    if not raw_mode.strip():
        print("ERROR: Missing required --mode or ATDD_MODE.", file=sys.stderr)
        return None
    repo_root = args.repo.expanduser()
    if not repo_root.is_dir():
        print(f"ERROR: Repository directory not found: {repo_root}", file=sys.stderr)
        return None
    return raw_mode, repo_root


def main(
    argv: Sequence[str] | None = None,
    *,
    git_runner: GitRunner = run_git,
    env: Mapping[str, str] | None = None,
) -> int:
    """CLI entry point."""
    args = parse_args(argv)
    validated = _validate_cli_inputs(args, env if env is not None else os.environ)
    if validated is None:
        return 1
    raw_mode, repo_root = validated
    try:
        summary, bundle, routing, passed, errors = prepare_review_bundle(
            repo_root,
            mode=raw_mode,
            base=args.base,
            staged_only=args.staged,
            allow_protected=list(args.allow_protected),
            output_path=args.output,
            git_runner=git_runner,
        )
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    for err in errors:
        print(f"ERROR: {err}", file=sys.stderr)
    _emit_output(args, raw_mode, summary, bundle, routing, passed)
    return 0 if (passed and not errors) else 1


if __name__ == "__main__":
    raise SystemExit(main())
