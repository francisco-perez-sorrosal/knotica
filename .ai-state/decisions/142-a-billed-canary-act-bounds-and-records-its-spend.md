---
id: dec-142
draft_id: dec-draft-ce245ebb
title: A billed canary act calls the model only through a guard it owns, checked before every call, and records everything it paid for
status: accepted
category: architectural
date: 2026-12-14
summary: Generation calls its model only through evals/canary/spend.py's Session, which starts no call whose worst case would pass the amount confirmed; a look and a measurement call theirs only through the accounting client evals/canary/scored.py builds around a CallGuard the act owns, which refuses every call once the act is stopped (an interrupt or SIGTERM or SIGHUP) or its recorded spend has reached the lesser of the amount confirmed and --max-usd, and waits a bounded time for the calls in flight; every reply the API billed is counted, and what was paid for is kept and recorded.
tags: [canary, money, spend, interrupt, eval-harness]
made_by: agent
agent_type: systems-architect
branch: wip/canary-holdout
pipeline_tier: full
affected_files:
  - src/knotica/evals/canary/spend.py
  - src/knotica/evals/canary/walk.py
  - src/knotica/evals/canary/scored.py
  - src/knotica/evals/canary/look.py
  - src/knotica/evals/canary/measure.py
  - src/knotica/cli/eval_canary.py
  - src/knotica/cli/eval_canary_looks.py
  - src/knotica/evals/harness/accounting.py
affected_reqs: [REQ-06, REQ-10, REQ-13]
dissent: "Putting the guard in the harness's accounting client would bound every billed evaluation the same way; keeping it canary-only leaves two money rules in one product, with the main evaluation still checked only after the run."
---

## Context

Every canary act that calls a model is billed to the owner, who runs it in a terminal after a free preview and confirms an amount. The specification bounded generation by that amount and a look only by its estimate; the harness checks its own spend ceilings after a run has finished (`_enforce_spend_ceilings`). The verification of the build found the money bounded and its record not: a generation whose fortieth request failed ended with nothing written though thirty-nine candidates were paid for, as did an interrupt; a reply the API cut at its maximum or refused was billed and left out of the spend and the counts the person signs; a candidate whose review did not finish was counted nowhere; after a real interrupt with four scoring threads a look's record said less than was billed, and the process did not end while a request was in flight; the help said `--confirm-usd` and `--max-usd` bound a look, and they did not (a confirmed $0.186 billed $4.65 against a scripted model reporting inflated usage); SIGTERM left a clone and no record; and the library billed a look before the writer refused a principal that is not a person.

## Decision

A canary act's model calls pass through one guard the act owns, checked before every call, and the act keeps and records what it paid for.

- **Generation** calls its model only through `evals/canary/spend.py::Session`, the walk's one client and its only mutable value. Before each call it adds the call's worst case (the prompt's length in bytes in, its maximum out) to the spend recorded so far and starts no call that would pass the amount confirmed. A reply the API billed and the client would not hand over is counted from the usage its error carries and reads as `unparseable`, and the run goes on. A run that stops on a failed call or an interrupt (`failed`, `interrupted`) keeps the two local files whenever a reply was paid for; every reply paid for is counted in the summary, and a candidate whose review did not finish is stored as dropped, `unreviewed`.
- **A look and a measurement** call their models only through the accounting client `evals/canary/scored.py::accounted` builds over the harness's usage-accounting client: every call is first admitted by the act's `CallGuard`, which refuses it (`CallStopped`, carrying nothing) once the act's `ActStop` is set or the recorded spend has reached the ceiling: for a look the lesser of the amount confirmed and `--max-usd`; for each repeat of a measurement the lesser of what the amount confirmed has left and `--max-usd`. SIGINT, SIGTERM and SIGHUP during a confirmed act are one interrupt that sets the stop. After a stop the calls in flight are waited for, 15 seconds at most (a second interrupt ends the wait), before the totals are read; what the wait did not reach is counted and said in one line. A reply billed and not handed over is counted. The look is recorded `interrupted`, `ceiling` or `failed` with the tokens and cost it billed; a measurement records every run and keeps the scored repeats. Each act refuses a principal that is not a person before its first request, by the vault writer's own rule.
- **The amount confirmed for a look is a hard stop inside it.** This goes beyond the specification on purpose: a person who confirms an amount reads it as a cap, and the command's help said so.
- **The harness's accounting client is not changed** beyond two public names; the main evaluation keeps its after-the-run ceilings, `--max-total-tokens` among them.

The act's process then ends as `dec-141` states, inside its sealed span when a worker thread outlives it; its records go through that draft's one writer.

**Activation:** fired (every billed act of the canary, and the first a later step will call without a person at the terminal).

## Considered Options

### Option 1: a guard the act owns, before every call (chosen)

Pros: no request starts after a stop or past the amount (beyond the calls already in flight); the record of the spend is what the API billed; nothing of the main evaluation moves. Cons: two mechanisms for one rule (generation's worst-case check, a look's admission at a threshold); the price arithmetic is spelled in more than one place.

### Option 2: keep the harness's ceilings, checked after the run, and document the loss

Pros: no new code. Cons: the owner pays for every request; a ceiling checked after the run bounds nothing, and a record that says less than was billed misleads the person who signs it.

### Option 3: put the guard in the harness's accounting client, for every evaluation

Pros: one guard bounds every billed evaluation of the product, the main one included, which has the same after-the-run ceiling. Cons: changes the main evaluation, which this step holds unchanged to the byte, and the accounting module feeds the instrument's fingerprint.

## Consequences

Positive: on the build as verified, previews bill nothing, every malformed amount is refused, no candidate starts past the amount, and the record of a generation's or a look's spend says all of what was billed, an interrupt included. Negative, stated as limits in the reference: the vendor's client retries a failed call inside one call, so a retry of a call already in flight can start after the signal; with several calls starting at once a look's spend can pass its ceiling by what the calls in flight cost (generation, one call at a time, cannot); `--max-total-tokens` is still checked after the run. The price arithmetic has three spellings (`accounting.cost_usd`, `generate.usd_of`, and the repeat measurement's), filed as debt.

Found when the commands first met real models (a rehearsal on a copy of the vault, 2026-12-14): an amount that bounds a run cannot be the run's bare expectation. A look's or a measurement's estimate is what the last run cost, and a measurement confirmed at exactly that started no fifth repeat about half the time; a preview therefore asks for the estimate and a quarter when its basis is a past run's cost, and for the estimate as it is when that is a ceiling. The generation's ceiling prices the costliest eligible records, so it is one figure for every seed, and a preview's amount holds for the run that follows it.

## Disconfirmation

- **Falsifier:** a confirmed canary act whose recorded spend is less than the API billed it, or that starts a request after its interrupt was handled or after its recorded spend reached its ceiling, other than a call already in flight or the vendor's own retry of one.
- **Steelmanned runner-up:** Option 3 bounds every billed evaluation the same way instead of the canary's alone, and the main evaluation's after-the-run ceiling has the very weakness this decision closes for the canary; keeping the guard canary-only leaves two money rules in one product.
- **Reversal trigger:** when step 3.2 has the loop call canary looks with no person at the terminal, or a main evaluation is found billing past its ceiling, move the guard into the harness's accounting client for every caller.
