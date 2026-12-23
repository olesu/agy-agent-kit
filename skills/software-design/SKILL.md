---
name: software-design
description: >-
  Guides up-front software design, Tidy First prep, and small functional
  slicing for non-trivial features, new modules or APIs, multi-file changes, and
  structural refactors outside active ATDD workflows (three-amigos or
  implement-spec). Loads language-idiomatic references (references/python.md,
  references/swift.md) based on affected paths.
---

# Software Design (Up-Front Planning)

Shape boundaries, invariants, and small reviewable stages before writing code
on non-trivial changes.

## Scope & Precedence

- **Precedence:** active repo `GEMINI.md` / `AGENTS.md` > `atdd-kit`
  (`three-amigos` / `implement-spec` when active) > this skill and
  `references/<lang>.md`.
- **Use for:** multi-file changes, new modules or APIs, and structural
  refactors.
- **Skip for:** localized 1-file fixes, small edits, pure Q&A, or explicit
  spikes, prototypes, and batched requests. Inside an active `three-amigos` or
  `implement-spec` workflow, defer workshop slicing to `atdd-kit` and use only
  code-level design guidance when helpful.

## Path-Based Language References

Read only the matching reference(s) alongside normal codebase inspection:

| Affected Paths | Guidance |
| :--- | :--- |
| `*.py`, `pyproject.toml`, `setup.cfg` | Read [references/python.md](./references/python.md) |
| `*.swift`, `Package.swift`, `*.xcodeproj` | Read [references/swift.md](./references/swift.md) |
| `*.sh`, `*.bash` | Defer to the `shell-script` skill |
| Other languages | Apply the universal checklist + local `GEMINI.md` and codebase idioms |

## Up-Front Design Checklist

1. **Map Existing Boundaries:** Read local `GEMINI.md` / `AGENTS.md` and inspect
   the module import/dependency graph first so the plan converges on high
   cohesion, loose coupling, and clean abstractions.
2. **Tidy First Check:** Check whether a small, zero-behavior-change `[Tidy]`
   prep pass (extracting a pure helper, introducing a seam, untangling a caller,
   or clearing existing static-check issues) will make the behavioral change
   clean and obvious. Never invent tidy work when existing code does not
   obstruct the change, and never blend structural tidying with behavioral
   changes in one stage.
3. **Slice Into Small Functional Units:** Break multi-step work into small,
   independently green, reviewable stages (one conceptual unit per stage). For
   multi-caller refactors or API replacements, prefer **parallel-change
   (expand-and-contract)**: (1) introduce the new seam while keeping the old API
   green, (2) migrate one caller/vertical per stage, and (3) remove the obsolete
   API and migrate legacy tests in a final cleanup stage.
4. **Shape Responsibilities, Invariants & Seams:**
   - **Separation of Concerns:** Separate pure logic/computation (Functional
     Core) from I/O, CLI/UI, transport, and orchestration (Imperative Shell).
   - **Explicit Invariants & Error Boundaries:** Make illegal states
     unrepresentable with narrow types/constructors and surface contextual
     errors at module boundaries.
   - **Simplicity & YAGNI:** Never introduce an abstraction, protocol, or
     wrapper without a real boundary (I/O seam, multiple implementations, or
     distinct responsibility).
5. **Plan Verification & Focused Tests:** Identify the static checks and
   single-behavior unit or contract tests that prove each stage is green.

## Proportionality

- **Straightforward single-stage change:** Apply the checklist silently and
  briefly note the key boundary or seam chosen.
- **Multi-stage change or genuine trade-off:** Present a concise design and
  staged plan before editing. Honor explicit user overrides for spikes or
  batched execution.
