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
   - Call the `collect_atdd_status` MCP tool (from `atdd-kit`) with `repo_path`
     set to the active workspace root. It reads `.agents/project.json`
     (`docs_dir`, `todo_file`) automatically when present.
   - If the MCP server is unavailable, run the CLI fallback inside the sandbox
     first, retrying with `BypassSandbox: true` only if reading
     `~/.gemini/config/`, `~/Library/CloudStorage/`, or `git` is blocked:

     ```sh
     python3 -B \
       ~/.gemini/config/plugins/atdd-kit/skills/whats-next/scripts/collect_atdd_status.py
     ```

2. **Inspect repository specs & referenced files (inside sandbox):**
   - Locate the specs, DSL, and driver paths from `.agents/project.json` or
     `GEMINI.md` (defaulting to `Tests/Specs/`, `Tests/Dsl/`, `Tests/Driver/`).
   - Read spec files in parallel with `read_file` to see which scenarios are
     already implemented.
   - Read any workspace files referenced by unchecked (`- [ ]`) items in the
     configured TODO checklist (`todo_file` in `.agents/project.json`,
     defaulting to `todo.md`) to verify whether each item or sub-item is still
     open or already resolved in current code.

3. **Cross-check coverage:**
   - Compare every scenario and Slice Sequence item in each `three-amigos-*.md`
     doc against implemented specs and `git stash list` to classify specs as
     implemented, `Stashed WIP`, or `Missing`, and surface any upcoming `[Tidy]`
     prep steps or `[Adapter Integration]` items.
   - List unchecked (`- [ ]`) items from the configured TODO checklist (and
     any other checklist `.md` files), noting explicitly if any item or
     sub-item is already resolved in code (without editing the checklist).

4. **Present the summary:**
   - **Recommended Next Step:** One concrete next action (e.g., running a
     prerequisite `[Tidy]` prep step, resuming a stashed spec, implementing the
     next missing `[Vertical]` scenario, or tackling an `[Adapter Integration]`
     slice).
   - **Upcoming Slice Items & Missing / Stashed Specs (from Three Amigos):**
     Table or bullets covering upcoming `[Tidy]` / `[Adapter Integration]` items
     and `[Vertical]` scenarios with source doc, target spec/layer, and status
     (`Pending`, `Missing`, or `Stashed WIP`).
   - **Open Checklist TODOs:** Unchecked `- [ ]` items from the configured
     TODO checklist.
   - **Working Tree & Stashes:** Any uncommitted changes or relevant stashes.
   - Use clickable `file://` links (URL-encoding spaces such as `My%20Drive`)
     for all referenced files, and ask which item the user wants to tackle
     next.
