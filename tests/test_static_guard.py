"""Focused unit and subprocess tests for plugins/static-guard (Stage 1)."""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ROOT = REPO_ROOT / "plugins" / "static-guard"
SCRIPTS_DIR = PLUGIN_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import guard_models as models  # noqa: E402
import python_lint_guard as py_guard  # noqa: E402
import shell_guard  # noqa: E402
import static_guard_hook as hook  # noqa: E402
import swiftlint_guard as sw_guard  # noqa: E402


def _finding(guard: str = "shell", line: int = 1, code: str = "SC2086", msg: str = "quote") -> models.Finding:
    return models.Finding(guard=guard, line=line, code=code, message=msg)


def _post_tool_payload(
    ws: Path, art: Path, target: str | Path, *, error: str = ""
) -> dict[str, object]:
    payload: dict[str, object] = {
        "hookEventName": "PostToolUse",
        "conversationId": "conv-1",
        "workspacePaths": [str(ws)],
        "artifactDirectoryPath": str(art),
        "cwd": str(ws),
        "toolCall": {"id": "t1", "name": "edit_file", "args": {"Path": str(target)}},
    }
    if error:
        payload["error"] = error
    return payload


def _stop_payload(
    art: Path, *, reason: str = "NO_TOOL_CALL", continuation_active: bool = False
) -> dict[str, object]:
    return {
        "hookEventName": "Stop",
        "conversationId": "conv-1",
        "artifactDirectoryPath": str(art),
        "terminationReason": reason,
        "continuationActive": continuation_active,
    }


def _setup_ws(tmp: str, filename: str, content: str) -> tuple[Path, Path, Path]:
    root = Path(tmp)
    ws = root / "repo"
    art = root / "artifacts"
    ws.mkdir(parents=True)
    art.mkdir(parents=True)
    target = ws / filename
    target.write_text(content, encoding="utf-8")
    return ws, art, target


class GuardModelsTests(unittest.TestCase):
    def test_load_policy_defaults_and_overrides(self) -> None:
        cfg = {"static_guard": {"enabled": False, "python_ruff_select": "F,B"}}
        policy = models.load_policy(cfg)
        self.assertFalse(policy.enabled)
        self.assertEqual(policy.python_ruff_select, "F,B")
        self.assertTrue(policy.shell_guard)

    def test_parse_added_lines_and_filter_new_findings(self) -> None:
        diff = "@@ -1,1 +2,2 @@\n context\n+added1\n+added2\n"
        self.assertEqual(models.parse_added_line_numbers(diff), {3, 4})
        old = [_finding(code="SC2086", msg="quote")]
        cur = [_finding(code="SC2086", msg="quote"), _finding(code="SC2154", msg="undef")]
        self.assertEqual([f.code for f in models.filter_new_findings(cur, old)], ["SC2154"])


class ShellGuardTests(unittest.TestCase):
    def test_catches_bash_syntax_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _, _, sh = _setup_ws(tmp, "bad.sh", "#!/usr/bin/env bash\nif true; then\n")
            findings = shell_guard.check_shell_file(
                sh, sh.read_text(encoding="utf-8"), None, None, models.StaticGuardPolicy(),
                shellcheck_resolver=lambda: None,
            )
        self.assertEqual([f.code for f in findings], ["bash-n"])

    def test_shellcheck_diff_filters_baseline_and_blocks_disable(self) -> None:
        old_json = json.dumps([{"line": 2, "code": 2086, "message": "quote"}])
        new_json = json.dumps([
            {"line": 2, "code": 2086, "message": "quote"},
            {"line": 3, "code": 2154, "message": "undef"},
        ])

        def fake_run(cmd: list[str], **kwargs: object) -> SimpleNamespace:
            if "-n" in cmd:
                return SimpleNamespace(returncode=0, stdout="", stderr="")
            out = old_json if kwargs.get("input") == "old" else new_json
            return SimpleNamespace(returncode=1, stdout=out, stderr="")

        cur = "old\n# shellcheck disable=SC2086\n# shellcheck disable=SC2154\n"
        diff = "@@ -1,1 +3,1 @@\n+# shellcheck disable=SC2154\n"
        findings = shell_guard.check_shell_file(
            Path("s.sh"), cur, "old", diff, models.StaticGuardPolicy(),
            shellcheck_resolver=lambda: "/opt/homebrew/bin/shellcheck", runner=fake_run,
        )
        self.assertEqual([(f.code, f.line) for f in findings], [("SC2154", 3), ("shellcheck-disable", 3)])

    def test_real_shellcheck_passes_swift_verify_template(self) -> None:
        script = REPO_ROOT / "templates" / "swift-verify.sh"
        findings = shell_guard.check_shell_file(
            script, script.read_text(encoding="utf-8"), None, None, models.StaticGuardPolicy()
        )
        self.assertEqual(findings, ())


