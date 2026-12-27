"""Single-behavior unit tests for workshop_parser and whats-next pre-cross-check."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

import atdd_cross_check
import collect_atdd_status
import workshop_parser


SAMPLE_ACTIVE_WORKSHOP = "\n".join(
    [
        "# Three Amigos Workshop Conclusions: Checkout",
        "",
        "## 1. Slice Sequence",
        "",
        "- [x] `[Tidy]` Prepare checkout port.",
        "- [ ] `[Vertical]` Apply coupon discount.",
        "2. `[Adapter Integration]` Persist invoice record.",
        "",
        "## 2. Finalized Business Rules",
        "",
        "Long verbose background prose that should not appear in compact output.",
        "",
        "## 3. Specification Checklist & Concrete Examples",
        "",
        "| # | Scenario | Given | When | Then | Target Spec File |",
        "| --- | --- | --- | --- | --- | --- |",
        "| 1 | Apply valid coupon | cart | applies coupon | discounted | `CouponSpecs.swift` |",
        "| 2 | Reject expired coupon | cart | applies expired | error | `ExpiredCouponSpecs.swift` |",
        "| 3 | Save invoice | order | completes | saved | `InvoiceSpecs.swift` |",
        "",
    ]
)


class WorkshopParserTests(unittest.TestCase):
    def test_parse_active_workshop_extracts_slices_scenarios_and_unchecked_tasks(self) -> None:
        parsed = workshop_parser.parse_active_workshop(
            "three-amigos-checkout.md", "file:///ws", SAMPLE_ACTIVE_WORKSHOP
        )
        self.assertEqual(parsed.title, "Three Amigos Workshop Conclusions: Checkout")
        self.assertEqual(parsed.checked_count, 1)
        self.assertEqual(len(parsed.unchecked_tasks), 1)
        self.assertIn("[Vertical]", parsed.unchecked_tasks[0])
        self.assertEqual(len(parsed.slices), 2)
        self.assertEqual(len(parsed.scenarios), 3)
        self.assertEqual(parsed.scenarios[0].target_spec, "CouponSpecs.swift")

    def test_parse_active_workshop_omits_prose_sections_in_compact_output(self) -> None:
        parsed = workshop_parser.parse_active_workshop(
            "three-amigos-checkout.md", "file:///ws", SAMPLE_ACTIVE_WORKSHOP
        )
        output = "\n".join(workshop_parser.format_parsed_workshop(parsed, Path("/d/ws.md")))
        self.assertIn("Apply valid coupon", output)
        self.assertIn("`CouponSpecs.swift`", output)
        self.assertNotIn("Long verbose background prose", output)

    def test_extract_todo_referenced_paths_skips_globs_urls_and_checked_items(self) -> None:
        todo = "\n".join(
            [
                "# TODO",
                "- [ ] **Check module**",
                "  - Update `src/domain/order.py` and `tests/test_order.py`",
                "  - Ignore `tests/**/*.py`, `https://example.com/a/b`, and `plain_token`",
                "- [x] **Done item**",
                "  - Ignore `src/old/done.py`",
            ]
        )
        paths = atdd_cross_check.extract_todo_referenced_paths(todo)
        self.assertEqual(paths, ("src/domain/order.py", "tests/test_order.py"))

    def test_cross_check_classifies_implemented_stashed_and_missing_scenarios(self) -> None:
        parsed = workshop_parser.parse_active_workshop(
            "three-amigos-checkout.md", "file:///ws", SAMPLE_ACTIVE_WORKSHOP
        )
        spec_lines = ['- `Tests/Specs/CouponSpecs.swift` — "Apply valid coupon"']
        stashed = {"stash@{0}": ("Tests/Specs/ExpiredCouponSpecs.swift",)}
        items, ready = atdd_cross_check.cross_check_workshops([parsed], spec_lines, stashed)
        statuses = {item.scenario: item.status for item in items}
        self.assertEqual(statuses["Apply valid coupon"], "Implemented")
        self.assertEqual(statuses["Reject expired coupon"], "Stashed WIP")
        self.assertEqual(statuses["Save invoice"], "Missing")
        self.assertEqual(ready, [])

    def test_cross_check_flags_fully_implemented_workshop_ready_to_close(self) -> None:
        doc = "\n".join(
            [
                "# Workshop Done Soon",
                "| Scenario | Given | When | Then | Target Spec |",
                "| --- | --- | --- | --- | --- |",
                "| Apply valid coupon | cart | applies | discounted | `CouponSpecs.swift` |",
            ]
        )
        parsed = workshop_parser.parse_active_workshop("three-amigos-done.md", "file:///d", doc)
        items, ready = atdd_cross_check.cross_check_workshops(
            [parsed], ['- "Apply valid coupon"'], {}
        )
        self.assertEqual(items[0].status, "Implemented")
        self.assertEqual(ready, ["three-amigos-done.md"])


class CollectStatusIntegrationTests(unittest.TestCase):
    def test_collect_drive_docs_compacts_active_workshop_prose_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            docs = root / "docs"
            (repo / ".agents").mkdir(parents=True)
            docs.mkdir()
            _ = (repo / ".agents" / "project.json").write_text(
                json.dumps({"docs_dir": str(docs)}), encoding="utf-8"
            )
            _ = (docs / "three-amigos-checkout.md").write_text(
                SAMPLE_ACTIVE_WORKSHOP, encoding="utf-8"
            )
            compact, errors = collect_atdd_status.collect_drive_docs(
                drive_dir=docs, repo_root=repo
            )
            self.assertEqual(errors, [])
            joined = "\n".join(compact)
            self.assertIn("parsed active workshop summary", joined)
            self.assertNotIn("Long verbose background prose", joined)

    def test_collect_status_integrates_parsed_workshops_stash_names_and_todo_path_checks(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            docs = root / "docs"
            (repo / ".agents").mkdir(parents=True)
            (repo / "Tests" / "Specs").mkdir(parents=True)
            docs.mkdir()
            _ = (repo / ".agents" / "project.json").write_text(
                json.dumps({"docs_dir": str(docs), "snapshot_profile": "swift-hexagonal"}),
                encoding="utf-8",
            )
            _ = (repo / "Tests" / "Specs" / "CouponSpecs.swift").write_text(
                '@Suite("Checkout")\nstruct CouponSpecs {\n'
                + '    @Test("Apply valid coupon")\n    func applies() {}\n}\n',
                encoding="utf-8",
            )
            _ = (docs / "todo.md").write_text(
                "- [ ] **Review**\n"
                + "  - `Tests/Specs/CouponSpecs.swift` and `Tests/Specs/Ghost.swift`\n",
                encoding="utf-8",
            )
            _ = (docs / "three-amigos-checkout.md").write_text(
                SAMPLE_ACTIVE_WORKSHOP, encoding="utf-8"
            )

            responses: dict[tuple[str, ...], tuple[int, str, str]] = {
                ("status", "-s"): (0, "", ""),
                ("stash", "list"): (0, "stash@{0}: WIP expired coupon", ""),
                ("stash", "show", "--stat", "stash@{0}"): (0, "ExpiredCouponSpecs.swift | 5 +++--", ""),
                ("stash", "show", "--name-only", "stash@{0}"): (0, "Tests/Specs/ExpiredCouponSpecs.swift", ""),
            }

            def fake_git(args: list[str], _cwd: Path) -> tuple[int, str, str]:
                return responses.get(tuple(args), (1, "", "unexpected"))

            lines, errors = collect_atdd_status.collect_status(repo, git_runner=fake_git)
            self.assertEqual(errors, [])
            joined = "\n".join(lines)
            self.assertIn("=== PRE-CROSS-CHECK SUMMARY ===", joined)
            self.assertIn("[Implemented] `three-amigos-checkout.md`: Apply valid coupon", joined)
            self.assertIn("[Stashed WIP] `three-amigos-checkout.md`: Reject expired coupon", joined)
            self.assertIn("[Missing] `three-amigos-checkout.md`: Save invoice", joined)
            self.assertIn("[exists] `Tests/Specs/CouponSpecs.swift`", joined)
            self.assertIn("[missing] `Tests/Specs/Ghost.swift`", joined)


if __name__ == "__main__":
    unittest.main()
