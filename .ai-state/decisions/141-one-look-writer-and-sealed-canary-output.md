---
id: dec-141
draft_id: dec-draft-cf69f840
title: One operation commits every canary look, and one renderer prints everything a canary act lets out of its sealed process
status: accepted
category: architectural
date: 2026-12-13
summary: core/operations/record_canary.py is the only writer of a canary reading or measurement, numbering looks inside the vault lock from what the head commit holds, refusing unless the default branch is checked out, and returning the committed record; evals/canary/quiet.py seals the process's channels for a canary act's whole span, and evals/canary/output.py renders the act's closed output value, whose scored forms are built only from the record that writer returns.
tags: [canary, contamination, records, single-writer, output]
made_by: agent
agent_type: systems-architect
branch: wip/canary-holdout
pipeline_tier: full
affected_files:
  - src/knotica/core/operations/record_canary.py
  - src/knotica/core/canary_looks.py
  - src/knotica/core/records/canary.py
  - src/knotica/core/records/canary_measurement.py
  - src/knotica/evals/canary/quiet.py
  - src/knotica/evals/canary/output.py
  - src/knotica/evals/canary/look_output.py
  - src/knotica/evals/canary/alarm_tables.py
  - src/knotica/evals/canary/refusals.py
  - src/knotica/evals/canary/look.py
  - src/knotica/evals/canary/measure.py
  - src/knotica/cli/eval_canary.py
  - src/knotica/cli/eval_canary_looks.py
affected_reqs: [REQ-12, REQ-13, REQ-24, REQ-25, REQ-31]
dissent: "Letting each act commit and print, with per-library filters, would keep the operator's logs during a long billed run; the chosen seal means --verbose shows nothing more inside a canary act, and a failed look is diagnosed from its recorded outcome, not a log."
---

## Context

Two requirements fail when they are held by a list of checks: no unit returns, prints or logs canary text (through knotica's own messages, the evaluation library's error and score lines, the model SDK's debug log, warnings, a process's command line), and every look is recorded before anything of its score is shown, whatever its outcome. Step 1.5's lesson was to build so that no case needs its own check.

## Decision

- **One writer of a look.** `record_canary.commit_reading` and `commit_measurement` are the only code that commits `canary-record` and `canary-noise-record`. Inside the vault's lock the writer counts the looks the head commit holds at the canary set (`canary_looks.read_readings_at` and `read_measurements_at`, read through git, so a record deleted from the working tree is still a look taken) and hands the next number to a builder its caller passed, so the record is assembled inside the lock and never before it. It refuses a record that is not the one asked for, that names another principal than the one committing, or whose path exists, and, as its last check before writing, a vault whose default branch is not checked out (scoring takes minutes outside the lock, and a record committed on another branch would count on no default branch). It waits up to 60 seconds for the lock, since a look is billed before it is committed. The vault writer refuses both operations to a principal that is not a person, and each act asks the same rule first (`scored.refuse_a_non_person`), so that refusal is made before any request.
- **Looks are ordered by their number.** The number the writer assigns inside the lock orders looks wherever the newest is decided (the topic's alarm on read among them), never a record's id or time: two looks in one second were ordered by the id's random suffix.
- **One output.** A canary act's printed result is an `ActOutput` value (generation's and the freeze's in `output.py`, a look's and a measurement's in `look_output.py`, the adoption's in `alarm_tables.py`) whose fields are numbers, bools, closed literals or named newtypes, never a bare string, which a census test holds. `LookRecorded` and `MeasurementRecorded` have only `from_record`, which reads the record the writer returned, and a look's `alarm now` is the topic's alarm read after that commit by the report builder every surface uses. One function, `output.render`, turns any value into the table or the JSON (layouts in `tables`, `look_tables` and `alarm_tables`; every refusal's sentence in `refusals`); the canary adoption prints to standard error only, as `improve loop` does, and raises a refusal type of its own whose sentences are in the command's grammar. A preview offers only what its act would accept: the freeze's preview reads its refusals from the function the freeze refuses with, and a set that cannot be frozen gets the reasons, no digest to confirm and no command to paste.
- **One seal.** `quiet.sealed_channels()` wraps the act's whole span: Python logging disabled above every level, warnings ignored, the Python streams and both standard descriptors sent to a sink, the loggers' handlers as they were at the start restored on every exit. The module imports nothing of knotica. Retrieval runs in the process because the look's runner is built that way (`dec-139`), not because the seal chooses it. Every exception inside is mapped to a closed reason; no exception text crosses the renderer. An act that ends with a worker thread of its own still running (an interrupted one does: the scoring library does not wait for its workers) never reopens its channels: its result is written to the descriptors the process had before the span, and the process ends inside it.

**Activation:** fired (the owner's contamination requirement).

## Considered Options

### Option 1: one writer, one output, one seal (chosen)

Pros: a leak needs a new field type or a call outside the seal, both visible to a scan; a score has no route to the screen but through a committed record. Cons: `--verbose` shows nothing more inside a canary act; diagnosing a failed look needs the record's outcome, not a log.

### Option 2: each act commits and prints, with per-library filters

Pros: familiar, keeps logs. Cons: each library and each later version is a new case; the shape that let step 1.3's repeats print a score before recording.

## Consequences

Positive: that no unit lets canary text out, and that every look is recorded before it is shown, hold by construction for every path the seal covers. Two rounds of probes with real child processes against a loopback server, the vendor's debug logging on, found no text out of generation, the freeze, a look or a measurement on any path tried, nor through any of the 21 tools; the one leak found (worker threads writing after an interrupt unsealed the span) is closed by ending the process inside it. Concurrent looks are numbered consecutively, and a kill after the commit counts once. Negative: the limits stay limits (a handler installed by interpreter start-up files, the caller's environment, a debugger, a later library pin), named in the reference. Two output types weaken the field census to the discipline of their one builder: `Sentence`, a newtype of `str` built only by `core/canary_words.py` and the adoption's own refusals from closed values, and `CanaryObject`, the report builder's object carried whole as a `dict`; a census cannot see what either holds. A look that cannot take the lock within its wait, or whose branch was switched while it scored, is billed and not recorded, and says so.

Added on 2026-12-14, on the owner's word: `improve eval` and `improve freeze` take `--vault NAME`, as `improve diagnose` does, so a billed or instrument act names its vault and needs no second configuration file to reach a vault that is not the default. A canary act's output says how its vault was chosen (`VaultRef.chosen_by`, the closed pair default and flag), and every command it prints carries the flag when the act was run with it (`seal.with_vault`), the review sheet's included, so that a pasted command acts on the vault the act ran on. The flag is a rendering argument only: the signed summary, the staging file and the digest are the same with it and without it. `improve loop` keeps its older `--vault PATH`.

## Disconfirmation

- **Falsifier:** a canary act run in a child process with `ANTHROPIC_LOG=debug`, `--verbose` and every handler captured emits a question's terms, or prints a score from a look whose record was not committed.
- **Steelmanned runner-up:** Option 2 keeps the operator's logs during a long billed run, which is how the main evaluation is watched; a filter that redacts known fields could keep most of them.
- **Reversal trigger:** if a person cannot diagnose failed looks from their recorded outcomes over the evidence base, add a redacting diagnostic channel that writes outside the process only ids and closed reasons.
