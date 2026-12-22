---
id: dec-153
draft_id: dec-draft-cb806e84
title: "Switching a topic's autonomy is a person's act, of class instrument"
status: accepted
category: behavioral
date: 2026-12-16
summary: "loop action=autonomy and improve loop --autonomy are instrument units, refused to every kind but human before any policy is read; the autonomy operation joins INSTRUMENT_OPERATIONS, so the transaction backstop refuses it to a non-person whatever route reached it. The class's definition widens to what knowledge is measured against and whether the loop may act on it unattended."
tags: [autonomy, capabilities, access, instrument, unattended-writers]
made_by: agent
agent_type: systems-architect
branch: docs-memory-core-roadmap
pipeline_tier: full
affected_files:
  - src/knotica/core/capabilities.py
  - src/knotica/core/access.py
  - src/knotica/core/operation_classes.py
affected_reqs: [REQ-02, REQ-24]
dissent: "A sixth class, autonomy, would name the act for what it is and keep instrument meaning what knowledge is measured against; widening instrument to whether the loop may act unattended blurs that definition for every later reader of the class."
---

## Context

The switch must be a person's act on every surface. `SHIPPED_POLICY` grants `admin` to agents; only
`instrument` is refused to every kind but `human` before any policy is read, and the transaction
already backs it up for every commit (`_refuse_instrument_to_a_non_person`). The owner chose
`instrument` at the specification review (U2).

## Decision

`loop.autonomy` and `cli: improve loop --autonomy` are `instrument`; the `autonomy` operation (a
decision) joins `INSTRUMENT_OPERATIONS`, as does `unattended-revert`. The refusal says the switch is a
person's to make (`AUTONOMY_UNITS`, the canary's precedent). The class's docstring widens to "what
knowledge is measured against, and whether the loop may act on it unattended".

## Considered Options

- **A sixth class `autonomy`.** The cleanest name; changes `CLASSES`, `SHIPPED_POLICY`, the census and
  about eight tests, and grows a set rule D3 calls closed.
- **`admin` plus a person-only operation set.** The edge would admit an agent that only the commit
  then refuses: two answers to one question.
- **`instrument` (chosen).** No new mechanism.

## Consequences

- `instrument` 16 to 20 units across the step; `INSTRUMENT_OPERATIONS` 8 to 10.
- Principals are self-declared until step 6.5: an agent that declares nothing is recorded as the
  owner, as for every instrument act today.
- `DESIGN.md` § 7's definition of `instrument` widens (stated in the amendments).
- Refuted by: an `autonomy` commit in any history recorded with a kind other than `human`.
