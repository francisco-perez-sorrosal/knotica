---
id: dec-156
draft_id: dec-draft-68e8773f
title: "Verdicts move a goal both ways; its first close is stamped once and counted once"
status: accepted
category: behavioral
date: 2026-12-16
summary: "passes follows the newest check's verdict, so a closed goal that fails reopens; closed_at, the time of the goal's first pass, and the sibling answered then are set once and never change, so closures are counted once; checks_run and checks_passed show how often a goal passed."
tags: [goals, verdict, noise, step-2.1]
made_by: agent
agent_type: systems-architect
branch: docs-memory-core-roadmap
pipeline_tier: full
affected_files:
  - src/knotica/core/goals/verdict.py
  - src/knotica/core/operations/goals_record.py
affected_reqs: [REQ-09, REQ-10]
supersedes: null
re_affirms: null
dissent: "A sticky closure (a first pass closes a goal for good) keeps the pass rate monotone and cheap, and a closure needing two passes halves lucky closures; both were set aside: sticky keeps exactly the lucky runs the falsifier probes, two passes doubles the cost and is still lucky at the second."
---

## Context

Step 1.3 measured about one question in five changing score between unchanged runs. A goal check is
one run. Whether a pass sticks decides whether the pass rate measures knowledge or luck, and
whether closures (the falsifier's unit) can be counted once.

## Decision

`goals.verdict.advance` sets `passes` to the newest verdict; stamps `closed_at` at the first pass and
never changes it (no branch of the transition replaces a closed state); adds one to `checks_run`
and, on a pass, to `checks_passed`; and reports `effect` `closed`, `reopened`, `stayed_open` or
`stayed_closed`. The record keeps the first close's sibling answer (dec-161).

## Considered Options

- **Both ways, first close kept (chosen).**
- **Sticky.** Lucky runs close goals for good.
- **Both ways, no first-close stamp.** Closures counted twice; the rate measures noise.
- **Two passes to close.** Twice the cost; still lucky at the second.

## Consequences

- Positive: a lucky close shows as reopened; the counters show the history without git.
- Negative: the pass rate can fall with no vault change; a reopened goal's cause (noise or loss) is
  not told apart.

## Disconfirmation

- **Falsifier.** Re-checks at unchanged vault heads flipping a goal between passing and failing more
  often than one in five; the pass rate then measures noise.
- **Reversal trigger.** The rate above on the evidence base: switch to a rule that closes only on two
  passes at one head.
