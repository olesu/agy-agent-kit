# Python Design Reference

Idiomatic design guidance for changes touching `*.py`, `pyproject.toml`, or
`setup.cfg`. Active repository `GEMINI.md` / `AGENTS.md` rules take precedence.

## Functional Core & Module Layout

- Prefer plain module-level pure functions and cohesive modules over stateless
  utility classes or deep inheritance trees.
- Keep I/O, CLI argument parsing, subprocess calls, filesystem access, and
  network transport in thin edge shells that call into pure core functions.
- Split growing modules when they bundle unrelated concerns (parsing, policy,
  formatting, and I/O) rather than enforcing arbitrary line counts.

## Data Modeling & Invariants

- Prefer immutable `@dataclass(frozen=True, slots=True)` or `NamedTuple` for
  value objects and structured results instead of loose `dict[str, Any]`.
- Replace primitive obsession with `Literal`, `Enum`, or `NewType` where domain
  meaning or allowed values matter.
- Model mutually exclusive states as discriminated unions (`A | B`) and handle
  them with exhaustive `match` + `typing.assert_never`.
- Enforce invariants at construction time in `__post_init__` or small factory
  functions so downstream code does not repeat defensive checks.

## Seams & Dependency Inversion

- Prefer structural `typing.Protocol` or `Callable` parameters over `abc.ABC`
  hierarchies for true boundaries (external services, CLIs, storage, clocks).
- Avoid defining a `Protocol` around a single pure internal helper.
- Inject non-determinism (clock, env vars, subprocess runner, HTTP client) as
  explicit parameters with sensible defaults rather than mutating globals.

## Error & Lifecycle Boundaries

- Use narrow domain exceptions for failure paths, or explicit immutable result
  dataclasses when structured failure data is part of normal control flow.
- Wrap low-level I/O, JSON, and subprocess failures with domain context at
  module boundaries instead of leaking raw traces or returning sentinel `None`.
- Never write bare `except:` or silently swallow `Exception`.
- Manage files, locks, temp directories, and connections with `with` context
  managers (`contextlib`).

## Testing & Typing

- Prefer lightweight `Protocol` fakes or injected callables over broad
  `unittest.mock.patch` monkey-patching.
- Write short, focused single-behavior unit tests; extract small setup helpers
  instead of combining scenarios into one test.
- Align with the repo's configured static checks (`pyright`, `mypy`, `ruff`,
  `pylint`) and avoid unnecessary `Any` or `# type: ignore`.
