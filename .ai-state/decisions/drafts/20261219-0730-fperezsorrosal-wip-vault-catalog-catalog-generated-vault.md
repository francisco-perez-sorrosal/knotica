---
id: dec-draft-a0f911d2
title: "The catalog is a small generated git vault, registered by a top-level key, that only its build writes"
status: proposed
category: architectural
date: 2026-12-19
summary: "The catalog is a git vault registered under catalog_vault beside default_vault, holding a fixed SCHEMA.md, its log, a listing under vaults/<folder>/ (vault.md and topics/<folder>.md hold exactly the coverage text; about.md the rest) and a stamp .knotica/catalog.json of each vault's commit or reason, with no time. VaultTransaction refuses every operation but catalog-build on a vault holding the stamp. Creating it is a person-only instrument act; the build is a write. Making the catalog the machine's default vault is refused on every route (the owner's decision of 2026-12-19)."
tags: [catalog, generated-vault, config, transaction, single-writer]
made_by: agent
agent_type: systems-architect
branch: wip-vault-catalog
pipeline_tier: full
affected_files:
  - src/knotica/core/config.py
  - src/knotica/core/config_write.py
  - src/knotica/core/transaction.py
  - src/knotica/core/vault_scaffold.py
  - src/knotica/core/overview_read.py
  - src/knotica/service/manager.py
  - src/knotica/mcp_server/tools_read.py
  - src/knotica/mcp_server/tools_status.py
  - src/knotica/mcp_server/tools_dispatch_vault.py
affected_reqs: []
dissent: "On the default vault, my recommendation was to leave vault action=use unchanged: every write to the catalog is already refused, and the refusal changes a landed unit. The owner's choice is shown wrong if the refusal blocks a flow a person wants (reading the catalog with the lanes by default), or if hand-set defaults naming the catalog keep appearing in status misconfig lists. On the form: computing the listing per call and never storing it would add no vault, no registration and no write guard, and could never be stale; it loses only the roadmap's words (a small generated vault the existing search reads) and step 6.8's file-backed counterpart. Refuted if the catalog's stale and changed-by-hand states turn out to be what operators mostly see."
---

## Context

The owner decided at intake that the catalog is a generated git vault, registered in the configuration, written only by its build, never listing itself, read by the existing search by name; and at the specification's review that creating and registering it is a person's act. The search resolves only a configured name whose path is a git vault with SCHEMA.md.

## Decision

core/catalog/ is a new package: gather reads every configured knowledge vault at its default branch's tip through a new VaultVcs mixin (core/vcs_content.py); render writes the listing byte-deterministically; stamp holds .knotica/catalog.json; build commits through VaultTransaction with CATALOG_BUILD (trailer catalog-build, class record) only when the listing changed; create (person only) renders the first listing, scaffolds the folder with one commit and registers the catalog with one atomic configuration write (config_write.register_catalog). The configuration's catalog_vault key names it; the stamp's presence makes VaultTransaction._admit refuse every other operation (core/catalog/guard.py). config_write, the one writer of default_vault, refuses the catalog's name, so vault action=use, add or create with make_default, and knotica init are refused with INVALID_ARGUMENT; a configuration edited by hand to name it is one entry of vault action=status's misconfig list, and nothing rewrites it.

Fitted to the trials of 2026-12-19. The catalog's tree is SCHEMA.md, log.md, .gitignore (.knotica/locks/), .knotica/format.json, .knotica/catalog.json, vaults/<folder>/vault.md and vaults/<folder>/topics/<folder>.md (the scored pages and nothing else) and about/<folder>.md (what the check never scores). create's one commit, made by vault_scaffold.scaffold_catalog before any transaction can touch the folder, holds every one of those files, the floor's record written by _record_format_level and log.md with one dated entry; the build writes every generated file that differs and deletes every other tracked file except log.md and .knotica/format.json, in one transaction with slot root, and refuses a catalog with no commit before any transaction (GIT_ERROR). The configured listing answers knowledge and catalog: the daemon's configured_topics, the overview, wiki_status's available_vaults and the build walk the knowledge vaults only, and vault action=list adds catalog_vault. config.diagnose declines the catalog's name to every caller but search, read_page and vault action=status, and resolve answers INVALID_ARGUMENT for it, so no other unit reads it as a knowledge vault and no billed unit reaches it; the stamp guard in VaultTransaction._admit, first and before any git read, still refuses a write reached through a folder.

## Considered Options

### A configuration key plus an in-vault stamp (chosen)

Tells a missing catalog from none; one string makes at most one catalog; the write guard needs no configuration read.

### The stamp alone

A moved catalog would read as no catalog, and would be listed as a knowledge vault hole.

### A per-vault role key

Two vaults could both claim the role.

### No stored catalog: compute per call

No staleness and no new vault, but not the roadmap's form and no file for 6.8's tier.

## Consequences

Positive: one writer, one commit a rebuild, no commit when nothing changed, history in git. Negative: a stale state after every commit to any vault; an older build sees the catalog as an ordinary vault; a crash between scaffold and registration leaves an unregistered folder (stated).

## Disconfirmation

- **Falsifier.** Refuted if a catalog built twice from unchanged vaults commits twice, or if any commit in a catalog's history carries an operation other than catalog-build that knotica made: read from the catalog's history (Knotica-Operation trailers) on the owner's machine thirty days after landing.
- **Steelmanned runner-up.** Compute the listing on each check from the configuration and each vault's charters and index, stored nowhere. It is simpler and always current; it loses because the owner chose a stored generated vault the existing search reads, and the hosted form of 6.8 needs a file-backed counterpart.
- **Reversal trigger.** The catalog reads stale or changed by hand on most overview reads over a month, or the falsifier fires at step 3.6's sizes (then only the shared list of vaults is kept).
