"""Data models, policy loading, and path classification for complexity-guard."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import PurePosixPath
from typing import Any, Literal, cast


Language = Literal["python", "swift"]
ViolationKind = Literal["ceiling", "ratchet", "suppression", "ruff"]

DEFAULT_TEST_PATH_GLOBS: tuple[str, ...] = (
    "tests/**",
    "Tests/**",
    "UITests/**",
    "**/tests/**",
    "**/Tests/**",
    "*_test.py",
    "test_*.py",
    "*Tests.swift",
    "*Spec.swift",
    "*Specs.swift",
)


@dataclass(frozen=True, slots=True)
class FunctionMetric:
    """Measured complexity metrics for one function or method."""

    name: str
    line: int
    cyclomatic: int
    cognitive: int | None = None


@dataclass(frozen=True, slots=True)
class TypeMetric:
    """Measured structural metrics for one top-level type or class."""

    name: str
    line: int
    wmc: int
    method_count: int
    substantive: bool


@dataclass(frozen=True, slots=True)
class FileMetrics:
    """Aggregated complexity and structural metrics for a single source file."""

    functions: tuple[FunctionMetric, ...]
    total_cyclomatic: int
    types: tuple[TypeMetric, ...] = ()
    code_lines: int = 0


@dataclass(frozen=True, slots=True)
class SuppressionHit:
    """An inline complexity-suppression comment found in source code."""

    line: int
    directive: str


@dataclass(frozen=True, slots=True)
class Thresholds:
    """Ceiling and ratchet-floor thresholds for one file category and language."""

    max_cc: int
    ratchet_floor: int
    max_cognitive: int
    cognitive_ratchet_floor: int
    max_type_wmc: int
    type_wmc_ratchet_floor: int
    max_type_methods: int
    type_methods_ratchet_floor: int
    max_file_cc: int
    file_cc_ratchet_floor: int
    max_code_lines: int
    code_lines_ratchet_floor: int
    max_types: int


_INT_POLICY_FIELDS: tuple[str, ...] = (
    "prod_max_cc",
    "prod_ratchet_floor",
    "prod_max_cognitive",
    "prod_cognitive_ratchet_floor",
    "prod_max_type_wmc",
    "prod_type_wmc_ratchet_floor",
    "prod_max_type_methods",
    "prod_type_methods_ratchet_floor",
    "prod_max_file_cc",
    "prod_file_cc_ratchet_floor",
    "prod_max_code_lines",
    "prod_code_lines_ratchet_floor",
    "prod_max_types_swift",
    "prod_max_types_python",
    "test_max_cc",
    "test_ratchet_floor",
    "test_max_cognitive",
    "test_cognitive_ratchet_floor",
    "test_max_type_wmc",
    "test_type_wmc_ratchet_floor",
    "test_max_type_methods",
    "test_type_methods_ratchet_floor",
    "test_max_file_cc",
    "test_file_cc_ratchet_floor",
    "test_max_code_lines",
    "test_code_lines_ratchet_floor",
    "test_max_types_swift",
    "test_max_types_python",
)


@dataclass(frozen=True, slots=True)
class ComplexityPolicy:
    """Effective complexity-guard policy resolved from defaults and project config."""

    enabled: bool = True
    prod_max_cc: int = 8
    prod_ratchet_floor: int = 5
    prod_max_cognitive: int = 15
    prod_cognitive_ratchet_floor: int = 8
    prod_max_type_wmc: int = 35
    prod_type_wmc_ratchet_floor: int = 20
    prod_max_type_methods: int = 12
    prod_type_methods_ratchet_floor: int = 8
    prod_max_file_cc: int = 90
    prod_file_cc_ratchet_floor: int = 65
    prod_max_code_lines: int = 300
    prod_code_lines_ratchet_floor: int = 240
    prod_max_types_swift: int = 1
    prod_max_types_python: int = 2
    test_max_cc: int = 3
    test_ratchet_floor: int = 3
    test_max_cognitive: int = 6
    test_cognitive_ratchet_floor: int = 4
    test_max_type_wmc: int = 25
    test_type_wmc_ratchet_floor: int = 18
    test_max_type_methods: int = 15
    test_type_methods_ratchet_floor: int = 12
    test_max_file_cc: int = 65
    test_file_cc_ratchet_floor: int = 45
    test_max_code_lines: int = 450
    test_code_lines_ratchet_floor: int = 350
    test_max_types_swift: int = 3
    test_max_types_python: int = 6
    block_inline_disables: bool = True
    test_path_globs: tuple[str, ...] = DEFAULT_TEST_PATH_GLOBS

    def thresholds_for(
        self, *, is_test: bool, language: Language = "python"
    ) -> Thresholds:
        """Return ceiling and ratchet thresholds for category and language."""
        prefix = "test_" if is_test else "prod_"
        types_key = f"{prefix}max_types_{language}"
        return Thresholds(
            max_cc=getattr(self, f"{prefix}max_cc"),
            ratchet_floor=getattr(self, f"{prefix}ratchet_floor"),
            max_cognitive=getattr(self, f"{prefix}max_cognitive"),
            cognitive_ratchet_floor=getattr(self, f"{prefix}cognitive_ratchet_floor"),
            max_type_wmc=getattr(self, f"{prefix}max_type_wmc"),
            type_wmc_ratchet_floor=getattr(self, f"{prefix}type_wmc_ratchet_floor"),
            max_type_methods=getattr(self, f"{prefix}max_type_methods"),
            type_methods_ratchet_floor=getattr(
                self, f"{prefix}type_methods_ratchet_floor"
            ),
            max_file_cc=getattr(self, f"{prefix}max_file_cc"),
            file_cc_ratchet_floor=getattr(self, f"{prefix}file_cc_ratchet_floor"),
            max_code_lines=getattr(self, f"{prefix}max_code_lines"),
            code_lines_ratchet_floor=getattr(self, f"{prefix}code_lines_ratchet_floor"),
            max_types=getattr(self, types_key),
        )


@dataclass(frozen=True, slots=True)
class Violation:
    """A single complexity, ratchet, suppression, or ruff violation."""

    kind: ViolationKind
    symbol: str
    line: int
    message: str


@dataclass(frozen=True, slots=True)
class FileEvaluation:
    """Evaluation outcome for one checked source file."""

    rel_path: str
    is_test: bool
    violations: tuple[Violation, ...]
    delta_summary: str


def _parse_bool(raw: Mapping[str, Any], key: str, default: bool) -> bool:
    if key not in raw:
        return default
    val = raw[key]
    if not isinstance(val, bool):
        raise ValueError(f"complexity_guard.{key} must be a boolean")
    return val


def _parse_int(raw: Mapping[str, Any], key: str, default: int) -> int:
    if key not in raw:
        return default
    val = raw[key]
    if isinstance(val, bool) or not isinstance(val, int) or val < 1:
        raise ValueError(f"complexity_guard.{key} must be a positive integer")
    return val


def _parse_globs(raw: Mapping[str, Any], default: tuple[str, ...]) -> tuple[str, ...]:
    if "test_path_globs" not in raw:
        return default
    val = raw["test_path_globs"]
    if not isinstance(val, list):
        raise ValueError("complexity_guard.test_path_globs must be a list of non-empty strings")
    cleaned: list[str] = []
    for entry in cast(list[object], val):
        if not isinstance(entry, str) or not entry.strip():
            raise ValueError("complexity_guard.test_path_globs must be a list of non-empty strings")
        cleaned.append(entry.strip())
    return tuple(cleaned)


def load_policy(repo_config: Mapping[str, Any]) -> ComplexityPolicy:
    """Load ComplexityPolicy from `.agents/project.json` `complexity_guard` section."""
    defaults = ComplexityPolicy()
    raw = repo_config.get("complexity_guard")
    if raw is None:
        return defaults
    if not isinstance(raw, Mapping):
        raise ValueError("complexity_guard config must be a JSON object")

    raw_map = cast(Mapping[str, Any], raw)
    int_kwargs = {
        key: _parse_int(raw_map, key, getattr(defaults, key))
        for key in _INT_POLICY_FIELDS
    }
    return ComplexityPolicy(
        enabled=_parse_bool(raw_map, "enabled", defaults.enabled),
        block_inline_disables=_parse_bool(
            raw_map, "block_inline_disables", defaults.block_inline_disables
        ),
        test_path_globs=_parse_globs(raw_map, defaults.test_path_globs),
        **int_kwargs,
    )


def _match_glob(rel_path: str, pattern: str) -> bool:
    name = PurePosixPath(rel_path).name
    if "/" not in pattern:
        return fnmatch(name, pattern) or fnmatch(rel_path, pattern)
    if pattern.startswith("**/"):
        suffix = pattern[3:]
        return fnmatch(rel_path, suffix) or fnmatch(rel_path, pattern)
    if pattern.endswith("/**"):
        prefix = pattern[:-3]
        return rel_path == prefix or rel_path.startswith(prefix + "/")
    return fnmatch(rel_path, pattern)


def is_test_path(rel_path: str, globs: Sequence[str] = DEFAULT_TEST_PATH_GLOBS) -> bool:
    """Return True if the POSIX relative path matches any test-path glob."""
    normalized = PurePosixPath(rel_path).as_posix().lstrip("./")
    return any(_match_glob(normalized, pattern) for pattern in globs)


def __getattr__(name: str) -> Any:
    if name in {"evaluate_file_complexity", "format_evaluation"}:
        import complexity_evaluator

        return getattr(complexity_evaluator, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
