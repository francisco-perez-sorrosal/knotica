---
id: dec-170
draft_id: dec-draft-9e4db7b3
title: "A loop tick acts only while the vault's checkout is on its default branch, and a runner judges only candidates of its own topic"
status: accepted
category: behavioral
date: 2026-12-19
summary: "Two rules for every entry of the loop (the daemon, the watcher, run_once, run_eval). A tick observes nothing, judges nothing, bills nothing and writes nothing while the vault's checkout is off its default branch or detached, and its answer says why; the unbilled preview names it as a hold. A runner passes over every candidate under loop/c/<name>/ whose name is another topic of the vault, for every kind, unrecorded and unevaluated; a candidate whose name carries no topic is judged as before. Closes td-132 and td-133, which step 2.2 had closed for published session work only."
tags: [loop, gate, candidates, default-branch, billing, topics]
made_by: agent
agent_type: coordinator
branch: docs-memory-core-roadmap
pipeline_tier: standard
affected_files:
  - src/knotica/core/candidate_gate.py
  - src/knotica/core/loop_observe.py
  - src/knotica/core/work_gate.py
  - src/knotica/mcp_server/tools_vault.py
  - docs/self-improvement.md
affected_reqs: []
dissent: "Refusing with an error instead of declining the tick would make an operator who runs run_once on a vault left on a branch see the cause at once, where a declined tick must be read; and a stricter scan would leave an untopiced candidate unjudged in a vault of several topics instead of letting whichever runner sees it judge it by its own reading. Refuted for the first if the declined tick's reason is shown wherever a tick's result is shown; for the second only while hand-made untopiced candidates stay rare."
---

## Context

Step 2.2's two forced reviews of the gate found two behaviours of the landed loop and fixed them for
published session work only (`td-132`, `td-133`). The owner decided on 2026-12-18 that the landed
kinds get a step of their own before the daemon is reloaded, and chose both rules on 2026-12-19.

- **Off the default branch.** `observe_default` reads the checked-out branch's head as the default
  branch's, evaluates it, and merges its metrics commit onto that branch. `process_candidate` writes
  its `evaluating` record on the checked-out branch and asks a billed evaluation before any gate
  looks at the checkout; the source gate then fails with `GIT_ERROR`, leaving the candidate to be
  evaluated again at every pass, and the prompt path's `keep` moves the person's checkout to the
  default branch.
- **Another topic's candidate.** `next_candidate` lists every tip under `loop/c/` whatever topic
  its name carries, and the evaluation a pass asks for is the runner's own topic's. In a vault where
  two topics' loops run, topic A's runner judges topic B's source or prompt candidate by A's reading.

## Decision

1. **A tick acts only on the default checkout.** At each of a tick's two entries (the observation
   and the candidate gate) the runner first compares the vault's checked-out branch with its default
   branch. When they differ, or the head is detached, the tick declines: it reads nothing further,
   asks no evaluation, writes no commit and moves no ref and no checkout, and its answer says which
   branch is checked out and that checking out the default branch resumes it. This holds for the
   daemon, the watcher, `loop action=run_once` and `loop action=run_eval`, forced or not. The
   unbilled preview of `run_once` and `run_eval` lists it among its holds.
2. **A runner judges only its own topic's candidates.** In the scan, a candidate under
   `loop/c/<name>/...` is passed over, with no record and no evaluation, when `<name>` is the topic
   of a source candidate or of published work other than the runner's, or when it names another
   topic of the vault for any other candidate. A candidate of any other form whose name carries no
   topic of the vault is listed as before. A source candidate or published work carries its topic
   by its name's form, so one named for a topic the vault does not have is passed over by every
   runner and stays where it is; before this decision it was evaluated, and failed, at every pass.
   Published session work keeps the rule step 2.2 gave it, now as one case of this one.

## Considered Options

- **Decline the whole tick at both entries (chosen).** One rule for every entry and every kind.
- **Stop only the candidate gate.** Leaves the observation evaluating the wrong head and merging its
  metrics onto a person's branch.
- **Refuse with an error.** Same scope; `run_once` and `run_eval` would answer `GIT_ERROR`. A tick
  that cannot act is not a failure of the tick, and the daemon would log an error at every cycle.
- **Leave untopiced candidates unjudged in a vault of several topics.** Safer verdicts, but it can
  strand hand-made candidates that are judged today.

## Consequences

Positive: no evaluation is billed for a verdict that cannot be recorded or that belongs to another
topic; a person's branch never receives the loop's records; `keep` no longer moves a checkout.
Negative: a vault left on a branch gets no observation and no verdict until someone checks out the
default branch; the daemon, the watcher and a single tick each print the reason, and nothing shows
it in the control center. An untopiced candidate in a vault of several topics is still judged by
whichever runner sees it first. Two limits are inherited from the resolver of the default branch
and are not changed here: when it cannot be resolved the tick fails with git's own error, and when
a repository has no `main`, no `master` and no remote head it takes the checked-out branch as the
default, so the guard passes there.

## Disconfirmation

- **Falsifier:** a tick that, with the vault's checkout off its default branch, asks an evaluation,
  writes a commit or moves a ref or the checkout; or a runner that records or evaluates a candidate
  named for another topic of the vault.
- **Steelmanned runner-up:** the error. An operator sees a refusal sooner than a declined tick.
- **Reversal trigger:** vaults are found left on a branch for days with nobody noticing the loop had
  stopped. Then the state belongs among the attention view's signals.
