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


class HexagonalPresetTests(unittest.TestCase):
    def test_python_hexagonal_profile_auto_derives_default_import_boundaries(self) -> None:
        policy = models.load_policy({"snapshot_profile": "python-hexagonal"})
        names = [rule.name for rule in policy.import_boundaries]
        self.assertEqual(
            names,
            ["domain-no-adapters-or-ui", "ui-no-adapters", "specs-no-adapters-or-ui"],
        )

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


if __name__ == "__main__":
    unittest.main()
