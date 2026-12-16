---
id: dec-125
draft_id: dec-draft-e7eec6f8
title: Callers declare a principal per call; undeclared calls default to the owner, a scheduled loop to the loop policy
status: accepted
category: behavioral
date: 2026-12-06
summary: MCP mutating tools take principal_kind, principal_id and principal_surface (empty means not given) and the CLI takes --principal-kind and --principal-id; an undeclared call on cli, mcp or dashboard records human/owner, a scheduled loop pass records policy/loop, gates declare themselves; locally the principal is self-declared, including the dashboard's surface
tags: [principal, mcp-surface, cli, dashboard, defaults, self-declared]
made_by: agent
agent_type: systems-architect
branch: docs/memory-core-roadmap
pipeline_tier: standard
affected_files:
  - src/knotica/mcp_server/tool_params.py
  - src/knotica/mcp_server/vault_ctx.py
  - src/knotica/cli/common.py
  - dashboard/src/
affected_reqs: [REQ-03, REQ-04, REQ-05, REQ-07]
---

# Callers declare a principal per call; undeclared calls default to the owner, a scheduled loop to the loop policy

## Context

Locally, nothing authenticates a caller; that is the authentication step's job. The surface is known for the CLI and the scheduled loop. For MCP, a dashboard action and an agent's call arrive on the same tools: the dashboard is an MCP client over the MCP-App bridge or HTTP. The owner chose (2026-12-05) to default undeclared calls to `human`/`owner` on `cli`, `mcp` and `dashboard`, so that a missing declaration can only raise the human count, never hide a person's decision.

## Decision

- **MCP:** every mutating tool and lane action takes `principal_kind`, `principal_id` and `principal_surface`, all `str` and defaulting to `""`, which means "not given".
  - The kinds are advertised as an advisory enum through one `tool_params` alias.
  - The schema stays `str`, so a bad value reaches knotica's own validator and returns the house `INVALID_ARGUMENT` envelope naming it.
  - `principal_surface` accepts `""` or `mcp` (both meaning `mcp`) and `dashboard`.
- **CLI:** `--principal-kind` and `--principal-id` on `common_parent()`. An invalid value exits with `EXIT_MISUSE`, naming the value on stderr.
- **Defaults:**
  - undeclared → `human`/`owner`;
  - `human` with no id → `owner`;
  - `agent`, `gate` or `policy` with no id → refused;
  - an id with no kind → refused.
- **The loop:** a scheduled pass (the service daemon or a watch run) records `policy`/`loop`/`loop`; a single pass records its caller's principal.
- **The dashboard:** adds `principal_surface="dashboard"` on every call it sends, read calls included, so no list of mutating tools has to be kept in step with the server; a tool that takes no declaration ignores the argument. Its surface is self-declared, like the kind and the id.
- **Leave it empty unless told to (owner addition, 2026-12-06):**
  - The shared MCP parameter description and the CLI flag help tell a caller to leave the declaration empty unless it was explicitly told to declare who is acting, and say that empty records the owner.
  - The falsifier measurement checks that an owner-steered session left every declaration empty. This guards against a model filling in `agent` unprompted, which would record an owner-steered session as an agent's and undercount touches.

**Activation:** no. The defaults were decided by the owner. The open choices were the parameter shape and the dashboard mechanism.

## Considered Options

### One encoded parameter `principal="kind:id"`

One parameter instead of three. It is a mini-language the model must learn, and the schema cannot advertise the kinds. Rejected.

### Distinguish the dashboard by transport (HTTP route) or MCP `_meta`

A transport marker misses the MCP-App mount, which goes through the host's bridge. Whether the host forwards `_meta` is not guaranteed. Rejected.

### Default undeclared MCP calls to `agent` with the client's self-reported name

This matches the owner's example shape. But an owner-steered session that forgets to declare would read as a worker, biasing the metric in the flattering direction. It also needs per-connection handshake data that a stateless HTTP transport does not keep. Rejected by the owner.

## Consequences

- **Positive:**
  - No session state.
  - One validator per surface.
  - Errors are the house envelope and exit codes.
  - The conservative bias protects the headline metric.
- **Negative:**
  - Three more optional parameters on every mutating tool schema (token cost).
  - Workers must remember to declare `agent`, or they are overcounted as human.
  - The dashboard's surface is only as trustworthy as any self-declaration, until principals are authenticated.
