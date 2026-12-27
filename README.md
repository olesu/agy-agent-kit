# agent-kit

Centralized, version-controlled Antigravity customizations: global rules,
skills, agents, and plugins paired with concise project-local `GEMINI.md` and
`.agents/project.json` configuration.

## Repository Layout

```text
agent-kit/
├── install.py                  # Python installer/uninstaller for ~/.gemini/config/
├── lib/agent_kit_common.py     # Shared git, URI, config, and Drive helpers
├── templates/
│   ├── atdd-rules.md               # Stack-agnostic ATDD & testing guardrails
│   ├── python-hexagonal-rules.md   # Python Hexagonal, typing & ATDD rules
│   ├── python-verify.py            # Starter Python ATDD verification script
│   ├── swift-hexagonal-rules.md    # Swift/SwiftUI Hexagonal & Swift Testing rules
│   ├── swift-verify.sh             # Starter SwiftPM/Xcode verification script
│   └── swiftlint-hexagonal.yml     # Starter SwiftLint Hexagonal & test rules
├── rules/
│   └── GEMINI.md               # Global Antigravity rules
├── skills/
│   ├── code-critique/          # Global beautiful/ugly code critique skill
│   ├── git-commit/             # Global Conventional Commit skill
│   ├── shell-script/           # Global structured Bash 3.2 scripting skill
│   └── software-design/        # Global up-front design skill (+ Python/Swift refs)
├── agents/
│   ├── code-reviewer.md        # Global read-only code reviewer
│   └── refactorer.md           # Global green-to-green refactorer
├── plugins/
│   ├── atdd-kit/               # Self-contained ATDD plugin (no global rules)
│   │   ├── plugin.json
│   │   ├── mcp_config.json     # Local stdio MCP server config
│   │   ├── lib/agent_kit_common.py
│   │   ├── scripts/atdd_mcp_server.py
│   │   ├── agents/{shaper,skeptic,atdd-reviewer}.md
│   │   └── skills/{atdd-review,implement-spec,refactor,three-amigos,whats-next}/
│   └── project-kit/            # Repo-agnostic workflow plugin (external TODOs)
│       ├── plugin.json
│       ├── mcp_config.json     # Local stdio MCP server config
│       ├── lib/agent_kit_common.py
│       ├── scripts/project_mcp_server.py
│       └── skills/todo/
│   ├── markdown-lint/          # PostToolUse + Stop markdownlint-cli2 hook plugin
│   │   ├── plugin.json
│   │   ├── hooks.json
│   │   ├── lib/agent_kit_common.py
│   │   └── scripts/markdown_lint_hook.py
│   ├── complexity-guard/       # PostToolUse + Stop complexity hook plugin
│   │   ├── plugin.json
│   │   ├── hooks.json
│   │   ├── lib/agent_kit_common.py
│   │   └── scripts/complexity_guard_hook.py
│   └── static-guard/           # PostToolUse + Stop static analysis hook plugin
│       ├── plugin.json
│       ├── hooks.json
│       ├── lib/agent_kit_common.py
│       └── scripts/static_guard_hook.py
├── scripts/verify.py           # Unit tests + markdownlint + agy plugin validate
└── tests/                      # Python unittest suite
```

## Installation & Verification

Sync everything into `~/.gemini/config/` with one command (never modifies
`~/.gemini/config/config.json`):

```sh
python3 -B install.py --dry-run
python3 -B install.py
python3 -B install.py --status
```

Copy mode is the default: `install.py` installs/updates `plugins/*` via
`agy plugin install` and syncs global `rules/GEMINI.md`, `skills/`, and
`agents/` as managed copies (vendoring `lib/agent_kit_common.py` for standalone
skills and tracking copies via `.agent-kit-managed` and
`.agent-kit-manifest.json`). Pass `--force` to adopt an existing unmanaged
file, or `--mode symlink` if you prefer live symlinks instead of copies.

To uninstall cleanly later:

```sh
python3 -B install.py --uninstall
```

Run all repository checks:

```sh
python3 -B scripts/verify.py
```

## Antigravity Plugin & Sandbox Setup

- **ATDD Plugin (`plugins/atdd-kit`):** Self-contained for both `install.py` and
  standalone `agy plugin install`. Its bundled stdio MCP server (`mcp_config.json`
  -> `scripts/atdd_mcp_server.py`) runs `snapshot_context`, `save_workshop_doc`,
  `collect_atdd_status`, and `check_layer_diff` outside the terminal sandbox
  with `-B` and `PYTHONDONTWRITEBYTECODE=1` so `${PLUGIN_ROOT}` stays clean and
  read-only.

- **Project Plugin (`plugins/project-kit`):** Self-contained for both
  `install.py` and standalone `agy plugin install`. Its bundled stdio MCP
  server (`mcp_config.json` -> `scripts/project_mcp_server.py`) runs
  `read_todo`, `save_todo`, `add_todo_item`, and `remove_todo_item` outside the
  terminal sandbox with `-B` and
  `PYTHONDONTWRITEBYTECODE=1`, resolving `docs_dir` and `todo_file` (default
  `todo.md`) from `.agents/project.json`.

