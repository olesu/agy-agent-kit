# agent-kit

Centralized, version-controlled Antigravity customizations: global skills and
agents paired with opt-in project plugins and repo-local configuration.

## Repository Layout

```text
agent-kit/
├── install.py                  # Python installer/uninstaller for ~/.gemini/
├── lib/agent_kit_common.py     # Shared git, URI, config, and Drive helpers
├── skills/
│   └── git-commit/             # Always-global Conventional Commit skill
├── agents/
│   ├── code-reviewer.md        # Always-global read-only code reviewer
│   └── refactorer.md           # Always-global green-to-green refactorer
├── plugins/
│   └── atdd-kit/               # Opt-in ATDD + Hexagonal plugin
│       ├── plugin.json
│       ├── rules/AGENTS.md
│       ├── agents/{shaper,skeptic,atdd-reviewer}.md
│       └── skills/{atdd-review,atdd-todo,implement-spec,refactor,three-amigos,whats-next}/
├── scripts/verify.py           # Unit tests + markdownlint + agy plugin validate
└── tests/                      # Python unittest suite
```

## Installation & Verification

Install symlinks and register `~/.gemini/shared/skills` in
`~/.gemini/config/skills.json` (never modifies `~/.gemini/config/config.json`):

```sh
/opt/homebrew/bin/python3 install.py --dry-run
/opt/homebrew/bin/python3 install.py
/opt/homebrew/bin/python3 install.py --status
```

To unlink cleanly later:

```sh
/opt/homebrew/bin/python3 install.py --uninstall
```

Run all repository checks:

```sh
/opt/homebrew/bin/python3 scripts/verify.py
```

## Opting a Project into `atdd-kit`

1. Add `<repo>/.agents/plugins.json`:

   ```json
   {
     "entries": [
       { "path": "~/.gemini/shared/plugins", "include_only": ["atdd-kit"] }
     ]
   }
   ```

2. Add `<repo>/.agents/atdd.json` (all fields optional):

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

3. Keep `<repo>/GEMINI.md` focused strictly on local architecture folders,
   language/concurrency rules, verification commands, and domain actors.
