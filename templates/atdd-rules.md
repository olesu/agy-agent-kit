# ATDD & Hexagonal Architecture Rules

Read the active repository's `GEMINI.md` (and `.agents/project.json` if present)
for concrete folder paths, language/concurrency rules, verification commands,
and external ATDD documentation directories.

## Spec & Gate Integrity (STRICT)

- Never edit or weaken acceptance specs inside the repository's specs folder
  without explicit user approval.
- Never edit or weaken lint configs or verification scripts without explicit
  user approval.
- Enforce the deterministic Layer-Diff Gate (`check_layer_diff` or
  `verify --mode <vertical|adapter|tidy>`) before review so out-of-mode layer
  edits and unapproved protected-path edits are blocked.
- Treat failing acceptance specs and lint/verification checks as the contract to
  fulfill.

## Minimal Implementation (Strict TDD / YAGNI)

- Implement **only** what is strictly required to make the current failing spec
  compile and pass.
- Do not anticipate future requirements or create domain entities, services,
  ports, or adapters until a spec explicitly demands them.
- If a failing test only requires a DSL type or method declaration, implement
  only that declaration.
- Never write production code before a spec or unit test is failing for the
  right reasons; work on **one failing spec at a time**.
- **Mutation check when production code didn't change:** If a new spec passes
  after wiring DSL/driver code without modifying production code, temporarily
  remove or invert the targeted production logic under test, run the filtered
  test command to demonstrate the spec fails for the right reason, then restore
  and re-verify.
- **Unit tests are mandatory for new/changed logic:** Whenever you add or
  modify production code in domain, adapter, or UI layers, ensure focused unit
  tests cover contracts, edge cases, and error paths (especially adapter wire
  requests, DTO decoding, and boundary errors not asserted directly by specs).

## Hexagonal Layer Discipline

- Keep domain entities, domain services, application/use-case services, and
  driven ports pure and isolated from UI/presentation frameworks.
- Keep presentation/UI layers and test drivers thin: they must call a single
  domain application/use-case service entry point rather than directly depending
  on driven ports or wiring ports to domain services.
- Keep infrastructure/adapter wiring at the composition root.
- **Cohesive decomposition (Functional Core, Imperative Shell):** Separate
  pure, synchronous translation (encoding, parsing, validation) into small
  concrete types rather than hiding them privately inside async orchestrators;
  keep async coordinators thin at one abstraction level and inject
  non-determinism (IDs, clocks) via collaborators or defaulted closures.
- **Boundary and security hygiene:**
  - Wrap raw infrastructure or serialization errors at the adapter boundary,
    handle protocol error payloads explicitly (preserving safe error codes
    without leaking secrets), and map cancellation cleanly so UI async loaders
    ignore cancellation instead of surfacing error states.
  - Decode only fields used by the adapter or domain in DTOs.
  - Disable caching on sensitive auth requests and redact secrets in debug
    descriptions.

## Unit Testing Quality

- **Strong behavioral assertions:** Assert value correlation, uniqueness, and
  all key collaborator arguments (not just non-emptiness); test error
  descriptions exhaustively including dynamic context.
- **Boundary and failure coverage:** Test malformed or missing-key payloads,
  empty-string inputs (`""`), thrown dependency errors, and both 4xx and 5xx
  HTTP responses (using parameterized tests where supported).
- **Single-concern tests & AAA locality:** Keep each test focused on one
  concern (decoding, wire contract, security policy, or orchestration) rather
  than kitchen-sink tests with "and/with" titles; use helper defaults only for
  irrelevant setup and pass any value checked in Assert explicitly in Arrange.
- **Listen to test friction:** Treat ceremony stubs (faking Step 1 just to
  reach Step 2), spy-and-reparse plumbing for generated values, or splitting one
  production type's tests across multiple files as signals to decompose the
  production type rather than work around coupling in tests.
- **DRY test helpers:** Group and parameterize test setup helpers instead of
  duplicating inline stub closures across tests or hiding asserted inputs
  behind defaults.

## ATDD Agent Workflow

When implementing features or fixing failing acceptance specs:

1. **Read failing specs** without modifying them and identify the exact compiler
   error or failed assertion.
2. **Pre-Edit Scope Check (`implement-spec`):** Before editing production code,
   state `Concept` (1 sentence, no compound "and"), `Mode` (`Vertical` |
   `Adapter Integration` | `Tidy`), and `Tripwires`. Halt at Level 1 before
   green if the spec bundles multiple concepts, couples a new real adapter into
   a feature `[Vertical]`, or requires a non-trivial prerequisite `[Tidy]`
   refactor.
3. **Implement minimal code** across DSL/driver, domain, and adapters as
   demanded by the slice, plus focused unit tests for any changed production
   logic.
4. **Run the repository's verification command** (from `GEMINI.md`) once green.
5. **Refactor on every red-to-green transition:** Once green, invoke the
   `refactorer` subagent following the `refactor` skill on the changed files,
   then re-run the verification command.
6. **Layer-Diff Gate & mandatory review gate (every time):** Run
   `check_layer_diff` (or `verify --mode <vertical|adapter|tidy>`) and verify
   it passes before invoking a read-only `code-reviewer` subagent against
   `GEMINI.md`. Whenever acceptance specs, DSL, or driver files changed, also
   invoke a read-only `atdd-reviewer` subagent following the `atdd-review` skill.
