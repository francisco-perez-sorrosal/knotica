---
id: dec-145
draft_id: dec-draft-0a53086c
title: "Last activity by kind of author comes from one history read per vault: a name-only log and one batched diff-tree for merges"
status: accepted
category: architectural
date: 2026-12-14
summary: "core/last_activity.py folds one history read per vault into the newest committer date of each author kind (human, agent, gate, policy, unattributed) for the vault and each topic folder. The read is a new VaultVcs query, activity_rows: git log --name-only over the default branch, and one git diff-tree --stdin for each merge against its first parent: at most two history processes plus the default branch's resolution, whatever the number of topics, on any git version. Trailers are read with read_trailer_block, as the human-touch metric reads them; names are matched as bytes."
tags: [history, git, trailers, overview, control-center, last-activity]
made_by: agent
agent_type: systems-architect
branch: wip/control-center
pipeline_tier: full
affected_files:
  - src/knotica/core/last_activity.py
  - src/knotica/core/vcs_history.py
affected_reqs: [REQ-07, REQ-13, REQ-20]
supersedes: null
re_affirms: null
dissent: "A single `git log -m` would be one process with a parse already shaped like `commit_rows`, and merges are a minority on the owner's vaults; the chosen two-process design costs about 60 lines of parsing, and the cost difference is a hypothesis until measured."
---

## Context

The owner chose one time per recorded kind of author (choice 2 A), for the vault and for each topic's folder, a merge's change taken against its first parent. The read must be bounded in processes whatever the number of topics, add no minimum git version, and reuse step 1.1's trailer parsing.

## Decision

- `VaultVcs.activity_rows(ref)` (in `core/vcs_history.py`): `git log --name-only --no-renames --format=<sha, %ct, %P, trailers>` over the default branch (merges list no paths), then, when the history holds merges, one `git diff-tree --stdin -r --name-only --no-renames` fed `<merge> <first parent>` per line. Both with `optional_locks=False`, quoted names (`core.quotepath=true`) unquoted to bytes and never decoded. Each row: sha, committer epoch seconds, trailers, the set of first path segments touched (bytes).
- `core/last_activity.py`: `read_last_activity(vcs, topic_names)` resolves the default branch, reads the rows, and returns `ActivityUnavailable` on `OSError`, `GitError`, `UnicodeError` or a git timeout; `fold_activity` is pure, classifying each commit by `read_trailer_block(trailers)` (no complete block: `unattributed`), taking the greatest committer date per kind, for the vault and for each topic whose `os.fsencode(name)` is in the commit's touched set. Times render in UTC to the second.

**Activation:** fired (cost at 5,000 commits is an estimate, not a measurement). The runner-up was argued below.

## Considered Options

### Option 1: name-only log plus one batched diff-tree (chosen)

Pros: two processes, any git; merges diffed against their first parent only. Cons: about 60 lines of parsing.

### Option 2: `git log -m --name-only`, keeping each merge's first diff

Pros: one process, simpler parse. Cons: every merge is diffed against every parent; a loop merge's second-parent diff lists every default-branch change since the candidate forked, so output grows with the loop.

### Option 3: `--diff-merges=first-parent`

Pros: one process, exact. Cons: git 2.31 becomes the minimum version, the owner's call.

### Option 4: a log per topic with a pathspec

Rejected: processes grow with topics.

## Consequences

- At most six git processes per vault (resolution 1 to 4, log 1, diff-tree 1), zero per topic. Estimated 0.05 to 0.2 s at 500 commits and 0.5 to 2 s at 5,000 per vault, measured on the scale fixture before the view is built.
- A topic spelled by the disk in another Unicode form than git holds reads null (the specification's limit, `td-096`).

## Disconfirmation

- **Falsifier.** On a fixture repository the time of a kind for a vault or a topic differs from a hand computation in UTC; or the process count grows with topics; or 5,000 commits take more than 5 s on one vault.
- **Steelmanned runner-up.** One `-m` log: a single process, a parse already shaped like `commit_rows`, and on the owner's vaults merges are a minority; the cost difference is a hypothesis until measured.
- **Reversal trigger.** If the scale measurement shows option 2 within a factor of 1.5 of option 1 on a loop-heavy fixture, take the simpler one; if the project adopts git 2.31 or newer for another reason, take option 3.
