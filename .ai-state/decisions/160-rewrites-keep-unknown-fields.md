---
id: dec-160
draft_id: dec-draft-fce72bfd
title: "Records rewritten whole keep the fields their writer does not know, and a record a build cannot read is refused, never rebuilt"
status: accepted
category: behavioral
date: 2026-12-16
summary: "The seven whole-file writers (loop state, arena state, compile state, canary state, a gap record, autonomy, format) read the stored record under their lock through core/kept_whole.py: absent writes the new record; unreadable refuses RECORD_UNREADABLE with the record byte for byte unchanged; parsed writes the new record with every key the model does not know kept at every nesting level (list elements matched on a declared identity). The overview shows a topic whose loop state cannot be read as a hole."
tags: [records, schema-evolution, loop-state, kept-whole, unattended-writers]
made_by: agent
agent_type: systems-architect
branch: docs-memory-core-roadmap
pipeline_tier: full
affected_files:
  - src/knotica/core/loop_state.py
  - src/knotica/core/arena.py
  - src/knotica/core/compile_state.py
  - src/knotica/core/operations/adopt_canary_band.py
  - src/knotica/core/records/gaps.py
  - src/knotica/core/overview_read.py
affected_reqs: [REQ-06, REQ-07]
dissent: "Pydantic extra=allow on every model would carry unknown fields through every value derived from a read with no second mechanism at the writer; the raw-mapping overlay keeps two representations of one record in step."
---

## Context

The loop state, arena state, compile state and canary state are Pydantic models that ignore unknown
keys, so every rewrite drops a newer build's fields; their readers return "no state" for a record
they refuse, and the writers then build a fresh one over it. Arena and compile writers write what the
caller built without reading the stored record at all.

## Decision

One helper, `core/kept_whole.py`, applied at each writer inside its lock: `read_for_rewrite` gives
`Absent | Parsed(value, raw) | Unreadable(reason)`; `Unreadable` refuses `RECORD_UNREADABLE`; otherwise
`document(stored, new)` emits the new record with each stored key the model does not know, at every
nesting level the model declares, list elements matched on the element model's `KEEP_IDENTITY`
(`ArenaVariant.id`, `CompileHistoryEntry.history_id`). A field the act removes (a band put out of use)
goes with everything inside it. Gap records keep nested `evidence` keys the way they already keep
top-level ones (`extra`). Readers are untouched, except the overview's loop-state read, which turns an
unreadable record into a hole.

## Considered Options

- **Pydantic `extra="allow"` on every model.** Carries extras through values derived from a read, but
  not through a writer that builds its record fresh (arena, compile), and it changes every reader's
  equality and parsing.
- **A raw-mapping overlay at the writer (chosen).** Robust to how the caller built the record;
  readers unchanged.

## Consequences

- A newer build's fields survive this build's rewrite; the floor (dec dec-163) keeps an older
  build from rewriting a vault a newer one wrote, which retention alone cannot (a kept field can go
  stale beside a changed neighbour).
- A record malformed by hand stops its writer and shows, instead of being reset.
- `DESIGN.md` § 7's "Machine-record schemas are frozen" row gains: rewrites keep unknown fields, and a
  record a build cannot read is refused.
- Refuted by: the round-trip property test finding a lost field; or, after landing, a rewrite by a
  build of this step that removes a key the previous version of the record held.
