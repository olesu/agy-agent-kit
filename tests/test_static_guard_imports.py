"""Focused unit tests for Python AST import-boundary guard in static-guard."""

from __future__ import annotations

import io
import json
from pathlib import Path
import sys
import tempfile
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]
LIB_DIR = REPO_ROOT / "lib"
SCRIPTS_DIR = REPO_ROOT / "plugins" / "static-guard" / "scripts"
sys.path.insert(0, str(LIB_DIR))
sys.path.insert(0, str(SCRIPTS_DIR))

import guard_models as models  # noqa: E402
import import_boundary_guard as guard  # noqa: E402
import static_guard_hook as hook  # noqa: E402


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _policy(
    *rules: models.ImportBoundaryRule, enabled: bool = True
) -> models.StaticGuardPolicy:
    return models.StaticGuardPolicy(
        import_boundary_guard=enabled, import_boundaries=rules
    )


def _domain_rule() -> models.ImportBoundaryRule:
    return models.ImportBoundaryRule(
        name="domain-isolation",
        files=("src/*/domain/**",),
        forbid=("*.adapters", "*.ui"),
        reason="domain stays pure",
    )


class ImportBoundaryPolicyTests(unittest.TestCase):
    def test_top_level_import_boundaries_loads_without_static_guard_section(self) -> None:
        policy = models.load_policy(
            {
                "import_boundaries": [
                    {
                        "name": "specs-dsl-only",
                        "files": ["./tests/specs/**"],
                        "forbid": ["tests", "janitor"],
                        "allow": ["tests.dsl"],
                        "reason": "specs call DSL only",
                    }
                ]
            }
        )
        self.assertTrue(policy.import_boundary_guard)
        self.assertEqual(len(policy.import_boundaries), 1)
        rule = policy.import_boundaries[0]
        self.assertEqual(rule.name, "specs-dsl-only")
        self.assertEqual(rule.files, ("tests/specs/**",))
        self.assertEqual(rule.allow, ("tests.dsl",))

    def test_static_guard_fallback_and_disable_toggle(self) -> None:
        policy = models.load_policy(
            {
                "static_guard": {
                    "import_boundary_guard": False,
                    "import_boundaries": [
                        {"files": ["src/domain/**"], "forbid": ["src.adapters"]}
                    ],
                }
            }
        )
        self.assertFalse(policy.import_boundary_guard)
        self.assertEqual(policy.import_boundaries[0].name, "rule-0")

    def test_invalid_import_boundaries_schemas_raise_value_error(self) -> None:
        bad_configs = [
            {"import_boundaries": {}},
            {"import_boundaries": ["not-a-dict"]},
            {"import_boundaries": [{"files": [], "forbid": ["pkg"]}]},
            {"import_boundaries": [{"files": ["src/**"], "forbid": []}]},
            {"import_boundaries": [{"files": ["src/**"], "forbid": ["pkg"], "allow": "x"}]},
        ]
        for cfg in bad_configs:
            with self.assertRaises(ValueError, msg=repr(cfg)):
                models.load_policy(cfg)