- **Markdown Lint Plugin (`plugins/markdown-lint`):** Self-contained
  `PostToolUse` + `Stop` hook plugin that runs check-only `markdownlint-cli2`
  after Markdown edits in workspaces containing a markdownlint config (excluding
  Antigravity artifacts). Dogfooded in this repo via `.agents/plugins.json`.

- **Complexity Guard Plugin (`plugins/complexity-guard`):** Self-contained
  `PostToolUse` + `Stop` hook plugin enforcing Python and Swift cyclomatic and
  cognitive complexity ceilings, legacy-safe diff ratchets, and
  inline-suppression blocks (with optional `ruff` integration). Dogfooded in
  this repo via `.agents/plugins.json`.

- **Static Guard Plugin (`plugins/static-guard`):** Self-contained
  `PostToolUse` + `Stop` hook plugin enforcing fast check-only `bash -n`,
  `shellcheck`, config-driven `swiftlint`, diff-filtered `ruff`, optional
  `pyright`, and inline-suppression blocks. Dogfooded in this repo via
  `.agents/plugins.json`.

- **Standalone `git-commit` Skill (`skills/git-commit`):** Because terminal
  commands are sandboxed to the active workspace, default copy mode keeps paths
  inside `~/.gemini/config/skills/git-commit` instead of resolving symlinks
  outside it. Add these global rules in `/permissions`
  (`~/.gemini/antigravity-cli/settings.json`):

  ```text
  read_file(~/.gemini/config/skills/git-commit)
  command(python3 -B ~/.gemini/config/skills/git-commit/scripts/git_commit.py --inspect*)
  unsandboxed(python3 -B ~/.gemini/config/skills/git-commit/scripts/git_commit.py *)
  ```

## Configuring a Project

1. Add `<repo>/.agents/project.json` (all fields optional):

   ```json
   {
     "docs_dir": "~/Library/CloudStorage/GoogleDrive-*/My Drive/Documents/ATDD",
     "todo_file": "todo.md",
     "specs_dir": "Tests/Specs",
     "dsl_dir": "Tests/Dsl",
     "driver_dir": "Tests/Driver",
     "sources_dir": "Sources",
     "e2e_dir": "Tests/E2ETests",
     "required_layers": ["Domain/"],
     "snapshot_profile": "swift-hexagonal",
     "blocked_commit_globs": ["*-todo.md", "three-amigos-*.md"],
     "layer_diff_gate": {
       "layers": {
         "specs": ["Tests/Specs/**"],
         "dsl": ["Tests/Dsl/**"],
         "driver": ["Tests/Driver/**"],
         "domain": ["Sources/Domain/**"],
         "adapters": ["Sources/Adapters/**"],
         "ui": ["Sources/UI/**"],
         "composition": ["Sources/*"],
         "adapter_tests": ["Tests/AdapterTests/**", "Tests/IntegrationTests/**"],
         "unit_tests": ["Tests/UnitTests/**", "Tests/DomainTests/**", "Tests/UITests/**"],
         "e2e": ["Tests/E2ETests/**"]
       },
       "modes": {
         "vertical": ["dsl", "driver", "domain", "ui", "composition", "unit_tests"],
         "adapter": ["adapters", "composition", "adapter_tests", "unit_tests"],
         "e2e": ["e2e", "ui", "composition"],
         "tidy": ["dsl", "driver", "domain", "adapters", "ui", "composition", "unit_tests", "adapter_tests", "e2e"]
       },
       "protected_paths": [
         "Tests/Specs/**",
         ".swiftlint.yml",
         ".markdownlint.json",
         ".agents/project.json",
         "scripts/verify.sh"
       ]
     }
   }
   ```

   The `layer_diff_gate` block is optional: omit it to use the defaults shown
   above. `layers` replaces every default layer, while `extra_layers` merges
   additional globs into existing or new layers (e.g.,
   `"extra_layers": {"e2e": ["MyAppUITests/**"]}` for a root-level XCUITest
   target). Without `e2e_dir`, the `e2e` layer defaults to `Tests/E2ETests/**`
   and `Tests/*E2ETests/**`.

2. Keep `<repo>/GEMINI.md` focused on local architecture folders,
   language/concurrency rules, verification commands, domain actors, and a
   concise ATDD/TDD guardrail block (see `templates/atdd-rules.md`; Python
   Hexagonal projects can use `templates/python-hexagonal-rules.md` and
   `templates/python-verify.py`, while Swift and SwiftUI Hexagonal projects can
   use `templates/swift-hexagonal-rules.md`, `templates/swiftlint-hexagonal.yml`,
   and `templates/swift-verify.sh`).
