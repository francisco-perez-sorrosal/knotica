---
id: dec-draft-a944977a
title: "The step's five acts are actions of the vault tool and commands of a new knotica vault group"
status: proposed
category: architectural
date: 2026-12-19
summary: "vault gains charter_read and coverage (read), catalog_build (write), charter and catalog_create (instrument), with mode, charter and question parameters; the published tools stay 21. The command line gains a 14th top-level command, knotica vault, the tool's twin, with charter, charter approve, catalog, catalog create and coverage (the owner's amendment of 2026-12-19). Census +11: five read, two write, four instrument. With no catalog, catalog_build answers an offer rather than a refusal, and knotica vault catalog asks it at a terminal (dec-draft-24422684)."
tags: [vault, cli, surface, census]
made_by: agent
agent_type: systems-architect
branch: wip-vault-catalog
pipeline_tier: full
affected_files:
  - src/knotica/mcp_server/tools_dispatch_vault.py
  - src/knotica/cli/__init__.py
  - src/knotica/core/capabilities.py
  - docs/reference.md
affected_reqs: []
dissent: "A lane verb for the check would put routing where the lanes' rails are, and keeping the command line at 13 under knotica overview would move no landed pin; the first files a cross-vault read under a per-vault lane, the second hangs writes under a read-only command. Refuted if clients fail to find vault action=coverage before opening a vault."
---

## Context

The check is called before any vault is open, so it cannot sit on a lane whose calls carry vault; vault already holds the cross-vault overview and is unlaned. The interface designer's first challenge asked for a knotica vault group; the owner amended the specification to allow it.

## Decision

Five actions on vault, handled in a new module mcp_server/tools_dispatch_vault_catalog.py and routed from tools_dispatch_vault.py; a new cli/vault.py group registered in COMMAND_NAMES; capabilities declares each class; the census rows are vault.charter, vault.charter_read, vault.catalog_create, vault.catalog_build, vault.coverage and cli: vault with its five commands. catalog_build's answer is a union on state: no_catalog with an offer (dec-draft-24422684), or the built answer; knotica vault catalog prompts as knotica init does, takes --yes, and exits 2 when a confirmation is wanted and cannot be asked, as knotica tend migrate does.

## Considered Options

### Actions on vault and a knotica vault group (chosen)

One tool and one command group for which vaults a machine has.

### Actions on vault, commands under knotica overview

Moves no command pin; misfiles writes under a read-only command.

### A new published tool

Moves the 21-tool pins in five tests.

## Consequences

Positive: one place for vaults on each surface. Negative: vault grows to eleven actions and a long description; three landed pins of the command names move by exactly vault.

## Disconfirmation

- **Falsifier.** Refuted if, in the first sessions after landing, clients asked about an unopened vault call a lane or wiki_status before vault action=coverage: read from the dispatch telemetry's call order over two weeks.
- **Steelmanned runner-up.** A lane verb in Home for the check: Home is cross-topic and actionable, the closest lane; it loses because a lane's call shape carries vault and the check has none.
- **Reversal trigger.** The routing text fails to make clients call coverage first, or vault's description passes the size a model reads reliably.
