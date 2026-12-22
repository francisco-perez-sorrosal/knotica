---
id: dec-150
draft_id: dec-draft-f430e977
title: "Goals, hot layer and progress journal are three lane-only verbs of improve, with one pass-rate shape and a quoted, budgeted session-start print"
status: accepted
category: architectural
date: 2026-12-16
summary: "Step 2.1's surfaces: verbs goals (read, charter, check), hot (read, write) and progress (read, append) join the improve lane with no flat tool and no new stage. Goal ids are server-minted and bind their question, their one to eight must-cite keys and their sealed sibling forever; the list order is priority and retirement is explicit. The billed check is two-phase with a nonce per goal, answers the sibling at a goal's first close, and records its verdict as the gate. One closed GoalsSummary union carries the pass rate on the status summary row, the overview row and the goals read. The hot layer is refused over 2,048 bytes at write; the session-start print stays within 4,096 bytes and quotes every content line as data."
tags: [mcp, cli, dashboard, goals, hot-layer, progress, session-start, control-center, interface]
made_by: agent
agent_type: interface-designer
branch: docs-memory-core-roadmap
pipeline_tier: full
affected_files:
  - src/knotica/core/hot_layer.py
  - src/knotica/core/hot_print.py
  - src/knotica/core/operations/hot_write.py
  - src/knotica/mcp_server/tools_dispatch_goals.py
  - src/knotica/mcp_server/tools_goal_check.py
  - src/knotica/mcp_server/tools_dispatch_session.py
  - src/knotica/cli/goals.py
  - src/knotica/cli/session_layer.py
  - src/knotica/core/process_model.py
  - src/knotica/core/capabilities.py
  - src/knotica/core/errors.py
  - src/knotica/core/status.py
  - src/knotica/core/overview.py
  - src/knotica/core/overview_read.py
  - src/knotica/mcp_server/tools_dispatch_improve.py
  - src/knotica/mcp_server/tools_dispatch_lane_common.py
  - src/knotica/cli/improve.py
  - src/knotica/cli/status.py
  - src/knotica/cli/overview.py
  - dashboard/src/overview/TopicTable.tsx
  - dashboard/src/overview/overviewWords.ts
  - dashboard/src/lanes/improve/ObserveStage.tsx
supersedes: null
re_affirms: null
dissent: "Session bookkeeping (hot layer, progress journal) is not measured, so placing it in the measured lane stretches the Home / Tend / Improve discriminator; a dedicated session verb or a third verb classification would say what it is. One vault-level hot layer was also set aside (a vault of many topics would share one cap). Refuted by the Falsifier below: models failing to find these actions under improve, the print cut on most sessions, or hot-layer writes refused for size more than twice in a month."
---

## Context

Roadmap step 2.1 adds a per-topic goal list closed only by a deterministic check through the real
`query` path, a capped hot layer printed at session start, a per-session progress journal, and a
client-driven charter that writes the topic's self-description with its approved goals. The owner
decided at intake (2026-12-16) that the hot layer is never on the answer path and needs no gate,
that a goal closes only by the check (recorded as the gate), and that the falsifier reads pre-canary
goals. The existing surface has 21 MCP registrations (ceiling 22), six lane dispatchers generated
from the process model, a two-phase nonce seam keyed per kind and topic, a session-start hook pinned
to one `status --nudge` call, and a control center whose topic rows are projections of one status
payload. Every capability needs a tool route (rule D7) and every billed unit a preview (O-18).

## Decision

1. Three lane-only verbs join `improve`: `goals` (actions `read`, `charter`, `check`), `hot`
   (`read`, `write`) and `progress` (`read`, `append`). Membership only: no flat tool, no new lane,
   no new stage. Mutating actions take `mode=dry-run|apply`, default `dry-run`.
2. Goal ids (`g-001`) are minted by the server and never reused; an id binds its `question`, its
   `must_cite` (1 to 8 exact keys, any one satisfying) and its `sibling` forever; the order of the
   approved list is the priority; a current goal must appear in the new list or in an explicit
   `retire` list. No act but the check changes `passes`, in either direction.
3. `goals action=check` handles one goal per call and is two-phase: the nonce is keyed per goal, its
   preview states model, runner, the number of queries (two at a goal's first possible close, when
   its sealed sibling is answered too) and the estimate, and phase 2 refuses to spend if the goal was
   retired or checked since the preview. The verdict is one commit recorded as `gate` /
   `goal-check`; the caller is returned as `requested_by`; `effect` names whether the goal closed,
   reopened, stayed as it was, or was not recorded because it moved while the check asked.
