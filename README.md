# agent-kit

Centralized, version-controlled Antigravity customizations: global skills,
agents, and plugins paired with concise project-local `GEMINI.md` and
`.agents/atdd.json` configuration.

## Repository Layout

```text
agent-kit/
├── install.py                  # Python installer/uninstaller for ~/.gemini/config/
├── lib/agent_kit_common.py     # Shared git, URI, config, and Drive helpers
├── templates/atdd-rules.md     # Reference ATDD & Hexagonal guardrails for GEMINI.md
├── skills/
│   └── git-commit/             # Global Conventional Commit skill
├── agents/
│   ├── code-reviewer.md        # Global read-only code reviewer
│   └── refactorer.md           # Global green-to-green refactorer
├── plugins/
│   └── atdd-kit/               # Global ATDD skills & agents (no global rules)
│       ├── plugin.json
│       ├── agents/{shaper,skeptic,atdd-reviewer}.md
│       └── skills/{atdd-review,atdd-todo,implement-spec,refactor,three-amigos,whats-next}/
├── scripts/verify.py           # Unit tests + markdownlint + agy plugin validate
└── tests/                      # Python unittest suite
```

## Installation & Verification

Install into `~/.gemini/config/` (never modifies `~/.gemini/config/config.json`):

```sh
/opt/homebrew/bin/python3 install.py --dry-run
/opt/homebrew/bin/python3 install.py
/opt/homebrew/bin/python3 install.py --status
```

Use `--mode copy` if you prefer copied files over symlinks (`install.py`
vendors `lib/agent_kit_common.py` and tracks managed copies via
`.agent-kit-managed` and `.agent-kit-manifest.json`).

To uninstall cleanly later:

```sh
/opt/homebrew/bin/python3 install.py --uninstall
```

Run all repository checks:

```sh
/opt/homebrew/bin/python3 scripts/verify.py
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
   concise ATDD/TDD guardrail block (see `templates/atdd-rules.md`).
