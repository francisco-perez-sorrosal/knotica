---
id: dec-draft-3f15bce1
title: "The floors are one improve-lane verb and one replay command, with one verdict shape and the outcomes failed, doubtful, passed and not_applicable"
status: proposed
category: architectural
date: 2026-12-26
summary: "improve action=floors with floors_action read|switch (CLI: knotica improve floors, ... floors switch) and the replay as knotica improve floors replay, under the verb's own group. A verdict has one shape in the replay and in the record. The outcome that asks a person to look is doubtful, because a look is already a billed canary evaluation. Every surface that shows a judged candidate adds the same two keys, floors_verdict and refusal_reason, and changes no other key but billed and the scalars of a candidate no evaluation measured. No tool, top-level command, error code or signal is added."
tags: [floors, mcp, cli, dashboard, interface, verdict]
made_by: agent
agent_type: interface-designer
branch: wip-deterministic-floors
pipeline_tier: full
affected_files:
  - src/knotica/core/process_model.py
  - src/knotica/core/capabilities.py
  - src/knotica/core/access.py
  - src/knotica/mcp_server/tool_params.py
  - src/knotica/mcp_server/lane_next.py
  - src/knotica/mcp_server/tools_vault.py
  - src/knotica/mcp_server/tools_source_ingest.py
  - src/knotica/cli/improve.py
  - src/knotica/core/session/bearings.py
  - src/knotica/core/status.py
  - src/knotica/core/overview.py
  - dashboard/src/overview/TopicTable.tsx
  - dashboard/src/lanes/improve/GateStage.tsx
  - dashboard/src/lanes/fill/IngestGateStage.tsx
  - dashboard/src/lanes/fill/SuggestionRow.tsx
  - docs/reference.md
affected_reqs: [REQ-01, REQ-08, REQ-09, REQ-15, REQ-17, REQ-18, REQ-19]
dissent: "The replay should be a leaf of its own, knotica improve replay: one unit, so part one lands and reverts by itself and the approved text stands. Under the group, part one adds a second unit whose bare form says how it is used first and lists verdicts later."
---

## Context

Step 3.1 adds four checks that call no model to the judging of content candidates. A person must be able to replay
them over a vault's history, turn a switch that lets a failed check refuse, and read the recorded verdicts, on the
command line and, but for the replay, through tools. The approved specification left every name to the design and
fixed three limits: no new tool, top-level command or error code; one new unit in part one, which the owner's choice of the replay's name made two; and every field that
`begin` answers today stays.

Three facts of the code bear on the names. The census counts a bare command group as a unit. `loop`'s `mode`
already means `best` or `latest`. In the reference a "look" is a billed evaluation of the canary.

## Decision

1. **One verb, `floors`,** in the `improve` lane at the stage `gate`: `read` of class `read`, `switch` of class
   `instrument` with `mode=dry-run|apply`. On the command line: `knotica improve floors` and
   `knotica improve floors switch --state on|off [--apply]`.
2. **The replay is `knotica improve floors replay`,** a leaf of the verb's own group, with no unit on the tool surface. The owner chose it at the design review of 2026-12-26, against the interface designer's first choice, `knotica improve replay`. In part one the group holds the replay alone and, called bare, only says how it is used.
3. **One verdict shape** in the replay and in the record; each adds its own fields beside it.
4. **The outcomes are `failed`, `doubtful`, `passed` and `not_applicable`.** Every list and count uses them, and the
   read filters by them.
5. **Two additive keys on every surface that shows a judged candidate:** `floors_verdict` and `refusal_reason`. In a
   loop pass the reason stands inside `result`, the object the record shows. `billed` becomes true exactly when an
   evaluation was asked for, and a candidate a floor refused has `null` scalars.
6. **One key, `floors`,** beside `autonomy` on a topic's status and on the overview's row. Counts that cannot be read
   are a state, `unreadable`, and never a number.
7. **Neither action carries `next_stage`:** a switch moves no rail.

## Considered Options

### Where the switch and the read live
- **A verb of their own (chosen).** `goals` is the precedent: a read and a person's act with a preview. One more verb
  in the lane's table.
- **Actions of `loop`, beside `autonomy`.** No new verb, and the two switches would stand together. `loop`'s `mode`
  has other values, so the preview and the apply would need a second name for the same idea.

### Where the replay lives
- **`improve floors replay` (chosen, by the owner).** One noun for three acts, and a name that says which replay it is: the roadmap brings two more, in steps 3.3 and 5.2. The group is a second unit in part one, so the approved text was amended, and its bare form says how it is used first and lists verdicts later.
- **`improve replay`.** One unit, so part one lands and reverts by itself. An unqualified name for the first of three replays.

### The word for the outcome that asks a person to look
- **`doubtful` (chosen).** Says what the check knows. Asks for nothing to be cleared.
- **`look`,** the specification's stand-in. Already a billed act and a field of the canary's preview.
- **`review`,** as in SARIF. Already the name of three human queues.
- **`needs_look`.** Borrows the overview's word for an attention signal, and this outcome raises none.

## Consequences

- Positive: a reader learns one verdict shape and one set of words, whichever surface it asks.
- Positive: an operator can list the doubtful verdicts, which no signal announces.
- Negative: `state` is now shared by two verbs, so the lane keeps its description only while both use one alias.
- Negative: the dashboard's Fill lane must accept `null` scalars in the same part, or its gate card throws.
- Negative: the approved specification says "look" throughout, so its archive needs a line that maps the word.

## Disconfirmation

- **Falsifier:** a client that turns the loop's switch when it was asked for the floors', or the reverse; a person who
  cannot find the replay from the switch's preview; or a reader that takes `doubtful` for a refusal.
- **Steelmanned runner-up:** `improve floors replay`. The three acts share a subject, and a group's `--help` is the
  cheapest documentation there is. It loses to an approved limit, not to a better design, and the switch's
  `condition` names the command to make up for it.
- **Reversal trigger:** a second command about the floors that is neither the read nor the switch. The group is then
  worth its unit, and the replay should move under it with its old name kept for a release.
