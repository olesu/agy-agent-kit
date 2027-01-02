"""Shared utilities and repo-local configuration helpers for agent-kit."""

from __future__ import annotations

from collections.abc import Callable, Mapping
import glob
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from typing import Any, cast
from urllib.parse import quote


HOMEBREW_GIT = Path("/opt/homebrew/bin/git")
HOMEBREW_MARKDOWNLINT = Path("/opt/homebrew/bin/markdownlint-cli2")
DRIVE_ATDD_GLOB = os.path.expanduser(
    "~/Library/CloudStorage/GoogleDrive-*/My Drive/Documents/ATDD"
)
REPO_CONFIG_RELPATH = Path(".agents/project.json")
DEFAULT_TODO_FILE = "todo.md"
_MARKDOWNLINT_CONFIG_NAMES = (
    ".markdownlint-cli2.jsonc",
    ".markdownlint-cli2.yaml",
    ".markdownlint-cli2.cjs",
    ".markdownlint-cli2.mjs",
    ".markdownlint.jsonc",
    ".markdownlint.json",
    ".markdownlint.yaml",
    ".markdownlint.yml",
    ".markdownlint.cjs",
    ".markdownlint.mjs",
)
_FORBIDDEN_TODO_SUBSTRINGS: tuple[str, ...] = ("..", "/", "\\")
_EXTERNAL_MD_DEFAULT_CONFIG = {
    "MD013": {"line_length": 80, "tables": False, "code_blocks": False}
}

GitRunner = Callable[[list[str], Path], tuple[int, str, str]]
GlobFn = Callable[[str], list[str]]
LintRunner = Callable[[Path], tuple[int, str]]


def bootstrap_lib_path(script_file: str) -> Path:
    """Locate `<repo>/lib/agent_kit_common.py` (following symlinks) and add `lib/` to `sys.path`."""
    resolved = Path(script_file).resolve()
    for parent in resolved.parents:
        candidate = parent / "lib" / "agent_kit_common.py"
        if candidate.is_file():
            lib_dir = str(candidate.parent)
            if lib_dir not in sys.path:
                sys.path.insert(0, lib_dir)
            return parent
    raise FileNotFoundError(
        f"Could not locate lib/agent_kit_common.py from {resolved}"
    )


def _exec_file(path: Path | None) -> str | None:
    if path is not None and path.is_file() and os.access(path, os.X_OK):
        return str(path)
    return None


def resolve_tool_binary(
    name: str, *, workspace_root: Path | None = None, homebrew_bin: Path | None = None
) -> str | None:
    """Resolve a CLI tool from optional workspace .venv/bin, PATH, or Homebrew."""
    venv = workspace_root / ".venv" / "bin" / name if workspace_root is not None else None
    return _exec_file(venv) or shutil.which(name) or _exec_file(homebrew_bin)


def resolve_git_binary(homebrew_git: Path = HOMEBREW_GIT) -> str:
    """Prefer Homebrew git so sandboxed checks avoid xcode-select shims."""
    return _exec_file(homebrew_git) or "git"


def run_git(args: list[str], cwd: Path) -> tuple[int, str, str]:
    """Run a git command in cwd and return (returncode, stdout, stderr)."""
    proc = subprocess.run(
        [resolve_git_binary(), *args],
        cwd=cwd,
        text=True,
        capture_output=True,
        check=False,
    )
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def to_file_uri(path: Path) -> str:
    """Return a URL-encoded file:// URI for clickable markdown links."""
    return "file://" + quote(str(path.resolve()), safe="/")


def load_repo_config(repo_root: Path) -> dict[str, Any]:
    """Load `<repo_root>/.agents/project.json` if present; return `{}` if missing."""
    config_path = repo_root / REPO_CONFIG_RELPATH
    if not config_path.exists():
        return {}
    try:
        raw = config_path.read_text(encoding="utf-8")
        data: object = json.loads(raw)
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid repo config at {config_path}: {exc}") from exc

    if not isinstance(data, dict):
        raise ValueError(
            f"Repo config at {config_path} must be a JSON object, got {type(data).__name__}"
        )
    return cast(dict[str, Any], data)


def _extract_todo_candidate(
    repo_config: Mapping[str, object] | None, override: str | None, default: str
) -> str:
    raw: object = override if override is not None else (repo_config or {}).get("todo_file")
    if raw is None:
        return default
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"Invalid todo_file {raw!r}: must be a non-empty .md filename.")
    return raw.strip()


def _is_valid_todo_filename(candidate: str) -> bool:
    if not candidate.endswith(".md") or candidate.startswith("."):
        return False
    return not any(bad in candidate for bad in _FORBIDDEN_TODO_SUBSTRINGS)


def resolve_todo_filename(
    repo_config: Mapping[str, object] | None = None,
    *,
    override: str | None = None,
    default: str = DEFAULT_TODO_FILE,
) -> str:
    """Resolve and validate the checklist filename (e.g. 'todo.md' or 'agent-kit-todo.md')."""
    candidate = _extract_todo_candidate(repo_config, override, default)
    if not _is_valid_todo_filename(candidate):
        raise ValueError(
            f"Invalid todo_file '{candidate}': must be a single .md filename without paths."
        )
    return candidate


