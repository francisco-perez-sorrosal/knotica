---
id: dec-147
draft_id: dec-draft-9383c1a4
title: "A topic's trend is decided by a new comparison member, topic_trend, at the alarm multiple, in its own member module"
status: accepted
category: architectural
date: 2026-12-14
summary: "The trend compares the newest evaluation record with the one before it, same harness version and same golden set, under the band in use. It is the fifteenth member of the closed comparison set (Member.TOPIC_TREND, row: passes within_noise, worse and better at the alarm multiple, band applies), decided in a new pure member module core/topic_trend.py through band.comparison_for with one run each side. Unknown with a closed reason precedes any comparison. The fitness test's MEMBER_MODULES gains the module."
tags: [comparison, noise-band, trend, overview, control-center]
made_by: agent
agent_type: systems-architect
branch: wip/control-center
pipeline_tier: full
affected_files:
  - src/knotica/core/comparison.py
  - src/knotica/core/topic_trend.py
  - tests/test_comparison_decision.py
  - tests/test_comparison_fitness.py
  - tests/test_band.py
affected_reqs: [REQ-06, REQ-20]
supersedes: null
re_affirms: null
dissent: "Hosting the member in `core/status_noise.py` would leave `MEMBER_MODULES`, a pinned list, unwidened, since every module added to it widens where the decision may be reached; the chosen new module grows the fitness test's set by one."
---

## Context

No server code computes a trend. The owner chose the newest evaluation against the previous one, decided by step 1.3's rule at the alarm multiple, `unknown` without a band in use (choice 1 A). Step 1.3 made every comparison of a scalar with its reference a closed set of members in `core/comparison.py`, held by `tests/test_comparison_fitness.py`; "a new member is a change to the specification", which this specification makes.

## Decision

- `Member.TOPIC_TREND = "topic_trend"` with `MemberRule(frozenset({Verdict.WITHIN_NOISE}), "alarm", "alarm", "applies")`: both thresholds turn the outcome, so the row's own check requires both multiples named. `better` reads rising, `worse` falling, `within_noise` level; a difference exactly on the margin is level by `decide`'s strict inequalities.
- `core/topic_trend.py`, pure: `Direction`, `TrendReason` (in the specification's order), `Trend = Known | Unknown` (a known direction cannot carry a reason, unknown always does), `TrendInputs`, `decide_trend`, `render_trend`. The reasons are checked first; only then is the comparison built by `band.comparison_for(Member.TOPIC_TREND, reading=newest, reference=previous, reference_runs=1, status=band)`, so the margin (alarm multiple x spread x sqrt 2) is assembled where every member's is.
- The module joins `MEMBER_MODULES`; the member's row joins the pinned tables of `tests/test_comparison_decision.py` and `tests/test_band.py`; the documents that say "fourteen" say fifteen.

**Activation:** no. The member's semantics are fixed by the owner's choice and the specification; only its host module was open.

## Considered Options

### Option 1: a new member in a new member module (chosen)

Pros: the module set says where the decision is reached; the trend's closed reasons live with it. Cons: the fitness test's module set grows by one.

### Option 2: the same member hosted in `core/status_noise.py`

Pros: no change to `MEMBER_MODULES`. Cons: `status_noise.py` reads a scalar against its gate baseline; a trend between two readings with its own reasons is another reason to change.

### Option 3: the status gate's verdict renamed (choice 1 B)

Rejected by the owner: under the `best` policy it reads level or falling almost always.

## Consequences

- Every existing member's decisions, `harness_version` and every format are unchanged (REQ-20); the new row changes no other row.
- On `memory-core` (spread 0.00288, alarm 3) the margin is a move above 0.0122; three of the owner's four topics read `unknown` (`no_band`) today.

## Disconfirmation

- **Falsifier.** A generated history and band produce a direction other than `unknown` without a band in use under the two records' harness version, or two outcomes for one input, or any existing member's decision changes on the pinned tables.
- **Steelmanned runner-up.** Host it in `status_noise.py`: the set of member modules is itself a pinned list, and every module added to it widens where the decision may be reached.
- **Reversal trigger.** A second trend-like comparison (the canary's own trend, step 3.x) arrives: both then belong in one module of reading-against-reading comparisons, and this module becomes it.
