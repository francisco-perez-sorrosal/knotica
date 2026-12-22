---
id: dec-157
draft_id: dec-draft-c37237fe
title: "A topic's goals and charter are two merge-guarded JSON records with one writer, additive, unknown fields carried"
status: accepted
category: architectural
date: 2026-12-16
summary: "Step 2.1 adds <topic>/.knotica/goals.json and charter.json (schema_version 1), parsed and rendered by one module (core/goals/record.py) and written by one operation module (core/operations/goals_record.py: the owner's approval and a check's verdict), each reading the stored record inside the vault's lock. Unknown fields are carried at both levels, a record of a higher version is read and never written, a contradiction reads as malformed, and the merge guard refuses any merge that changes either file."
tags: [goals, charter, records, merge-guard, schema, step-2.1]
made_by: agent
agent_type: systems-architect
branch: docs-memory-core-roadmap
pipeline_tier: full
affected_files:
  - src/knotica/core/goals/record.py
  - src/knotica/core/goals/read.py
  - src/knotica/core/goals/project.py
  - src/knotica/core/operations/goals_record.py
  - src/knotica/core/vault_layout.py
  - src/knotica/core/operation_classes.py
affected_reqs: [REQ-02, REQ-03, REQ-04, REQ-09, REQ-11, REQ-13, REQ-14]
supersedes: null
re_affirms: null
dissent: "An immutable record per check, as noise and canary records are, would keep every verdict as data rather than only in git history and make the pass rate a fold that no rewrite can damage; one rewritten file trades that for a single small read on the overview's path. Refuted by a lost field or by a reader that needs every verdict within the overview's bound."
---

## Context

Roadmap step 2.1 gives a topic a charter and a list of goals the owner approves, each closed only by
a deterministic check (dec-155). The state must be read by every status surface (the overview has a
3-second bound over three vaults), written by exactly two acts (an approval, a verdict), survive an
older build reading a record a newer one wrote (the loop state lost fields that way on 2026-12-16),
and never arrive by a merge from a branch built elsewhere.

## Decision

1. Two files per topic in its machine folder: `goals.json` (`schema_version`, `next_id`, goals in
   priority order then retired ones; per goal its fixed `question`, `must_cite`, `sibling`, its
   `retired_at`, `passes`, `closed_at`, `checks_run`, `checks_passed`, the newest check's evidence
   and, once closed, `sibling_check`) and `charter.json` (`summary`, `covers`, `leaves_out`,
   `owner_words`, `approved_at`, `approved_by`). JSON, `schema_version` 1, additive only.
2. One parser and one renderer (`core/goals/record.py`): known keys in a fixed order, then every
   unknown key at the record and the goal level as read. A record of a higher `schema_version` is
   read for its known fields and refused for writing (`INVALID_FRONTMATTER`); a record whose fields
   contradict each other is `unreadable` (`malformed`), never a pass rate.
3. One writer module (`core/operations/goals_record.py`): `approve_goals` (operation
   `goals-approve`) writes both files in one commit; `record_goal_verdict` (operation
   `goal-verdict`) writes `goals.json` only. Both read the stored files inside the transaction's
   lock and refuse when the vault is not on its default branch.
4. Ids `g-NNN` are minted from `next_id` and never reused; retired goals stay in the record.
5. A stored answer is capped at 2,000 code points and every evidence carries `answer_truncated`.
6. `vault_layout.merge_refusal` gains the two files as protected machine records, so they reach the
   default branch only by their writer.

## Considered Options

- **Two rewritten JSON files, one writer (chosen).** One small read per topic for the pass rate; the
  approval and the verdict are each one commit; git history holds every verdict.
- **An immutable record per check plus a derived state.** Every verdict as data; a damaged derived
  state can be refolded. Costs a record family and a guard entry per check, a fold on the overview's
  path, and a second place where "what a goal is" lives.
- **One file with a charter section.** One path fewer, but every verdict rewrites the topic's
  self-description, and step 2.3's catalog would parse goals to route.
- **Markdown with front matter.** Readable in a diff, but a second parser style for a machine record
  in a folder Obsidian hides anyway.
- **The topic overlay `SCHEMA.md`.** A scored, linted page family: the record would reach the answer
  path.

## Consequences

- Positive: the pass rate is one parse; a newer build's fields survive an older build; a forged
  approval or verdict cannot arrive by merge; step 2.3's vault charter is the same record plus `kind`.
- Negative: only the newest check's evidence is in the record (history in git); a commit made by
  hand can change either file (stated limit); the merge guard's literal set, its tests and the
  documents' protected lists move.

## Disconfirmation

- **Falsifier.** On `knotica-memory`, from the landing to 30 days after, any commit on the default
  branch that changes either file with a `Knotica-Operation` other than `goals-approve` or
  `goal-verdict`; or the field-preservation property test finding a field lost through an approval
  or a verdict.
- **Steelmanned runner-up.** An immutable record per check under `<topic>/.knotica/goals/checks/`,
  with the goal list as a small approved record: verdicts would be append-only data like noise and
  canary records, the pass rate a pure fold, and no writer would ever rewrite evidence.
- **Reversal trigger.** A reader (step 2.2's bearings, the falsifier's record) needing every verdict
  of a goal by machine within the overview's bound, or a field lost in a rewrite.

**Activation:** no — the trade-offs were settled at the specification review of 2026-12-16; this
records the design that carries them.
