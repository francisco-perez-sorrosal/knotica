---
id: dec-151
draft_id: dec-draft-83bef758
title: "Approving a topic's charter and goal list is an instrument act, refused to every kind but a person"
status: accepted
category: behavioral
date: 2026-12-16
summary: "goals.charter, in both modes, is classed instrument: refused to every principal kind but human at both entry points, and its commit (goals-approve, a person's decision) is refused to a non-person where it is made, as every instrument operation is. The instrument operation set grows from eight to nine."
tags: [goals, charter, access, instrument, step-2.1]
made_by: agent
agent_type: systems-architect
branch: docs-memory-core-roadmap
pipeline_tier: full
affected_files:
  - src/knotica/core/capabilities.py
  - src/knotica/core/operation_classes.py
affected_reqs: [REQ-02, REQ-28]
supersedes: null
re_affirms: null
dissent: "write with a goals-approve decision trailer keeps the instrument set at eight and its definition (what knowledge is measured against), and a human approval would still count as a touch; set aside because any kind could then retire the failing goals it is measured against."
---

## Context

The goal list defines a headline metric (the goal pass rate) and the falsifier's population, as a
hand-set baseline defines the scalar's reference; the owner's rule of 2026-12-06 makes any baseline
set by hand `instrument`. The owner fixed this class at the specification review (2026-12-16).

## Decision

`goals.charter` (dry-run and apply) is `instrument`; `TransactionOperation.GOALS_APPROVE` joins
`INSTRUMENT_OPERATIONS`; the transaction refuses it to a non-person before any lock. The refusal's
fix is the existing instrument wording, never a coaching to declare `human`. The record it writes is
dec-157.

## Considered Options

- **`instrument` (chosen).**
- **`write` with a decision trailer.** Any kind may approve, retire or reorder.

## Consequences

- Positive: an honest agent cannot move its own bar; the charter step is the owner's.
- Negative: an agent cannot dry-run a charter alone; the instrument pins, the census and the
  documents' instrument wording move; like every instrument act it stops honest mistakes, not
  forgery (kinds are self-declared). The loop-state writer reads the instrument set as its hand-set
  predicate, which this widens for a write no caller makes.

## Disconfirmation

- **Falsifier.** An approval commit on the evidence base whose principal kind is not `human`
  (impossible on knotica's routes, so its presence means a route was missed).
- **Reversal trigger.** The owner delegating charters to an agent; then `write` with the decision
  trailer, and the falsifier's population fixed in its record instead.
