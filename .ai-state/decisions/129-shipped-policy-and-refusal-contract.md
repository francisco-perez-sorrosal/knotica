---
id: dec-129
draft_id: dec-draft-db6e1077
title: The shipped policy grants a person every class and no other kind the instrument; a refusal is ACCESS_DENIED, exit 6, outcome denied
status: accepted
category: behavioral
date: 2026-12-06
summary: One shipped policy, keyed by principal kind (human all five classes; agent, gate and policy all but instrument), is the only policy production code names; the access decision refuses instrument to any non-human kind before it reads the policy, so no policy value can grant it; a refusal is error code ACCESS_DENIED (not retryable) over MCP with telemetry outcome denied, and exit status 6 with one stderr line on the command line; every published tool but home publishes the principal declaration
tags: [capabilities, access, policy, instrument, error-codes, telemetry, principal]
made_by: agent
agent_type: systems-architect
branch: docs/memory-core-roadmap
pipeline_tier: full
affected_files:
  - src/knotica/core/errors.py
  - src/knotica/cli/common.py
  - src/knotica/mcp_server/dispatch_telemetry.py
  - src/knotica/mcp_server/tool_params.py
  - docs/reference.md
affected_reqs: [REQ-09, REQ-10, REQ-12, REQ-13, REQ-14, REQ-15, REQ-16]
---

# The shipped policy grants a person every class and no other kind the instrument; a refusal is ACCESS_DENIED, exit 6, outcome denied

## Context

The roadmap says principals of kind `agent` or `policy` are never granted `instrument`, and its remote-target section says an agent can never hold the instrument capability. The owner answered (2026-12-06): every non-human kind gets every class but `instrument` (Q2 A); the "never" is structural and covers `gate` (Q3 A); only the shipped policy exists and nothing selects another (Q7 A); every published tool but `home` publishes the declaration (Q1 B), extending `dec-125`, which gave it to mutating tools only. Locally the principal is self-declared, so the check guards an honest agent against mistakes and is not a security boundary.

## Decision

- `SHIPPED_POLICY` maps `human` to all five classes and `agent`, `gate`, `policy` to `read`, `write`, `operate`, `admin`. A kind absent from a policy holds nothing. The edges take the policy as a parameter with the shipped one as default; production code passes no other.
- `decide` refuses an unclassified unit, then refuses `instrument` to every kind but `human` whatever the policy lists, then consults the policy. A policy may list the forbidden grant; it never takes effect.
- Over MCP a refusal is an error result with code `ACCESS_DENIED`, `retryable` false, a message naming the tool, the verb and action, the class and the kind, and a fix naming the class needed. The dispatch telemetry gains a sixth closed outcome, `denied`, mapped from `ACCESS_DENIED`.
- On the command line a refusal is one stderr line naming the command (and mode), the class and the kind, nothing on stdout, and exit status 6 (`EXIT_ACCESS_DENIED`).
- The nine tools without the declaration gain `principal_kind`, `principal_id`, `principal_surface` through the shared `tool_params` aliases, whose descriptions already tell a caller to leave them empty to record the owner. Their handlers discard them; the edge reads them.

## Considered Options

### Option 1 — the structural rule in the decision, ahead of the policy (chosen)

Matches the requirement's wording ("even where the policy lists such a grant") and lets a test build such a policy and see it refused.

### Option 2 — a policy listing the grant cannot be constructed

Equally safe; leaves "a policy a test builds" untestable and makes the rule a property of a constructor that a later policy type might not reuse.

### Option 3 — map a refusal to the existing `error` telemetry outcome

No vocabulary change; a refusal becomes indistinguishable from a git failure in the telemetry.

## Consequences

- Positive: the instrument stays out of every non-person's reach by code; refusals are distinguishable by code, exit status and outcome.
- Negative: three closed sets grow by one each (error codes, exit statuses, telemetry outcomes), with their tests; nine tool schemas grow by three optional parameters each.

## Disconfirmation

- **Falsifier (the measurement that refutes this):** a policy value, built in a test, that grants `instrument` to `agent`, `gate` or `policy` and lets one `instrument` unit through; or a refused call recorded in the telemetry as anything but `denied`.
- **Steelmanned runner-up:** least privilege per kind (no `admin` for agents) would keep a worker from changing the owner's vault registry or loop cadence.
- **Reversal trigger:** an agent's `admin` act that harms the owner's configuration, or the authentication step's per-vault grants replacing kind-keyed grants.
