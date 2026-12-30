---
id: dec-196
draft_id: dec-draft-9f9a9635
title: "An evaluation that ended gives its candidate an ending: merged, or refused with one of six reasons, in the same pass"
status: accepted
category: behavioral
date: 2026-12-29
summary: "A work or a source candidate whose evaluation ended is merged or refused in that pass. A source that conflicts, shares no history, meets the merge guard, fails its evaluation or lost its approval is kept whole under loop/x/ with the reason on its suggestion, where it used to raise and stay pending. A collision of only the evaluation's own files merges the source's own tip. The list of reasons is closed and stored."
tags: [gate, source-candidate, refusal, merge, loop]
made_by: user
branch: wip-deterministic-floors
pipeline_tier: full
affected_files:
  - src/knotica/core/source_gate.py
  - src/knotica/core/candidate_gate.py
  - src/knotica/core/work_gate.py
  - src/knotica/core/gate_inputs.py
  - src/knotica/core/source_quarantine.py
affected_reqs: [REQ-20]
dissent: "A source that conflicts may stop conflicting when a person edits the page, and one left at its candidate name would then land by itself. Refusing it moves that work to a person, who must reopen it."
---

# An evaluation that ended gives its candidate an ending

## Context

Published work that cannot be merged was already refused and kept. A source was not: a conflict or the
merge guard raised an error, and the source stayed at its candidate name with no cursor. Each later pass
took it up first again, so it was evaluated again and it blocked every candidate behind it. The result
branch the first try had left made git refuse the next fetch, and that error ended the daemon.

Two sources open at once met this without any fault of theirs. Evaluations that start from one history
take the same generation number, so the metrics file and the manifests they write always collide.

The owner approved the rule and its stored words on 2026-12-29.

## Decision

- **When the evaluation of a work or a source candidate has ended, the same pass merges the candidate or
  refuses it with a reason.** The reasons are one closed list for both kinds: `floors_failed`, `worse`,
  `merge_guarded`, `merge_conflicted`, `evaluation_failed`, `suggestion_not_approved`. A source's reason is
  stored on its suggestion as `refusal_reason`. Vaults hold these words, so none is renamed later.
- **A refused source is kept whole** under `loop/x/`, counts among its topic's five newest, and can be
  reopened while its suggestion is approved. One refused with `evaluation_failed` does not count and is
  never pruned: the failure says nothing about the source, and a run of failures must not delete sources
  nobody has judged (the owner's decision of 2026-12-30). Such branches have no limit. Its cursor is removed, so the same commit can be judged again.
- **A history that shares no commit with the default branch is a conflict**, for both kinds.
- **Files only the evaluation wrote are no conflict.** When they collide, the source's own tip is merged
  without the evaluation's commit. The reading stays in the loop's state and on the suggestion.
- **A candidate waits only when the vault cannot be written now**, or when git failed for a cause knotica
  does not know. Such a failure says nothing against the candidate.
- **Only a refusal by reading can be answered again from the store.** The stamped inputs do not hold the
  state of the default branch, so every other refusal is judged afresh on a new submission.
- A prompt candidate ends as before: its conflict still raises.

## Considered Options

### End it in the same pass, with a reason (chosen by the owner)

- Pro: at most one evaluation is paid for, the queue moves on, and the author learns the cause.
- Con: a submission that conflicts now answers a refusal where it answered an error.

### Leave it pending and mark its commit as seen

- Pro: the smallest change, and nothing is billed twice.
- Con: the source is then skipped for good, at a name nothing reopens and no surface explains.

### For the colliding files: refuse them as a conflict, or never merge the evaluation's commit

- The first would refuse the second of any two sources open at once. The second would change what every
  merged source leaves in the vault today.

## Consequences

- A source landed by its own tip adds no line to the metrics file and no manifest.
- A reopened source starts from its old fork point, so what conflicted conflicts again until the wiki's
  newer state is brought into it.
- A dashboard built before this meets refusals without a reading once a failed evaluation is refused too,
  so it is upgraded with the server.
- The draft on one content gate (`dec-191`) said that a source whose merge or evaluation fails
  stays at its candidate name. That sentence no longer holds.

## Disconfirmation

- **Falsifier:** a refused source that lost a commit, or one evaluated twice with nothing changed.
- **Steelmanned runner-up:** marking the commit as seen. It bills nothing twice and touches one line. It
  loses because the work then waits where no person is told of it.
- **Reversal trigger:** people reopen refused sources and resubmit them unchanged as a habit. The gate
  should then retry a conflict by itself when the page that caused it changes.
