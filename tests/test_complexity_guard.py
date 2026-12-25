"""Unit and subprocess tests for plugins/complexity-guard."""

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
PLUGIN_ROOT = REPO_ROOT / "plugins" / "complexity-guard"
SCRIPTS_DIR = PLUGIN_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import complexity_guard_hook as hook  # noqa: E402
import complexity_models as models  # noqa: E402
import python_complexity as py_cc  # noqa: E402
import ruff_runner  # noqa: E402
import suppression_check as supp  # noqa: E402
import swift_complexity as sw_cc  # noqa: E402


def _fn_map(metrics: models.FileMetrics | None) -> dict[str, models.FunctionMetric]:
    assert metrics is not None
    return {fn.name: fn for fn in metrics.functions}


def _make_metrics(
    name: str, cc: int, cognitive: int | None = None, line: int = 1
) -> models.FileMetrics:
    fn = models.FunctionMetric(name=name, line=line, cyclomatic=cc, cognitive=cognitive)
    return models.FileMetrics(functions=(fn,), total_cyclomatic=cc)


def _post_tool_payload(
    workspace: Path,
    artifact_dir: Path,
    file_path: str | Path,
    *,
    error: str = "",
    arg_key: str = "Path",
) -> dict[str, object]:
    payload: dict[str, object] = {
        "hookEventName": "PostToolUse",
        "conversationId": "conv-1",
        "workspacePaths": [str(workspace)],
        "artifactDirectoryPath": str(artifact_dir),
        "cwd": str(workspace),
        "toolCall": {"id": "toolu_1", "name": "edit_file", "args": {arg_key: str(file_path)}},
    }
    if error:
        payload["error"] = error
    return payload


def _stop_payload(
    artifact_dir: Path,
    *,
    reason: str = "NO_TOOL_CALL",
    continuation_active: bool = False,
) -> dict[str, object]:
    return {
        "hookEventName": "Stop",
        "conversationId": "conv-1",
        "artifactDirectoryPath": str(artifact_dir),
        "terminationReason": reason,
        "continuationActive": continuation_active,
    }


def _make_violation(rel_path: str = "app.py") -> models.FileEvaluation:
    v = models.Violation(kind="ceiling", symbol="run", line=1, message="too complex")
    return models.FileEvaluation(
        rel_path=rel_path,
        is_test=False,
        violations=(v,),
        delta_summary="file total CC: 10 (new file)",
    )


def _make_clean(rel_path: str = "app.py") -> models.FileEvaluation:
    return models.FileEvaluation(
        rel_path=rel_path,
        is_test=False,
        violations=(),
        delta_summary="file total CC: 2 (new file)",
    )


def _run_hook_subprocess(
    plugin_dir: Path, payload: dict[str, object]
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", "./scripts/complexity_guard_hook.py"],
        cwd=plugin_dir,
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        check=False,
    )


def _setup_workspace_file(tmp: str, filename: str, content: str) -> tuple[Path, Path, Path]:
    root = Path(tmp)
    ws = root / "repo"
    art = root / "artifacts"
    ws.mkdir(parents=True)
    art.mkdir(parents=True)
    target = ws / filename
    target.write_text(content, encoding="utf-8")
    return ws, art, target