class ImportBoundaryAstTests(unittest.TestCase):
    def test_detects_import_and_from_import_with_rule_reason(self) -> None:
        src = "import janitor.adapters\nfrom janitor.adapters.http import Client\n"
        findings = guard.check_import_boundaries(
            "src/janitor/domain/service.py", src, None, _policy(_domain_rule())
        )
        self.assertEqual([(f.code, f.line) for f in findings], [("domain-isolation", 1), ("domain-isolation", 2)])
        self.assertIn("domain stays pure", findings[0].message)

    def test_detects_from_package_import_module(self) -> None:
        src = "from janitor import adapters\n"
        findings = guard.check_import_boundaries(
            "src/janitor/domain/service.py", src, None, _policy(_domain_rule())
        )
        self.assertEqual([f.line for f in findings], [1])
        self.assertIn("janitor.adapters", findings[0].message)

    def test_resolves_relative_imports_from_package_root(self) -> None:
        src = "from ..adapters import fs\nfrom ..adapters.http import Client\n"
        findings = guard.check_import_boundaries(
            "src/janitor/domain/service.py", src, None, _policy(_domain_rule())
        )
        self.assertEqual([f.line for f in findings], [1, 2])
        self.assertIn("janitor.adapters.fs", findings[0].message)
        self.assertIn("janitor.adapters.http.Client", findings[1].message)

    def test_avoids_false_prefix_matches(self) -> None:
        src = "import janitor.adapters_extra\nfrom janitor.domain.models import Item\n"
        findings = guard.check_import_boundaries(
            "src/janitor/domain/service.py", src, None, _policy(_domain_rule())
        )
        self.assertEqual(findings, ())

    def test_allow_list_exempts_permitted_subpackage(self) -> None:
        rule = models.ImportBoundaryRule(
            name="specs-dsl-only",
            files=("tests/specs/**",),
            forbid=("tests", "janitor"),
            allow=("tests.dsl",),
        )
        src = "from tests.dsl import actions\nfrom janitor.domain import rules\n"
        findings = guard.check_import_boundaries(
            "tests/specs/test_clean.py", src, None, _policy(rule)
        )
        self.assertEqual([f.line for f in findings], [2])

    def test_skips_unmatched_paths_non_python_and_syntax_errors(self) -> None:
        policy = _policy(_domain_rule())
        self.assertEqual(
            guard.check_import_boundaries("src/janitor/app.py", "import x.adapters\n", None, policy),
            (),
        )
        self.assertEqual(
            guard.check_import_boundaries("src/janitor/domain/notes.md", "import x.adapters\n", None, policy),
            (),
        )
        self.assertEqual(
            guard.check_import_boundaries("src/janitor/domain/bad.py", "def broken(:\n", None, policy),
            (),
        )

    def test_baseline_filter_catches_new_symbol_in_multiline_import(self) -> None:
        baseline = "from janitor import (\n    domain,\n)\n"
        current = "from janitor import (\n    domain,\n    adapters,\n)\n"
        findings = guard.check_import_boundaries(
            "src/janitor/domain/service.py", current, baseline, _policy(_domain_rule())
        )
        self.assertEqual([f.code for f in findings], ["domain-isolation"])
        self.assertIn("janitor.adapters", findings[0].message)

    def test_baseline_filter_ignores_untouched_forbidden_import(self) -> None:
        baseline = "import janitor.adapters\nx = 1\n"
        current = "import janitor.adapters\nx = 2\n"
        self.assertEqual(
            guard.check_import_boundaries(
                "src/janitor/domain/service.py", current, baseline, _policy(_domain_rule())
            ),
            (),
        )

    def test_respects_disabled_toggle(self) -> None:
        src = "import janitor.adapters\n"
        self.assertEqual(
            guard.check_import_boundaries(
                "src/janitor/domain/service.py", src, None, _policy(_domain_rule(), enabled=False)
            ),
            (),
        )


class ImportBoundaryIntegrationTests(unittest.TestCase):
    def test_post_tool_use_and_stop_block_and_clear_on_fix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            art = Path(tmp) / "artifacts"
            _write(
                repo / ".agents" / "project.json",
                json.dumps(
                    {
                        "import_boundaries": [
                            {
                                "name": "domain-isolation",
                                "files": ["src/*/domain/**"],
                                "forbid": ["*.adapters"],
                            }
                        ]
                    }
                ),
            )
            target = repo / "src" / "app" / "domain" / "svc.py"
            _write(target, "import app.adapters.fs\n")

            post_payload = {
                "hookEventName": "PostToolUse",
                "conversationId": "conv-1",
                "workspacePaths": [str(repo)],
                "artifactDirectoryPath": str(art),
                "toolCall": {"name": "edit_file", "args": {"Path": str(target)}},
            }
            post_res = hook.handle_post_tool_use(post_payload)
            self.assertIn("import-boundary/domain-isolation", post_res["overwriteResult"])

            stop_payload = {
                "hookEventName": "Stop",
                "conversationId": "conv-1",
                "terminationReason": "NO_TOOL_CALL",
                "artifactDirectoryPath": str(art),
            }
            self.assertEqual(hook.handle_stop(stop_payload)["decision"], "continue")

            _write(target, "import pathlib\nROOT = pathlib.Path('.')\n")
            self.assertEqual(hook.handle_stop(stop_payload), {})

    def test_cli_check_import_boundaries_scans_full_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write(
                repo / ".agents" / "project.json",
                json.dumps(
                    {
                        "import_boundaries": [
                            {
                                "name": "ui-no-adapters",
                                "files": ["src/*/ui/**"],
                                "forbid": ["*.adapters"],
                            }
                        ]
                    }
                ),
            )
            view = repo / "src" / "app" / "ui" / "view.py"
            _write(view, "from app.adapters import http\n")

            out_fail = io.StringIO()
            code_fail = hook.main(
                ["--check-import-boundaries", "--repo", str(repo)], stdout=out_fail
            )
            self.assertEqual(code_fail, 1)
            self.assertIn("ui-no-adapters", out_fail.getvalue())

            _write(view, "from app.domain import service\n")
            out_ok = io.StringIO()
            code_ok = hook.main(
                ["--check-import-boundaries", "--repo", str(repo)], stdout=out_ok
            )
            self.assertEqual(code_ok, 0)
            self.assertEqual(out_ok.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
