# agent-kit

Centralized, version-controlled Antigravity customizations: global skills,
agents, and plugins paired with concise project-local `GEMINI.md` and
`.agents/atdd.json` configuration.

## Repository Layout

```text
agent-kit/
├── install.py                  # Python installer/uninstaller for ~/.gemini/config/
├── lib/agent_kit_common.py     # Shared git, URI, config, and Drive helpers
├── templates/
│   ├── atdd-rules.md               # Stack-agnostic ATDD & testing guardrails
│   ├── swift-hexagonal-rules.md    # Swift/SwiftUI Hexagonal & Swift Testing rules
│   └── swiftlint-hexagonal.yml     # Starter SwiftLint Hexagonal & test rules
├── skills/
│   └── git-commit/             # Global Conventional Commit skill
├── agents/
│   ├── code-reviewer.md        # Global read-only code reviewer
│   └── refactorer.md           # Global green-to-green refactorer
├── plugins/
│   └── atdd-kit/               # Self-contained ATDD plugin (no global rules)
│       ├── plugin.json
│       ├── mcp_config.json     # Local stdio MCP server config
│       ├── lib/agent_kit_common.py
│       ├── scripts/atdd_mcp_server.py
│       ├── agents/{shaper,skeptic,atdd-reviewer}.md
│       └── skills/{atdd-review,atdd-todo,implement-spec,refactor,three-amigos,whats-next}/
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
`agy plugin install` and syncs global `skills/` and `agents/` as managed copies
(vendoring `lib/agent_kit_common.py` for standalone skills and tracking copies
via `.agent-kit-managed` and `.agent-kit-manifest.json`). Pass `--mode symlink`
if you prefer live symlinks instead of copies.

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
  and `collect_atdd_status` outside the terminal sandbox with `-B` and
  `PYTHONDONTWRITEBYTECODE=1` so `${PLUGIN_ROOT}` stays clean and read-only.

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

## Configuring an ATDD Project

1. Add `<repo>/.agents/atdd.json` (all fields optional):

   ```json
   {
     "docs_dir": "~/Library/CloudStorage/GoogleDrive-*/My Drive/Documents/ATDD",
     "specs_dir": "Tests/Specs",
     "dsl_dir": "Tests/Dsl",
     "driver_dir": "Tests/Driver",
     "sources_dir": "Sources",
     "required_layers": ["Domain/"],
     "snapshot_profile": "swift-hexagonal",
     "blocked_commit_globs": ["atdd-todo.md", "three-amigos-*.md"]
   }
   ```

2. Keep `<repo>/GEMINI.md` focused on local architecture folders,
   language/concurrency rules, verification commands, domain actors, and a
   concise ATDD/TDD guardrail block (see `templates/atdd-rules.md`; Swift and
   SwiftUI Hexagonal projects can also use `templates/swift-hexagonal-rules.md`
   and `templates/swiftlint-hexagonal.yml`).
