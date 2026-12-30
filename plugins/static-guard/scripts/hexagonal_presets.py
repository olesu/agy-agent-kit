"""Default Hexagonal import-boundary presets derived from snapshot_profile."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath
import re
from typing import cast


PresetRuleSpec = tuple[str, tuple[str, ...], tuple[str, ...], str]
SCANNABLE_IMPORT_SUFFIXES = frozenset({".py", ".swift"})
_SKIP_IMPORT_DIRS = frozenset({"__pycache__", "node_modules", "build", "dist"})
_PYTHON_UI_FRAMEWORKS = (
    "tkinter",
    "PyQt*",
    "PySide*",
    "wx",
    "streamlit",
    "gradio",
    "flask",
    "fastapi",
    "django",
    "textual",
    "rich",
)
_PYTHON_IO_LIBS = ("sqlite3", "subprocess", "httpx", "requests", "aiohttp")
_PYTHON_DSL_EXTRA_LIBS = ("urllib", "playwright", "selenium")
_EXCLUDED_PROD_ROOTS = frozenset({"tests", "test", "src"})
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


def _norm_glob(raw: str) -> str:
    cleaned = raw.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned


def _clean_dir(repo_config: Mapping[str, object], key: str, default: str) -> str:
    raw = repo_config.get(key)
    if isinstance(raw, str) and raw.strip():
        return _norm_glob(raw).rstrip("/")
    return default


def _as_object_mapping(raw: object) -> Mapping[object, object] | None:
    return cast(Mapping[object, object], raw) if isinstance(raw, Mapping) else None


def _as_object_list(raw: object) -> list[object] | None:
    return cast(list[object], raw) if isinstance(raw, list) else None


def _string_globs(raw: object) -> tuple[str, ...]:
    entries = _as_object_list(raw)
    if entries is None:
        return ()
    items = (_norm_glob(entry) for entry in entries if isinstance(entry, str))
    return tuple(dict.fromkeys(item for item in items if item))


def _resolve_profile(repo_config: Mapping[str, object]) -> str:
    gate = _as_object_mapping(repo_config.get("layer_diff_gate"))
    if gate is not None:
        gate_profile = gate.get("profile")
        if isinstance(gate_profile, str) and gate_profile.strip():
            return gate_profile.strip().lower()
    raw_profile = repo_config.get("snapshot_profile")
    return raw_profile.strip().lower() if isinstance(raw_profile, str) else ""


def _derive_tests_root(specs_dir: str, fallback: str = "tests") -> str:
    parent = PurePosixPath(specs_dir).parent.as_posix()
    return parent if parent not in ("", ".") else fallback


def _default_python_layers(
    repo_config: Mapping[str, object],
) -> dict[str, tuple[str, ...]]:
    sources = _clean_dir(repo_config, "sources_dir", "src")
    specs = _clean_dir(repo_config, "specs_dir", "tests/specs")
    tests_root = _derive_tests_root(specs)
    dsl = _clean_dir(repo_config, "dsl_dir", f"{tests_root}/dsl")
    driver = _clean_dir(repo_config, "driver_dir", f"{tests_root}/driver")
    steps = _clean_dir(repo_config, "steps_dir", f"{tests_root}/steps")
    doubles = _clean_dir(repo_config, "doubles_dir", f"{tests_root}/doubles")
    return {
        "domain": (f"{sources}/domain/**", f"{sources}/*/domain/**"),
        "adapters": (f"{sources}/adapters/**", f"{sources}/*/adapters/**"),
        "ui": (f"{sources}/ui/**", f"{sources}/*/ui/**"),
        "specs": (f"{specs}/**",),
        "dsl": (f"{dsl}/**",),
        "steps": (f"{steps}/**",),
        "driver": (f"{driver}/**",),
        "test_doubles": (f"{doubles}/**",),
        "composition": (),
    }


def _apply_layer_overrides(
    target: dict[str, tuple[str, ...]],
    raw_overrides: object,
    *,
    merge: bool,
) -> None:
    overrides = _as_object_mapping(raw_overrides)
    if overrides is None:
        return
    for key in tuple(target):
        globs = _string_globs(overrides.get(key))
        if not globs:
            continue
        target[key] = tuple(dict.fromkeys((*target[key], *globs))) if merge else globs


def _resolve_python_layers(
    repo_config: Mapping[str, object],
) -> dict[str, tuple[str, ...]]:
    layers = _default_python_layers(repo_config)
    gate = _as_object_mapping(repo_config.get("layer_diff_gate"))
    if gate is not None:
        _apply_layer_overrides(layers, gate.get("layers"), merge=False)
        _apply_layer_overrides(layers, gate.get("extra_layers"), merge=True)
    return layers


def _strip_python_suffix(parts: list[str]) -> bool:
    last = parts[-1]
    if last in {"__init__.py", "*.py"}:
        parts.pop()
        return True
    if last.endswith(".py"):
        parts[-1] = last[:-3]
        return True
    return not ("." in last and not last.startswith("."))


def _is_wildcard_segment(segment: str) -> bool:
    return bool(segment) and set(segment) <= {"*", "?"}


def _strip_trailing_wildcards(parts: list[str]) -> list[str]:
    while parts and parts[-1] in {"**", "*"}:
        parts.pop()
    return ["*" if seg == "**" else seg for seg in parts]


def _split_package_parts(raw_glob: str) -> list[str]:
    norm = _norm_glob(raw_glob).rstrip("/")
    parts = list(PurePosixPath(norm).parts) if norm else []
    if len(parts) > 1 and parts[0] == "src":
        return parts[1:]
    return parts


def _glob_to_module_pattern(raw_glob: str) -> str | None:
    parts = _split_package_parts(raw_glob)
    if not parts or not _strip_python_suffix(parts):
        return None
    normalized = _strip_trailing_wildcards(parts)
    if not normalized or all(_is_wildcard_segment(seg) for seg in normalized):
        return None
    return ".".join(normalized)


def _globs_to_module_patterns(
    globs: Sequence[str],
    defaults: tuple[str, ...] = (),
) -> tuple[str, ...]:
    derived = (
        pat for glob in globs if (pat := _glob_to_module_pattern(glob)) is not None
    )
    return tuple(dict.fromkeys((*derived, *defaults)))


def _prod_root_from_module(mod: str) -> str | None:
    head, sep, _ = mod.partition(".")
    if sep and head.isidentifier() and head not in _EXCLUDED_PROD_ROOTS:
        return head
    return None


def _concrete_source_module(repo_config: Mapping[str, object]) -> str | None:
    sources = _clean_dir(repo_config, "sources_dir", "src")
    src_mod = _glob_to_module_pattern(f"{sources}/**")
    if src_mod and src_mod != "src" and "*" not in src_mod and "?" not in src_mod:
        return src_mod
    return None


def _production_package_patterns(
    repo_config: Mapping[str, object],
    layers: Mapping[str, tuple[str, ...]],
) -> tuple[str, ...]:
    src_mod = _concrete_source_module(repo_config)
    layer_globs = (*layers["domain"], *layers["adapters"], *layers["ui"])
    roots = (
        root
        for mod in _globs_to_module_patterns(layer_globs)
        if (root := _prod_root_from_module(mod)) is not None
    )
    return tuple(dict.fromkeys((src_mod, *roots) if src_mod else roots))


def _pattern_matches_module(module: str, pattern: str) -> bool:
    if "*" not in pattern and "?" not in pattern:
        return module == pattern or module.startswith(f"{pattern}.")
    segs = module.split(".")
    return any(
        fnmatchcase(".".join(segs[:idx]), pattern) for idx in range(1, len(segs) + 1)
    )


def _exclude_matching(
    forbid: Sequence[str],
    protected_modules: Sequence[str],
) -> tuple[str, ...]:
    return tuple(
        pat
        for pat in dict.fromkeys(forbid)
        if not any(_pattern_matches_module(mod, pat) for mod in protected_modules)
    )


def _python_hexagonal_rules(repo_config: Mapping[str, object]) -> tuple[PresetRuleSpec, ...]:
    layers = _resolve_python_layers(repo_config)
    own_domain = _globs_to_module_patterns(layers["domain"])
    own_ui = _globs_to_module_patterns(layers["ui"])
    own_specs = _globs_to_module_patterns(layers["specs"])
    own_dsl = _globs_to_module_patterns(layers["dsl"])
    own_steps = _globs_to_module_patterns(layers["steps"])

    domain_mods = _globs_to_module_patterns(layers["domain"], ("*.domain", "domain"))
    adapter_mods = _globs_to_module_patterns(layers["adapters"], ("*.adapters", "adapters"))
    ui_mods = _globs_to_module_patterns(layers["ui"], ("*.ui", "ui"))
    driver_mods = _globs_to_module_patterns(layers["driver"], ("*.driver", "driver"))
    doubles_mods = _globs_to_module_patterns(layers["test_doubles"], ("*.doubles",))
    composition_mods = _globs_to_module_patterns(layers["composition"])
    prod_pkgs = _production_package_patterns(repo_config, layers)
    io_and_ui = (*_PYTHON_UI_FRAMEWORKS, *_PYTHON_IO_LIBS)
    all_transport = (*io_and_ui, *_PYTHON_DSL_EXTRA_LIBS)
    return (
        (
            "domain-no-adapters-or-ui",
            layers["domain"],
            _exclude_matching((*adapter_mods, *ui_mods, *io_and_ui), own_domain),
            "domain stays isolated from adapters, UI, and I/O frameworks",
        ),
        (
            "ui-no-adapters",
            layers["ui"],
            _exclude_matching(adapter_mods, own_ui),
            "UI calls domain entry points rather than concrete adapters",
        ),
        (
            "specs-no-adapters-or-ui",
            layers["specs"],
            _exclude_matching((*adapter_mods, *ui_mods), own_specs),
            "acceptance specs stay decoupled from adapters and UI",
        ),
        (
            "dsl-no-adapters-ui-or-io",
            layers["dsl"],
            _exclude_matching((*adapter_mods, *ui_mods, *all_transport), own_dsl),
            "DSL speaks domain language through the driver without adapters, UI, or transport imports",
        ),
        (
            "steps-no-driver-or-prod",
            layers["steps"],
            _exclude_matching(
                (
                    *driver_mods,
                    *doubles_mods,
                    *domain_mods,
                    *adapter_mods,
                    *ui_mods,
                    *composition_mods,
                    *prod_pkgs,
                    *all_transport,
                ),
                (*own_steps, *own_dsl),
            ),
            "step definitions delegate through the DSL without driver or production imports",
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
    profile = _resolve_profile(repo_config)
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
