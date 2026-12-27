# ATDD & Hexagonal Architecture Rules

Read `GEMINI.md` and `.agents/project.json` for local folder paths, stack
rules, verification commands, and external ATDD docs.

## Spec & Gate Integrity (STRICT)

- Never edit or weaken acceptance specs, lint configs, or verification scripts
  without explicit user approval.
- Enforce the deterministic Layer-Diff Gate (`check_layer_diff` or
  `verify --mode <mode>`) before review to block out-of-mode
  edits and unapproved protected-path changes.
- Keep acceptance specs protected by default: either commit new failing specs
  before implementing, or pass `--allow-protected <exact-spec-path>` only for
  user-approved spec additions after proving Red first.

## Minimal Implementation (Strict ATDD / YAGNI)

- Work on **one failing spec at a time** and implement **only** what is
  strictly required to make it compile and pass.
- Never write production code before a spec or unit test fails for the right
  reasons; if a new spec passes with no production changes, run a temporary
  mutation check to prove it fails when the targeted guard/logic is removed.
- Add or update focused unit tests for every changed production rule.

## Hexagonal Boundaries

- Keep domain entities, services, and driven ports pure and isolated from UI
  frameworks; wire infrastructure adapters at the composition root.
- Keep UI layers and test drivers thin: call a single domain application/use-case
  service entry point rather than depending directly on driven ports.
- Separate pure synchronous translation into small concrete types (Functional
  Core) and keep async coordinators thin with injected non-determinism.

## ATDD Workflow

1. Run the `implement-spec` pre-edit scope check (`Concept`, `Mode`,
   `Tripwires`), halting at Level 1 before green if a tripwire fires.
2. Implement the minimal slice plus focused unit tests obeying
   `implement-spec`'s canonical boundary, security, and unit-testing standards.
3. Run fast targeted tests until green; run `refactorer` (`refactor`) only for
   non-trivial diffs, then run the full verification command and
   `check_layer_diff` once.
4. Pass the diff and Layer-Diff Gate report to `code-reviewer` (and
   `atdd-reviewer` in parallel when specs, DSL, or drivers changed), then stop
   for human review.
