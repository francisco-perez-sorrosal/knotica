---
id: dec-draft-35649b56
title: "The catalog's falsifier is read by a fixed rule on synthetic vaults, now at 100 pages and at step 3.6's sizes"
status: proposed
category: behavioral
date: 2026-12-19
summary: "A measurement record fixes, before any reading: four or more synthetic vaults of about 100 pages, questions made from page bodies (20 or more a vault) and from no vault (20 or more), a seeded half split, thresholds set on the calibration half, routing through the catalog against routing directly by each vault's best raw score, and a verdict at one size from b and c: cannot tell under 40 questions, fired when b is at most c, not fired when b minus c is at least 3 and twice the square root of b plus c. The step's verdict is the 10,000-page one."
tags: [falsifier, measurement, catalog, routing]
made_by: agent
agent_type: systems-architect
branch: wip-vault-catalog
pipeline_tier: full
affected_files:
  - scripts/measure_read_latency.py
  - ROADMAP.md
affected_reqs: []
dissent: "Reading the falsifier on the owner's real vaults with questions he writes would measure what matters, but only three small vaults and never at step 3.6's sizes; a scaled generator now would pull 3.6's work forward."
---

## Context

The roadmap's falsifier compares routing through the catalog with searching every vault directly at step 3.6's sizes. The owner approved the rule and every number at the specification's review (2026-12-19).

## Decision

scripts/measure_catalog_routing.py builds the vaults in a throwaway folder from a seed, with a scratch configuration, approves their charters as a person, creates and builds the catalog, runs both routers and prints the reading; .ai-state/measurements/CATALOG_FALSIFIER.md is committed before its first reading. The cover threshold set at 100 pages is the one core/catalog/thresholds.py declares.

## Considered Options

### A fixed rule on synthetic vaults (chosen)

Free, offline, reproducible; read again at 3.6.

### The owner's vaults

Real, but small and not at 3.6's sizes.

## Consequences

Positive: the threshold comes from a measurement. Negative: synthetic text sets it; questions made from page bodies favour direct search by design.

## Disconfirmation

- **Falsifier.** This decision is itself a measurement; it is wrong if two runs with the same seed give different readings, or if the threshold the check states differs from the record's (AC-40, AC-41).
- **Steelmanned runner-up.** Merge per-vault results by reciprocal rank instead of raw best score: less sensitive to corpus size differences between vaults; reported beside the verdict, descriptive only.
- **Reversal trigger.** Step 3.6's readings show the merge rule, not the catalog, decides the comparison; then the record is revised by the owner before the next reading.