class SwiftLintGuardTests(unittest.TestCase):
    def test_skips_when_config_absent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws, _, sw = _setup_ws(tmp, "App.swift", "struct App {}\n")
            self.assertEqual(
                sw_guard.check_swift_file(sw, ws, models.StaticGuardPolicy()), ()
            )

    def test_parses_json_findings_when_configured(self) -> None:
        raw = json.dumps([{"line": 4, "rule_id": "force_unwrapping", "reason": "No !"}])

        def fake_run(*_args: object, **_kwargs: object) -> SimpleNamespace:
            return SimpleNamespace(returncode=2, stdout=raw, stderr="")

        with tempfile.TemporaryDirectory() as tmp:
            ws, _, sw = _setup_ws(tmp, "App.swift", "let x = y!\n")
            (ws / ".swiftlint.yml").write_text("included:\n  - .\n", encoding="utf-8")
            findings = sw_guard.check_swift_file(
                sw, ws, models.StaticGuardPolicy(),
                binary_resolver=lambda: "/opt/homebrew/bin/swiftlint", runner=fake_run,
            )
        self.assertEqual([(f.code, f.line) for f in findings], [("force_unwrapping", 4)])


class PythonLintGuardTests(unittest.TestCase):
    def test_ruff_reports_new_findings_and_ignores_baseline(self) -> None:
        old_j = json.dumps([{"code": "F401", "message": "unused", "location": {"row": 1}}])
        new_j = json.dumps([
            {"code": "F401", "message": "unused", "location": {"row": 1}},
            {"code": "BLE001", "message": "blind except", "location": {"row": 5}},
        ])

        def fake_run(_cmd: list[str], **kwargs: object) -> SimpleNamespace:
            out = old_j if kwargs.get("input") == "old" else new_j
            return SimpleNamespace(returncode=1, stdout=out, stderr="")

        findings = py_guard.check_python_file(
            "a.py", Path("."), "new", "old", "", models.StaticGuardPolicy(),
            ruff_resolver=lambda: "/opt/homebrew/bin/ruff",
            pyright_resolver=lambda: None,
            runner=fake_run,
        )
        self.assertEqual([(f.code, f.line) for f in findings], [("BLE001", 5)])

    def test_pyright_filters_to_added_lines(self) -> None:
        raw = json.dumps({
            "generalDiagnostics": [
                {"severity": "error", "rule": "reportReturnType", "message": "old", "range": {"start": {"line": 0}}},
                {"severity": "error", "rule": "reportArgumentType", "message": "new", "range": {"start": {"line": 2}}},
            ]
        })

        def fake_run(*_args: object, **_kwargs: object) -> SimpleNamespace:
            return SimpleNamespace(returncode=1, stdout=raw, stderr="")

        policy = models.StaticGuardPolicy(python_lint_guard=False, block_inline_disables=False)
        findings = py_guard.check_python_file(
            "a.py", Path("."), "x\ny\nz\n", "old", "@@ -1,0 +3,1 @@\n+z\n", policy,
            pyright_resolver=lambda: "/opt/homebrew/bin/pyright", runner=fake_run,
        )
        self.assertEqual([(f.code, f.line) for f in findings], [("reportArgumentType", 3)])

    def test_type_ignore_blocked_in_comments_ignored_in_strings(self) -> None:
        src = 'DOC = "# type: ignore"\nx = 1  # type: ignore[arg-type]\ny = 2  # pyright: ignore\n'
        policy = models.StaticGuardPolicy(python_lint_guard=False, python_type_guard=False)
        findings = py_guard.check_python_file(
            "a.py", Path("."), src, None, None, policy
        )
        self.assertEqual([(f.code, f.line) for f in findings], [("type-ignore", 2), ("type-ignore", 3)])


