---
id: dec-162
draft_id: dec-draft-50f3c76e
title: "The unattended repair: a plan from a closed scenario table, confirmed by its plan_id, undone by a verified bundle and a branch move or reverted forward, the instrument restored by its own acts"
status: accepted
category: architectural
date: 2026-12-16
summary: "core/repair_plan.py turns facts read once into a Plan through SCENARIO_RULES (ordered, first match, closed) and ACTIONS_BY_SCENARIO, both checked total at import; core/operations/unattended_repair.py previews for any principal and applies for a person under one vault_mutation_span after recomputing plan_id; new git primitives (bundle, verify, branch move) live in core/vcs_refs.py, a mixin of VaultVcs. An undo makes no commit: the branch moves to the tip run's base after a bundle of the run verifies inside the vault's git directory."
tags: [repair, git, bundle, scenario-table, unattended-writers]
made_by: agent
agent_type: systems-architect
branch: docs-memory-core-roadmap
pipeline_tier: full
affected_files:
  - src/knotica/core/vcs.py
  - src/knotica/core/operations/adopt_band.py
  - src/knotica/core/loop_state.py
  - src/knotica/mcp_server/tools_dispatch_vault_health.py
  - src/knotica/cli/doctor.py
affected_reqs: [REQ-17, REQ-18, REQ-19, REQ-20, REQ-21, REQ-22, REQ-23]
dissent: "A keep-ref under refs/knotica/ (the set-aside option of U10) is simpler than a bundle and as recoverable, with no file format, no verify step and no folder inside .git; refuted if AC-16's work tree after the undo differs from the upstream's byte for byte, if the bundle fails to restore the old head by fetch, or if the scenario table's property test finds facts with no first match."
---

## Context

The owner decided a repair prepared per scenario and applied by one person's confirm: unattended
commits only at the tip and unpushed are undone with a bundle kept, otherwise reverted forward, and a
lost band or baseline restored as the person's act, the rules choosing the action being data.
`core/vcs.py` has no bundle, reset or ref move and stands at 799 of 800 lines; `vcs_history.py` shows
the mixin seam.

## Decision

- **Plan (pure).** `SCENARIO_RULES`: `blocked_dirty`, `blocked_runner`, `undo` (every flagged commit in
  the tip run), `revert` (flagged commits otherwise), `restore` (a loop-state part of
  `instrument_changed` only), `nothing`; first match, `nothing` last and always true. The tip run walks
  first parents while commits are unpushed and unattended and, for a merge, everything it brings in is
  too, so an undo never removes an attended commit. `plan_id` digests head, upstream, scenario and
  actions; it is never stored.
- **Apply.** A person only, at the edge and again where each commit and the move are made; one span
  holds the lock from the recomputation to the last action; actions in order, each its own act
  (`autonomy`, `unattended-revert`, `band-adopt`, `baseline-policy`; the bundle and the move make
  none); stop at the first failure and say what was done.
- **Git.** `core/vcs_refs.py`: `create_bundle` into `<git-dir>/knotica/bundles/`, `verify_bundle`,
  `move_branch` (person only, an active span required, head compared first, `reset --keep`). One line
  of `core/vcs.py` changes.

## Considered Options

- **An audit commit after the move.** The tree would not equal the state before; a second mutation.
- **Bundle under the temporary or home directory.** Rule D2.
- **Bundle in the work tree.** Committed or a new ignore rule; a raw write under the vault.
- **A keep-ref.** Simpler; set aside because the owner chose a bundle; it can be added beside it.
- **A two-phase nonce.** A file under `.knotica/locks/` binding a confirm to a time, not to the plan.

## Consequences

- `DESIGN.md` § 7 moves: "one git commit per mutating operation; a no-op makes zero" gains a second
  sanctioned exception, the undo's branch move, which makes no commit and is recorded by a bundle
  verified before it moves. An apply is a sequence of operations, each with its own one commit.
- A hand commit with no trailer block is listed among an undo's commits; the preview is where a person
  keeps it (by pushing first).
- Golden set and canary changes are never acted on; they are listed with the person's remedy.

## Disconfirmation

- **Falsifier.** After an undo on AC-16's fixture, the tracked files differ from the upstream's, or
  fetching the bundle does not restore the old head; or the property test finds facts with no or two
  first matches; or an attended commit is ever removed.
- **Steelmanned runner-up.** A keep-ref is one `update-ref`, lives where git already keeps history,
  needs no verification step and is listed by every git tool; a bundle is a file a person must find.
- **Reversal trigger.** A bundle that fails to verify or to restore in use, or a request to keep
  undone runs visible in the dashboard (which a ref serves better than a file).
