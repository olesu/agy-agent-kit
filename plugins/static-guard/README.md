# Static Guard (`static-guard`)

Antigravity lifecycle hook plugin enforcing fast, check-only static analysis
guards across Shell, Swift, Python, test files, secrets, guardrail configs, and
code clones.

## Guards (Stages 1-3)

- **Shell Script Guard**: Runs `bash -n`, diff-filtered `shellcheck`
  (`--format=json`), and blocks newly added `# shellcheck disable=` comments.
- **SwiftLint Edit-Time Guard**: Runs `swiftlint lint --strict` when a
  `.swiftlint.yml` or `.swiftlint.yaml` config exists between the edited file
  and workspace root.
- **Python Bug/Smell + Type Guard**: Runs diff-filtered `ruff check`
  (`F,B,BLE,S110,S112,E722`), optional `pyright --outputjson` filtered to added
  lines, and comment-aware blocking of added `# type: ignore`,
  `# pyright: ignore`, `# noqa` (bare or `python_ruff_select` safety codes),
  and `# pylint: disable=` directives.
- **Test-Integrity Guard**: On added lines in test files, blocks skip
  decorators/calls (`@unittest.skip`, `pytest.mark.skip`, `XCTSkip`,
  `@Test(.disabled`), tautologies (`assert True`, `#expect(true)`), swallowed
  exceptions/empty `catch` blocks, and assertion-less new Python `test_*`
  functions.
- **Secret Leak Guard**: Scans added lines across non-binary files for private
  key headers, provider tokens (AWS/GitHub/OpenAI/Anthropic/Google/Slack/
  Stripe), and hardcoded credential assignments (ignoring regexes and common
  placeholders).
- **Config Tamper Guard**: Blocks weakening edits to `.agents/project.json`,
  `.agents/plugins.json`, `.swiftlint.yml`, `ruff.toml`, and `pyproject.toml`;
  emits a non-blocking `[warning]` advisory on other edits to protected config
  files (including `pyrightconfig.json` and `scripts/verify.py`).
- **Copy-Paste / Clone Guard**: Detects newly introduced internal and
  cross-file duplicated multi-line code blocks (normalizing whitespace and
  skipping blanks, comments, imports, delimiters, and excluded globs like
  `plugins/*/lib/**`).
- **Import-Boundary Guard**: Parses Python files via stdlib `ast` against
  declarative `import_boundaries` rules in `.agents/project.json` (with zero
  extra dependencies), blocking newly added forbidden imports at edit-time and
  scanning the full repo via `--check-import-boundaries`.
- **`PostToolUse` + `Stop` backstop**: Violations report via `overwriteResult`.
  Only blocking findings track failing files in
  `artifactDirectoryPath/scratch/` and trigger `Stop` continuation
  (`NO_TOOL_CALL`, guarded by `continuationActive`).

## Configuration

Override any field under `"static_guard"` in `.agents/project.json`:

| Field | Default | Meaning |
| --- | --- | --- |
| `enabled` | `true` | Enable or disable the hook for this repo |
| `shell_guard` | `true` | Run `bash -n` and `shellcheck` on shell scripts |
| `swiftlint_guard` | `true` | Run strict SwiftLint when configured |
| `python_lint_guard` | `true` | Run diff-filtered `ruff` bug/safety rules |
| `python_type_guard` | `true` | Run optional `pyright` on added lines |
| `test_integrity_guard` | `true` | Block skips, tautologies, empty tests |
| `secret_guard` | `true` | Scan added lines for secrets and tokens |
| `config_tamper_guard` | `true` | Guard protected lint/verify configs |
| `clone_guard` | `true` | Detect duplicated internal/cross-file blocks |
| `import_boundary_guard` | `true` | Enforce Python AST `import_boundaries` |
| `clone_min_lines` | `12` | Minimum normalized lines per clone window |
| `clone_exclude_globs` | vendored libs | Globs skipped by clone detection |
| `python_ruff_select` | `F,B,BLE,S110,S112,E722` | Ruff rule selector |
| `block_inline_disables` | `true` | Block added shellcheck/type/noqa/pylint disables |

Define declarative Python layer-isolation rules at the top level of
`.agents/project.json` (or inside `"static_guard"`). When
`"import_boundaries"` is omitted, `"snapshot_profile"` (or
`"layer_diff_gate.profile"`) auto-derives Hexagonal presets for
`"python-hexagonal"` and `"swift-hexagonal"`; Python presets also honor
`"layer_diff_gate.layers"` and `"layer_diff_gate.extra_layers"` so flat and
nested layouts share the same domain, UI, specs, DSL, and steps boundaries:

```json
{
  "import_boundaries": [
    {
      "name": "domain-isolation",
      "files": ["src/*/domain/**"],
      "forbid": ["*.adapters", "*.ui"],
      "reason": "Domain must not import adapters or UI."
    },
    {
      "name": "specs-dsl-only",
      "files": ["tests/specs/**"],
      "forbid": ["tests", "myapp"],
      "allow": ["tests.dsl"],
      "reason": "Specs may only call the DSL layer."
    }
  ]
}
```

## CLI Mode

Check explicit files, changed/untracked non-binary files, or all Python files
for import-boundary violations:

```sh
python3 -B plugins/static-guard/scripts/static_guard_hook.py \
  --check path/to/script.sh path/to/app.py

python3 -B plugins/static-guard/scripts/static_guard_hook.py \
  --check-changed --repo .

python3 -B plugins/static-guard/scripts/static_guard_hook.py \
  --check-import-boundaries --repo .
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
