---
id: dec-179
draft_id: dec-draft-9c11791b
title: "A vault reads connected, stale or on its own, from its charter and the catalog's stamp, read once per vault"
status: accepted
category: behavioral
date: 2026-12-19
summary: "The overview's managed field gains connected and stale beside standalone, with managed_reason (no_charter, charter_unreadable, no_catalog, catalog_unreadable, not_listed, first that holds) exactly for standalone; the catalog is its own entry with managed catalog, status catalog, catalog_state (changed_by_hand, stale, current), built_at, built_commit and vaults_listed. Derived per call; no attention signal."
tags: [overview, control-center, catalog, connection]
made_by: agent
agent_type: systems-architect
branch: wip-vault-catalog
pipeline_tier: full
affected_files:
  - src/knotica/core/overview.py
  - src/knotica/core/overview_read.py
  - src/knotica/cli/overview.py
affected_reqs: []
dissent: "Making stale an attention signal would put the rebuild in the Home lane where an operator acts; it loses because the owner said stale is a state to rebuild, not an alarm, and the signal table is topic-keyed."
---

## Context

Quality bar item 10 asks that what an operator watches is in the control center. The owner fixed connected (an approved charter, listed at its present state), on its own (no charter) and stale (built before the vault's latest change). A landed test forbids the overview's git cost to grow with a vault's topics.

## Decision

core/catalog/state.py derives Connection per knowledge vault from the charter's read, the stamp (read once per call) and the vault's default-branch tip (one read per vault), and CatalogState from the catalog's newest commit's operation and the stamp against the configuration. overview_read calls it once per vault and once for the catalog's entry.

## Considered Options

### Fields of the vault row (chosen)

Within the existing row; no signal table change.

### Vault-level attention signals

Grows a topic-keyed closed set and the attention rule.

## Consequences

Positive: every state read through tools alone at a constant cost per vault. Negative: stale follows every commit, so active vaults read stale most of the time between builds.

## Disconfirmation

- **Falsifier.** Refuted if the overview's landed test of git processes per vault fails with the new reads, or if the owner's overview shows his vaults stale on most reads in the month after landing (then staleness should follow only what the catalog shows).
- **Steelmanned runner-up.** Stale only when something the catalog shows changed (charter, index, topics), which is quieter and needs a content comparison per vault per call.
- **Reversal trigger.** The owner reports stale as noise, or the overview's measured bound (3 s on his vaults) is exceeded.
