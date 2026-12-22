---
id: dec-159
draft_id: dec-draft-0fb227f4
title: "Progress is one append-only Markdown journal per topic, written on the default branch by its own operation"
status: accepted
category: architectural
date: 2026-12-16
summary: "Step 2.1 adds <topic>/.knotica/progress.md, a journal of entries under a one-line heading (## <id> | <kind>/<id> | <title>), grammar and parsing in core/progress_journal.py (pure), appended by core/operations/progress_append.py in one progress-append commit (a record) that reads the stored bytes inside the lock and changes none of them. No body line may read as a heading. Read newest first, paged; step 2.2's begin and end call these."
tags: [progress, session-layer, journal, step-2.1]
made_by: agent
agent_type: systems-architect
branch: docs-memory-core-roadmap
pipeline_tier: full
affected_files:
  - src/knotica/core/progress_journal.py
  - src/knotica/core/operations/progress_append.py
  - src/knotica/mcp_server/tools_dispatch_session.py
  - src/knotica/cli/session_layer.py
affected_reqs: [REQ-25, REQ-26]
supersedes: null
re_affirms: null
dissent: "One file per entry would never conflict in a merge and would survive a step 2.2 end that commits on a work-item branch; set aside because entries must outlive their branch (a refused branch is deleted, and the journal records failures too), and one file keeps the roadmap's name and one grep."
---

## Context

Each session leaves one entry saying what it did; a fresh session reads the newest. The journal
must survive the work it describes, never let one entry forge another, and stay readable in a diff.
The operation log drops earlier entries per page (td-078), so it is not a journal.

## Decision

One Markdown file per topic, `progress.md` in the machine folder, appended on the default branch only
(refused elsewhere), one entry per commit (`progress-append`, a record). Ids are the entry's UTC
second, with `-<n>` when two share one. The writer reads the stored bytes inside the lock and writes
them back unchanged with the new entry after them; text that is not an entry is kept and counted as
`skipped` on read. The pure grammar (`core/progress_journal.py`) lets step 2.2's `end` compose an
append into its own commit. The surface is dec-150.

## Considered Options

- **One append-only file, default branch (chosen).**
- **One file per entry.** No merge conflict; changes the roadmap's name; needed only if entries
  were written on branches.
- **A union merge attribute.** Cannot be installed into existing vaults (no merge may change git's
  control files).
- **The operation log.** Keeps only the latest entry per page.

## Consequences

- Positive: append-only by construction; one grep lists entries; entries outlive branches.
- Negative: the file grows without bound (only reads are bounded; no archive rule yet); a hand edit
  can rewrite history (stated limit).

## Disconfirmation

- **Falsifier.** Step 2.2's design needing `end` to commit on a work-item branch; or a merge conflict
  on `progress.md` in any vault.
- **Steelmanned runner-up.** One file per entry under `<topic>/.knotica/progress/`, named by its id:
  no two writers ever touch one file, a branch can carry entries that merge cleanly, and an archive
  rule is a folder move.
- **Reversal trigger.** Either falsifier event; or a journal on the evidence base passing 1 MB.
