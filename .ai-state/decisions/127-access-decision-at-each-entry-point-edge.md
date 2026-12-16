---
id: dec-127
draft_id: dec-draft-25380dde
title: Every unit is classified in core; access is decided once at each entry point's edge, and the vault writer refuses an instrument change by a non-person
status: accepted
category: architectural
date: 2026-12-06
summary: Two new core modules hold the capability classification (a closed class type, a three-variant unit key, one mapping) and the access decision (a pure function over a request value and a policy); the MCP server's call_tool, the command line's main and the two scheduled-loop ticks each call it once before anything else; behind them the single vault-transaction writer refuses an instrument operation recorded for a principal that is not a person; no core operation gains a parameter
tags: [capabilities, access, mcp-surface, cli, loop, principal, deployment-readiness]
made_by: agent
agent_type: systems-architect
branch: docs/memory-core-roadmap
pipeline_tier: full
affected_files:
  - src/knotica/mcp_server/recording_server.py
  - src/knotica/mcp_server/tools_dispatch_lane_common.py
  - src/knotica/cli/__init__.py
  - src/knotica/cli/loop.py
  - src/knotica/service/manager.py
  - src/knotica/core/transaction.py
affected_reqs: [REQ-01, REQ-06, REQ-07, REQ-08, REQ-10, REQ-11, REQ-17, REQ-18, REQ-19, REQ-25]
dissent: "An in-core check inside every operation would bind every caller, including scripts and future transports, and keep the guardrail beside the write it guards; the chosen edge decision leaves a future entry point unchecked for every class but instrument until it calls decide."
---

# Every unit is classified in core; access is decided once at each entry point's edge, and the vault writer refuses an instrument change by a non-person

## Context

Roadmap rule D3 asks that every verb be born with a capability class and that access be denied by default. The owner chose (2026-12-06) that the check bind every entry point: an MCP tool call (stdio, HTTP, the dashboard), a command of the command line, and a loop pass on its schedule. The roadmap's named seam, `vault_ctx.with_resolved_vault`, does not carry every call: four tool modules resolve the vault themselves and `home`, `read_protocol`, `open_dashboard` and `vault` never reach it. The one method every MCP call passes is `RecordingServer.call_tool`. Five billed units bill in a single call and build their model client in the adapter, so a refusal has to come before the adapter runs. Step 1.1 already parses the principal at the adapter edge (`dec-125`).

## Decision

- `core/capabilities.py` (new, data only): `CapabilityClass`, a closed literal of five; a unit key that is a sum of three frozen variants (an MCP unit: verb, action, form; a command unit: command, mode; the scheduled pass); `CLASSIFICATION`, one immutable mapping from unit to class; `census_name`, the one spelling of a unit in the documentation.
- `core/access.py` (new): the policy value, the shipped policy, a refusal value and `decide(request, policy)`, pure; the request carries the unit, the whole principal, and the vault and topic as the call names them (see the revision below).
- Each entry point maps its call to a unit with what it already owns and calls `decide` once, before anything else: `RecordingServer.call_tool` (after an unknown tool or action is delegated unchanged and the declaration is parsed), `cli.main` (after parsing, before the command runs), and the service's and the watch's scheduled ticks (before the runner is built). A pass started by a call is decided as that call.
- The lane router's verb normalisation is extracted into one function used by both the router and the MCP edge; no second copy of its rules exists.
- The classification lives outside `core/process_model.py`: the process model describes lanes and stages, knows nothing of commands, modes or the scheduled pass, and is 598 of an 800-line ceiling. Rule D3's wording drops the file name.

