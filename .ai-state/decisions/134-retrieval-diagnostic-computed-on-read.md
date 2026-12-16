---
id: dec-134
draft_id: dec-draft-fbef957c
title: The retrieval diagnostic is computed on read by a pure core and a reader, with its own manifest parser, behind a lane-only verb and an improve leaf
status: accepted
category: architectural
date: 2026-12-09
summary: Two new core modules diagnose a topic's recorded evaluations when they are read. retrieval_diagnostics is pure (manifest parser, outcome rule, summary, rendering). retrieval_diagnostics_read lists generations and reads manifests through the store, and reads golden sets and page existence at the evaluated commit through VaultVcs. They are served by improve action=diagnostics_read (registered lane-only beside metrics_read) and by knotica improve diagnose. The fault classifier keeps its own reader and is not touched; the diagnostic maps onto its classes one way.
tags: [eval, retrieval, diagnostics, improve, classifier, mcp, cli]
made_by: agent
agent_type: systems-architect
branch: wip/retrieval-diagnostics
pipeline_tier: full
affected_files:
  - src/knotica/core/retrieval_diagnostics.py
  - src/knotica/core/retrieval_diagnostics_read.py
  - src/knotica/mcp_server/tools_status.py
  - src/knotica/core/process_model.py
  - src/knotica/mcp_server/lane_next.py
  - src/knotica/core/capabilities.py
  - src/knotica/cli/diagnose.py
  - src/knotica/cli/improve.py
affected_reqs: [REQ-01, REQ-02, REQ-03, REQ-06, REQ-07, REQ-08, REQ-09, REQ-10, REQ-11, REQ-12, REQ-13]
supersedes: null
re_affirms: null
dissent: "A shared parse seam would make drift between the two manifest parsers impossible by construction rather than by test; the chosen own parser leaves two parsers of one file format held together only by an agreement test and the verifier's attempt to break it."
re_affirmed_by:
  - dec-133
---

## Context

Roadmap step 1.5 asks for each question's recall at k and reciprocal rank, and for a cause for each question that lost marks, from the retrieval trace the v2 manifest already stores (dec-023). The cause must never contradict the loop's four-way fault classifier (dec-024) on the same question and data. Nothing the evaluation stores or decides may change. The classifier reads a manifest with its own checks, and the loop owns its exception boundary. The diagnostic must be strict where the classifier is tolerant (a missing trace must never read as "nothing retrieved").

## Decision

- Two new modules under `src/knotica/core/`:
  - `retrieval_diagnostics.py` is pure. It holds the closed sets of outcomes, causes and skip reasons; the strict manifest parser; the golden parser; the per-question measures and outcome; a generation's summary derived from its rows; the one renderer both surfaces use; and the one-way mapping from the classifier's classes as data.
  - `retrieval_diagnostics_read.py` is the reader. It lists `gen-<n>` folders and reads manifests through the store, and asks `VaultVcs` for the golden set and the cited pages at the commit `corpus_ref` names.
- The MCP verb `diagnostics_read` is registered lane-only in `tools_status.register_status_lane_tools`, beside `metrics_read`, and declared at the `observe` stage of `improve`.
- The command `knotica improve diagnose` is a new member module, `cli/diagnose.py`.
- Both are classed `read`.
- Nothing is stored and nothing is cached. `gap_classifier.py` and `loop_gap_redirect.py` are not edited.

**Activation:** no. The choice between one reader and two was weighed by its effect on the loop's behaviour, which the specification fixes; no lens sweep was warranted.

## Considered Options

### Option 1: a pure core and a reader, own parser (chosen)

Pros: the specification's rules are testable with no vault, and the classifier and the loop's fallback are unchanged. The answer is one renderer, so the two surfaces cannot disagree.
Cons: two parsers of one file format; two new modules to inventory.

### Option 2: a shared parse seam extracted from the classifier

Pros: one parser of the manifest.
Cons: a strict shared parser changes which manifests the loop classifies and when it falls back to a heal; a tolerant one reads a missing trace as an empty one. Either breaks a requirement that keeps the classifier as it is.

### Option 3: fields added to `metrics_read`

Pros: no new unit.
Cons: the dashboard's poll would read up to 100 manifests on every refresh, and its window pages by `metrics.jsonl` generation, which manifests do not match one to one. The owner chose a new read unit.

## Consequences

- The census grows by two `read` units (116 to 118). The published tool count stays 21.
- Drift between the two parsers is held by a seeded agreement test and by the verifier's independent attempt to break REQ-06, not by shared code.
- `harness_version` and both file formats cannot move: the step edits nothing under `src/knotica/evals/`.

## Disconfirmation

- **Falsifier.** On a manifest the diagnostic diagnoses, with the golden set and pages at its commit, a question the classifier classifies gets an outcome other than the one `CAUSE_FOR_FAULT_CLASS` gives for its class. The agreement test or the verifier's attempt finding one such question refutes "own parser" as safe. A window of 100 generations of 42 questions answering in more than 60 seconds refutes "computed on read" as affordable.
- **Steelmanned runner-up.** A shared parse seam makes drift impossible by construction rather than by test, and the classifier's tolerant cases could be kept as explicit options of one parser.
- **Reversal trigger.** A disagreement found by either check, or a second consumer of manifests (a third parser), makes the shared seam worth its change to the classifier. That change needs a specification change for the loop's fallback behaviour.
