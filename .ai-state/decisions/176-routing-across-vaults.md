---
id: dec-176
draft_id: dec-draft-dbe27618
title: "The server's instructions route across vaults with one static text"
status: accepted
category: behavioral
date: 2026-12-19
summary: "The detection sentence of the server's instructions now says: knotica may hold several vaults; before opening any vault for a question, call vault action=coverage; never answer an uncovered question as if covered, offer its ready gap report and file it only on the user's go-ahead; with no catalog built, call wiki_status(view='scope'). One static text, built with no configuration read."
tags: [routing, instructions, server]
made_by: agent
agent_type: systems-architect
branch: wip-vault-catalog
pipeline_tier: full
affected_files:
  - src/knotica/mcp_server/server.py
  - tests/test_server_instructions.py
affected_reqs: []
dissent: "Two texts chosen by whether a catalog exists would be shorter for each machine; they need a configuration read at server construction, which a landed test forbids, and go stale when a catalog is created mid-session."
---

## Context

The step's See: an agent names the right vault before opening any, and a question nothing covers comes back as a gap. The instructions are one of exactly two places routing prose lives.

## Decision

The interface's C12 text, with the command named knotica vault; every landed assertion of tests/test_server_instructions.py still holds.

## Considered Options

### One static text (chosen)

Correct on every machine and at every moment.

### A text per machine state

Needs a configuration read at construction.

## Consequences

Positive: no construction-time read. Negative: about 110 words where the base has 60.

## Disconfirmation

- **Falsifier.** Refuted if, in the AC-48 reading, the client asked the owner's questions opens a vault or answers before calling vault action=coverage.
- **Steelmanned runner-up.** Leave the instructions as they are and rely on vault's description alone; shorter, and a model reads a tool's description; it loses because the instructions are where a skill-less client learns to route.
- **Reversal trigger.** Clients ignore the longer sentence, or a later step moves routing prose into a lane.
