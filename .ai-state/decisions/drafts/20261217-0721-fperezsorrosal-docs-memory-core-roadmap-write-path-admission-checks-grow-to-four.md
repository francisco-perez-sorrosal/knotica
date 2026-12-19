---
id: dec-draft-6bf5c77d
title: "The checks inside core's write path grow from two to four: the writer floor and the unattended-commit switch join the instrument backstop and the loop-state writer"
status: proposed
category: architectural
date: 2026-12-16
summary: "Write admission (the writer floor, and for an unattended principal the topic's switch) runs inside core at the two lock entries every write takes, after the lock and before any byte, beside the existing instrument backstop and the loop-state writer's guard. The edge decision stays the one access decision; the new checks are about the vault and the topic, which the pure edge decision cannot read."
tags: [invariants, transaction, write-path, access, unattended-writers]
made_by: agent
agent_type: systems-architect
branch: docs-memory-core-roadmap
pipeline_tier: full
affected_files:
  - src/knotica/core/transaction.py
  - src/knotica/core/lock.py
affected_reqs: [REQ-05, REQ-08]
dissent: "Every check added inside core's write path is one more place a write can be refused that the edge-once design promised to avoid; a tick gate plus the edge decision (the set-aside option of D13) keeps the write path at two checks; refuted if a write entry is found that reaches git without passing the floor (any vault_lock caller outside lock.py and transaction.py, or a below-floor commit in any fixture), or if the admission's reads raise the median time of the suite's write tests by more than 10%."
---

## Context

`DESIGN.md` § 7 and `core/CLAUDE.md` state that access is decided once at each entry point's edge and
that two checks sit inside `core`, and no more: the transaction's instrument backstop and the
loop-state writer's guard. This step needs two facts the pure edge decision cannot read (it reads no
file): the vault's writer floor (dec dec-draft-1f780523) and, for an unattended pass, whether its topic is
switched on (dec dec-draft-1392c2c9). A pass already running when a person switches its topic off passes
no edge again before its commits.

## Decision

The invariant becomes: four checks sit inside `core`'s write path, and no more. (1) The transaction
refuses an instrument operation to a non-person (unchanged; `autonomy` and `unattended-revert` join
the set). (2) The loop-state writer's guard (unchanged). (3) The writer floor, at the transaction's
entry and the span's outermost entry. (4) The switch, for an unattended principal, at the same two
places (the span only when it is told who acts). Checks (3) and (4) read the canonical vault under the
lock and refuse before any byte, releasing the lock. The branch move rides on the span's admission and
refuses a non-person itself.

## Considered Options

- **The tick gate and the edge only.** A pass in flight commits after a switch-off; a below-floor
  build is refused only where an edge was written to ask.
- **One check at lock acquisition in `core/lock.py`.** The lock would learn records and topics; it is
  also taken by acts that are not writes (restoring uncommitted changes).
- **Admission at the two lock entries (chosen).**

## Consequences

- `DESIGN.md` § 7 ("Two rules behind the edges") and `core/CLAUDE.md` ("two checks sit inside `core/`,
  and no more") are amended to four.
- `compile_promote` and `loop_promote` take the span, not a bare lock, so every merge is admitted; a
  boundary test holds `vault_lock(` to `core/lock.py` and `core/transaction.py`.
- A git primitive called with no lock at all bypasses the admission, as it bypasses the lock today.

## Disconfirmation

- **Falsifier.** A path that commits or moves a ref on a vault without passing either entry, found in
  review or by the boundary test; or a below-floor or switched-off unattended commit in any fixture.
- **Steelmanned runner-up.** Keeping the write path at two checks keeps it auditable at a glance, and
  a stopped tick plus the floor at the transaction alone covers every write the shipped code makes
  today except the two promotes and the pass in flight.
- **Reversal trigger.** A third kind of admission is proposed (budgets, step 3.3, or levels, step
  4.1): the admission should then become one declared table of checks rather than a fifth inline call.
