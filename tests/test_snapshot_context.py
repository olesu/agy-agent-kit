"""Unit tests for three-amigos snapshot_context.py."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

import snapshot_context
import snapshot_swift_source


class SnapshotContextTests(unittest.TestCase):
    def test_extract_specs_reads_suite_and_test_pairs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            specs_dir = root / "Tests" / "Specs"
            specs_dir.mkdir(parents=True)
            (specs_dir / "SampleSpecs.swift").write_text(
                'import Testing\n\n@Suite("Story 1.1: Sample")\nstruct SampleSpecs {\n'
                + '    @Test("Customer views credit")\n'
                + "    func viewsCredit() async {}\n}\n",
                encoding="utf-8",
            )
            lines = snapshot_context.extract_specs(root)

        joined = "\n".join(lines)
        self.assertIn("Tests/Specs/SampleSpecs.swift", joined)
        self.assertIn('@Suite("Story 1.1: Sample")', joined)
        self.assertIn('`viewsCredit()`: "Customer views credit"', joined)

    def test_extract_dsl_handles_multiline_and_strips_source_location(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dsl_dir = root / "Tests" / "Dsl"
            dsl_dir.mkdir(parents=True)
            (dsl_dir / "CustomerDSL.swift").write_text(
                "public struct CustomerDSL: Sendable {\n"
                + "    public func opensDashboard() -> ScenarioStep {\n"
                + "        ScenarioStep {}\n"
                + "    }\n\n"
                + "    public func assertDisplayedCredit(\n"
                + "        _ expected: String,\n"
                + "        sourceLocation: SourceLocation = #_sourceLocation\n"
                + "    ) -> ScenarioStep {\n"
                + "        ScenarioStep {}\n"
                + "    }\n"
                + "}\n",
                encoding="utf-8",
            )
            lines = snapshot_context.extract_dsl_surface(root)

        joined = "\n".join(lines)
        self.assertIn("`func opensDashboard() -> ScenarioStep`", joined)
        self.assertIn(
            "`func assertDisplayedCredit(_ expected: String) -> ScenarioStep`", joined
        )
        self.assertNotIn("sourceLocation", joined)

    def test_extract_driver_protocols_lists_methods(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            driver_dir = root / "Tests" / "Driver"
            driver_dir.mkdir(parents=True)
            (driver_dir / "DriverProtocols.swift").write_text(
                "@MainActor\npublic protocol BankDriver: AnyObject {\n"
                + "    func setupStandardAccounts()\n"
                + "}\n",
                encoding="utf-8",
            )
            lines = snapshot_context.extract_driver_protocols(root)

        joined = "\n".join(lines)
        self.assertIn("`protocol BankDriver`", joined)
        self.assertIn("`func setupStandardAccounts()`", joined)

    def test_extract_driver_protocols_scans_multiple_and_nested_swift_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            driver_dir = root / "Tests" / "Driver"
            nested_dir = driver_dir / "Auth"
            hidden_dir = driver_dir / ".hidden"
            nested_dir.mkdir(parents=True)
            hidden_dir.mkdir(parents=True)
            (driver_dir / "AppDriver.swift").write_text(
                "public protocol AppDriver {\n"
                + "    func launch()\n"
                + "}\n",
                encoding="utf-8",
            )
            (nested_dir / "AuthDriver.swift").write_text(
                "protocol AuthDriver: Sendable {\n"
                + "    func signIn(\n"
                + "        user: String\n"
                + "    ) async\n"
                + "}\n",
                encoding="utf-8",
            )
            (hidden_dir / "HiddenDriver.swift").write_text(
                "public protocol HiddenDriver {\n"
                + "    func ignoreMe()\n"
                + "}\n",
                encoding="utf-8",
            )
            lines = snapshot_context.extract_driver_protocols(root)

        joined = "\n".join(lines)
        self.assertLess(
            joined.index("Tests/Driver/AppDriver.swift"),
            joined.index("Tests/Driver/Auth/AuthDriver.swift"),
        )
        self.assertIn("`protocol AppDriver`", joined)
        self.assertIn("`protocol AuthDriver`", joined)
        self.assertIn("`func signIn(user: String) async`", joined)
        self.assertNotIn("HiddenDriver", joined)

    def test_extract_driver_protocols_skips_files_without_protocols(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            driver_dir = root / "Tests" / "Driver"
            driver_dir.mkdir(parents=True)
            (driver_dir / "ConcreteDriver.swift").write_text(
                "public final class ConcreteDriver {\n"
                + "    public func run() {}\n"
                + "}\n",
                encoding="utf-8",
            )
            (driver_dir / "RealProtocol.swift").write_text(
                "public protocol RealProtocol {\n"
                + "    func start()\n"
                + "}\n",
                encoding="utf-8",
            )
            lines = snapshot_context.extract_driver_protocols(root)

        joined = "\n".join(lines)
        self.assertIn("RealProtocol.swift", joined)
        self.assertNotIn("ConcreteDriver.swift", joined)

    def test_extract_driver_protocols_ignores_private_and_commented_protocols(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            driver_dir = root / "Tests" / "Driver"
            driver_dir.mkdir(parents=True)
            (driver_dir / "MixedDriver.swift").write_text(
                "// public protocol CommentedOut { func skip() }\n"
                + "private protocol PrivateDriver {\n"
                + "    func secret()\n"
                + "}\n"
                + "fileprivate protocol FilePrivateDriver {\n"
                + "    func local()\n"
                + "}\n"
                + 'let sample = "public protocol InString { func nope() }"\n'
                + "/* public protocol InBlock {\n"
                + "    func hidden()\n"
                + "} */\n"
                + "public protocol VisibleDriver {\n"
                + "    func open()\n"
                + "}\n",
                encoding="utf-8",
            )
            lines = snapshot_context.extract_driver_protocols(root)

        joined = "\n".join(lines)
        self.assertNotIn("CommentedOut", joined)
        self.assertNotIn("PrivateDriver", joined)
        self.assertNotIn("FilePrivateDriver", joined)
        self.assertNotIn("InString", joined)
        self.assertNotIn("InBlock", joined)
        self.assertIn("`protocol VisibleDriver`", joined)
        self.assertIn("`func open()`", joined)

    def test_extract_driver_protocols_reports_missing_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lines = snapshot_context.extract_driver_protocols(Path(tmp))

        self.assertEqual(lines, ["(Tests/Driver directory not found)"])

    def test_extract_driver_protocols_reports_when_no_protocols_found(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            driver_dir = root / "Tests" / "Driver"
            driver_dir.mkdir(parents=True)
            (driver_dir / "Helper.swift").write_text("struct Helper {}\n", encoding="utf-8")
            lines = snapshot_context.extract_driver_protocols(root)

        self.assertEqual(lines, ["(no driver protocols found)"])

    def test_extract_sources_map_ignores_switch_cases_and_private_dtos(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            domain_dir = root / "Sources" / "Domain"
            adapters_dir = root / "Sources" / "Adapters"
            ui_dir = root / "Sources" / "UI"
            for d in (domain_dir, adapters_dir, ui_dir):
                d.mkdir(parents=True)

            (domain_dir / "MyService.swift").write_text(
                "nonisolated public enum MyError: Error {\n"
                + "    case unavailable\n"
                + "    public var description: String {\n"
                + "        switch self {\n"
                + "        case .unavailable:\n"
                + '            return "bad {not a brace}"\n'
                + "        }\n"
                + "    }\n"
                + "}\n\n"
                + "public struct MyService: Sendable {\n"
                + "    nonisolated public func run() async throws {}\n"
                + "}\n",
                encoding="utf-8",
            )
            (adapters_dir / "MyAdapter.swift").write_text(
                "private struct SecretDTO: Decodable {\n"
                + "    let raw: String\n"
                + "}\n",
                encoding="utf-8",
            )
            lines = snapshot_context.extract_sources_map(root)

        joined = "\n".join(lines)
        self.assertIn("`enum MyError`", joined)
        self.assertIn("`case unavailable`", joined)
        self.assertNotIn("case .unavailable", joined)
        self.assertIn("`struct MyService`", joined)
        self.assertIn("`func run() async throws`", joined)
        self.assertNotIn("SecretDTO", joined)

    def test_generic_profile_and_project_json_custom_paths_and_docs_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            drive = root / "My Drive" / "ATDD"
            (repo / ".agents").mkdir(parents=True)
            (repo / "spec" / "acceptance").mkdir(parents=True)
            (repo / "spec" / "acceptance" / "login.test.ts").write_text("// test\n", encoding="utf-8")
            (repo / "src" / "domain").mkdir(parents=True)
            (repo / "src" / "domain" / "account.ts").write_text("export {}\n", encoding="utf-8")
            drive.mkdir(parents=True)
            (drive / "three-amigos-login.md").write_text("# Login Workshop\n", encoding="utf-8")

            (repo / ".agents" / "project.json").write_text(
                json.dumps(
                    {
                        "docs_dir": str(drive),
                        "snapshot_profile": "generic",
                        "specs_dir": "spec/acceptance",
                        "sources_dir": "src",
                    }
                ),
                encoding="utf-8",
            )

            snapshot, errors = snapshot_context.build_snapshot(repo)
            self.assertEqual(errors, [])
            self.assertIn("spec/acceptance/login.test.ts", snapshot)
            self.assertIn("src/domain/account.ts", snapshot)
            self.assertIn("three-amigos-login.md", snapshot)
            self.assertIn("Login Workshop", snapshot)

    def test_main_no_drive_succeeds_without_drive_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Sources").mkdir()
            (root / "Tests" / "Specs").mkdir(parents=True)
            (root / "Tests" / "Dsl").mkdir(parents=True)
            (root / "Tests" / "Driver").mkdir(parents=True)
            stdout = io.StringIO()
            stderr = io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = snapshot_context.main(
                    ["--repo", str(root), "--profile", "swift-hexagonal", "--no-drive"],
                    drive_glob="/nonexistent/ATDD",
                )

        self.assertEqual(code, 0)
        self.assertEqual(stderr.getvalue(), "")
        self.assertIn("# Three Amigos Context Snapshot", stdout.getvalue())
        self.assertNotIn("Existing Drive Workshops", stdout.getvalue())

    def test_recursive_rglob_scans_nested_layers_without_duplicating_composition_root(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Tests" / "Specs" / "Sub").mkdir(parents=True)
            (root / "Tests" / "Dsl" / "Sub").mkdir(parents=True)
            (root / "Tests" / "Driver").mkdir(parents=True)
            (root / "Sources" / "Domain" / "Sub").mkdir(parents=True)
            (root / "Sources" / "Domain" / ".hidden").mkdir(parents=True)
            (root / "Sources" / "Adapters" / "Sub").mkdir(parents=True)
            (root / "Sources" / "UI" / "Sub").mkdir(parents=True)

            (root / "Tests" / "Specs" / "Sub" / "NestedSpecs.swift").write_text(
                '@Suite("Nested")\nstruct NestedSpecs {\n'
                + '    @Test("Nested works")\n    func nestedWorks() {}\n}\n',
                encoding="utf-8",
            )
            (root / "Tests" / "Dsl" / "Sub" / "NestedDSL.swift").write_text(
                "public struct NestedDSL {\n"
                + "    public func doNested() {}\n}\n",
                encoding="utf-8",
            )
            (root / "Sources" / "Domain" / "Sub" / "DomainItem.swift").write_text(
                "public struct DomainItem {}\n", encoding="utf-8"
            )
            (root / "Sources" / "Domain" / ".hidden" / "Ignored.swift").write_text(
                "public struct Ignored {}\n", encoding="utf-8"
            )
            (root / "Sources" / "Adapters" / "Sub" / "AdapterItem.swift").write_text(
                "public struct AdapterItem {}\n", encoding="utf-8"
            )
            (root / "Sources" / "UI" / "Sub" / "NestedView.swift").write_text(
                "public struct NestedView {}\n", encoding="utf-8"
            )
            (root / "Sources" / "AppComposition.swift").write_text(
                "public struct AppComposition {}\n", encoding="utf-8"
            )

            snapshot, errors = snapshot_context.build_snapshot(
                root, profile="swift-hexagonal", include_drive=False
            )

        self.assertEqual(errors, [])
        self.assertIn("Tests/Specs/Sub/NestedSpecs.swift", snapshot)
        self.assertIn("Tests/Dsl/Sub/NestedDSL.swift", snapshot)
        self.assertIn("Sources/Domain/Sub/DomainItem.swift", snapshot)
        self.assertIn("Sources/Adapters/Sub/AdapterItem.swift", snapshot)
        self.assertIn("Sources/UI/Sub/NestedView.swift", snapshot)
        self.assertNotIn("Ignored.swift", snapshot)

        comp_section = snapshot.split("### Composition Root (`Sources/`)", 1)[1]
        self.assertIn("Sources/AppComposition.swift", comp_section)
        self.assertNotIn("DomainItem.swift", comp_section)
        self.assertNotIn("AdapterItem.swift", comp_section)
        self.assertNotIn("NestedView.swift", comp_section)

    def test_get_profile_extractor_returns_registered_profiles(self) -> None:
        self.assertEqual(
            snapshot_context.VALID_PROFILES,
            ("generic", "swift-hexagonal", "python-hexagonal"),
        )
        self.assertEqual(snapshot_context.get_profile_extractor("generic").name, "generic")
        self.assertEqual(
            snapshot_context.get_profile_extractor("swift-hexagonal").name,
            "swift-hexagonal",
        )
        self.assertEqual(
            snapshot_context.get_profile_extractor("python-hexagonal").name,
            "python-hexagonal",
        )

    def test_get_profile_extractor_rejects_unknown_profile(self) -> None:
        with self.assertRaises(ValueError):
            snapshot_context.get_profile_extractor("unknown-profile")

    def test_swift_lexer_strips_block_comments_and_interpolated_braces(self) -> None:
        state = snapshot_swift_source.SwiftLexerState()
        line_one = snapshot_swift_source.strip_comments_and_strings("let a = 1 /* open", state)
        line_two = snapshot_swift_source.strip_comments_and_strings("} close */ let b = 2", state)
        line_three = snapshot_swift_source.strip_comments_and_strings(
            r'let s = "hi \"\(fn())\" {not brace}" // tail {', state
        )

        self.assertNotIn("open", line_one)
        self.assertNotIn("}", line_two)
        self.assertIn("let b = 2", line_two)
        self.assertIn("fn()", line_three)
        self.assertNotIn("{", line_three)


if __name__ == "__main__":
    unittest.main()
