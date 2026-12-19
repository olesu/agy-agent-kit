"""Unit and git integration tests for implement-spec check_layer_diff.py."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]
LIB_DIR = REPO_ROOT / "lib"
SCRIPTS_DIR = (
    REPO_ROOT
    / "plugins"
    / "atdd-kit"
    / "skills"
    / "implement-spec"
    / "scripts"
)
sys.path.insert(0, str(LIB_DIR))
sys.path.insert(0, str(SCRIPTS_DIR))

from agent_kit_common import resolve_git_binary  # noqa: E402
import check_layer_diff  # noqa: E402


class CheckLayerDiffTests(unittest.TestCase):
    def test_mode_specs_derive_valid_modes_defaults_and_aliases(self) -> None:
        self.assertEqual(
            check_layer_diff.VALID_MODES,
            tuple(spec.name for spec in check_layer_diff.MODE_SPECS),
        )
        self.assertEqual(
            check_layer_diff.DEFAULT_MODES,
            {
                spec.name: spec.default_layers
                for spec in check_layer_diff.MODE_SPECS
            },
        )
        for spec in check_layer_diff.MODE_SPECS:
            for raw in (spec.name, *spec.aliases):
                self.assertEqual(check_layer_diff.MODE_ALIASES[raw], spec.name)
                self.assertEqual(check_layer_diff.MODE_ALIASES[f"[{raw}]"], spec.name)

    def test_normalize_mode_accepts_aliases_and_rejects_unknown(self) -> None:
        self.assertEqual(check_layer_diff.normalize_mode("Vertical"), "vertical")
        self.assertEqual(check_layer_diff.normalize_mode("[vertical]"), "vertical")
        self.assertEqual(check_layer_diff.normalize_mode("[adapter]"), "adapter")
        self.assertEqual(
            check_layer_diff.normalize_mode("Adapter Integration"), "adapter"
        )
        self.assertEqual(
            check_layer_diff.normalize_mode("[Adapter Integration]"), "adapter"
        )
        self.assertEqual(check_layer_diff.normalize_mode("adapter-integration"), "adapter")
        self.assertEqual(check_layer_diff.normalize_mode("[Tidy]"), "tidy")
        self.assertEqual(check_layer_diff.normalize_mode("[E2E]"), "e2e")
        with self.assertRaises(ValueError):
            check_layer_diff.normalize_mode("hotfix")

    def test_match_glob_handles_single_star_double_star_and_prefixes(self) -> None:
        self.assertTrue(check_layer_diff.match_glob("./Sources/App.swift", "Sources/*"))
        self.assertFalse(
            check_layer_diff.match_glob("Sources/Adapters/Client.swift", "Sources/*")
        )
        self.assertTrue(
            check_layer_diff.match_glob("Sources/Domain/A/B.swift", "Sources/Domain/**")
        )
        self.assertTrue(
            check_layer_diff.match_glob("Tests/Specs/LoginSpecs.swift", "Tests/Specs")
        )
        self.assertFalse(
            check_layer_diff.match_glob("Tests/SpecsExtra/LoginSpecs.swift", "Tests/Specs")
        )
        self.assertTrue(
            check_layer_diff.match_glob("Tests/Specs/Sub/LoginSpecs.swift", "**/LoginSpecs.swift")
        )
        self.assertTrue(
            check_layer_diff.match_glob("Sources/A.swift", "Sources/?.swift")
        )
        self.assertFalse(
            check_layer_diff.match_glob("Sources/AB.swift", "Sources/?.swift")
        )
        self.assertTrue(
            check_layer_diff.match_glob(".swiftlint.yml", ".swiftlint.yml")
        )
        self.assertFalse(
            check_layer_diff.match_glob("Sub/.swiftlint.yml", ".swiftlint.yml")
        )

    def test_resolve_gate_config_defaults_and_custom_paths(self) -> None:
        cfg = check_layer_diff.resolve_gate_config(
            {
                "specs_dir": "Packages/Core/Tests/Specs",
                "dsl_dir": "Packages/Core/Tests/Dsl",
                "driver_dir": "Packages/Core/Tests/Driver",
                "sources_dir": "Packages/Core/Sources",
            }
        )
        self.assertIn("Packages/Core/Tests/Specs/**", cfg.protected_paths)
        self.assertEqual(cfg.layers["domain"], ("Packages/Core/Sources/Domain/**",))
        self.assertEqual(
            cfg.layers["unit_tests"][0], "Packages/Core/Tests/UnitTests/**"
        )
        self.assertEqual(
            cfg.layers["adapter_tests"][0], "Packages/Core/Tests/AdapterTests/**"
        )
        self.assertEqual(
            cfg.layers["e2e"],
            (
                "Packages/Core/Tests/E2ETests/**",
                "Packages/Core/Tests/*E2ETests/**",
            ),
        )

        e2e_dir_cfg = check_layer_diff.resolve_gate_config({"e2e_dir": "./e2e/"})
        self.assertEqual(e2e_dir_cfg.layers["e2e"], ("e2e/**",))
        self.assertNotIn("e2e/**", e2e_dir_cfg.protected_paths)

    def test_resolve_gate_config_partial_override_and_validation_errors(self) -> None:
        cfg = check_layer_diff.resolve_gate_config(
            {
                "layer_diff_gate": {
                    "layers": {
                        "domain": ["src/domain/**"],
                        "adapters": ["src/adapters/**"],
                    },
                    "protected_paths": ["specs/**"],
                }
            }
        )
        self.assertEqual(cfg.modes["vertical"], ("domain",))
        self.assertEqual(cfg.modes["adapter"], ("adapters",))
        self.assertEqual(cfg.protected_paths, ("specs/**",))

        partial_mode_cfg = check_layer_diff.resolve_gate_config(
            {
                "layer_diff_gate": {
                    "modes": {
                        "vertical": ["domain", "dsl"],
                    }
                }
            }
        )
        self.assertEqual(partial_mode_cfg.modes["vertical"], ("domain", "dsl"))
        self.assertEqual(
            partial_mode_cfg.modes["adapter"], check_layer_diff.DEFAULT_MODES["adapter"]
        )
        self.assertEqual(
            partial_mode_cfg.modes["tidy"], check_layer_diff.DEFAULT_MODES["tidy"]
        )

        with self.assertRaises(ValueError):
            check_layer_diff.resolve_gate_config({"layer_diff_gate": []})
        with self.assertRaises(ValueError):
            check_layer_diff.resolve_gate_config(
                {"layer_diff_gate": {"modes": {"vertical": ["nonexistent"]}}}
            )
        with self.assertRaises(ValueError):
            check_layer_diff.resolve_gate_config(
                {"layer_diff_gate": {"protected_paths": "Tests/Specs/**"}}
            )

    def test_resolve_gate_config_extra_layers_extends_and_validates(self) -> None:
        # 1. Extend existing default layer without dropping defaults
        ext_cfg = check_layer_diff.resolve_gate_config(
            {
                "layer_diff_gate": {
                    "extra_layers": {
                        "ui": ["Sources/UI/**", "App/Views/**"],
                    }
                }
            }
        )
        for default_layer in ("domain", "adapters", "unit_tests"):
            self.assertIn(default_layer, ext_cfg.layers)
        self.assertEqual(ext_cfg.layers["ui"], ("Sources/UI/**", "App/Views/**"))
        self.assertTrue(
            check_layer_diff.evaluate_layer_diff(
                ["App/Views/HomeView.swift"],
                mode="vertical",
                gate_config=ext_cfg,
            ).passed
        )

        # 2. Add a brand-new layer and reference it in modes
        new_cfg = check_layer_diff.resolve_gate_config(
            {
                "layer_diff_gate": {
                    "extra_layers": {"harness": ["E2EHarness/**"]},
                    "modes": {"adapter": ["adapters", "harness"]},
                }
            }
        )
        self.assertEqual(new_cfg.layers["harness"], ("E2EHarness/**",))
        self.assertIn("domain", new_cfg.layers)
        self.assertTrue(
            check_layer_diff.evaluate_layer_diff(
                ["E2EHarness/FakeServer.swift"],
                mode="adapter",
                gate_config=new_cfg,
            ).passed
        )
        harness_in_vertical = check_layer_diff.evaluate_layer_diff(
            ["E2EHarness/FakeServer.swift"],
            mode="vertical",
            gate_config=new_cfg,
        )
        self.assertFalse(harness_in_vertical.passed)
        self.assertTrue(
            any("OUT-OF-MODE:" in v for v in harness_in_vertical.violations)
        )

        # 3. Combine layers replacement + extra_layers
        combo_cfg = check_layer_diff.resolve_gate_config(
            {
                "layer_diff_gate": {
                    "layers": {"domain": ["src/domain/**"]},
                    "extra_layers": {"ui": ["src/ui/**"]},
                }
            }
        )
        self.assertEqual(set(combo_cfg.layers), {"domain", "ui"})
        self.assertEqual(combo_cfg.modes["vertical"], ("domain", "ui"))

        # 4. Validation errors
        with self.assertRaises(ValueError):
            check_layer_diff.resolve_gate_config(
                {"layer_diff_gate": {"extra_layers": []}}
            )
        with self.assertRaises(ValueError):
            check_layer_diff.resolve_gate_config(
                {"layer_diff_gate": {"extra_layers": {" ": ["foo/**"]}}}
            )
        with self.assertRaises(ValueError):
            check_layer_diff.resolve_gate_config(
                {"layer_diff_gate": {"extra_layers": {"ui": "App/Views/**"}}}
            )

    def test_evaluate_layer_diff_modes_protected_specificity_and_ties(self) -> None:
        cfg = check_layer_diff.resolve_gate_config({})

        # Vertical allows DSL, Driver, Domain, UI, Composition, UnitTests
        v_pass = check_layer_diff.evaluate_layer_diff(
            [
                "Tests/Dsl/AuthDSL.swift",
                "Tests/Driver/AppDriver.swift",
                "Sources/Domain/AuthService.swift",
                "Sources/UI/LoginView.swift",
                "Sources/App.swift",
                "Tests/UnitTests/AuthServiceTests.swift",
            ],
            mode="vertical",
            gate_config=cfg,
        )
        self.assertTrue(v_pass.passed)

        # Vertical blocks Adapters and Protected Specs
        v_fail = check_layer_diff.evaluate_layer_diff(
            [
                "Sources/Adapters/KeychainStore.swift",
                "Tests/Specs/AuthSpecs.swift",
                "scripts/verify.sh",
                "README.md",
            ],
            mode="vertical",
            gate_config=cfg,
        )
        self.assertFalse(v_fail.passed)
        self.assertEqual(len(v_fail.violations), 4)
        self.assertTrue(any("OUT-OF-MODE:" in v for v in v_fail.violations))
        self.assertTrue(any("PROTECTED:" in v for v in v_fail.violations))
        self.assertTrue(any("UNMAPPED:" in v for v in v_fail.violations))

        # Adapter allows Adapters, Composition, AdapterTests, UnitTests; blocks Domain/UI
        a_pass = check_layer_diff.evaluate_layer_diff(
            [
                "Sources/Adapters/OAuthClient.swift",
                "Tests/AdapterTests/OAuthClientTests.swift",
                "Tests/UnitTests/TokenMapperTests.swift",
            ],
            mode="adapter",
            gate_config=cfg,
        )
        self.assertTrue(a_pass.passed)

        a_fail = check_layer_diff.evaluate_layer_diff(
            ["Sources/Domain/AuthService.swift"],
            mode="adapter",
            gate_config=cfg,
        )
        self.assertFalse(a_fail.passed)

        # Tidy allows all implementation/test layers except protected paths
        t_pass = check_layer_diff.evaluate_layer_diff(
            [
                "Sources/Domain/AuthService.swift",
                "Sources/Adapters/OAuthClient.swift",
                "Tests/Dsl/AuthDSL.swift",
            ],
            mode="tidy",
            gate_config=cfg,
        )
        self.assertTrue(t_pass.passed)

        # E2E allows E2E harness/journeys, UI hooks, and composition-root wiring
        e2e_pass = check_layer_diff.evaluate_layer_diff(
            [
                "Tests/E2ETests/LoginJourneyTests.swift",
                "Tests/AppE2ETests/FakeAuthServer.swift",
                "Sources/UI/LoginView.swift",
                "Sources/App.swift",
            ],
            mode="e2e",
            gate_config=cfg,
        )
        self.assertTrue(e2e_pass.passed, msg=e2e_pass.violations)
        self.assertEqual(
            {d.layer for d in e2e_pass.decisions}, {"e2e", "ui", "composition"}
        )

        # E2E blocks domain, adapters, and in-process UI tests (unit_tests layer)
        e2e_fail = check_layer_diff.evaluate_layer_diff(
            [
                "Sources/Domain/AuthService.swift",
                "Sources/Adapters/OAuthClient.swift",
                "Tests/UITests/LoginViewModelTests.swift",
            ],
            mode="e2e",
            gate_config=cfg,
        )
        self.assertFalse(e2e_fail.passed)
        self.assertEqual(len(e2e_fail.violations), 3)
        self.assertTrue(all("OUT-OF-MODE:" in v for v in e2e_fail.violations))

        # Vertical and Adapter block E2E files; Tidy allows them
        for blocked_mode in ("vertical", "adapter"):
            blocked = check_layer_diff.evaluate_layer_diff(
                ["Tests/E2ETests/LoginJourneyTests.swift"],
                mode=blocked_mode,
                gate_config=cfg,
            )
            self.assertFalse(blocked.passed, msg=blocked_mode)
        self.assertTrue(
            check_layer_diff.evaluate_layer_diff(
                ["Tests/E2ETests/FakeAuthServer.swift"],
                mode="tidy",
                gate_config=cfg,
            ).passed
        )

        # allow_protected overrides specific approved protected paths
        approved = check_layer_diff.evaluate_layer_diff(
            ["Tests/Specs/AuthSpecs.swift", ".swiftlint.yml"],
            mode="vertical",
            gate_config=cfg,
            allow_protected=["Tests/Specs/AuthSpecs.swift"],
        )
        self.assertFalse(approved.passed)
        self.assertEqual(approved.approved_protected, ("Tests/Specs/AuthSpecs.swift",))
        self.assertEqual(len(approved.violations), 1)
        self.assertIn(".swiftlint.yml", approved.violations[0])

        # Overlapping specificity: specific layer wins over broad catch-all
        overlap_cfg = check_layer_diff.resolve_gate_config(
            {
                "layer_diff_gate": {
                    "layers": {
                        "domain": ["Sources/**"],
                        "adapters": ["Sources/Adapters/**"],
                    },
                    "modes": {"vertical": ["domain"]},
                    "protected_paths": [],
                }
            }
        )
        overlap_res = check_layer_diff.evaluate_layer_diff(
            ["Sources/Adapters/HttpClient.swift"],
            mode="vertical",
            gate_config=overlap_cfg,
        )
        self.assertFalse(overlap_res.passed)
        self.assertIn("OUT-OF-MODE:", overlap_res.violations[0])

        # Equal-specificity tie fails closed if any tied layer is disallowed
        tie_cfg = check_layer_diff.resolve_gate_config(
            {
                "layer_diff_gate": {
                    "layers": {
                        "domain": ["Sources/Shared/**"],
                        "adapters": ["Sources/Shared/**"],
                    },
                    "modes": {"vertical": ["domain"]},
                    "protected_paths": [],
                }
            }
        )
        tie_res = check_layer_diff.evaluate_layer_diff(
            ["Sources/Shared/Helper.swift"],
            mode="vertical",
            gate_config=tie_cfg,
        )
        self.assertFalse(tie_res.passed)

        # Empty diff passes
        empty_res = check_layer_diff.evaluate_layer_diff(
            [], mode="vertical", gate_config=cfg
        )
        self.assertTrue(empty_res.passed)

    def test_collect_changed_files_and_real_git_no_renames(self) -> None:
        calls: list[list[str]] = []

        def fake_git(args: list[str], cwd: Path) -> tuple[int, str, str]:
            calls.append(args)
            if args == ["-c", "core.quotepath=false", "diff", "--no-renames", "--name-only"]:
                return (0, "Sources/Domain/A.swift\n", "")
            if args == ["-c", "core.quotepath=false", "diff", "--cached", "--no-renames", "--name-only"]:
                return (0, "Tests/Dsl/Dsl.swift\n", "")
            if args == ["-c", "core.quotepath=false", "ls-files", "--others", "--exclude-standard"]:
                return (0, "Tests/UnitTests/ATests.swift\n", "")
            return (1, "", "git boom")

        files, errors = check_layer_diff.collect_changed_files(
            Path("/tmp/repo"), git_runner=fake_git
        )
        self.assertEqual(errors, [])
        self.assertEqual(
            files,
            [
                "Sources/Domain/A.swift",
                "Tests/Dsl/Dsl.swift",
                "Tests/UnitTests/ATests.swift",
            ],
        )
        self.assertEqual(len(calls), 3)

        # Base + staged_only uses single diff --cached --no-renames --name-only <base> --
        staged_files, staged_errors = check_layer_diff.collect_changed_files(
            Path("/tmp/repo"),
            base="HEAD~1",
            staged_only=True,
            git_runner=lambda args, _cwd: (
                (0, "Sources/Domain/B.swift\n", "")
                if args
                == [
                    "-c",
                    "core.quotepath=false",
                    "diff",
                    "--cached",
                    "--no-renames",
                    "--name-only",
                    "HEAD~1",
                    "--",
                ]
                else (1, "", "unexpected")
            ),
        )
        self.assertEqual(staged_errors, [])
        self.assertEqual(staged_files, ["Sources/Domain/B.swift"])

        with self.assertRaises(ValueError):
            check_layer_diff.collect_changed_files(
                Path("/tmp/repo"), base="--output=/tmp/pwn"
            )

        # Real temp git repo: renaming a protected spec surfaces old protected path,
        # and non-ASCII filenames pass unescaped via core.quotepath=false
        git_bin = resolve_git_binary()
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "Tests" / "Specs").mkdir(parents=True)
            (repo / "Sources" / "Domain").mkdir(parents=True)
            spec_file = repo / "Tests" / "Specs" / "AuthSpecs.swift"
            spec_file.write_text("@Suite(\"Auth\")\nstruct AuthSpecs {}\n", encoding="utf-8")

            def git_exec(*args: str) -> None:
                proc = subprocess.run(
                    [git_bin, *args],
                    cwd=repo,
                    text=True,
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(proc.returncode, 0, msg=proc.stderr)

            git_exec("init")
            git_exec("config", "user.name", "Test User")
            git_exec("config", "user.email", "test@example.com")
            git_exec("config", "commit.gpgsign", "false")
            git_exec("add", "Tests/Specs/AuthSpecs.swift")
            git_exec("commit", "-m", "initial")

            non_ascii_file = repo / "Sources" / "Domain" / "Børs.swift"
            non_ascii_file.write_text("public struct Børs {}\n", encoding="utf-8")
            ascii_report, ascii_passed, ascii_errors = check_layer_diff.run_layer_diff_gate(
                repo, mode="vertical"
            )
            self.assertEqual(ascii_errors, [])
            self.assertTrue(ascii_passed, msg=ascii_report)
            self.assertIn("Sources/Domain/Børs.swift", ascii_report)
            non_ascii_file.unlink()

            git_exec("mv", "Tests/Specs/AuthSpecs.swift", "Sources/Domain/Moved.swift")
            report, passed, gate_errors = check_layer_diff.run_layer_diff_gate(
                repo, mode="vertical"
            )
            self.assertEqual(gate_errors, [])
            self.assertFalse(passed)
            self.assertIn("Tests/Specs/AuthSpecs.swift", report)
            self.assertIn("PROTECTED:", report)

    def test_cli_main_env_fallback_and_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / ".agents").mkdir()
            (repo / ".agents" / "project.json").write_text(
                json.dumps({"specs_dir": "Tests/Specs"}), encoding="utf-8"
            )

            out = io.StringIO()
            err = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = check_layer_diff.main(
                    ["--repo", str(repo), "--files", "Sources/Domain/Core.swift"],
                    env={"ATDD_MODE": "vertical"},
                )
            self.assertEqual(code, 0, msg=err.getvalue())
            self.assertIn("Status: PASS", out.getvalue())

            out2 = io.StringIO()
            err2 = io.StringIO()
            with contextlib.redirect_stdout(out2), contextlib.redirect_stderr(err2):
                code2 = check_layer_diff.main(
                    [
                        "--repo",
                        str(repo),
                        "--mode",
                        "vertical",
                        "--files",
                        "Tests/Specs/S.swift",
                    ]
                )
            self.assertEqual(code2, 1)
            self.assertIn("Status: FAIL", out2.getvalue())

            out3 = io.StringIO()
            err3 = io.StringIO()
            with contextlib.redirect_stdout(out3), contextlib.redirect_stderr(err3):
                code3 = check_layer_diff.main(
                    [
                        "--repo",
                        str(repo),
                        "--mode",
                        "vertical",
                        "--allow-protected",
                        "Tests/Specs/S.swift",
                        "--files",
                        "Tests/Specs/S.swift",
                    ]
                )
            self.assertEqual(code3, 0, msg=err3.getvalue())
            self.assertIn("[APPROVED] `Tests/Specs/S.swift`", out3.getvalue())

            err4 = io.StringIO()
            with contextlib.redirect_stderr(err4):
                code4 = check_layer_diff.main(["--repo", str(repo)], env={})
            self.assertEqual(code4, 1)
            self.assertIn("Missing required --mode", err4.getvalue())
            self.assertIn(
                " | ".join(check_layer_diff.VALID_MODES), err4.getvalue()
            )


if __name__ == "__main__":
    unittest.main()
