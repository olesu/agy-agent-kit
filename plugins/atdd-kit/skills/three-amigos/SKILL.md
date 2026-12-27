---
name: three-amigos
description: >-
  Facilitates a workshop-only Three Amigos specification session with the user
  as Business Amigo and two read-only subagents (shaper and skeptic), producing
  a markdown checklist with concrete examples and architectural placement.
---

# Three Amigos Specification Workshop

Use this skill when the user wants to refine a feature, rule, or change before
writing any acceptance specs or production code.

- **Workshop-only (no code/spec edits):** Do not edit source files, acceptance
  specs, DSLs, drivers, or unit tests. Only write the finalized workshop
  conclusions document to the external ATDD folder (`docs_dir` in
  `.agents/project.json` or `GEMINI.md`), keeping the repository clean of workshop
  docs.
- **Output:** A synthesized markdown **checklist with concrete examples**
  (tables / Given-When-Then), **architectural placement**, and **open
  decisions** for the Business Amigo.

## Roles

- **Business Amigo (User):** Owns the *what*, the *why*, domain rules, and all
  scope/tie-breaker decisions.
- **Facilitator (You):** Runs the workshop, enforces debate caps, and
  synthesizes the final checklist and open questions.
- **The Shaper (`shaper`):** Pre-defined read-only Developer Amigo subagent.
  Proposes an ordered slice sequence tagged with work-item modes (defined in
  `shaper`), happy-path examples, and clear Hexagonal placement.
- **The Skeptic (`skeptic`):** Pre-defined read-only Tester Amigo subagent. Hunts
  ambiguities, conflicting rules, oversized/entangled slices, and realistic
  boundary cases with concrete counter-examples (`[Blocker]`, `[Split?]`,
  `[Defer?]`).

---

## Run the Workshop (Capped Debate)

Keep the debate short and punchy — **maximum 1 rebuttal round** before
synthesizing for the Business Amigo:

1. **Snapshot Context:** Call the `snapshot_context` MCP tool (`atdd-kit`)
   with `repo_path` set to the active workspace root before invoking `shaper`
   and `skeptic` (pass `include_drive: false` only if Drive is unavailable).
   CLI fallback if MCP is unavailable:

   ```sh
   python3 -B ~/.gemini/config/plugins/atdd-kit/skills/three-amigos/scripts/snapshot_context.py
   ```

   Pass the snapshot into `shaper` and `skeptic` prompts so they start with an
   exact baseline of existing specs, DSL/drivers, source layout, and prior
   workshops.
2. **Intake:** Confirm the user's feature/change idea and goal. Ask a quick
   clarifying question *only* if the core intent is completely missing;
   otherwise start immediately.
3. **Shaper's Opening:** Invoke `shaper` (`invoke_subagent` with `TypeName:
   "shaper"`, `Model: "flash"`) with the user's idea and the context snapshot,
   instructing it to treat the snapshot as primary context before reading
   files. It returns an ordered, tagged **Slice Sequence** (one conceptual unit
   per slice, no compound "and"), happy-path table, and Hexagonal placement.
4. **Skeptic's Challenge:** Invoke `skeptic` (`invoke_subagent` with `TypeName:
   "skeptic"`, `Model: "flash"`) with the user's idea, the context snapshot,
   **and** `shaper`'s proposal, instructing it to treat the snapshot as primary
   context before reading files. It returns tagged `[Blocker]`, `[Split?]`,
   and `[Defer?]` challenges with concrete counter-examples or split proposals.
5. **Shaper's Rebuttal (1 turn only):** Message `shaper` (`send_message`)
   with `skeptic`'s challenges. `shaper` responds concisely with what to absorb,
   what to simplify via a constraint, and what remains an open Business
   decision.
6. **Facilitator Synthesis:** Present **one** consolidated response to the
   Business Amigo using the template below.

---

## Output Template

Present the synthesized workshop output in this structure:

```markdown
## Workshop Summary: <Feature / Change Name>

Status: open

### 1. Slice Sequence
<1-2 sentences defining v1 in-scope and explicitly out-of-scope.>
<Illustrative tags below; use whichever work-item modes the slices need.>

1. `[Tidy]` <Prerequisite structural step in 1 sentence, no compound "and" — or omit if none> — *Layers:* `<files/types>`
2. `[Vertical]` <Single behavioral rule in 1 sentence, no compound "and"> — *Layers:* `<DSL/Driver + Domain + UI>`
3. `[Adapter Integration]` <Real technology adapter behind domain port in 1 sentence, no compound "and"> — *Layers / Mocked boundary:* `<Adapter / port + stubbed external boundary>`

