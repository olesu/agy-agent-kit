---
name: code-critique
description: >-
  Searches the active codebase for exemplary ("beautiful") or problematic
  ("ugly") code grounded in modern software engineering principles and explains
  why each excerpt stands out. Use whenever the user asks to show beautiful,
  clean, well-crafted, or exemplary code, or ugly, messy, smelly, or worst code
  and refactoring candidates in a repository.
---

# Code Critique (Beautiful & Ugly Code)

Perform a read-only critique of real source code in the active codebase,
highlighting either **beautiful** code worth emulating or **ugly** code worth
refactoring (or both when asked to contrast). Never edit files unless the user
explicitly asks you to.

## Engineering Principles Rubric

Evaluate code against these modern engineering principles (plus any local rules
from the active repository's `GEMINI.md` or `AGENTS.md`).

| Principle | Beautiful (Exemplars) | Ugly (Smells & Risks) |
| :--- | :--- | :--- |
| **Separation of Concerns** | Each module, type, or function owns one distinct responsibility (domain logic vs. I/O, policy vs. mechanism, state vs. presentation, orchestration vs. calculation). | Tangled concerns: business rules mixed with persistence, UI, or transport; formatting coupled to calculation; helper modules accumulating unrelated responsibilities. |
| **High Cohesion & Loose Coupling** | Related behavior lives behind narrow, stable boundaries (e.g., Functional Core / Imperative Shell, Hexagonal ports and adapters). | Leaky abstractions, god objects, circular dependencies, shotgun surgery across layers, or hidden shared mutable state. |
| **Clarity, Expressiveness & Domain Language** | Consistent single abstraction level, domain-first naming, flat and obvious control flow that reads cleanly without commentary. | Deep nesting, boolean flag parameters, cryptic names, long multi-step functions mixing high- and low-level work, or comments excusing tangled logic. |
| **Explicit Invariants & Error Boundaries** | Illegal states made unrepresentable via types or constructors; errors surfaced with clear context at module boundaries. | Primitive obsession, scattered defensive checks, silent catch-and-ignore blocks, swallowed exit codes, or implicit call-order assumptions. |
| **Simplicity & YAGNI** | Small, composable pieces solving the real problem directly with minimal ceremony. | Speculative frameworks, pass-through wrappers, duplicated logic, dead branches, or premature generalization. |
| **Testability & Verification** | Pure core logic and short, focused behavioral tests using minimal, honest doubles. | Untestable side-effect knots, brittle over-mocked tests coupled to internals, or bloated multi-scenario fixtures. |

## Workflow

1. **Load Local Standards:** Read the active repository's `GEMINI.md` and
   `AGENTS.md` (if present) first so local architectural layers, conventions,
   and constraints inform the critique alongside universal principles.
2. **Determine Mode & Scope:** Identify whether the user wants **beautiful**
   code, **ugly** code, or a **contrast** of both, and honor any requested
   directory, module, language, or diff scope.
3. **Discover Honestly:**
   - Run the read-only candidate ranker first (reuses `complexity-guard`,
     `clone_guard`, and git churn) to shortlist top hotspot and cleanest
     modules before reading source files:

     ```sh
     python3 -B ~/.gemini/config/skills/code-critique/scripts/rank_candidates.py --repo <repo-root> --mode <ugly|beautiful|both>
     ```

   - Inspect real source files (and tests when relevant). Skip generated files,
     lockfiles, build artifacts, and vendored dependencies.
   - On large repositories, delegate broad read-only scanning to the `research`
     subagent, then directly read and verify every snippet you plan to cite.
   - Do not force-find flaws or praise: if a small or clean repository has no
     genuinely ugly (or notably beautiful) examples, say so plainly and cite the
     closest honest observations instead of exaggerating minor nits.
4. **Present Curated Examples:** Pick 2–4 distinct, representative examples
   (unless the user asks for a different count) and present each with:
   - A clickable `file://` link with line numbers (`path#Lstart-Lend`).
   - A short quoted excerpt showing the core pattern.
   - The principle(s) exemplified or violated and **why** it matters in practice
     (maintainability, bug prevention, readability, changeability).
   - For **ugly** code, a concise refactoring direction without modifying files.

## Guardrails

- **Strictly Read-Only:** Do not modify files, run formatters, or apply fixes
  unless the user explicitly asks to refactor or edit.
- **Substance Over Nitpicks:** Focus on design, boundaries, and engineering
  quality rather than trivial formatting, import order, or linter-level style
  remarks.
- **Cite What You Read:** Quote only lines you actually inspected in the current
  session and keep line ranges accurate.
