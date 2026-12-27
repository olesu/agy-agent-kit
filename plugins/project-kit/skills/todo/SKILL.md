---
name: todo
description: >-
  Reads, adds, updates, or removes completed or obsolete items in the external
  project TODO checklist configured in `.agents/project.json` (`docs_dir` and
  optional `todo_file`, defaulting to `todo.md`). Use when the user asks to
  view open TODOs, record review findings or follow-ups, or remove completed or
  obsolete items.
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
- **Active Items Only:** Keep the checklist strictly to open (`- [ ]`) items so
  context stays lean. Remove completed or obsolete items instead of keeping
  `- [x]` history (git history records completed work), and report each removed
  item briefly in your reply.

## Steps

1. **Read the current checklist:**
   - Call the `read_todo` MCP tool (`project-kit`) with `repo_path` set to the
     active workspace root. CLI fallback if MCP is unavailable:

     ```sh
     python3 -B ~/.gemini/config/plugins/project-kit/skills/todo/scripts/todo_store.py --read --repo <repo-root>
     ```

2. **Deduplicate and reconcile:**
   - Compare new findings or tasks against existing `- [ ]` items to avoid
     adding duplicates.
   - Remove any existing `- [ ]` (or leftover `- [x]`) items that have been
     resolved or made obsolete by recent changes, and note each removal for
     your reply.

3. **Format and save the checklist:**
   - Format each open item as a GitHub-style markdown task (`- [ ]`) with a
     bold one-line summary naming exact file path(s), followed by concise
     indented sub-bullets describing the concrete change or rationale.
   - If no open items remain, keep the H1 heading and a single `(No open TODOs)`
     line so the file stays non-empty and markdownlint-clean.
   - Wrap lines cleanly (`<= 80` characters) and keep markdownlint-clean
     formatting.
   - For single-item updates, prefer the atomic `add_todo_item` (`repo_path`,
     `title`, optional `details`) or `remove_todo_item` (`repo_path`, `match`)
     MCP tools to avoid re-emitting the entire checklist. CLI fallback:
     `--add "<title>" [--detail "<line>"]` or `--remove "<match>"`.
   - Reserve `save_todo` (CLI `--write`) for multi-item rewrites, reordering,
     or initial custom headings. All write paths run `markdownlint-cli2`
     automatically.

4. **Verify and report:**
   - Confirm the target path and `URI` returned by the write tool (or re-read
     if needed).
   - Summarize what was read, added, updated, or removed (including concise
     resolution notes in chat for removed items), with a clickable `file://`
     link to the checklist file.
