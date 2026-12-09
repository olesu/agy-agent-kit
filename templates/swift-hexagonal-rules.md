# Swift Hexagonal Architecture Rules

Reference `GEMINI.md` snippet for Swift, SwiftUI, and Swift Testing projects
paired with `"snapshot_profile": "swift-hexagonal"` in `.agents/project.json` (use
alongside `templates/atdd-rules.md`).

## Stack and Architecture

- **Language and UI:** Swift, SwiftUI, Swift Testing (`import Testing`,
  `@Test`, `#expect`)
- **Architecture:** Ports & Adapters (Hexagonal) under `Sources/`:
  - `Domain/` - Entities, domain services, application/use-case services, and
    driven ports (no `SwiftUI`, `AppKit`, or `UIKit` imports)
  - `Adapters/` - Driven adapters / ACL (Anti Corruption Layer)
  - `UI/` - SwiftUI views and `@Observable` view models (thin presentation)
- **Test Layout (`Tests/`):**
  - `Specs/` - Human-authored acceptance specs using actor DSLs
  - `Dsl/` - Actor DSLs (`*DSL`) and `Scenario` runner
  - `Driver/` - Thin driver protocols and implementations
  - `Unit/` - Domain, adapter, and view model unit tests

## Swift & Concurrency Rules

- **Thin `UI/` and `Tests/Driver/` layers:** Keep business rules and use-case
  orchestration in `Domain/`. `UI/` view models and `Tests/Driver/` drivers
  must call a single `Domain/` application/use-case service entry point rather
  than directly depending on driven ports (`*Repository`) or wiring ports to
  domain services.
- **Strict concurrency:** Never use `@unchecked Sendable`; use `actor`,
  `@MainActor`, or explicit synchronization. Prefer `struct` over `final class`
  for stateless services and adapters. Keep `Domain/` and `Adapters/` types
  `Sendable` and mark them (including private DTOs) `nonisolated` at the type
  level alongside `@MainActor` default isolation.
- **Boundary hygiene:** Adapter errors reaching `Domain/` or `UI/` must conform
  to `LocalizedError`—wrap raw Foundation errors (such as `DecodingError`) at
  the adapter boundary, handle protocol error payloads explicitly (preserving
  safe error codes without leaking secrets), and map `URLError.cancelled` to
  `CancellationError`. `UI/` async loaders must ignore `CancellationError`
  instead of showing an error state. DTOs decode only fields used by the adapter
  or domain. Disable caching on sensitive auth requests and redact secrets in
  debug descriptions.
- **Cohesive decomposition (Functional Core, Imperative Shell):** Separate pure,
  synchronous translation (URL/form/JSON encoding, parsing, validation) into
  small concrete `nonisolated` `struct`s or caseless `enum`s rather than hiding
  them privately inside async orchestrators—avoiding unnecessary protocols.
  Keep async coordinators thin and at one abstraction level, and inject
  non-determinism (e.g., `UUID`, clocks) via defaulted `@Sendable` closures.

## Swift Testing Rules

- **No runner-crashing assertions:** Avoid force unwraps (`!`) and trapping
  initializers such as `Dictionary(uniqueKeysWithValues:)` in Swift Testing
  tests; use `try #require(...)` or safe assertions so failures do not abort the
  test process.
- **Strong behavioral assertions:** Assert value correlation, uniqueness, and
  all key collaborator arguments, not just non-emptiness; test error
  descriptions exhaustively (e.g., via exhaustive `switch`) including dynamic
  context.
- **Boundary and failure coverage:** Test malformed or missing-key JSON
  responses, empty-string inputs (`""`), thrown dependency errors, and both 4xx
  and 5xx HTTP responses (using parameterized `@Test(arguments:)`).
- **Single-concern tests & AAA locality:** Keep each `@Test` focused on one
  concern (decoding, wire contract, security policy, or orchestration) rather
  than kitchen-sink tests with "and/with" titles. Use helper defaults only for
  irrelevant setup, pass any value checked in Assert explicitly in Arrange, and
  prefer `try #require(...)` over `?? ""` fallbacks.
- **Listen to test friction:** Treat ceremony stubs (faking Step 1 just to
  reach Step 2), spy-and-reparse plumbing for generated values, or splitting
  one production type's tests across multiple files as signals to decompose the
  production type rather than work around coupling in tests.
- **DRY test helpers:** Keep test setup helpers grouped together and
  parameterized without duplicating inline stub closures across tests or hiding
  asserted inputs behind defaults.
