---
id: dec-169
draft_id: dec-draft-4bbfa52d
title: "Work items get their own branch namespace, and the gate judges published work as a third candidate kind"
status: accepted
date: 2026-12-18
made_by: agent
agent_type: systems-architect
branch: wip-session-protocol
pipeline_tier: full
category: architectural
summary: "A claim is work/claim/<topic>/<item> with a worktree copy; end publishes it as loop/c/<topic>/work-<item>.<sha12>; the gate classifies a work- leaf as kind work and judges it in core/work_gate.py under Member.SOURCE_CANDIDATE_GATE, merging the evaluated tip with --no-ff through candidate_gate.merge_or_refuse on a pass, and keeping it under work/refused/ (refused or guard-refused) or work/failed/ (evaluation failed) otherwise, removing its cursor at every verdict, never pruning, never the arena. FORMAT_LEVEL stays 1."
tags: [session-protocol, branches, gate, candidate-kind]
affected_files:
  - src/knotica/core/branch_namespaces.py
  - src/knotica/core/candidate_gate.py
  - src/knotica/core/source_gate.py
  - src/knotica/core/work_gate.py
affected_reqs: [REQ-09, REQ-13, REQ-14, REQ-16, REQ-18, REQ-19]
dissent: "Claims under loop/wip/ would reuse the ingest session's namespace and its housekeeping, and judging published work as a source candidate (a source- leaf) would add no gate code at all; the cost is that the unwired 24-hour sweep deletes any loop/wip/ tip if it is ever wired, and the source path stamps a suggestion and prunes older quarantine branches, both wrong for a work item. Refuted if a work item judged through work_gate ever loses a commit, is pruned, reaches the arena, or is judged twice at one tip (the acceptance scenarios of REQ-18 and REQ-19 measure each)."
---

## Context

Step 2.2's claim is a branch (REQ-13), `end` publishes it to the gate (REQ-16), and the gate must judge it as one change, merge it as one first-parent commit, and keep it unchanged when refused (REQ-18). At the base, every `loop/c/` tip whose leaf does not start with `source-` is a prompt candidate: refused, it goes to the arena and is deleted if the arena does not heal it. Refused source candidates move to `loop/x/`, and `handle_source_refuse` prunes older quarantine branches. `loop/wip/` tips fall inside `prune_stale_worktrees`, which force-deletes any tip older than 24 hours and has no caller today. The owner brought the third candidate kind forward from step 3.1 (SQ-01, 2026-12-17), without its floors.

## Decision

- **Claim.** `work/<topic>/<item>`, outside `loop/`, so no loop scan, quarantine listing or WIP sweep ever reads it. Its copy of the vault is a git worktree at `.knotica/worktrees/<topic>/work/<item>`, the folder ingest sessions already use.
- **Published.** `loop/c/<topic>/work-<item>.<sha12>`, where `<sha12>` is the tip at publication, so two publications of one item never share a name and the gate's per-branch cursor never mixes them.
- **Refused.** `loop/x/<topic>/work-<item>.<sha12>`: the same leaf, renamed, never pruned.
- **Classification.** `classify_candidate` returns `work` for a `work-` leaf. `process_candidate` dispatches it to `work_gate.gate_work_candidate` after the same evaluation every candidate gets on a clone.
- **Pass.** The pass rule is the source candidate's comparison, made public as `source_gate.holds_the_baseline`. A pass merges with `--no-ff`, so the default branch's first-parent line gains one commit, then deletes the `loop/c/` name. It stamps no suggestion and grows no training set.
- **Refusal.** A refusal, or a merge the merge guard refuses, renames the branch to the refused name with its commits unchanged.
- **Not judged twice.** The cursor `state.cursors[branch] = sha` already skips an unchanged tip. No knotica write can add a commit to a published name, because the resolver finds writable branches only through their copies, and publication removes the copy.

## Considered Options

### Option 1: this decision (own namespace, own gate module)
Pros: every requirement holds by construction, and nothing existing changes except one dispatch line and one function made public. Cons: a new module and a third prefix family to explain.

### Option 2: claims under `loop/wip/`, published as `source-` leaves
Pros: no new gate code. Cons: suggestion stamping on a work item that has no suggestion, the quarantine prune deleting refused work, the sweep deleting open claims.

### Option 3: published as prompt candidates
Pros: no change at all. Cons: refused work reaches the arena and is deleted, which REQ-18 forbids.

## Consequences

