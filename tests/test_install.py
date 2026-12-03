"""Unit tests for install.py (symlink and copy modes)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

import install  # noqa: E402


def _make_sample_repo(root: Path) -> Path:
    repo = root / "agent-kit"
    (repo / "lib").mkdir(parents=True)
    (repo / "lib" / "agent_kit_common.py").write_text("VALUE = 1\n", encoding="utf-8")

    (repo / "skills" / "git-commit" / "scripts").mkdir(parents=True)
    (repo / "skills" / "git-commit" / "SKILL.md").write_text(
        "---\nname: git-commit\n---\n", encoding="utf-8"
    )
    (repo / "skills" / "git-commit" / "scripts" / "git_commit.py").write_text(
        "print('ok')\n", encoding="utf-8"
    )
    (repo / "skills" / "not-a-skill").mkdir(parents=True)

    (repo / "agents").mkdir(parents=True)
    (repo / "agents" / "code-reviewer.md").write_text(
        "---\nname: code-reviewer\n---\n", encoding="utf-8"
    )
    (repo / "agents" / "refactorer.md").write_text(
        "---\nname: refactorer\n---\n", encoding="utf-8"
    )

    (repo / "plugins" / "atdd-kit" / "skills" / "whats-next" / "scripts").mkdir(
        parents=True
    )
    (repo / "plugins" / "atdd-kit" / "plugin.json").write_text(
        '{"name":"atdd-kit"}\n', encoding="utf-8"
    )
    (
        repo
        / "plugins"
        / "atdd-kit"
        / "skills"
        / "whats-next"
        / "scripts"
        / "collect.py"
    ).write_text("print('collect')\n", encoding="utf-8")
    (repo / "plugins" / "incomplete").mkdir(parents=True)
    return repo


class InstallTests(unittest.TestCase):
    def test_symlink_install_idempotency_status_and_uninstall(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = _make_sample_repo(root)
            gemini = root / ".gemini"
            config_json = gemini / "config" / "config.json"
            config_json.parent.mkdir(parents=True)
            config_json.write_text('{"keep": true}\n', encoding="utf-8")

            # Unmanaged plugin must remain untouched
            unmanaged_plugin = gemini / "config" / "plugins" / "chrome-devtools-plugin"
            unmanaged_plugin.mkdir(parents=True)
            (unmanaged_plugin / "plugin.json").write_text('{"name":"chrome"}\n', encoding="utf-8")

            synced, lines, errors = install.check_status(repo, gemini)
            self.assertFalse(synced)
            self.assertEqual(errors, [])
            self.assertTrue(any("[missing]" in line for line in lines))

            # Dry run changes nothing
            code, dry_lines, dry_errors = install.install_targets(
                repo, gemini, mode="symlink", dry_run=True
            )
            self.assertEqual(code, 0)
            self.assertEqual(dry_errors, [])
            self.assertTrue(any("[dry-run]" in line for line in dry_lines))
            self.assertFalse((gemini / "config" / "skills" / "git-commit").exists())

            # Real symlink install
            code, _, errors = install.install_targets(repo, gemini, mode="symlink")
            self.assertEqual(code, 0)
            self.assertEqual(errors, [])
            self.assertTrue((gemini / "config" / "skills" / "git-commit").is_symlink())
            self.assertFalse((gemini / "config" / "skills" / "not-a-skill").exists())
            self.assertTrue((gemini / "config" / "agents" / "code-reviewer.md").is_symlink())
            self.assertTrue((gemini / "config" / "agents" / "refactorer.md").is_symlink())
            self.assertTrue((gemini / "config" / "plugins" / "atdd-kit").is_symlink())
            self.assertFalse((gemini / "config" / "plugins" / "incomplete").exists())

            synced, status_lines, _ = install.check_status(repo, gemini)
            self.assertTrue(synced)
            self.assertTrue(all(line.startswith("[ok]") for line in status_lines))

            # Idempotent re-run
            code2, lines2, errors2 = install.install_targets(repo, gemini, mode="symlink")
            self.assertEqual(code2, 0)
            self.assertEqual(errors2, [])
            self.assertTrue(all(line.startswith("[up to date]") for line in lines2))

            # Uninstall preserves unmanaged plugin and config.json
            ucode, _, uerrors = install.uninstall_targets(repo, gemini)
            self.assertEqual(ucode, 0)
            self.assertEqual(uerrors, [])
            self.assertFalse((gemini / "config" / "skills" / "git-commit").exists())
            self.assertFalse((gemini / "config" / "plugins" / "atdd-kit").exists())
            self.assertTrue(unmanaged_plugin.is_dir())
            self.assertEqual(config_json.read_text(encoding="utf-8"), '{"keep": true}\n')

    def test_copy_mode_vendors_common_lib_tracks_updates_and_uninstalls_safely(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = _make_sample_repo(root)
            gemini = root / ".gemini"

            # Unmanaged agent and plugin must never be deleted
            unmanaged_agent = gemini / "config" / "agents" / "custom.md"
            unmanaged_agent.parent.mkdir(parents=True)
            unmanaged_agent.write_text("keep", encoding="utf-8")
            unmanaged_plugin = gemini / "config" / "plugins" / "chrome-devtools-plugin"
            unmanaged_plugin.mkdir(parents=True)

            code, _, errors = install.install_targets(repo, gemini, mode="copy")
            self.assertEqual(code, 0)
            self.assertEqual(errors, [])

            skill_dest = gemini / "config" / "skills" / "git-commit"
            plugin_dest = gemini / "config" / "plugins" / "atdd-kit"
            agent_dest = gemini / "config" / "agents" / "code-reviewer.md"
            self.assertTrue(skill_dest.is_dir() and not skill_dest.is_symlink())
            self.assertTrue((skill_dest / "lib" / "agent_kit_common.py").is_file())
            self.assertTrue((plugin_dest / "lib" / "agent_kit_common.py").is_file())
            self.assertTrue(agent_dest.is_file() and not agent_dest.is_symlink())

            synced, status_lines, _ = install.check_status(repo, gemini)
            self.assertTrue(synced)
            self.assertTrue(all(line.startswith("[ok]") for line in status_lines))

            # Idempotent re-run reports up to date
            code2, lines2, _ = install.install_targets(repo, gemini, mode="copy")
            self.assertEqual(code2, 0)
            self.assertTrue(all(line.startswith("[up to date]") for line in lines2))

            # Edit source common lib -> status detects outdated, copy updates
            (repo / "lib" / "agent_kit_common.py").write_text("VALUE = 2\n", encoding="utf-8")
            synced2, status_lines2, _ = install.check_status(repo, gemini)
            self.assertFalse(synced2)
            self.assertTrue(any("[outdated]" in line for line in status_lines2))

            code3, lines3, _ = install.install_targets(repo, gemini, mode="copy")
            self.assertEqual(code3, 0)
            self.assertTrue(any("[update]" in line for line in lines3))
            self.assertEqual(
                (plugin_dest / "lib" / "agent_kit_common.py").read_text(encoding="utf-8"),
                "VALUE = 2\n",
            )

            # Uninstall removes managed copies but keeps unmanaged agent & plugin
            ucode, _, uerrors = install.uninstall_targets(repo, gemini)
            self.assertEqual(ucode, 0)
            self.assertEqual(uerrors, [])
            self.assertFalse(skill_dest.exists())
            self.assertFalse(plugin_dest.exists())
            self.assertFalse(agent_dest.exists())
            self.assertTrue(unmanaged_agent.is_file())
            self.assertTrue(unmanaged_plugin.is_dir())

    def test_conflict_detection_and_force_behavior(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = _make_sample_repo(root)
            gemini = root / ".gemini"
            other = root / "other-skill"
            other.mkdir()

            skill_dest = gemini / "config" / "skills" / "git-commit"
            skill_dest.parent.mkdir(parents=True)
            skill_dest.symlink_to(other)

            agent_dest = gemini / "config" / "agents" / "code-reviewer.md"
            agent_dest.parent.mkdir(parents=True)
            agent_dest.write_text("manual file", encoding="utf-8")

            code, _, errors = install.install_targets(repo, gemini, mode="symlink", force=False)
            self.assertEqual(code, 1)
            self.assertTrue(any("Conflicting symlink" in e for e in errors))
            self.assertTrue(any("unmanaged target" in e for e in errors))

            code2, _, errors2 = install.install_targets(repo, gemini, mode="symlink", force=True)
            self.assertEqual(code2, 1)
            self.assertEqual(
                Path(os.readlink(skill_dest)).resolve(),
                (repo / "skills" / "git-commit").resolve(),
            )
            self.assertEqual(agent_dest.read_text(encoding="utf-8"), "manual file")

    def test_copy_mode_preserves_self_contained_plugin_lib_and_detects_updates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = _make_sample_repo(root)
            gemini = root / ".gemini"

            bundled_lib = repo / "plugins" / "atdd-kit" / "lib" / "agent_kit_common.py"
            bundled_lib.parent.mkdir(parents=True)
            bundled_lib.write_text("BUNDLED = 1\n", encoding="utf-8")

            code, _, errors = install.install_targets(repo, gemini, mode="copy")
            self.assertEqual(code, 0)
            self.assertEqual(errors, [])

            plugin_lib_dest = (
                gemini / "config" / "plugins" / "atdd-kit" / "lib" / "agent_kit_common.py"
            )
            self.assertEqual(plugin_lib_dest.read_text(encoding="utf-8"), "BUNDLED = 1\n")

            # Updating bundled lib inside the plugin triggers outdated + update
            bundled_lib.write_text("BUNDLED = 2\n", encoding="utf-8")
            synced, status_lines, _ = install.check_status(repo, gemini)
            self.assertFalse(synced)
            self.assertTrue(any("[outdated] plugin" in line for line in status_lines))

            code2, lines2, _ = install.install_targets(repo, gemini, mode="copy")
            self.assertEqual(code2, 0)
            self.assertTrue(any("[update]     plugin" in line for line in lines2))
            self.assertEqual(plugin_lib_dest.read_text(encoding="utf-8"), "BUNDLED = 2\n")


if __name__ == "__main__":
    unittest.main()
