"""Layer-Diff Gate mode definitions, defaults, and `.agents/project.json` resolution."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import re
from typing import Any, cast

from layer_diff_presets import (
    DEFAULT_PROTECTED_EXTRA,
    VALID_GATE_PROFILES,
    build_profile_layers,
    normalize_rel_path,
)


@dataclass(frozen=True)
class ModeSpec:
    """Canonical definition for a single ATDD work-item mode."""

    name: str
    aliases: tuple[str, ...]
    default_layers: tuple[str, ...]
    optional_layers: tuple[str, ...] = ()


MODE_SPECS: tuple[ModeSpec, ...] = (
    ModeSpec(
        name="vertical",
        aliases=(),
        default_layers=("dsl", "driver", "domain", "ui", "composition", "unit_tests"),
        optional_layers=("steps", "test_doubles"),
    ),
    ModeSpec(
        name="adapter",
        aliases=("adapter integration", "adapter-integration", "adapter_integration"),
        default_layers=("adapters", "composition", "adapter_tests", "unit_tests"),
    ),
    ModeSpec(
        name="e2e",
        aliases=(),
        default_layers=("e2e", "ui", "composition"),
    ),
    ModeSpec(
        name="tidy",
        aliases=(),
        default_layers=(
            "dsl",
            "driver",
            "domain",
            "adapters",
            "ui",
            "composition",
            "unit_tests",
            "adapter_tests",
            "e2e",
        ),
        optional_layers=("steps", "test_doubles"),
    ),
)


def _build_mode_aliases(specs: tuple[ModeSpec, ...]) -> dict[str, str]:
    """Build normalized alias lookup mapping bare and bracketed names to canonical modes."""
    aliases: dict[str, str] = {}
    for spec in specs:
        for raw in (spec.name, *spec.aliases):
            aliases[raw] = spec.name
            aliases[f"[{raw}]"] = spec.name
    return aliases


VALID_MODES: tuple[str, ...] = tuple(spec.name for spec in MODE_SPECS)

MODE_ALIASES: dict[str, str] = _build_mode_aliases(MODE_SPECS)

DEFAULT_MODES: dict[str, tuple[str, ...]] = {
    spec.name: spec.default_layers for spec in MODE_SPECS
}


@dataclass(frozen=True)
class GateConfig:
    """Resolved layer globs, mode allow-list, and protected-path patterns."""

    layers: dict[str, tuple[str, ...]]
    modes: dict[str, tuple[str, ...]]
    protected_paths: tuple[str, ...]


def normalize_mode(raw: object) -> str:
    """Normalize a work-item mode string into one of VALID_MODES."""
    if not isinstance(raw, str):
        raise ValueError(f"Mode must be a string, got {type(raw).__name__}")
    collapsed = re.sub(r"\s+", " ", raw.strip().lower())
    canonical = MODE_ALIASES.get(collapsed)
    if canonical is None:
        raise ValueError(
            f"Unsupported work-item mode '{raw}'; expected one of {VALID_MODES}."
        )
    return canonical


def _default_modes_for_layers(
    layers: Mapping[str, tuple[str, ...]],
    *,
    filter_defaults: bool,
) -> dict[str, tuple[str, ...]]:
    modes: dict[str, tuple[str, ...]] = {}
    for spec in MODE_SPECS:
        base = (
            tuple(name for name in spec.default_layers if name in layers)
            if filter_defaults
            else spec.default_layers
        )
        optional = tuple(
            name for name in spec.optional_layers if name in layers and name not in base
        )
        modes[spec.name] = (*base, *optional)
    return modes


def default_gate_config(repo_config: Mapping[str, Any] | None = None) -> GateConfig:
    """Build default Hexagonal layers, modes, and protected paths from repo config."""
    cfg = repo_config or {}
    layers, specs_dir = build_profile_layers(cfg)
    protected_paths = (f"{specs_dir}/**", *DEFAULT_PROTECTED_EXTRA)
    return GateConfig(
        layers=layers,
        modes=_default_modes_for_layers(layers, filter_defaults=False),
        protected_paths=protected_paths,
    )


def _is_non_empty_string_list(raw: Any) -> bool:
    return isinstance(raw, list) and all(
        isinstance(item, str) and item.strip() for item in cast(list[object], raw)
    )


def _validate_string_list(raw: Any, label: str) -> tuple[str, ...]:
    if not _is_non_empty_string_list(raw):
        raise ValueError(f"{label} must be an array of non-empty strings.")
    return tuple(normalize_rel_path(item) for item in raw)


def _validate_layer_names(raw: Any, label: str) -> tuple[str, ...]:
    if not _is_non_empty_string_list(raw):
        raise ValueError(f"{label} must be an array of non-empty strings.")
    return tuple(item.strip() for item in raw)


def _parse_layer_map(raw_layers: Any, label: str) -> dict[str, tuple[str, ...]]:
    """Validate and parse a JSON object mapping layer names to glob lists."""
    if not isinstance(raw_layers, dict):
        raise ValueError(f"'{label}' must be a JSON object.")
    parsed_layers: dict[str, tuple[str, ...]] = {}
    for layer_name, patterns in cast(dict[object, Any], raw_layers).items():
        if not isinstance(layer_name, str) or not layer_name.strip():
            raise ValueError(f"Layer names in '{label}' must be non-empty strings.")
        parsed_layers[layer_name.strip()] = _validate_string_list(
            patterns, f"{label}['{layer_name}']"
        )
    return parsed_layers


def _merge_extra_layers(
    layers: dict[str, tuple[str, ...]], raw_extra: Any
) -> None:
    extra_layers = _parse_layer_map(raw_extra, "layer_diff_gate.extra_layers")
    for layer_name, patterns in extra_layers.items():
        existing = layers.get(layer_name, ())
        layers[layer_name] = tuple(dict.fromkeys((*existing, *patterns)))


def _resolve_layers(
    raw_gate: Mapping[str, Any],
    default_layers: Mapping[str, tuple[str, ...]],
) -> tuple[dict[str, tuple[str, ...]], bool]:
    layers = dict(default_layers)
    custom_layers_provided = (
        "layers" in raw_gate and raw_gate["layers"] is not None
    )
    if custom_layers_provided:
        layers = _parse_layer_map(raw_gate["layers"], "layer_diff_gate.layers")
    if "extra_layers" in raw_gate and raw_gate["extra_layers"] is not None:
        _merge_extra_layers(layers, raw_gate["extra_layers"])
    return layers, custom_layers_provided


def _resolve_protected_paths(
    raw_gate: Mapping[str, Any],
    defaults: tuple[str, ...],
) -> tuple[str, ...]:
    if "protected_paths" in raw_gate and raw_gate["protected_paths"] is not None:
        return _validate_string_list(
            raw_gate["protected_paths"], "layer_diff_gate.protected_paths"
        )
    return defaults


def _parse_mode_entry(
    mode_key: object,
    layer_list: Any,
    layers: Mapping[str, tuple[str, ...]],
) -> tuple[str, tuple[str, ...]]:
    if not isinstance(mode_key, str) or not mode_key.strip():
        raise ValueError(
            "Mode names in 'layer_diff_gate.modes' must be non-empty strings."
        )
    norm_mode = normalize_mode(mode_key)
    resolved_names = _validate_layer_names(
        layer_list, f"layer_diff_gate.modes['{mode_key}']"
    )
    unknown = [name for name in resolved_names if name not in layers]
    if unknown:
        raise ValueError(
            f"layer_diff_gate.modes['{mode_key}'] references unknown layer(s): {unknown}"
        )
    return norm_mode, resolved_names


def _resolve_modes(
    raw_gate: Mapping[str, Any],
    layers: Mapping[str, tuple[str, ...]],
    custom_layers_provided: bool,
) -> dict[str, tuple[str, ...]]:
    modes = _default_modes_for_layers(layers, filter_defaults=custom_layers_provided)
    if "modes" not in raw_gate or raw_gate["modes"] is None:
        return modes
    raw_modes = raw_gate["modes"]
    if not isinstance(raw_modes, dict):
        raise ValueError("'layer_diff_gate.modes' must be a JSON object.")
    for mode_key, layer_list in cast(dict[object, Any], raw_modes).items():
        norm_mode, resolved_names = _parse_mode_entry(mode_key, layer_list, layers)
        modes[norm_mode] = resolved_names
    return modes


def resolve_gate_config(repo_config: Mapping[str, Any] | None = None) -> GateConfig:
    """Resolve GateConfig by merging optional `layer_diff_gate` overrides with defaults."""
    cfg = repo_config or {}
    raw_gate = cfg.get("layer_diff_gate")
    if raw_gate is not None and not isinstance(raw_gate, dict):
        raise ValueError(
            "Invalid 'layer_diff_gate' in .agents/project.json: must be a JSON object."
        )
    defaults = default_gate_config(cfg)
    if raw_gate is None:
        return defaults
    gate_map = cast(dict[str, Any], raw_gate)
    layers, custom_layers_provided = _resolve_layers(gate_map, defaults.layers)
    protected_paths = _resolve_protected_paths(gate_map, defaults.protected_paths)
    modes = _resolve_modes(gate_map, layers, custom_layers_provided)
    return GateConfig(layers=layers, modes=modes, protected_paths=protected_paths)


__all__ = [
    "DEFAULT_MODES",
    "DEFAULT_PROTECTED_EXTRA",
    "MODE_ALIASES",
    "MODE_SPECS",
    "VALID_GATE_PROFILES",
    "VALID_MODES",
    "GateConfig",
    "ModeSpec",
    "default_gate_config",
    "normalize_mode",
    "normalize_rel_path",
    "resolve_gate_config",
]
