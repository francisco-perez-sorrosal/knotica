---
id: dec-draft-c2ce0302
title: "A goal's state changes only by its check's verdict, committed as the gate; no unit can set it"
status: proposed
category: behavioral
date: 2026-12-16
summary: "No unit of knotica takes a parameter that sets passes, closed_at, the check counters or the evidence; the verdict of a confirmed check is committed by the goals writer under the principal gate/goal-check (operation goal-verdict, a record, never a human touch), whatever principal requested it, and the requester is kept as requested_by. An approval never changes a kept goal's check fields."
tags: [goals, gate, principal, access, step-2.1]
made_by: agent
agent_type: systems-architect
branch: docs-memory-core-roadmap
pipeline_tier: full
affected_files:
  - src/knotica/core/operations/goals_record.py
  - src/knotica/core/goals/approval.py
  - src/knotica/mcp_server/tools_dispatch_goals.py
affected_reqs: [REQ-09, REQ-11]
supersedes: null
re_affirms: null
dissent: "The roadmap's own wording, one operation that flips passes and only the gate principal may call, was set aside because principal kinds are self-declared and the shipped policy grants agent, gate and policy the same classes: a callable flip guarded by kind stops nothing."
---

## Context

The roadmap asked for "one operation that flips `passes` that only the gate principal may call".
Principals are self-declared, and the shipped policy grants `agent`, `gate` and `policy` the same
four classes, so a kind-guarded flip is reachable by any caller that declares `gate`. The owner's
decision 2 (2026-12-16) replaced it: a flip without a check cannot be expressed.

## Decision

No unit's parameters can set a goal's `passes`, `closed_at`, `checks_run`, `checks_passed`,
`last_check` or `sibling_check`. They change only in `record_goal_verdict` (dec-draft-c37237fe), called only by
the check (dec-draft-25fa753d), whose commit's principal is built by code as `Principal("gate", "goal-check",
<surface>)`, with the requester recorded as `requested_by`. An approval keeps a kept goal's check
fields byte for byte.

## Considered Options

- **No callable flip; the check's verdict recorded as the gate (chosen).**
- **A flip operation callable by the `gate` kind only.** Forgeable by self-declaration.
- **A flip as `instrument`.** A person could set a goal passing without an answer; the metric would
  measure assertions.

## Consequences

- Positive: "passing" always means "a recorded answer passed the rule".
- Negative: a person cannot close a goal by hand through knotica (only by retiring it); a commit
  made by hand can (stated limit).

## Disconfirmation

- **Falsifier.** Any route found, by test (the parameter census, the writer-ownership scan) or by
  an audit of the evidence base's history, where a goal's `passes` changed in a commit whose
  `Knotica-Operation` is not `goal-verdict`.
- **Reversal trigger.** A need for a person to close a goal without a check (for example a goal the
  check cannot express); the answer would be a retirement with a reason, not a flip.
