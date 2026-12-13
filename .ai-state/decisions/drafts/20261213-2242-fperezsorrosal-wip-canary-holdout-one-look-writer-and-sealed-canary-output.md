---
id: dec-draft-cf69f840
title: One operation commits every canary look, and one module builds everything a canary act lets out of its process
status: proposed
category: architectural
date: 2026-12-13
summary: core/operations/record_canary.py is the only writer of a canary reading or measurement, numbering looks inside the vault lock and returning the committed record; evals/canary/output.py seals the process's channels for a canary act's whole span and renders the act's closed output value, whose scored forms are built only from the record that writer returns.
tags: [canary, contamination, records, single-writer, output]
made_by: agent
agent_type: systems-architect
branch: wip/canary-holdout
pipeline_tier: full
affected_files:
  - src/knotica/core/operations/record_canary.py
  - src/knotica/core/records/canary.py
  - src/knotica/evals/canary/output.py
  - src/knotica/evals/canary/look.py
  - src/knotica/cli/eval_canary.py
affected_reqs: [REQ-12, REQ-13, REQ-24, REQ-25, REQ-31]
---

## Context

Two requirements fail when they are held by a list of checks: no unit returns, prints or logs canary text (through knotica's own messages, the evaluation library's error and score lines, the model SDK's debug log, warnings, a process's command line), and every look is recorded before anything of its score is shown, whatever its outcome. Step 1.5's lesson was to build so that no case needs its own check.

## Decision

- **One writer of a look.** `record_canary.commit_reading` and `commit_measurement` are the only code that commits `canary-record` and `canary-noise-record`; they count looks at the canary set inside the vault's lock, refuse a principal that is not a person (with the vault writer's backstop), and return the committed record.
- **One output.** A canary act's printed result is an `ActOutput` value whose fields are numbers, closed literals or named identifier types, never a bare string; `LookRecorded` and `MeasurementRecorded` are constructible only from a committed record, and a look's `alarm now` is the topic's alarm read after that commit by the same function the reports use. One renderer turns it into the table or the JSON (the canary adoption into stderr lines only, as `improve loop` prints); field names and wordings are the interface design's public contract as the architecture's reconciliation table settles them.
- **One seal.** `sealed_channels()` wraps the act's whole span: Python logging disabled, warnings ignored, standard output and error sent to a sink, the answerer's retrieval on the in-process search engine so no question's terms reach a command line. Every exception inside is mapped to a closed reason; no exception text crosses the renderer.

**Activation:** fired (the owner's contamination requirement).

## Considered Options

### Option 1: one writer, one output, one seal (chosen)

Pros: a leak needs a new field type or a call outside the seal, both visible to a scan; a score has no route to the screen but through a committed record. Cons: `--verbose` shows nothing more inside a canary act; diagnosing a failed look needs the record's outcome, not a log.

### Option 2: each act commits and prints, with per-library filters

Pros: familiar, keeps logs. Cons: each library and each later version is a new case; the shape that let step 1.3's repeats print a score before recording.

## Consequences

Positive: REQ-24 and REQ-31 hold by construction for every path the seal covers. Negative: the limits stay limits (a handler installed by interpreter start-up files, the caller's environment, a later library pin), named in the reference and a ledger row.

## Disconfirmation

- **Falsifier:** a canary act run in a child process with `ANTHROPIC_LOG=debug`, `--verbose` and every handler captured emits a question's terms, or prints a score from a look whose record was not committed.
- **Steelmanned runner-up:** Option 2 keeps the operator's logs during a long billed run, which is how today's evaluation is watched; a filter that redacts known fields could keep most of them.
- **Reversal trigger:** if a person cannot diagnose failed looks from their recorded outcomes over the evidence base, add a redacting diagnostic channel that writes outside the process only ids and closed reasons.
