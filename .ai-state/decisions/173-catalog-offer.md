---
id: dec-173
draft_id: dec-draft-24422684
title: "A build on a machine with no catalog offers to create one, and creates it only on a person's yes"
status: accepted
category: behavioral
date: 2026-12-19
summary: "catalog_build with no catalog registered writes nothing and answers a state, no_catalog, with an offer: the question for the person, a proposed name (knotica-catalog, or the first free numbered one) and folder (beside the default vault's), and the catalog_create call in dry run; creating stays a person-only act. knotica vault catalog asks the question at a terminal and creates on a yes, takes --yes, and away from a terminal prints the offer and exits 2. The check's no_catalog answer carries the same offer. No error code or closed set grows."
tags: [catalog, offer, cli, prompt]
made_by: agent
agent_type: systems-architect
branch: wip-vault-catalog
pipeline_tier: full
affected_files:
  - src/knotica/cli/init.py
  - src/knotica/cli/migrate.py
  - src/knotica/cli/common.py
affected_reqs: []
dissent: "My recommendation was to refuse the build with INVALID_ARGUMENT and its fix, and the interface's was NOT_CONFIGURED with a new no_catalog cause: a refusal is one branch where an offer is a prompt, defaults and an exit code, and an agent reading an offer may press the person to create a catalog they do not want. The owner's choice is shown wrong if, after landing, agents relay the offer on most builds or checks on machines whose owner has declined it, or if a --yes run creates a catalog nobody asked for."
---

## Context

The owner decided at the specification's review that creating the catalog is a person's act. At the design's review (2026-12-19) the owner answered OD-1 in these words: "A build on a machine with no catalog ask the user that if the system should create it for him". This draft carries the coordinator's reading of them, stated as a reading: the build is not a dead end; it puts the question to the person; creating stays its own act and a person's, made on the person's yes.

## Decision

On the tool, catalog_build in either mode with no catalog registered writes nothing and answers {state: no_catalog, reason: not_built, message, offer}. The offer holds the question, what creating needs (name and path, asked of the user as vault action=create already has a client ask), proposed values, the catalog_create call in dry run, and the note that creating is a person's act, so a caller that is not a person relays the question and creates nothing; its own catalog_create is refused. On the command line, knotica vault catalog prompts in the form knotica init uses (stdin a terminal, no --no-input, no --yes): whether to create, the name, the folder (empty answers take the proposals), a preview, a confirmation; on yes it creates as the person at the terminal, and since creating renders the first listing, no second build follows. With --no-input, --json or no terminal it asks nothing, prints the offer and the creating command, and exits 2, the house's status when a confirmation is wanted and cannot be asked (knotica tend migrate). --yes creates with the proposals. The check's no_catalog answer carries the same offer, from one renderer (core/catalog/offer.py); its next stays scope_one_vault. The proposed folder derives from a configured vault's folder, never the home directory (rule D2).

## Considered Options

### An offer, put to the person (chosen)

The owner's decision; no closed set grows.

### A refusal with INVALID_ARGUMENT

One branch; a dead end the person must read and act on.

### NOT_CONFIGURED with a new no_catalog cause

Exit 3; grows a closed set step 1.6's surfaces choose words from.

## Consequences

Positive: the first build on a machine leads to a catalog in one conversation. Negative: a prompt, defaults and an exit code to maintain; an agent may relay the offer repeatedly.

## Disconfirmation

- **Falsifier.** Count, over the two weeks after landing on the owner's machine, the builds and checks that answered no_catalog and the catalogs created; the offer is wrong if it was relayed more than three times without a creation and the owner reports it as noise.
- **Steelmanned runner-up.** A refusal whose fix names the creating command: simpler, and a person still learns what to do; it loses because the owner wants the question asked.
- **Reversal trigger.** The owner asks that the offer stop, or an unattended --yes creates a catalog.
