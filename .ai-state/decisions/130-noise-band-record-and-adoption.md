---
id: dec-130
draft_id: dec-draft-d6f3a7ba
title: The noise band's record and its adoption as an instrument act
status: accepted
category: architectural
date: 2026-12-08
summary: A repeat measurement (an operate act any principal may run) commits one immutable record under the topic's .knotica/noise folder; only a person's band-adopt act, an instrument operation refused to agent, gate and policy at each edge and by the vault writer, puts one or more measurements into use as the topic's band, stored in loop-state.json beside the baseline, optionally setting the baseline to the mean of the pooled repeats with its run count.
tags: [eval, noise-floor, instrument, capabilities, loop-state, records]
made_by: agent
agent_type: systems-architect
branch: docs/memory-core-roadmap
pipeline_tier: full
affected_files:
  - src/knotica/core/records/noise.py
  - src/knotica/core/operations/record_noise.py
  - src/knotica/core/operations/adopt_band.py
  - src/knotica/core/band.py
  - src/knotica/core/loop_state.py
  - src/knotica/core/operation_classes.py
  - src/knotica/core/capabilities.py
  - src/knotica/evals/harness/repeat.py
affected_reqs: [REQ-01, REQ-02, REQ-05, REQ-07, REQ-11, REQ-12, REQ-13, REQ-14, REQ-15]
supersedes: null
re_affirms: null
dissent: "A separate band file written only by band-adopt would keep loop-state.json unchanged and avoid an older knotica dropping the band; storing the band beside the baseline costs three new fields and that drop, accepted so that one locked read cannot disagree with itself."
---

## Context

Thresholds become multiples of a measured spread, so whoever sets the spread sets how strict the gate is (owner's intake decision 2). Measuring is billed work an agent may do; putting a measurement into use must be a person's act, like setting a baseline by hand. `knotica eval` leaves its record in a throwaway clone, and every reader of `metrics.jsonl` takes any line as an observation, so a measurement needs a home of its own. A one-run baseline carries its own noise into every later comparison (owner's decision 4).

## Decision

Components added: `core/records/noise.py` (the measurement record family, schema 1, immutable records at `<topic>/.knotica/noise/<measurement_id>.json`), `core/operations/record_noise.py` (one `noise-record` transaction on the live vault, a record), `core/operations/adopt_band.py` (the `band-adopt` transaction, a decision and the fifth hand-set instrument operation), `core/band.py` (the stored band, its multiples and its derived state `in_use | stale | none`), `evals/harness/repeat.py` (the repeat run). The band lives in `loop-state.json` beside the baseline it is anchored to, with `baseline_runs` and `baseline_measurements`. The same act, naming the single id `none`, takes the band out of use (band and multiples removed, baseline and policy untouched), so the census and the hand-set operations do not grow. A band reads stale at once when the topic's golden set in force differs from its own (owner's review), and when the stored baseline's instrument differs. The loop-state writer lets only `band-adopt` change the band and the multiples, and lets a pass's reading set only a one-run baseline. A new merge guard refuses an incoming change to `loop-state.json` or to a measurement record on every merge into the default branch. The step's final verification broke that guard as first built, twice, and both are closed in the step: a link (symbolic or gitlink) at a topic's machine folder, at its records folder or at the topic's own entry stood in for a protected file without being one, so the guard now also refuses a link at the vault's top level or at or under a topic's machine folder, and a file where the machine folder or one of its guarded folders belongs; and a merged change to a topic's frozen golden set made its band stale with no person acting, so, by the owner's decision of 2026-12-09, the guard also refuses a branch whose own commits change a topic's frozen golden set (`golden.jsonl` or `MANIFEST.json` in the `datasets` folder of its machine folder), which then reaches the default branch only by a person's freeze. The review's staging files and the training set stay outside the guard (the first is recorded as td-092). A second round of the same verification broke it twice more, and both are closed at the root rather than by another pattern: a branch with several merge bases undid a person's act because the guard compared the branch with one base while a merge uses them all, so the guard now judges what the merge would commit against the default branch's head (a plain merge, a fast-forward, a conflicted merge its caller completes), keeping a check before git touches anything where the two sides share one merge base; and a merged link among a topic's ordinary pages let an agent's page write land on the loop state because the store followed links when it wrote, so the store now refuses to write or delete through a symbolic link below the vault's root (the root itself may be reached through one; reads are unchanged), a rule of the single mutation path that holds on every vault. A few writers under the vault's own machine folder (lock markers, the ingest journal, the confirmation nonces) write directly and not through the store, so the guard also refuses a link at or under that folder; a link made there by hand is a stated limit (td-093). A third round found that a merged `.gitattributes` line could make knotica's own next write of a loop state fail and leave it unreadable, and that the store's rule missed a path spelled with a parent segment; both are fixed (a merge that would change `.gitattributes`, `.gitignore` or `.gitmodules` at any depth is refused; the store refuses a write or a delete of a path with a parent segment). With that round the owner decided, on 2026-12-09, where this guard stops: it is a list of what a merge performed by knotica refuses to bring in, and the list is its limit. Every finding of the three rounds needed a branch built with raw git outside knotica; none got past with knotica's own tools; and whoever has raw git can commit to the default branch directly. So a hand-built branch can still disturb a vault in ways the list does not name, the specification says so, and the complete answer, an allowlist of what a merge may bring in, is left to the roadmap step where branches from other machines arrive (td-094).

Activation: no — the owner settled who may adopt (decisions 2 and 4); the remaining choices are listed for the owner's review in the plan.

## Considered Options

### A band file a person edits by hand, no unit
No new unit or operation. Unguarded by knotica's edges, unreadable through tools as a decision, and it lets the band drift from the baseline it is meant to describe.

### The measurement sets the band itself
Fewest steps. An agent's measurement would set the gate's strictness, against the owner's decision.

### A separate person's act over immutable records (chosen)
Records are values; adoption pools them, checks the minimum (5 repeats, one commit, instrument and golden set, a spread above zero) and writes band and, optionally, a mean baseline in one commit.

## Consequences

Positive: the instrument guard extends to the band by construction on every path the plan lists (P1 to P9); the baseline can carry less noise; measurements accumulate as data for td-087. Negative: `loop-state.json` grows three fields; an older knotica that rewrites the state drops the band (fails safe to no band); each one-topic status reads up to ten records.

## Disconfirmation

- **Falsifier:** verification finds any path that changes the band, the multiples, `baseline_runs` or `baseline_measurements` for a principal that is not a person, or a `noise-record` commit that rewrites a record. Either refutes "by any path".
- **Steelmanned runner-up:** a separate band file, written only by `band-adopt` and guarded by the transaction backstop alone. It keeps `loop-state.json` unchanged and avoids the older-version drop. It was set aside because the band is meaningful only against the baseline it is anchored to, and two files read separately can disagree inside a pass; one locked read of one document cannot.
- **Reversal trigger:** if no band is put into use on any topic by the end of stage 1, or the merge guard blocks a legitimate merge that cannot be exempted narrowly, revisit the storage and the guard.

## Refuting measurement

`NOISE_FLOOR.md` and the step's verification report: a path of the plan's list (or one it missed) that changes a protected field for a non-person.
