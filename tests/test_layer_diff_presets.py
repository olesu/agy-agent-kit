"""Focused unit tests for Layer-Diff Gate profiles, optional layers, and protected paths."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

import check_layer_diff


def _python_config(**overrides: object) -> check_layer_diff.GateConfig:
    repo_cfg: dict[str, object] = {"snapshot_profile": "python-hexagonal"}
    repo_cfg.update(overrides)
    return check_layer_diff.resolve_gate_config(repo_cfg)


def _evaluate(
    paths: list[str],
    *,
    mode: str,
    cfg: check_layer_diff.GateConfig,
    allow_protected: list[str] | None = None,
) -> check_layer_diff.LayerDiffResult:
    return check_layer_diff.evaluate_layer_diff(
        paths, mode=mode, gate_config=cfg, allow_protected=allow_protected
    )


class PythonHexagonalPresetTests(unittest.TestCase):
    def test_snapshot_profile_selects_python_hexagonal_defaults(self) -> None:
        cfg = _python_config()
        self.assertEqual(cfg.layers["specs"], ("tests/specs/**",))
        self.assertEqual(cfg.layers["dsl"], ("tests/dsl/**",))
        self.assertEqual(cfg.layers["driver"], ("tests/driver/**", "tests/conftest.py"))
        self.assertEqual(cfg.layers["steps"], ("tests/steps/**",))
        self.assertEqual(cfg.layers["test_doubles"], ("tests/doubles/**",))
        self.assertEqual(
            cfg.layers["unit_tests"],
            ("tests/unit/**", "tests/test_*.py", "tests/__init__.py"),
        )
        self.assertEqual(
            cfg.layers["adapter_tests"],
            ("tests/adapters/**", "tests/integration/**"),
        )
        self.assertEqual(cfg.layers["e2e"], ("tests/e2e/**",))
        self.assertIn("src/*/domain/**", cfg.layers["domain"])
        self.assertIn("src/domain/**", cfg.layers["domain"])

    def test_layer_diff_gate_profile_overrides_snapshot_profile(self) -> None:
        cfg = check_layer_diff.resolve_gate_config(
            {
                "snapshot_profile": "swift-hexagonal",
                "layer_diff_gate": {"profile": "python-hexagonal"},
            }
        )
        self.assertEqual(cfg.layers["specs"], ("tests/specs/**",))
        self.assertIn("steps", cfg.layers)

    def test_unknown_and_non_string_profiles_raise_value_error(self) -> None:
        with self.assertRaises(ValueError):
            check_layer_diff.resolve_gate_config({"snapshot_profile": "rust-hex"})
        with self.assertRaises(ValueError):
            check_layer_diff.resolve_gate_config({"snapshot_profile": 123})
        with self.assertRaises(ValueError):
            check_layer_diff.resolve_gate_config(
                {"layer_diff_gate": {"profile": "   "}}
            )

    def test_python_vertical_allows_core_layers_and_flat_domain_wins(self) -> None:
        res = _evaluate(
            [
                "tests/dsl/auth_dsl.py",
                "tests/driver/app_driver.py",
                "tests/steps/auth_steps.py",
                "tests/doubles/fake_store.py",
                "tests/unit/test_auth.py",
                "src/janitor/domain/policy.py",
                "src/janitor/ui/cli.py",
                "src/janitor/app.py",
                "src/domain/model.py",
            ],
            mode="vertical",
            cfg=_python_config(),
        )
        self.assertTrue(res.passed, msg=res.violations)
        by_path = {d.path: d.layer for d in res.decisions}
        self.assertEqual(by_path["src/domain/model.py"], "domain")
        self.assertEqual(by_path["src/janitor/app.py"], "composition")

    def test_python_vertical_blocks_adapters_e2e_and_specs(self) -> None:
        res = _evaluate(
            [
                "src/janitor/adapters/fs_repo.py",
                "tests/adapters/test_fs_repo.py",
                "tests/e2e/test_journey.py",
                "tests/specs/cleanup.feature",
                "tests/specs/test_cleanup.py",
            ],
            mode="vertical",
            cfg=_python_config(),
        )
        self.assertFalse(res.passed)
        self.assertEqual(len(res.violations), 5)
        self.assertTrue(any("OUT-OF-MODE:" in v for v in res.violations))
        self.assertTrue(any("PROTECTED:" in v for v in res.violations))

    def test_python_adapter_mode_allows_adapters_and_blocks_vertical_layers(self) -> None:
        cfg = _python_config()
        passed = _evaluate(
            [
                "src/janitor/adapters/fs_repo.py",
                "src/janitor/app.py",
                "tests/adapters/test_fs_repo.py",
                "tests/integration/test_cli_io.py",
                "tests/unit/test_mapper.py",
            ],
            mode="adapter",
            cfg=cfg,
        )
        self.assertTrue(passed.passed, msg=passed.violations)

        blocked = _evaluate(
            [
                "src/janitor/domain/policy.py",
                "tests/steps/auth_steps.py",
                "tests/doubles/fake_store.py",
            ],
            mode="adapter",
            cfg=cfg,
        )
        self.assertFalse(blocked.passed)
        self.assertEqual(len(blocked.violations), 3)

    def test_python_e2e_and_tidy_modes_enforce_layer_boundaries(self) -> None:
        cfg = _python_config()
        e2e_ok = _evaluate(
            ["tests/e2e/test_smoke.py", "src/janitor/ui/cli.py", "src/janitor/app.py"],
            mode="e2e",
            cfg=cfg,
        )
        self.assertTrue(e2e_ok.passed, msg=e2e_ok.violations)
        e2e_bad = _evaluate(
            ["src/janitor/domain/policy.py", "tests/doubles/fake_store.py"],
            mode="e2e",
            cfg=cfg,
        )
        self.assertFalse(e2e_bad.passed)

        tidy_ok = _evaluate(
            ["tests/steps/auth_steps.py", "tests/doubles/fake_store.py"],
            mode="tidy",
            cfg=cfg,
        )
        self.assertTrue(tidy_ok.passed, msg=tidy_ok.violations)
        tidy_bad = _evaluate(["tests/specs/auth.feature"], mode="tidy", cfg=cfg)
        self.assertFalse(tidy_bad.passed)

    def test_explicit_package_sources_dir_maps_only_known_layers(self) -> None:
        cfg = _python_config(sources_dir="src/janitor")
        ok = _evaluate(
            ["src/janitor/domain/rules.py", "src/janitor/app.py"],
            mode="vertical",
            cfg=cfg,
        )
        self.assertTrue(ok.passed, msg=ok.violations)

        unmapped = _evaluate(
            ["src/janitor/unknown/file.py"],
            mode="vertical",
            cfg=cfg,
        )
        self.assertFalse(unmapped.passed)
        self.assertIn("UNMAPPED:", unmapped.violations[0])

    def test_custom_specs_dir_derives_tests_root_and_honors_dir_overrides(self) -> None:
        cfg = _python_config(
            specs_dir="packages/app/tests/specs",
            steps_dir="custom/steps",
            doubles_dir="custom/doubles",
            e2e_dir="custom/e2e",
        )
        self.assertEqual(cfg.layers["dsl"], ("packages/app/tests/dsl/**",))
        self.assertEqual(
            cfg.layers["driver"],
            ("packages/app/tests/driver/**", "packages/app/tests/conftest.py"),
        )
        self.assertEqual(
            cfg.layers["unit_tests"],
            (
                "packages/app/tests/unit/**",
                "packages/app/tests/test_*.py",
                "packages/app/tests/__init__.py",
            ),
        )
        self.assertEqual(cfg.layers["steps"], ("custom/steps/**",))
        self.assertEqual(cfg.layers["test_doubles"], ("custom/doubles/**",))
        self.assertEqual(cfg.layers["e2e"], ("custom/e2e/**",))

    def test_python_conftest_is_mapped_to_driver_layer(self) -> None:
        cfg = _python_config()
        for allowed_mode in ("vertical", "tidy"):
            res = _evaluate(["tests/conftest.py"], mode=allowed_mode, cfg=cfg)
            self.assertTrue(res.passed, msg=res.violations)
            self.assertEqual(res.decisions[0].layer, "driver")
        for blocked_mode in ("adapter", "e2e"):
            res = _evaluate(["tests/conftest.py"], mode=blocked_mode, cfg=cfg)
            self.assertFalse(res.passed, msg=blocked_mode)
            self.assertIn("OUT-OF-MODE:", res.violations[0])

    def test_python_flat_unit_tests_and_init_map_without_hijacking_subdirs(
        self,
    ) -> None:
        cfg = _python_config()
        for allowed_mode in ("vertical", "adapter", "tidy"):
            res = _evaluate(
                ["tests/test_sync.py", "tests/__init__.py"],
                mode=allowed_mode,
                cfg=cfg,
            )
            self.assertTrue(res.passed, msg=res.violations)
            self.assertEqual(
                {d.layer for d in res.decisions},
                {"unit_tests"},
            )
        e2e_bad = _evaluate(["tests/test_sync.py"], mode="e2e", cfg=cfg)
        self.assertFalse(e2e_bad.passed)
        adapter_res = _evaluate(
            ["tests/adapters/test_git.py"], mode="adapter", cfg=cfg
        )
        self.assertTrue(adapter_res.passed, msg=adapter_res.violations)
        self.assertEqual(adapter_res.decisions[0].layer, "adapter_tests")
        spec_res = _evaluate(["tests/specs/test_sync.py"], mode="tidy", cfg=cfg)
        self.assertFalse(spec_res.passed)
        self.assertIn("PROTECTED:", spec_res.violations[0])


class OptionalLayersAndOverridesTests(unittest.TestCase):
    def test_swift_defaults_omit_steps_and_test_doubles(self) -> None:
        cfg = check_layer_diff.resolve_gate_config({})
        self.assertNotIn("steps", cfg.layers)
        self.assertNotIn("test_doubles", cfg.layers)
        self.assertEqual(cfg.modes["vertical"], check_layer_diff.DEFAULT_MODES["vertical"])
        self.assertEqual(cfg.modes["tidy"], check_layer_diff.DEFAULT_MODES["tidy"])

    def test_swift_optional_dir_layers_join_vertical_and_tidy_only(self) -> None:
        cfg = check_layer_diff.resolve_gate_config(
            {"steps_dir": "Tests/Steps", "doubles_dir": "Tests/Doubles"}
        )
        for mode in ("vertical", "tidy"):
            self.assertIn("steps", cfg.modes[mode])
            self.assertIn("test_doubles", cfg.modes[mode])
        for mode in ("adapter", "e2e"):
            self.assertNotIn("steps", cfg.modes[mode])
            self.assertNotIn("test_doubles", cfg.modes[mode])

    def test_swift_extra_layers_for_steps_join_vertical_and_tidy_only(self) -> None:
        cfg = check_layer_diff.resolve_gate_config(
            {"layer_diff_gate": {"extra_layers": {"steps": ["Tests/Steps/**"]}}}
        )
        self.assertIn("steps", cfg.modes["vertical"])
        self.assertIn("steps", cfg.modes["tidy"])
        self.assertNotIn("steps", cfg.modes["adapter"])
        self.assertNotIn("steps", cfg.modes["e2e"])

    def test_explicit_mode_override_is_not_augmented_with_optional_layers(self) -> None:
        cfg = _python_config(
            layer_diff_gate={"modes": {"vertical": ["dsl", "domain"]}}
        )
        self.assertEqual(cfg.modes["vertical"], ("dsl", "domain"))


class ProtectedPathsTests(unittest.TestCase):
    def test_default_protected_paths_include_python_config_files(self) -> None:
        targets = [
            "Makefile",
            "pyproject.toml",
            "pyrightconfig.json",
            "ruff.toml",
            ".pylintrc",
        ]
        for profile in ("swift-hexagonal", "python-hexagonal"):
            cfg = check_layer_diff.resolve_gate_config({"snapshot_profile": profile})
            blocked = _evaluate(targets, mode="tidy", cfg=cfg)
            self.assertFalse(blocked.passed, msg=profile)
            self.assertEqual(len(blocked.violations), len(targets))

            approved = _evaluate(
                targets, mode="tidy", cfg=cfg, allow_protected=targets
            )
            self.assertTrue(approved.passed, msg=approved.violations)

    def test_run_layer_diff_gate_reads_python_profile_from_project_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            agents_dir = repo / ".agents"
            agents_dir.mkdir()
            (agents_dir / "project.json").write_text(
                json.dumps({"snapshot_profile": "python-hexagonal"}),
                encoding="utf-8",
            )
            report_ok, passed_ok, errors_ok = check_layer_diff.run_layer_diff_gate(
                repo,
                mode="vertical",
                files=["src/janitor/domain/rules.py", "tests/steps/s.py"],
            )
            self.assertEqual(errors_ok, [])
            self.assertTrue(passed_ok, msg=report_ok)

            report_fail, passed_fail, errors_fail = check_layer_diff.run_layer_diff_gate(
                repo, mode="vertical", files=["ruff.toml"]
            )
            self.assertEqual(errors_fail, [])
            self.assertFalse(passed_fail)
            self.assertIn("PROTECTED:", report_fail)


if __name__ == "__main__":
    unittest.main()
