---
id: dec-166
draft_id: dec-draft-254f5863
title: "The session protocol is one improve-lane verb, session, whose begin answers the recommendation first and eight stated bearings"
status: accepted
category: architectural
date: 2026-12-18
summary: "begin, the claim and end are improve action=session with session_action begin|claim|end (CLI: knotica improve session, ... claim, ... end; plugin: /knotica:begin, /knotica:end). The claim's branch is answered as candidate, the write_page parameter it feeds; end takes claim_outcome publish|keep_open with no default. begin answers {topic, recommendation, bearings} with the eight bearings in a fixed order, each with a closed state, bounded lists with has_more, a budget of state not_tracked whose ceilings list step 3.3 extends additively, and no next_stage. Two error codes: CLAIM_HELD, UNCLEAN_EXIT; the unclean list's structure is the dry run's answer."
tags: [session-protocol, mcp, cli, plugin, interface, error-codes]
made_by: agent
agent_type: interface-designer
branch: wip-session-protocol
pipeline_tier: full
affected_files:
  - src/knotica/core/process_model.py
  - src/knotica/core/capabilities.py
  - src/knotica/core/errors.py
  - src/knotica/mcp_server/tool_params.py
  - src/knotica/mcp_server/lane_next.py
  - src/knotica/core/operations/candidate_scope.py
  - dashboard/src/overview/TopicTable.tsx
  - docs/reference.md
affected_reqs: [REQ-01, REQ-07, REQ-10, REQ-13, REQ-15, REQ-16, REQ-20, REQ-21]
dissent: "Three verbs named begin, claim and end would match the roadmap's words on every surface, give the terminal a visible begin, and avoid reusing 'session', which already names ingest sessions on the same server."
---

## Context

Step 2.2 adds three acts with no new published tool, no top-level command, no lane stage, six census
units (two read, four write) and at most two error codes. A lane verb's own description reaches no
model: the lane publishes one narration line per verb and a pooled parameter schema, in which a name
two verbs annotate differently loses its description. `begin`'s answer is read at the start of every
session and step 3.3 must later fill its budget without renaming anything.

## Decision

- One verb `session` on `improve`/`observe` beside `hot` and `progress`, `session_action` ∈ `begin`,
  `claim`, `end`; CLI `knotica improve session` (begin, the bare group, as `improve hot` reads),
  `... session claim`, `... session end`. Plugin commands `/knotica:begin`, `/knotica:end`.
- The claim's branch is answered as `candidate`; published and refused work as `branch`.
- `end`'s outcome argument is `claim_outcome` (`publish` | `keep_open`), no default.
- `begin` answers `recommendation` first (a union on `kind`: `open_claim`, `check`, `goal`, `gap`,
  `nothing`; with `judged_for` and `why`), then `bearings` with exactly eight keys in the order
  `work_in_flight`, `health`, `goals`, `gaps`, `hot`, `progress`, `commits`, `budget`, each with a
  closed `state`. It carries no `next_stage`.
- `budget` is `{state: not_tracked, note, ceilings: [{scope: evaluation_run, max_tokens, max_usd}]}`;
  later states add entries and fields, never rename.
- New codes `CLAIM_HELD` and `UNCLEAN_EXIT`; the envelope gains no field. The overview row gains
  `work_in_flight: {open_claims, awaiting_gate, awaiting_rework}`.

## Considered Options

### One verb `session` with `session_action` (chosen)

Pros: one routing line; step 2.1's `<verb>_action` shape; the census's six units fall out as three
actions and three parsers. Cons: "session" also names ingest sessions; the terminal's begin is the
bare group.

### Three verbs `begin`, `claim`, `end`

Pros: the roadmap's words verbatim; a visible `knotica improve begin`. Cons: three lines among
sixteen in `improve`'s list, `end` ambiguous alone; three verbs to keep in `lane_next`'s partition.

### Actions on `progress`

Pros: no new verb. Cons: a branch act and a bearings read filed under the journal; `progress`'s
reads and answers must not change (REQ-22).

### `begin` answer: bearings flat at top level, recommendation last

Pros: shorter paths. Cons: "exactly eight bearings, never a missing field" is no longer one key's
shape; the action to take sits after up to 48 KB of context.

## Consequences

- One routing line in `improve`'s action list; the shared `work_item`, `entry_title`, `entry_body`
  and `candidate` descriptions widen (text only) so the lane keeps them.
- `lane_next` needs an action-level exception for `begin` alone.
- Typical `begin` answer about 4k tokens, about 14k at the specification's bounds.

## Disconfirmation

- **Falsifier**: models routinely misroute between `improve action=session` and `fill
  action=session_status`, or call `begin` and then act on something other than the recommendation
  because the answer's order or shape misled them (seen in the dispatch telemetry's rejected actions
  or in the falsifier's "Needed beyond the bearings:" lines naming bearing fields already present).
- **Steelmanned runner-up**: three verbs `begin`, `claim`, `end`: the roadmap's names verbatim on
  every surface, a visible `knotica improve begin`, no overloaded "session". It loses on cohesion
  (three lines among sixteen, `end` ambiguous alone) and departs from step 2.1's `<verb>_action` shape.
- **Reversal trigger**: step 3.4's worker or the first ten counted sessions show the misrouting
  above, or step 3.3 cannot add its tracked budget without renaming a field of this answer.

## Amendment (2026-12-18, during the build): the overview's row when the branches cannot be read

The decision above gives the overview row three integers and says nothing of a vault whose
branches cannot be read; the interface design said such a topic "is a hole, as every other git
failure makes it". Two facts found while building the row correct that.

- The landed overview does not make a topic a hole when the vault's git fails. It leaves the times
  unavailable and every topic `off`, and still reads each topic from its files (four landed tests
  pin it). A hole for the new field would take that away.
- The overview's git cost may not grow with a vault's topics (a landed test compares two topics
  with twenty), so the three numbers cannot be read per topic.

Amended: the overview reads the work in flight of all a vault's topics once, beside its history,
at a git cost that does not grow with the topics or the branches. A read row carries
`work_in_flight: {open_claims, awaiting_gate, awaiting_rework}`, or `work_in_flight: null` when
the vault's branches could not be read; nothing else about the row changes in that case. The
command prints no "in flight" line for `null`, and the dashboard shows a muted dash, as it does
for a server that predates the field.

The runner-up, a hole, has one thing for it: a reader never sees a row that looks whole and is
not. It loses because the row already carries one field of that kind (`last_activity`, with its
own unavailable state), and because it would hide the score, the band and the signals of every
topic for the sake of three counts.
