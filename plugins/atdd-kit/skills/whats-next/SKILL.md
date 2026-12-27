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
   - Call the `collect_atdd_status` MCP tool (`atdd-kit`) with `repo_path` set
     to the active workspace root (reads `.agents/project.json` automatically).
     CLI fallback if MCP is unavailable:

     ```sh
     python3 -B ~/.gemini/config/plugins/atdd-kit/skills/whats-next/scripts/collect_atdd_status.py
     ```

2. **Review parsed summary & inspect referenced files only as needed:**
   - `collect_atdd_status` now parses active `three-amigos-*.md` docs down to
     slices, scenario rows, and unchecked tasks (pass `include_completed: true`
     for full bodies), and appends `=== PRE-CROSS-CHECK SUMMARY ===` matching
     scenarios against the spec index and `git stash show --name-only` while
     checking existence of paths referenced in `todo_file`.
   - Treat the compact spec index and pre-cross-check summary as the primary
     baseline. Call `read_file` only on individual specs or referenced files
     when verifying semantic resolution details not answered by existence or
     name matching.

3. **Confirm coverage:**
   - Review every scenario and Slice Sequence item in the parsed summary and
     pre-cross-check classifications (`Implemented`, `Stashed WIP`, `Missing`),
     and surface upcoming non-spec slices (e.g., `[Tidy]` prep steps or
     boundary/infrastructure slices). Flag any workshop listed under
     `Ready to close:` without editing it.
   - List unchecked (`- [ ]`) items from the configured TODO checklist (and
     any other checklist `.md` files), noting explicitly if any referenced path
     is missing or if an item is already resolved in code (without editing the
     checklist).

4. **Present the summary:**
   - **Recommended Next Step:** One concrete next action (e.g., running a
     prerequisite `[Tidy]` prep step, resuming a stashed spec, implementing the
     next missing `[Vertical]` scenario, or tackling an `[Adapter Integration]`
     slice).
   - **Upcoming Slice Items & Missing / Stashed Specs (from Three Amigos):**
     Table or bullets covering every upcoming tagged slice (with its tag) with
     source doc, target spec/layer, and status (`Pending`, `Missing`, or
     `Stashed WIP`). Call out any active `three-amigos-*.md` doc whose slices
     and scenarios are all implemented as ready to close (`Status: done` or
     checked-off `- [ ]` items).
   - **Open Checklist TODOs:** Unchecked `- [ ]` items from the configured
     TODO checklist.
   - **Working Tree & Stashes:** Any uncommitted changes or relevant stashes.
   - Use clickable `file://` links (URL-encoding spaces such as `My%20Drive`)
     for all referenced files, and ask which item the user wants to tackle
     next.
