"""Focused unit tests for Stage 2 static-guard checks."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "plugins" / "static-guard" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import config_tamper_guard as cfg_guard  # noqa: E402
import guard_models as models  # noqa: E402
import integrity_guard  # noqa: E402
import secret_guard  # noqa: E402
import static_guard_hook as hook  # noqa: E402


def _codes(findings: tuple[models.Finding, ...]) -> list[str]:
    return [item.code for item in findings]


class TestIntegrityGuardTests(unittest.TestCase):
    def test_python_detects_skip_decorator(self) -> None:
        src = "@unittest.skip('later')\ndef test_one(self):\n    self.assertEqual(1, 2)\n"
        diff = "@@ -1,0 +1,1 @@\n+@unittest.skip('later')\n"
        res = integrity_guard.check_test_integrity("tests/test_a.py", src, diff, models.StaticGuardPolicy())
        self.assertEqual(_codes(res), ["test-skip"])

    def test_python_detects_tautology_and_swallowed_exception(self) -> None:
        src = (
            "def test_bad(self):\n"
            "    assert True\n"
            "    try:\n"
            "        work()\n"
            "    except Exception:\n"
            "        pass\n"
        )
        res = integrity_guard.check_test_integrity("tests/test_a.py", src, None, models.StaticGuardPolicy())
        self.assertEqual(_codes(res), ["test-tautology", "test-swallow"])

    def test_python_detects_assertionless_test_and_allows_helper_call(self) -> None:
        bad = "def test_empty():\n    x = 1\n    return x\n"
        good = "def test_via_helper(self):\n    self._assert_ok()\n"
        policy = models.StaticGuardPolicy()
        self.assertEqual(_codes(integrity_guard.check_test_integrity("tests/test_a.py", bad, None, policy)), ["test-no-assert"])
        self.assertEqual(integrity_guard.check_test_integrity("tests/test_a.py", good, None, policy), ())

    def test_skips_non_test_file(self) -> None:
        src = "def test_demo():\n    assert True\n"
        self.assertEqual(integrity_guard.check_test_integrity("src/app.py", src, None, models.StaticGuardPolicy()), ())

    def test_swift_detects_skip_tautology_and_ignores_strings(self) -> None:
        src = (
            'let note = "XCTSkip(#expect(true))"\n'
            "@Test(.disabled(\"wip\")) func broken() {\n"
            "    #expect(true)\n"
            "}\n"
        )
        res = integrity_guard.check_test_integrity("Tests/AppTests.swift", src, None, models.StaticGuardPolicy())
        self.assertEqual(_codes(res), ["test-skip", "test-tautology"])


class SecretGuardTests(unittest.TestCase):
    def test_detects_private_key_header(self) -> None:
        header = "-----BEGIN " + "RSA PRIVATE KEY-----"
        res = secret_guard.check_secrets(header + "\n", None, models.StaticGuardPolicy())
        self.assertEqual(_codes(res), ["private-key"])

    def test_detects_provider_tokens(self) -> None:
        aws = "AKIA" + "9X8Y7Z6W5V4U3T2S"
        gh = "ghp_" + ("A" * 36)
        src = f"{aws}\n{gh}\n"
        res = secret_guard.check_secrets(src, None, models.StaticGuardPolicy())
        self.assertEqual(_codes(res), ["provider-token", "provider-token"])

    def test_hardcoded_secret_flags_real_value_and_ignores_placeholder(self) -> None:
        key_name = "api_key"
        real_val = "liveVal" + "9k2m8p4q1w"
        src = f'{key_name} = "{real_val}"\n{key_name} = "your_placeholder_key"\n'
        res = secret_guard.check_secrets(src, None, models.StaticGuardPolicy())
        self.assertEqual([(f.code, f.line) for f in res], [("hardcoded-secret", 1)])

    def test_ignores_untouched_baseline_lines(self) -> None:
        header = "-----BEGIN " + "PRIVATE KEY-----"
        diff = "@@ -2,1 +2,1 @@\n-old\n+new\n"
        src = f"{header}\nnew\n"
        self.assertEqual(secret_guard.check_secrets(src, diff, models.StaticGuardPolicy()), ())


class ConfigTamperGuardTests(unittest.TestCase):
    def test_project_json_blocks_disable_and_raised_threshold(self) -> None:
        base = json.dumps({"complexity_guard": {"enabled": True, "prod_max_cc": 8}})
        cur = json.dumps({"complexity_guard": {"enabled": False, "prod_max_cc": 12}})
        res = cfg_guard.check_config_tamper(".agents/project.json", cur, base, "", models.StaticGuardPolicy())
        self.assertEqual(_codes(res), ["config-weaken", "config-weaken"])
        self.assertTrue(all(f.blocking for f in res))

    def test_plugins_json_blocks_removed_plugin(self) -> None:
        base = json.dumps({"entries": [{"path": "plugins", "include_only": ["a", "b"]}]})
        cur = json.dumps({"entries": [{"path": "plugins", "include_only": ["a"]}]})
        res = cfg_guard.check_config_tamper(".agents/plugins.json", cur, base, "", models.StaticGuardPolicy())
        self.assertEqual(_codes(res), ["config-weaken"])

    def test_swiftlint_blocks_added_disabled_rules(self) -> None:
        src = "disabled_rules:\n  - cyclomatic_complexity\n"
        diff = "@@ -1,0 +1,1 @@\n+disabled_rules:\n"
        res = cfg_guard.check_config_tamper(".swiftlint.yml", src, "", diff, models.StaticGuardPolicy())
        self.assertEqual(_codes(res), ["config-weaken"])

    def test_benign_protected_config_edit_is_non_blocking_advisory(self) -> None:
        base = json.dumps({"complexity_guard": {"prod_max_cc": 10}})
        cur = json.dumps({"complexity_guard": {"prod_max_cc": 8}})
        res = cfg_guard.check_config_tamper(".agents/project.json", cur, base, "", models.StaticGuardPolicy())
        self.assertEqual(_codes(res), ["protected-config"])
        self.assertFalse(res[0].blocking)

    def test_advisory_does_not_record_state_or_block_stop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / "repo"
            art = root / "artifacts"
            ws.mkdir()
            art.mkdir()
            cfg = ws / ".swiftlint.yml"
            cfg.write_text("included:\n  - Sources\n", encoding="utf-8")
            advisory = models.FileReport(
                ".swiftlint.yml",
                (models.Finding("config-tamper", 1, "protected-config", "check approval", blocking=False),),
            )
            payload = {
                "hookEventName": "PostToolUse",
                "conversationId": "c1",
                "workspacePaths": [str(ws)],
                "artifactDirectoryPath": str(art),
                "cwd": str(ws),
                "toolCall": {"id": "t1", "name": "edit_file", "args": {"Path": str(cfg)}},
            }
            out = hook.handle_hook_event(payload, check_file_fn=lambda _p, _w: advisory)
            self.assertIn("advisory", out["overwriteResult"])
            self.assertFalse((art / "scratch" / hook.STATE_FILENAME).exists())


if __name__ == "__main__":
    unittest.main()
