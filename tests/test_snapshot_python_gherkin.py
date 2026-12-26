"""Unit tests for Python AST and Gherkin snapshot extractors."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ROOT = REPO_ROOT / "plugins" / "atdd-kit"
SCRIPTS_DIR = PLUGIN_ROOT / "skills" / "three-amigos" / "scripts"
MCP_SCRIPTS_DIR = PLUGIN_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))
sys.path.insert(0, str(MCP_SCRIPTS_DIR))

import atdd_mcp_server  # noqa: E402
import snapshot_context  # noqa: E402
import snapshot_gherkin  # noqa: E402
import snapshot_python  # noqa: E402
import snapshot_python_source  # noqa: E402


def _write_file(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


class SnapshotPythonGherkinTests(unittest.TestCase):
    def test_gherkin_extracts_feature_rule_scenario_and_outline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            feature = root / "tests" / "specs" / "billing.feature"
            _write_file(
                feature,
                "@billing\n"
                "# leading comment\n"
                "Feature: Invoice Billing\n"
                "  Scenario: Send invoice\n"
                "    Given a draft containing:\n"
                '      """\n'
                "      Scenario: Fake inside docstring\n"
                '      """\n'
                "  Rule: Discounts\n"
                "    Scenario Outline: Apply tier discount\n"
                "      Given a <tier> account\n",
            )
            lines = snapshot_gherkin.extract_feature_specs(root)

        joined = "\n".join(lines)
        self.assertIn("`tests/specs/billing.feature` — `Feature: Invoice Billing`", joined)
        self.assertIn('  - `Scenario`: "Send invoice"', joined)
        self.assertIn("  - `Rule: Discounts`", joined)
        self.assertIn('    - `Scenario Outline`: "Apply tier discount"', joined)
        self.assertNotIn("Fake inside docstring", joined)

    def test_python_specs_extracts_pytest_functions_classes_and_docstrings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(root / "tests" / "specs" / "conftest.py", "def helper(): pass\n")
            _write_file(
                root / "tests" / "specs" / "test_billing.py",
                '"""Billing acceptance specs."""\n\n'
                "def test_issues_invoice() -> None:\n"
                '    """Issues an invoice for a valid order."""\n\n'
                "async def test_retries_timeout() -> None:\n"
                "    pass\n\n"
                "class TestRefunds:\n"
                '    """Refund scenarios."""\n'
                "    def test_partial_refund(self) -> None:\n"
                '        """Refunds requested partial amount."""\n\n'
                "class TestEmptyHelper:\n"
                "    def build_fixture(self) -> None:\n"
                "        pass\n",
            )
            lines = snapshot_python.extract_python_specs(root)

        joined = "\n".join(lines)
        self.assertNotIn("conftest.py", joined)
        self.assertNotIn("TestEmptyHelper", joined)
        self.assertIn('`tests/specs/test_billing.py` — "Billing acceptance specs."', joined)
        self.assertIn('  - `test_issues_invoice()`: "Issues an invoice for a valid order."', joined)
        self.assertIn("  - `test_retries_timeout()`", joined)
        self.assertIn('  - `class TestRefunds` (pytest) — "Refund scenarios."', joined)
        self.assertIn('    - `test_partial_refund()`: "Refunds requested partial amount."', joined)

    def test_python_specs_extracts_unittest_testcase_subclasses(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(
                root / "tests" / "specs" / "test_sync.py",
                "import unittest\n\n"
                "class SyncSpecs(unittest.TestCase):\n"
                "    def test_syncs_items(self) -> None:\n"
                '        """Syncs pending items."""\n\n'
                "class AsyncSyncSpecs(unittest.IsolatedAsyncioTestCase):\n"
                "    async def test_async_sync(self) -> None:\n"
                "        pass\n",
            )
            lines = snapshot_python.extract_python_specs(root)

        joined = "\n".join(lines)
        self.assertIn("`class SyncSpecs` (unittest)", joined)
        self.assertIn('`test_syncs_items()`: "Syncs pending items."', joined)
        self.assertIn("`class AsyncSyncSpecs` (unittest)", joined)
        self.assertIn("`test_async_sync()`", joined)

    def test_python_specs_handles_syntax_error_without_crashing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(root / "tests" / "specs" / "test_broken.py", "def test_bad(:\n")
            lines = snapshot_python.extract_python_specs(root)

        joined = "\n".join(lines)
        self.assertIn("tests/specs/test_broken.py", joined)
        self.assertIn("parse error: SyntaxError", joined)

    def test_python_dsl_extracts_public_classes_and_functions_skipping_private(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(
                root / "tests" / "dsl" / "customer.py",
                "class CustomerActions:\n"
                "    def opens_dashboard(self, user: str) -> None:\n"
                "        pass\n"
                "    def _secret_helper(self) -> None:\n"
                "        pass\n\n"
                "class _InternalState:\n"
                "    pass\n\n"
                "def expect_balance(expected: int) -> bool:\n"
                "    return expected > 0\n\n"
                "def _private_fn() -> None:\n"
                "    pass\n",
            )
            lines = snapshot_python.extract_python_dsl_surface(root)

        joined = "\n".join(lines)
        self.assertIn("`CustomerActions` (`tests/dsl/customer.py`):", joined)
        self.assertIn("`def opens_dashboard(user: str) -> None`", joined)
        self.assertIn("`tests/dsl/customer.py` (functions):", joined)
        self.assertIn("`def expect_balance(expected: int) -> bool`", joined)
        self.assertNotIn("_secret_helper", joined)
        self.assertNotIn("_InternalState", joined)
        self.assertNotIn("_private_fn", joined)

    def test_python_driver_protocols_scans_multiple_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(
                root / "tests" / "driver" / "ports.py",
                "import typing\nfrom typing import Protocol, TypeVar\n\n"
                "T = TypeVar('T')\n\n"
                "class AuthDriver(Protocol):\n"
                "    def sign_in(self, user: str) -> None: ...\n\n"
                "class StoreDriver(typing.Protocol):\n"
                "    def load(self) -> dict[str, str]: ...\n\n"
                "class GenericDriver(Protocol[T]):\n"
                "    def fetch(self) -> T: ...\n",
            )
            _write_file(
                root / "tests" / "driver" / "fake_auth.py",
                "class FakeAuthDriver:\n"
                "    def sign_in(self, user: str) -> None: pass\n",
            )
            lines = snapshot_python.extract_python_driver_protocols(root)

        joined = "\n".join(lines)
        self.assertIn("`protocol AuthDriver`", joined)
        self.assertIn("`def sign_in(user: str) -> None`", joined)
        self.assertIn("`protocol StoreDriver`", joined)
        self.assertIn("`protocol GenericDriver`", joined)
        self.assertNotIn("FakeAuthDriver", joined)

    def test_python_sources_map_uses_default_layers_and_composition_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(root / "src" / "domain" / "__init__.py", "")
            _write_file(
                root / "src" / "domain" / "models.py",
                "from dataclasses import dataclass\nfrom enum import Enum\nfrom typing import Protocol\n\n"
                "@dataclass(frozen=True)\nclass Invoice:\n    total: int\n\n"
                "class Status(Enum):\n    OPEN = 'open'\n\n"
                "class InvoicePort(Protocol):\n    def save(self, inv: Invoice) -> None: ...\n",
            )
            _write_file(root / "src" / "adapters" / "repo.py", "class SqlRepo:\n    pass\n")
            _write_file(root / "src" / "ui" / "cli.py", "def render() -> str:\n    return ''\n")
            _write_file(root / "src" / "app.py", "def main() -> None:\n    pass\n")
            lines = snapshot_python_source.extract_python_sources_map(root)

        joined = "\n".join(lines)
        self.assertIn("### Domain (`src/domain/`)", joined)
        self.assertIn("### Adapters (`src/adapters/`)", joined)
        self.assertIn("### UI (`src/ui/`)", joined)
        self.assertIn("### Composition Root (`src/`)", joined)
        self.assertIn("`dataclass Invoice`", joined)
        self.assertIn("`enum Status`", joined)
        self.assertIn("`protocol InvoicePort`", joined)
        self.assertIn("`src/app.py`", joined)
        self.assertNotIn("__init__.py", joined)

    def test_python_sources_map_respects_configured_source_layers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(
                root / ".agents" / "project.json",
                json.dumps(
                    {
                        "snapshot_profile": "python-hexagonal",
                        "source_layers": ["core", "cli"],
                    }
                ),
            )
            _write_file(root / "src" / "core" / "service.py", "class Service:\n    pass\n")
            _write_file(root / "src" / "cli" / "cmd.py", "def run() -> None:\n    pass\n")
            snapshot, errors = snapshot_context.build_snapshot(root, include_drive=False)

        self.assertEqual(errors, [])
        self.assertIn("### Core (`src/core/`)", snapshot)
        self.assertIn("### CLI (`src/cli/`)", snapshot)
        self.assertNotIn("### Domain (`src/domain/`)", snapshot)

    def test_build_snapshot_python_hexagonal_combines_feature_and_python_specs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(
                root / "tests" / "specs" / "login.feature",
                "Feature: Login\n  Scenario: Valid user signs in\n",
            )
            _write_file(
                root / "tests" / "specs" / "test_login.py",
                "def test_valid_user_signs_in() -> None:\n    pass\n",
            )
            snapshot, errors = snapshot_context.build_snapshot(
                root, profile="python-hexagonal", include_drive=False
            )

        self.assertEqual(errors, [])
        self.assertIn("`Feature: Login`", snapshot)
        self.assertIn("`test_valid_user_signs_in()`", snapshot)

    def test_build_snapshot_generic_parses_feature_files_without_duplicating_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(
                root / "Tests" / "Specs" / "search.feature",
                "Feature: Search\n  Scenario: Finds match\n",
            )
            _write_file(
                root / "Tests" / "Specs" / "other.spec.ts",
                "// spec\n",
            )
            snapshot, errors = snapshot_context.build_snapshot(
                root, profile="generic", include_drive=False
            )

        self.assertEqual(errors, [])
        specs_section = snapshot.split("## DSL", 1)[0]
        self.assertEqual(specs_section.count("Tests/Specs/search.feature"), 1)
        self.assertIn("`Feature: Search`", specs_section)
        self.assertIn("Tests/Specs/other.spec.ts", specs_section)

    def test_mcp_server_exposes_python_hexagonal_profile_and_runs_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_file(
                root / "src" / "domain" / "cleaner.py",
                "class Cleaner:\n    def run(self) -> None: pass\n",
            )
            list_resp = atdd_mcp_server.handle_message(
                {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
            )
            assert list_resp is not None
            snap_tool = next(
                t for t in list_resp["result"]["tools"] if t["name"] == "snapshot_context"
            )
            self.assertIn(
                "python-hexagonal",
                snap_tool["inputSchema"]["properties"]["profile"]["enum"],
            )

            call_resp = atdd_mcp_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "snapshot_context",
                        "arguments": {
                            "repo_path": str(root),
                            "profile": "python-hexagonal",
                            "include_drive": False,
                        },
                    },
                }
            )
            assert call_resp is not None
            self.assertFalse(call_resp["result"]["isError"])
            self.assertIn("`class Cleaner`", call_resp["result"]["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()
