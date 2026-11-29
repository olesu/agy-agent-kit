# ATDD & Hexagonal Kit (`atdd-kit`)

Antigravity plugin providing Acceptance Test-Driven Development (ATDD) skills
and subagents (`shaper`, `skeptic`, `atdd-reviewer`) without injecting global
rules into non-ATDD repositories.

Install globally into `~/.gemini/config/plugins/atdd-kit` via `install.py`, and
pair each ATDD repository with:

- `.agents/atdd.json` (local folder paths, profile, docs dir, blocked globs)
- `GEMINI.md` (standing ATDD guardrails — see `templates/atdd-rules.md` — plus
  stack/architecture rules and verification commands)
