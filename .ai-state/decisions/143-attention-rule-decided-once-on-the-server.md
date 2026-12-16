---
id: dec-143
draft_id: dec-draft-36bef6e4
title: "What needs attention is decided once, by a pure core module the attention view and the overview answer and the Home lane and the nudge read"
status: accepted
category: architectural
date: 2026-12-14
summary: "The rule turning a topic's attention fields into signals moves out of the dashboard's attentionRows.ts and the CLI's render_nudge into core/attention_signals.py (closed kinds in order, each kind's urgency and lane as data, Signal with count >= 1). The attention view, moved out of core/status.py into core/status_attention.py first, answers each row's signals; the overview answers the same; Home builds one row per server signal with its own narration, and the nudge sums the counts per kind in its own words. The canary signal is the fired alarm of the one canary_report object."
tags: [attention, home, nudge, canary, control-center, status, dashboard]
made_by: agent
agent_type: systems-architect
branch: wip/control-center
pipeline_tier: full
affected_files:
  - src/knotica/core/attention_signals.py
  - src/knotica/core/status_attention.py
  - src/knotica/core/status.py
  - src/knotica/cli/status.py
  - dashboard/src/lanes/home/attentionRows.ts
  - dashboard/src/lanes/home/attentionNarration.ts
  - dashboard/src/lanes/home/types.ts
affected_reqs: [REQ-04, REQ-08, REQ-18]
supersedes: null
re_affirms: null
dissent: "Keeping the rule inside the attention row would read the facts and the rule together everywhere and avoid a new facts type with a single producer; the chosen pure module costs rewriting the Home lane's and the nudge's tests."
---

## Context

The server answers raw attention fields; the rule that makes rows of them lives in the dashboard's Home lane and, a second copy, in the command line's nudge, both carrying step 1.4's canary rows. Rule D7 needs the overview's answer to carry what needs attention, and the owner chose one rule on the server read by every surface (choice 3 A). `core/status.py`, which builds the attention view, is at 761 lines.

## Decision

- `core/attention_signals.py`, pure: `SignalKind` (nine members in the specification's order, which is the order rows are emitted), `Urgency`, `SIGNAL_RULES` (each kind's urgency and lane, total over the kinds, checked at import), `Signal(kind, count)` with `count >= 1` and urgency and lane read from the table, `AttentionFacts` (typed inputs; the canary's is `attention_alarm(canary_report(...))` and nothing else), `signals_of`, `render_signals`, `attention_counts`.
- First, as a behaviour-preserving prerequisite, the attention view's reading moves from `core/status.py` to `core/status_attention.py`, public, its row taking the loop state and golden digest its caller read. Then each row builds its facts once and renders both its existing fields and `signals` from them.
- The Home lane makes one row per server signal (sorted by urgency, stable) and words it from the fields beside the signal (`attentionNarration.ts`: the counts, the unreachable finding's scalars, the canary alarm's `message` and `fix`). The nudge sums counts per kind in its clauses and counts fired alarms by `word` through `canary_words.nudge_clause`, unchanged.

**Activation:** no. The owner decided where the rule lives; the remaining choice (a module of its own over a function inside the attention row) was weighed by its consumers and needed no lens sweep.

## Considered Options

### Option 1: a pure module fed typed facts (chosen)

Pros: one rule, testable with no vault; kind, urgency and lane cannot disagree; a later step adds a kind in one place. Cons: the Home lane's and the nudge's tests are rewritten; a server older than the dashboard is no longer read by Home (they ship as one artifact).

### Option 2: the rule inside the attention row, returned as dicts

Pros: one module fewer. Cons: the overview would import a private builder of a 761-line file, and the rule would be tested only through a vault.

### Option 3: the overview's own rule, Home and the nudge keeping theirs

Rejected by the owner (choice 3 B): three copies held equal by a test.

## Consequences

- `attention`'s every existing field is unchanged; each topic row gains `signals`.
- `status.py` falls to about 615 lines.
- The words each surface gives a signal stay the surface's; the dashboard's `AttentionKind` union and `ATTENTION_KIND_META` must grow with a new kind (a compile error until they do).

## Disconfirmation

- **Falsifier.** On any generated attention answer, the overview's signals, the Home lane's rows and the nudge's counts disagree; or a fired canary alarm reaches a signal by any path other than the `canary` object `canary_report` builds; or `tests/test_status_canary_wiring.py`'s pinned read counts move.
- **Steelmanned runner-up.** Keep the rule in the attention row: the facts and the rule are read together everywhere, and a separate module adds a type (`AttentionFacts`) whose only producer is that row.
- **Reversal trigger.** If a second producer of facts never appears by step 2.3 and the module stays a single-caller helper, fold it into `status_attention.py`.
