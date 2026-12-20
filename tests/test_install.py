"""Unit tests for install.py (symlink and copy modes)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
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

    (repo / "rules").mkdir(parents=True)
    (repo / "rules" / "GEMINI.md").write_text(
        "# Global Rules\n\n- Keep it clean.\n", encoding="utf-8"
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

            unmanaged_dir = gemini / "config" / "agents" / "refactorer.md"
            unmanaged_dir.mkdir(parents=True)
            (unmanaged_dir / "keep.txt").write_text("keep", encoding="utf-8")

            code, _, errors = install.install_targets(repo, gemini, mode="symlink", force=False)
            self.assertEqual(code, 1)
            self.assertTrue(any("Conflicting symlink" in e for e in errors))
            self.assertTrue(any("unmanaged file" in e for e in errors))
            self.assertTrue(any("unmanaged target" in e for e in errors))
            self.assertEqual(Path(os.readlink(skill_dest)).resolve(), other.resolve())
            self.assertEqual(agent_dest.read_text(encoding="utf-8"), "manual file")
            self.assertTrue((unmanaged_dir / "keep.txt").is_file())

            code2, _, errors2 = install.install_targets(repo, gemini, mode="symlink", force=True)
            self.assertEqual(code2, 1)
            self.assertEqual(
                Path(os.readlink(skill_dest)).resolve(),
                (repo / "skills" / "git-commit").resolve(),
            )
            self.assertTrue(agent_dest.is_symlink())
            self.assertEqual(
                Path(os.readlink(agent_dest)).resolve(),
                (repo / "agents" / "code-reviewer.md").resolve(),
            )
            self.assertTrue(unmanaged_dir.is_dir())
            self.assertTrue((unmanaged_dir / "keep.txt").is_file())
            self.assertTrue(any("unmanaged target" in e for e in errors2))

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

    def test_plugin_cli_delegation_lifecycle_and_default_mode(self) -> None:
        self.assertEqual(install.parse_args([]).mode, "copy")
        self.assertEqual(install.parse_args(["--mode", "symlink"]).mode, "symlink")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = _make_sample_repo(root)
            gemini = root / ".gemini"
            plugins_dest = gemini / "config" / "plugins"
            plugin_dest = plugins_dest / "atdd-kit"
            plugin_src = repo / "plugins" / "atdd-kit"
            (plugin_src / "lib").mkdir(parents=True)
            (plugin_src / "lib" / "agent_kit_common.py").write_text(
                "VALUE = 1\n", encoding="utf-8"
            )

            class FakePluginCli:
                def __init__(self) -> None:
                    self.installed: set[str] = set()
                    self.calls: list[tuple[str, str, bool]] = []
                    self.fail_uninstall = False

                def list_installed(self) -> set[str] | None:
                    return set(self.installed)

                def install(
                    self, source: Path, name: str, *, already_installed: bool
                ) -> tuple[int, str]:
                    self.calls.append(("install", name, already_installed))
                    target = plugins_dest / name
                    if target.exists():
                        shutil.rmtree(target)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copytree(source, target)
                    self.installed.add(name)
                    return 0, "ok"

                def uninstall(self, name: str) -> tuple[int, str]:
                    self.calls.append(("uninstall", name, False))
                    if self.fail_uninstall:
                        return 1, "boom"
                    self.installed.discard(name)
                    target = plugins_dest / name
                    if target.exists():
                        shutil.rmtree(target)
                    return 0, "removed"

            fake_cli = FakePluginCli()

            # Dry run reports planned install without calling plugin_cli.install
            dry_code, dry_lines, dry_errors = install.install_targets(
                repo, gemini, dry_run=True, plugin_cli=fake_cli
            )
            self.assertEqual(dry_code, 0)
            self.assertEqual(dry_errors, [])
            self.assertTrue(any("[dry-run] [install]    plugin (agy)" in line for line in dry_lines))
            self.assertEqual(fake_cli.calls, [])

            # Fresh install via default copy mode + PluginCli
            code, lines, errors = install.install_targets(
                repo, gemini, plugin_cli=fake_cli
            )
            self.assertEqual(code, 0)
            self.assertEqual(errors, [])
            self.assertTrue(any("[install]    plugin (agy)" in line for line in lines))
            self.assertEqual(fake_cli.calls, [("install", "atdd-kit", False)])

            synced, status_lines, status_errors = install.check_status(
                repo, gemini, plugin_cli=fake_cli
            )
            self.assertTrue(synced)
            self.assertEqual(status_errors, [])
            self.assertTrue(any("[ok]       plugin (agy)" in line for line in status_lines))

            # Idempotent re-run
            fake_cli.calls.clear()
            code2, lines2, _ = install.install_targets(
                repo, gemini, plugin_cli=fake_cli
            )
            self.assertEqual(code2, 0)
            self.assertTrue(any("[up to date] plugin (agy)" in line for line in lines2))
            self.assertEqual(fake_cli.calls, [])

            # Edit plugin source -> status reports [outdated], dry-run skips call, install updates
            (plugin_src / "README.md").write_text("# Updated\n", encoding="utf-8")
            synced2, status_lines2, _ = install.check_status(
                repo, gemini, plugin_cli=fake_cli
            )
            self.assertFalse(synced2)
            self.assertTrue(any("[outdated] plugin (agy)" in line for line in status_lines2))

            dry_upd_code, dry_upd_lines, _ = install.install_targets(
                repo, gemini, dry_run=True, plugin_cli=fake_cli
            )
            self.assertEqual(dry_upd_code, 0)
            self.assertTrue(any("[dry-run] [update]     plugin (agy)" in line for line in dry_upd_lines))
            self.assertEqual(fake_cli.calls, [])

            code3, lines3, _ = install.install_targets(
                repo, gemini, plugin_cli=fake_cli
            )
            self.assertEqual(code3, 0)
            self.assertTrue(any("[update]     plugin (agy)" in line for line in lines3))
            self.assertEqual(fake_cli.calls, [("install", "atdd-kit", True)])

            synced3, _, _ = install.check_status(repo, gemini, plugin_cli=fake_cli)
            self.assertTrue(synced3)

            # Uninstall delegates to plugin_cli and surfaces errors cleanly
            fake_cli.fail_uninstall = True
            ucode_err, _, uerrors = install.uninstall_targets(
                repo, gemini, plugin_cli=fake_cli
            )
            self.assertEqual(ucode_err, 1)
            self.assertTrue(any("boom" in err for err in uerrors))

            fake_cli.fail_uninstall = False
            ucode, ulines, uerrors2 = install.uninstall_targets(
                repo, gemini, plugin_cli=fake_cli
            )
            self.assertEqual(ucode, 0)
            self.assertEqual(uerrors2, [])
            self.assertTrue(any("[uninstall]  plugin (agy)" in line for line in ulines))
            self.assertFalse(plugin_dest.exists())

            # Unmanaged dir not in agy list is refused cleanly
            plugin_dest.mkdir(parents=True)
            (plugin_dest / "stray.txt").write_text("keep", encoding="utf-8")
            conflict_code, _, conflict_errors = install.install_targets(
                repo, gemini, plugin_cli=fake_cli
            )
            self.assertEqual(conflict_code, 1)
            self.assertTrue(any("unmanaged directory" in err for err in conflict_errors))
            shutil.rmtree(plugin_dest)

            # Migrate repo symlink and managed copy to agy install
            plugin_dest.symlink_to(plugin_src)
            fake_cli.calls.clear()
            mig_sym_code, mig_sym_lines, mig_sym_errors = install.install_targets(
                repo, gemini, plugin_cli=fake_cli
            )
            self.assertEqual(mig_sym_code, 0)
            self.assertEqual(mig_sym_errors, [])
            self.assertTrue(any("[install]    plugin (agy)" in line for line in mig_sym_lines))
            self.assertFalse(plugin_dest.is_symlink())
            self.assertEqual(fake_cli.calls, [("install", "atdd-kit", False)])

            # Switch to managed copy (without plugin_cli) then migrate to agy
            fake_cli.uninstall("atdd-kit")
            install.install_targets(repo, gemini, mode="copy", plugin_cli=None)
            self.assertTrue((plugin_dest / install.MARKER_FILENAME).is_file())
            fake_cli.calls.clear()
            mig_copy_code, mig_copy_lines, mig_copy_errors = install.install_targets(
                repo, gemini, plugin_cli=fake_cli
            )
            self.assertEqual(mig_copy_code, 0)
            self.assertEqual(mig_copy_errors, [])
            self.assertTrue(any("[update]     plugin (agy)" in line for line in mig_copy_lines))
            self.assertFalse((plugin_dest / install.MARKER_FILENAME).exists())
            self.assertEqual(fake_cli.calls, [("install", "atdd-kit", False)])

    def test_discover_targets_includes_rule_only_when_rules_gemini_md_exists(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "agent-kit"
            gemini = root / ".gemini"
            repo.mkdir()

            self.assertEqual(install.discover_targets(repo, gemini), [])

            rules_file = repo / "rules" / "GEMINI.md"
            rules_file.parent.mkdir(parents=True)
            rules_file.write_text("# Global Rules\n", encoding="utf-8")

            targets = install.discover_targets(repo, gemini)
            self.assertEqual(len(targets), 1)
            self.assertEqual(targets[0].kind, "rule")
            self.assertEqual(targets[0].source, rules_file.resolve())
            self.assertEqual(targets[0].destination, gemini / "config" / "GEMINI.md")
            self.assertFalse(targets[0].is_dir)

    def test_copy_mode_tracks_updates_and_uninstalls_global_rules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = _make_sample_repo(root)
            gemini = root / ".gemini"
            rule_src = repo / "rules" / "GEMINI.md"
            rule_dest = gemini / "config" / "GEMINI.md"
            manifest_path = gemini / "config" / install.MANIFEST_FILENAME

            code, _, errors = install.install_targets(repo, gemini, mode="copy")
            self.assertEqual(code, 0)
            self.assertEqual(errors, [])
            self.assertTrue(rule_dest.is_file() and not rule_dest.is_symlink())
            self.assertEqual(rule_dest.read_text(encoding="utf-8"), "# Global Rules\n\n- Keep it clean.\n")

            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertIn("GEMINI.md", manifest.get("rules", {}))

            rule_src.write_text("# Global Rules\n\n- Updated rule.\n", encoding="utf-8")
            synced, status_lines, _ = install.check_status(repo, gemini)
            self.assertFalse(synced)
            self.assertTrue(any("[outdated] rule" in line for line in status_lines))

            upd_code, upd_lines, upd_errors = install.install_targets(repo, gemini, mode="copy")
            self.assertEqual(upd_code, 0)
            self.assertEqual(upd_errors, [])
            self.assertTrue(any("[update]     rule" in line for line in upd_lines))
            self.assertEqual(rule_dest.read_text(encoding="utf-8"), "# Global Rules\n\n- Updated rule.\n")

            ucode, _, uerrors = install.uninstall_targets(repo, gemini)
            self.assertEqual(ucode, 0)
            self.assertEqual(uerrors, [])
            self.assertFalse(rule_dest.exists())
            self.assertFalse(manifest_path.exists())

    def test_copy_mode_detects_local_drift_in_managed_global_rules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = _make_sample_repo(root)
            gemini = root / ".gemini"
            rule_dest = gemini / "config" / "GEMINI.md"

            install.install_targets(repo, gemini, mode="copy")
            rule_dest.write_text("# Local Drift\n", encoding="utf-8")

            synced, status_lines, _ = install.check_status(repo, gemini)
            self.assertFalse(synced)
            self.assertTrue(any("[outdated] rule" in line for line in status_lines))

            code, lines, errors = install.install_targets(repo, gemini, mode="copy")
            self.assertEqual(code, 0)
            self.assertEqual(errors, [])
            self.assertTrue(any("[update]     rule" in line for line in lines))
            self.assertEqual(rule_dest.read_text(encoding="utf-8"), "# Global Rules\n\n- Keep it clean.\n")

    def test_copy_mode_persists_manifest_when_only_rules_exist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "agent-kit"
            gemini = root / ".gemini"
            rule_src = repo / "rules" / "GEMINI.md"
            rule_src.parent.mkdir(parents=True)
            rule_src.write_text("# Rules Only\n", encoding="utf-8")
            manifest_path = gemini / "config" / install.MANIFEST_FILENAME

            code, _, errors = install.install_targets(repo, gemini, mode="copy")
            self.assertEqual(code, 0)
            self.assertEqual(errors, [])
            self.assertTrue(manifest_path.is_file())
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(list(manifest.keys()), ["rules"])

            synced, _, _ = install.check_status(repo, gemini)
            self.assertTrue(synced)

            ucode, _, uerrors = install.uninstall_targets(repo, gemini)
            self.assertEqual(ucode, 0)
            self.assertEqual(uerrors, [])
            self.assertFalse(manifest_path.exists())

    def test_symlink_mode_installs_switches_from_copy_and_uninstalls_global_rules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = _make_sample_repo(root)
            gemini = root / ".gemini"
            rule_src = (repo / "rules" / "GEMINI.md").resolve()
            rule_dest = gemini / "config" / "GEMINI.md"
            manifest_path = gemini / "config" / install.MANIFEST_FILENAME

            install.install_targets(repo, gemini, mode="copy")
            manifest_before = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertIn("GEMINI.md", manifest_before.get("rules", {}))

            code, lines, errors = install.install_targets(repo, gemini, mode="symlink")
            self.assertEqual(code, 0)
            self.assertEqual(errors, [])
            self.assertTrue(any("[switch]     rule" in line for line in lines))
            self.assertTrue(rule_dest.is_symlink())
            self.assertEqual(Path(os.readlink(rule_dest)).resolve(), rule_src)
            self.assertFalse(manifest_path.exists())

            ucode, _, uerrors = install.uninstall_targets(repo, gemini)
            self.assertEqual(ucode, 0)
            self.assertEqual(uerrors, [])
            self.assertFalse(rule_dest.exists())

    def test_unmanaged_global_rules_preserved_without_force_and_skipped_on_uninstall(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = _make_sample_repo(root)
            gemini = root / ".gemini"
            rule_dest = gemini / "config" / "GEMINI.md"
            rule_dest.parent.mkdir(parents=True)
            rule_dest.write_text("# User Rules\n", encoding="utf-8")

            synced, status_lines, _ = install.check_status(repo, gemini)
            self.assertFalse(synced)
            self.assertTrue(any("[conflict] rule" in line for line in status_lines))

            for mode in ("copy", "symlink"):
                code, _, errors = install.install_targets(repo, gemini, mode=mode, force=False)
                self.assertEqual(code, 1)
                self.assertTrue(any("unmanaged file" in err for err in errors))
                self.assertTrue(rule_dest.is_file() and not rule_dest.is_symlink())
                self.assertEqual(rule_dest.read_text(encoding="utf-8"), "# User Rules\n")

            ucode, ulines, uerrors = install.uninstall_targets(repo, gemini)
            self.assertEqual(ucode, 0)
            self.assertEqual(uerrors, [])
            self.assertTrue(any("[skip]       rule" in line for line in ulines))
            self.assertEqual(rule_dest.read_text(encoding="utf-8"), "# User Rules\n")

    def test_force_adopts_unmanaged_global_rules_in_copy_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = _make_sample_repo(root)
            gemini = root / ".gemini"
            rule_dest = gemini / "config" / "GEMINI.md"
            rule_dest.parent.mkdir(parents=True)
            rule_dest.write_text("# User Rules\n", encoding="utf-8")

            dry_code, dry_lines, dry_errors = install.install_targets(
                repo, gemini, mode="copy", force=True, dry_run=True
            )
            self.assertEqual(dry_code, 0)
            self.assertEqual(dry_errors, [])
            self.assertTrue(any("[dry-run] [replace]    rule" in line for line in dry_lines))
            self.assertEqual(rule_dest.read_text(encoding="utf-8"), "# User Rules\n")

            code, lines, errors = install.install_targets(repo, gemini, mode="copy", force=True)
            self.assertEqual(code, 0)
            self.assertEqual(errors, [])
            self.assertTrue(any("[replace]    rule" in line for line in lines))
            self.assertEqual(rule_dest.read_text(encoding="utf-8"), "# Global Rules\n\n- Keep it clean.\n")

            synced, status_lines, _ = install.check_status(repo, gemini)
            self.assertTrue(synced)
            self.assertTrue(all(line.startswith("[ok]") for line in status_lines))

    def test_force_adopts_unmanaged_global_rules_in_symlink_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = _make_sample_repo(root)
            gemini = root / ".gemini"
            rule_src = (repo / "rules" / "GEMINI.md").resolve()
            rule_dest = gemini / "config" / "GEMINI.md"
            rule_dest.parent.mkdir(parents=True)
            rule_dest.write_text("# User Rules\n", encoding="utf-8")

            dry_code, dry_lines, dry_errors = install.install_targets(
                repo, gemini, mode="symlink", force=True, dry_run=True
            )
            self.assertEqual(dry_code, 0)
            self.assertEqual(dry_errors, [])
            self.assertTrue(any("[dry-run] [replace]    rule" in line for line in dry_lines))
            self.assertFalse(rule_dest.is_symlink())
            self.assertEqual(rule_dest.read_text(encoding="utf-8"), "# User Rules\n")

            code, lines, errors = install.install_targets(repo, gemini, mode="symlink", force=True)
            self.assertEqual(code, 0)
            self.assertEqual(errors, [])
            self.assertTrue(any("[replace]    rule" in line for line in lines))
            self.assertTrue(rule_dest.is_symlink())
            self.assertEqual(Path(os.readlink(rule_dest)).resolve(), rule_src)

    def test_force_refuses_unmanaged_directory_in_copy_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = _make_sample_repo(root)
            gemini = root / ".gemini"
            rule_dest = gemini / "config" / "GEMINI.md"
            rule_dest.mkdir(parents=True)
            (rule_dest / "keep.txt").write_text("keep", encoding="utf-8")

            code, _, errors = install.install_targets(repo, gemini, mode="copy", force=True)
            self.assertEqual(code, 1)
            self.assertTrue(any("unmanaged target" in err for err in errors))
            self.assertTrue(rule_dest.is_dir())
            self.assertTrue((rule_dest / "keep.txt").is_file())


if __name__ == "__main__":
    unittest.main()
