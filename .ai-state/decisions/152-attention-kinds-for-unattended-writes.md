---
id: dec-152
draft_id: dec-draft-1e4e4f75
title: "Two attention kinds, instrument_changed and unattended_commits, and the tend lane join the one attention rule, decided from a fixed number of history reads per vault"
status: accepted
category: behavioral
date: 2026-12-16
summary: "The attention rule gains instrument_changed (blocked, improve) and unattended_commits (waiting, tend), appended after the nine; Lane gains tend. core/unattended_read.py reads a vault's history at most eight git processes per call (the overview's one log, now keeping full paths and shared with last activity; the upstream; the unpushed list; one batched blob read) and core/unattended_facts.py decides both per topic, purely."
tags: [attention, history, detection, overview, unattended-writers]
made_by: agent
agent_type: systems-architect
branch: docs-memory-core-roadmap
pipeline_tier: full
affected_files:
  - src/knotica/core/attention_signals.py
  - src/knotica/core/status_attention.py
  - src/knotica/core/overview_read.py
  - src/knotica/core/vcs_history.py
  - src/knotica/cli/status.py
affected_reqs: [REQ-12, REQ-13, REQ-14, REQ-16]
dissent: "A vault-level facts object would state a vault-wide fact once instead of on every topic it touches, at the cost of a new shape across the overview, the status view, the nudge and the dashboard; per-topic rows leave a commit that touches only root files counted nowhere."
---

## Context

What still gets through prevention (an older build, a hand commit) must be named where a person
already looks (dec-143's one rule, read by the overview, the attention view, the Home lane and the
nudge) without breaking the overview's 3-second bound. dec-145 already reads the default branch's
history once per vault for last activity.

## Decision

- Per topic: `instrument_changed` counts the parts of REQ-12 that hold (the loop state against the
  reference a person last set, the golden set's and the canary folder's newest commit by paths and
  trailers alone); `unattended_commits` counts the topic's flagged unpushed commits. Both per topic
  (U9), `tend` joining the lane values.
- One read set per vault per call: `history_rows` (the log dec-145 makes, keeping full paths, in topo
  order; last activity derives its rows from it), `rev-parse` of the upstream, `rev-list` of the
  unpushed, one `cat-file --batch` for the switch at the tip and at unattended commits and the
  reference loop states. No canary blob is requested.
- `AttentionFacts` gains two required fields; every surface reads the rule's rows.

## Considered Options

- **Per topic, per part reads.** Grow with topics against the bound.
- **A vault-level facts object.** A new shape across every surface.

## Consequences

- At most eight git processes per vault whatever its topics or commits; measured on AC-15's fixture.
- A commit touching only root files counts on no topic (stated limit).
- Refuted by: the overview above 3 seconds on REQ-16's fixture; or the falsifier's second question
  answered yes.
