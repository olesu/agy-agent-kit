---
name: todo
description: >-
  Reads, adds, updates, or checks off items in the external project TODO
  checklist configured in `.agents/project.json` (`docs_dir` and optional
  `todo_file`, defaulting to `todo.md`). Use when the user asks to view
  open TODOs, record review findings or follow-ups, or mark items completed
  or obsolete.
---

# External Project TODO Checklist

Use this skill to keep the external project TODO checklist up to date with
review findings, follow-up tasks, and completed work without storing planning
notes in the git repository.

## Guardrails

- **No Repo Checklists:** Never store checklists, TODOs, or planning notes
  inside the git repository. Always use the external folder configured in
  `.agents/project.json` (`docs_dir`) and `todo_file` (default `todo.md`).
- **Read Before Writing:** Always call `read_todo` before modifying the
  checklist so existing items are preserved and duplicates are avoided.
- **Preserve History:** Do not silently delete open items. Mark completed or
  obsolete items with `- [x]` and a brief resolution note unless the user
  explicitly asks to prune them.

## Steps

1. **Read the current checklist:**
   - Call the `read_todo` MCP tool (from `project-kit`) with `repo_path` set
     to the active workspace root.
   - If the MCP server is unavailable, run the CLI fallback inside the sandbox
     first, retrying with `BypassSandbox: true` only if reading
     `~/.gemini/config/` or `~/Library/CloudStorage/` is blocked:

     ```sh
     python3 -B \
       ~/.gemini/config/plugins/project-kit/skills/todo/scripts/todo_store.py \
       --read --repo <repo-root>
     ```

2. **Deduplicate and reconcile:**
   - Compare new findings or tasks against existing `- [ ]` and `- [x]` items
     to avoid adding duplicates.
   - Check whether any existing `- [ ]` item has been resolved or made obsolete
     by recent changes, and mark it `- [x]` with a concise note.

3. **Format and save the checklist:**
   - Format each item as a GitHub-style markdown task (`- [ ]` or `- [x]`)
     with a bold one-line summary naming the exact file path(s), followed by
     concise indented sub-bullets describing the concrete change or rationale.
   - Wrap lines cleanly (`<= 80` characters) and keep markdownlint-clean
     formatting.
   - Persist via the `save_todo` MCP tool with `repo_path` and `content` (it
     writes the external file and runs `markdownlint-cli2` automatically).
   - If the MCP server is unavailable, pipe the updated markdown to the CLI
     fallback (`--write --repo <repo-root>`).

4. **Verify and report:**
   - Confirm the target path and `URI` returned by `save_todo` (or re-read if
     needed).
   - Summarize what was read, added, or checked off with a clickable `file://`
     link to the checklist file.
