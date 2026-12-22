---
id: dec-168
draft_id: dec-draft-565e3c76
title: "Split core/vcs.py at its ref and worktree operations before the session protocol adds git reads"
status: accepted
date: 2026-12-18
made_by: agent
agent_type: systems-architect
branch: wip-session-protocol
pipeline_tier: full
category: architectural
summary: "core/vcs.py is 800 lines, at the ceiling. Its branch, ref and worktree methods move unchanged into a mixin in core/vcs_branches.py that VaultVcs inherits, with the D2 subprocess allowlist naming the new module in the same commit. The protocol's new reads (the topic-scoped bounded log and per-branch commit counts) are added there, not to vcs_history.py (779 lines)."
tags: [session-protocol, vcs, refactor, file-ceiling]
affected_files:
  - src/knotica/core/vcs.py
  - src/knotica/core/vcs_branches.py
affected_reqs: [REQ-03, REQ-09, REQ-13, REQ-16]
dissent: "Adding the two reads to vcs_history.py, the one module where the log argv lives, needs no split and no allowlist change; it would end at about 800 lines with no room for the next step. Refuted if the split changes any VaultVcs caller's behaviour (the whole suite, unchanged, is the measure) or if the D2 check has to admit a module that is not a move of existing subprocess use."
---

## Context

Rule D2 allows subprocess use only in the modules that use it today, and git runs only through `VaultVcs`. The protocol needs two git reads the class lacks: the newest N commits that change a set of paths, with subject and trailers, and a branch's commit count past the default branch. `core/vcs.py` holds exactly 800 lines and `core/vcs_history.py` 779, so neither can take them under the ceiling.

## Decision

A prerequisite refactor with no behaviour change, folded into the plan's first step:

- `VaultVcs`'s branch, ref and worktree methods move into a `VaultBranchOps` in `core/vcs_branches.py`. These are `branch_exists`, `list_branch_tips`, `publish_branch`, `add_worktree`, `list_worktrees`, and the delete and rename helpers. `VaultVcs` inherits the mixin, so every call site is unchanged.
- The D2 allowlist names the new module, because this moves existing subprocess use and adds none.
- The protocol's reads are added to the mixin afterwards, in their own commit.

## Considered Options

### Option 1: split first (this decision)
Pros: room under the ceiling, and a cohesive ref module. Cons: one mechanical commit touching the largest core module.

### Option 2: add the reads to `vcs_history.py`
Pros: no refactor. Cons: about 800 lines, and history reads mixed with branch counting.

## Consequences

`vcs.py` falls to roughly 600 lines. The writer-floor census test, which looks for ref moves outside the span, must still pass on the moved methods: its scan is by call site, not by module.

## Disconfirmation

- **Falsifier:** any behaviour difference in the full suite after the split commit alone, or the writer-floor census failing on it.
- **Steelmanned runner-up:** Option 2. The ceiling is a guideline the gate enforces per file, and a 799-line file is legal.
- **Reversal trigger:** if the split's diff exceeds a pure move (a method changes body), stop and re-plan.

## Amendment (implementation-planner, 2026-12-18)

The module name this draft first gave, `core/vcs_refs.py`, is taken: that file already holds step 2.4's bundle and guarded branch move (`VaultRefMoves`, 141 lines, with `tests/test_vcs_refs.py`) and `VaultVcs` already inherits it. The decision itself stands and only the new module's name changes: the branch, ref and worktree methods move into a new mixin `VaultBranchOps` in `core/vcs_branches.py`, and the existing `vcs_refs.py` is left as it is. The counts the design states (`core/` +3) are unchanged by the rename.
