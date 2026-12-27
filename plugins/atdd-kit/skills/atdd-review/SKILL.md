---
name: atdd-review
description: >-
  Reviews acceptance specs, DSLs, and ATDD test drivers for story alignment,
  non-trivial assertions, ubiquitous domain language, and Hexagonal driver
  honesty.
---

# ATDD Spec, DSL & Driver Review

Use this skill via the read-only `atdd-reviewer` subagent (`Model: "flash"`)
whenever acceptance spec, DSL, or driver files are added or modified—running it
in parallel with `code-reviewer` and passing the diff and Layer-Diff Gate
report directly in the prompt.

The authoritative checklist lives in `atdd-reviewer` and covers four axes:

1. **Story & Intent Alignment (Specs):** Single conceptual rule, story match,
   declarative domain wording (no internal IDs, raw enum literals, or config
   mechanics), key warning/failure outcomes covered, and no incidental setup or
   real adapter coupling.
2. **Non-Trivial Assertions (Specs + Drivers):** Meaningful `Then` checks, no
   blanket `catch`/`except` masking unexpected errors, no hidden assertions in
   DSL steps, no tautological production-helper oracles in test setup, and
   mutation resistance.
3. **DSL Abstraction & Ubiquitous Language (DSL):** Pure domain vocabulary with
   no internal IDs, raw enum literals, HTTP, OAuth, URL, DTO, or UI leakage.
4. **Driver Honesty & Hexagonal Wiring (Drivers):** Single domain use-case
   entry point with honest adapter/stub wiring, no stdout/log scraping in
   in-process drivers, and zero faked domain state.
