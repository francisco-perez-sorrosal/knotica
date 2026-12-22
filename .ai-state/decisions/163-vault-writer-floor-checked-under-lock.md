---
id: dec-163
draft_id: dec-draft-1f780523
title: "A vault's writer floor, admitted under the lock at both entries every write takes, and raised by a newer build's first transaction"
status: accepted
category: architectural
date: 2026-12-16
summary: "Each build declares an integer format level (core/format_level.py), held to the digests of every machine record's shape by a fitness test. Each vault records writer_floor in .knotica/format.json. VaultTransaction.__enter__ and vault_mutation_span's outermost entry, the only two ways a write takes the lock, refuse a build below the floor (WRITER_FLOOR) before any byte; the canonical transaction raises the floor inside the act's own commit; no act lowers it; the merge guard refuses any change to it."
tags: [writer-floor, format-level, transaction, lock, merge-guard, unattended-writers]
made_by: agent
agent_type: systems-architect
branch: docs-memory-core-roadmap
pipeline_tier: full
affected_files:
  - src/knotica/core/transaction.py
  - src/knotica/core/compile_promote.py
  - src/knotica/core/loop_promote.py
  - src/knotica/core/vault_layout.py
  - src/knotica/core/vault_scaffold.py
  - src/knotica/evals/harness/artifacts.py
  - src/knotica/core/compile_run.py
affected_reqs: [REQ-08, REQ-09, REQ-10]
dissent: "Ratchet-on-first-write locks every older build out of a vault the moment a newer build opens any transaction there, a second machine not yet upgraded included; a floor raised only by a person's act (the set-aside option of U6) would never surprise anyone; refuted if, after landing, a build at or above a vault's floor is refused (a false lockout), or a commit by a build below the floor is found on any fixture vault (AC-08's negative)."
---

## Context

The incident's second cause: an older build rewrote a loop state a newer build had written and
dropped the fields it did not know. The package version is one string across every commit of an
editable install, so it cannot order builds; a record `schema_version` bump makes old readers rebuild
the record from nothing (the incident's mechanism). Commits reach a vault through transactions and
through merges, the latter under `vault_mutation_span` (dec-046) or, in `compile_promote` and
`loop_promote`, under a bare `vault_lock`.

## Decision

- **Build side.** `core/format_level.py`: `FORMAT_LEVEL = 1`, `RECORD_SHAPES` (each machine record's
  shape digest at this level) and `KEPT` (a shape change carried at the current level, with a one-line
  reason). `tests/test_format_level.py` fails until a shape change raises the level or is kept with a
  reason.
- **Vault side.** `.knotica/format.json` at the root, `{"schema_version": 1, "writer_floor": n}`,
  committed, merge-guarded. `core/writer_floor.py` reads it as `NoFloor | Floor(n) | Unreadable` and
  decides in one pure table: below the floor or unreadable refuses; above or absent admits and raises.
- **Where.** Every write takes the lock through one of two entries, and both admit right after the
  lock and before heal: `VaultTransaction.__enter__` (every commit) and `vault_mutation_span`'s
  outermost entry (every merge, and the repair's branch move, which refuses without an active span).
  `compile_promote` and `loop_promote` move from a bare lock onto the span; a boundary test holds
  `vault_lock(` to `core/lock.py` and `core/transaction.py`. A refusal releases the lock.
- **Raise.** In the same commit as the act's own files, only for a transaction on the canonical vault
  with no `work_dir` and not in a clone (`clone=True` at the two clone sites); never by a merge; the
  scaffold writes it at a new vault's first commit.

## Considered Options

- **Check in `VaultTransaction.__enter__` only.** Lets a below-floor build merge.
- **Check inside the git primitives** (`commit_paths`, `merge_branch`). Exact, but `core/vcs.py` is at
  799 of 800 lines.
- **Root `SCHEMA.md` `schema_version`.** Conflates the constitution's version with the writer's format.
- **Trailers only.** Detection without prevention.
- **Raised by a person's act or by `migrate`.** Protection depends on remembering after every bump.
- **Two lock entries, ratchet on first write (chosen).**

## Consequences

- A vault is protected from a newer build's first write on; reads by a lower build still answer.
- The floor only rises; a person who must run an older build edits `format.json` by hand (an
  unattributed commit, named by detection until pushed).
- The first transaction on a fixture vault with no `format.json` now carries one more path; test
  fixtures that pin a commit's paths are updated as additions.
- `DESIGN.md` § 7 moves: "Machine-record schemas are frozen with a per-record `schema_version`; new
  fields are additive" gains the floor and its level; the merge guard's list gains `format.json`.
- Builds older than this step read no floor (stated limit).

## Disconfirmation

- **Falsifier.** A commit or a ref move by a build below a vault's floor on any fixture vault; or a
  build at or above the floor refused.
- **Steelmanned runner-up.** A person-raised floor makes every lockout a person's deliberate choice
  and costs one act per vault per level, a level changing rarely; it never surprises a second machine.
- **Reversal trigger.** A false lockout reported in use, or the level rising more than twice a quarter
  (the person's act would then be cheap enough and safer).
