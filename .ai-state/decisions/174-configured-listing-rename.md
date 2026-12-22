---
id: dec-174
draft_id: dec-draft-f4548d01
title: "The configured list of vaults is renamed so that catalog means only the generated vault in the code"
status: accepted
category: implementation
date: 2026-12-19
summary: "CatalogEntry, VaultCatalog and vault_catalog in core/config.py become ConfiguredVault, ConfiguredVaults and configured_vaults, and Managed's docstring stops saying catalog for the configured list, in one mechanical commit before the step's code. No wire name moves."
tags: [naming, config, refactor]
made_by: agent
agent_type: systems-architect
branch: wip-vault-catalog
pipeline_tier: full
affected_files:
  - src/knotica/core/config.py
  - src/knotica/core/overview.py
  - src/knotica/core/overview_read.py
  - src/knotica/service/manager.py
affected_reqs: []
dissent: "Keeping the existing names and calling the new thing a directory or an index in the code would touch no landed file; it leaves the code saying catalog for one thing and every document and surface for another."
---

## Context

The code already says catalog for the configuration's list; the roadmap, the specification and every surface say catalog for the generated vault.

## Decision

Rename in one commit, tests included; nothing on the wire changes (vault action=list answers default_vault and vaults). The rename also reaches service/manager.py, which reads the listing for the daemon (trial T3). The listing's split into knowledge vaults and the catalog, and vault action=list's catalog_vault field, are the catalog's decision, not this rename's.

## Considered Options

### Rename the configured list (chosen)

One meaning per word.

### Name the new thing otherwise in code

No churn; two meanings across code and documents.

## Consequences

Positive: grep for catalog finds one concept. Negative: a mechanical diff across several files and tests.

## Disconfirmation

- **Falsifier.** Refuted if the rename changes any answer on any surface: the full suite and the census pass unchanged on the rename's commit.
- **Steelmanned runner-up.** Keep the names; the collision is internal and costs readers, not users.
- **Reversal trigger.** A later step needs the configured list to carry catalog semantics again.
