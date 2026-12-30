# Python Hexagonal Architecture Rules

Reference `GEMINI.md` snippet for Python Hexagonal and ATDD projects with
`"snapshot_profile": "python-hexagonal"` in `.agents/project.json` (pair with
`templates/atdd-rules.md`).

## Stack & Hexagonal Package Layout

Enforce layer isolation declaratively via `static-guard` AST
`import_boundaries` rules in `.agents/project.json`:

- **Language & Testing:** Python 3.11+, strict typing (`pyright` / `ruff`),
  `pytest` (with optional `pytest-bdd` `.feature` specs) or `unittest`.
- **Production package (`src/<pkg>/`):**
  - `domain/`: pure frozen dataclasses, use-case services, and
    `typing.Protocol` driven ports (zero UI or adapter imports).
  - `adapters/`: driven adapters and Anti-Corruption Layers depending only on
    `domain/`.
  - `ui/`: CLI, TUI, HTTP, or GUI presenters depending only on `domain/`
    (never `adapters/`).
  - Composition root (`src/<pkg>/app.py` or `__main__.py`): wires concrete
    `adapters/` into `domain/` and `ui/`.
- **Split test directories (`tests/`):**
  - `tests/specs/`: `*.feature` or `test_*.py` specs depending only on
    `tests/dsl/`.
  - `tests/steps/`: optional `pytest-bdd` step bindings delegating to DSLs.
  - `tests/dsl/`: actor DSLs depending only on `tests/driver/`.
  - `tests/driver/`: thin test drivers wiring `domain/` with `tests/doubles/`
    or stubbed `adapters/`.
  - `tests/doubles/`: shared fakes, stubs, spies, and builders reused by
    drivers and unit/contract tests.
  - Layer tests (`tests/unit/`, `tests/adapters/` port contract tests,
    `tests/e2e/`).

## Python Functional Core, Boundaries & Reusable Primitives

- **Functional Core:** Keep pure synchronous translation, validation, and
  planning in module-level functions and `@dataclass(frozen=True, slots=True)`
  value objects. Inject non-determinism (clock, env vars, filesystem,
  subprocess, or HTTP runners) via `typing.Protocol` or `Callable` parameters.
- **Explicit error boundaries:** Wrap raw infrastructure failures (`OSError`,
  `json.JSONDecodeError`, subprocess, or HTTP errors) into narrow domain
  exceptions at `adapters/` boundaries. Never use bare `except:` or silently
  swallow exceptions.
- **Reusable adapter primitives (`adapters/`):** Centralize recurring adapter
  hygiene into small shared helpers:
  - Redacted secret/token wrappers for `__repr__` and diagnostic logs.
  - Deterministic subprocess and HTTP error mappers preserving safe error
    codes without leaking credentials.
  - `contextlib` resource cleanup and LIFO teardown ordering for local test
    servers and child processes.

## Testing, Port Contracts & Static Enforcement

- **Port Contract Tests:** Run shared contract suites against both in-memory
  `tests/doubles/` fakes and real `adapters/` (backed by stubbed external
  boundaries) to prove identical port semantics.
- **Focused unit tests:** Keep tests short and single-behavior; use
  `@pytest.mark.parametrize` for boundary and failure paths, and pass every
  asserted input explicitly in Arrange.
- **Import-boundary rules:** Declare `import_boundaries` in
  `.agents/project.json` to block forbidden imports across `tests/specs/**`,
  `src/*/domain/**`, and `src/*/ui/**` at edit-time and in `verify.py`.
- **Type-checker alignment:** Pin `[tool.pyright]` in `pyproject.toml` (or
  `pyrightconfig.json`) with `typeCheckingMode = "strict"`,
  `reportImplicitStringConcatenation = "error"`, and
  `reportUnusedCallResult = "none"` so CLI `pyright`, `static-guard`, and
  `basedpyright` editors enforce the same bar.