class HookLifecycleTests(unittest.TestCase):
    def test_skips_unsupported_errored_and_external_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws, art, img = _setup_ws(tmp, "image.png", "png\n")
            ext = Path(tmp) / "outside.py"
            ext.write_text("x = 1\n", encoding="utf-8")
            checker = lambda _p, _w: models.FileReport("x.py", (_finding(),))  # noqa: E731
            self.assertEqual(hook.handle_hook_event(_post_tool_payload(ws, art, img), check_file_fn=checker), {})
            self.assertEqual(hook.handle_hook_event(_post_tool_payload(ws, art, ext), check_file_fn=checker), {})
            self.assertEqual(hook.handle_hook_event(_post_tool_payload(ws, art, img, error="boom"), check_file_fn=checker), {})

    def test_post_tool_and_stop_track_and_clear_violations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws, art, py = _setup_ws(tmp, "app.py", "x = 1\n")
            bad = models.FileReport("app.py", (_finding(guard="ruff", code="F401", msg="unused"),))
            ok = models.FileReport("app.py", ())
            res = hook.handle_hook_event(_post_tool_payload(ws, art, py), check_file_fn=lambda _p, _w: bad)
            self.assertIn("F401", res["overwriteResult"])
            self.assertEqual(
                hook.handle_hook_event(_stop_payload(art, reason="USER_CANCELED"), check_file_fn=lambda _p, _w: bad),
                {},
            )
            self.assertEqual(
                hook.handle_hook_event(_stop_payload(art, continuation_active=True), check_file_fn=lambda _p, _w: bad),
                {},
            )
            cont = hook.handle_hook_event(_stop_payload(art), check_file_fn=lambda _p, _w: bad)
            self.assertEqual(cont["decision"], "continue")
            self.assertEqual(hook.handle_hook_event(_stop_payload(art), check_file_fn=lambda _p, _w: ok), {})

    def test_isolated_subprocess_and_script_hygiene(self) -> None:
        script = SCRIPTS_DIR / "static_guard_hook.py"
        self.assertEqual(script.read_text(encoding="utf-8").splitlines()[0], "#!/usr/bin/env python3")
        self.assertEqual(stat.S_IMODE(os.stat(script).st_mode) & 0o111, 0o111)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            isolated = root / "plugin"
            shutil.copytree(PLUGIN_ROOT, isolated, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            ws, art, py = _setup_ws(str(root / "case"), "bad.py", "x = 1  # type: ignore\n")
            proc = subprocess.run(
                [sys.executable, "-B", "./scripts/static_guard_hook.py"],
                cwd=isolated, input=json.dumps(_post_tool_payload(ws, art, py)),
                text=True, capture_output=True, check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            self.assertIn("type-ignore", json.loads(proc.stdout)["overwriteResult"])
            self.assertEqual(list(isolated.rglob("__pycache__")), [])

    def test_malformed_stdin_and_dogfood_config(self) -> None:
        out = io.StringIO()
        self.assertEqual(hook.main([], io.StringIO("{bad"), out), 0)
        self.assertEqual(json.loads(out.getvalue()), {})
        dogfood = json.loads((REPO_ROOT / ".agents" / "plugins.json").read_text(encoding="utf-8"))
        self.assertIn("static-guard", dogfood["entries"][0]["include_only"])


if __name__ == "__main__":
    unittest.main()
