---
id: dec-128
draft_id: dec-draft-5d9a1fad
title: Rules D2 and D6 become checks — an ast ratchet over knotica's source with committed frozen sets, and a lean-install CI job on Python 3.12 and 3.13
status: accepted
category: architectural
date: 2026-12-06
summary: A pure ast scanner in tests/support finds each module's own uses of five couplings (starting a program, a file lock, the home directory, the OS temp directory, the runtime lock directory) and holds them to frozen sets committed beside it, failing on a new use and on a stale entry; pytest runs it, so make verify and CI do; a new CI job installs knotica without the evals extra or dev tools on 3.12 and 3.13 and runs one script that imports and builds the server, gets NOT_CONFIGURED unconfigured, and checks every loaded third-party distribution is in the closure of mcp and pydantic
tags: [deployment-readiness, portability, ratchet, lean-path, ci, python-3.13]
made_by: agent
agent_type: systems-architect
branch: docs/memory-core-roadmap
pipeline_tier: full
affected_files:
  - tests/support/
  - scripts/
  - .github/workflows/ci.yml
affected_reqs: [REQ-20, REQ-21, REQ-22, REQ-23, REQ-24]
dissent: "A gate script would be a named step in make verify and easier to run alone than a pytest test; the chosen scanner is blind to uses built at run time from text, and the lean install is not checked locally."
---

# Rules D2 and D6 become checks — an ast ratchet over knotica's source with committed frozen sets, and a lean-install CI job on Python 3.12 and 3.13

## Context

Roadmap rules D2 (no new process or OS coupling outside today's modules) and D6 (the server's import stays lean and runs on 3.12 and 3.13) are prose today. The owner chose (Q8 A) that a use is the act, not the import: at the base the frozen sets hold 5, 1, 9, 3 and 5 modules. The lean launch has no test: CI and `make verify` both install the `evals` extra, in which third-party code loads two optional packages the lean install does not have. The owner chose (Q6 B) to check only the lean import on 3.13; the suite stays on 3.12. `make verify` has two gates (surface consistency, the `processModel.ts` diff) that no CI workflow runs, so a new check must not depend on either.

## Decision

- `tests/support/portability.py` holds a pure scanner (`find_uses`, `ratchet_failures`) over any package directory, docstrings excluded, module names dotted from the package's own name, and `FROZEN_SETS`, one set per coupling with a comment per entry. A use outside its set fails naming module, coupling and line; an entry whose module no longer uses the coupling or no longer exists fails naming it. The acceptance suite drives it on sample packages and on `src/knotica`; pytest runs it, so `make verify` and CI do.
- The existing import-based `subprocess` rule for adapter packages in `tests/test_architecture_boundaries.py` stays: it guards layering, the ratchet guards portability.
- A new CI job, a 3.12/3.13 matrix independent of `verify`, runs `uv sync --locked --no-dev` without the extra and then `scripts/check_lean_import.py` (standard library plus knotica): import and build the server and list its tools, call one tool with an empty home and get `NOT_CONFIGURED`, and compare every loaded third-party distribution with the dependency closure of `mcp` and `pydantic` without extras.
- `make verify` keeps the suite's fresh-interpreter probe that importing the server loads no module of `anthropic`, `dspy` or `litellm`.

## Considered Options

### Option 1 — scanner in `tests/support`, lean check as a CI job (chosen)

Runs wherever pytest runs; the lean install is checked on every push.

### Option 2 — both as `scripts/` gates in `make verify`

Each would need its own `make verify` step and its own CI step; the lean one needs a second environment, and a network-dependent install, on every local run.

### Option 3 — extend `tests/test_architecture_boundaries.py`

90 lines of headroom under the 800 ceiling; its import rule counts the wrong set for portability.

## Consequences

- Positive: D2 and D6 are mechanical; the frozen sets can only shrink without a visible edit.
- Negative: the scanner is blind to uses built at run time from text and to uses reached through another knotica module (both stated as limits); the lean install is not checked locally.

## Disconfirmation

- **Falsifier (the measurement that refutes this):** a module outside a frozen set that starts a program, takes a file lock, resolves the home directory, reaches the temp directory or names the lock directory while the suite stays green; or a lean installation on 3.12 or 3.13 that fails to import or launch the server while the CI job stays green.
- **Steelmanned runner-up:** a gate script is visible as a named `make verify` step and is easier to run alone than a pytest test.
- **Reversal trigger:** a coupling that the act rule misses in practice (for example a helper that becomes the common route to the home directory), or the lean job proving flaky or slow enough to block pushes.
- **Activation:** no — mechanical gates with house precedents (`tests/test_commit_argv_boundary.py`, `tests/test_discovery_import_boundary.py`).
