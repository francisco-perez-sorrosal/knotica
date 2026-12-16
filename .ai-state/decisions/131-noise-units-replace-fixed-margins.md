---
id: dec-131
draft_id: dec-draft-cdf3ce8d
title: Noise units replace the proposal's fixed margins
status: accepted
category: behavioral
date: 2026-12-08
summary: Every scalar-level comparison states its margin as a multiple of the standard error of that comparison (the measured band times the square root of one over each side's run count, summed), with per-topic multiples defaulting to 2 for better, 2 for worse and 3 for the recurring alarm, instead of the proposal's fixed 0.01 and 0.02.
tags: [eval, noise-floor, gate, loop, statistics]
made_by: agent
agent_type: systems-architect
branch: docs/memory-core-roadmap
pipeline_tier: full
affected_files:
  - src/knotica/core/comparison.py
  - src/knotica/core/band.py
  - src/knotica/core/loop_observe.py
  - src/knotica/core/loop_state.py
affected_reqs: [REQ-16, REQ-17, REQ-18, REQ-19, REQ-20]
re_affirms: null
supersedes: null
dissent: null
---

## Context

The proposal of 2026-11 set fixed margins: a canary floor 0.01 below its baseline and an escalation band of 0.02. On a 20-question golden set one answer flipping moves the scalar by about 0.03 (roadmap § 6, item 1), and today's code uses no margin at all: in the vault `decision-making` the loop recorded 11 regressions in 15 verdicts, one of them 0.0002 under its baseline with no file changed. A fixed margin is right at one golden-set size and one noise level only, and "a multiple of the spread" hides a factor of the square root of two, because a comparison's noise is the noise of a difference.

## Decision

A comparison of a reading with a reference is `better` when the reading exceeds the reference by more than p × SE, `worse` when it falls short by more than m × SE, and `within_noise` otherwise (a value exactly on a threshold included), where SE = σ × √(1 ÷ a + 1 ÷ b), σ is the topic's band in use and a and b are the runs each side averages. With no band SE is zero: today's sign rule. The multiples are per topic, set only by a person with the band: `better` 2, `worse` 2 (one-time gates), `alarm` 3 (the loop's verdict, the high-water raise and the status gate, checked on every pass). At multiple 2 a single comparison wrongly refuses or passes 2.28% of unchanged readings; at 3, 0.135% per pass and 2.0% over 15 passes (normal approximation), under the policy `latest`; under `best` a false raise followed by false alarms reaches 5.8% from a one-run baseline and 11.2% from a mean of 10 over 50 passes, a stated limit.

Activation: no — the decision follows the owner's intake decision 1 and the method research's comparative analysis; no lens sweep was run in this spawn.

## Considered Options

### Fixed margins (0.01, 0.02)
Simple and readable. Right only near n = 20 and σ ≈ 0.005; at n = 42 the same 0.01 is about 2.4 standard errors, and at σ = 0.005 against a one-run baseline it refuses 7.9% of unchanged readings.

### Multiples of the spread σ
What the roadmap's text says. Against a one-run baseline "2σ" is only 1.41 standard errors (7.9% one-sided), and it stays wrong when a baseline becomes a mean of runs.

### Multiples of the comparison's standard error (chosen)
Rescales with the golden set's size through σ and with each side's run count; one rule for every member.

## Consequences

Positive: the loop stops acting on noise (replaying `decision-making`'s history, a test on a fixture with a chosen spread, gives 2 to 4 regressions at the alarm multiple over the plausible spread, against 11); thresholds of later steps (canary alarm, merge margin, escalation) inherit a stated error rate. Negative: at the instrument's resolution a single run cannot tell a 0.005 drop from noise (miss rates of 61% to 90% at δ = 0.01 and n = 21); averaging more runs, on the baseline side first, is the only lever.

## Refuting measurement

`.ai-state/measurements/NOISE_FLOOR.md`: if the spread scaled to 20 questions reads below 0.00354 by its one-sided upper bound (the spread at which a fixed 0.01 margin against a one-run baseline refuses 2.3% of unchanged readings, this design's standard) at every golden-set size in use, a fixed margin would have met the same standard and this decision bought only generality. A spread under the roadmap's 0.005 alone does not refute it (a fixed 0.01 margin there refuses up to 7.9%), and "cannot tell" does not refute it.

**Measured on 2026-12-10.** Ten repeats of `memory-core` in two sessions on different days: the spread scaled to 20 questions is 0.004174, with a one-sided 95% upper bound of 0.005936, which is not below 0.00354. The decision is not refuted. The falsifier's verdict by its rule is cannot tell, at the one golden-set size measured.
