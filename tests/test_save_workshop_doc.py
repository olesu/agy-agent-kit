"""Unit tests for three-amigos save_workshop_doc.py."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = (
    REPO_ROOT
    / "plugins"
    / "atdd-kit"
    / "skills"
    / "three-amigos"
    / "scripts"
)
sys.path.insert(0, str(SCRIPTS_DIR))

import save_workshop_doc  # noqa: E402


SAMPLE_WORKSHOP_GENERIC = """# Three Amigos Workshop Conclusions: Refresh Credit

## 1. Existing Specs & Coverage Baseline

- `tests/specs/available_credit`

## 2. Finalized Business Rules & Decisions

- Refresh reloads balance from the core service.

## 3. Specification Checklist & Concrete Examples

| # | Scenario | Given | When | Then | Target Spec File |
|---|---|---|---|---|---|
| 1 | Refresh credit | `authenticated` | `opensDashboard` | `shows credit` | `available_credit` |

## 4. Architectural Placement Summary

- `core/`: `DashboardService`
"""

SAMPLE_WORKSHOP_WITH_DOMAIN = SAMPLE_WORKSHOP_GENERIC + "- `Sources/Domain/`: `DashboardService.swift`\n"


class SaveWorkshopDocTests(unittest.TestCase):
    def test_normalize_slug_accepts_kebab_case_and_strips_affixes(self) -> None:
        self.assertEqual(
            save_workshop_doc.normalize_slug("refresh-credit"),
            "three-amigos-refresh-credit.md",
        )
        self.assertEqual(
            save_workshop_doc.normalize_slug("three-amigos-refresh-credit.md"),
            "three-amigos-refresh-credit.md",
        )

    def test_normalize_slug_rejects_paths_and_uppercase(self) -> None:
        for bad in ("../escape", "nested/slug", "BadSlug", "with spaces", ""):
            with self.assertRaises(ValueError):
                save_workshop_doc.normalize_slug(bad)

    def test_validate_workshop_markdown_respects_required_layers(self) -> None:
        # Generic workshop passes with no required_layers
        self.assertEqual(
            save_workshop_doc.validate_workshop_markdown(SAMPLE_WORKSHOP_GENERIC),
            [],
        )
        # Fails when Domain/ is required but missing
        errors = save_workshop_doc.validate_workshop_markdown(
            SAMPLE_WORKSHOP_GENERIC, required_layers=["Domain/"]
        )
        self.assertTrue(any("Domain/" in err for err in errors))
        # Passes when Domain/ is present
        self.assertEqual(
            save_workshop_doc.validate_workshop_markdown(
                SAMPLE_WORKSHOP_WITH_DOMAIN, required_layers=["Domain/"]
            ),
            [],
        )

    def test_validate_workshop_markdown_rejects_open_blocker_and_missing_sections(self) -> None:
        with_blocker = SAMPLE_WORKSHOP_GENERIC + "\n- [Blocker] Needs answer\n"
        errors = save_workshop_doc.validate_workshop_markdown(with_blocker)
        self.assertTrue(any("Blocker" in err for err in errors))

        incomplete = "# Title Only\n\n## 1. Existing Specs\n"
        missing_errors = save_workshop_doc.validate_workshop_markdown(incomplete)
        self.assertGreaterEqual(len(missing_errors), 3)

    def test_resolve_target_path_refuses_repo_location(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            inside_drive = repo / "docs"
            inside_drive.mkdir(parents=True)
            with self.assertRaises(ValueError):
                save_workshop_doc.resolve_target_path(
                    "three-amigos-test.md",
                    drive_dir=inside_drive,
                    repo_root=repo,
                )

    def test_save_workshop_doc_reads_project_json_docs_dir_and_required_layers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            drive = root / "My Drive" / "ATDD"
            (repo / ".agents").mkdir(parents=True)
            drive.mkdir(parents=True)
            (repo / ".agents" / "project.json").write_text(
                json.dumps(
                    {
                        "docs_dir": str(drive),
                        "required_layers": ["Domain/"],
                    }
                ),
                encoding="utf-8",
            )

            # Missing Domain/ fails via repo config
            _, missing_layer_errors = save_workshop_doc.save_workshop_doc(
                slug="refresh-credit",
                content=SAMPLE_WORKSHOP_GENERIC,
                repo_root=repo,
                lint_runner=lambda _: (0, ""),
            )
            self.assertTrue(any("Domain/" in err for err in missing_layer_errors))

            # Succeeds when Domain/ is included, writing into configured docs_dir
            target, errors = save_workshop_doc.save_workshop_doc(
                slug="refresh-credit",
                content=SAMPLE_WORKSHOP_WITH_DOMAIN,
                repo_root=repo,
                lint_runner=lambda _: (0, ""),
            )
            self.assertEqual(errors, [])
            assert target is not None
            self.assertEqual(target.parent, drive)
            self.assertTrue(target.is_file())

    def test_dry_run_does_not_write_and_lint_error_is_propagated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            drive = root / "ATDD"
            repo.mkdir()
            drive.mkdir()

            stdout = io.StringIO()
            stderr = io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = save_workshop_doc.main(
                    [
                        "--slug",
                        "refresh-credit",
                        "--dry-run",
                        "--repo",
                        str(repo),
                        "--drive-dir",
                        str(drive),
                    ],
                    stdin_stream=io.StringIO(SAMPLE_WORKSHOP_GENERIC),
                )

            self.assertEqual(code, 0)
            self.assertFalse((drive / "three-amigos-refresh-credit.md").exists())
            self.assertIn("Dry run:", stdout.getvalue())
            self.assertIn("URI: file://", stdout.getvalue())

            _, lint_errors = save_workshop_doc.save_workshop_doc(
                slug="refresh-credit",
                content=SAMPLE_WORKSHOP_GENERIC,
                repo_root=repo,
                drive_dir=drive,
                lint_runner=lambda _: (1, "MD012 multiple blanks"),
            )
            self.assertEqual(len(lint_errors), 1)
            self.assertIn("markdownlint-cli2 failed", lint_errors[0])


if __name__ == "__main__":
    unittest.main()
