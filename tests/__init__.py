"""Test package bootstrap aligning sys.path with pyrightconfig.json extraPaths."""

from __future__ import annotations

import json
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]


def _add_sys_path(rel: str) -> None:
    candidate = (_REPO_ROOT / rel).resolve()
    text = str(candidate)
    if candidate.is_dir() and text not in sys.path:
        sys.path.insert(0, text)


def _bootstrap_test_paths() -> None:
    config_path = _REPO_ROOT / "pyrightconfig.json"
    if not config_path.is_file():
        return
    data = json.loads(config_path.read_text(encoding="utf-8"))
    for rel in data.get("extraPaths", ()):
        _add_sys_path(rel)


_bootstrap_test_paths()