class PythonComplexityTests(unittest.TestCase):
    def test_straight_line_function_scores_base_cc_and_zero_cognitive(self) -> None:
        source = "def greet(name):\n    return f'hi {name}'\n"
        fn = _fn_map(py_cc.analyze_python_source(source))["greet"]
        self.assertEqual((fn.cyclomatic, fn.cognitive), (1, 0))

    def test_branches_loops_boolops_and_comprehensions(self) -> None:
        source = (
            "def f(items, flag):\n"
            "    out = [x for x in items if x > 0]\n"
            "    if flag and len(out) > 1 or len(out) == 3:\n"
            "        for x in out:\n"
            "            if x % 2 == 0:\n"
            "                return x\n"
            "    return 0\n"
        )
        fn = _fn_map(py_cc.analyze_python_source(source))["f"]
        self.assertEqual(fn.cyclomatic, 8)
        self.assertGreater(fn.cognitive or 0, 5)

    def test_match_skips_wildcard_case_for_cyclomatic(self) -> None:
        source = (
            "def f(x):\n"
            "    match x:\n"
            "        case 1:\n"
            "            return 'one'\n"
            "        case _:\n"
            "            return 'other'\n"
        )
        fn = _fn_map(py_cc.analyze_python_source(source))["f"]
        self.assertEqual(fn.cyclomatic, 2)

    def test_nested_function_scored_independently(self) -> None:
        source = (
            "def outer(flag):\n"
            "    def inner(x):\n"
            "        if x:\n"
            "            return 1\n"
            "        return 0\n"
            "    return inner(flag)\n"
        )
        fns = _fn_map(py_cc.analyze_python_source(source))
        self.assertEqual(fns["outer"].cyclomatic, 1)
        self.assertEqual(fns["outer.inner"].cyclomatic, 2)

    def test_cognitive_penalizes_nesting_more_than_flat_elif(self) -> None:
        nested = (
            "def nested(a, b, c):\n"
            "    if a:\n"
            "        if b:\n"
            "            if c:\n"
            "                return 1\n"
            "    return 0\n"
        )
        flat = (
            "def flat(a, b, c):\n"
            "    if a:\n"
            "        return 1\n"
            "    elif b:\n"
            "        return 2\n"
            "    elif c:\n"
            "        return 3\n"
            "    return 0\n"
        )
        nested_cog = _fn_map(py_cc.analyze_python_source(nested))["nested"].cognitive
        flat_cog = _fn_map(py_cc.analyze_python_source(flat))["flat"].cognitive
        self.assertEqual(nested_cog, 6)
        self.assertEqual(flat_cog, 3)

    def test_syntax_error_returns_none(self) -> None:
        self.assertIsNone(py_cc.analyze_python_source("def broken(:\n"))


class SwiftComplexityTests(unittest.TestCase):
    def test_parse_swiftlint_output_converts_zero_based_to_one_based(self) -> None:
        source = (
            "struct Service {\n"
            "    func handle(x: Int) -> Int {\n"
            "        if x > 0 { return 1 }\n"
            "        return 0\n"
            "    }\n"
            "}\n"
        )
        raw = json.dumps(
            [{"line": 2, "reason": "Function should have complexity 0 or less; currently complexity is 1"}]
        )
        metrics = sw_cc.parse_swiftlint_output(raw, source)
        self.assertEqual(metrics.total_cyclomatic, 2)
        self.assertEqual(metrics.functions[0].name, "Service.handle")
        self.assertEqual(metrics.functions[0].cyclomatic, 2)

    def test_analyze_swift_fails_open_when_binary_missing(self) -> None:
        result = sw_cc.analyze_swift_source("func f() {}\n", binary_resolver=lambda: None)
        self.assertIsNone(result)

    def test_analyze_swift_fails_open_on_invalid_json(self) -> None:
        def fake_runner(*_args: object, **_kwargs: object) -> SimpleNamespace:
            return SimpleNamespace(returncode=1, stdout="not-json", stderr="crash")

        result = sw_cc.analyze_swift_source(
            "func f() {}\n", binary_resolver=lambda: "/usr/bin/swiftlint", runner=fake_runner
        )
        self.assertIsNone(result)


class SuppressionCheckTests(unittest.TestCase):
    def test_python_detects_added_noqa_and_ignores_string_literals(self) -> None:
        src = (
            'TEXT = "# noqa: C901"\n'
            "def f():  # noqa: C901\n"
            "    return TEXT\n"
        )
        diff = "@@ -1,0 +2,1 @@\n+def f():  # noqa: C901\n"
        hits = supp.find_added_suppressions(diff, src, "python")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].line, 2)

    def test_python_detects_bare_noqa_and_complexipy_on_untracked(self) -> None:
        src = "def a():  # noqa\n    pass\ndef b():  # complexipy: ignore\n    pass\n"
        hits = supp.find_added_suppressions(None, src, "python")
        self.assertEqual([h.line for h in hits], [1, 3])

    def test_python_ignores_untouched_suppression_lines(self) -> None:
        src = "def old():  # noqa: C901\n    return 1\n"
        diff = "@@ -2,1 +2,1 @@\n-    return 0\n+    return 1\n"
        self.assertEqual(supp.find_added_suppressions(diff, src, "python"), ())

    def test_swift_detects_disable_in_comment_and_ignores_string(self) -> None:
        src = (
            'let msg = "// swiftlint:disable:next cyclomatic_complexity"\n'
            "// swiftlint:disable:next cyclomatic_complexity\n"
            "func f() {}\n"
        )
        diff = "@@ -1,0 +2,1 @@\n+// swiftlint:disable:next cyclomatic_complexity\n"
        hits = supp.find_added_suppressions(diff, src, "swift")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].line, 2)

    def test_swift_detects_disable_all_in_block_comment(self) -> None:
        src = "/* swiftlint:disable all */\nfunc f() {}\n"
        hits = supp.find_added_suppressions(None, src, "swift")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].line, 1)


