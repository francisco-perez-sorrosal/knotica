---
id: dec-188
draft_id: dec-draft-32c20ddc
title: "A running server names the build it loaded at start, in the handshake, the vault status and each result's metadata"
status: accepted
category: behavioral
date: 2026-12-25
summary: "Every knotica server takes its installed version and the time once, when its process loads the package, and never reads them again. The handshake names the version (the SDK's own was reported before), vault action=status answers both in a server block, and every tool result carries both in its protocol metadata under knotica/server, beside the payload. The dashboard shows the version from that metadata, with no call of its own."
tags: [mcp-surface, dashboard, version, restart, metadata]
made_by: agent
agent_type: coordinator
branch: docs-memory-core-roadmap
pipeline_tier: lightweight
affected_files:
  - src/knotica/mcp_server/running_build.py
  - src/knotica/mcp_server/server.py
  - src/knotica/mcp_server/envelope.py
  - src/knotica/mcp_server/tools_dispatch_vault.py
  - dashboard/src/serverBuild.ts
  - dashboard/src/BuildBadge.tsx
  - dashboard/src/toolClient.ts
  - docs/reference.md
  - docs/dashboard.md
dissent: "The version is a coarse signal: a development checkout keeps one version between releases, so two servers on different commits both say the same number and only the start time tells them apart, and a reader has to know when the merge happened. A host that drops a result's metadata shows no version in the dashboard and says nothing about why. Refuted if, after the next three releases, every server found on old code was found from its own surfaces and not from a process listing."
---

## Context

A running server keeps the code it loaded when its process started. A release, an upgrade in place or a checkout that moves on leaves it on the old code until someone restarts it. On this project that was found on 2026-12-23, 12-24 and 12-25, each time by listing processes with their start times: no surface of a server said which build it held.

Two surfaces were wrong and one was empty:

- The handshake's `serverInfo.version` was the MCP SDK's version (`1.28.1`). `FastMCP` takes no version, and the low-level server it wraps reports the SDK's own when it holds none.
- The dashboard showed no version.
- No tool answered it. Only `knotica --version`, in a terminal, did, and that reads the installation, not a running process.

## Decision

1. **Taken once, at load.** `mcp_server/running_build.py` holds `RUNNING_BUILD`: the installed version and the time (ISO 8601, UTC, to the second), both read when the module is first imported and never again. Reading the installed version at each call would name what is installed now, which after an upgrade in place is the opposite of what runs.
2. **The handshake names knotica's version.** `server.py` sets it on the SDK's inner server. That attribute is private and the lean launch resolves the SDK afresh, so the setter does nothing when the attribute is gone and the server still starts.
3. **`vault action=status` answers `server`** (`version`, `started_at`): the place an agent or a person asks.
4. **Every tool result carries both in its protocol metadata**, key `knotica/server`, on a success and on a refusal. `envelope.py` builds every result in two constructors, so two lines cover the surface.
5. **The dashboard reads the metadata** at its one client seam and shows the version beside the brand on both levels, the start time one hover away.

## Considered Options

- **A `server` field in each read's payload.** Rejected: the overview's payload is the same object the command line prints with `--json`, and a server field would break that equality; on every other read it would cost each model client tokens for a fact it rarely needs.
- **A call of its own from the dashboard, repeated on a timer.** Rejected: the overview level is held to one read and no status poll, by a test that says so, and a timer would show a restart up to a minute late.
- **Writing the version into the page when it is served.** Rejected: an open page would keep the old server's version after a restart until it is reloaded, which is the case the display is for.
- **Comparing the loaded version with the installed one and saying "restart needed".** Not built: it works for an upgrade in place and stays silent for the plugin's server, whose every version lives in its own directory, so it would give a false all-clear there.

## Consequences

- A person sees the version in the dashboard and an agent reads it from `vault action=status`; a stale server is told from its own answer.
- The metadata key is a wire contract: a client may come to depend on it. It is documented in the reference and pinned by tests on both sides.
- After a release, a server that was not restarted keeps showing the old version. That is the intended reading, and it is new: before, nothing showed.
- The loop daemon restarts on a change of the package's Python files, and a release's commit changes none, so the daemon keeps the previous version until it is restarted by hand.
- A host that does not pass `_meta` on to an MCP App shows no version there. Whether Claude Desktop passes it on is not yet checked.

## Disconfirmation

- **Falsifier:** a server found on old code whose own surfaces named the current version, or a tool result with no `knotica/server` entry.
- **Steelmanned runner-up:** the payload field. It is visible to every client with no knowledge of `_meta`, and a model reads it without being told where to look. It lost on the overview's equality with the command line and on the cost to every read.
- **Reversal trigger:** a host in common use that drops `_meta` for MCP Apps, which would leave its users with no version in the dashboard.
