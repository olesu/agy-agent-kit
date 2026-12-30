"""SwiftLint-based cyclomatic complexity analyzer for Swift source files."""

from __future__ import annotations

from collections.abc import Callable
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Any, cast

from complexity_models import FileMetrics, FunctionMetric
from swift_structure import build_swift_file_metrics


HOMEBREW_SWIFTLINT = Path("/opt/homebrew/bin/swiftlint")
DEFAULT_DEVELOPER_DIR = Path("/Applications/Xcode.app/Contents/Developer")

_CC_REASON_RE = re.compile(r"currently complexity is (\d+)")
_TYPE_DECL_RE = re.compile(
    r"^\s*(?:(?:public|internal|private|fileprivate|open|final|indirect|nonisolated)\s+)*"
    + r"(?:struct|class|enum|actor|extension)\s+([A-Za-z_][A-Za-z0-9_]*)"
)
_FUNC_DECL_RE = re.compile(r"\bfunc\s+([A-Za-z_][A-Za-z0-9_]*)")
_INIT_DECL_RE = re.compile(r"\binit\??\s*[(<]")
_SUBSCRIPT_DECL_RE = re.compile(r"\bsubscript\s*[(<]")

_SWIFTLINT_CC_CONFIG = (
    "only_rules:\n"
    "  - cyclomatic_complexity\n"
    "cyclomatic_complexity:\n"
    "  warning: 0\n"
    "  error: 999\n"
)


def resolve_swiftlint_binary(homebrew_bin: Path = HOMEBREW_SWIFTLINT) -> str | None:
    """Resolve swiftlint from PATH or Homebrew fallback."""
    binary = shutil.which("swiftlint")
    if binary:
        return binary
    if homebrew_bin.is_file() and os.access(homebrew_bin, os.X_OK):
        return str(homebrew_bin)
    return None


def _decl_short_name(line: str, line_number: int) -> str:
    func_match = _FUNC_DECL_RE.search(line)
    if func_match:
        return func_match.group(1)
    if _INIT_DECL_RE.search(line):
        return "init"
    if _SUBSCRIPT_DECL_RE.search(line):
        return "subscript"
    return f"line {line_number}"


def _enclosing_type_name(lines: list[str], line_number: int) -> str | None:
    depth = 0
    for idx in range(min(line_number - 1, len(lines)) - 1, -1, -1):
        text = lines[idx]
        depth += text.count("}") - text.count("{")
        if depth < 0:
            match = _TYPE_DECL_RE.match(text)
            if match:
                return match.group(1)
            depth = 0
    return None


def _extract_symbol(lines: list[str], line_number: int) -> str:
    if line_number < 1 or line_number > len(lines):
        return f"line {line_number}"
    short = _decl_short_name(lines[line_number - 1], line_number)
    enclosing = _enclosing_type_name(lines, line_number)
    return f"{enclosing}.{short}" if enclosing else short


def _entry_to_metric(entry: object, lines: list[str]) -> FunctionMetric | None:
    if not isinstance(entry, dict):
        return None
    entry_map = cast(dict[str, Any], entry)
    reason = entry_map.get("reason")
    line_val = entry_map.get("line")
    if not isinstance(reason, str) or not isinstance(line_val, int):
        return None
    match = _CC_REASON_RE.search(reason)
    if not match:
        return None
    cc = int(match.group(1)) + 1
    return FunctionMetric(
        name=_extract_symbol(lines, line_val),
        line=line_val,
        cyclomatic=cc,
        cognitive=None,
    )


def parse_swiftlint_output(raw_json: str, source: str) -> FileMetrics:
    """Parse SwiftLint JSON output and convert 0-based branch counts to 1-based CC."""
    payload = json.loads(raw_json)
    if not isinstance(payload, list):
        raise ValueError("SwiftLint JSON output must be a list")
    lines = source.splitlines()
    metrics: list[FunctionMetric] = []
    for entry in cast(list[object], payload):
        metric = _entry_to_metric(entry, lines)
        if metric is not None:
            metrics.append(metric)
    return build_swift_file_metrics(source, tuple(metrics))


def _swiftlint_env() -> dict[str, str]:
    env = os.environ.copy()
    if not env.get("DEVELOPER_DIR") and DEFAULT_DEVELOPER_DIR.is_dir():
        env["DEVELOPER_DIR"] = str(DEFAULT_DEVELOPER_DIR)
    return env


def analyze_swift_source(
    source: str,
    *,
    filename: str = "file.swift",
    binary_resolver: Callable[[], str | None] = resolve_swiftlint_binary,
    runner: Callable[..., Any] = subprocess.run,
) -> FileMetrics | None:
    """Run SwiftLint cyclomatic_complexity on source via a temporary config."""
    if not source.strip():
        return FileMetrics(functions=(), total_cyclomatic=0, types=(), code_lines=0)
    binary = binary_resolver()
    if not binary:
        return None

    safe_name = Path(filename).name or "file.swift"
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        cfg_path = tmp_dir / "swiftlint.yml"
        src_path = tmp_dir / safe_name
        cfg_path.write_text(_SWIFTLINT_CC_CONFIG, encoding="utf-8")
        src_path.write_text(source, encoding="utf-8")
        proc = runner(
            [
                binary,
                "lint",
                "--quiet",
                "--no-cache",
                "--config",
                str(cfg_path),
                "--reporter",
                "json",
                str(src_path),
            ],
            text=True,
            capture_output=True,
            check=False,
            env=_swiftlint_env(),
        )

    stdout = getattr(proc, "stdout", "")
    if not isinstance(stdout, str) or not stdout.strip():
        return None
    try:
        return parse_swiftlint_output(stdout, source)
    except (json.JSONDecodeError, ValueError):
        return None
