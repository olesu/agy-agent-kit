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
3. **Verify, Layer-Diff Gate & Pre-Review Bundle:**
   - Run the repository's full verification script once, then run
     `prepare_review_bundle.py --repo <path> --mode tidy --output`
     `<artifact-dir>/scratch/review-bundle.md` (executes the `tidy` Layer-Diff
     Gate, computes `needs_atdd_reviewer` and `code_reviewer_model`, splits
     mechanical test `--stat`, and writes the shared bundle file).
4. **Review Gate & Handoff:**
   - Point `code-reviewer` (`Model` set to `code_reviewer_model`) at
     `<artifact-dir>/scratch/review-bundle.md` instead of re-emitting diffs.
   - When `needs_atdd_reviewer` is `true`, run `atdd-reviewer`
     (`Model: "flash"`) in parallel against the same bundle file.
   - Stop for human review and commit before layering any behavioral slice on
     top.
