---
id: dec-draft-465ac657
title: "A verdict is one record for each thing judged, named by what decided it, and kept for good"
status: proposed
category: behavioral
date: 2026-12-26
summary: "Each verdict on a content candidate is one JSON file under <topic>/.knotica/verdicts/, committed on the default branch by the gate before the evaluation. Its id is the topic, the commit and a digest of what decided it: the candidate, its base, the topic's trials, the rules' version and the switch. Only what became of the candidate is written afterwards. No merge and no repair touches it, and nothing prunes it."
tags: [floors, records, gate, audit, merge-guard]
made_by: agent
agent_type: systems-architect
branch: wip-deterministic-floors
pipeline_tier: full
affected_files:
  - src/knotica/core/records/floor_verdict.py
  - src/knotica/core/operations/record_floor_verdict.py
  - src/knotica/core/floors/recorded.py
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

1. **One file for each verdict**, under the topic's machine folder, `schema_version` 1, additive. It holds what REQ-16 lists.
2. **The id is `<topic>.<12 of the commit>.<8 of a digest>`.** The digest covers the candidate's commit, its base, the object id of the topic's folder of trials at the default branch's tip, the rules' version and the switch. The same inputs give the same id, so a pass asks whether the file exists before it judges anything. The replay's id is the first two parts alone.
3. **Written by one operation**, `floors-verdict`, a record of the gate's. The first write comes before any evaluation. The second fills in what became of the candidate. The writer reads the stored file under the lock and replaces that part only.
4. **What became of it is a sum type:** waiting; merged; refused with a reading; refused without one. A reading beside a reason that has none cannot be written.
5. **Guarded:** the merge guard refuses any change to a verdict, and the repair never restores one.
6. **Kept for good.** Nothing prunes a record when its branch goes.
7. **The format level stays 1**, with a stated line for the new shape.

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
- Negative: any new trial of a topic changes the id of its waiting candidates, so each is judged and recorded once more. It costs no model call. The alternative would have to judge first to learn which trials matter.
- Negative: the text of a refused candidate's faulty passages stands in the default branch, secret-scrubbed as every write is.
- An older build writes no such record and does not guard it.

## Disconfirmation

- **Falsifier:** two records with one id and different verdicts; a verdict asked for twice from the same inputs; counts for one topic that take more than a second.
- **Steelmanned runner-up:** Option 2, for a vault with thousands of candidates.
- **Reversal trigger:** a topic with more than a few thousand verdicts, which autonomy (step 4.1) could bring.
