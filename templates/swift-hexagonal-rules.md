# Swift Hexagonal Architecture Rules

Reference `GEMINI.md` snippet for Swift, SwiftUI, and Swift Testing projects
with `"snapshot_profile": "swift-hexagonal"` in `.agents/project.json` (pair
with `templates/atdd-rules.md`).

## Stack & Layout

- **Language & Testing:** Swift, SwiftUI, Swift Testing (`import Testing`,
  `@Test`, `#expect`).
- **Sources (`Sources/`):** `Domain/` (pure entities, services, driven ports;
  no `SwiftUI`, `AppKit`, or `UIKit` imports), `Adapters/` (driven adapters /
  ACL), and `UI/` (SwiftUI views and `@Observable` view models).
- **Tests (`Tests/`):** `Specs/`, `Dsl/`, `Driver/`, and `Unit/`.

## Swift & Concurrency Rules

- **Strict concurrency:** Never use `@unchecked Sendable`; use `actor`,
  `@MainActor`, or explicit synchronization. Prefer `struct` over `final class`
  for stateless services and adapters. Keep `Domain/` and `Adapters/` types
  (including private DTOs) `Sendable` and `nonisolated` alongside `@MainActor`
  default isolation.
- **Swift Functional Core:** Extract pure synchronous translation (URL, form,
  and JSON encoding, parsing, validation) into small `nonisolated` `struct`s or
  caseless `enum`s without unnecessary protocols; inject non-determinism
  (`UUID`, clocks) via defaulted `@Sendable` closures.
- **Swift boundary error mapping:** Adapter errors reaching `Domain/` or `UI/`
  must conform to `LocalizedError`; wrap raw Foundation errors (such as
  `DecodingError`) at the adapter boundary, map `URLError.cancelled` to
  `CancellationError`, and ignore `CancellationError` in `UI/` async loaders.

## Swift Testing Specifics

- **No runner-crashing assertions:** Never use force unwraps (`!`) or trapping
  initializers such as `Dictionary(uniqueKeysWithValues:)` in Swift Testing
  tests; use `try #require(...)` instead of `?? ""` fallbacks.
- **Swift Testing patterns:** Use `@Test(arguments:)` for parameterized
  boundary and HTTP 4xx/5xx cases, and exhaustive `switch` checks for
  `LocalizedError` descriptions.
