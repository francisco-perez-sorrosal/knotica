---
id: dec-165
draft_id: dec-draft-e0a3d579
title: "The daemon and the watcher end at a cycle boundary when their code changed on disk, and the supervisor restarts the daemon"
status: accepted
category: behavioral
date: 2026-12-16
summary: "core/code_freshness.py fingerprints the size and modification time of every .py file of the imported package once at process start; supervise and the watcher probe at the top of each cycle, never inside a tick, and end with exit status 75 after the same differing fingerprint is seen at two cycle tops in a row. launchd's KeepAlive and systemd's Restart=on-failure restart 75 as installed; no os.exec, no template change."
tags: [daemon, service, freshness, supervisor, unattended-writers]
made_by: agent
agent_type: systems-architect
branch: docs-memory-core-roadmap
pipeline_tier: full
affected_files:
  - src/knotica/service/manager.py
  - src/knotica/service/__main__.py
  - src/knotica/cli/loop.py
affected_reqs: [REQ-11]
dissent: "A content hash of the package would restart the daemon only when the code really changed, where a size-and-time fingerprint also restarts it on a mere touch; and acting after one changed cycle would pick up new code a cycle sooner than waiting for two."
---

## Context

The incident's third cause: the daemon kept the code it loaded at start while the editable install's
files moved on. Rule D2 forbids a new child-process module and `os.exec*`.

## Decision

Fingerprint first in `main()` (and at the watcher's entry), before any lazy import; a `FreshnessMonitor`
moves `Current` to `Pending(f)` on a difference and to `Exit` when the same `f` is seen at the next
cycle's top; a failed probe changes nothing. `supervise` returns `CodeChanged`; `main()` logs both
fingerprints and exits 75. The watcher says on standard error that a person starts it again.

## Considered Options

- **Content hash.** Exact; reads every file each cycle.
- **Only the imported modules.** A lazily imported module would load new code into the old process.
- **One cycle.** A checkout in progress would restart it in a loop.
- **Exit 0.** systemd's `Restart=on-failure` would not restart it.

## Consequences

- The daemon runs the code on disk within two cycles of a change, with no person's act; a touch
  without a change restarts it once; a tree that does not import restarts at the supervisor's pace,
  making no commit.
- The first reload onto this build is the owner's act; the MCP server and the dashboard server are
  out of scope.
- Refuted by: the daemon's log showing a commit made more than two cycles after a fingerprint change,
  or more than six restarts in an hour with no change on disk.
