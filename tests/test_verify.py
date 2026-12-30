"""Single-behavior unit tests for scripts/verify.py."""

from __future__ import annotations

from collections.abc import Callable, Sequence
import contextlib
import importlib.util
import io
from pathlib import Path
import subprocess
import sys
import tempfile
from types import ModuleType
import unittest


VERIFY_PATH = Path(__file__).resolve().parents[1] / "scripts" / "verify.py"


def _load_verify_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("agent_kit_verify_script", VERIFY_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load {VERIFY_PATH}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


verify = _load_verify_module()


def _completed(
    cmd: Sequence[str],
    *,
    code: int = 0,
    stdout: str = "",
    stderr: str = "",
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(list(cmd), code, stdout, stderr)


def _fake_which(name: str) -> str:
    return f"/bin/{name}"


def _const_runner(
    *, code: int = 0, stdout: str = "", stderr: str = ""
) -> Callable[[Sequence[str], Path], subprocess.CompletedProcess[str]]:
    def _run(cmd: Sequence[str], _cwd: Path) -> subprocess.CompletedProcess[str]:
        return _completed(cmd, code=code, stdout=stdout, stderr=stderr)

    return _run


def _step_map(repo_root: Path, *, verbose: bool = False) -> dict[str, list[str]]:
    steps = verify.build_steps(
        repo_root,
        verbose=verbose,
        which=_fake_which,
        python_exe="/bin/python3",
    )
    return dict(steps)


class VerifyScriptTests(unittest.TestCase):
    def test_run_step_quiet_prints_ok_and_hides_passing_output(self) -> None:
        stdout_buf = io.StringIO()
        stderr_buf = io.StringIO()
        with contextlib.redirect_stdout(stdout_buf), contextlib.redirect_stderr(stderr_buf):
            proc = verify.run_step(
                "Sample check",
                ["echo", "hi"],
                verbose=False,
                runner=_const_runner(stdout="noisy details\n"),
            )
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(stdout_buf.getvalue(), "OK: Sample check\n")
        self.assertEqual(stderr_buf.getvalue(), "")

    def test_run_step_verbose_prints_captured_output_and_ok(self) -> None:
        stdout_buf = io.StringIO()
        with contextlib.redirect_stdout(stdout_buf):
            verify.run_step(
                "Sample check",
                ["echo", "hi"],
                verbose=True,
                runner=_const_runner(stdout="detail line\n"),
            )
        self.assertEqual(stdout_buf.getvalue(), "detail line\nOK: Sample check\n")

    def test_run_step_failure_writes_fail_and_output_to_stderr(self) -> None:
        stdout_buf = io.StringIO()
        stderr_buf = io.StringIO()
        with contextlib.redirect_stdout(stdout_buf), contextlib.redirect_stderr(stderr_buf):
            proc = verify.run_step(
                "Broken check",
                ["false"],
                verbose=False,
                runner=_const_runner(code=3, stdout="out", stderr="err"),
            )
        self.assertEqual(proc.returncode, 3)
        self.assertEqual(stdout_buf.getvalue(), "")
        self.assertEqual(stderr_buf.getvalue(), "FAIL: Broken check (exit 3)\nout\nerr\n")

    def test_build_steps_omits_unittest_verbose_flag_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            steps = _step_map(Path(tmp), verbose=False)
        self.assertNotIn("-v", steps["Python unit tests"])

    def test_build_steps_adds_unittest_verbose_flag_when_verbose(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            steps = _step_map(Path(tmp), verbose=True)
        self.assertEqual(steps["Python unit tests"][-1], "-v")

    def test_build_steps_discovers_only_valid_plugin_directories(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            valid = root / "plugins" / "beta"
            valid.mkdir(parents=True)
            (valid / "plugin.json").write_text("{}", encoding="utf-8")
            (root / "plugins" / "alpha-no-manifest").mkdir(parents=True)
            (root / "plugins" / "notes.txt").write_text("ignore", encoding="utf-8")
            steps = _step_map(root)
        plugin_labels = [k for k in steps if k.startswith("Antigravity plugin validation")]
        self.assertEqual(plugin_labels, ["Antigravity plugin validation (beta)"])

    def test_main_short_circuits_on_first_failure(self) -> None:
        seen: list[list[str]] = []

        def fake_runner(cmd: Sequence[str], _cwd: Path) -> subprocess.CompletedProcess[str]:
            seen.append(list(cmd))
            return _completed(cmd, code=2, stderr="ruff error")

        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            code = verify.main(
                [],
                runner=fake_runner,
                which=_fake_which,
                repo_root=Path(tmp),
            )
        self.assertEqual(code, 2)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0], ["/bin/ruff", "check", "."])

    def test_main_rejects_zero_executed_unit_tests(self) -> None:
        def fake_runner(cmd: Sequence[str], _cwd: Path) -> subprocess.CompletedProcess[str]:
            output = "Ran 0 tests in 0.000s\n\nOK\n" if "unittest" in cmd else ""
            return _completed(cmd, stderr=output)

        err_buf = io.StringIO()
        with (
            tempfile.TemporaryDirectory() as tmp,
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(err_buf),
        ):
            code = verify.main(
                [],
                runner=fake_runner,
                which=_fake_which,
                repo_root=Path(tmp),
            )
        self.assertEqual(code, 1)
        self.assertIn("unittest executed 0 tests", err_buf.getvalue())

    def test_main_succeeds_with_quiet_ok_summary(self) -> None:
        out_buf = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(out_buf):
            code = verify.main(
                [],
                runner=_const_runner(stdout="passing noise"),
                which=_fake_which,
                repo_root=Path(tmp),
            )
        lines = out_buf.getvalue().splitlines()
        self.assertEqual(code, 0)
        self.assertNotIn("passing noise", out_buf.getvalue())
        self.assertEqual(lines[-1], "All agent-kit verification checks passed.")
        self.assertTrue(all(line.startswith("OK: ") for line in lines[:-1]))


if __name__ == "__main__":
    unittest.main()
