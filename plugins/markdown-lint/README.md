# Markdown Lint (`markdown-lint`)

Antigravity lifecycle hook plugin that runs `markdownlint-cli2` after every
Markdown file edit in workspaces that define a markdownlint configuration.

## Behavior

- **Config-driven activation**: Walks from the edited file up to the workspace
  root looking for `.markdownlint.*` or `.markdownlint-cli2.*`. Workspaces
  without a config and files outside the workspace (including Antigravity
  artifacts) are skipped.
- **`PostToolUse` hook**: Runs check-only `markdownlint-cli2` from the matching
  workspace root after file-editing tool calls. Clean edits pass silently;
  violations report exact diagnostics via `overwriteResult` and track the file
  in `artifactDirectoryPath/scratch/`.
- **`Stop` backstop**: Before a turn finishes (`NO_TOOL_CALL`, guarded by
  `continuationActive`), re-lints any tracked failing files and requests
  continuation if violations remain.

## Installation & Dogfooding

Sync the whole kit via `python3 -B install.py` from the repository root (which
delegates plugins to `agy plugin install`), or validate and install standalone:

```sh
agy plugin validate --strict ./plugins/markdown-lint
agy plugin install ./plugins/markdown-lint
```

To enable `markdown-lint` per repository without installing globally, declare
it in `.agents/plugins.json`:

```json
{
  "entries": [
    {
      "path": "plugins",
      "include_only": ["markdown-lint"]
    }
  ]
}
```