- **Revised 2026-12-07 by the owner's criterion ("more quality and flexibility, even at more refactoring")**: `decide` takes one request value (the unit, the whole principal, and the vault and topic as the call names them), so the per-topic autonomy and per-vault, per-identity grants the roadmap plans change the policy and no call site; the shipped policy still reads only the class and the kind. And the single vault-transaction writer refuses, before any lock or write, an instrument operation (`rebaseline`, `baseline-policy`, `golden-freeze`, `golden-review`) recorded for a principal that is not a person, whatever called it. Those operations are committed at five sites, all hand-set acts; a pass's own baseline bookkeeping is `loop-state` and is untouched. The writer already takes the principal and the operation as required arguments, so no signature changes. **Revised again 2026-12-07 after verification**: the backstop alone did not make the instrument a person's by any path. A principal granted `operate` could run `improve loop --once --fake-scalar X`, a hidden flag that replaces the pass's evaluation with a reading the caller supplies, and the pass froze that value as the baseline under `loop-state`, which the backstop does not see. The fix is two parts: that form is classed `instrument` (the caller supplies the reading), and the loop-state writer changes a baseline only when its record carries the reading the baseline was taken from (a record with none keeps the stored baseline; a reading that does not match is refused). The same verification found the MCP edge dispatching an offered tool or action nobody classed; it now refuses it. What is still not stopped, and is said plainly: code inside the process that fabricates an evaluation passes both rules, and a pass that measured a new baseline can replace one a person set by hand while it was evaluating (`td-086`).

## Considered Options

### Option 1 — one decision at each entry point's edge, nothing behind it

Four call sites, no core signature changes, refusal before vault resolution, lock or client construction. A path that skips the edges (a script, a worker of the jobs plane calling core directly) reaches the instrument unchecked, so the guardrail is a convention there.

### Option 2 — the edge decision over a request value, plus a backstop at the writer for instrument operations (chosen)

Everything option 1 gives, plus two rules that hold by any path, present or future: the writer of history refuses the four hand-set instrument operations to a non-person, and the loop-state writer changes a baseline only with the reading it was taken from. What does not hold: code inside the process that fabricates an evaluation hands that writer a reading it made up, and nothing inside the process can stop it. Policies can also grow without touching call sites. One more call site and one more production file; 3 to 6 core-level test files that commit an instrument operation as a non-person are amended.

### Option 4 — a grant value the mutation path requires

Python cannot make a value unforgeable (only a fitness test can forbid constructing it elsewhere); commits are the only effect with a single choke point, so spending and configuration stay unguarded; re-threads every seam step 1.1 threaded (117 principal parameters in 61 production files).

### Option 3 — a check inside every core operation (an application layer every adapter calls)

Still bypassable below the use-case layer unless option 2's backstop exists too, so it adds uniformity, not impossibility. About 70 use cases to write, every adapter rewired (36 MCP tool modules, 23 CLI modules); about 45 core entry functions gain a unit and a principal; 23 resolver lambdas and 4 self-resolving modules change; the transaction cannot see units that commit nothing (every read, `query`, `vault use`, a cadence change, a two-phase preview); five adapters would have to move client construction behind the check; existing tests that drive core functions with a declared agent on an instrument act would need edits.

### Option 5 — classes inside `core/process_model.py`

Rule D3's letter; about 750 lines of 800; mixes command-line and scheduling concepts into the lane declaration.

## Consequences

- Positive: the guardrail is mechanical at every entry point with four call sites; the classification is checkable data; `process_model.py` and the dashboard mirror are untouched.
- Negative: a future entry point (a new transport, a script calling core) is unchecked for every class but `instrument` until it calls `decide`; the instrument is refused at the writer whatever the entry point does; the declaration is parsed twice on mutating MCP tools (edge and handler, same parser, same strings).

## Disconfirmation

- **Falsifier for the backstop:** any commit, by any path, whose `Knotica-Operation` is `rebaseline`, `baseline-policy`, `golden-freeze` or `golden-review` and whose principal kind is not `human`; measured by a test that builds a transaction for each of them with each non-person kind, and by reading the trailers of the evidence base's history after the step lands.
- **Falsifier (the measurement that refutes this):** any unit, called through any entry point by a declared non-person, that produces a commit, a runtime file, a configuration change or a model or search request before `ACCESS_DENIED` or exit 6. Measured by the acceptance refusal tests' before/after snapshots and by an inner test that patches the model client constructor for the five single-call billed units under a policy refusing `operate`.
- **Steelmanned runner-up:** the in-core check binds every caller, including scripts and future transports, and keeps the guardrail beside the write it guards; it is what a remote deployment with several front ends would want.
- **Reversal trigger:** a second transport or front end that cannot route through `call_tool` or `main` (for example the worker plane calling core directly), or a refusal test that finds a side effect before the decision.
- **Activation:** yes, by the owner — at the design review of 2026-12-07 the owner set the criterion (more quality and flexibility, even at more refactoring) and the placement was re-evaluated under it, four options weighed.
