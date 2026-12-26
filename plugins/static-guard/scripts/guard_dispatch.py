"""Dispatcher combining Stage 1 language guards and Stage 2 cross-cutting guards."""

from __future__ import annotations

from pathlib import Path

from agent_kit_common import load_repo_config
from clone_guard import CLONE_SOURCE_SUFFIXES, check_clones, is_clone_excluded
from config_tamper_guard import check_config_tamper
from guard_models import FileReport, Finding, StaticGuardPolicy, load_policy
from guard_state import collect_changed_files, read_git_baseline, read_git_diff
from import_boundary_guard import check_import_boundaries
from integrity_guard import check_test_integrity
from python_lint_guard import check_python_file
from secret_guard import check_secrets
from shell_guard import check_shell_file
from swiftlint_guard import check_swift_file


BINARY_SUFFIXES = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".ico",
        ".pdf",
        ".zip",
        ".gz",
        ".tar",
        ".pyc",
        ".pyo",
        ".so",
        ".dylib",
        ".o",
        ".a",
        ".sqlite",
        ".db",
        ".woff",
        ".woff2",
        ".ttf",
    }
)


def is_guardable_file(path: Path | None) -> bool:
    """Return True if path is an existing non-binary file outside __pycache__."""
    return (
        path is not None
        and path.is_file()
        and path.suffix.lower() not in BINARY_SUFFIXES
        and "__pycache__" not in path.parts
    )


def _run_language_guards(
    file_path: Path,
    rel_path: str,
    workspace_root: Path,
    current_source: str,
    baseline_source: str | None,
    diff_text: str | None,
    policy: StaticGuardPolicy,
) -> list[Finding]:
    suffix = file_path.suffix.lower()
    if suffix == ".swift":
        return list(check_swift_file(file_path, workspace_root, policy))
    if suffix in {".sh", ".bash"}:
        return list(
            check_shell_file(
                file_path, current_source, baseline_source, diff_text, policy
            )
        )
    if suffix == ".py":
        return list(
            check_python_file(
                rel_path,
                workspace_root,
                current_source,
                baseline_source,
                diff_text,
                policy,
            )
        )
    return []


def _load_peer_sources(
    file_path: Path, workspace_root: Path, policy: StaticGuardPolicy
) -> dict[str, str]:
    suffix = file_path.suffix.lower()
    if not policy.clone_guard or suffix not in CLONE_SOURCE_SUFFIXES:
        return {}
    resolved_self = file_path.resolve()
    resolved_root = workspace_root.resolve()
    peers: dict[str, str] = {}
    for candidate in collect_changed_files(resolved_root, BINARY_SUFFIXES):
        if candidate == resolved_self or candidate.suffix.lower() != suffix:
            continue
        rel = candidate.relative_to(resolved_root).as_posix()
        if is_clone_excluded(rel, policy.clone_exclude_globs):
            continue
        try:
            peers[rel] = candidate.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
    return peers


def check_file(file_path: Path, workspace_root: Path) -> FileReport | None:
    """Run all applicable Stage 1, Stage 2, and Stage 3 static guards on one file."""
    if not is_guardable_file(file_path):
        return None
    try:
        policy = load_policy(load_repo_config(workspace_root))
    except ValueError:
        return None
    if not policy.enabled:
        return None
    try:
        current_source = file_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None

    rel_path = file_path.resolve().relative_to(workspace_root.resolve()).as_posix()
    baseline_source = read_git_baseline(workspace_root, rel_path)
    diff_text = (
        None if baseline_source is None else read_git_diff(workspace_root, rel_path)
    )
    findings = _run_language_guards(
        file_path, rel_path, workspace_root, current_source, baseline_source, diff_text, policy
    )
    findings.extend(check_test_integrity(rel_path, current_source, diff_text, policy))
    findings.extend(
        check_import_boundaries(rel_path, current_source, baseline_source, policy)
    )
    findings.extend(check_secrets(current_source, diff_text, policy))
    findings.extend(
        check_config_tamper(rel_path, current_source, baseline_source, diff_text, policy)
    )
    peers = _load_peer_sources(file_path, workspace_root, policy)
    findings.extend(
        check_clones(rel_path, current_source, diff_text, policy, peer_sources=peers)
    )
    return FileReport(rel_path=rel_path, findings=tuple(findings))
