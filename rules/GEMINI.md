# Global Rules

- For commands requiring unsandboxed macOS services (e.g., `sips` HEIC/HEIF
  hardware decoding, Apple Photos/JXA, OAuth flows, or interactive/long-running
  local CLI runs), do **not** execute them from the agent terminal or call
  `pbcopy`. Instead, show the exact command in a fenced code block in your reply
  so the user can copy and run it in a plain terminal.
- When a task has distinct stages (e.g., a structural refactor / `[Tidy]` pass
  followed by a behavioral fix or feature), execute only one reviewable stage
  per turn, verify it, and stop for user review and commit before starting the
  next stage—unless the user explicitly asks to batch multiple stages together.
- When planning non-trivial features, new modules or APIs, multi-file changes,
  or structural refactors (outside an active `three-amigos` or `implement-spec`
  workflow), use the `software-design` skill before writing code.
- Keep unit tests short and focused: each test should verify one and only one
  behavior or edge case whenever practical (extract small setup helpers when
  fixture boilerplate repeats instead of combining scenarios into one test).
- Always run the repository's configured static checks (type checkers, linters,
  shellcheck — e.g., `pyright`, `pylint`, `make check`) before starting edits
  and after each stage alongside unit tests: clear any existing lint/type errors
  or warnings in affected code before making behavioral changes, and align
  workspace settings (`.vscode/settings.json`, `pyproject.toml`, `Makefile`) so
  the editor and CLI enforce the same bar.
