"""Single-behavior unit tests for review_routing and prepare_review_bundle."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import os
import stat
import subprocess
import tempfile
import unittest

import check_layer_diff
import prepare_review_bundle
import review_bundle_renderer
import review_routing


def _decision(
    path: str,
    layer: str,
    *,
    status: str = "ALLOWED",
    pattern: str | None = None,
) -> check_layer_diff.FileDecision:
    return check_layer_diff.FileDecision(
        path=path, status=status, layer=layer, pattern=pattern
    )


def _gate_result(
    mode: str,
    decisions: tuple[check_layer_diff.FileDecision, ...],
    *,
    violations: tuple[str, ...] = (),
) -> check_layer_diff.LayerDiffResult:
    return check_layer_diff.LayerDiffResult(
        mode=mode,
        allowed_layers=("dsl", "driver", "domain", "ui", "composition", "unit_tests"),
        decisions=decisions,
        violations=violations,
        approved_protected=(),
    )


class ReviewRoutingTests(unittest.TestCase):
    def test_parse_numstat_handles_normal_and_binary_entries(self) -> None:
        raw = "12\t3\tSources/Domain/A.swift\n-\t-\tAssets/icon.png\n"
        parsed = review_routing.parse_numstat(raw)
        self.assertEqual(
            parsed,
            {"Sources/Domain/A.swift": (12, 3), "Assets/icon.png": (0, 0)},
        )

    def test_routing_skips_refactorer_for_trivial_single_file_diff(self) -> None:
        result = _gate_result("vertical", (_decision("Sources/Domain/A.swift", "domain"),))
        churn = {"Sources/Domain/A.swift": review_routing.FileChurn(10, 5)}
        routing = review_routing.compute_review_routing(result, churn)
        self.assertFalse(routing.needs_refactorer)
        self.assertIn("trivial", routing.refactorer_reason)

    def test_routing_skips_refactorer_for_dsl_driver_only_diff(self) -> None:
        result = _gate_result(
            "vertical",
            (_decision("Tests/Dsl/AppDSL.swift", "dsl"),),
        )
        churn = {"Tests/Dsl/AppDSL.swift": review_routing.FileChurn(60, 0)}
        routing = review_routing.compute_review_routing(result, churn)
        self.assertFalse(routing.needs_refactorer)
        self.assertIn("no production", routing.refactorer_reason)

    def test_routing_skips_refactorer_in_tidy_mode(self) -> None:
        result = _gate_result(
            "tidy",
            (
                _decision("Sources/Domain/A.swift", "domain"),
                _decision("Sources/Domain/B.swift", "domain"),
            ),
        )
        routing = review_routing.compute_review_routing(result, {})
        self.assertFalse(routing.needs_refactorer)
        self.assertEqual(routing.refactorer_reason, "tidy mode")

    def test_routing_enables_refactorer_for_multi_file_production_diff(self) -> None:
        result = _gate_result(
            "vertical",
            (
                _decision("Sources/Domain/A.swift", "domain"),
                _decision("Sources/UI/View.swift", "ui"),
            ),
        )
        churn = {
            "Sources/Domain/A.swift": review_routing.FileChurn(20, 5),
            "Sources/UI/View.swift": review_routing.FileChurn(15, 2),
        }
        routing = review_routing.compute_review_routing(result, churn)
        self.assertTrue(routing.needs_refactorer)
        self.assertIn("domain", routing.refactorer_reason)

    def test_routing_skips_atdd_reviewer_for_domain_only_diff(self) -> None:
        result = _gate_result("vertical", (_decision("Sources/Domain/A.swift", "domain"),))
        routing = review_routing.compute_review_routing(result, {})
        self.assertFalse(routing.needs_atdd_reviewer)

    def test_routing_skips_atdd_reviewer_for_test_composition_root_only(self) -> None:
        result = _gate_result(
            "vertical",
            (
                _decision("Tests/Driver/TestEnvironment.swift", "driver"),
                _decision("tests/driver/conftest.py", "driver"),
            ),
        )
        routing = review_routing.compute_review_routing(result, {})
        self.assertFalse(routing.needs_atdd_reviewer)
        self.assertIn("composition root", routing.atdd_reviewer_reason)

    def test_routing_enables_atdd_reviewer_for_dsl_or_spec_changes(self) -> None:
        result = _gate_result(
            "vertical",
            (
                _decision(
                    "Tests/Specs/LoginSpecs.swift",
                    "protected:approved",
                    status="APPROVED",
                    pattern="Tests/Specs/**",
                ),
            ),
        )
        routing = review_routing.compute_review_routing(result, {})
        self.assertTrue(routing.needs_atdd_reviewer)

    def test_atdd_reviewer_model_stays_flash_for_focused_atdd_diff(self) -> None:
        result = _gate_result(
            "vertical",
            (_decision("tests/dsl/app_dsl.py", "dsl"), _decision("Sources/Domain/Core.swift", "domain")),
        )
        churn = {
            "tests/dsl/app_dsl.py": review_routing.FileChurn(25, 5),
            "Sources/Domain/Core.swift": review_routing.FileChurn(240, 10),
        }
        routing = review_routing.compute_review_routing(result, churn)
        self.assertEqual(routing.atdd_reviewer_model, "flash")
        self.assertIn("focused", routing.atdd_reviewer_model_reason)

    def test_atdd_reviewer_model_escalates_to_inherit_on_large_atdd_churn(self) -> None:
        result = _gate_result("vertical", (_decision("tests/dsl/app_dsl.py", "dsl"),))
        churn = {"tests/dsl/app_dsl.py": review_routing.FileChurn(130, 20)}
        routing = review_routing.compute_review_routing(result, churn)
        self.assertEqual(routing.atdd_reviewer_model, "inherit")
        self.assertIn("150 >= 150", routing.atdd_reviewer_model_reason)

    def test_atdd_reviewer_model_escalates_to_inherit_on_multi_file_atdd_diff(self) -> None:
        decisions = tuple(_decision(f"tests/steps/s{i}.py", "steps") for i in range(4))
        routing = review_routing.compute_review_routing(_gate_result("vertical", decisions), {})
        self.assertEqual(routing.atdd_reviewer_model, "inherit")
        self.assertIn("4 >= 4", routing.atdd_reviewer_model_reason)

    def test_routing_summary_includes_atdd_reviewer_model(self) -> None:
        result = _gate_result("vertical", (_decision("tests/dsl/app_dsl.py", "dsl"),))
        routing = review_routing.compute_review_routing(result, {})
        summary = review_bundle_renderer.format_routing_summary(
            routing, mode="vertical", gate_passed=True
        )
        self.assertIn("`atdd_reviewer_model`: `flash`", summary)
        self.assertIn("focused ATDD diff", summary)

    def test_routing_selects_inherit_model_for_adapter_or_large_diff(self) -> None:
        adapter_res = _gate_result(
            "adapter", (_decision("Sources/Adapters/HttpClient.swift", "adapters"),)
        )
        self.assertEqual(
            review_routing.compute_review_routing(adapter_res, {}).code_reviewer_model,
            "inherit",
        )
        large_res = _gate_result("vertical", (_decision("Sources/Domain/Core.swift", "domain"),))
        large_churn = {"Sources/Domain/Core.swift": review_routing.FileChurn(220, 10)}
        self.assertEqual(
            review_routing.compute_review_routing(large_res, large_churn).code_reviewer_model,
            "inherit",
        )

    def test_routing_splits_large_unit_tests_to_stat_only(self) -> None:
        decisions = tuple(
            _decision(f"Tests/UnitTests/Test{i}.swift", "unit_tests")
            for i in range(4)
        )
        result = _gate_result(
            "vertical",
            (_decision("Sources/Domain/Core.swift", "domain"), *decisions),
        )
        routing = review_routing.compute_review_routing(result, {})
        self.assertEqual(routing.inline_diff_files, ("Sources/Domain/Core.swift",))
        self.assertEqual(len(routing.stat_only_test_files), 4)


def _git(repo: Path, *args: str) -> None:
    _ = subprocess.run(
        ["/opt/homebrew/bin/git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )


def _init_sample_repo(repo: Path) -> None:
    (repo / "Sources" / "Domain").mkdir(parents=True)
    (repo / "Tests" / "UnitTests").mkdir(parents=True)
    _ = (repo / "Sources" / "Domain" / "Core.swift").write_text(
        "public struct Core {}\n", encoding="utf-8"
    )
    for idx in range(4):
        _ = (repo / "Tests" / "UnitTests" / f"T{idx}.swift").write_text(
            f"// test {idx}\n", encoding="utf-8"
        )
    _git(repo, "init")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "commit.gpgsign", "false")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")


class PrepareReviewBundleTests(unittest.TestCase):
    def test_prepare_review_bundle_writes_shared_file_with_untracked_and_diffs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            bundle_path = root / "scratch" / "review-bundle.md"
            _init_sample_repo(repo)
            _ = (repo / "Sources" / "Domain" / "Core.swift").write_text(
                "public struct Core { let value: Int }\n", encoding="utf-8"
            )
            for idx in range(4):
                _ = (repo / "Tests" / "UnitTests" / f"T{idx}.swift").write_text(
                    f"// updated test {idx}\n", encoding="utf-8"
                )
            _ = (repo / "Sources" / "Domain" / "Helper.swift").write_text(
                "public func helper() {}\n", encoding="utf-8"
            )

            summary, _bundle, routing, passed, errors = (
                prepare_review_bundle.prepare_review_bundle(
                    repo, mode="vertical", output_path=bundle_path
                )
            )
            self.assertEqual(errors, [])
            self.assertTrue(passed)
            self.assertTrue(bundle_path.is_file())
            self.assertIn("Sources/Domain/Helper.swift", routing.untracked_files)
            self.assertEqual(len(routing.stat_only_test_files), 4)
            text = bundle_path.read_text(encoding="utf-8")
            self.assertIn("## Inline Diff", text)
            self.assertIn("let value: Int", text)
            self.assertIn("public func helper() {}", text)
            self.assertIn("T0.swift", text)
            self.assertIn(str(bundle_path), summary)

    def test_cli_json_output_and_exit_code_on_gate_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            _init_sample_repo(repo)
            (repo / "Sources" / "Adapters").mkdir(parents=True)
            _ = (repo / "Sources" / "Adapters" / "Http.swift").write_text(
                "public struct Http {}\n", encoding="utf-8"
            )

            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = prepare_review_bundle.main(
                    ["--repo", str(repo), "--mode", "vertical", "--json"]
                )
            self.assertEqual(code, 1)
            data = json.loads(out.getvalue())
            self.assertFalse(data["gate_passed"])
            self.assertEqual(data["code_reviewer_model"], "inherit")
            self.assertEqual(data["atdd_reviewer_model"], "flash")
            self.assertIn("atdd_reviewer_model_reason", data)
            self.assertIn("adapters", data["files_by_layer"])

    def test_prepare_review_bundle_script_is_executable(self) -> None:
        script = Path(prepare_review_bundle.__file__)
        first_line = script.read_text(encoding="utf-8").splitlines()[0]
        self.assertEqual(first_line, "#!/usr/bin/env python3")
        self.assertEqual(stat.S_IMODE(os.stat(script).st_mode) & 0o111, 0o111)


if __name__ == "__main__":
    unittest.main()
