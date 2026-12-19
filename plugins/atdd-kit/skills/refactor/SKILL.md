---
name: refactor
description: >-
  Safely refactors code to improve readability, separation of concerns, and
  decoupling without changing observable behavior, while preserving Hexagonal
  boundaries and running the repository verification and review gates.
---

# Safe Refactoring Workflow

Use this skill for `[Tidy]` structural work—both post-green refactoring and
standalone pre-feature prep passes (e.g., extracting a seam/port, renaming, or
reorganizing before a behavioral or boundary slice)—without
changing observable functionality. Read the active repository's `GEMINI.md` for
layer paths, language/concurrency rules, and test/verify commands.

## Objectives

1. **Readability:** Clarify intent with small, single-purpose functions, shallow
   nesting, early returns, and domain-accurate naming; remove duplication and
   dead code.
2. **Separation of Concerns:** Keep domain logic focused on business rules and
   use-case orchestration, adapters on wire/storage translation, UI on
   presentation state, and test DSL/drivers on thin test translation; apply
   the same cohesion bar to test infrastructure (fake servers, harnesses,
   test doubles), treating large or growing files as a bundled-concern smell
   rather than enforcing arbitrary line caps.
3. **Reduce Coupling:** Depend on narrow domain ports rather than concrete
   adapters or fat interfaces; eliminate hidden side effects and redundant
   aliases.

## Guardrails

- **Tidy First? (Pre-Task Prep):** Scope pre-task tidying strictly to the
  seam needed for the upcoming slice (no speculative whole-file cleanup), stop
  for review/commit after tidying, and confirm the target task is simpler
  before layering behavioral edits on top.
- **Green-to-Green Without Redundant Full Runs:**
  - Post-green from `implement-spec`: trust the caller's confirmed-green
    baseline, verify each small structural change with fast targeted tests, and
    leave the single final full verification run to `implement-spec`.
  - Standalone `[Tidy]`: confirm a green baseline with fast targeted tests on
    a clean working tree (or full verification if unsure), run fast targeted
    tests after each structural edit, and run full verification plus
    `check_layer_diff` (`mode: "tidy"`) once at the end.
- **Zero Behavior Change:** Never mix feature work or bug fixes with
  refactoring, and never weaken assertions or edit acceptance specs to make a
  refactor pass.
- **Wide Mechanical `[Tidy]` Sweeps Allowed:** High file or line counts are
  valid in a single `[Tidy]` iteration when applying one uniform structural
  transformation with zero behavior change and all existing tests stay green.
- **Architecture & Hygiene (`GEMINI.md`):** Preserve Hexagonal boundaries,
  strict concurrency rules, boundary error contracts, and minimal DTO decoding.
- **Standalone Review Gate:** For standalone `[Tidy]`, once full verification
  and `check_layer_diff` (`mode: "tidy"`) pass, capture the diff and gate
  report and pass both directly to `code-reviewer` (`Model: "flash"`, running
  `atdd-reviewer` with `Model: "flash"` in parallel if specs, DSL, or drivers
  changed) before stopping for human review.
