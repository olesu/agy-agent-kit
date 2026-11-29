---
name: whats-next
description: >-
  Reads the external ATDD checklist and Three Amigos workshop conclusions,
  cross-checks them against acceptance specs and git state, and summarizes what
  to work on next. Use when the user asks "what's next?", asks for remaining
  specs or TODOs, or checks current ATDD progress.
---

# What's Next (ATDD Backlog & Spec Status)

Use this skill to give the user a crisp, read-only status briefing on remaining
Three Amigos specs, checklist TODOs, and any in-progress or stashed work.

## Guardrails

- **Read-Only Briefing:** Do not edit source files, specs, checklist files, or
  pop git stashes until the user chooses an item to work on.
- **No Guessing:** Only report scenarios, TODO items, files, and git stashes
  observed directly in tool output.

## Steps

1. **Collect external ATDD documents & git state:**
   - Run `collect_atdd_status.py` in a single command:

     ```sh
     /opt/homebrew/bin/python3 \
       ~/.gemini/shared/plugins/atdd-kit/skills/whats-next/scripts/collect_atdd_status.py
     ```

   - The script reads `.agents/atdd.json` (`docs_dir`) automatically when
     present. Try sandboxed first; if it exits non-zero because reading
     `~/.gemini/shared/`, `~/Library/CloudStorage/`, or `git`
     (`/var/db/xcode_select_link`) is blocked by the sandbox, retry that exact
     same single command with `BypassSandbox: true`.

2. **Inspect repository specs & referenced files (inside sandbox):**
   - Locate the specs, DSL, and driver paths from `.agents/atdd.json` or
     `GEMINI.md` (defaulting to `Tests/Specs/`, `Tests/Dsl/`, `Tests/Driver/`).
   - Read spec files in parallel with `read_file` to see which scenarios are
     already implemented.
   - Read any workspace files referenced by unchecked (`- [ ]`) items in
     `atdd-todo.md` to verify whether each item or sub-item is still open or
     already resolved in current code.

3. **Cross-check coverage:**
   - Compare every scenario in each `three-amigos-*.md` checklist against the
     implemented specs and `git stash list` to classify each scenario as
     implemented, `Stashed WIP`, or `Missing`.
   - List unchecked (`- [ ]`) items from `atdd-todo.md` (and any other checklist
     `.md` files), noting explicitly if any item or sub-item is already resolved
     in code (without editing `atdd-todo.md`).

4. **Present the summary:**
   - **Recommended Next Step:** One concrete next action (e.g., resuming a
     stashed spec or writing the next missing scenario).
   - **Missing / Stashed Specs (from Three Amigos):** Table or bullets with
     scenario name, source doc, target spec file, and status (`Missing` /
     `Stashed WIP`).
   - **Open Checklist TODOs:** Unchecked `- [ ]` items from `atdd-todo.md`.
   - **Working Tree & Stashes:** Any uncommitted changes or relevant stashes.
   - Use clickable `file://` links (URL-encoding spaces such as `My%20Drive`)
     for all referenced files, and ask which item the user wants to tackle
     next.
