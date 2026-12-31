"""Unit tests for lib/agent_kit_common.py."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import agent_kit_common as common


REPO_ROOT = Path(__file__).resolve().parents[1]


class AgentKitCommonTests(unittest.TestCase):
    def test_bootstrap_lib_path_resolves_repo_root(self) -> None:
        fake_script = REPO_ROOT / "skills" / "git-commit" / "scripts" / "git_commit.py"
        found_root = common.bootstrap_lib_path(str(fake_script))
        self.assertEqual(found_root, REPO_ROOT)

    def test_resolve_git_binary_prefers_executable_homebrew_git(self) -> None:
        self.assertEqual(
            common.resolve_git_binary(Path("/tmp/nonexistent-hb-git")), "git"
        )
        with tempfile.TemporaryDirectory() as tmp:
            hb_git = Path(tmp) / "git"
            hb_git.write_text("#!/bin/sh\n", encoding="utf-8")
            hb_git.chmod(0o644)
            self.assertEqual(common.resolve_git_binary(hb_git), "git")
            hb_git.chmod(0o755)
            self.assertEqual(common.resolve_git_binary(hb_git), str(hb_git))

    def test_to_file_uri_encodes_spaces_and_at_sign(self) -> None:
        path = Path(
            "/Users/example/GoogleDrive-ole@example.com/My Drive/atdd-todo.md"
        )
        self.assertEqual(
            common.to_file_uri(path),
            "file:///Users/example/GoogleDrive-ole%40example.com/My%20Drive/atdd-todo.md",
        )

    def test_load_repo_config_missing_valid_and_invalid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self.assertEqual(common.load_repo_config(repo), {})

            cfg_file = repo / ".agents" / "project.json"
            cfg_file.parent.mkdir(parents=True)
            cfg_file.write_text(json.dumps({"docs_dir": "/tmp/atdd"}), encoding="utf-8")
            self.assertEqual(common.load_repo_config(repo), {"docs_dir": "/tmp/atdd"})

            cfg_file.write_text("{bad json", encoding="utf-8")
            with self.assertRaises(ValueError):
                common.load_repo_config(repo)

            cfg_file.write_text("[]", encoding="utf-8")
            with self.assertRaises(ValueError):
                common.load_repo_config(repo)

    def test_resolve_todo_filename_defaults_overrides_and_validation(self) -> None:
        self.assertEqual(common.resolve_todo_filename(None), "todo.md")
        self.assertEqual(common.resolve_todo_filename({}), "todo.md")
        self.assertEqual(
            common.resolve_todo_filename({"todo_file": "agent-kit-todo.md"}),
            "agent-kit-todo.md",
        )
        self.assertEqual(
            common.resolve_todo_filename(
                {"todo_file": "agent-kit-todo.md"}, override="custom.md"
            ),
            "custom.md",
        )
        for bad_cfg in ({"todo_file": ""}, {"todo_file": 123}, {"todo_file": "../a.md"}):
            with self.assertRaises(ValueError):
                common.resolve_todo_filename(bad_cfg)
        for bad in ("", "sub/todo.md", "sub\\todo.md", "..todo.md", ".hidden.md", "todo.txt"):
            with self.assertRaises(ValueError):
                common.resolve_todo_filename(override=bad)

    def test_resolve_drive_folders_precedence_and_git_email_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cli_dir = root / "cli"
            env_dir = root / "env"
            cfg_dir = root / "cfg"
            glob_dir = root / "glob"
            for d in (cli_dir, env_dir, cfg_dir, glob_dir):
                d.mkdir()

            repo = root / "repo"
            (repo / ".agents").mkdir(parents=True)
            (repo / ".agents" / "project.json").write_text(
                json.dumps({"docs_dir": str(cfg_dir)}), encoding="utf-8"
            )

            # 1. --drive-dir wins
            self.assertEqual(
                common.resolve_drive_folders(
                    str(glob_dir),
                    drive_dir=cli_dir,
                    repo_root=repo,
                    env={"PROJECT_DOCS_DIR": str(env_dir)},
                ),
                [cli_dir],
            )
            # 2. PROJECT_DOCS_DIR wins over repo config
            self.assertEqual(
                common.resolve_drive_folders(
                    str(glob_dir),
                    repo_root=repo,
                    env={"PROJECT_DOCS_DIR": str(env_dir)},
                ),
                [env_dir],
            )
            # 3. .agents/project.json docs_dir wins over default glob
            self.assertEqual(
                common.resolve_drive_folders(
                    str(glob_dir), repo_root=repo, env={}
                ),
                [cfg_dir],
            )

            # 3b. drive_glob=None without docs_dir returns empty list
            self.assertEqual(
                common.resolve_drive_folders(
                    None, repo_root=root, repo_config={}, env={}
                ),
                [],
            )

            # 4. Fallback to default glob with git user.email when glob returns empty
            drive_email_dir = (
                root / "GoogleDrive-user@example.com" / "My Drive" / "ATDD"
            )
            drive_email_dir.mkdir(parents=True)
            drive_glob = str(root / "GoogleDrive-*" / "My Drive" / "ATDD")
            calls: list[list[str]] = []

            def fake_git(args: list[str], cwd: Path) -> tuple[int, str, str]:
                calls.append(args)
                return (0, "user@example.com", "")

            folders = common.resolve_drive_folders(
                drive_glob,
                repo_root=root,
                repo_config={},
                git_runner=fake_git,
                env={},
                glob_fn=lambda _: [],
            )
            self.assertEqual(calls, [["config", "user.email"]])
            self.assertEqual(folders, [drive_email_dir])

    def test_resolve_markdownlint_binary_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_bin = Path(tmp) / "markdownlint-cli2"
            fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
            fake_bin.chmod(0o755)
            orig_which = common.shutil.which

            def _no_which(*_args: object, **_kwargs: object) -> None:
                return None

            common.shutil.which = _no_which
            try:
                self.assertEqual(
                    common.resolve_markdownlint_binary(fake_bin), str(fake_bin)
                )
                fake_bin.chmod(0o644)
                self.assertIsNone(common.resolve_markdownlint_binary(fake_bin))
            finally:
                common.shutil.which = orig_which

    def test_plugin_common_lib_matches_root_lib(self) -> None:
        root_lib = (REPO_ROOT / "lib" / "agent_kit_common.py").read_bytes()
        plugin_libs = sorted((REPO_ROOT / "plugins").glob("*/lib/agent_kit_common.py"))
        self.assertGreaterEqual(len(plugin_libs), 2)
        for plugin_lib in plugin_libs:
            self.assertEqual(root_lib, plugin_lib.read_bytes(), msg=str(plugin_lib))

    def test_run_markdownlint_uses_path_parent_as_cwd(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            docs_dir = root / "docs"
            docs_dir.mkdir()
            target = docs_dir / "note.md"
            target.write_text("# Note\n", encoding="utf-8")

            fake_bin = root / "markdownlint-cli2"
            fake_bin.write_text('#!/bin/sh\npwd\necho "$1"\n', encoding="utf-8")
            fake_bin.chmod(0o755)

            with mock.patch.object(
                common, "resolve_markdownlint_binary", return_value=str(fake_bin)
            ):
                code, output = common.run_markdownlint(target)

            self.assertEqual(code, 0)
            lines = output.splitlines()
            self.assertEqual(lines[0], str(docs_dir.resolve()))
            self.assertEqual(lines[1], str(target))

            with mock.patch.object(
                common, "resolve_markdownlint_binary", return_value=None
            ):
                missing_code, missing_output = common.run_markdownlint(target)

            self.assertEqual(missing_code, 0)
            self.assertEqual(missing_output, "")

    def test_run_markdownlint_forwards_optional_config_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "note.md"
            cfg = root / "base.markdownlint.json"
            target.write_text("# Note\n", encoding="utf-8")
            cfg.write_text("{}", encoding="utf-8")

            fake_bin = root / "markdownlint-cli2"
            fake_bin.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n', encoding="utf-8")
            fake_bin.chmod(0o755)

            with mock.patch.object(
                common, "resolve_markdownlint_binary", return_value=str(fake_bin)
            ):
                code, output = common.run_markdownlint(target, config_path=cfg)

            self.assertEqual(code, 0)
            self.assertEqual(output.splitlines(), [str(target), "--config", str(cfg)])

    def test_run_markdownlint_appends_fix_flag_when_enabled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "note.md"
            target.write_text("# Note\n", encoding="utf-8")

            fake_bin = root / "markdownlint-cli2"
            fake_bin.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n', encoding="utf-8")
            fake_bin.chmod(0o755)

            with mock.patch.object(
                common, "resolve_markdownlint_binary", return_value=str(fake_bin)
            ):
                code, output = common.run_markdownlint(target, fix=True)

            self.assertEqual(code, 0)
            self.assertEqual(output.splitlines(), [str(target), "--fix"])

    def test_run_external_markdownlint_precedence_drive_repo_and_fallback(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            drive = root / "drive"
            repo = root / "repo"
            drive.mkdir()
            repo.mkdir()
            doc = drive / "workshop.md"
            doc.write_text("# Workshop\n", encoding="utf-8")
            captured: list[tuple[Path, Path | None, dict[str, object] | None, bool]] = []

            def fake_run(
                path: Path, *, config_path: Path | None = None, fix: bool = False
            ) -> tuple[int, str]:
                loaded = (
                    json.loads(config_path.read_text(encoding="utf-8"))
                    if config_path is not None
                    else None
                )
                captured.append((path, config_path, loaded, fix))
                return 0, ""

            with mock.patch.object(common, "run_markdownlint", side_effect=fake_run):
                common.run_external_markdownlint(doc, repo)
                repo_cfg = repo / ".markdownlint.json"
                repo_cfg.write_text('{"MD013": false}', encoding="utf-8")
                common.run_external_markdownlint(doc, repo)
                (drive / ".markdownlint.json").write_text("{}", encoding="utf-8")
                common.run_external_markdownlint(doc, repo)

            self.assertEqual(captured[0][0], doc)
            self.assertIsNotNone(captured[0][1])
            self.assertEqual(
                captured[0][2],
                {"MD013": {"line_length": 80, "tables": False, "code_blocks": False}},
            )
            self.assertTrue(captured[0][3])
            self.assertEqual(captured[1][1], repo_cfg)
            self.assertTrue(captured[1][3])
            self.assertIsNone(captured[2][1])
            self.assertTrue(captured[2][3])


class ResolveToolBinaryTests(unittest.TestCase):
    def test_resolve_tool_binary_prefers_executable_venv_bin(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            venv_bin = ws / ".venv" / "bin" / "my-tool"
            venv_bin.parent.mkdir(parents=True)
            venv_bin.write_text("#!/bin/sh\n", encoding="utf-8")
            venv_bin.chmod(0o755)
            self.assertEqual(
                common.resolve_tool_binary("my-tool", workspace_root=ws),
                str(venv_bin),
            )

    def test_resolve_tool_binary_falls_back_to_homebrew_when_not_on_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            hb_bin = Path(tmp) / "my-tool"
            hb_bin.write_text("#!/bin/sh\n", encoding="utf-8")
            hb_bin.chmod(0o755)
            orig_which = common.shutil.which

            def _no_which(*_args: object, **_kwargs: object) -> None:
                return None

            common.shutil.which = _no_which
            try:
                self.assertEqual(
                    common.resolve_tool_binary("my-tool", homebrew_bin=hb_bin),
                    str(hb_bin),
                )
            finally:
                common.shutil.which = orig_which


if __name__ == "__main__":
    unittest.main()
