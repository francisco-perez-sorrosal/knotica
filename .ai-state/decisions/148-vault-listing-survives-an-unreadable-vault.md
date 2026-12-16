---
id: dec-148
draft_id: dec-draft-6d213491
title: "The shared vault listing survives an unreadable vault through a typed catalog, and the per-call resolution is left untouched"
status: accepted
category: behavioral
date: 2026-12-14
summary: "core/config.py gains VaultProblem (no_path, missing, not_git, not_vault, unreadable, in precedence order, each with a pathless detail sentence), CatalogEntry, VaultCatalog and vault_catalog. list_vaults becomes a projection of the catalog with an OSError of its existence checks read as unreadable, so vault list and status and wiki_status summary survive an unreadable vault. diagnose and resolve, which every tool and the loop daemon use, call the same checks bare and still raise."
tags: [config, vault, listing, overview, control-center]
made_by: agent
agent_type: systems-architect
branch: wip/control-center
pipeline_tier: full
affected_files:
  - src/knotica/core/config.py
affected_reqs: [REQ-02, REQ-14, REQ-20]
supersedes: null
re_affirms: null
dissent: null
---

## Context

One configured vault whose root the process may not search makes `config.list_vaults` raise, so `vault` `list` and `status`, and `wiki_status` in its `summary` view of every other vault, fail with a bare operating-system error. The owner chose that the overview and the shared listing survive it while the per-call resolution is not touched (choice 4 A), because the loop daemon resolves its vault through it every 30 seconds.

## Decision

- One check function, `_first_problem(root) -> VaultProblem | None`, holds the three existence checks in order.
- `vault_catalog()` returns `VaultCatalog | ConfigProblem`; its entries (sorted names, the order `list_vaults` has always used) carry `root` and `problem`, `root` absent exactly when the problem is `no_path` (checked in the entry's constructor). It wraps the checks: an `OSError` is `unreadable`.
- `list_vaults()` keeps its shape, projected from the catalog; `detail` is the problem's sentence, which holds no path and no error text.
- `diagnose()` keeps calling the checks with no guard and builds its detail text as today.

**Activation:** no. The owner decided the scope; the mechanism has one natural seam.

## Considered Options

### Option 1: a typed catalog, the listing guarded, resolution bare (chosen)

Pros: the overview and the listing share one source; the daemon's path is byte for byte unchanged. Cons: a call naming the unreadable vault still fails (the specification's limit, a ledger row).

### Option 2: guard inside the shared check (choice 4 B)

Rejected by the owner: it changes what the daemon gets.

### Option 3: guard at each caller of `list_vaults`

Cons: three copies; the overview would still need its own typed reasons.

## Consequences

- `vault status`'s `misconfig` names the unreadable vault as not usable, as it names the others.
- The overview's vault reasons and the listing's readiness cannot disagree on which vaults exist or which are not ready by the checks.

## Disconfirmation

- **Falsifier.** With a fixture root the process may not search, `vault` `list` or `status`, or `wiki_status` `summary` on another vault, fails; or a call naming that vault answers differently than at the base; or the loop daemon's resolution changes in any test.
- **Steelmanned runner-up.** Guard the shared check and let `diagnose` answer `NOT_CONFIGURED` with a reason: every tool would then survive, and the daemon getting an answer instead of an exception is arguably better behaviour.
- **Reversal trigger.** The owner accepts a change to what the daemon reads (a later step that touches the loop), at which point the guard moves into the shared check.
