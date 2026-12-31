"""Focused unit tests for templates/python-verify.py."""

from __future__ import annotations

from collections.abc import Callable, Sequence
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_PATH = REPO_ROOT / "templates" / "python-verify.py"

_SPEC = importlib.util.spec_from_file_location("python_verify_template", TEMPLATE_PATH)
assert _SPEC is not None and _SPEC.loader is not None
python_verify = importlib.util.module_from_spec(_SPEC)
sys.modules["python_verify_template"] = python_verify
_SPEC.loader.exec_module(python_verify)


def _proc(
    cmd: Sequence[str], *, returncode: int = 0, stdout: str = "", stderr: str = ""
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(list(cmd), returncode, stdout, stderr)


def _make_which(mapping: dict[str, str]) -> Callable[[str], str | None]:
    def _which(name: str) -> str | None:
        return mapping.get(name)

    return _which


def _const_runner(
    *, returncode: int = 0, stdout: str = "", stderr: str = ""
) -> Callable[[Sequence[str], Path], subprocess.CompletedProcess[str]]:
    def _run(cmd: Sequence[str], _cwd: Path) -> subprocess.CompletedProcess[str]:
        return _proc(cmd, returncode=returncode, stdout=stdout, stderr=stderr)

    return _run


def _fake_config(root: Path, *, fast: bool = False) -> object:
    return python_verify.parse_args(
        ["--fast"] if fast else [],
        env={},
        repo_root=root,
    )


class PythonVerifyArgsAndCommandsTests(unittest.TestCase):
    def test_template_script_is_executable(self) -> None:
        self.assertTrue(os.access(TEMPLATE_PATH, os.X_OK))

    def test_allow_protected_without_mode_exits_two(self) -> None:
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as ctx:
            python_verify.parse_args(
                ["--allow-protected", "tests/specs/a.feature"],
                env={},
                repo_root=REPO_ROOT,
            )
        self.assertEqual(ctx.exception.code, 2)
        self.assertIn("--allow-protected requires --mode", err.getvalue())

    def test_build_test_command_pytest_supports_target_shorthand_and_filter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests" / "unit").mkdir(parents=True)
            kind, cmd = python_verify.build_test_command(
                root,
                fast=True,
                target="unit",
                test_filter="policy",
                which=_make_which({"pytest": "/usr/bin/pytest"}),
            )
        self.assertEqual(kind, "pytest")
        self.assertEqual(cmd, ["/usr/bin/pytest", "-q", "tests/unit", "-k", "policy"])

    def test_build_test_command_pytest_fast_ignores_e2e_without_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests" / "e2e").mkdir(parents=True)
            kind, cmd = python_verify.build_test_command(
                root,
                fast=True,
                target=None,
                test_filter=None,
                which=_make_which({"pytest": "/usr/bin/pytest"}),
            )
        self.assertEqual(kind, "pytest")
        self.assertEqual(cmd, ["/usr/bin/pytest", "-q", "--ignore=tests/e2e"])

    def test_build_test_command_falls_back_to_unittest_discover(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            kind, cmd = python_verify.build_test_command(
                root,
                fast=False,
                target=None,
                test_filter="login",
                which=_make_which({}),
                python_exe="/usr/bin/python3",
            )
        self.assertEqual(kind, "unittest")
        self.assertEqual(
            cmd,
            ["/usr/bin/python3", "-B", "-m", "unittest", "discover", "-s", "tests", "-k", "login"],
        )

    def test_run_python_tests_fails_on_zero_pytest_or_unittest_tests(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = _fake_config(root)
            err_pytest = io.StringIO()
            with contextlib.redirect_stderr(err_pytest):
                code_pytest = python_verify.run_python_tests(
                    cfg,
                    which=_make_which({"pytest": "pytest"}),
                    runner=_const_runner(returncode=5, stdout="no tests ran"),
                )
            self.assertEqual(code_pytest, 5)
            self.assertIn("pytest executed 0 tests", err_pytest.getvalue())

            err_unit = io.StringIO()
            with contextlib.redirect_stderr(err_unit):
                code_unit = python_verify.run_python_tests(
                    cfg,
                    which=_make_which({}),
                    runner=_const_runner(returncode=0, stderr="Ran 0 tests in 0.000s"),
                )
            self.assertEqual(code_unit, 1)
            self.assertIn("unittest executed 0 tests", err_unit.getvalue())


class PythonVerifyRunnerTests(unittest.TestCase):
    def test_verify_project_paths_checks_configured_directories(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".agents").mkdir()
            (root / "tests" / "specs").mkdir(parents=True)
            (root / ".agents" / "project.json").write_text(
                json.dumps({"specs_dir": "tests/specs"}), encoding="utf-8"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(python_verify.verify_project_paths(root), 0)

            (root / ".agents" / "project.json").write_text(
                json.dumps({"specs_dir": "tests/missing"}), encoding="utf-8"
            )
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(python_verify.verify_project_paths(root), 1)
            self.assertIn("tests/missing", err.getvalue())

    def test_main_runs_expected_pipeline_order_and_mode_env(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plugins = root / "plugins"
            plugins.mkdir()
            layer_script = plugins / "check_layer_diff.py"
            comp_script = plugins / "complexity_guard_hook.py"
            static_script = plugins / "static_guard_hook.py"
            for script in (layer_script, comp_script, static_script):
                script.write_text("", encoding="utf-8")

            calls: list[list[str]] = []

            def fake_runner(cmd: Sequence[str], _cwd: Path) -> subprocess.CompletedProcess[str]:
                calls.append(list(cmd))
                return _proc(cmd, stdout="1 passed")

            env = {
                "ATDD_MODE": "vertical",
                "LAYER_DIFF_GATE": str(layer_script),
                "COMPLEXITY_GUARD": str(comp_script),
                "STATIC_GUARD": str(static_script),
            }
            which = _make_which(
                {
                    "ruff": "ruff",
                    "pyright": "pyright",
                    "markdownlint-cli2": "markdownlint-cli2",
                    "pytest": "pytest",
                }
            )
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = python_verify.main(
                    ["--allow-protected", "tests/specs/s.feature"],
                    runner=fake_runner,
                    which=which,
                    env=env,
                    repo_root=root,
                )
        self.assertEqual(code, 0)
        self.assertEqual(calls[0], ["ruff", "check", "."])
        self.assertEqual(calls[1], ["pyright"])
        self.assertEqual(calls[2], ["markdownlint-cli2", "**/*.md"])
        self.assertIn("--mode", calls[3])
        self.assertIn("vertical", calls[3])
        self.assertIn("--allow-protected", calls[3])
        self.assertIn("--check-changed", calls[4])
        self.assertIn("--check-changed", calls[5])
        self.assertIn("--check-import-boundaries", calls[6])
        self.assertEqual(calls[7], ["pytest", "-q"])

    def test_main_skips_pyright_in_fast_mode_and_missing_plugins(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            calls: list[list[str]] = []

            def fake_runner(cmd: Sequence[str], _cwd: Path) -> subprocess.CompletedProcess[str]:
                calls.append(list(cmd))
                return _proc(cmd, stdout="1 passed")

            env = {
                "LAYER_DIFF_GATE": str(root / "missing_layer.py"),
                "COMPLEXITY_GUARD": str(root / "missing_comp.py"),
                "STATIC_GUARD": str(root / "missing_static.py"),
            }
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = python_verify.main(
                    ["--fast"],
                    runner=fake_runner,
                    which=_make_which({"ruff": "ruff", "pyright": "pyright", "pytest": "pytest"}),
                    env=env,
                    repo_root=root,
                )
        self.assertEqual(code, 0)
        flat = [" ".join(c) for c in calls]
        self.assertFalse(any("pyright" in item for item in flat))
        self.assertIn("SKIP: complexity guard", out.getvalue())
        self.assertIn("SKIP: static guard (import boundaries)", out.getvalue())


def _make_venv_tool(root: Path, name: str) -> Path:
    tool = root / ".venv" / "bin" / name
    tool.parent.mkdir(parents=True, exist_ok=True)
    tool.write_text("#!/bin/sh\n", encoding="utf-8")
    tool.chmod(0o755)
    return tool


def _run_main_capturing(
    root: Path,
    args: list[str],
    *,
    which: Callable[[str], str | None],
) -> tuple[int, list[list[str]], str]:
    calls: list[list[str]] = []

    def fake_runner(cmd: Sequence[str], _cwd: Path) -> subprocess.CompletedProcess[str]:
        calls.append(list(cmd))
        return _proc(cmd, stdout="1 passed")

    env = {
        "LAYER_DIFF_GATE": str(root / "missing_layer.py"),
        "COMPLEXITY_GUARD": str(root / "missing_comp.py"),
        "STATIC_GUARD": str(root / "missing_static.py"),
    }
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = python_verify.main(args, runner=fake_runner, which=which, env=env, repo_root=root)
    return code, calls, out.getvalue()


class PythonVerifyVenvAndPylintTests(unittest.TestCase):
    def test_main_prefers_venv_bin_tools_over_which(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_text("[tool.pylint.main]\n", encoding="utf-8")
            venv_ruff = _make_venv_tool(root, "ruff")
            venv_pyright = _make_venv_tool(root, "pyright")
            venv_pylint = _make_venv_tool(root, "pylint")
            venv_pytest = _make_venv_tool(root, "pytest")
            which = _make_which({n: f"/global/{n}" for n in ("ruff", "pyright", "pylint", "pytest")})
            code, calls, _ = _run_main_capturing(root, [], which=which)
        self.assertEqual(code, 0)
        self.assertEqual([c[0] for c in calls[:3]], [str(venv_ruff), str(venv_pyright), str(venv_pylint)])
        self.assertEqual(calls[-1][0], str(venv_pytest))

    def test_main_runs_pylint_on_src_when_configured_and_src_exists(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            (root / "pyproject.toml").write_text("[tool.pylint.main]\n", encoding="utf-8")
            code, calls, _ = _run_main_capturing(root, [], which=_make_which({"pylint": "pylint", "pytest": "pytest"}))
        self.assertEqual(code, 0)
        self.assertIn(["pylint", "--recursive=y", "src"], calls)

    def test_main_runs_pylint_on_dot_when_configured_without_src(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_text("[tool.pylint]\nmax-line-length = 100\n", encoding="utf-8")
            code, calls, _ = _run_main_capturing(root, [], which=_make_which({"pylint": "pylint", "pytest": "pytest"}))
        self.assertEqual(code, 0)
        self.assertIn(["pylint", "--recursive=y", "."], calls)

    def test_main_omits_pylint_when_not_configured_in_pyproject(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_text("[tool.ruff]\nline-length = 100\n", encoding="utf-8")
            code, calls, out = _run_main_capturing(root, [], which=_make_which({"pylint": "pylint", "pytest": "pytest"}))
        self.assertEqual(code, 0)
        self.assertFalse(any(c[0] == "pylint" for c in calls))
        self.assertNotIn("pylint", out)

    def test_main_fast_skips_configured_pylint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_text("[tool.pylint.main]\n", encoding="utf-8")
            code, calls, _ = _run_main_capturing(root, ["--fast"], which=_make_which({"pylint": "pylint", "pytest": "pytest"}))
        self.assertEqual(code, 0)
        self.assertFalse(any(c[0] == "pylint" for c in calls))

    def test_main_prints_skip_when_configured_pylint_is_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_text("[tool.pylint.main]\n", encoding="utf-8")
            code, _, out = _run_main_capturing(root, [], which=_make_which({"pytest": "pytest"}))
        self.assertEqual(code, 0)
        self.assertIn("SKIP: pylint (not installed)", out)


if __name__ == "__main__":
    unittest.main()
