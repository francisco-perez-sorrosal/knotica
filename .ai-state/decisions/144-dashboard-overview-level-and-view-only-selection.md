---
id: dec-144
draft_id: dec-draft-f65cde7b
title: "The dashboard gains an overview level declared in its routing module, the vault level is split out of App.tsx, and only the make-default control calls use"
status: accepted
category: architectural
date: 2026-12-14
summary: "A Level sum (overview | vault) is parsed once from the address in paneRouting.ts; core/process_model.py and processModel.ts are untouched. App.tsx becomes the shell (client, theme, address, level switch); VaultLevel.tsx, split out first, keeps the chrome, the 2-second poll and the lanes; dashboard/src/overview/ holds the view, its read schedule (at most once per 10 s, never in flight, paused when hidden), its words, the make-default control and its client group, to which vaultUse and vaultCreate move (make_default always false); createTopic moves to the learn group with vault required. The default-follow effect and the switcher's use call are removed."
tags: [dashboard, overview, control-center, routing, vault, make-default]
made_by: agent
agent_type: systems-architect
branch: wip/control-center
pipeline_tier: full
affected_files:
  - dashboard/src/App.tsx
  - dashboard/src/VaultLevel.tsx
  - dashboard/src/paneRouting.ts
  - dashboard/src/toolClient.ts
  - dashboard/src/overview/OverviewView.tsx
  - dashboard/src/overview/MakeDefaultControl.tsx
  - dashboard/src/overview/client.ts
  - dashboard/src/overview/overviewSchedule.ts
  - dashboard/src/CreateDrawer.tsx
  - dashboard/src/lanes/learn/client.ts
  - dashboard/src/lanes/HandoffStage.tsx
affected_reqs: [REQ-15, REQ-16, REQ-17, REQ-19, REQ-24]
supersedes: null
re_affirms: null
dissent: "Declaring the level in the process model would give one server-side name that step 6.7's hosted catalog app could also project, instead of a later migration; the chosen routing-level Level costs a prerequisite move of about 550 lines and moved census fixtures."
---

## Context

The dashboard's first level is a vault; `App.tsx` (751 of 800 lines) owns the mount, the address, a 2-second poll started at boot, the chrome and the lanes. Selecting a vault calls `use` (which the billed loop follows), an effect follows a default changed elsewhere, a KB is created as the default and a topic in the default vault. The owner decided selection is view only, with one separate make-default control on the overview (choice 5 B). The overview must make no call but its own read, and `toolClient.ts` is at 399 of a tested 400 lines.

## Decision

- `paneRouting.ts` declares `Level = { kind: "overview" } | { kind: "vault"; vault; topic; anchor }` and parses it once from the address: no vault, topic, lane, pane or focus is the overview. Nothing is added to `core/process_model.py` (the overview is an action of `vault`, already `infrastructure`), so `processModel.ts` is not regenerated (owner's choice D1, A recommended).
- Prerequisite: `VaultLevel.tsx` takes the chrome, the poll (now started by its own effect) and the lanes out of `App.tsx`, behaviour unchanged. Then `App.tsx` switches on the `Level`.
- `dashboard/src/overview/`: `OverviewView`, `overviewSchedule.ts` (a pure function of the last settled read, in-flight and visibility), `overviewWords.ts` (an unknown value shown as itself), `MakeDefaultControl` (the only importer of `vaultUse`; outcome from its call's answer; the mark from the next overview read), `types.ts`, `client.ts` (`vaultOverview`, `vaultUse`, `vaultCreate` with no `make_default`).
- `createTopic(topic, vault, description?)` moves to the learn group with `vault` required; the handoff line names the vault shown; the Home lane shows the human-touch metric from the `attention` view it already reads.

**Activation:** no. The owner fixed the behaviour; the boundaries follow the file ceilings and the existing group pattern.

## Considered Options

### Option 1: a routing-level `Level`, a split shell, a configuration client group (chosen)

Pros: the overview's single-call rule holds because the vault level's poll is not mounted; two of REQ-17's guarantees hold by type (no `make_default`, `vault` required); `toolClient.ts` gains room. Cons: a prerequisite move of about 550 lines; census fixtures move.

### Option 2: a `LEVELS` declaration in `core/process_model.py`

Pros: one declaration projected everywhere. Cons: its one reader is the dashboard's switch; the generated mirror, the generator and the served view change for nothing a server reads.

### Option 3: the overview inside `App.tsx`, the poll guarded by a flag

Cons: no room under 800 lines; a flag is a correlated state the type above removes.

## Consequences

- `App.tsx` falls to about 210 lines; `toolClient.ts` to about 355.
- The default is moved from the dashboard only by the make-default control; every other selection path calls nothing on `vault`.

## Disconfirmation

- **Falsifier.** Under a fake clock the overview makes a call other than `overview` without an act on the control, or two at once, or one sooner than 10 seconds after the last; or any selection path, by pointer, keyboard, address or the chrome's switcher, calls `use`.
- **Steelmanned runner-up.** Declare the level in the process model: step 6.7's hosted catalog app opens on this view, and a server-side name for it then would be one declaration both apps project, instead of a later migration.
- **Reversal trigger.** A server surface (a served view, the CLI's help, the hosted app) needs to name the level: move the declaration to `core/process_model.py` then.
