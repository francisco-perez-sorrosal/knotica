---
id: dec-158
draft_id: dec-draft-1392c2c9
title: "The loop works only on topics a person switched on, read from a per-topic record in the vault; the daemon no longer follows the configured default"
status: accepted
category: architectural
date: 2026-12-16
summary: "A topic's <topic>/.knotica/autonomy.json (schema_version 1, state on|off; anything else reads off) is the only input to which topics unattended loop work may touch. The daemon reads every configured vault's switches each cycle at the default branch's tip and ticks only topics reading on; the watcher checks at every tick; the write path refuses an unattended commit or merge on a topic reading off, under the lock. The configured default no longer chooses loop work."
tags: [autonomy, loop, daemon, service, consent, unattended-writers]
made_by: agent
agent_type: systems-architect
branch: docs-memory-core-roadmap
pipeline_tier: full
affected_files:
  - src/knotica/service/manager.py
  - src/knotica/service/__main__.py
  - src/knotica/cli/loop.py
  - src/knotica/core/transaction.py
  - src/knotica/core/loop.py
  - src/knotica/core/vault_layout.py
affected_reqs: [REQ-01, REQ-03, REQ-04, REQ-05, REQ-15, REQ-26, REQ-27]
dissent: "A vault-root record listing switched-on topics (the set-aside option of U3) is one read per vault and cannot be left behind by a new topic, while per-topic records cost a blob per topic per cycle; refuted for this choice if the per-cycle switch read is measured above 100 ms per vault on AC-15's fixture, or if the owner reports in the falsifier's 14 days that a topic switched on was not worked on."
---

## Context

On 2026-12-16 the owner moved the configured default with the dashboard's make-default control; the
loop daemon, which re-reads the default each cycle and works on every topic of that vault
(`service/manager.py::resolve_watched_topics`), followed within seconds and made 16 unattended commits,
a billed race and a prompt promotion on topics nobody had chosen. The quality bar says anything that
raises autonomy or spend ships disabled and is switched on per topic. The owner decided on two states
(U1), the class `instrument` (U2, its own record) and that the daemon works on switched-on topics in
every configured vault (U12).

This narrows dec-044's clause that the supervised process resolves its topic set from the
configuration each cycle: the set is now the topics switched on, in every configured vault.

## Decision

- One record per topic, `<topic>/.knotica/autonomy.json`, `{"schema_version": 1, "state": "on"|"off"}`,
  parsed once by `core/autonomy.py` into `On | Off(cause)`. No record, `off`, a record that cannot be
  read, and any value this build does not know all read `Off`. Who switched it and when are the
  commit's trailer and date. The merge guard refuses any merge that changes it.
- Read at the default branch's tip, by one batched blob read per vault, never from `config.toml`.
- The daemon's cycle lists every configured vault's topics, keeps those reading `On`, and ticks only
  them; a topic reading `Off` gets no heartbeat, clone, request or commit. The configured default is
  read nowhere in the cycle.
- The command-line watcher reads the switch before it starts and at every tick, and ends with a
  non-zero status on `Off`. The one-pass acts that run as their caller are not gated.
- Under the lock, the write path refuses an unattended commit (surface `loop`) naming a topic reading
  `Off`, and an unattended merge from a span that names one (`ACCESS_DENIED`), so a switch-off stops a
  pass already in flight at its next commit.

## Considered Options

- **One root record listing topics.** One read; but switching one topic rewrites every topic's entry
  (the whole-file hazard this step closes), and a removed topic leaves a stale entry.
- **A table in `config.toml`.** Smallest code; breaks rules D1 and D9 (no history, does not travel to
  stage 6), and its writer is `admin`, which agents hold.
- **Keep following the default, and require the switch too.** A topic switched on in another vault
  silently idles; the make-default control stays a lever on what bills.
- **Per-topic record, every configured vault (chosen).**

## Consequences

- Positive: moving the default starts and stops no loop work; the switch has a history; a value step
  4.1 adds reads `Off` in an older build.
- Negative: `decision-making`'s loop idles on the new build until the owner's migration act (REQ-26);
  one daemon may run passes on several vaults once a person switches topics on in more than one; the
  make-default control's words change (step 1.6's REQ-14 and REQ-20 are superseded in part).
- `DESIGN.md` § 7 moves: the merge guard's protected list gains `autonomy.json`; the daemon's topic set
  is the switched-on topics of every configured vault. The stateless-server invariant is unchanged:
  the switch is a commit in the vault.
- Builds older than this step read no switch; against them the remedies are detection, the repair
  and the owner's reload.

## Disconfirmation

- **Falsifier.** Any commit naming the surface `loop` on a default branch for a topic whose
  `autonomy.json` read `off` at that commit, made by a build of this step, in the falsifier's window
  (counted by `unattended_commits`); or a topic switched on that the daemon did not work on.
- **Steelmanned runner-up.** A root list is the cheaper read and the simpler mental model ("this file
  is what the loop may touch"), and a topic created later cannot carry a stale record; its
  whole-file rewrite is safe once records keep unknown fields (dec in this step on rewrites).
- **Reversal trigger.** The per-cycle switch reads become a measurable cost (above 100 ms per vault),
  or step 4.1's levels need a per-vault policy that a per-topic record cannot express.
