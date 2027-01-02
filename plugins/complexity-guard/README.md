# Complexity Guard (`complexity-guard`)

Antigravity lifecycle hook plugin that enforces cyclomatic and cognitive
complexity ceilings, structural hygiene limits, diff ratchets, and
inline-suppression blocks on Python (`.py`) and Swift (`.swift`) edits.

## Behavior

- **Active by default**: Runs on `.py` and `.swift` file edits inside the
  workspace (excluding Antigravity artifacts). Disable per repository via
  `.agents/project.json` (`"complexity_guard": {"enabled": false}`).
- **Python analysis**: Pure stdlib `ast` computes 1-based McCabe cyclomatic
  complexity, branch-based file total CC (`1 + sum(cc - 1)`), Sonar-style
  cognitive complexity, top-level class WMC/method counts, substantive
  top-level class count, and logical statement count (NLOC via `tokenize`). If
  `ruff` is installed, diff-filtered `PLR0912`, `PLR0911`, and `PLR0915` checks
  run too.
- **Swift analysis**: Runs `swiftlint lint --quiet --no-cache --reporter json`
  with a temporary config (`warning: 0`) and merges SwiftLint's branching
  counts with a comment/string-aware structural scanner for NLOC, top-level
  types (merging same-file `extension` methods), method counts, and WMC.
- **Legacy-safe ratchet**: Untouched or non-increasing existing functions,
  types, and files never fail. New items fail above the ceiling; existing items
  fail when an edit increases them above the ceiling or at/above the ratchet
  floor.
- **Substantive type limits**: Small Swift DTO `struct`/`enum` types with no
  methods and `<= 25` body lines, same-file `extension` blocks, Python
  `TestCase` subclasses, small `@dataclass` DTOs, and small
  `Protocol`/`TypedDict`/`NamedTuple`/`Enum`/`Exception` types are exempt from
  the per-file type count.
- **Inline-suppression blocking**: Scans only added lines (via `git diff -U0`)
  and ignores string literals. Blocks `# noqa`, `# noqa: C901|PLR091x`,
  `# complexipy: ignore`, `# pylint: disable=too-many-*`, and SwiftLint
  disables targeting `cyclomatic_complexity`, `nesting`,
  `function_body_length`, or `all`.
- **`PostToolUse` + `Stop` backstop**: Violations report via `overwriteResult`
  and track failing files in `artifactDirectoryPath/scratch/`. Before finishing
  (`NO_TOOL_CALL`, guarded by `continuationActive`), `Stop` re-checks tracked
  files and requests continuation if violations remain.

## Default Thresholds

Override any field under `"complexity_guard"` in `.agents/project.json`:

| Field | Prod | Test | Meaning |
| --- | --- | --- | --- |
| `*_max_cc` | `8` | `3` | Max McCabe CC per function |
| `*_ratchet_floor` | `5` | `3` | Block CC increases >= floor |
| `*_max_cognitive` | `15` | `6` | Max cognitive complexity per function |
| `*_cognitive_ratchet_floor` | `8` | `4` | Block cognitive increases >= floor |
| `*_max_type_wmc` | `35` | `25` | Max WMC per top-level type |
| `*_type_wmc_ratchet_floor` | `20` | `18` | Block type WMC increases >= floor |
| `*_max_type_methods` | `12` | `15` | Max methods per top-level type |
| `*_type_methods_ratchet_floor` | `8` | `12` | Block method increases >= floor |
| `*_max_file_cc` | `90` | `65` | Max total CC per file |
| `*_file_cc_ratchet_floor` | `65` | `45` | Block file CC increases >= floor |
| `*_max_code_lines` | `300` | `450` | Max code lines (NLOC) per file |
| `*_code_lines_ratchet_floor` | `240` | `350` | Block NLOC increases >= floor |
| `*_max_types_swift` | `1` | `3` | Max substantive types per Swift file |
| `*_max_types_python` | `2` | `6` | Max substantive types per Python file |

Global boolean flags: `enabled` (`true`) and `block_inline_disables` (`true`).

Test paths default to `tests/**`, `Tests/**`, `UITests/**`, `**/tests/**`,
`**/Tests/**`, `*_test.py`, `test_*.py`, `*Tests.swift`, `*Spec.swift`, and
`*Specs.swift` (override via `test_path_globs`).

## CLI Mode

Check specific files or all changed/untracked `.py` and `.swift` files from a
terminal:

```sh
python3 -B plugins/complexity-guard/scripts/complexity_guard_hook.py \
  --check path/to/file.py path/to/File.swift

python3 -B plugins/complexity-guard/scripts/complexity_guard_hook.py \
  --check-changed --repo .
```

## Optional Extra Tooling

For additional Python branch, return, and statement checks, install `ruff`:

```sh
brew install ruff
```

## Installation & Dogfooding

Sync the whole kit via `python3 -B install.py`, or validate and install
standalone:

```sh
agy plugin validate --strict ./plugins/complexity-guard
agy plugin install ./plugins/complexity-guard
```

To enable per repository, list it in `.agents/plugins.json`:

```json
{
  "entries": [
    {
      "path": "plugins",
      "include_only": ["complexity-guard"]
    }
  ]
}
```
