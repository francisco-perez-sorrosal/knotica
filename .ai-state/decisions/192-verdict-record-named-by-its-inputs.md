---
id: dec-192
draft_id: dec-draft-465ac657
title: "A verdict is one record for each thing judged, named by what decided it, and kept for good"
status: accepted
category: behavioral
date: 2026-12-26
summary: "Each verdict on a content candidate is one JSON file under <topic>/.knotica/verdicts/, committed on the default branch by the gate before the evaluation. Its id is the topic, the commit and a digest of what decided it: the candidate, the content of the wiki it was judged against, the rules' version and the switch, and the merge itself where those four do not tell it apart. Only what became of the candidate is written afterwards. No merge and no revert changes it, and nothing prunes it; undoing a run of unattended commits takes along the records in that run, and their bundle keeps them."
tags: [floors, records, gate, audit, merge-guard]
made_by: agent
agent_type: systems-architect
branch: wip-deterministic-floors
pipeline_tier: full
affected_files:
  - src/knotica/core/operations/record_floor_verdict.py
  - src/knotica/core/floors/recorded.py
  - src/knotica/core/running_build.py
  - src/knotica/core/vault_layout.py
  - src/knotica/core/operation_classes.py
  - src/knotica/core/format_level.py
  - src/knotica/core/operations/unattended_repair_read.py
affected_reqs: [REQ-12, REQ-16, REQ-17, REQ-18]
dissent: "One append-only file for each topic, as the metrics are kept, is one path to guard, reads in one blob and never grows a folder of hundreds of files; the fate of a candidate could be a second line. Refuted if reading a topic's counts ever breaks the overview's time bound, or if two records of one candidate confuse the audit's count."
---

## Context

Today a verdict is kept in three unrelated ways: one slot in the loop's state, overwritten by the next; a free object on a suggestion; a commit's title. The reason a work item was refused is not kept for that item. The falsifier needs every failing verdict of real candidates, a sample of passing ones, and an id for each. The author of a refused candidate needs the causes. A pass may take up the same commit again and must know that it was judged.

## Decision

1. **One file for each verdict**, under the topic's machine folder, `schema_version` 1, additive. It holds what REQ-16 lists, and the build that judged. The verdict is stored in the published shape, its outcomes as they were judged, so a later version of the rules changes no old record.
2. **The id is `<topic>.<12 of the commit>.<8 of a digest>`.** The digest covers the candidate's commit, the wiki digest, the rules' version and the switch. The wiki digest is taken over the default branch's tree without `log.md` and without any path below a dot name: the content the floors read, of every topic. The base, the default branch's commit the candidate was judged against, is a fact in the record and no part of the id: each record moves the tip, and would outdate the last one. What is judged is a merge, so two things that the wiki's content does not tell enter the digest when they matter. With no merged result, the reason there was none is added. And when a verdict is already kept under the plain digest that was given while the candidate and the default branch parted at another commit, the place they part at now is added: a part of the candidate that was merged and taken back leaves the wiki as it was, and yet another merge. The same inputs give the same id, so a pass asks whether the file exists before it judges anything. The replay's id is the first two parts alone.
3. **Written by one operation**, `floors-verdict`, a record of the gate's. The first write comes before any evaluation. The second fills in what became of the candidate. The writer reads under the lock what the default branch's tip holds, as every reader does, and replaces that part only; a field of it that a later build stored stays. A verdict or a fate that a killed writer left uncommitted is no record: the next call commits its own. A kept record whose file is gone from the work tree, or changed there in anything but its fate, is refused by name. A verdict already kept stands and makes no commit; one with other outcomes under the same id is refused.
4. **What became of it is a sum type:** waiting; merged; refused with a reading and its baseline; refused without either. The reason is one of six: `worse`, `floors_failed`, `evaluation_failed`, `suggestion_not_approved`, `merge_guarded`, `merge_conflicted`. `worse` always has both numbers, `evaluation_failed` never, and the other four may come before or after the comparison. A reading beside a reason that has none cannot be written.
5. **Guarded:** the merge guard refuses any change to a verdict, and the repair's revert neither restores nor removes one. The repair's undo is the exception: it moves the branch back over a run of unattended, unpushed commits, and a record committed in that run leaves with it. A person applies it, the bundle written first holds the record, and the candidate, if it still waits, is judged again.
6. **Kept for good.** Nothing prunes a record when its branch goes.
7. **The format level stays 1**, with a stated line for the new shape.
8. **Read at the default branch's tip**, never from the checkout, for every topic in one listing and one batch.
9. **A record that cannot be read is never written over and never passed by.** The answer is `RECORD_UNREADABLE`, with the file, and the way out is the vault's history, or an upgrade when a later build wrote it. Anything else that stands in a record's place, or where their folder belongs, reads the same way. A list still shows the others, and the topic's counts read as unknown.

## Considered Options

### Option 1: one file for each verdict, named by its inputs (chosen)
Pros: the id answers "judged already?" at the cost of a listing; a record stands alone; two passes cannot disagree about one verdict. Cons: a folder that grows; two commits for each candidate.

### Option 2: one append-only file for each topic
Pros: one path, one read. Cons: the fate must be a second line, so every reader joins two lines; finding one commit's verdict means reading them all.

### Option 3: a field of the loop's state, or of the suggestion
Pros: no new record. Cons: one slot; and a work item has no suggestion.

### Option 4: a sequence number as the id
Pros: short. Cons: says nothing about what was judged, and a pass must read every record to learn whether it judged this one.

## Consequences

- Positive: a refusal stays readable after its branch is pruned.
- Negative: any change to the wiki's content, in any topic, changes the id of each waiting candidate, so each is judged and recorded once more. It costs no model call. The topic's files alone would not do: a link to or from another topic can move an outcome.
- Negative: the text of a refused candidate's faulty passages stands in the default branch, secret-scrubbed as every write is.
- Negative: the record's `wiki_digest` is not always the digest of the wiki alone, so no reader outside the gate may compare the two; it asks which verdict stands.
- An older build writes no such record and does not guard it.

## Disconfirmation

- **Falsifier:** two records with one id and different verdicts; a verdict asked for twice from the same inputs; counts for one topic that take more than a second.
- **Steelmanned runner-up:** Option 2, for a vault with thousands of candidates.
- **Reversal trigger:** a topic with more than a few thousand verdicts, which autonomy (step 4.1) could bring.
