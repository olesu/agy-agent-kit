---
name: implement-spec
description: >-
  Executes the ATDD workflow by reading failing acceptance specs, implementing
  the minimal required code (DSL, driver, domain, adapters, or UI), adding unit
  tests, refactoring, and running the repository verification and review gates.
---

# Implement Spec Workflow

Use this skill to implement features from acceptance specifications using
Hexagonal Architecture and strict Acceptance Test-Driven Development (ATDD).
Read the repository's `GEMINI.md` and `.agents/project.json` for local directory
paths, stack rules, and test/verify commands.

## Work-Item Types (Never Blend in One Iteration)

Size every iteration around **one conceptual unit** (expressible in **1
sentence without a compound "and"**), rather than raw LOC limits. Distinguish
behavioral changes (strict cognitive budget) from uniform structural changes
(wide mechanical blast radius allowed when behavior is unchanged):

- **`[Vertical]` (default — ATDD):** One behavioral rule driven by a failing
  acceptance spec. Touching `DSL/Driver + Domain + minimal UI` is valid when it
  represents one concept and reuses existing ports, stubs, or adapters.
- **`[Adapter Integration]` (technology boundary):** Implementing or hardening a
  real technology adapter (HTTP, OAuth, credentials/Keychain,
  filesystem/database storage) behind an established domain port, driven by a
  **user-authored or user-approved failing integration test** against a
  mocked/stubbed external boundary. Never bundle a new real technology adapter
  into a feature `[Vertical]`.
- **`[E2E]` (out-of-process harness):** Building or extending an
  out-of-process end-to-end harness (test runner, fake external
  servers/processes, launch configuration) and the journey tests that drive
  the real app through its UI or public entry point, driven by a
  **user-authored or user-approved failing journey test**. Touch UI only for
  test hooks (e.g., accessibility identifiers or CLI/DOM hooks) and the
  composition root only for test launch wiring; split any domain or adapter
  change into its own `[Vertical]` or `[Adapter Integration]`.
  Start a new harness with a walking skeleton (one smoke journey) before adding
  journeys.
- **`[Tidy]` (structural — zero behavior change):** One coherent structural
  transformation (rename, extract seam/port, move files, reorganize). Wide
  mechanical blast radius is allowed because behavior is unchanged and existing
  tests stay green. Valid both post-green (`refactor`) and as a standalone
  pre-feature prep pass.

## Constraints & Guardrails

- **Spec & Gate Integrity (STRICT):** Never edit or weaken acceptance specs,
  lint configs, or verification scripts without explicit user approval. Treat
  failing specs and lint/verification checks as the contract to fulfill.
- **Sizing & Escalation (Level 1 Halt Is Valid):** Stopping at Step 1.5 (Level
  1) before reaching green is a **valid, expected stop outcome** whenever a
  tripwire fires—never force an oversized or entangled change to completion.
- **Mid-Flight Scope Drift Halt:** If implementation reveals an unmentioned
  dependency, a non-trivial prerequisite `[Tidy]` refactor, or a second
  concept, halt immediately and escalate to Level 1 with a split proposal.
- **Adapter Integration Boundary:** Never implement real adapter code for
  `[Adapter Integration]` without a user-authored or user-approved failing
  integration test against a mocked/stubbed external boundary; if missing,
  draft the test and pause for user approval. Apply the same rule to `[E2E]`
  harness code and its failing journey test.
- **Minimal Implementation (Strict TDD / YAGNI):** Work on one failing spec at
  a time. Implement **only** what is strictly required to make it
  compile/type-check and pass; never write production code before a spec or
  unit test fails for the right reasons.
- **Mutation Check on Existing Behavior:** If a newly added spec turns green
  after DSL/driver wiring with no production code changes, temporarily remove or
  invert the targeted production guard/logic, run the filtered spec test to
  prove it fails for the right reason, then restore it and re-verify.
- **Hexagonal Boundaries:** Keep domain layers isolated from UI frameworks; keep
  UI view models and test drivers calling a single domain application/use-case
  entry point; separate pure synchronous translation (Functional Core) from
  thin async orchestrators with injected non-determinism.
- **Review Boundary:** Always halt and present changes immediately once the
  verification command, Layer-Diff Gate, and review gate succeed.

## Quality Standards (Canonical)

These standards apply to all domain, adapter, UI, and test code (unit,
integration, and E2E) created or modified during ATDD execution:

- **Cohesion & Separation of Concerns (Production & Test Infrastructure):**
  - Apply the same cohesion and separation-of-concerns bar to fake servers,
    test harnesses, and test doubles as to production code.
  - Treat large or growing files as a smell to check for bundled concerns
    (e.g., codecs, routing, connection lifecycles, or framework shells) rather
    than enforcing arbitrary line caps.
