"""Focused unit tests for .venv/bin resolution in complexity-guard ruff_runner."""

from __future__ import annotations

from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

import ruff_runner


def _make_tool(path: Path, *, executable: bool = True) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n", encoding="utf-8")
    path.chmod(0o755 if executable else 0o644)
    return path


class RuffRunnerVenvTests(unittest.TestCase):
    def test_resolve_ruff_binary_prefers_executable_venv_bin(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            venv_ruff = _make_tool(ws / ".venv" / "bin" / "ruff")
            self.assertEqual(ruff_runner.resolve_ruff_binary(ws), str(venv_ruff))

    def test_resolve_ruff_binary_ignores_non_executable_venv_bin(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            _make_tool(ws / ".venv" / "bin" / "ruff", executable=False)
            fallback = _make_tool(ws / "hb" / "ruff")
            orig_which = ruff_runner.shutil.which

            def _no_which(*_args: object, **_kwargs: object) -> None:
                return None

            ruff_runner.shutil.which = _no_which
            try:
                self.assertEqual(ruff_runner.resolve_ruff_binary(ws, fallback), str(fallback))
            finally:
                ruff_runner.shutil.which = orig_which

    def test_run_ruff_complexity_uses_venv_ruff_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            venv_ruff = _make_tool(ws / ".venv" / "bin" / "ruff")
            invoked: list[str] = []

            def fake_run(cmd: list[str], **_kwargs: object) -> SimpleNamespace:
                invoked.append(cmd[0])
                return SimpleNamespace(returncode=0, stdout="[]", stderr="")

            ruff_runner.run_ruff_complexity(
                "def f() -> None:\n    pass\n", None, "app.py", ws, max_cc=8, runner=fake_run
            )
            self.assertEqual(invoked, [str(venv_ruff)])


if __name__ == "__main__":
    unittest.main()
