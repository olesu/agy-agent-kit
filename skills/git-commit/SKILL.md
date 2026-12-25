---
name: git-commit
description: >-
  Inspects working tree changes and creates clean, scoped Conventional Commits
  via a helper script with path and message guardrails. Use whenever the user
  asks to commit changes in any repository; read this SKILL.md first before
  running any git command (do not run ad-hoc git status, diff, or log in
  parallel).
---

# Git Commit Workflow

Use `~/.gemini/config/skills/git-commit/scripts/git_commit.py` to inspect
changes and create scoped Conventional Commits without ad-hoc `git` shell
chains.

## Guardrails

- **Helper Script Only:** Read this skill before running any `git` command.
  Always use `git_commit.py --inspect` instead of ad-hoc `git status`,
  `git diff`, or `git log` shell chains (never run them in parallel while
  loading this skill).
- **Explicit Paths Only:** Always pass explicit file paths after `--`. Never
  use `.`, `./`, `-A`, or `--all`.
- **Conventional Commits:** Subject line must match
  `<type>[ (scope) ][!]: <description>` (`feat`, `fix`, `refactor`, `test`,
  `chore`, `docs`, `style`, `perf`, `build`, `ci`) and stay `<= 100` chars.
- **Blocked Files:** Never stage `__pycache__/`, `.DS_Store`, `*.pyc`, `*.pyo`,
  or any repo-configured patterns in `.agents/project.json` (`blocked_commit_globs`)
  or `--block-glob`.
- **Guardrail Gates:** When `complexity-guard` or `static-guard` is present in
  the repo or `~/.gemini/config/plugins/`, `git_commit.py` automatically runs
  them on committed files and blocks violations.
- **Safe History:** Never run `--amend`, `--no-verify`, or `git push` unless
  explicitly requested by the user.

## Steps

1. **Inspect status, diff summary, and recent commits:**
   - Run inside the sandbox first (if `~/.gemini/config/skills/git-commit` is
     permitted via `read_file` and `command` rules, no bypass is needed):

   ```sh
   python3 -B \
     ~/.gemini/config/skills/git-commit/scripts/git_commit.py --inspect
   ```

   - Retry with `BypassSandbox: true` only if reading `~/.gemini/config/` or
     running `git` (`/var/db/xcode_select_link`) is blocked inside the sandbox.

2. **Prepare commit scope and message:**
   - Review the modified and untracked files from `--inspect` and select only
     the explicit paths belonging to the commit.
   - Draft a concise Conventional Commit subject matching recent history.

3. **Stage and commit:**
   - Run with `BypassSandbox: true` (writing `.git/index.lock` is blocked
     inside the terminal sandbox unless permitted by an `unsandboxed(...)`
     rule — see `README.md` for recommended `/permissions` rules):

   ```sh
   python3 -B \
     ~/.gemini/config/skills/git-commit/scripts/git_commit.py \
     -m "<subject>" -- <file1> <file2>
   ```

   - Add `--body "<body text>"` when extra context is helpful, or `--dry-run`
     to preview commands without modifying git state.

4. **Verify and report:**
   - Confirm the post-commit `git status -s` and `git log -1 --stat` output,
     and report the commit hash, message, and any remaining uncommitted files.
