---
id: dec-132
draft_id: dec-draft-b2207629
title: One pure decision for every scalar-level comparison with a baseline
status: accepted
category: architectural
date: 2026-12-08
summary: A new pure module, core/comparison.py, holds the three-way decision (better, worse, within noise) and the closed set of twelve members as data; the twelve sites that compared a scalar with a baseline (or a compile's score with its score before) inline now ask it, each stating which verdicts pass and which multiple it uses, and a fitness test fails the build on a comparison outside it.
tags: [eval, gate, loop, arena, compile, scoreboard, fitness]
made_by: agent
agent_type: systems-architect
branch: docs/memory-core-roadmap
pipeline_tier: full
affected_files:
  - src/knotica/core/comparison.py
  - src/knotica/core/band.py
  - src/knotica/core/loop_state.py
  - src/knotica/core/loop_observe.py
  - src/knotica/core/candidate_gate.py
  - src/knotica/core/source_gate.py
  - src/knotica/core/arena.py
  - src/knotica/core/compile_run.py
  - src/knotica/core/branch_scoreboard.py
  - src/knotica/core/status.py
affected_reqs: [REQ-16, REQ-18, REQ-19, REQ-20, REQ-21, REQ-22]
supersedes: null
re_affirms: null
dissent: "Margins added at each site, sharing only a threshold helper, would keep each site's code local and readable, and twelve sites is a small number; the single decision costs eight modules changing in one step, two of them near the 800-line ceiling."
---

## Context

Thirteen code sites in eight modules compared a scalar with a baseline with no margin, each with its own handling of equality. The owner chose "all, one decision": one pure three-way verdict every site calls, each site stating which verdicts pass, and a topic with no band behaving as today.

## Decision

Component added: `core/comparison.py` (standard library only, so the server's lean path can read it), holding `Verdict`, `Comparison`, `decide` and `MEMBER_RULES`, the closed set as data. Responsibility moved: the comparing of floats leaves the twelve member sites (the loop's verdict and high-water raise, the status gate, the unreachable finding and refusal, the source and prompt candidate gates, the compile's acceptance, the arena's clearance, the scoreboard's three flags); each keeps only its consequence. Inputs are assembled in one place, `band.comparison_for`, which also decides that a compile's word-overlap scores never take a band. Equality with no band is `within_noise`, which reproduces every site's equality except the arena's, by the owner's decision 5. A reading or a reference that is not a finite number (a NaN, or an infinity of either sign) is decided `worse`, whatever the band and the multiples, so each member takes on it the outcome its row gives `worse`; the rule is in `decide`, not in the `Comparison` constructor, so a stored NaN is decided and never crashes a read. That is a second place where a topic with no band differs from before: the sites' own operators decided such a number by accident, and on a NaN the compile's acceptance now refuses where its negated test accepted, and the scoreboard's compile row reads `under-baseline` where it read `ready-to-promote` (ruled on 2026-12-08, while the step was being built, on a question the implementation raised; the doors a non-finite baseline can come in by are left open and recorded as td-089).

Activation: no — the scope is the owner's decision 1; the per-member table is listed for the owner's review in the plan.

## Considered Options

### A margin added at each site
Fewer moved lines. Twelve places to get equality and the run counts right, and no way for a fitness test to tell a deliberate comparison from a forgotten one.

### One decision with per-member pass sets as data (chosen)
One rule stated once; the closed set is reviewable as a table and enforceable by an AST scan.

## Consequences

Positive: every gate, flag and finding shares one margin rule; adding a member is a visible change to data and to the spec. Negative: eight modules change in one step; two of them sit near the 800-line ceiling, so a helper moves out of `status.py` first.

## Disconfirmation

- **Falsifier:** after landing, the fitness scan finds a comparison of a scalar with a baseline outside `decide`, or an existing test of a no-band outcome fails anywhere but the arena's equality.
- **Steelmanned runner-up:** margins at each site, sharing only a helper that computes the threshold. It keeps each site's code local and readable without a member table, and twelve sites is a small number. Set aside because the equality rule and the run counts would still be twelve hand-written expressions, exactly the drift the step exists to remove, and a helper cannot make a forgotten site fail the build.
- **Reversal trigger:** if step 3.2's rebuilt arena or step 1.4's canary needs a comparison the three-way verdict cannot express (a confirmation of two readings, a joint alarm on two scalars), extend the decision's inputs rather than add a second decision; if that proves impossible, revisit.

## Refuting measurement

The replay of `decision-making`'s 15 verdicts from a fixture: with no band it must give today's 11 regressions exactly; with the fixture's chosen band of 0.0041, 3 at the default alarm multiple (a test of the decision, not a finding: over the plausible spread the count is 2 to 4). Any other count refutes the claim that the decision reproduces today with no band and changes only what the band says.
