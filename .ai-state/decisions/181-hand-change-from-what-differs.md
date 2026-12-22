---
id: dec-181
draft_id: dec-draft-df624457
title: "The catalog reads changed by hand only when a generated file differs from its newest build's"
status: accepted
category: behavioral
date: 2026-12-21
summary: "The catalog's state was read from its newest commit alone: any commit after the newest build that was not a build's read as changed by hand. A hand commit that changes nothing the build generates (the log alone, the format record alone, an empty commit, a page changed and put back) then read so for ever, because a build with nothing to write makes no commit. The state now reads changed by hand when a tracked path other than the two the build never writes differs between the newest build's commit and the tip: one more git read, made only when the newest commit is not a build's."
tags: [catalog, overview, state]
made_by: agent
agent_type: coordinator
branch: wip-vault-catalog
pipeline_tier: full
affected_files:
  - src/knotica/core/catalog/state.py
affected_reqs: []
dissent: "Letting the build make a commit whenever the newest commit is not its own would also clear the state, with no second rule; it breaks the invariant that an operation with nothing to write makes no commit. Shown wrong if a hand edit of the log or the format record turns out to be something an operator needs to be warned of."
---

## Context

The overview tells a person that a build restores a catalog changed by hand. Step 2.3's build implementer measured a state that a build could never clear.

## Decision

`core/catalog/state.py::read_catalog` compares the newest build's commit with the tip through `VaultVcs.changed_paths` and ignores `render.EXEMPT_PATHS`. A history with no build reads as before.

## Considered Options

### What differs (chosen)

After one build no catalog reads changed by hand.

### The newest commit's author

The first rule: simple, and stuck for a hand commit that changes nothing generated.

## Consequences

Positive: the state always has an act that clears it. Negative: a hand edit of the log alone is not reported; a file forced into the ignored lock folder still reads changed by hand, because the build never deletes there.

## Disconfirmation

- **Falsifier.** Refuted if a catalog reads changed by hand right after an apply of its build.
- **Steelmanned runner-up.** Compare the tip with a fresh render. It is exact about what a build would do; it loses because the overview would then gather every vault on each read.
- **Reversal trigger.** A hand change of the log or the format record goes unnoticed and matters.