- **Boundary & Security Hygiene:**
  - Wrap raw infrastructure or serialization errors at the adapter boundary.
  - Handle protocol error payloads safely, preserving safe error codes without
    leaking secrets.
  - Map cancellation cleanly so UI async loaders ignore cancellation instead of
    surfacing error states.
  - Decode only fields used by the adapter or domain in DTOs.
  - Disable caching on sensitive auth requests and redact secrets in debug
    descriptions.
- **Unit-Testing Quality:**
  - Write focused unit tests for every new or changed production rule.
  - Use strong behavioral assertions: assert value correlation, uniqueness, key
    collaborator arguments, and exhaustive error descriptions (not just
    non-emptiness).
  - Cover boundary and failure paths: malformed or missing keys, empty strings
    (`""`), thrown dependency errors, and both 4xx and 5xx responses (using
    parameterized tests where supported).
  - Keep single-concern tests with AAA locality: pass any value checked in
    Assert explicitly in Arrange rather than hiding asserted inputs behind
    helper defaults.
  - Listen to test friction: treat ceremony stubs, spy-and-reparse plumbing for
    generated values, splitting one type's tests across files, or oversized
    test suites hitting lint length limits as signals to decompose the
    production type or prune redundant collaborator tests after extractions—do
    not paper over suite bloat with mechanical splits.
  - Use DRY, parameterized test helpers instead of duplicated inline stubs.
- **E2E & Boundary-Test Isolation & Lifecycle:**
  - Override every live-config fallback and default external endpoint (e.g.,
    CLI/launch args or env vars over `.env`, config files, `.xcconfig`, or
    `Info.plist`) so mocked-boundary and E2E tests can never silently hit real
    external services.
  - Enforce LIFO teardown ordering (stop client/app processes before shutting
    down local fake servers or harnesses) to prevent teardown races, spurious
    connection errors, and leaked processes.

## Step-by-Step Execution

### Step 1: Read Failing Specs or Identify Work Item

- Inspect the failing acceptance spec (`[Vertical]`), mocked-boundary
  integration test (`[Adapter Integration]`), failing journey test (`[E2E]`),
  or structural target (`[Tidy]`) without modifying existing specs.
- Extract the exact compiler/type error, failed assertion, or structural goal.

**Red-Spec Handoff (Protected Specs):** When introducing new acceptance
scenarios from a finalized Three Amigos workshop, use one of two explicit paths:

- **Path A — Pre-committed Red Spec (default):** Author and commit (or freeze)
  the failing spec before running `implement-spec`, so
  `check_layer_diff --mode vertical` passes with zero `allow_protected`
  overrides.
- **Path B — User-Approved Single-Commit Red -> Green:** When the user
  explicitly asks to author new scenario(s) and implement them in one
  reviewable commit, write the spec first, run the targeted test to confirm it
  fails for the right reason (Red) before editing production code, never weaken
  or edit existing scenarios or newly approved assertions once implementation
  starts, and pass `allow_protected` with the **exact approved spec file path**
  (never a blanket glob like `tests/specs/**` when a single file suffices).

### Step 1.5: Pre-Edit Scope Check & Escalation Ladder

Before the first file edit, emit this mandatory 3-line check:

```text
Concept: <1 sentence describing one conceptual unit, no compound "and">
Mode: Vertical | Adapter Integration | E2E | Tidy
Tripwires: None (proceeding) | <tripwire -> halting to split>
```

Follow the matching escalation level (**Silent Proceed, Loud Escalate**):

- **Level 0 — Clean Single Concept (`Tripwires: None`):** Proceed silently
  with no permission prompt. Implement, add unit tests, conditionally refactor,
  verify, run gates, and stop for human review.
- **Level 1 — Tripwire Fires (Halt Before Green):** Fires on:
  1. Multi-concept spec or bundled TODO item needing a compound "and" (split
     independent primitives/tasks into separate single-concept commits).
  2. New real technology adapter bundled into a feature `[Vertical]`.
  3. Hidden non-trivial prerequisite `[Tidy]` refactor (**Tidy First?**):
     fire when touching a bloated or multi-responsibility production/test file
     where tidying the immediate seam in a separate `[Tidy]` commit first will
     genuinely simplify the upcoming slice and its review; skip pre-task
     tidying when the target change is already small and localized.
  4. Mid-flight scope drift discovering an unmentioned dependency or second
     concept.
  Halt immediately before editing production code (or immediately when
  discovered mid-flight). Name the exact tripwire and entangled concepts, and
  propose 2-3 ordered single-concept slices with the recommended first slice on
  top. Default preference is always to review/split the acceptance spec first
  (or split out `[Tidy]` / `[Adapter Integration]`). Wait for user confirmation.
