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
reorganizing before a `[Vertical]` or `[Adapter Integration]` slice)—without
changing observable functionality. Read the active repository's `GEMINI.md` for
layer paths, language/concurrency rules, and test/verify commands.

## Objectives

1. **Readability:** Clarify intent with small, single-purpose functions, shallow
   nesting, early returns, and domain-accurate naming; remove duplication and
   dead code.
2. **Separation of Concerns:** Keep domain logic focused on business rules and
   use-case orchestration, adapters on wire/storage translation, UI on
   presentation state, and test DSL/drivers on thin test translation.
3. **Reduce Coupling:** Depend on narrow domain ports rather than concrete
   adapters or fat interfaces; eliminate hidden side effects and redundant
   aliases.

## Guardrails

- **Green-to-Green Only:** Run the repository's full verification script before
  starting, use fast targeted test runs after each small structural change, and
  re-run the full verification script before the review gate.
- **Zero Behavior Change:** Never mix feature work or bug fixes with
  refactoring, and never weaken assertions or edit acceptance specs to make a
  refactor pass.
- **Wide Mechanical `[Tidy]` Sweeps Allowed:** High file or line counts are
  valid in a single `[Tidy]` iteration when applying one uniform structural
  transformation with zero behavior change and all existing tests stay green.
- **Architecture & Hygiene (`GEMINI.md`):** Preserve Hexagonal boundaries,
  strict concurrency rules, boundary error contracts, and minimal DTO decoding.
- **Review Gate:** Once full verification is green, run the deterministic
  Layer-Diff Gate (`check_layer_diff` MCP tool or CLI with `mode: "tidy"` /
  `--mode tidy`) to confirm no protected files were modified, then invoke a
  read-only `code-reviewer` subagent (and an `atdd-reviewer` subagent if specs,
  DSL, or driver files changed) before stopping for human review.
