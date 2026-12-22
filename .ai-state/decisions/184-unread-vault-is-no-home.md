---
id: dec-184
draft_id: dec-draft-bf410260
title: "A vault the catalog's build could not read is listed with its reason and is never a question's home"
status: accepted
category: behavioral
date: 2026-12-21
summary: "An entry of a vault whose stamp entry is a reason, not a commit, stays in the check's answer, at most close, with that reason. The verdict passes it over wherever it names a vault: the home, the nearest vault, and the vault and topic of the ready gap report come from the first listed entry of a vault the build read. When only unread vaults are close there is no nearest vault and the report names none. The verdict's sentence names the nearer vault that could not be read. The owner confirmed it on 2026-12-21."
tags: [catalog, coverage, gap-report, routing]
made_by: agent
agent_type: coordinator
branch: wip-vault-catalog
pipeline_tier: full
affected_files:
  - src/knotica/core/catalog/coverage.py
affected_reqs: []
dissent: "Leaving an unread vault out of the answer altogether is simpler and the verdict needs no rule; it loses the one fact the person needs, that a nearer vault exists and why it was passed over. Naming it as the nearest and letting the filing fail would follow the specification's words most literally. Shown wrong if people want a question routed to a vault that is only unreadable on this machine for a moment."
---

## Context

The specification says the nearest vault is the vault of the first listed entry and that the ready report names it. It does not speak of a vault the build could not read, whose scored page holds its name alone. Such a vault could become the nearest vault, and the ready gap report, made to be filed as it stands, would name a vault it cannot be filed into.

## Decision

One rule in `coverage.verdict`, by the stamp: an unread vault's entry is capped at close, listed with its reason, and never chosen. `Uncovered` carries the name of the nearer vault that could not be read, for the sentence.

## Considered Options

### Listed, never chosen (chosen)

The report is always fileable or names no vault; the person sees why.

### Chosen like any other

The report would fail when filed.

### Not listed

The person is not told a nearer vault exists.

## Consequences

Positive: a ready report can always be filed as it stands. Negative: by the stamp, so a vault readable again since the build is still passed over until the next build, which the freshness line says.

## Disconfirmation

- **Falsifier.** Refuted if a ready gap report ever names a vault the stamp holds as unread.
- **Steelmanned runner-up.** Read the vault's present state at check time instead of the stamp's. It is fresher; it loses because the check then reads every vault, which is what the catalog exists to avoid.
- **Reversal trigger.** Vaults that are unread for a moment and close for long turn out to be common on the owner's machine.