Positive: refused work is kept forever, and begin reads `loop/x/<topic>/work-*` directly. Negative: refused work accumulates and nothing prunes it; a later step needs a person's prune. The leaf carries a sha, so the item name has to be parsed back out of it, which a pure function in `branch_namespaces.py` does.

## Disconfirmation

- **Falsifier:** a scenario in which published work loses a commit, is deleted, starts an arena race, or is evaluated twice at one tip; or `make verify`'s writer-floor census finding a ref move outside the mutation span.
- **Steelmanned runner-up:** Option 2 reuses tested code paths, and the sweep is unwired today. Its two defects (the stamping and the prune) could be guarded with a leaf test in `source_gate`.
- **Reversal trigger:** step 3.1 lands floors that need the source path's per-source evidence on work items. Then fold `work_gate` into a kind-parametrized gate.

## Amendments after the spike (2026-12-18)

The gate spike (`.ai-work/session-protocol-gate/SPIKE_OUTCOME.md`) showed that `_prune_quarantine_branches` (`source_gate.py:596`) deletes all but the newest five tips under `loop/x/<topic>/`, whatever their leaf. It also showed that a guard-refused merge raises `GIT_ERROR` and leaves the branch to be judged on every pass, that `_merge_or_leave_clean` has no `no_ff`, and that an evaluation failure strands a branch with its cursor set. The Decision above is amended:

- **Names.** A claim is `work/claim/<topic>/<item>`. Refused work is `work/refused/<topic>/<item>.<sha12>`, and work whose evaluation failed is `work/failed/<topic>/<item>.<sha12>`. These roots lie outside every prune and loop scan, in this build and in older ones. Published work stays `loop/c/<topic>/work-<item>.<sha12>`.
- **The merge.** It goes through a new `candidate_gate.merge_or_refuse(runner, ref, *, no_ff)`, which returns `Merged | GuardRefused` without raising, and is made with `no_ff=True` on the evaluated tip, with no `loop/r/` ref.
- **Final verdicts.** Every final verdict (merged, refused, guard-refused, evaluation failed) writes one verdict record and removes the `loop/c/` name's cursor, so a republished unchanged tip is judged again. A guard refusal and an evaluation failure each answer a result, never an error.
- **The comparison.** Under `Member.SOURCE_CANDIDATE_GATE`, with no new member, comparing always, as the source kind does.

**The format level (decided).** `FORMAT_LEVEL` stays 1. A build without this step treats published work as a prompt candidate and deletes it on a refusal. But builds before step 2.4 ignore the writer floor, so raising the level protects nothing, and every build from 2.4 on is on this stage branch, which merges whole. The mitigation is operational: no work is published on a vault an older build's loop follows until stage 2 merges and the installed daemon is reloaded.

**Falsifier added:** a source refusal on the same topic deleting any `work/refused/` or `work/failed/` branch, or a work candidate answering `GIT_ERROR`, or one judged twice at one tip without a republication.

## Amendments from the build (2026-12-18)

Two forced reviews of the gate's work kind, read against the code as built, added three things the
amendments above did not have.

- **A fourth reason, `merge_conflicted`.** Work that is not worse but whose merge conflicts on
  content with the default branch is aborted and kept under `work/refused/`, with one verdict
  record. Left at `loop/c/` it was picked first on every pass, evaluated again each time, and
  held every candidate behind it. The reasons are now `worse`, `merge_guarded`,
  `merge_conflicted` and `evaluation_failed`; a session reads the first three as `refused`.
- **A runner judges only its own topic's published work, and only on a vault whose checkout is on
  the default branch.** The candidate scan lists every tip under `loop/c/`, and the evaluation a
  pass asks for is the runner's own topic's. Unfiltered, work of topic B was judged by topic A's
  reading, and work that B's switch then refused, or that could not be recorded on a vault left on
  a person's branch, stayed published and was evaluated again on every pass. The scan now passes
  over such work before any record or evaluation (`work_gate.work_turn`), and the gate's own
  guards stay as the second line. Published work of a topic whose loop does not run waits, and
  `begin` lists it as awaiting the gate.
- **A pass pushes the default branch** when the loop runs with a push remote, as the other kinds'
  keep does.

Not changed, and recorded as debt at the step's closing because they are landed behaviour of the
other kinds: the scan is vault-wide for source and prompt candidates too, and off the default
branch the loop writes its `evaluating` record on the checked-out branch.

**Falsifier added:** a pass of one topic's runner asking an evaluation for, or writing a record
about, another topic's published work; or any evaluation asked for published work while the
vault's checkout is off its default branch.
