---
id: dec-180
draft_id: dec-draft-d6f1a3b9
title: "The catalog is known by its folder as well as by its name"
status: accepted
category: architectural
date: 2026-12-21
summary: "Resolution, the daemon's walk, the switcher and the writers of the configuration treat any configured entry whose folder is the catalog's folder (the same device and inode, through links and letter case) as the catalog: every unit but search, read_page and vault status declines it, the daemon does not walk it, available_vaults omits it, and vault add, vault create and knotica init refuse to make one or to re-point the catalog's own entry. The stamp guard judges the top of the repository a folder belongs to, and guards a span's entry as well as a transaction's. The owner confirmed it on 2026-12-21."
tags: [catalog, config, resolution, single-writer, alias]
made_by: agent
agent_type: coordinator
branch: wip-vault-catalog
pipeline_tier: full
affected_files:
  - src/knotica/core/config.py
  - src/knotica/core/config_write.py
  - src/knotica/core/catalog/guard.py
  - src/knotica/core/transaction.py
  - src/knotica/mcp_server/tools_dispatch_vault.py
  - src/knotica/cli/init.py
affected_reqs: []
dissent: "Declining by name alone and leaving the folder to the stamp guard is fewer rules and one fewer stat a resolution; the guard already refuses every write. It loses because a read through a second name showed the catalog's own topic as a knowledge vault's, and because before the guard existed a write through such an entry committed into the catalog. Shown wrong if a person has a legitimate use for two names on one folder."
---

## Context

The owner chose that a call naming the catalog is refused except for three reads. Two forced reviews measured that the refusal was by name only: a second entry on the catalog's folder, made by `vault action=add`, by a link or by a letter-case variant of its path, resolved as a knowledge vault, the daemon ticked the catalog's topics through it, and a write through it committed into the catalog. A third review measured that the stamp guard judged the folder given, not the repository's top, so a write through a subfolder committed too, and that a span entered the catalog (and aborted a person's merge there) before its inner transaction refused.

## Decision

The configured list computes, with the stats it already makes, the entries whose folder is the catalog's (`ConfiguredVaults.catalog_aliases`); `knowledge` leaves them out. Resolution declines such a name as it declines the catalog's, in words that say its folder is the catalog's. `config_write` refuses, before anything is written or scaffolded, a name that is the catalog's and a path that is its folder. `core/catalog/guard.py` judges the nearest folder holding `.git` and is the first line of both `VaultTransaction._admit` and `vault_mutation_span`.

## Considered Options

### By folder at every seam (chosen)

No published route makes an alias, and one made by hand is declined and unwalked.

### By name, with the stamp guard for writes

Reads through an alias stay open and the daemon's walk needs its own rule anyway.

## Consequences

Positive: one catalog, one writer, whatever an entry calls it. Negative: one more stat on each resolution when a catalog is registered; a second name on one folder is not expressible; the overview shows no entry for an alias made by hand.

## Disconfirmation

- **Falsifier.** Refuted if any commit in a catalog's history carries an operation other than its build's, or if a unit other than the three reads answers for an entry on the catalog's folder.
- **Steelmanned runner-up.** Refuse a configuration that holds an alias at load, for every command: louder, and nothing downstream needs a rule. It loses because one hand edit would then stop every command on the machine.
- **Reversal trigger.** A reported need for a second name on the catalog's folder.
