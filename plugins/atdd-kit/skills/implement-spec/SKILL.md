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

## Constraints & Guardrails

- **Spec & Gate Integrity (STRICT):** Never edit or weaken acceptance specs,
  lint configs, or verification scripts without explicit user approval. Treat
  failing specs and lint/verification checks as the contract to fulfill.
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

1. **Read Failing Specs:**
   - Inspect failing tests in the repo's specs directory without modifying them.
   - Extract the exact compiler error or failing assertion.

2. **Implement Minimal Code (TDD):**
   - If the spec only requires a missing DSL declaration or signature, implement
     **only** that in the DSL or driver layer.
   - Implement driver code, domain entities/ports/services, adapters, or UI
     **only** when the spec's assertions or execution explicitly require them.
   - Add or update focused unit tests for every new or modified domain,
     adapter, or UI component.

3. **Verify, Refactor, Review, and Stop for Human Review:**
   - Run the repository's fast test command for the inner loop, then run the
     full verification script from `GEMINI.md`.
   - Once green, invoke the `refactorer` subagent (following the `refactor`
     skill) on the changed files and re-run the verification script.
   - Run a read-only `code-reviewer` subagent against `GEMINI.md` (and an
     `atdd-reviewer` subagent whenever specs, DSL, or driver files changed),
     then stop and present results once verification passes green.
