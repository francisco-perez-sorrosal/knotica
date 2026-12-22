---
id: dec-171
draft_id: dec-draft-35649b56
title: "The catalog's falsifier is read by a fixed rule on synthetic vaults, now at 100 pages and at step 3.6's sizes"
status: accepted
category: behavioral
date: 2026-12-19
summary: "A measurement record fixes, before any reading: four or more synthetic vaults of about 100 pages, questions made from page bodies (20 or more a vault) and from no vault (20 or more), a seeded half split, thresholds set on the calibration half, routing through the catalog against routing directly by each vault's best raw score, and a verdict at one size from b and c: cannot tell under 40 questions, fired when b is at most c, not fired when b minus c is at least 3 and twice the square root of b plus c. The step's verdict is the 10,000-page one."
tags: [falsifier, measurement, catalog, routing]
made_by: agent
agent_type: systems-architect
branch: wip-vault-catalog
pipeline_tier: full
affected_files:
  - scripts/measure_catalog_routing.py
  - .ai-state/measurements/CATALOG_FALSIFIER.md
  - src/knotica/core/catalog/thresholds.py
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

## Amended during the build

**The first reading, 2026-12-21.** At 100 pages for each vault the reading is fired: routing through the catalog routed 58 of 60 questions correctly and routing directly 58 of 60, each correct on 2 the other missed (b 2, c 2), and the rule fires when the catalog is not ahead. The cover threshold the calibration half set is 2.8935 (close 1.4467, direct 15.5052). Beside the verdict: both routers 46 of 48 in scope and 12 of 12 out of scope; the first covering topic was the question's for 15 of 48; a question took 0.0033 s through the catalog and 0.0315 s directly.

**The owner's decision, the same day**: "Record it, keep building". The reading is written in the record as read, the check applies the threshold it set, step 2.3 is finished whole, and step 3.6 gives the step's verdict at 1,000 and 10,000 pages, as the record already says a reading at 100 pages cannot fire the falsifier on its own.

**A disclosure that goes with the reading.** Before the script was committed, an earlier draft of it was run once and also read fired (catalog 50, direct 58, b 2, c 10). The script was then shortened to its line bound, which changed the order of its random draws. Nothing was changed after either reading to move the verdict. Between the two draws the catalog moved by 8 questions of 60, more than the difference between the routers: at this size both routers are near the ceiling and the sample decides.

The script is `scripts/measure_catalog_routing.py` and the record `.ai-state/measurements/CATALOG_FALSIFIER.md`; this draft's list of files named another script by mistake and is corrected.

## Disconfirmation

- **Falsifier.** This decision is itself a measurement; it is wrong if two runs with the same seed give different readings, or if the threshold the check states differs from the record's (AC-40, AC-41).
- **Steelmanned runner-up.** Merge per-vault results by reciprocal rank instead of raw best score: less sensitive to corpus size differences between vaults; reported beside the verdict, descriptive only.
- **Reversal trigger.** Step 3.6's readings show the merge rule, not the catalog, decides the comparison; then the record is revised by the owner before the next reading.