class PolicyEvaluationTests(unittest.TestCase):
    def test_new_prod_function_above_ceiling_fails(self) -> None:
        policy = models.ComplexityPolicy()
        res = models.evaluate_file_complexity("src/app.py", _make_metrics("f", 9, 4), None, (), (), policy)
        self.assertFalse(res.is_test)
        self.assertEqual([v.kind for v in res.violations], ["ceiling"])

    def test_test_file_uses_stricter_ceiling(self) -> None:
        policy = models.ComplexityPolicy()
        res = models.evaluate_file_complexity("tests/test_app.py", _make_metrics("t", 4, 2), None, (), (), policy)
        self.assertTrue(res.is_test)
        self.assertEqual([v.kind for v in res.violations], ["ceiling"])

    def test_untouched_legacy_function_above_ceiling_passes(self) -> None:
        policy = models.ComplexityPolicy()
        legacy = _make_metrics("legacy", 12, 20)
        res = models.evaluate_file_complexity("src/app.py", legacy, legacy, (), (), policy)
        self.assertEqual(res.violations, ())

    def test_ratchet_blocks_increase_at_or_above_floor(self) -> None:
        policy = models.ComplexityPolicy()
        res = models.evaluate_file_complexity(
            "src/app.py", _make_metrics("f", 6, 4), _make_metrics("f", 5, 4), (), (), policy
        )
        self.assertEqual([v.kind for v in res.violations], ["ratchet"])

    def test_allows_increase_below_ratchet_floor_within_ceiling(self) -> None:
        policy = models.ComplexityPolicy()
        res = models.evaluate_file_complexity(
            "src/app.py", _make_metrics("f", 4, 3), _make_metrics("f", 2, 1), (), (), policy
        )
        self.assertEqual(res.violations, ())

    def test_cognitive_ratchet_blocks_increase_at_or_above_floor(self) -> None:
        policy = models.ComplexityPolicy()
        res = models.evaluate_file_complexity(
            "src/app.py", _make_metrics("f", 4, 10), _make_metrics("f", 4, 8), (), (), policy
        )
        self.assertEqual([v.kind for v in res.violations], ["ratchet"])
        self.assertIn("cognitive", res.violations[0].message)

    def test_load_policy_supports_overrides_and_disable(self) -> None:
        cfg = {"complexity_guard": {"enabled": False, "prod_max_cc": 12}}
        policy = models.load_policy(cfg)
        self.assertFalse(policy.enabled)
        self.assertEqual(policy.prod_max_cc, 12)


class RuffRunnerTests(unittest.TestCase):
    def test_fails_open_when_ruff_missing(self) -> None:
        res = ruff_runner.run_ruff_complexity(
            "def f(): pass\n", None, "a.py", Path("."), max_cc=8, binary_resolver=lambda: None
        )
        self.assertEqual(res, ())

    def test_reports_new_diagnostics_and_filters_baseline(self) -> None:
        old_diag = {"code": "PLR0912", "message": "Too many branches", "location": {"row": 1}}
        new_diag = {"code": "PLR0915", "message": "Too many statements", "location": {"row": 10}}

        def fake_runner(_cmd: object, **kwargs: object) -> SimpleNamespace:
            payload = [old_diag] if kwargs["input"] == "old" else [old_diag, new_diag]
            return SimpleNamespace(returncode=1, stdout=json.dumps(payload), stderr="")

        res = ruff_runner.run_ruff_complexity(
            "new", "old", "a.py", Path("."), max_cc=8,
            binary_resolver=lambda: "/opt/homebrew/bin/ruff", runner=fake_runner,
        )
        self.assertEqual([(v.symbol, v.line) for v in res], [("PLR0915", 10)])


