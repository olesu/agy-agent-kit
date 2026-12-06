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
- **DRY test helpers:** Keep test setup helpers grouped together and
  parameterized rather than duplicating inline stub closures across tests.
