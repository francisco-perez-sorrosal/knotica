---
id: dec-draft-eb25a632
title: Every reader of a path a caller, a link, an anchor or a staging row names reads through one seam that refuses a dot location
status: proposed
category: architectural
date: 2026-12-13
summary: A new module core/named_paths.py, over a new read-only store query VaultStore.location and the pure predicate vault_layout.is_dot_location, is the one way eight existing units read a named path, live or at a commit; a probe list and a parameter census hold a ninth reader to it.
tags: [named-paths, dot-folders, store, notes, okf, canary]
made_by: agent
agent_type: systems-architect
branch: wip/canary-holdout
pipeline_tier: full
affected_files:
  - src/knotica/core/named_paths.py
  - src/knotica/store/__init__.py
  - src/knotica/store/local.py
  - src/knotica/core/vault_layout.py
  - src/knotica/core/operations/capture_note.py
  - src/knotica/core/notes/store.py
  - src/knotica/core/notes/reconcile.py
  - src/knotica/core/operations/reanchor_note.py
  - src/knotica/core/golden_review.py
  - src/knotica/core/vault_metadata_tree.py
  - src/knotica/okf/export.py
affected_reqs: [REQ-25, REQ-26, REQ-29]
---

## Context

The notes overlay, `golden.load`, the OKF export and the metadata tree read a path that a caller, a page's link, a note's anchor or a staging row names; today each reads it with `store.read_text`, `store.exists` or `vcs.read_file_at`, so a named path inside `.knotica` (the golden set today, the canary tomorrow) is read, quoted or copied. Search and `read_page` already refuse a dot segment by name.

## Decision

`VaultStore.location(path)` returns the vault-relative location the store's own resolution computes (links followed, `.` dropped, `..` folded). `vault_layout.is_dot_location` is true when a segment below the root begins with a dot. `core/named_paths.py` offers `read_named`, `named_exists`, `read_named_at` (a lexical fold at a commit: git follows no link in a tree read) and `is_canary_location`, and the eight units read through it, answering as for a page that does not exist. A test holds the list of named-path readers and probes each; a census over the MCP parameter aliases that name a path fails on a unit in neither that list nor the list of units that refuse a dot segment by name.

**Activation:** fired (changes what eight existing units return, on every topic).

## Considered Options

### Option 1: one seam over a store query (chosen)

Pros: one rule, one place it is computed, links handled by the store's existing resolution. Cons: nothing at the type level stops a ninth reader calling the store directly.

### Option 2: every store read refuses a dot location

Pros: fail-closed by default. Cons: 97 calls of `read_text` in 77 modules read knotica's own records under `.knotica` and would all move to a second method in this step.

### Option 3: a check in each reader

Pros: no new module. Cons: eight copies of a rule with a link-following subtlety; the next reader copies it wrong.

## Consequences

Positive: today's read of `golden.jsonl` through a note closes with the canary's. Negative: eight units change what a caller sees on purpose; a reader of a link inside a page body is held by the probe list and review, not by the census.

## Disconfirmation

- **Falsifier:** a tool returns a line of a file under a topic's `.knotica` when called with a name, a link or an anchor pointing there, after this lands.
- **Steelmanned runner-up:** Option 2 makes the safe behaviour the default for every reader written later, which is exactly what a list of readers cannot promise, and the 97 call sites are mechanical.
- **Reversal trigger:** a ninth named-path reader found reading a dot location after this lands moves the design to Option 2.
