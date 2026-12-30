---
id: dec-draft-6448be23
title: "One content gate judges work and source candidates, the floors first, and each kind supplies only how it lands and is kept"
status: proposed
category: architectural
date: 2026-12-26
summary: "core/content_gate.py holds the one order for both kinds of candidate that carry content: decide what is judged, floors, record, evaluation, comparison, landing or refusal, record. work_gate and source_gate keep what differs by kind. Refusals share one closed list of six reasons. With no frozen baseline the floors still run and the candidate waits."
tags: [gate, floors, candidate-kind, refusal]
made_by: agent
agent_type: systems-architect
branch: wip-deterministic-floors
pipeline_tier: full
affected_files:
  - src/knotica/core/content_gate.py
  - src/knotica/core/content_verdict.py
  - src/knotica/core/candidate_gate.py
  - src/knotica/core/source_gate.py
  - src/knotica/core/work_gate.py
  - src/knotica/core/gate_inputs.py
  - src/knotica/core/trial_merge.py
affected_reqs: [REQ-12, REQ-13, REQ-14]
supersedes_in_part: [dec-169]
dissent: "Calling the floors at one point before the evaluation, and leaving both gates as they are, would add a few lines where this moves two working modules; the two refusal paths differ in what they stamp, prune and keep, and one path with a branch for each kind may only hide that. Refuted if the shared order needs a test of the kind anywhere but in choosing the two endings."
---

## Context

The gate evaluates every candidate first and judges it afterwards. `dec-169` gave published work a gate of its own beside the source candidate's, and named its own reversal trigger: "step 3.1 lands floors that need the source path's per-source evidence on work items. Then fold `work_gate` into a kind-parametrized gate." The owner's first answer at the intake of this step decided the fold.

The two paths differ today in how a pass lands (one merge commit; the evaluation's own tip), where a refusal is kept, what is stamped (nothing; the suggestion), what is pruned, and what a failed merge or evaluation does. They agree on the comparison.

**Activation:** yes. A responsibility moves between components on the path that merges into a person's vault.

## Decision

1. **One order, in `core/content_gate.py`:** what the verdict is decided from; the floors, unless a record already holds that verdict; the record; then a refusal by the floors, or a wait for a baseline, or the evaluation, the comparison and the ending; then what became of the candidate.
2. **One object for each kind** (`ContentKind`) supplies what differs: what the record names as judged, whether another pass has ended it, what refuses it before an evaluation, how it lands, the name it is kept under and how it is kept, and what follows a landing. `work_gate` and `source_gate` shrink to these. The comparison stays in `source_gate`, a declared member of the one comparison (`dec-132` is untouched).
3. **One closed list of reasons:** `floors_failed`, `worse`, `merge_guarded`, `merge_conflicted`, `evaluation_failed`, `suggestion_not_approved`.
4. **A refusal by the floors** asks for no evaluation, keeps every commit unchanged, and leaves no cursor, so an unchanged candidate that comes back is judged again.
5. **Every evaluation that ended gives its candidate an ending** (`dec-draft-9f9a9635`), for both kinds. With the switch off the floors add the record and change nothing else.
6. **With no baseline**, a pass judges the next content candidate that has no record under today's rules and switch, and asks for nothing. A record that names an ending does not count while its candidate waits: a killed pass left it, or the candidate was published again. The pass then ends the candidate, or says on its record that it waits. Where the record had no merged result, the merge is tried again before the candidate is passed over.
7. **A stored refusal of a source by the floors** is given again while the candidate's tree and the digest of what decided the verdict are equal (see `dec-draft-465ac657`). A refusal by reading keeps today's four inputs.
8. **The fold is built first in part two, with no floor in it**, under the landed gate tests.
9. **What the floors judge is the trial merge** on the default branch's newest commit (`dec-draft-bd7ec431`). The standing verdict is asked for before the evaluation, after it, and under the lock before the merge. The later calls judge again only when the wiki or the switch changed.
10. **The record takes the ending before the candidate leaves its name**: before a refused one is renamed, and between a merge and the removal of the merged one's name.

The prompt candidate's path, the arena and the observation of the default branch are not touched.

## Considered Options

### Option 1: one order, one object for each kind (chosen)
Pros: the floors, the record and the refusal exist once; a third content kind supplies one object. Cons: working code moves.

### Option 2: call the floors from the dispatcher and leave both gates
Pros: the smallest change. Cons: the refusal by floors, the wait without a baseline and the record of the fate would each be written twice, once for each gate, and the reasons would stay two lists.

### Option 3: one gate with branches on the kind
Pros: one file. Cons: every step of the order would test the kind.

## Consequences

- Positive: a verdict is recorded before any billed step for both kinds, in one place.
- Positive: `source_gate` (639 lines) and `work_gate` shrink.
- Negative: two commits more for each candidate, one before the evaluation and one after the ending.
- A pass killed between a merge and the record of it leaves the candidate at its name, and the next pass ends it as merged.

## Disconfirmation

- **Falsifier:** with the switch off, any candidate whose loop-state, merge or suggestion commits differ from the base's (the commit-for-commit scenario measures it); a refusal by floors that asks for an evaluation; a refused candidate that loses a commit.
- **Steelmanned runner-up:** Option 2. The floors are one call and the switch one condition. If the fold cost more than the floors, the step would have spent its risk on tidiness. It loses because three behaviours, not one, would be written twice, and because `dec-169` and the owner both asked for the fold.
- **Reversal trigger:** a kind whose order differs, not only its endings. It should then leave the content gate rather than add a branch.

## Prior Decision

This narrows `dec-169` and does not replace it. Its branch names, its merge as one commit, its rule that refused work is never pruned and never raced, and its comparison member all stand. What changes is the clause that `core/work_gate.py` judges published work: the order moves to the content gate, and `work_gate` keeps the endings. The trigger `dec-169` named has fired.
