"""Dispatcher combining Stage 1 language guards and Stage 2 cross-cutting guards."""

from __future__ import annotations

from pathlib import Path

from agent_kit_common import load_repo_config
from config_tamper_guard import check_config_tamper
from guard_models import FileReport, Finding, StaticGuardPolicy, load_policy
from guard_state import read_git_baseline, read_git_diff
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


def check_file(file_path: Path, workspace_root: Path) -> FileReport | None:
    """Run all applicable Stage 1 and Stage 2 static guards on one file."""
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
    findings.extend(check_secrets(current_source, diff_text, policy))
    findings.extend(
        check_config_tamper(rel_path, current_source, baseline_source, diff_text, policy)
    )
    return FileReport(rel_path=rel_path, findings=tuple(findings))