def _existing_dir(path: Path) -> list[Path]:
    return [path] if path.is_dir() else []


def _resolve_git_email_folder(
    expanded: str, repo_root: Path, git_runner: GitRunner
) -> list[Path]:
    if "*" not in expanded:
        return []
    code, email, _ = git_runner(["config", "user.email"], repo_root)
    clean_email = email.strip()
    if code != 0 or not clean_email:
        return []
    return _existing_dir(Path(expanded.replace("*", clean_email, 1)))


def _resolve_glob_or_email(
    pattern: str,
    *,
    repo_root: Path,
    git_runner: GitRunner,
    glob_fn: GlobFn,
) -> list[Path]:
    expanded = os.path.expanduser(pattern)
    if "*" not in expanded and "?" not in expanded:
        return _existing_dir(Path(expanded))
    folders = sorted(Path(p) for p in glob_fn(expanded) if Path(p).is_dir())
    if folders:
        return folders
    return _resolve_git_email_folder(expanded, repo_root, git_runner)


def _docs_dir_pattern(
    repo_root: Path,
    repo_config: Mapping[str, object] | None,
    drive_glob: str | None,
) -> str | None:
    config = repo_config if repo_config is not None else load_repo_config(repo_root)
    docs_dir = config.get("docs_dir")
    if isinstance(docs_dir, str) and docs_dir.strip():
        return docs_dir.strip()
    return drive_glob


def resolve_repo_root(repo_root: Path | None) -> Path:
    """Return repo_root when provided, otherwise the current working directory."""
    return repo_root if repo_root is not None else Path.cwd()


def resolve_drive_folders(
    drive_glob: str | None = DRIVE_ATDD_GLOB,
    *,
    drive_dir: Path | None = None,
    repo_root: Path | None = None,
    repo_config: Mapping[str, object] | None = None,
    git_runner: GitRunner = run_git,
    env: Mapping[str, str] | None = None,
    glob_fn: GlobFn = glob.glob,
) -> list[Path]:
    """Resolve docs folders: `--drive-dir` > `PROJECT_DOCS_DIR` > `docs_dir` > `drive_glob`."""
    if drive_dir is not None:
        return _existing_dir(drive_dir.expanduser())
    env_map = env if env is not None else os.environ
    env_dir = env_map.get("PROJECT_DOCS_DIR", "").strip()
    if env_dir:
        return _existing_dir(Path(env_dir).expanduser())
    resolved_root = resolve_repo_root(repo_root)
    pattern = _docs_dir_pattern(resolved_root, repo_config, drive_glob)
    if pattern is None:
        return []
    return _resolve_glob_or_email(
        pattern, repo_root=resolved_root, git_runner=git_runner, glob_fn=glob_fn
    )


def resolve_markdownlint_binary(homebrew_bin: Path = HOMEBREW_MARKDOWNLINT) -> str | None:
    """Resolve markdownlint-cli2 from PATH or Homebrew fallback."""
    return resolve_tool_binary("markdownlint-cli2", homebrew_bin=homebrew_bin)


def _find_markdownlint_config(directory: Path) -> Path | None:
    for name in _MARKDOWNLINT_CONFIG_NAMES:
        candidate = directory / name
        if candidate.is_file():
            return candidate
    return None


def run_markdownlint(
    path: Path, *, config_path: Path | None = None, fix: bool = False
) -> tuple[int, str]:
    """Run markdownlint-cli2 on path if installed; return (exit_code, output)."""
    binary = resolve_markdownlint_binary()
    if not binary:
        return 0, ""
    cmd = [binary, str(path)]
    if config_path is not None:
        cmd.extend(["--config", str(config_path)])
    if fix:
        cmd.append("--fix")
    proc = subprocess.run(
        cmd,
        cwd=path.parent,
        text=True,
        capture_output=True,
        check=False,
    )
    combined = "\n".join(filter(None, (proc.stdout.strip(), proc.stderr.strip())))
    return proc.returncode, combined


def run_external_markdownlint(
    path: Path, repo_root: Path, *, fix: bool = True
) -> tuple[int, str]:
    """Lint an external markdown doc using Drive config, repo config, or MD013 defaults."""
    if _find_markdownlint_config(path.parent) is not None:
        return run_markdownlint(path, fix=fix)
    repo_cfg = _find_markdownlint_config(repo_root)
    if repo_cfg is not None:
        return run_markdownlint(path, config_path=repo_cfg, fix=fix)
    with tempfile.TemporaryDirectory() as tmp:
        cfg_file = Path(tmp) / ".markdownlint.json"
        _ = cfg_file.write_text(json.dumps(_EXTERNAL_MD_DEFAULT_CONFIG), encoding="utf-8")
        return run_markdownlint(path, config_path=cfg_file, fix=fix)


def lint_external_markdown(
    path: Path, repo_root: Path, lint_runner: LintRunner | None = None
) -> tuple[int, str]:
    """Run a custom lint_runner or fall back to run_external_markdownlint."""
    if lint_runner is not None and lint_runner is not run_markdownlint:
        return lint_runner(path)
    return run_external_markdownlint(path, repo_root)
