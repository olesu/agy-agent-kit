# ATDD & Hexagonal Kit (`atdd-kit`)

Opt-in Antigravity plugin providing Acceptance Test-Driven Development (ATDD)
and Hexagonal Architecture rules, skills, and subagents (`shaper`, `skeptic`,
`atdd-reviewer`).

Enable per repository via `.agents/plugins.json`:

```json
{
  "entries": [
    { "path": "~/.gemini/shared/plugins", "include_only": ["atdd-kit"] }
  ]
}
```

Pair with a concise project `GEMINI.md` and `.agents/atdd.json` for local folder
paths, verification commands, stack rules, and external docs directory.
