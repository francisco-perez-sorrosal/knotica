---
id: dec-124
draft_id: dec-draft-3104dfba
title: Human touches per merged change are computed from first-parent history, classifying each commit by its recorded operation trailer
status: accepted
category: architectural
date: 2026-12-06
summary: "Two new stdlib-only core modules. One declares closed operation types whose members carry the Knotica-Operation value and a decision-or-record class, and from which the subject op is derived, so a wrong pairing is unrepresentable. The other computes Measured or Unavailable from one git log read of the default branch, each first-parent commit a change and each merge holding the commits it brought in. No title or branch-name matching. History reads leave vcs.py for a sibling mixin module. metrics.py is untouched"
tags: [human-touch-metric, classification, git-history, status, operation-trailer, file-size]
made_by: agent
agent_type: systems-architect
branch: docs/memory-core-roadmap
pipeline_tier: standard
affected_files:
  - src/knotica/core/vcs.py
  - src/knotica/core/status.py
  - src/knotica/core/transaction.py
  - src/knotica/core/loop_state.py
  - src/knotica/core/loop.py
  - src/knotica/core/arena.py
  - src/knotica/cli/status.py
affected_reqs: [REQ-08, REQ-09, REQ-10, REQ-11, REQ-12, REQ-13, REQ-14, REQ-15, REQ-16, REQ-17]
dissent: "Title prefixes and branch-namespace rules would keep the trailer block minimal, avoid committing a value vocabulary to history forever, and let old commits be re-derived from text if the operation set is redesigned; the chosen closed value set instead becomes a public contract that is never renamed or removed."
---

# Human touches per merged change are computed from first-parent history, classifying each commit by its recorded operation trailer

## Context

The roadmap's headline metric must come from a vault's own history. The owner fixed the definitions:

- a merged change is each first-parent commit on the default branch, and a merge holds the commits it brought in;
- a touch is a `human` commit whose operation is a human decision.

The subject line and `log.md` cannot change, yet subject op names are overloaded:

- `loop` covers re-baselining, the baseline policy, bookkeeping and quarantine records;
- `arena` covers state and promotion;
- `curate_example` covers curation and the golden freeze;
- merges and the init commit carry no knotica op at all.

On 2026-12-06 the owner chose a fourth trailer, `Knotica-Operation`, so that the classifier reads data instead of matching titles.

## Decision

- **A classification module in `core`** declares closed operation types:
  - `TransactionOperation`, whose members carry the trailer value, the subject op and the class;
  - `MergeOperation` (`compile-promote`, `loop-promote`, `gate-merge`, `observe-merge`);
  - `InitOperation` (`vault-init`).

  `VaultTransaction` takes the member and derives the subject op from it, so no separate op argument exists to mismatch. Merge methods take only `MergeOperation`. The module also holds the pure block renderer and a total reader that returns `None` (read as `unknown`) for a missing, duplicated or unparseable key, or an unknown operation value. A fitness test pins the union of values and their classes to the spec's closed set. Members are additive only: a value is never renamed or removed.
- **A metric module in `core`:**
  - a pure `compute_touch_metric` over rows from **one** `git log` read of the default branch (trailer separator pinned on the read), linear in the number of commits;
  - a reader that returns `Unavailable` on any history failure;
  - `Measured(touches, attributed, unattributed)` with a ratio that is `None` when nothing is attributed;
  - rendering into the `summary` and `attention` payloads and the three text surfaces;
  - no cache.
- **The prerequisite split.** The read-only history queries leave `vcs.py` (765 lines, 800 ceiling) for a sibling mixin module.
- **`metrics.py` stays the `metrics.jsonl` reader.** This deviates from the roadmap sketch on purpose.

**Activation:** yes, on the classification sub-decision (a one-way element: values are written into history). The owner settled it, and the lens sweep (simplicity, testability, evolution) favours a closed type over prose matching.

## Considered Options

### Title prefixes and branch-namespace rules over the unchanged subject

No fourth trailer. But it freezes prose into a contract, guesses meaning from titles and branch names, and breaks silently when a title is reworded. This was the previous design, replaced on the owner's decision.

### Rename the subject ops

The cleanest data, but it changes the subject line, which is forbidden.

### Classify by changed paths

A re-baseline and loop bookkeeping write the same file.

### Put the metric in `metrics.py`

Mixes eval-record I/O with git-history analysis into about 450 lines.

## Consequences

- **Positive:**
  - Classification is a lookup on recorded data.
  - The decision/record mapping stays editable in one declaration without rewriting history.
  - A wrong pairing of subject op and exact operation cannot be written.
  - The metric is defined today, and an unreadable history degrades to one unavailable block.
- **Negative:**
  - An exact operation recorded wrongly stays wrong in history (its class is still editable).
  - The closed value set becomes a public contract.
  - One `git log` per status or inbox call.

## Disconfirmation

- **Falsifier:** both of the following. Record both measurements under `.ai-state/measurements/`.
  - On `knotica-memory`, after landing, an owner-steered ingest whose calls left the declaration empty does not raise the touch count by its commit count, or a worker ingest declaring `agent` raises it at all.
  - The `attention` view takes more than 1 s on a synthetic vault of 10,000 commits.
- **Steelmanned runner-up:** title prefixes and namespace rules. They keep the trailer block minimal, avoid committing a value vocabulary to history forever, and let the classification of even old commits be re-derived from text if the operation set is later redesigned. They lose because they guess. A reworded title or a shared branch namespace silently moves a decision into records, the flattering direction for the headline metric.
- **Reversal trigger:** the closed value set needs a breaking rename across many members, or another consumer needs to classify commits that knotica did not write.
