---
name: atdd-review
description: >-
  Reviews acceptance specs, DSLs, and ATDD test drivers for story alignment,
  non-trivial assertions, ubiquitous domain language, and Hexagonal driver
  honesty.
---

# ATDD Spec, DSL & Driver Review

Use this skill via the read-only `atdd-reviewer` subagent whenever acceptance
spec, DSL, or driver files are added or modified. Check the active repository's
`GEMINI.md` (and `.agents/project.json` if present) for exact directory paths and
actor/driver names.

## Review Checklist

1. **Story & Intent Alignment (Specs)**
   - Does the suite/test description accurately match the user story and what
     the test actually asserts?
   - Are Given/When/Then steps free of incidental setup from unrelated stories?
   - Is each spec focused on a single conceptual rule (no compound "and"
     bundling multiple independent behaviors)?
   - Is the business acceptance spec free of real technology adapter coupling
     (HTTP, OAuth, Keychain, or storage mechanics that belong in
     `[Adapter Integration]` tests behind a domain port)?

2. **Non-Trivial Assertions (Specs + Drivers)**
   - Do the `Then` assertions prove the story's core behavior actually occurred
     rather than passing trivially via defaults or side effects?
   - Are negative/boundary cases verified without silently masking errors?
   - Do drivers avoid blanket `catch` blocks that turn unexpected downstream
     errors into expected error/retry states? Unexpected errors must fail the
     test.
   - Would the spec actually fail if the specific behavior under test were
     removed or bypassed?

3. **DSL Abstraction & Ubiquitous Language (DSL)**
   - Do actor DSLs speak pure business/domain language with no leakage of OAuth,
     HTTP, URLs, DTOs, or UI implementation details?

4. **Driver Honesty & Hexagonal Wiring (Drivers)**
   - Do drivers delegate to a single domain application/use-case service entry
     point rather than faking domain state or bypassing the domain layer?
   - Do they wire real adapters against stubbed external boundaries where
     applicable?

## Output Format

Report findings concisely with exact `file://` links:

- **Must Fix:** Story misalignment, multi-concept or adapter-coupled specs,
  trivial/tautological assertions, DSL leaks, or faked driver state.
- **Should Consider:** Naming, clarity, or missing edge-case coverage.
- **Looks Good:** What aligns well.
