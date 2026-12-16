---
id: dec-draft-0f516bd7
title: The canary is a package beside the golden set, sharing its manifest reader and the harness's scoring core
status: proposed
category: architectural
date: 2026-12-13
summary: A new package evals/canary/ owns the canary's set, generation, freeze and looks; evals/golden/manifest.py learns the split through one split-neutral reader; the scoring core moves out of run_eval into evals/harness/score.py, whose score_examples run_eval calls over its own clone and whose score_set the canary's evaluation and measurement call, persisting nothing; one harness module, evals/harness/scratch.py, makes every scratch folder of the evaluation and of generation.
tags: [canary, golden-set, eval-harness, package-structure]
made_by: agent
agent_type: systems-architect
branch: wip/canary-holdout
pipeline_tier: full
affected_files:
  - src/knotica/evals/canary/
  - src/knotica/evals/golden/manifest.py
  - src/knotica/evals/harness/score.py
  - src/knotica/evals/harness/scratch.py
  - src/knotica/evals/harness/run.py
  - src/knotica/evals/harness/evaluate.py
  - src/knotica/evals/runner.py
  - src/knotica/search/ripgrep.py
affected_reqs: [REQ-01, REQ-03, REQ-08, REQ-10, REQ-13, REQ-23, REQ-26]
dissent: "A parallel canary runner would leave the main evaluation untouched in an already large step, with drift held by a test running both on one fixture; sharing the scoring core costs a refactor of run_eval before any canary code and 42 added modules, more than twice the 19 the design counted."
---

## Context

The canary is a second frozen set with its own manifest (`split: canary`), its own question shape (`citation_key`, `support`), its own freeze (no baseline probe, a signed digest) and its own looks, which must write no metrics line, manifest, `eval.toml` or response cache anywhere, the clone included. `run_eval` cloned, scored and persisted in one function; `golden.load` and `golden.freeze` take no set argument; the golden manifest parser refused any split but `held_out`.

## Decision

- `src/knotica/evals/canary/` holds everything that reads or writes the canary's files, as 27 modules built from the seal outward: the set (`seal`, `load`), generation (`select`, `checks`, `prompts`, `generate`, `walk`, `spend`, `staging`, `sheet`, `signing`, `summary`), the freeze (`freeze`), the looks (`look_plan`, `look_estimate`, `look_inputs`, `scored`, `look`, `measure`), and what an act lets out (`quiet`, `output`, `tables`, `look_output`, `look_tables`, `alarm_tables`, `refusals`). `seal.py` (the check a report may import, which hashes the file and parses no question) is split from `load.py` (the loader only the canary's acts import), and `__init__.py` re-exports only the seal's names, so an isolation scan holds that no module outside the canary's own imports the loader or names its files. The commands are `cli/eval_canary.py` (generation, and the dispatch of the two look modes to `cli/eval_canary_looks.py`), `cli/datasets.py` (the freeze) and `cli/loop.py` (the canary's adoption).
- `evals/golden/manifest.py` gains a split-neutral reader of the five shared fields; golden's parse and verify render its defects with the messages they had; the canary's manifest adds `question_digests` and `generated` on top.
- `evals/harness/score.py` is the scoring core moved out of `run_eval`, as two seams. `score_examples` is the step `run_eval` and a look share, over a store: program and metric, `dspy.Evaluate`, reject on failure, enforce the ceilings, the per-example breakdown. `score_set` is a look's entry: clone at a commit into a scratch folder, `score_examples`, and the folder removed on every exit the process reaches. `run_eval` makes and owns its clone, calls `score_examples`, and keeps composing the scalar and persisting. The canary's look and measurement call `score_set` (through `evals/canary/scored.py`) with an in-memory cache, no progress callback, a usage-accounting client their caller built (so a look that did not score still has its tokens and cost) and retrieval in the process (`MessagesApiRunner(in_process_search=True)`, chosen where the runner is built, so `rg` never takes a question's terms on its command line), and persist only through their one record writer (`dec-draft-cf69f840`). Generation scores nothing and clones on its own.
- `evals/harness/scratch.py` is the evaluation's one door to the operating system's temp directory: `run.py`, `score.py` and `canary/generate.py` make their scratch folders through it, each keeping its own prefix, lifetime and clean-up. The portability ratchet's frozen set of modules that touch the temp directory (`dec-draft-5d9a1fad`) stays at three: `run` left it as `scratch` joined.

**Activation:** fired (a component boundary every later set would follow).

## Considered Options

### Option 1: a package beside golden, sharing manifest and scoring core (chosen)

Pros: one instrument scores both sets, as the band requires; no golden reader learns a branch; the canary's text never passes a function that can persist a main manifest. Cons: a refactor of `run_eval` before any canary code.

### Option 2: golden's package and the harness parameterised by a set

Pros: fewest new modules. Cons: every reader of golden carries a branch it never takes; a wrong set argument at `run_eval` writes canary questions into a main manifest on the clone, which the loop merges.

### Option 3: a parallel canary runner

Pros: no change to `run_eval`. Cons: a fork of about 113 lines of the instrument; the canary band would be measured on a copy that can drift from the main evaluation.

### For the scratch folders: add the scoring core and generation to the ratchet's frozen set

Pros: no new module. Cons: the set's size is pinned by the earlier step's own acceptance tests, which this step may not edit; set aside for one module that owns the facility.

## Consequences

Positive: reuse where the instrument must be the same, separation where the files must not meet. After the extraction, 150 probes against the commit before this step found the main evaluation's line, manifest, commit, table and fingerprint byte-equal, and the repeat measurement, the main adoption, the loop, the twelve earlier members, the scratch folders and the retrieval unchanged. Negative: `run_eval`'s record and manifest had to be pinned byte-for-byte before the extraction; the step added 42 modules (the package's 27, eleven in `core`, two commands, two in the harness), more than twice the 19 the design counted, because the closed output values, the look's plan and the spend each split out of a module that passed the size ceiling. An ordinary evaluation's clone is what that command produces (its metrics line and manifest are committed only there), so it stays under the temp directory until a person removes it, and on a topic with a frozen canary it holds a full copy of the canary's set: a stated limit, which the evaluation's closing lines say on such a topic; the arena, which reads one number from the result, releases its clone (`run.discard_run_clone`).

## Disconfirmation

- **Falsifier:** after the extraction, a main evaluation's record, manifest or `harness_version` differs from before for unchanged pins, or a canary look leaves any file in its clone's `.knotica` or the temporary folder.
- **Steelmanned runner-up:** Option 3 keeps the main evaluation untouched in a step that is already the largest yet, and the risk it carries (drift between two runners) could be held by a test running both on one fixture.
- **Reversal trigger:** if a later change to the scoring core cannot keep `run_eval`'s outputs byte-equal, fall back to Option 3 with that agreement test.
