# Static Guard (`static-guard`)

Antigravity lifecycle hook plugin enforcing fast, check-only static analysis
guards on Shell (`.sh`, `.bash`), Swift (`.swift`), and Python (`.py`) edits.

## Guards (Stage 1)

- **Shell Script Guard**: Runs `bash -n`, diff-filtered `shellcheck`
  (`--format=json`), and blocks newly added `# shellcheck disable=` comments.
- **SwiftLint Edit-Time Guard**: Runs `swiftlint lint --strict` when a
  `.swiftlint.yml` or `.swiftlint.yaml` config exists between the edited file
  and workspace root.
- **Python Bug/Smell + Type Guard**: Runs diff-filtered `ruff check`
  (`F,B,BLE,S110,S112,E722`), optional `pyright --outputjson` filtered to added
  lines, and comment-aware blocking of added `# type: ignore` or
  `# pyright: ignore` comments.
- **`PostToolUse` + `Stop` backstop**: Violations report via `overwriteResult`
  and track failing files in `artifactDirectoryPath/scratch/`. Before finishing
  (`NO_TOOL_CALL`, guarded by `continuationActive`), `Stop` re-checks tracked
  files and requests continuation if violations remain.

## Configuration

Override any field under `"static_guard"` in `.agents/project.json`:

| Field | Default | Meaning |
| --- | --- | --- |
| `enabled` | `true` | Enable or disable the hook for this repo |
| `shell_guard` | `true` | Run `bash -n` and `shellcheck` on shell scripts |
| `swiftlint_guard` | `true` | Run strict SwiftLint when configured |
| `python_lint_guard` | `true` | Run diff-filtered `ruff` bug/safety rules |
| `python_type_guard` | `true` | Run optional `pyright` on added lines |
| `python_ruff_select` | `F,B,BLE,S110,S112,E722` | Ruff rule selector |
| `block_inline_disables` | `true` | Block added shellcheck/type disables |

## CLI Mode

Check explicit files or all changed/untracked Shell, Swift, and Python files:

```sh
python3 -B plugins/static-guard/scripts/static_guard_hook.py \
  --check path/to/script.sh path/to/app.py

python3 -B plugins/static-guard/scripts/static_guard_hook.py \
  --check-changed --repo .
```

## Optional Tooling

To enable Python type checking on added lines, install `pyright`:

```sh
brew install pyright
```

## Installation & Dogfooding

Sync the whole kit via `python3 -B install.py`, or validate and install
standalone:

```sh
agy plugin validate --strict ./plugins/static-guard
agy plugin install ./plugins/static-guard
```

To enable per repository, list it in `.agents/plugins.json`:

```json
{
  "entries": [
    {
      "path": "plugins",
      "include_only": ["static-guard"]
    }
  ]
}
```
