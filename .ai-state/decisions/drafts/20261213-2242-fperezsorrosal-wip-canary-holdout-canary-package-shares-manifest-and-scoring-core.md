---
id: dec-draft-0f516bd7
title: The canary is a package beside the golden set, sharing its manifest reader and the harness's scoring core
status: proposed
category: architectural
date: 2026-12-13
summary: A new package evals/canary/ owns the canary's set, generation, freeze and looks; evals/golden/manifest.py learns the split through one split-neutral reader; the scoring core moves out of run_eval into evals/harness/score.py, called by run_eval unchanged and by the canary's evaluation and measurement, which persist nothing in their clone.
tags: [canary, golden-set, eval-harness, package-structure]
made_by: agent
agent_type: systems-architect
branch: wip/canary-holdout
pipeline_tier: full
affected_files:
  - src/knotica/evals/canary/
  - src/knotica/evals/golden/manifest.py
  - src/knotica/evals/harness/score.py
  - src/knotica/evals/harness/run.py
  - src/knotica/evals/harness/evaluate.py
affected_reqs: [REQ-01, REQ-03, REQ-08, REQ-10, REQ-13, REQ-23, REQ-26]
---

## Context

The canary is a second frozen set with its own manifest (`split: canary`), its own question shape (`citation_key`, `support`), its own freeze (no baseline probe, a signed digest) and its own looks, which must write no metrics line, manifest, `eval.toml` or response cache anywhere, the clone included. `run_eval` today clones, scores and persists in one function; `golden.load` and `golden.freeze` take no set argument; the golden manifest parser refuses any split but `held_out`.

## Decision

- `src/knotica/evals/canary/` (eleven modules) holds everything that reads or writes the canary's files. `seal.py` (the check a report may import, which hashes the file and parses no question) is split from `load.py` (the loader only the canary's acts import), so an isolation scan can hold that no report imports the loader.
- `evals/golden/manifest.py` gains a split-neutral reader of the five shared fields; golden's parse and verify render its defects with today's messages; the canary's manifest adds `question_digests` and `generated` on top.
- `evals/harness/score.py::score_set` is the scoring core moved out of `run_eval`: clone at a commit, program and metric, `dspy.Evaluate`, reject on failure, enforce the ceilings, the per-example breakdown. `run_eval` calls it and keeps composing the scalar and persisting; the canary's look and measurement call it with an in-memory cache, no progress callback and the in-process search engine, and persist only through their own record writer.

**Activation:** fired (a component boundary every later set would follow).

## Considered Options

### Option 1: a package beside golden, sharing manifest and scoring core (chosen)

Pros: one instrument scores both sets, as the band requires; no golden reader learns a branch; the canary's text never passes a function that can persist a main manifest. Cons: a refactor of `run_eval` before any canary code.

### Option 2: golden's package and the harness parameterised by a set

Pros: fewest new modules. Cons: every reader of golden carries a branch it never takes; a wrong set argument at `run_eval` writes canary questions into a main manifest on the clone, which the loop merges.

### Option 3: a parallel canary runner

Pros: no change to `run_eval`. Cons: a fork of about 113 lines of the instrument; the canary band would be measured on a copy that can drift from the main evaluation.

## Consequences

Positive: reuse where the instrument must be the same, separation where the files must not meet. Negative: `run_eval`'s record and manifest must be pinned byte-for-byte before the extraction; nineteen new modules across the step.

## Disconfirmation

- **Falsifier:** after the extraction, a main evaluation's record, manifest or `harness_version` differs from before for unchanged pins, or a canary look leaves any file in its clone's `.knotica` or the temporary folder.
- **Steelmanned runner-up:** Option 3 keeps the main evaluation untouched in a step that is already the largest yet, and the risk it carries (drift between two runners) could be held by a test running both on one fixture.
- **Reversal trigger:** if the extraction cannot keep `run_eval`'s outputs byte-equal within one plan step, fall back to Option 3 with that agreement test.
