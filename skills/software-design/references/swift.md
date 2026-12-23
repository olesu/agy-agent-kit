# Swift Design Reference

General idiomatic design guidance for changes touching `*.swift`,
`Package.swift`, or `*.xcodeproj`. For multi-target Hexagonal layout and ATDD
conventions, defer to the active repository's `GEMINI.md` (and
`templates/swift-hexagonal-rules.md` when used).

## Value Semantics & Functional Core

- Prefer `struct` and `enum` over `class` unless reference identity, shared
  lifecycle, or framework subclassing requires a class.
- Place pure synchronous parsing, encoding, formatting, and validation in small
  `struct`s or caseless `enum` namespaces without unnecessary protocols.
- Keep views, CLI entry points, and orchestrators thin by delegating rules and
  transformations to pure value-oriented helpers.

## Illegal States Unrepresentable

- Model mutually exclusive states with `enum` associated values instead of
  clusters of optionals or boolean flags that allow invalid combinations.
- Enforce invariants in failable or throwing initializers rather than scattering
  guard checks across callers.
- Use exhaustive `switch` statements without catch-all `default:` on owned enums
  so the compiler flags missing cases when states evolve.

## Boundaries & Seams

- Introduce narrow `protocol` boundaries only for genuine I/O, persistence, or
  technology seams (or multiple real implementations).
- Inject lightweight non-determinism (`UUID`, clocks, random generators) via
  defaulted `@Sendable` closures.
- Keep transport and persistence DTOs (`Codable` wire shapes) separate from core
  domain types, decoding only the fields actually needed.

## Concurrency & Error Boundaries

- Target strict Swift 6 concurrency: never use `@unchecked Sendable`. Prefer
  immutable `Sendable` value types, `actor` for isolated mutable state, and
  `@MainActor` scoped strictly to UI state.
- Map raw infrastructure, Foundation, and `DecodingError` failures into narrow
  domain `LocalizedError` enums at module boundaries.
- Preserve and propagate `CancellationError` cleanly so cancelled async work is
  not surfaced as a user-facing failure.

## Testing Idioms

- Favor Swift Testing (`@Test`, `#expect`, `try #require`, `@Test(arguments:)`)
  with small in-memory fakes or stubs behind real seams.
- Avoid force unwraps (`!`) and trapping initializers in tests so failures
  report cleanly instead of crashing the test runner.
- Keep each test focused on one behavior or edge case with explicit Arrange
  inputs for every asserted value.
