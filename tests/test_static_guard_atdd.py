"""Single-behavior unit tests for Hexagonal import presets and ATDD static guards."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

import guard_models as models
import import_boundary_guard as ib_guard
import integrity_guard


def _codes(findings: tuple[models.Finding, ...]) -> list[str]:
    return [item.code for item in findings]


def _flat_python_policy(
    layers: dict[str, list[str]],
    *,
    extra_layers: dict[str, list[str]] | None = None,
    sources_dir: str | None = None,
) -> models.StaticGuardPolicy:
    gate: dict[str, object] = {"layers": layers}
    if extra_layers is not None:
        gate["extra_layers"] = extra_layers
    cfg: dict[str, object] = {"snapshot_profile": "python-hexagonal", "layer_diff_gate": gate}
    if sources_dir is not None:
        cfg["sources_dir"] = sources_dir
    return models.load_policy(cfg)


def _rule_by_name(
    policy: models.StaticGuardPolicy, name: str
) -> models.ImportBoundaryRule:
    for rule in policy.import_boundaries:
        if rule.name == name:
            return rule
    raise AssertionError(f"Missing preset rule '{name}'")


class HexagonalPresetTests(unittest.TestCase):
    def test_python_hexagonal_profile_auto_derives_default_import_boundaries(self) -> None:
        policy = models.load_policy({"snapshot_profile": "python-hexagonal"})
        names = [rule.name for rule in policy.import_boundaries]
        self.assertEqual(
            names,
            [
                "domain-no-adapters-or-ui",
                "ui-no-adapters",
                "specs-no-adapters-or-ui",
                "dsl-no-adapters-ui-or-io",
                "steps-no-driver-or-prod",
            ],
        )

    def test_layer_diff_gate_profile_activates_python_presets(self) -> None:
        policy = models.load_policy(
            {"layer_diff_gate": {"profile": "python-hexagonal"}}
        )
        names = [rule.name for rule in policy.import_boundaries]
        self.assertIn("domain-no-adapters-or-ui", names)
        self.assertIn("dsl-no-adapters-ui-or-io", names)
        self.assertIn("steps-no-driver-or-prod", names)

    def test_python_domain_preset_blocks_new_ui_and_io_frameworks(self) -> None:
        policy = models.load_policy({"snapshot_profile": "python-hexagonal"})
        libs = ("textual", "rich", "sqlite3", "subprocess", "httpx", "requests", "aiohttp")
        for lib in libs:
            with self.subTest(lib=lib):
                findings = ib_guard.check_import_boundaries(
                    "src/janitor/domain/service.py",
                    f"import {lib}\n",
                    None,
                    policy,
                )
                self.assertEqual(_codes(findings), ["domain-no-adapters-or-ui"])

    def test_flat_layout_domain_blocks_adapter_and_ui_imports_only(self) -> None:
        policy = _flat_python_policy(
            {
                "domain": ["src/pkg/policy.py", "src/pkg/models.py"],
                "adapters": ["src/pkg/store.py"],
                "ui": ["src/pkg/tui.py"],
            }
        )
        blocked = ib_guard.check_import_boundaries(
            "src/pkg/policy.py",
            "import pkg.store\nfrom .tui import App\n",
            None,
            policy,
        )
        self.assertEqual([(f.code, f.line) for f in blocked], [
            ("domain-no-adapters-or-ui", 1),
            ("domain-no-adapters-or-ui", 2),
        ])
        allowed = ib_guard.check_import_boundaries(
            "src/pkg/policy.py",
            "from .models import Item\nfrom pathlib import Path\n",
            None,
            policy,
        )
        self.assertEqual(allowed, ())

    def test_flat_layout_ui_blocks_adapters_and_allows_domain_and_textual(self) -> None:
        policy = _flat_python_policy(
            {
                "domain": ["src/pkg/policy.py"],
                "adapters": ["src/pkg/store.py"],
                "ui": ["src/pkg/tui.py"],
            }
        )
        blocked = ib_guard.check_import_boundaries(
            "src/pkg/tui.py",
            "from pkg.store import SqlStore\n",
            None,
            policy,
        )
        self.assertEqual(_codes(blocked), ["ui-no-adapters"])
        allowed = ib_guard.check_import_boundaries(
            "src/pkg/tui.py",
            "from pkg.policy import decide\nfrom textual.app import App\n",
            None,
            policy,
        )
        self.assertEqual(allowed, ())

    def test_extra_layers_merge_into_preset_files_and_forbid_lists(self) -> None:
        policy = _flat_python_policy(
            {
                "domain": ["src/pkg/policy.py"],
                "adapters": ["src/pkg/store.py"],
            },
            extra_layers={
                "domain": ["src/pkg/rules.py"],
                "adapters": ["src/pkg/http_client.py"],
            },
        )
        domain_rule = _rule_by_name(policy, "domain-no-adapters-or-ui")
        self.assertIn("src/pkg/rules.py", domain_rule.files)
        self.assertIn("pkg.http_client", domain_rule.forbid)
        findings = ib_guard.check_import_boundaries(
            "src/pkg/rules.py",
            "import pkg.http_client\n",
            None,
            policy,
        )
        self.assertEqual(_codes(findings), ["domain-no-adapters-or-ui"])

    def test_dsl_preset_blocks_adapters_ui_and_io_while_allowing_driver_and_domain(
        self,
    ) -> None:
        policy = _flat_python_policy(
            {
                "domain": ["src/pkg/models.py"],
                "adapters": ["src/pkg/store.py"],
                "ui": ["src/pkg/tui.py"],
                "dsl": ["tests/dsl/**"],
                "driver": ["tests/driver/**"],
            }
        )
        blocked = ib_guard.check_import_boundaries(
            "tests/dsl/app_dsl.py",
            "\n".join(
                [
                    "import pkg.store",
                    "import pkg.tui",
                    "import textual",
                    "import sqlite3",
                    "import subprocess",
                    "import httpx",
                ]
            )
            + "\n",
            None,
            policy,
        )
        self.assertEqual(len(blocked), 6)
        self.assertTrue(all(f.code == "dsl-no-adapters-ui-or-io" for f in blocked))
        allowed = ib_guard.check_import_boundaries(
            "tests/dsl/app_dsl.py",
            "from tests.driver.harness import Harness\nfrom pkg.models import Item\n",
            None,
            policy,
        )
        self.assertEqual(allowed, ())

    def test_steps_preset_blocks_driver_doubles_prod_and_io_while_allowing_dsl(
        self,
    ) -> None:
        policy = _flat_python_policy(
            {
                "domain": ["src/pkg/models.py"],
                "adapters": ["src/pkg/store.py"],
                "ui": ["src/pkg/tui.py"],
                "dsl": ["tests/dsl/**"],
                "steps": ["tests/steps/**"],
                "driver": ["tests/driver/**"],
                "test_doubles": ["tests/doubles/**"],
            },
            sources_dir="src/pkg",
        )
        blocked = ib_guard.check_import_boundaries(
            "tests/steps/test_flow.py",
            "\n".join(
                [
                    "from tests.driver import harness",
                    "from tests.doubles import fake_store",
                    "import pkg",
                    "import subprocess",
                ]
            )
            + "\n",
            None,
            policy,
        )
        self.assertEqual(len(blocked), 4)
        self.assertTrue(all(f.code == "steps-no-driver-or-prod" for f in blocked))
        allowed = ib_guard.check_import_boundaries(
            "tests/steps/test_flow.py",
            "from pytest_bdd import given\nfrom tests.dsl import app_dsl\n",
            None,
            policy,
        )
        self.assertEqual(allowed, ())

    def test_specs_preset_honors_flat_layout_and_custom_specs_glob(self) -> None:
        policy = _flat_python_policy(
            {
                "specs": ["features/specs/**"],
                "adapters": ["src/pkg/store.py"],
                "ui": ["src/pkg/tui.py"],
            }
        )
        blocked = ib_guard.check_import_boundaries(
            "features/specs/test_clean.py",
            "import pkg.store\nimport pkg.tui\n",
            None,
            policy,
        )
        self.assertEqual(
            [f.code for f in blocked],
            ["specs-no-adapters-or-ui", "specs-no-adapters-or-ui"],
        )

    def test_non_python_and_broad_catchall_globs_avoid_spurious_or_self_blocks(
        self,
    ) -> None:
        policy = _flat_python_policy(
            {
                "domain": ["src/pkg/models.py"],
                "ui": ["src/pkg/*.py"],
                "specs": ["tests/specs/*.feature"],
            }
        )
        domain_rule = _rule_by_name(policy, "domain-no-adapters-or-ui")
        self.assertNotIn("pkg", domain_rule.forbid)
        self.assertFalse(any("feature" in pat for pat in domain_rule.forbid))
        allowed = ib_guard.check_import_boundaries(
            "src/pkg/models.py",
            "from .helpers import normalize\n",
            None,
            policy,
        )
        self.assertEqual(allowed, ())

    def test_swift_hexagonal_profile_auto_derives_default_import_boundaries(self) -> None:
        policy = models.load_policy({"snapshot_profile": "swift-hexagonal"})
        names = [rule.name for rule in policy.import_boundaries]
        self.assertEqual(
            names,
            ["swift-domain-no-ui", "swift-dsl-no-ui-or-http", "swift-specs-no-ui"],
        )

    def test_explicit_import_boundaries_override_profile_defaults(self) -> None:
        policy = models.load_policy(
            {"snapshot_profile": "swift-hexagonal", "import_boundaries": []}
        )
        self.assertEqual(policy.import_boundaries, ())

    def test_extract_swift_imports_handles_modifiers_and_ignores_comments(self) -> None:
        src = (
            "// import FakeUI\n"
            "import SwiftUI\n"
            "@testable import MyApp\n"
            "public import struct Foundation.URL\n"
        )
        self.assertEqual(
            ib_guard.extract_swift_imports(src),
            [(2, "SwiftUI"), (3, "MyApp"), (4, "Foundation.URL")],
        )

    def test_scan_repo_import_boundaries_blocks_swift_ui_import_in_domain(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            target = repo / "Sources" / "Domain" / "Service.swift"
            target.parent.mkdir(parents=True)
            _ = target.write_text("import SwiftUI\nstruct Service {}\n", encoding="utf-8")
            policy = models.load_policy({"snapshot_profile": "swift-hexagonal"})
            reports = ib_guard.scan_repo_import_boundaries(repo, policy)
            self.assertEqual(len(reports), 1)
            self.assertEqual(reports[0].findings[0].code, "swift-domain-no-ui")


class AtddIntegrityChecksTests(unittest.TestCase):
    def test_detects_compound_and_in_feature_spec(self) -> None:
        src = "Feature: Cart\n  Scenario: Adds item and applies coupon\n"
        res = integrity_guard.check_test_integrity(
            "tests/specs/cart.feature", src, None, models.StaticGuardPolicy()
        )
        self.assertEqual(_codes(res), ["spec-compound-and"])

    def test_detects_compound_and_in_swift_spec(self) -> None:
        src = '@Test("Loads profile and updates badge")\nfunc loadsProfile() {}\n'
        res = integrity_guard.check_test_integrity(
            "Tests/Specs/ProfileSpecs.swift", src, None, models.StaticGuardPolicy()
        )
        self.assertEqual(_codes(res), ["spec-compound-and"])

    def test_detects_compound_and_in_python_spec(self) -> None:
        src = "def test_logs_in_and_loads_feed() -> None:\n    assert 1 == 1\n"
        res = integrity_guard.check_test_integrity(
            "tests/specs/test_auth.py", src, None, models.StaticGuardPolicy()
        )
        self.assertEqual(_codes(res), ["spec-compound-and"])

    def test_ignores_compound_and_in_regular_unit_tests(self) -> None:
        src = "def test_parses_and_formats() -> None:\n    assert 1 == 1\n"
        res = integrity_guard.check_test_integrity(
            "tests/test_parser.py", src, None, models.StaticGuardPolicy()
        )
        self.assertEqual(res, ())

    def test_detects_dsl_transport_and_ui_leaks_and_ignores_comments(self) -> None:
        src = (
            "// Avoid URLSession here\n"
            "let client = URLSession.shared\n"
        )
        res = integrity_guard.check_test_integrity(
            "Tests/Dsl/CustomerDSL.swift", src, None, models.StaticGuardPolicy()
        )
        self.assertEqual([(f.code, f.line) for f in res], [("dsl-leak", 2)])

    def test_detects_swift_blanket_catch_and_allows_typed_catch(self) -> None:
        src = (
            "func check() {\n"
            "    do { try run() } catch let err as MyError { _ = err }\n"
            "    do { try run() } catch { print(error) }\n"
            "}\n"
        )
        res = integrity_guard.check_test_integrity(
            "Tests/Driver/AppDriver.swift", src, None, models.StaticGuardPolicy()
        )
        self.assertEqual([(f.code, f.line) for f in res], [("test-blanket-catch", 3)])

    def test_does_not_duplicate_empty_catch_as_blanket_catch(self) -> None:
        src = "func check() {\n    do { try run() } catch {}\n}\n"
        res = integrity_guard.check_test_integrity(
            "Tests/AppTests.swift", src, None, models.StaticGuardPolicy()
        )
        self.assertEqual(_codes(res), ["test-swallow"])

    def test_detects_textual_sqlite3_and_subprocess_in_python_dsl(self) -> None:
        src = "import textual\nimport sqlite3\nimport subprocess\n"
        res = integrity_guard.check_test_integrity(
            "tests/dsl/app_dsl.py", src, None, models.StaticGuardPolicy()
        )
        self.assertEqual([(f.code, f.line) for f in res], [("dsl-leak", 1), ("dsl-leak", 2), ("dsl-leak", 3)])

    def test_step_file_blocks_driver_doubles_prod_and_io_imports(self) -> None:
        src = "\n".join([
            "from tests.driver import harness",
            "from tests.doubles import fake_store",
            "from ..driver import env",
            "from janitor.models import Item",
            "import janitor",
            "import sqlite3",
            "import subprocess",
        ]) + "\n"
        res = integrity_guard.check_test_integrity(
            "tests/steps/test_flow.py", src, None, models.StaticGuardPolicy()
        )
        self.assertEqual([f.line for f in res], [1, 2, 3, 4, 5, 6, 7])
        self.assertTrue(all(f.code == "step-import-leak" for f in res))

    def test_step_file_allows_bdd_stdlib_and_dsl_imports(self) -> None:
        src = "\n".join([
            "from __future__ import annotations",
            "from pathlib import Path",
            "from typing import Any",
            "import pytest",
            "from pytest_bdd import given",
            "from tests.dsl import app_dsl",
            "from tests.steps import shared",
            "from ..dsl import helpers",
        ]) + "\n"
        res = integrity_guard.check_test_integrity(
            "tests/steps/test_flow.py", src, None, models.StaticGuardPolicy()
        )
        self.assertEqual(res, ())

    def test_step_file_import_check_only_flags_added_lines(self) -> None:
        src = "import janitor\nimport sqlite3\n"
        diff = "@@ -1,1 +1,2 @@\n import janitor\n+import sqlite3\n"
        res = integrity_guard.check_test_integrity(
            "tests/steps/test_flow.py", src, diff, models.StaticGuardPolicy()
        )
        self.assertEqual([(f.code, f.line) for f in res], [("step-import-leak", 2)])


if __name__ == "__main__":
    unittest.main()
