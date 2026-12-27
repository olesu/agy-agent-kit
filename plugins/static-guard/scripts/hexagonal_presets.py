"""Default Hexagonal import-boundary presets derived from snapshot_profile."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
import re


PresetRuleSpec = tuple[str, tuple[str, ...], tuple[str, ...], str]
SCANNABLE_IMPORT_SUFFIXES = frozenset({".py", ".swift"})
_SKIP_IMPORT_DIRS = frozenset({"__pycache__", "node_modules", "build", "dist"})
_SWIFT_IMPORT_RE = re.compile(
    r"^\s*(?:@(?:testable|preconcurrency|implementationOnly)\s+)*"
    + r"(?:(?:public|internal|package|private|fileprivate)\s+)?"
    + r"import\s+"
    + r"(?:(?:typealias|struct|class|enum|protocol|let|var|func)\s+)?"
    + r"([A-Za-z_][A-Za-z0-9_.]*)"
)


def is_scannable_import_file(path: Path, repo_root: Path) -> bool:
    """Return True if path is a visible Python or Swift file eligible for import scanning."""
    if not path.is_file() or path.suffix.lower() not in SCANNABLE_IMPORT_SUFFIXES:
        return False
    parts = path.relative_to(repo_root).parts
    return not any(part.startswith(".") or part in _SKIP_IMPORT_DIRS for part in parts)


def extract_swift_imports(source: str) -> list[tuple[int, str]]:
    """Extract sorted (line, module_or_symbol) pairs from Swift import statements."""
    imports: list[tuple[int, str]] = []
    for line_no, raw in enumerate(source.splitlines(), start=1):
        code = raw.split("//", 1)[0]
        match = _SWIFT_IMPORT_RE.match(code)
        if match:
            imports.append((line_no, match.group(1)))
    return sorted(imports)


def _clean_dir(repo_config: Mapping[str, object], key: str, default: str) -> str:
    raw = repo_config.get(key)
    if isinstance(raw, str) and raw.strip():
        return raw.strip().replace("\\", "/").removeprefix("./").rstrip("/")
    return default


def _python_hexagonal_rules(repo_config: Mapping[str, object]) -> tuple[PresetRuleSpec, ...]:
    sources = _clean_dir(repo_config, "sources_dir", "src")
    specs = _clean_dir(repo_config, "specs_dir", "tests/specs")
    return (
        (
            "domain-no-adapters-or-ui",
            (f"{sources}/domain/**", f"{sources}/*/domain/**"),
            (
                "*.adapters",
                "*.ui",
                "adapters",
                "ui",
                "tkinter",
                "PyQt*",
                "PySide*",
                "wx",
                "streamlit",
                "gradio",
                "flask",
                "fastapi",
                "django",
            ),
            "domain stays isolated from adapters and UI frameworks",
        ),
        (
            "ui-no-adapters",
            (f"{sources}/ui/**", f"{sources}/*/ui/**"),
            ("*.adapters", "adapters"),
            "UI calls domain entry points rather than concrete adapters",
        ),
        (
            "specs-no-adapters-or-ui",
            (f"{specs}/**",),
            ("*.adapters", "*.ui", "adapters", "ui"),
            "acceptance specs stay decoupled from adapters and UI",
        ),
    )


def _swift_hexagonal_rules(repo_config: Mapping[str, object]) -> tuple[PresetRuleSpec, ...]:
    sources = _clean_dir(repo_config, "sources_dir", "Sources")
    specs = _clean_dir(repo_config, "specs_dir", "Tests/Specs")
    dsl = _clean_dir(repo_config, "dsl_dir", "Tests/Dsl")
    return (
        (
            "swift-domain-no-ui",
            (f"{sources}/Domain/**",),
            ("SwiftUI", "UIKit", "AppKit", "WebKit", "WidgetKit"),
            "domain stays isolated from UI frameworks",
        ),
        (
            "swift-dsl-no-ui-or-http",
            (f"{dsl}/**",),
            ("SwiftUI", "UIKit", "AppKit", "URLSession", "Network"),
            "DSL speaks domain language without UI or network imports",
        ),
        (
            "swift-specs-no-ui",
            (f"{specs}/**",),
            ("SwiftUI", "UIKit", "AppKit"),
            "acceptance specs stay decoupled from UI frameworks",
        ),
    )


def default_import_boundary_specs(repo_config: Mapping[str, object]) -> tuple[PresetRuleSpec, ...]:
    """Return default (name, files, forbid, reason) specs for known Hexagonal profiles."""
    raw_profile = repo_config.get("snapshot_profile")
    profile = raw_profile.strip().lower() if isinstance(raw_profile, str) else ""
    if profile == "python-hexagonal":
        return _python_hexagonal_rules(repo_config)
    if profile == "swift-hexagonal":
        return _swift_hexagonal_rules(repo_config)
    return ()


__all__ = [
    "SCANNABLE_IMPORT_SUFFIXES",
    "PresetRuleSpec",
    "default_import_boundary_specs",
    "extract_swift_imports",
    "is_scannable_import_file",
]