### 2. Architectural Placement
- **Domain (`domain/` or `Domain/`):** <entities, domain/use-case services, or driven ports>
- **Adapters (`adapters/` or `Adapters/`):** <adapters / ACL / error boundaries, or "None">
- **UI (`ui/` or `UI/`):** <view model / presenter / view state, or "None">
- **Tests (`specs/` / `dsl/` / `driver/` / `e2e/` or Swift equivalents):** <spec, DSL, or E2E surface impacted>

### 3. Specification Checklist & Concrete Examples
| # | Scenario / Rule | Input / Given | Expected Outcome / Then | Status |
|---|---|---|---|---|
| 1 | ... | ... | ... | Confirmed / Needs decision |

- [ ] **<Concrete rule + example reference>**
- [ ] ...

### 4. Open Decisions for Business
**Blockers (decide before writing specs):**
1. **<Question>** — *Context:* <1 sentence>.
   - Option A: <outcome>
   - Option B: <outcome>

**Split Proposals ([Split?] — resolve before persisting):**
1. **`[Split?]` <Slice or spec to split>** — *Why:* <1 sentence>.
   - Proposed sequence: `1. [Tidy] ... -> 2. [Vertical] ... -> 3. [Adapter Integration] ...`

**Defer Candidates (confirm out-of-scope for v1):**
- `[Defer?]` <Edge case + concrete example + recommended default>
```

When the Business Amigo answers the open decisions, update the checklist and
examples. Only re-consult `shaper` or `skeptic` if a business decision
introduces a brand-new rule conflict or architectural shift.

---

## Persist Workshop Conclusions

Once all `[Blocker]` and `[Split?]` decisions are resolved with the Business
Amigo, save the finalized conclusions to the external ATDD folder (never inside
the repository) by calling the `save_workshop_doc` MCP tool (`atdd-kit`) with
`repo_path`, `slug`, and `content` (plus optional `dry_run` or `overwrite`). CLI
fallback via stdin if MCP is unavailable:

```sh
python3 -B ~/.gemini/config/plugins/atdd-kit/skills/three-amigos/scripts/save_workshop_doc.py --slug <feature-slug>
```

The tool enforces kebab-case `three-amigos-<feature-slug>.md` naming, refuses
repo writes and unresolved `[Blocker]` or `[Split?]` tags, checks required
sections (including a slice sequence) and a Given/When/Then table (plus any
`required_layers` configured in `.agents/project.json`), runs `markdownlint-cli2`,
and prints a URL-encoded `file://` URI.

Include enough concrete detail for a fresh, empty context to write the
acceptance specs directly:

- **Metadata & checklist lifecycle:** Start persisted docs with `Status: open`
  beneath the title and include unchecked `- [ ]` items for finalized rules and
  scenarios. Flip to `Status: done` (or check off items) once all slices land so
  `collect_atdd_status` / `whats-next` summarizes finished workshops
  automatically.
- Finalized **Slice Sequence** (every tagged slice in order, including any
  `[Tidy]` prep steps and the mocked/stubbed boundary contract for each
  boundary slice)
- **Specification-level placement only:** Describe Hexagonal layers,
  types/ports, and observable contracts — do **not** write line-by-line control
  flow or implementation pseudo-code inside workshop docs.
- Existing specs and DSL surface to reuse or keep untouched (exact file paths
  and method names)
- Finalized business rules, exact user-facing copy, and explicit out-of-scope /
  deferred items
- **Acceptance vs. unit-test boundary:** Cover core domain behaviors and key
  user-visible failure/warning outcomes in acceptance specs (`.feature` / spec
  files); reserve parser, schema, and combinatorial edge cases for focused unit
  tests.
- **Declarative spec language:** Keep acceptance scenarios in pure domain
  vocabulary — avoid leaking internal task/step IDs, raw enum literals,
  regexes, raw hashes, or config syntax unless they are the domain rule itself.
- Concrete scenario table (Given / When / Then) and target spec file(s)
- Hexagonal architectural placement across the repository's layers

Do not embed ad-hoc `protected_paths` workaround notes inside persisted
workshop docs; the workshop defines the target spec file(s) and scenarios, and
the user chooses whether to author and commit the failing spec first (Path A)
or explicitly approve authoring that exact spec path during `implement-spec`
(Path B).