- **Level 2 — Irreducible Spec Fallback (Autonomous Pure TDD + Option A):**
  Triggered **only** after the user reviews a Level 1 halt and agrees the spec
  cannot be split further. Approving Level 2 pre-authorizes:
  - **Autonomous inner TDD loop:** Run the internal pure-TDD red-green-refactor
    unit-test loop beneath the red acceptance spec without pulling the user into
    each micro-TDD step (pausing only if a genuinely new unpredicted concept
    emerges).
  - **Commit-as-you-go logical commits (Option A):** Use `git-commit` after each
    green internal increment (`refactor(...)` prep -> `feat(domain)` pure core +
    unit tests -> `feat(...)` wiring + green acceptance spec). Keep the
    not-yet-passing acceptance spec unstaged during intermediate commits, stage
    explicit file paths only, run `check_layer_diff` with `staged_only: true`
    (CLI: `--staged` or `--staged-only`) to verify staged boundaries, confirm
    each intermediate commit passes type checks and targeted unit/existing
    tests, and run Step 3 on the final green wiring commit before presenting
    the commit log for review.
- **`[Adapter Integration]` Entry Check:** Confirm a user-authored or
  user-approved failing mocked-boundary integration test exists before editing
  adapter production code; if missing, draft the test and pause for user
  approval.
- **`[E2E]` Entry Check:** Confirm a user-authored or user-approved failing
  journey test (the smoke journey for a walking skeleton) exists before editing
  harness code; if missing, draft the test and pause for user approval.

### Step 2: Implement Minimal Code (TDD)

- If a `[Vertical]` spec only requires a missing DSL declaration or signature,
  implement **only** that in the DSL or driver layer.
- Implement driver code, domain entities/ports/services, adapters, or UI
  **only** when the active slice's assertions or execution explicitly require
  them.
- Add or update focused unit tests obeying `Quality Standards (Canonical)` (or
  preserve green tests with zero behavior change for `[Tidy]`).

### Step 3: Verify, Conditional Refactor, Layer-Diff Gate, and Review

1. **Confirm Green:** Run the repository's fast targeted test command during
   the TDD loop until all targeted tests pass.
2. **Conditional Refactor (`refactorer`):**
   - **Skip `refactorer`** for trivial diffs (e.g., DSL/driver-only wiring or
     clean single-file changes roughly `<= 30` lines).
   - **Invoke `refactorer`** (`Model: "inherit"`) only for
     non-trivial diffs (multi-file changes, new domain/adapter/UI logic, or
     visible duplication/coupling). Pass the confirmed-green status, changed
     file paths, and fast test command; `refactorer` runs fast targeted tests
     only, leaving the single full verification run to Step 3.3.
3. **Single Full Verification + Layer-Diff Gate + Pre-Review Bundle:**
   - Run the repository's full verification script **once**, then run
     `prepare_review_bundle.py` (which executes the Layer-Diff Gate, computes
     deterministic `needs_refactorer`, `needs_atdd_reviewer`,
     `atdd_reviewer_model`, and `code_reviewer_model` routing, splits large
     mechanical test `--stat` summaries, includes untracked files, and writes
     a shared bundle file):

     ```sh
     python3 -B ~/.gemini/config/plugins/atdd-kit/skills/implement-spec/scripts/prepare_review_bundle.py --repo <path> --mode <mode> [--staged|--staged-only] [--allow-protected <exact-path>] --output <artifact-dir>/scratch/review-bundle.md
     ```

   - For gate-only checks without generating a bundle, `check_layer_diff` (MCP
     tool with `repo_path` and `mode`: `vertical`, `adapter`, `e2e`, or `tidy`)
     remains available:

     ```sh
     python3 -B ~/.gemini/config/plugins/atdd-kit/skills/implement-spec/scripts/check_layer_diff.py --repo <path> --mode <mode> [--staged|--staged-only] [--allow-protected <exact-path>]
     ```

   - Pass `allow_protected` (CLI: `--allow-protected <exact-path>`) **only**
     for exact protected file path(s) the user explicitly approved editing —
     never broad globs when specific files suffice. Halt if verification or
     the Layer-Diff Gate fails.
4. **Parallel Review Gate (Shared Bundle File):**
   - Point reviewer subagent(s) at `<artifact-dir>/scratch/review-bundle.md`
     so they read it directly instead of re-emitting diffs in prompts, and
     follow the routing printed by `prepare_review_bundle.py`:
     - Invoke `code-reviewer` (`Model` set to `code_reviewer_model`: `"flash"`
       or `"inherit"`) against `GEMINI.md`.
     - When `needs_atdd_reviewer` is `true`, invoke `atdd-reviewer` (`Model`
       set to `atdd_reviewer_model`: `"flash"` or `"inherit"`, following
       `atdd-review`) **in parallel** in the same turn.
   - Stop and present results for human review. When the completed change is
     the final slice of a `three-amigos-*.md` workshop doc, remind the user
     to check `README.md` and example configs for drift (if CLI flags, schemas,
     or UI keybindings changed) and offer to flip the workshop doc to
     `Status: done` via `save_workshop_doc` with `overwrite: true` so future
     `whats-next` runs summarize it instead of dumping it in full.