class HookLifecycleTests(unittest.TestCase):
    def test_skips_unsupported_extension_and_errored_call(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws, art, txt = _setup_workspace_file(tmp, "note.txt", "hi\n")
            py = ws / "app.py"
            py.write_text("x = 1\n", encoding="utf-8")
            calls: list[Path] = []
            checker = lambda p, _w: (calls.append(p), _make_clean())[1]  # noqa: E731
            self.assertEqual(
                hook.handle_hook_event(_post_tool_payload(ws, art, txt), check_file_fn=checker), {}
            )
            self.assertEqual(
                hook.handle_hook_event(
                    _post_tool_payload(ws, art, py, error="boom"), check_file_fn=checker
                ),
                {},
            )
            self.assertEqual(calls, [])

    def test_skips_artifacts_and_external_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws, art, _ = _setup_workspace_file(tmp, "ok.py", "x = 1\n")
            art_py = art / "scratch.py"
            art_py.write_text("x = 1\n", encoding="utf-8")
            ext_py = Path(tmp) / "outside.py"
            ext_py.write_text("x = 1\n", encoding="utf-8")
            checker = lambda _p, _w: _make_violation()  # noqa: E731
            self.assertEqual(
                hook.handle_hook_event(_post_tool_payload(ws, art, art_py), check_file_fn=checker),
                {},
            )
            self.assertEqual(
                hook.handle_hook_event(_post_tool_payload(ws, art, ext_py), check_file_fn=checker),
                {},
            )

    def test_post_tool_reports_violation_and_fix_clears_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws, art, py = _setup_workspace_file(tmp, "app.py", "def run(): pass\n")
            state = art / "scratch" / hook.STATE_FILENAME
            res_fail = hook.handle_hook_event(
                _post_tool_payload(ws, art, "app.py", arg_key="TargetFile"),
                check_file_fn=lambda _p, _w: _make_violation(),
            )
            self.assertIn("too complex", res_fail["overwriteResult"])
            self.assertTrue(state.is_file())
            res_ok = hook.handle_hook_event(
                _post_tool_payload(ws, art, py),
                check_file_fn=lambda _p, _w: _make_clean(),
            )
            self.assertEqual(res_ok, {})
            self.assertFalse(state.exists())

    def test_stop_continues_when_violation_persists_and_clears_when_fixed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws, art, py = _setup_workspace_file(tmp, "app.py", "def run(): pass\n")
            hook.handle_hook_event(
                _post_tool_payload(ws, art, py),
                check_file_fn=lambda _p, _w: _make_violation(),
            )
            res = hook.handle_hook_event(
                _stop_payload(art), check_file_fn=lambda _p, _w: _make_violation()
            )
            self.assertEqual(res["decision"], "continue")
            self.assertIn("app.py", res["reason"])
            cleared = hook.handle_hook_event(
                _stop_payload(art), check_file_fn=lambda _p, _w: _make_clean()
            )
            self.assertEqual(cleared, {})

    def test_stop_respects_user_canceled_and_continuation_active(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws, art, py = _setup_workspace_file(tmp, "app.py", "def run(): pass\n")
            hook.handle_hook_event(
                _post_tool_payload(ws, art, py),
                check_file_fn=lambda _p, _w: _make_violation(),
            )
            checker = lambda _p, _w: _make_violation()  # noqa: E731
            self.assertEqual(
                hook.handle_hook_event(_stop_payload(art, reason="USER_CANCELED"), check_file_fn=checker),
                {},
            )
            self.assertEqual(
                hook.handle_hook_event(
                    _stop_payload(art, continuation_active=True), check_file_fn=checker
                ),
                {},
            )

    def test_malformed_stdin_fails_open(self) -> None:
        out = io.StringIO()
        rc = hook.main([], io.StringIO("{not json"), out)
        self.assertEqual((rc, json.loads(out.getvalue())), (0, {}))

    def test_isolated_subprocess_blocks_violation_without_pycache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            isolated = root / "plugin"
            shutil.copytree(PLUGIN_ROOT, isolated, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            ws, art, py = _setup_workspace_file(
                str(root / "case"), "bad.py", "def f():  # noqa: C901\n    return 1\n"
            )
            proc = _run_hook_subprocess(isolated, _post_tool_payload(ws, art, py))
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            self.assertIn("inline suppression", json.loads(proc.stdout)["overwriteResult"])
            self.assertEqual(list(isolated.rglob("__pycache__")), [])

    def test_executable_script_and_hooks_config_valid(self) -> None:
        script = SCRIPTS_DIR / "complexity_guard_hook.py"
        self.assertEqual(script.read_text(encoding="utf-8").splitlines()[0], "#!/usr/bin/env python3")
        self.assertEqual(stat.S_IMODE(os.stat(script).st_mode) & 0o111, 0o111)
        hooks = json.loads((PLUGIN_ROOT / "hooks.json").read_text(encoding="utf-8"))
        self.assertEqual(
            hooks["complexity-guard"]["Stop"][0]["command"],
            "python3 -B ./scripts/complexity_guard_hook.py",
        )
        dogfood = json.loads((REPO_ROOT / ".agents" / "plugins.json").read_text(encoding="utf-8"))
        self.assertIn("complexity-guard", dogfood["entries"][0]["include_only"])


if __name__ == "__main__":
    unittest.main()
