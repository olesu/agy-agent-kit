---
name: refactor
description: >-
  Runs standalone ATDD and Hexagonal Tidy refactors by scoping the structural
  change, applying mechanical sweeps directly or delegating judgment-heavy
  edits to refactorer, and running full verification, check_layer_diff in tidy
  mode, and the ATDD review gate. Use only in ATDD or Hexagonal repositories.
---

# ATDD Standalone Tidy Workflow

Use this skill for standalone `[Tidy]` structural work in ATDD / Hexagonal
repositories (such as pre-feature seam extraction, renaming, or reorganizing
with zero behavior change). General refactoring principles and green-to-green
rules live in `refactorer`.

## Steps

1. **Scope the `[Tidy]` Pass:**
   - Read the active repository's `GEMINI.md` and `.agents/project.json` for
     layer paths, language/concurrency rules, and verification commands.
   - For pre-feature **Tidy First?** prep, scope strictly to the seam needed
     for the upcoming slice (no speculative whole-file cleanup).
   - Wide mechanical `[Tidy]` sweeps are valid for one uniform
     zero-behavior-change transformation while all existing tests stay green.
2. **Execute Green-to-Green Edits:**
   - For **mechanical, pre-specified `[Tidy]` sweeps** (uniform renames,
     signature/type migrations, or file moves whose exact edits are already
     determined), apply the edits directly in parallel batches and run the fast
     test command instead of spawning `refactorer`.
   - For **structural or judgment-heavy refactors** (decomposition, extracting
     seams/helpers, simplifying control flow, or untangling coupling), invoke
     `refactorer` (`Model: "inherit"`) with the target scope, fast test
     command, and Hexagonal boundary, concurrency, and hygiene constraints from
     `GEMINI.md`.
   - Never mix behavioral edits into `[Tidy]`, and never edit or weaken
     acceptance specs or lint configs without explicit user approval.
3. **Verify & Layer-Diff Gate:**
   - Run the repository's full verification script once, then call
     `check_layer_diff` (`mode: "tidy"`).
4. **Review Gate & Handoff:**
   - Capture the diff (for large mechanical test sweeps, inline production and
     driver diffs plus `git diff --stat` for mechanical test updates so
     reviewers can inspect test files on demand) and the Layer-Diff Gate
     report, and pass both directly to `code-reviewer` (`Model: "flash"`).
   - Run `atdd-reviewer` (`Model: "flash"`) in parallel whenever specs, DSL, or
     driver behavior changed; skip it when the only driver-layer edit is a
     mechanical signature update in the test composition root (e.g.,
     `TestEnvironment` or test fixtures/conftest).
   - Stop for human review and commit before layering any behavioral slice on
     top.
