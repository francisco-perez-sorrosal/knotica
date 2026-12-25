---
id: dec-187
draft_id: dec-draft-19080174
title: "A bulk goal check sets aside each check's estimate before it starts, and finishes the check it started"
status: accepted
category: behavioral
date: 2026-12-24
summary: "knotica improve goals check starts a goal's check only while what is left of the confirmed amount covers that check's estimate (two queries for a goal never closed, one otherwise) and never refuses a request inside a check, so a first close always asks its sibling. The bill passes the amount only by what the last check cost above its estimate. The estimate's assumed query grows from 15,000 to 25,000 input tokens, $0.06 at the default model, set a little above the first measured run."
tags: [goals, check, spend, sibling, estimate, cli]
made_by: agent
agent_type: coordinator
branch: docs-memory-core-roadmap
pipeline_tier: lightweight
affected_files:
  - src/knotica/core/goals/check_run.py
  - src/knotica/core/goals/check.py
  - src/knotica/core/operations/goals_record.py
  - src/knotica/cli/goals.py
  - src/knotica/cli/goals_tables.py
  - docs/goals.md
  - docs/reference.md
affected_reqs: [REQ-22]
dissent: "The amount was a promise about requests: none starts once it is reached. Now a check that turns out dearer than its estimate is finished anyway, so a badly low estimate lets one check pass the amount by the cost of a whole extra query. An owner who reads --confirm-usd as a hard ceiling is told otherwise only by the documentation. Refuted if no run passes its amount by more than the difference between its last check's cost and estimate, which is what the run's own tests pin."
---

## Context

The first real run of `knotica improve goals check`, on 2026-12-24 (`td-154`), checked eight goals that had never closed. The preview estimated $0.64 for 16 queries and suggested confirming $0.80. The run spent $0.85 on 15 queries, about $0.057 each where the estimate assumed $0.04.

The rule then was a request-level cap: no request starts once the spend reaches the amount. With the estimate two fifths too low, the amount ran out between the last goal's own request and its sibling's. Three things followed:

- The goal closed with its sibling not asked. A sibling is asked at its goal's first close and at no later check (`dec-161`), so that one measurement is lost for good.
- The command ended with status 1 and named an empty list of goals not checked, because every goal had been checked.
- The goal's line read `closed` with no word about its sibling.

The sibling is the measurement the goals falsifier reads. A budget rule that can drop it silently, at the one moment it can be taken, costs more than the few cents it saves.

## Decision

The amount gates the start of a check and never a request inside one.

- A goal is quoted when its turn comes. Its check starts only while what the run has spent, plus that quote, is at most the amount confirmed. The quote is two queries for a goal that has never closed and one otherwise.
- A check that started is finished: the client that totals the run's spend refuses no request. A first close therefore always asks its sibling, unless the sibling's own request fails.
- When the amount left does not cover the next check, the run stops before it, with status 1, and names the goals it did not check. The stop's machine name stays `amount_reached`.
- A recorded check says what became of the sibling at it: `answered`, `not_answered` (its request failed) or `not_due` (any check but a first close). A pass line prints `sibling offered` or `sibling not answered`.
- The estimate assumes 25,000 input and 1,000 output tokens a query, $0.06 at the default query model, in place of 15,000 and 1,000. It is set a little above the measured $0.057. How that cost splits between input and output was not recorded, so the output size is kept and the input size carries the rest.
- A sibling left unasked is still not asked at a later check. A later answer would be made against a different wiki and would not measure the close.

## Considered Options

1. **Keep the request-level cap and only raise the estimate.** Smallest change. The loss returns with the next topic whose pages are longer than the assumption, and a single goal's run can still lose its sibling when the goal's own request reaches the amount.
2. **Keep the request-level cap and set aside the pair before starting a goal.** The sibling is lost only when the goal's own request costs more than the whole pair's estimate. That is rare, and when it happens the loss is permanent and silent again.
3. **Set aside the check's estimate before it starts and finish the check that started (chosen).** The sibling cannot be lost to the amount. The cost is a weaker ceiling: the bill can pass the amount by what the last check cost above its estimate.
4. **Ask an unasked sibling at a later check.** Recovers the question but not the measurement: the wiki has changed since the close, so the answer no longer says whether the close generalized. It also changes what `sibling_check` means in every record.
5. **Size the estimate from the topic's own pages or from its measured queries.** More accurate across topics. It adds a retrieval to every preview, or a dependence on evaluation records a topic may not have. With option 3 a low estimate only ends a run early with a clear line, so the simpler fixed assumption is kept.

## Consequences

- A run with a sound estimate stays under its amount: on the figures of 2026-12-24 it would have stopped before the eighth goal at $0.79 of $0.80 and named it.
- A run can pass its amount by more than one request's cost, when its last check is a first close that cost more than its estimate. The bound is that check's cost less its estimate.
- The canary's measurement already stops when one more look, at its estimate, would pass the amount (`dec-142`). The two billed runs now follow the same idiom.
- The MCP check is one check behind one confirmation and has no amount: it is unchanged, apart from the estimate's figure.
- The estimate is still an assumption. A topic with longer pages outgrows it; the run's summary prints what was spent.
- The sibling of the goal that lost it on 2026-12-24 stays `not_answered`.

## Prior Decision

The archived specification of the goals harness (`.ai-state/specs/SPEC_goals-harness_2026-12-17.md`, the requirement on the command line) says the run "stops making requests at the amount confirmed". This record narrows that sentence: the run stops starting checks. The specification is history and is not edited. `dec-150` (a spend cap on `--confirm-usd`) and `dec-161` (the sibling is answered once, at the first close) stand as written.

## Disconfirmation

- **Falsifier.** A run that passes its amount by more than its last check's cost less that check's estimate, or a first close recorded `not_answered` when the sibling's request did not fail.
- **Reversal trigger.** An owner who needs a hard ceiling more than the sibling: restore the request-level refusal for the goal's own requests and keep the sibling exempt.
