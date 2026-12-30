---
id: dec-190
draft_id: dec-draft-4066cbd2
title: "The floors are pure functions over two git trees, and lint reads a commit through a read-only store"
status: accepted
category: architectural
date: 2026-12-26
summary: "A new package core/floors judges a change from two snapshots of the vault (git's path list with object ids, and the bytes of its Markdown files), filled by git reads with no checkout, clone or lock. Lint runs unchanged on a commit through store/tree.py, a second, read-only implementation of the store protocol. The gate and the replay call the same judge."
tags: [floors, gate, lint, git, store]
made_by: agent
agent_type: systems-architect
branch: wip-deterministic-floors
pipeline_tier: full
affected_files:
  - src/knotica/core/floors/
  - src/knotica/store/tree.py
  - src/knotica/core/vcs_trees.py
  - src/knotica/core/vcs.py
affected_reqs: [REQ-01, REQ-05, REQ-08, REQ-11]
dissent: "Two temporary checkouts would run lint, search and every other reader on real files with no second store to keep true to the contract, and the evaluation already pays for a clone of each candidate. Refuted if a floor's outcome on a commit ever differs from what the same check says of that commit checked out in a folder."
---

## Context

Four checks must judge a candidate against the point it forked from, and each commit of a vault's history against its parent. No reader of the vault compares two states today. Lint, the largest of the four, reads through the store protocol, whose one implementation is a folder. The gates evaluate on a clone, which costs a copy of the vault for each candidate; a replay reads hundreds of commits.

The existing batched read of blobs cannot serve: it decodes with line ends folded, so a changed body can look unchanged, and one file that is not text fails its whole batch.

**Activation:** yes. The choice adds a second implementation of the store protocol and a package other steps will build on (3.4, 3.7, 5.3).

## Decision

1. **A snapshot is the input.** Git lists every entry of a commit's tree with its mode and object id; the bytes of the Markdown files are read by object id in one batch. Paths inside a dot folder are never read. A floor receives two snapshots and answers data: it has no store, clock, lock or client.
2. **Lint runs as it is, on a store over a snapshot.** `store/tree.py` answers the protocol's reads from the snapshot and raises on every write. An entry that is a link, or whose bytes are not text, raises the protocol's "is a directory" error, which every page walk already treats as "not a page".
3. **One judge.** The replay and, later, the gate build the same input and call the same function.
4. **Caches are keyed by object id**, so a replay reads and parses an unchanged file once.
5. The git reads are a new mixin of the vault's git adapter. The runner that returns bytes sits in `core/vcs.py`, because the set of modules that start a program is frozen.

Measured before deciding, on 2026-12-26: lint over a snapshot gave the same findings as lint over the folder on all four real topics, in 0.03 to 0.09 seconds a tree; a made vault of 1,000 pages and 1,000 sources loaded in 0.16 seconds and linted in 0.11.

## Considered Options

### Option 1: pure functions over git trees, lint through a read-only store (chosen)
Pros: nothing on disk, no lock, the same code for a candidate and for history; lint has one implementation. Cons: a second store must keep the protocol's contract; every Markdown file of the vault is read for each new tree.

### Option 2: two temporary checkouts for each comparison
Pros: every existing reader works on real files. Cons: two copies of the vault for each of hundreds of commits; line ends and Unicode names depend on the platform's file system; a second place that must be disposed of.

### Option 3: a second lint written for trees
Pros: no second store. Cons: two sets of rules that drift, and the roadmap asks for the topic's own lint.

### Option 4: compare the stored lint counts
Pros: no lint run. Cons: a count hides a new fault behind a repaired one, and no count is stored for a commit.

## Consequences

- Positive: a floor can be tested with two small dictionaries. The replay needs no lock and works while a pass runs. Lint gains no line, at 786 of 800.
- Positive: later checks (the allowlist of step 3.7, the passes of step 5.3) can read a commit the same way.
- Negative: the store protocol has two implementations, and a new read added to it must be answered by both.
- Negative: the vault's private notes are read by lint on each tree, as they are today on the folder.

## Disconfirmation

- **Falsifier:** a contract test that runs lint on the folder and on the snapshot of the same commit and finds a difference; or a floor's outcome that differs between macOS and Linux for one commit.
- **Steelmanned runner-up:** Option 2. A checkout is what the evaluation judges, so floors on the evaluation's own clone would judge exactly the same bytes, at no cost beyond one more checkout for the base. It loses because the floors must run before the evaluation and without one, and because the replay would need two for each commit.
- **Reversal trigger:** a floor that needs a reader which cannot work through the store protocol, or a vault whose Markdown no longer fits in memory.
