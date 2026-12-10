# Swift Hexagonal Architecture Rules

Reference `GEMINI.md` snippet for Swift, SwiftUI, and Swift Testing projects
with `"snapshot_profile": "swift-hexagonal"` in `.agents/project.json` (pair
with `templates/atdd-rules.md`).

## Stack & Multi-Target SwiftPM Layout

Prefer compiler-enforced SwiftPM target boundaries (falling back to
`templates/swiftlint-hexagonal.yml` in single-target packages):

- **Language & Testing:** Swift 6+, SwiftUI, Swift Testing (`import Testing`,
  `@Test`, `#expect`).
- **Production targets (`Sources/`):**
  - `Domain`: pure entities, use-case services, and driven ports (zero UI or
    adapter target dependencies; `nonisolated` by default).
  - `Adapters`: driven adapters and Anti-Corruption Layers depending only on
    `Domain` (`nonisolated` by default).
  - `UI`: SwiftUI views and `@Observable` view models depending only on
    `Domain` (never `Adapters`), with SwiftPM
    `.defaultIsolation(MainActor.self)` scoped to `UI` (and the app root) only.
  - App / Composition Root: wires concrete `Adapters` into `Domain` and `UI`.
- **Split test targets (`Tests/`):**
  - `AcceptanceSpecs`: depends **only** on `Dsl` (compiler-enforced; cannot
    import `Domain`, `Adapters`, `UI`, or `Driver`).
  - `Dsl`: actor DSLs (`*DSL`) and `Scenario` runner depending on `Driver`.
  - `Driver`: thin test drivers wiring `Domain` with `TestDoubles` or stubbed
    `Adapters`.
  - `TestDoubles`: shared fakes, stubs, spies, and builders reused by `Driver`
    and unit/contract tests.
  - Layer test targets (`DomainTests`, `AdapterTests` / Port Contract Tests,
    `UITests`).

## Swift Concurrency & Reusable Adapter Primitives

- **Strict concurrency:** Never use `@unchecked Sendable`; use `actor`,
  `@MainActor`, or explicit synchronization, and prefer `struct` over
  `final class` for stateless types. Scoping `@MainActor` default isolation to
  `UI` keeps `Domain` and `Adapters` naturally `nonisolated` and `Sendable`
  (add explicit `nonisolated` only in single-target packages).
- **Swift Functional Core:** Extract pure synchronous translation (URL, form,
  and JSON encoding, parsing, validation) into small `struct`s or caseless
  `enum`s without unnecessary protocols; inject non-determinism (`UUID`,
  clocks) via defaulted `@Sendable` closures.
- **Reusable adapter primitives (`Adapters`):** Centralize recurring adapter
  hygiene into small shared types rather than repeating boilerplate:
  - Ephemeral / no-cache request policy helper for sensitive auth requests.
  - `Redacted` `CustomDebugStringConvertible` wrapper for secrets and tokens.
  - Shared boundary error mapper converting `URLError.cancelled` to
    `CancellationError` and wrapping `DecodingError`/Foundation errors into
    `LocalizedError` (with `UI` async loaders ignoring `CancellationError`).

## Swift Testing & Port Contract Specifics

- **Port Contract Tests:** Run shared contract suites against both in-memory
  `TestDoubles` fakes and real `Adapters` (backed by stubbed external
  boundaries) to prove identical port semantics.
- **No runner-crashing assertions:** Never use force unwraps (`!`) or trapping
  initializers such as `Dictionary(uniqueKeysWithValues:)` in Swift Testing
  tests; prefer `try #require(...)` over `?? ""` fallbacks.
- **Swift Testing patterns:** Use `@Test(arguments:)` for parameterized
  boundary and HTTP 4xx/5xx cases, and exhaustive `switch` checks for
  `LocalizedError` descriptions.
