# ATDD & Hexagonal Kit (`atdd-kit`)

Antigravity plugin providing Acceptance Test-Driven Development (ATDD) skills
and subagents (`shaper`, `skeptic`, `atdd-reviewer`) without injecting global
rules into non-ATDD repositories.

## Bundled MCP Server

`atdd-kit` bundles a zero-dependency local stdio MCP server (`mcp_config.json`
-> `scripts/atdd_mcp_server.py`) so external Drive and git workflows run without
terminal sandbox prompts:

- `snapshot_context`: Snapshots specs, DSL, drivers, sources, and Drive
  workshops.
- `save_workshop_doc`: Validates and writes `three-amigos-<slug>.md` to the
  external ATDD docs folder.
- `collect_atdd_status`: Reads external ATDD markdown docs and git status/stash
  state.
- `check_layer_diff`: Validates `git diff` paths against the declared work-item
  mode (see `MODE_SPECS` in `check_layer_diff.py`) and protected paths.

## Installation & Project Pairing

Sync the whole kit via `python3 -B install.py` from the repository root (which
delegates plugins to `agy plugin install`), or validate and install standalone:

```sh
agy plugin validate --strict ./plugins/atdd-kit
agy plugin install ./plugins/atdd-kit
```

Pair each ATDD repository with:

- `.agents/project.json` (local folder paths, profile, docs dir, `todo_file`,
  blocked globs)
- `GEMINI.md` (standing ATDD guardrails — see `templates/atdd-rules.md` — plus
  stack/architecture rules and verification commands)