4. One closed union, `GoalsSummary` (`absent | none_approved | counted | unreadable`), carries the
   pass rate on the `wiki_status` summary row, the overview row and `goals action=read`. It is not an
   attention signal; `unreadable` means malformed or failed to read, while a record a newer build
   wrote is read for its known fields and refused for writing. The error enum gains `GOAL_NOT_FOUND`.
5. The hot layer is refused over 2,048 UTF-8 bytes at write, reporting the measured size; a soft
   level of 1,536 is reported as data; every reader cuts at the cap. As a component (merged here
   from the systems-architect's hot-layer draft rather than duplicated): one `HOT.md` per topic in
   its machine folder, never read by `query`, search, evaluation, compile, lint or the loop's wake;
   a two-key stamp (`written_at`, `written_by`) before the body, which the cap does not count;
   `core/hot_layer.py` (cap, measure, cut, stamp, read), `core/hot_print.py` (the session-start
   section, pure renderer plus a guarded gather) and `core/operations/hot_write.py` (one `hot-write`
   commit, a person's decision when a person writes, class `write`, no gate, refused off the
   default branch). The print reads the configured default vault's layers in-process inside the one
   `status --nudge` call.
6. The session-start print is the last section of the one `status --nudge` output, whose whole size
   stays within 4,096 bytes; topics share the remainder equally; every content line is prefixed
   `> ` under a header that calls it data, not instructions; an unreadable layer prints one line and
   any other failure omits the section only.
7. The charter dry-run always returns the drafting rules and a closed list of problems, so a
   tools-only client can run the charter step without the slash command; `/knotica:charter` is the
   owner's guided route.
8. The command line mirrors the nouns: `improve goals` and `improve goals check` (preview, then
   `--confirm-usd` with a spend cap, `--failing` for a bulk run of single verdicts), `improve hot` and
   `improve hot write --from`, `improve progress`; `--vault NAME` on all of them; no new exit code.

The full contract is the interface design of the step's pipeline (Public Contract section), carried
into `docs/reference.md` when the step lands.

## Considered Options

- **Placement.** (a) Lane-only verbs in `improve` (chosen). (b) A flat `session` tool for the hot
  layer and journal: takes the last slot under the 22-tool ceiling for bookkeeping. (c) A seventh
  lane: breaks the six-lane declaration for three verbs.
- **Goal identity.** (a) Immutable ids, explicit retirement (chosen). (b) Editable goals with a
  revision and `passes` reset on edit: a change of `passes` outside the check. (c) An integer
  priority: ties and range errors that list order cannot have.
- **Hot-layer cap.** (a) Refuse at write (chosen; Letta's behaviour). (b) Truncate at read with a
  write-time nag (Claude Code's memory index): silently drops the tail every session reads.
- **Session-start budget.** (a) One total for the whole print, equal shares (chosen). (b) First
  come in topic order: later topics vanish. (c) A hot-only budget: the whole print is unbounded.
- **Hot-layer scope.** (a) Per topic, as step 2.2's per-topic bearings read it (chosen). (b) One
  vault-level layer: fits "the hook knows no topic", but a vault of many topics shares one cap.
  (c) Every configured vault's layers in the print: shows the evidence base now, but prints other
  projects' layers into every session.

## Consequences

- No flat-tool, stage or mirror change; the capability census grows by seven MCP units and five
  command-line units; `GOAL_NOT_FOUND` joins the error enum and its default fix.
- The `improve` lane description must name the billed `goals_action=check` in full, like the
  existing billed actions.
- The dashboard gains a `goals` column on the overview and a read-only GOALS card in Observe; the
  committed artifact is rebuilt in the same range.
- The hook's contract (one call, exit 0, prints nothing when nothing to say) is unchanged; its
  output grows by at most the budget, in every session where the default vault has hot layers.

## Disconfirmation

- **Falsifier.** Over the first sessions that use the harness on the evidence base: a model
  repeatedly fails to find the goal, hot or progress actions under `improve` (wrong lane called,
  `INVALID_ARGUMENT` on the action, or the session never reads the hot layer it was told about), or
  the session-start print is cut on most sessions. Either means the placement or the budget is wrong.
  For the hot layer as a component: writes refused for size more than twice in the first month of
  use on the evidence base (the cap is too small), or the hook's warm path exceeding its pinned
  bound with layers present (the print costs the nudge it rides on).
- **Steelmanned runner-up.** One `session` verb (hot, progress, later `begin`/`end`) classified by a
  third verb kind for mutating cross-lane bookkeeping: it names what the files are, keeps the
  measured lane for measured things, and gives step 2.2 a ready home.
- **Reversal trigger.** Step 2.2 finds that `begin`/`end` belong outside `improve`, or a fourth
  session file appears; then move `hot` and `progress` with them under one session verb.
