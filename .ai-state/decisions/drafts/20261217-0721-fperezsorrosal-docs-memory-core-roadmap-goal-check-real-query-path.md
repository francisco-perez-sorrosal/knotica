---
id: dec-draft-25fa753d
title: "A goal check answers through query's own path and decides by exact citation keys, with no judge"
status: proposed
category: architectural
date: 2026-12-16
summary: "core/goals/check.py asks a goal's question through query_engine.answer_question with the runner select_runner builds, at the vault's head, and decides pass exactly when the answer cites something, every cited key is the exact name of a source stored at that commit (one listing of the tree, never the file system), and one cited key is in the goal's must_cite list. No judge, no score, no threshold. The preview constructs no client; query_engine gains runner_kind so the preview and the check name the engine by query's own rule."
tags: [goals, check, query, citations, billed, two-phase, step-2.1]
made_by: agent
agent_type: systems-architect
branch: docs-memory-core-roadmap
pipeline_tier: full
affected_files:
  - src/knotica/core/goals/check.py
  - src/knotica/core/goals/check_run.py
  - src/knotica/core/goals/verdict.py
  - src/knotica/core/goals/source_names.py
  - src/knotica/core/query_engine.py
  - src/knotica/mcp_server/tools_goal_check.py
  - src/knotica/cli/goals.py
affected_reqs: [REQ-06, REQ-07, REQ-08, REQ-10, REQ-12, REQ-22]
supersedes: null
re_affirms: null
dissent: "A judge in the check (the harness's cached judge scoring the answer against a reference, with a threshold) would fail a citing-but-wrong answer, which this check passes; it was set aside because the verdict would become a model's opinion, differ between machines and runs, need a reference answer per goal, and double the cost. Refuted if a person's audit finds the citation rule passing wrong answers."
---

## Context

The owner decided (2026-12-16) that a goal closes only by a check that answers through the real
`query` path, billed, previewed before it bills, with no callable flip (dec-draft-c2ce0302). The check must
be reproducible from what it records and must not be talked into a pass by an answer's wording.
`query` hides its engine; the evaluation's citation integrity calls an empty list 1.0 and asks the
file system, which folds case on macOS.

## Decision

1. `core/goals/check.py` holds one goal's check: `quote_check` (goal, model from `[models].query`,
   runner, number of queries, estimate from the price table; constructs no client) and
   `ask_and_record` (refuse off the default branch; ask at the head through
   `query_engine.answer_question` with the runner `select_runner` builds; at a first pass ask the
   sibling the same way, dec-draft-a97903f7; decide; record through the goals writer, dec-draft-c37237fe).
2. `core/query_engine.py` gains `runner_kind(store, topic)`, sharing one predicate with
   `select_runner`, so the preview names the engine without a client and `query`'s answers are
   unchanged.
3. The verdict (`core/goals/verdict.py::decide`, pure): `pass` exactly when the answer's citations
   are not empty, every cited key is the exact name, case and Unicode form included, of a source
   stored under the topic at the commit the answer read (`core/goals/source_names.py`: one listing
   of the tree through `vcs_history`), and one cited key is in the goal's `must_cite` (1 to 8 keys);
   otherwise `fail` with the ordered reasons.
4. The MCP unit is two-phase with a nonce per goal (the surface is dec-draft-f430e977); a confirm whose goal,
   model or runner moved since its preview spends nothing and re-quotes. The command line's bulk
   run (`core/goals/check_run.py`) is a loop of single checks under a confirmed amount, through a
   metered client proxy that starts no request once the amount is spent.

## Considered Options

- **Real `query` path plus exact citation keys (chosen).** Deterministic given the answer; same
  request `query` sends; cheap (one query, two at a first close).
- **The evaluation harness with a judge.** Catches wrong-but-citing answers; non-reproducible
  verdicts, a reference answer per goal, about twice the cost, and a second answer path.
- **Document-level matching by the section rule.** Lives in the canary's package (isolation).
- **The evaluation's citation integrity score.** Empty list scores 1.0; asks the file system.
- **Prefix or case-folded matching.** Collides `wang2024awm` with `wang2024awm2`; machine-dependent.

## Consequences

- Positive: a verdict follows from three recorded inputs; `query`'s own engine answers; no new
  model-facing prompt.
- Negative: a check judges citations, not correctness (stated limit; the kept answer is for a
  person's audit); a check is one run and can flip between unchanged runs (dec-draft-68e8773f); the list of
  actions that call a model in the server process grows by one.

## Disconfirmation

- **Falsifier.** A person's audit of the first 10 closures on `memory-core`: 3 or more judged not
  answered correctly by their kept `answer` means the check is too weak. Or the falsifier's
  reading B (`.ai-state/measurements/GOALS_FALSIFIER.md`) reading "fired" or "harm".
- **Steelmanned runner-up.** Add the harness's cached judge to the check with a pass threshold, the
  reference being the goal's approved question plus its `must_cite` sources: a closure would then
  require an answer a judge accepts, not only a citation, which is what "answered" means to a reader.
- **Reversal trigger.** The audit threshold above, or reading B fired; the first strengthening is a
  judge on closures only (a first close), keeping the citation rule for re-checks.

**Activation:** no — the trade-offs were settled at the specification review of 2026-12-16.
