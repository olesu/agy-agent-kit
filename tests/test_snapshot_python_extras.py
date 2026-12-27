"""Focused unit tests for Python snapshot extras (gate layers, steps, doubles)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = (
    REPO_ROOT / "plugins" / "atdd-kit" / "skills" / "three-amigos" / "scripts"
)
sys.path.insert(0, str(SCRIPTS_DIR))

import snapshot_context  # noqa: E402
import snapshot_python_extras  # noqa: E402


def _write_file(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


class SnapshotPythonExtrasTests(unittest.TestCase):
    def test_flat_python_sources_group_by_layer_diff_gate_layers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(root / "src" / "pkg" / "sync.py", "def run_sync() -> None: pass\n")
            _write_file(root / "src" / "pkg" / "store_sql.py", "class SqlStore: pass\n")
            _write_file(root / "src" / "pkg" / "tui.py", "class App: pass\n")
            _write_file(root / "src" / "pkg" / "cli.py", "def main() -> None: pass\n")
            config = {
                "layer_diff_gate": {
                    "layers": {
                        "domain": ["src/pkg/sync.py"],
                        "adapters": ["src/pkg/store_sql.py"],
                        "ui": ["src/pkg/tui.py"],
                        "composition": ["src/pkg/cli.py"],
                    }
                }
            }
            lines = snapshot_python_extras.extract_python_sources_for_config(
                root, "src/pkg", config
            )

        joined = "\n".join(lines)
        domain_part, rest = joined.split("### Adapters", 1)
        adapters_part, rest = rest.split("### UI", 1)
        ui_part, comp_part = rest.split("### Composition Root", 1)
        self.assertIn("src/pkg/sync.py", domain_part)
        self.assertIn("src/pkg/store_sql.py", adapters_part)
        self.assertIn("src/pkg/tui.py", ui_part)
        self.assertIn("src/pkg/cli.py", comp_part)

    def test_layer_globs_prefer_more_specific_patterns_over_catchall(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(root / "src" / "pkg" / "domain" / "rules.py", "class Rule: pass\n")
            _write_file(root / "src" / "pkg" / "cli.py", "def main() -> None: pass\n")
            config = {
                "layer_diff_gate": {
                    "layers": {
                        "composition": ["src/pkg/*"],
                        "domain": ["src/pkg/domain/**"],
                    }
                }
            }
            lines = snapshot_python_extras.extract_python_sources_for_config(
                root, "src/pkg", config
            )

        joined = "\n".join(lines)
        domain_part, comp_part = joined.split("### Composition Root", 1)
        self.assertIn("src/pkg/domain/rules.py", domain_part)
        self.assertIn("src/pkg/cli.py", comp_part)

    def test_layer_globs_merge_extra_layers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(root / "src" / "pkg" / "extra_ui.py", "class View: pass\n")
            config = {
                "layer_diff_gate": {
                    "layers": {"domain": ["src/pkg/domain/**"]},
                    "extra_layers": {"ui": ["./src/pkg/extra_ui.py"]},
                }
            }
            lines = snapshot_python_extras.extract_python_sources_for_config(
                root, "src/pkg", config
            )

        joined = "\n".join(lines)
        ui_part = joined.split("### UI", 1)[1].split("### Composition Root", 1)[0]
        self.assertIn("src/pkg/extra_ui.py", ui_part)

    def test_sources_without_layer_diff_gate_preserve_subdir_layout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(root / "src" / "domain" / "core.py", "class Core: pass\n")
            _write_file(root / "src" / "app.py", "def main() -> None: pass\n")
            lines = snapshot_python_extras.extract_python_sources_for_config(
                root, "src", {}
            )

        joined = "\n".join(lines)
        self.assertIn("### Domain (`src/domain/`)", joined)
        self.assertIn("### Composition Root (`src/`)", joined)
        self.assertIn("src/domain/core.py", joined)
        self.assertIn("src/app.py", joined)

    def test_extract_python_steps_reads_plain_and_parser_decorators(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(
                root / "tests" / "steps" / "test_sync.py",
                "from pytest_bdd import given, parsers, then, when\n\n"
                '@given(parsers.parse(\'a dotfile "{name}"\'))\n'
                "def step_given(name: str) -> None: pass\n\n"
                '@when("the user syncs")\n'
                "def step_when() -> None: pass\n\n"
                '@then(name=\'status is "{state}"\')\n'
                "def step_then(state: str) -> None: pass\n",
            )
            lines = snapshot_python_extras.extract_python_steps(root)

        joined = "\n".join(lines)
        self.assertIn("`tests/steps/test_sync.py`:", joined)
        self.assertIn('`Given`: `a dotfile "{name}"`', joined)
        self.assertIn("`When`: `the user syncs`", joined)
        self.assertIn('`Then`: `status is "{state}"`', joined)

    def test_extract_python_steps_handles_syntax_error_and_skips_non_step_files(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(root / "tests" / "steps" / "helpers.py", "def helper(): pass\n")
            _write_file(root / "tests" / "steps" / "bad.py", "def broken(:\n")
            lines = snapshot_python_extras.extract_python_steps(root)

        joined = "\n".join(lines)
        self.assertNotIn("helpers.py", joined)
        self.assertIn("tests/steps/bad.py", joined)
        self.assertIn("parse error: SyntaxError", joined)

    def test_extract_python_doubles_summarizes_classes_and_skips_empty_init(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(root / "tests" / "doubles" / "__init__.py", "")
            _write_file(
                root / "tests" / "doubles" / "fake_git.py",
                "class FakeGit:\n    def set_head(self, sha: str) -> None: pass\n",
            )
            lines = snapshot_python_extras.extract_python_doubles(root)

        joined = "\n".join(lines)
        self.assertNotIn("__init__.py", joined)
        self.assertIn("`tests/doubles/fake_git.py`", joined)
        self.assertIn("`class FakeGit`", joined)
        self.assertIn("`def set_head(sha: str) -> None`", joined)

    def test_build_snapshot_includes_steps_and_doubles_when_present_or_configured(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(
                root / ".agents" / "project.json",
                json.dumps(
                    {
                        "snapshot_profile": "python-hexagonal",
                        "steps_dir": "custom/steps",
                    }
                ),
            )
            _write_file(
                root / "tests" / "doubles" / "mem_store.py",
                "class InMemoryStore:\n    pass\n",
            )
            snapshot, errors = snapshot_context.build_snapshot(root, include_drive=False)

        self.assertEqual(errors, [])
        self.assertIn("## Existing Step Definitions (`custom/steps/`)", snapshot)
        self.assertIn("(custom/steps directory not found)", snapshot)
        self.assertIn("## Existing Test Doubles (`tests/doubles/`)", snapshot)
        self.assertIn("`class InMemoryStore`", snapshot)

    def test_build_snapshot_omits_steps_and_doubles_when_absent_and_unconfigured(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(root / "src" / "domain" / "item.py", "class Item: pass\n")
            snapshot, errors = snapshot_context.build_snapshot(
                root, profile="python-hexagonal", include_drive=False
            )

        self.assertEqual(errors, [])
        self.assertNotIn("## Existing Step Definitions", snapshot)
        self.assertNotIn("## Existing Test Doubles", snapshot)


if __name__ == "__main__":
    unittest.main()
