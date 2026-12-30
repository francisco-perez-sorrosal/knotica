---
id: dec-draft-bd7ec431
title: "The floors judge what would land: the candidate merged into the default branch's newest commit, in a throwaway clone"
status: proposed
category: behavioral
date: 2026-12-30
summary: "A candidate's floors compare the default branch's newest commit with what the gate's own merge of the candidate would leave there. The merge is made in a clone that is deleted. A candidate that cannot be merged, or that a fault keeps from being judged, reads look on every floor. The verdict kept for the present wiki, rules and switch is taken again, never merely the newest."
tags: [floors, gate, trial-merge, verdict]
made_by: user
branch: wip-deterministic-floors
pipeline_tier: full
affected_files:
  - src/knotica/core/content_gate.py
  - src/knotica/core/content_verdict.py
  - src/knotica/core/trial_merge.py
  - src/knotica/core/floors/recorded.py
affected_reqs: [REQ-12, REQ-13, REQ-16]
dissent: "The fork point needs no clone and never moves: one candidate has one verdict for good, whatever lands beside it. Two to four seconds and a copy of the vault for each judgement are paid for faults that only two changes together make, which may be rare."
---

# The floors judge what would land

## Context

The floors compare two states of the wiki. For a candidate the first design took the commit it forked from
and its own tip. That fails a sound candidate that cites a source, or links a page, the wiki gained after
the fork, and it fails it for good. It also misses two changes that break something only together: each
drops one of the last two citations of a source, or one links the page the other removes.

The owner chose the merged result on 2026-12-28.

## Decision

- **The base is the default branch's newest commit, and the state judged is what the gate's merge would leave
  on it.** The merge is the call the gate lands work with, guard included, made in a clone. The clone is
  deleted whatever happens. The vault is only read.
- **The verdict names the candidate's own commit**, never the trial's, which nothing keeps.
- **With no merged result every floor reads look** and says why, with the paths: a conflict, no shared history,
  the merge guard. No floor refuses such a candidate. A fault of git, of the disk or of the reading reads look
  too and never stops the pass.
- **The verdict that stands is the one decided from the same commit, wiki, rules and switch.** The newest one
  is not enough: a switch turned off, on and off again leaves the verdict made under the other state as
  the newest.
- **A candidate the default branch already holds keeps the verdict it was given**, whatever changed since. With
  none, it reads not applicable.
- **Any record of the commit that cannot be read stops the candidate**, whatever switch it was made under: it
  may hold a failure.
- **The floors judge outside the vault's lock, and the record is written under it**, once the pass has asked
  whether another pass ended the candidate.
- **The record takes the ending before the candidate leaves its name.** A pass killed in between leaves a
  candidate the next pass ends again, never a record that says it waits when it is gone.

## Considered Options

### The merged result, in a clone (chosen by the owner)

- Pro: it judges what a person will find on the default branch, and a replay of the merge commit gives the same.
- Con: a clone for each judgement, and a verdict that goes out of date when the wiki changes.

### The fork point

- Pro: no clone, and one verdict for each candidate.
- Con: it fails sound candidates for good and misses what two changes break together.

### `git merge-tree`, or a merge in the vault's own work tree

- The first needs git 2.38 and a second implementation of the merge guard. The second dirties the tree a
  person has open.

## Consequences

- Positive: one way to merge, so the trial and the landing cannot follow different rules.
- Negative: a look caused by a passing fault, such as a full disk, is kept under the same id. It is judged again
  only when the wiki, the rules or the switch changes.
- Negative: a candidate that conflicts gets no findings, so its author learns of its faults only after the
  conflict is cleared.
- Negative: when the findings together hold what looks like a secret that no single one holds, the record keeps
  every outcome, page and count and hides the words of every finding.
- The clone does not hold the vault's local git configuration. A merge rule set only there is not tried.

## Disconfirmation

- **Falsifier:** a merged candidate whose replayed merge commit gives another outcome of any floor than its
  last verdict; or a trial that leaves a file, a ref or a clone behind.
- **Steelmanned runner-up:** the fork point. It is free, stable and easy to explain. It loses because its wrong
  failures cannot be mended by the author: nothing in the candidate is at fault.
- **Reversal trigger:** the clone takes longer than the evaluation it precedes, or two years of records hold no
  fault that only two changes together made.
