---
name: atdd-todo
description: >-
  Adds, updates, or checks off items in the external ATDD TODO checklist
  (atdd-todo.md). Use when the user asks to record review findings, follow-ups,
  or TODOs in the checklist, or mark items completed or obsolete.
---

# ATDD TODO Checklist Maintenance

Use this skill to keep the external ATDD checklist up to date with review
findings, follow-up tasks, and completed work. Read `.agents/atdd.json`
(`docs_dir`) or the repository's `GEMINI.md` to locate the external ATDD
folder.

## Guardrails

- **No Repo Checklists:** Never store checklists, TODOs, or planning notes
  inside the git repository. Always update `atdd-todo.md` in the configured
  external ATDD docs directory (`docs_dir` in `.agents/atdd.json` or
  `~/Library/CloudStorage/GoogleDrive-*/My Drive/Documents/ATDD/`).
- **Read Before Writing:** Always read `atdd-todo.md` before modifying it so
  existing items are preserved and duplicates are avoided.
- **Preserve History:** Do not silently delete open items. Mark completed or
  obsolete items with `- [x]` and a brief resolution note unless the user
  explicitly asks to prune them.

## Steps

1. **Locate and read `atdd-todo.md`:**
   - Resolve `docs_dir` from `.agents/atdd.json` (or `GEMINI.md` / default Drive
     ATDD path) and read `atdd-todo.md`.
   - If the sandbox blocks access to `~/Library/CloudStorage/`, re-run the
     read/list command with `BypassSandbox: true` per terminal sandbox rules.

2. **Deduplicate and reconcile:**
   - Compare new findings or tasks against existing `- [ ]` and `- [x]` items
     to avoid adding duplicates.
   - Check whether any existing `- [ ]` item has been resolved or made obsolete
     by recent changes, and mark it `- [x]` with a concise note.

3. **Update `atdd-todo.md`:**
   - Format each item as a GitHub-style markdown task (`- [ ]` or `- [x]`)
     with a bold one-line summary naming the exact file path(s), followed by
     concise indented sub-bullets describing the concrete change or rationale.
   - Wrap lines cleanly (`<= 80` characters) and keep markdownlint-clean
     formatting.
   - Write the update directly to `atdd-todo.md` (if `write_file` cannot
     access paths outside the workspace, write via a targeted command with
     `BypassSandbox: true`).

4. **Verify and report:**
   - Re-read `atdd-todo.md` to confirm its exact contents.
   - Run `markdownlint-cli2` on `atdd-todo.md` (and any modified markdown files)
     if available.
   - Summarize what was added or checked off with a clickable `file://` link to
     `atdd-todo.md`.
