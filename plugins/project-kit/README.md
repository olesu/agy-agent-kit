# Project Workflow Kit (`project-kit`)

Repo-agnostic Antigravity plugin providing external TODO checklist management
(`/todo`) without injecting methodology rules into repositories.

## Bundled MCP Server

`project-kit` bundles a zero-dependency local stdio MCP server
(`mcp_config.json` -> `scripts/project_mcp_server.py`) so external checklist
reads, writes, and `markdownlint-cli2` checks run without terminal sandbox
prompts:

- `read_todo`: Resolves `.agents/project.json` (`docs_dir` and optional
  `todo_file`, defaulting to `todo.md`) and reads the external checklist.
- `save_todo`: Validates, writes, and lints the external checklist (refusing to
  write inside the repository).
- `add_todo_item`: Atomically appends one formatted, wrapped checklist item
  (rejecting case-insensitive duplicate titles) and runs `markdownlint-cli2`.
- `remove_todo_item`: Atomically removes the single item matching a substring
  query (inserting `(No open TODOs)` when the last item is removed) and runs
  `markdownlint-cli2`.

## Installation & Project Pairing

Sync the whole kit via `python3 -B install.py` from the repository root (which
delegates plugins to `agy plugin install`), or validate and install standalone:

```sh
agy plugin validate --strict ./plugins/project-kit
agy plugin install ./plugins/project-kit
```

Pair each repository with `.agents/project.json`:

```json
{
  "docs_dir": "~/Library/CloudStorage/GoogleDrive-*/My Drive/Documents/MyProject",
  "todo_file": "my-project-todo.md",
  "blocked_commit_globs": ["*-todo.md"]
}
```
