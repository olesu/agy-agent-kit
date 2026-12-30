"""Layer-Diff Gate stack presets, profile resolution, and default protected paths."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast


VALID_GATE_PROFILES: tuple[str, ...] = (
    "generic",
    "swift-hexagonal",
    "python-hexagonal",
)

DEFAULT_PROTECTED_EXTRA = (
    ".swiftlint.yml",
    ".swiftlint*.yml",
    ".markdownlint.json",
    ".markdownlint-cli2.*",
    "Makefile",
    "pyproject.toml",
    "pyrightconfig.json",
    "ruff.toml",
    ".pylintrc",
    ".agents/project.json",
    "scripts/verify.sh",
    "scripts/verify.py",
    "verify.sh",
)


def normalize_rel_path(raw: str) -> str:
    """Normalize a repository-relative path or glob pattern to clean POSIX form."""
    cleaned = raw.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned


def clean_rel_dir(config: Mapping[str, Any], key: str, default: str) -> str:
    """Read and normalize an optional relative directory key from repo config."""
    raw = config.get(key)
    if isinstance(raw, str) and raw.strip():
        cleaned = normalize_rel_path(raw).rstrip("/")
        if cleaned:
            return cleaned
    return default


def _validate_profile(raw: object, label: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(
            f"Invalid '{label}' in .agents/project.json: must be a non-empty string."
        )
    profile = raw.strip()
    if profile not in VALID_GATE_PROFILES:
        raise ValueError(
            f"Unsupported profile '{profile}' in '{label}'; "
            + f"expected one of {VALID_GATE_PROFILES}."
        )
    return profile


def resolve_gate_profile(repo_config: Mapping[str, Any]) -> str:
    """Resolve the active Layer-Diff Gate profile from repo config."""
    raw_gate = repo_config.get("layer_diff_gate")
    if isinstance(raw_gate, Mapping):
        gate_map = cast(Mapping[str, Any], raw_gate)
        if gate_map.get("profile") is not None:
            return _validate_profile(gate_map["profile"], "layer_diff_gate.profile")
    raw_snapshot = repo_config.get("snapshot_profile")
    if raw_snapshot is not None:
        return _validate_profile(raw_snapshot, "snapshot_profile")
    return "swift-hexagonal"


def _derive_tests_root(specs_dir: str, fallback: str) -> str:
    specs_parent = Path(specs_dir).parent.as_posix()
    return specs_parent if specs_parent not in ("", ".") else fallback


def _add_optional_dir_layer(
    layers: dict[str, tuple[str, ...]],
    cfg: Mapping[str, Any],
    key: str,
    layer_name: str,
) -> None:
    cleaned = clean_rel_dir(cfg, key, "")
    if cleaned:
        layers[layer_name] = (f"{cleaned}/**",)


def _swift_default_layers(
    cfg: Mapping[str, Any],
) -> tuple[dict[str, tuple[str, ...]], str]:
    specs_dir = clean_rel_dir(cfg, "specs_dir", "Tests/Specs")
    dsl_dir = clean_rel_dir(cfg, "dsl_dir", "Tests/Dsl")
    driver_dir = clean_rel_dir(cfg, "driver_dir", "Tests/Driver")
    sources_dir = clean_rel_dir(cfg, "sources_dir", "Sources")
    tests_root = _derive_tests_root(specs_dir, "Tests")
    raw_e2e_dir = clean_rel_dir(cfg, "e2e_dir", "")
    e2e_globs: tuple[str, ...] = (
        (f"{raw_e2e_dir}/**",)
        if raw_e2e_dir
        else (f"{tests_root}/E2ETests/**", f"{tests_root}/*E2ETests/**")
    )

    layers: dict[str, tuple[str, ...]] = {
        "specs": (f"{specs_dir}/**",),
        "dsl": (f"{dsl_dir}/**",),
        "driver": (f"{driver_dir}/**",),
        "domain": (f"{sources_dir}/Domain/**",),
        "adapters": (f"{sources_dir}/Adapters/**",),
        "ui": (f"{sources_dir}/UI/**",),
        "composition": (f"{sources_dir}/*",),
        "adapter_tests": (
            f"{tests_root}/AdapterTests/**",
            f"{tests_root}/*AdapterTests/**",
            f"{tests_root}/IntegrationTests/**",
            f"{tests_root}/*IntegrationTests/**",
        ),
        "unit_tests": (
            f"{tests_root}/UnitTests/**",
            f"{tests_root}/*UnitTests/**",
            f"{tests_root}/DomainTests/**",
            f"{tests_root}/UITests/**",
        ),
        "e2e": e2e_globs,
    }
    _add_optional_dir_layer(layers, cfg, "steps_dir", "steps")
    _add_optional_dir_layer(layers, cfg, "doubles_dir", "test_doubles")
    return layers, specs_dir


def _python_source_layers(sources_dir: str) -> dict[str, tuple[str, ...]]:
    if Path(sources_dir).name == "src":
        return {
            "domain": (f"{sources_dir}/domain/**", f"{sources_dir}/*/domain/**"),
            "adapters": (f"{sources_dir}/adapters/**", f"{sources_dir}/*/adapters/**"),
            "ui": (f"{sources_dir}/ui/**", f"{sources_dir}/*/ui/**"),
            "composition": (f"{sources_dir}/*", f"{sources_dir}/*/*"),
        }
    return {
        "domain": (f"{sources_dir}/domain/**",),
        "adapters": (f"{sources_dir}/adapters/**",),
        "ui": (f"{sources_dir}/ui/**",),
        "composition": (f"{sources_dir}/*",),
    }


def _python_default_layers(
    cfg: Mapping[str, Any],
) -> tuple[dict[str, tuple[str, ...]], str]:
    specs_dir = clean_rel_dir(cfg, "specs_dir", "tests/specs")
    tests_root = _derive_tests_root(specs_dir, "tests")
    dsl_dir = clean_rel_dir(cfg, "dsl_dir", f"{tests_root}/dsl")
    driver_dir = clean_rel_dir(cfg, "driver_dir", f"{tests_root}/driver")
    steps_dir = clean_rel_dir(cfg, "steps_dir", f"{tests_root}/steps")
    doubles_dir = clean_rel_dir(cfg, "doubles_dir", f"{tests_root}/doubles")
    sources_dir = clean_rel_dir(cfg, "sources_dir", "src")
    raw_e2e_dir = clean_rel_dir(cfg, "e2e_dir", "")
    e2e_globs: tuple[str, ...] = (
        (f"{raw_e2e_dir}/**",) if raw_e2e_dir else (f"{tests_root}/e2e/**",)
    )

    layers: dict[str, tuple[str, ...]] = {
        "specs": (f"{specs_dir}/**",),
        "dsl": (f"{dsl_dir}/**",),
        "driver": (f"{driver_dir}/**", f"{tests_root}/conftest.py"),
        "steps": (f"{steps_dir}/**",),
        "test_doubles": (f"{doubles_dir}/**",),
        **_python_source_layers(sources_dir),
        "adapter_tests": (
            f"{tests_root}/adapters/**",
            f"{tests_root}/integration/**",
        ),
        "unit_tests": (
            f"{tests_root}/unit/**",
            f"{tests_root}/test_*.py",
            f"{tests_root}/__init__.py",
        ),
        "e2e": e2e_globs,
    }
    return layers, specs_dir


def build_profile_layers(
    repo_config: Mapping[str, Any],
) -> tuple[dict[str, tuple[str, ...]], str]:
    """Build default layers and specs_dir for the active gate profile."""
    profile = resolve_gate_profile(repo_config)
    if profile == "python-hexagonal":
        return _python_default_layers(repo_config)
    return _swift_default_layers(repo_config)


__all__ = [
    "DEFAULT_PROTECTED_EXTRA",
    "VALID_GATE_PROFILES",
    "build_profile_layers",
    "clean_rel_dir",
    "normalize_rel_path",
    "resolve_gate_profile",
]
