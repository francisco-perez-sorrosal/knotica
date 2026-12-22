---
id: dec-182
draft_id: dec-draft-7f1c1a7b
title: "A transaction or a span can be told to refuse a merge in progress instead of healing it"
status: accepted
category: architectural
date: 2026-12-21
summary: "VaultTransaction and vault_mutation_span take one keyword option, refuse_a_merge. Without it both clear a merge they find under the lock, as the crash remnant it normally is. With it they look before the lock and again under it, refuse with GIT_ERROR in the caller's words, release the lock, and abort no merge at all: the heal clears only a stale index lock, so a merge that appears later is kept and the write fails on git's own refusal of a partial commit. The charter's approval, a claim's apply and the catalog's build pass it."
tags: [transaction, merge, single-writer, charter, session, catalog]
made_by: agent
agent_type: coordinator
branch: wip-vault-catalog
pipeline_tier: full
affected_files:
  - src/knotica/core/transaction.py
  - src/knotica/core/vcs.py
  - src/knotica/core/session/claim.py
  - src/knotica/core/operations/vault_charter_approve.py
  - src/knotica/core/catalog/build.py
affected_reqs: []
dissent: "Looking only under the lock would be simpler and could never mistake knotica's own merge in flight under another holder for a person's, which the look before the lock can; it loses a refusal at once for a caller with no wait and the dry runs' report. And a default of refusing for every transaction would protect every writer, but a pass that crashed in a merge would then block the vault until a person aborted it. Shown wrong if a refusal is ever reported for a merge knotica itself was making."
---

## Context

The entry of the single writer aborts a merge it finds once it holds the lock: a pass that died in a merge leaves one behind, and every later scoped commit would fail. The charter's approval and a session's claim are acts a person makes in a checkout where that person may also be merging. The forced review of the charter's apply measured the result: a merge begun while the apply waited for the lock was aborted and the charter committed over it, and the apply reported success. The claim landed at step 2.2 had the same window, and the catalog's build would have needed a third private copy of a fix.

## Decision

One option at the single writer's two entries. Given `refuse_a_merge` (a caller's words: what it was doing, and the vault), the entry looks for a merge before it takes the lock and again under it, before the floor, and refuses with `GIT_ERROR`; the lock is released and nothing is written. Under the option the heal is only the stale index lock's removal (`VaultVcs.clear_stale_index_lock`), so no merge is ever aborted for such a caller. Nested in a live span the option changes nothing, because the span's own merge may be in flight. Every landed caller keeps today's behaviour by not passing it.

## Considered Options

### An option at the entry, checked twice (chosen)

One place, no landed caller moves, the window between the look and the lock is closed for every user.

### A private subclass per caller

What the charter's lane first did: it overrides a protected method and would be copied for the claim and the build.

### Refuse a merge for every transaction

Closes the window everywhere, but a crash's remnant would then need a person.

## Consequences

Positive: a person's merge is never aborted by an act that asked to refuse it; the three users share the words and the fix. Negative: a cherry-pick, a rebase or a revert stopped on a conflict is neither refused nor protected, as before; the look before the lock can refuse knotica's own merge in flight under another holder and call it a person's; the single-writer module is at 798 of 800 lines and wants a split.

## Disconfirmation

- **Falsifier.** Refuted if a merge in progress is ever aborted, or a commit made over one, by the charter's approval, a claim's apply or the catalog's build: the forced review made the merge with a real second holder of the lock for all four entries and found none.
- **Steelmanned runner-up.** Look only under the lock, where a merge seen cannot be knotica's own. It is the cleaner rule; it loses because a dry run and a caller with no wait should be refused without waiting for the lock.
- **Reversal trigger.** A report of a refusal that names a person's merge when none was in progress.
