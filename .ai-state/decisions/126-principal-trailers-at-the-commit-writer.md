---
id: dec-126
draft_id: dec-draft-a608c9d7
title: Every vault commit carries a four-trailer block, written directly by the commit writer from an explicit Principal and a closed operation member
status: accepted
category: architectural
date: 2026-12-06
summary: "A new stdlib-only principal module defines an immutable Principal parsed once at each adapter edge and passed as a required argument down to VaultVcs; every commit-creating method, plus the vault-initialization commit, appends a final paragraph of four Key-value lines (kind, id, surface, exact operation) rendered by a pure function, with merges appending it to git's own prepared merge message; no git trailer feature or configuration is relied on to write"
tags: [principal, audit-trail, git-trailers, vcs, transaction, stateless-server, deployment-readiness]
made_by: agent
agent_type: systems-architect
branch: docs/memory-core-roadmap
pipeline_tier: standard
affected_files:
  - src/knotica/core/vcs.py
  - src/knotica/core/transaction.py
  - src/knotica/core/vault_scaffold.py
  - src/knotica/core/loop_factory.py
  - src/knotica/core/candidate_gate.py
  - src/knotica/core/source_gate.py
  - src/knotica/mcp_server/vault_ctx.py
  - src/knotica/cli/common.py
affected_reqs: [REQ-01, REQ-02, REQ-03, REQ-04, REQ-06, REQ-17]
dissent: "Moving merges and init into `VaultTransaction` would give one writer instead of three methods plus a scaffold and put the loop's merges under lock and rollback discipline; direct rendering instead costs a wide mechanical diff and leaves two block writers sharing one renderer."
---

# Every vault commit carries a four-trailer block, written directly by the commit writer from an explicit Principal and a closed operation member

## Context

The owner decided on git commit trailers for the actor, with the `log.md` grammar unchanged (roadmap § 4, closes O-2). On 2026-12-06 the owner added a fourth trailer naming the exact operation. The roadmap requires every commit to name its principal and identity to be injected (§ 8, D4, D8), and the server is stateless.

Three paths create a knotica commit:

- `VaultTransaction` through `VaultVcs.commit_paths`;
- `VaultVcs.merge_branch` and `continue_merge`, which bypass the transaction;
- the vault-initialization commit in `vault_scaffold`.

## Decision

- A new stdlib-only `principal` module in `core` defines `Principal`, a frozen value with a closed kind, a closed surface and a constructor-validated single-line id. It holds the boundary parser and the per-surface defaults.
- Each adapter edge parses the declaration once: the MCP handler through `vault_ctx`, the CLI through `common_parent` flags, the loop through `build_loop_runner`. The result is passed as a **required keyword argument** down to the commit writer.
- Every `VaultVcs` method that creates a commit, and the init commit, requires a `Principal` and a member of a closed operation type, and appends the four-line block rendered by one pure function:
  - **ordinary commits:** a second `-m` paragraph;
  - **merges:** `--no-commit`, then git's prepared `MERGE_MSG` (found through `git rev-parse --git-path`) plus the block, committed with `-F -` under the same `whitespace` cleanup `--no-edit` uses, so git's merge message is kept above the block.
- A gate builds a `gate` principal for its verdict commit only.
- A fitness test confirms that no commit or merge argv is built outside the commit writer and the scaffold.

**Activation:** no. The trailer choice was the owner's. The open questions were the location of the writer and the writing mechanism.

## Considered Options

### Render inside `VaultTransaction` only

Misses merges and init.

### Route merges and init through `VaultTransaction`

One writer at the root, but it imposes lock and log semantics on merges. Out of scope.

### Ambient principal through a context variable

Hides an input from every signature, and fails silently when an edge forgets to set it.

### Write with `git commit --trailer` and pinned `-c trailer.*` settings

Git formats the block. But it requires git 2.32 or later, and per-key user configuration can still change the layout. Rejected for direct rendering.

### Direct rendering at the commit writer (chosen)

A pure renderer, no git-version or configuration dependency, and coverage proven by mypy.

## Consequences

- **Positive:**
  - Git history is the audit trail.
  - Every commit path is covered by type.
  - No state outlives a call.
  - The lean import path is unchanged.
- **Negative:**
  - A wide mechanical diff (about 30 transaction sites, 82 test construction sites).
  - Two block writers (vcs and scaffold) share one renderer.
  - Merges read git's prepared message.

## Disconfirmation

- **Falsifier:** any commit reachable from a vault's default branch, made by knotica after this lands, whose `git interpret-trailers --parse` output lacks the four keys. A second falsifier: any knotica merge whose message above the block differs from what `git commit --no-edit` would have produced.
- **Steelmanned runner-up:** move merges and init into `VaultTransaction`. One writer is simpler than three methods plus a scaffold, and the loop's merges arguably deserve the lock and rollback discipline. It loses only because it changes merge semantics beyond this task.
- **Reversal trigger:** a fourth commit-creating path appears outside the commit writer, or a merge needs transaction semantics for its own reasons.
