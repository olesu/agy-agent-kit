"""Unit tests for install.py."""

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
    (repo / "skills" / "git-commit").mkdir(parents=True)
    (repo / "skills" / "git-commit" / "SKILL.md").write_text("---\nname: git-commit\n---\n", encoding="utf-8")
    (repo / "skills" / "not-a-skill").mkdir(parents=True)

    (repo / "agents").mkdir(parents=True)
    (repo / "agents" / "code-reviewer.md").write_text("---\nname: code-reviewer\n---\n", encoding="utf-8")
    (repo / "agents" / "refactorer.md").write_text("---\nname: refactorer\n---\n", encoding="utf-8")

    (repo / "plugins" / "atdd-kit").mkdir(parents=True)
    (repo / "plugins" / "atdd-kit" / "plugin.json").write_text('{"name":"atdd-kit"}\n', encoding="utf-8")
    (repo / "plugins" / "incomplete").mkdir(parents=True)
    return repo


class InstallTests(unittest.TestCase):
    def test_fresh_install_idempotency_and_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = _make_sample_repo(root)
            gemini = root / ".gemini"
            gemini.mkdir()
            config_json = gemini / "config" / "config.json"
            config_json.parent.mkdir(parents=True)
            config_json.write_text('{"keep": true}\n', encoding="utf-8")

            # Status before install should report unsynced
            synced, lines, errors = install.check_status(repo, gemini)
            self.assertFalse(synced)
            self.assertEqual(errors, [])
            self.assertTrue(any("[missing]" in line for line in lines))

            # Dry run leaves filesystem untouched
            code, dry_lines, dry_errors = install.install_links(
                repo, gemini, dry_run=True
            )
            self.assertEqual(code, 0)
            self.assertEqual(dry_errors, [])
            self.assertTrue(any("[dry-run]" in line for line in dry_lines))
            self.assertFalse((gemini / "shared").exists())
            self.assertFalse((gemini / "config" / "skills.json").exists())

            # Real install
            code, lines, errors = install.install_links(repo, gemini)
            self.assertEqual(code, 0)
            self.assertEqual(errors, [])
            self.assertTrue((gemini / "shared" / "skills" / "git-commit").is_symlink())
            self.assertFalse((gemini / "shared" / "skills" / "not-a-skill").exists())
            self.assertTrue((gemini / "config" / "agents" / "code-reviewer.md").is_symlink())
            self.assertTrue((gemini / "config" / "agents" / "refactorer.md").is_symlink())
            self.assertTrue((gemini / "shared" / "plugins" / "atdd-kit").is_symlink())
            self.assertFalse((gemini / "shared" / "plugins" / "incomplete").exists())

            # config.json must never be touched
            self.assertEqual(config_json.read_text(encoding="utf-8"), '{"keep": true}\n')

            # skills.json registered
            skills_data = json.loads(
                (gemini / "config" / "skills.json").read_text(encoding="utf-8")
            )
            self.assertEqual(
                skills_data["entries"],
                [{"path": str((gemini / "shared" / "skills").resolve())}],
            )

            # Status after install is synced
            synced, status_lines, status_errors = install.check_status(repo, gemini)
            self.assertTrue(synced)
            self.assertEqual(status_errors, [])
            self.assertTrue(all(line.startswith("[ok]") for line in status_lines))

            # Re-running is idempotent
            code2, lines2, errors2 = install.install_links(repo, gemini)
            self.assertEqual(code2, 0)
            self.assertEqual(errors2, [])
            self.assertTrue(all(line.startswith("[up to date]") for line in lines2))

    def test_preserves_existing_skills_json_entries_and_inherits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = _make_sample_repo(root)
            gemini = root / ".gemini"
            skills_json = gemini / "config" / "skills.json"
            skills_json.parent.mkdir(parents=True)
            skills_json.write_text(
                json.dumps(
                    {
                        "inherits": [{"path": "/shared/base-skills.json"}],
                        "entries": [{"path": "~/my-personal-skills"}],
                    }
                ),
                encoding="utf-8",
            )

            code, _, errors = install.install_links(repo, gemini)
            self.assertEqual(code, 0)
            self.assertEqual(errors, [])

            data = json.loads(skills_json.read_text(encoding="utf-8"))
            self.assertEqual(data["inherits"], [{"path": "/shared/base-skills.json"}])
            self.assertEqual(len(data["entries"]), 2)
            self.assertEqual(data["entries"][0], {"path": "~/my-personal-skills"})

    def test_conflict_detection_and_force_behavior(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = _make_sample_repo(root)
            gemini = root / ".gemini"
            other = root / "other-skill"
            other.mkdir()

            skill_dest = gemini / "shared" / "skills" / "git-commit"
            skill_dest.parent.mkdir(parents=True)
            skill_dest.symlink_to(other)

            # Real directory conflict for agent
            agent_dest = gemini / "config" / "agents" / "code-reviewer.md"
            agent_dest.parent.mkdir(parents=True)
            agent_dest.write_text("manual file", encoding="utf-8")

            # Without --force, symlink conflict errors
            code, _, errors = install.install_links(repo, gemini, force=False)
            self.assertEqual(code, 1)
            self.assertTrue(any("Conflicting symlink" in e for e in errors))
            self.assertTrue(any("non-symlink" in e for e in errors))

            # With --force, symlink is replaced, non-symlink is STILL preserved
            code2, _, errors2 = install.install_links(repo, gemini, force=True)
            self.assertEqual(code2, 1)
            self.assertEqual(
                Path(os.readlink(skill_dest)).resolve(),
                (repo / "skills" / "git-commit").resolve(),
            )
            self.assertEqual(agent_dest.read_text(encoding="utf-8"), "manual file")

    def test_uninstall_removes_only_repo_links_and_entry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = _make_sample_repo(root)
            gemini = root / ".gemini"
            other_agent = root / "custom-agent.md"
            other_agent.write_text("keep me", encoding="utf-8")

            skills_json = gemini / "config" / "skills.json"
            skills_json.parent.mkdir(parents=True)
            skills_json.write_text(
                json.dumps({"entries": [{"path": "~/other-skills"}]}),
                encoding="utf-8",
            )

            install.install_links(repo, gemini)
            other_link = gemini / "config" / "agents" / "other.md"
            other_link.symlink_to(other_agent)

            code, _, errors = install.uninstall_links(repo, gemini)
            self.assertEqual(code, 0)
            self.assertEqual(errors, [])

            self.assertFalse((gemini / "shared" / "skills" / "git-commit").exists())
            self.assertFalse((gemini / "config" / "agents" / "code-reviewer.md").exists())
            self.assertFalse((gemini / "shared" / "plugins" / "atdd-kit").exists())
            # Unrelated symlink preserved
            self.assertTrue(other_link.is_symlink())
            # Unrelated skills.json entry preserved
            data = json.loads(skills_json.read_text(encoding="utf-8"))
            self.assertEqual(data["entries"], [{"path": "~/other-skills"}])


if __name__ == "__main__":
    unittest.main()
