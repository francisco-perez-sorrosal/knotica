---
id: dec-140
draft_id: dec-draft-eb25a632
title: Every reader of a path a caller, a link, an anchor or a staging row names reads through one seam that refuses a dot location
status: accepted
category: architectural
date: 2026-12-13
summary: A new module core/named_paths.py, over a new read-only store query VaultStore.location and the pure predicates vault_layout.is_dot_location and is_canary_location, is the one way eight existing units ask about a named path (its existence, its text, its text at a commit, its history), live or at a commit; a file at a commit is read as a blob, never through a revision expression; a probe tuple, a coverage test and a parameter census hold a ninth reader to it.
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
  - src/knotica/core/vcs_history.py
  - src/knotica/mcp_server/tools_dispatch_notes_common.py
affected_reqs: [REQ-25, REQ-26, REQ-29]
dissent: "Making every store read refuse a dot location would make the safe behaviour the default for every reader written later, which a list of readers cannot promise; the chosen seam leaves nothing at the type level stopping a ninth reader from calling the store directly."
---

## Context

The notes overlay, `golden.load`, the OKF export and the metadata tree read a path that a caller, a page's link, a note's anchor or a staging row names; each read it with `store.read_text`, `store.exists` or `vcs.read_file_at`, so a named path inside `.knotica` (the golden set then, the canary now) was read, quoted or copied. Search and `read_page` already refuse a dot segment by name.

## Decision

`VaultStore.location(path)` returns the vault-relative location the store's own resolution computes (links followed, `.` dropped, `..` folded). `vault_layout.is_dot_location` is true when a segment below the root begins with a dot, and `vault_layout.is_canary_location` when the location is at or under a topic's canary folder; both are pure. `core/named_paths.py` offers `named_exists`, `read_named`, `read_named_at` (a lexical fold at a commit: git follows no link in a tree read), `named_commits` (the history of a named path), and the two predicates over a store, and the eight units ask through it, answering as for a page that does not exist. Two tests and a census hold the rule. `NAMED_PATH_READERS` is one tuple of rows, the notes' and the golden review's, each probed with every form of a hidden name (direct, through a folder link, through a link that leaves the vault) against the reply for a name that never existed. A coverage test fails by name when one of the eight units is neither a row nor named with tests of its own (the metadata tree and the export, whose oracle is not that reply). A census over the published tool surface fails on a verb that publishes a path-naming parameter (a name with `page`, `pages`, `path`, `paths` or `target` as a word, or the description of the `Page` alias anywhere in its schema) and is in none of three places: a row of the tuple; the units shown to refuse a dot segment by name at the published tool (`read_page`, `list_links`, `write_page`, `gap_report`); or a declared list of parameters that mean something else.

As built, five rules were added to the first design, each from a review:

- A path is tested as written before any link is resolved, and then where it resolves. So a link inside a dot folder is never followed to learn anything about it.
- A link that loops, or that leaves the vault, leads nowhere in it: a named path through one is absent. A path that leaves the vault as written is refused as before.
- The history of a named path goes through the seam too: a path in a dot location has no commits, as it has no text.
- `VaultHistoryQueries.read_file_at`, the shared reader of a file at a commit, reads a blob (`git cat-file blob`). It ran `git show <ref>:<path>`, and git read two dots in the path as a range, so a name such as `page.md..HEAD` returned whole commit patches, files in dot folders included. That was in the product before this decision and is closed where it was, for every caller.
- `gap_report`'s existence test of the pages it is given, and the loop's fault classifier's, stay off the seam. Both build their path through the page-name rule, which refuses a dot segment by name exactly as `read_page` does, and `read_page` reads the content through the same link a hand-made folder link would offer: closing two existence tests beside a reader that reads the page would close nothing. `gap_report` is listed with the units that refuse by name; the fault classifier, whose page names arrive as stored data, is a stated blind spot of the census.

**Activation:** fired (changes what eight existing units return, on every topic).

## Considered Options

### Option 1: one seam over a store query (chosen)

Pros: one rule, one place it is computed, links handled by the store's existing resolution. Cons: nothing at the type level stops a ninth reader calling the store directly.

### Option 2: every store read refuses a dot location

Pros: fail-closed by default. Cons: 97 calls of `read_text` in 77 modules read knotica's own records under `.knotica` and would all move to a second method in this step.

### Option 3: a check in each reader

Pros: no new module. Cons: eight copies of a rule with a link-following subtlety; the next reader copies it wrong.

## Consequences

Positive: the read of `golden.jsonl` through a note closes with the canary's, and a read at a commit can no longer be turned into a range. Verified on 13 hidden spellings against all eight units, over the server's standard input and the export's command line; `notes.list` over 300 notes took the same time before and after. Negative: eight units change what a caller sees on purpose; a reader of a link inside a page body, a path named under a parameter name and type the census does not catch, a page name that arrives as stored data, and a command that is no MCP tool (`tend okf export`) are held by the probe tuple, their own tests and review, not by the census. Not changed, and stated as limits in the reference: the page readers and walkers, `gap_report` and the fault classifier refuse a dot segment by name and follow a link made by hand; a hard link made by hand cannot be told apart by a location; a link committed by hand as a last segment reads at a commit as the link's own text. Found by the reviews and predating this decision, filed as debt: an attachment link that leaves the vault as written aborts the whole export; the page walker raises on a dangling folder link; a link out of the vault below a topic's `.knotica` stops the metadata tree's walk.

## Disconfirmation

- **Falsifier:** a tool returns a line of a file under a topic's `.knotica` when called with a name, a link or an anchor pointing there, after this lands.
- **Steelmanned runner-up:** Option 2 makes the safe behaviour the default for every reader written later, which is exactly what a list of readers cannot promise, and the 97 call sites are mechanical.
- **Reversal trigger:** a ninth named-path reader found reading a dot location after this lands moves the design to Option 2.
