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
Read the repository's `GEMINI.md` (and `.agents/project.json` if present) for
concrete directory paths, stack rules, and test/verify commands.

## Work-Item Types (Never Blend in One Iteration)

Size every iteration around **one conceptual unit** (expressible in **1
sentence without a compound "and"**), rather than raw LOC limits. Distinguish
behavioral changes (strict cognitive budget) from uniform structural changes
(wide mechanical blast radius allowed when behavior is unchanged):

- **`[Vertical]` (default — ATDD):** One behavioral rule driven by a failing
  acceptance spec. Touching `DSL/Driver + Domain + minimal UI` is valid when it
  represents one concept and reuses existing ports, stubs, or adapters.
- **`[Adapter Integration]` (technology boundary):** Implementing or hardening a
  real technology adapter (HTTP, OAuth, Keychain, storage) behind an
  established domain port, driven by a **user-authored or user-approved failing
  integration test** against a mocked/stubbed external boundary. Never bundle a
  new real technology adapter into a feature `[Vertical]`.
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
  draft the test and pause for user approval.
- **Minimal Implementation (Strict TDD / YAGNI):** Implement **only** what is
  strictly required to make the current failing spec compile and pass. Never
  speculate or build domain entities, services, ports, or adapters ahead of
  what the current spec demands.
- **Strict Red-Green & Unit Coverage:** Never write production code before a
  spec or test is failing for the right reasons, and work on one failing spec
  at a time. Any new or modified domain, adapter, or UI behavior must have
  focused unit tests with strong behavioral assertions (correlation, uniqueness,
  key collaborator arguments, exhaustive error descriptions), boundary/failure
  coverage (malformed/missing keys, `""`, thrown dependency errors, 4xx/5xx),
  and DRY parameterized test helpers.
- **Mutation Check on Existing Behavior:** If a newly added spec turns green
  after DSL/driver wiring with no production code changes, temporarily remove or
  invert the targeted production guard/logic, run the filtered spec test to
  prove it fails for the right reason, then restore it and re-verify.
- **Hexagonal Architecture & Boundary Hygiene:** Never import UI frameworks into
  the domain layer. Keep business rules and use-case orchestration in domain
  services, ensure UI view models and test drivers call a single domain
  application service entry point, wrap raw adapter boundary errors, handle
  protocol error payloads safely, decode only used DTO fields, disable caching
  on sensitive auth requests, and redact secrets in debug descriptions.
- **Review Boundary:** Always halt and present changes immediately once the
  verification command and review gate succeed.

## Step-by-Step Execution

### Step 1: Read Failing Specs or Identify Work Item

- Inspect the failing acceptance spec (`[Vertical]`), mocked-boundary
  integration test (`[Adapter Integration]`), or structural target (`[Tidy]`)
  without modifying existing specs.
- Extract the exact compiler error, failed assertion, or structural goal.

### Step 1.5: Pre-Edit Scope Check & Escalation Ladder

Before the first file edit, emit this mandatory 3-line check:

```text
Concept: <1 sentence describing one conceptual unit, no compound "and">
Mode: Vertical | Adapter Integration | Tidy
Tripwires: None (proceeding) | <tripwire -> halting to split>
```

Follow the matching escalation level (**Silent Proceed, Loud Escalate**):

- **Level 0 — Clean Single Concept (`Tripwires: None`):** Proceed silently
  with no permission prompt. Implement, add unit tests, refactor, verify, run
  review gates, and stop for human review.
- **Level 1 — Tripwire Fires (Halt Before Green):** Fires on:
  1. Multi-concept spec needing a compound "and".
  2. New real technology adapter bundled into a feature `[Vertical]`.
  3. Hidden non-trivial prerequisite `[Tidy]` refactor.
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
    green internal increment (e.g., `refactor(...)` prep -> `feat(domain)` pure
    core + unit tests -> `feat(...)` wiring + green acceptance spec). Keep the
    not-yet-passing acceptance spec unstaged during intermediate commits, stage
    explicit file paths only, run the Layer-Diff Gate with `staged_only: true`
    (or `--staged`) to verify staged boundaries, confirm each intermediate
    commit compiles and passes targeted unit/existing tests, and run the full
    verification script, `refactorer`, Layer-Diff Gate, and
    `code-reviewer`/`atdd-reviewer` gates on the final green wiring commit before
    presenting the commit log for review.
- **`[Adapter Integration]` Entry Check:** Confirm a user-authored or
  user-approved failing mocked-boundary integration test exists before editing
  adapter production code; if missing, draft the test and pause for user
  approval.

### Step 2: Implement Minimal Code (TDD)

- If a `[Vertical]` spec only requires a missing DSL declaration or signature,
  implement **only** that in the DSL or driver layer.
- Implement driver code, domain entities/ports/services, adapters, or UI
  **only** when the active slice's assertions or execution explicitly require
  them.
- Add or update focused unit tests for every new or modified domain, adapter,
  or UI component (or preserve green tests with zero behavior change for
  `[Tidy]`).

### Step 3: Verify, Refactor, Layer-Diff Gate, Review, and Stop

- Run the repository's fast test command for the inner loop, then run the full
  verification script from `GEMINI.md`.
- Once green, invoke the `refactorer` subagent (following the `refactor` skill)
  on the changed files and re-run the verification script.
- Run the deterministic **Layer-Diff Gate** before invoking reviewers:
  - Call the `check_layer_diff` MCP tool (from `atdd-kit`) with `repo_path`
    and `mode` (`vertical`, `adapter`, or `tidy`), or pass `--mode <mode>` to
    the verification script (`verify --mode <mode>`).
  - If the MCP server is unavailable, run the CLI fallback inside the sandbox
    (retrying with `BypassSandbox: true` only if `~/.gemini/config/` or `git` is
    blocked):

    ```sh
    python3 -B \
      ~/.gemini/config/plugins/atdd-kit/skills/implement-spec/scripts/check_layer_diff.py \
      --mode <mode>
    ```

  - Pass `allow_protected` (or `--allow-protected <path>`) **only** for
    protected paths the user explicitly approved editing. If the gate fails,
    halt and resolve the boundary violation or seek user approval before review.
- Run a read-only `code-reviewer` subagent against `GEMINI.md` (and an
  `atdd-reviewer` subagent whenever specs, DSL, or driver files changed), then
  stop and present results once verification passes green.
