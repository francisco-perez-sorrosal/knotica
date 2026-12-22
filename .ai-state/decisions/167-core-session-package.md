---
id: dec-167
draft_id: dec-draft-30980460
title: "A core/session package assembles begin, the claim and end; the session layer's read answers and the per-run ceilings move into core"
status: accepted
date: 2026-12-18
made_by: agent
agent_type: systems-architect
branch: wip-session-protocol
pipeline_tier: full
category: architectural
summary: "New package src/knotica/core/session/ (work_item, layer_answers, flight, health, recommend, bearings, claim, end) holds the protocol's types and acts; mcp_server and cli are thin adapters. progress_read_answer and hot_read_answer move from mcp_server/tools_dispatch_session.py to core/session/layer_answers.py (td-130 in part), and MAX_TOTAL_TOKENS_PER_RUN and MAX_USD_PER_RUN move to core/run_ceilings.py, which evals/config.py re-exports, so begin reads them on the lean installation."
tags: [session-protocol, core, layering, lean-path]
affected_files:
  - src/knotica/core/session/
  - src/knotica/core/run_ceilings.py
  - src/knotica/evals/config.py
  - src/knotica/mcp_server/tools_dispatch_session.py
affected_reqs: [REQ-01, REQ-02, REQ-06, REQ-07, REQ-08, REQ-09, REQ-10, REQ-11, REQ-22]
dissent: "Extending tools_dispatch_session.py (326 lines) with a session verb keeps the protocol beside the hot layer and the journal and moves nothing; but core could not call the answer builders without importing an adapter, and the evals package's __init__ loads the harness, so reading the ceilings from it would break the lean path. Refuted if begin's answer on the lean installation lacks the ceilings, or if any core/session module imports mcp_server, cli or knotica.evals (an import-linter or a grep in the suite shows it)."
---

## Context

`begin` composes eight bearings from readers spread across `core` and `mcp_server` (the research findings, § 1). Two of them, `progress_read_answer` and `hot_read_answer`, live in `mcp_server/tools_dispatch_session.py`, and the layering rule forbids `core` from importing an adapter (td-130). The two per-run ceilings are module constants of `knotica.evals.config`, and importing them runs `knotica/evals/__init__.py`, which loads the harness: rule D6 forbids that on the lean installation.

## Decision

- **The package.** A package `core/session/` holds:
  - `work_item.py`: `WorkItemName` (a newtype from a smart constructor that applies the journal's alphabet and git's ref rules, plus a case-fold key), `Outcome`, `UncleanCondition` and `CheckId` enums.
  - `layer_answers.py`: the two moved answer builders, unchanged.
  - `flight.py`: open, published and refused work from the three namespaces.
  - `health.py`: the twelve checks.
  - `recommend.py`: a pure function over the bearings and the principal's kind.
  - `bearings.py`: the frozen sum types and the assembler.
  - `claim.py` and `end.py`: the two writes.
- **The adapters.** `mcp_server/tools_dispatch_work_session.py` and `cli/work_session.py` are thin adapters.
- **The ceilings.** They move to `core/run_ceilings.py`, and `evals/config.py` imports them from there, so there is one source.

## Considered Options

### Option 1: this decision
Pros: `core` owns the protocol, the adapters stay thin, and the lean path holds. Cons: a new package row, and two functions move.

### Option 2: the protocol inside `mcp_server/`
Pros: nothing moves. Cons: the CLI would import an MCP module, and core's overview could not count the work in flight without importing an adapter.

## Consequences

The CLI and MCP share one assembler, so their answers cannot drift. `tools_dispatch_session.py` shrinks by the two builders. td-130 stays open for its goals half.

## Disconfirmation

- **Falsifier:** a `core/session` module importing `knotica.mcp_server`, `knotica.cli` or `knotica.evals`; or the lean installation's import test loading an `evals` package.
- **Steelmanned runner-up:** Option 2 keeps the session layer in one file family, as step 2.1 built it. The overview's counts could be a second, smaller reader.
- **Reversal trigger:** if step 3.4's worker needs the protocol in a process without `core`'s store, the assembler's seams must be revisited.
