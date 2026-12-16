---
id: dec-146
draft_id: dec-draft-ec14193c
title: "The cross-vault overview is a pure value module and one reader whose guard turns a failure of the operating system, of git or of a reader on the content into a hole"
status: accepted
category: architectural
date: 2026-12-14
summary: "Two new core modules answer vault action=overview and knotica overview. core/overview.py is pure (entries as sums of read and hole, Managed, Score, the evaluation-record filter, attention counts, the one renderer). core/overview_read.py gathers with one guarded read per vault and per topic, catching OSError, GitError, ValueError and a git timeout around the gathering (the owner's choice of 2026-12-14); a line a reader already skips stays skipped, the pure computation is outside the guard, and any other exception fails the call. Nothing goes into core/status.py."
tags: [overview, control-center, status, mcp, cli, read]
made_by: agent
agent_type: systems-architect
branch: wip/control-center
pipeline_tier: full
affected_files:
  - src/knotica/core/overview.py
  - src/knotica/core/overview_read.py
  - src/knotica/mcp_server/tools_dispatch_vault.py
  - src/knotica/cli/overview.py
  - src/knotica/cli/__init__.py
  - src/knotica/core/capabilities.py
  - src/knotica/core/topics.py
affected_reqs: [REQ-01, REQ-02, REQ-03, REQ-04, REQ-05, REQ-09, REQ-10, REQ-11, REQ-12, REQ-13]
supersedes: null
re_affirms: null
dissent: "Catching only operating-system and git failures would let a programming error fail loudly where a guard that also takes `ValueError` can hide a bad slice or a refused name as a hole for a long time."
---

## Context

Roadmap step 1.6 asks for one read listing every configured vault with its topics, each topic's score, band and trend, last activity and what needs attention, over MCP and as a command. A vault or a topic that cannot be read must be a listed hole with a reason from a closed set, never the call's failure and never a path or an operating-system message in the answer, and this must hold "by how the read is built and not by a list of cases": step 1.5's read needed three failed verification rounds on hostile data before its handling was closed by construction. `core/status.py`, the per-vault aggregator, is at 761 of 800 lines.

## Decision

- `core/overview.py` is pure. It declares the answer as frozen values: `VaultRead | VaultHole`, `TopicRead | TopicHole` (a hole carries only its name and reason, so it cannot carry a score), `Managed` with the one member `standalone`, `Score`, the evaluation-record filter, a vault's `attention` as a property of its topics' signals, and `render_overview`, the one renderer both surfaces print (wrapped by `core.errors.ok` and `transport_safe` on both, so `--json` parses to the MCP answer).
- `core/overview_read.py` gathers: the typed vault catalog, then per vault the root's listing, the history read and each topic, each inside one guard over `READ_FAILURES = (OSError, GitError, ValueError, subprocess.TimeoutExpired)` (`UnicodeError` is a `ValueError`). The owner chose this set at the design review of 2026-12-14, against the narrower one first recommended here: a failure of the operating system, of git, or of a reader on the content makes that vault or topic a hole, so the landing view never fails because of one topic's data. The guard wraps the gathering only, the reads and the parsing of what was read; the pure computation over gathered values is outside it, so a programming error there, and a `TypeError` or `KeyError` anywhere, still fails the call. Malformed lines a reader already skips stay skipped. Each caught failure is logged with the vault and topic, never put in the answer.
- No type of the answer holds a path or an exception's text, so none can reach the answer.
- The surfaces: `overview` in `vault`'s `_ACTIONS` and `cli/overview.py` (`--json`), both classed `read`.

**Activation:** fired (honest uncertainty on the caught set, stakes: user-visible failure on hostile data). The narrower set (no `ValueError`) was this record's first recommendation; the owner chose the wider one at the design review of 2026-12-14, on the coordinator's recommendation.

## Considered Options

### Option 1: a pure value and one guarded reader in new modules (chosen)

Pros: the derived fields are testable with no vault; holes are types, so "no other field" holds by construction; the readers it calls (attention row, metrics window, band) are shared, so no rule is copied. Cons: two modules to inventory; the guard's set is a judgement the verifier will probe: with `ValueError` in it, a programming error raising one inside the gathering reads as a hole.

### Option 2: a new `view` of `gather_wiki_status`

Pros: no new module. Cons: `status.py` has no room, its views build dicts and cannot express a hole, and it is per vault.

### Option 3: compose the existing tools' answers in the adapter

Pros: no new core code. Cons: typed values rebuilt from rendered dicts; `attention_status` pays a history read per vault for `human_touch` the overview does not show; the attention view fails whole on an unlistable topic, so no topic hole can be made.

## Consequences

- Two `read` units (122 to 124 in the census), 21 tools, 13 commands.
- A record some reader fails on makes its topic a hole with the reason `unreadable`, and the overview answers every other topic and vault. The same record still fails `wiki_status` in its attention view, as at the base; a fix in that reader then serves every surface.
- A programming error that raises `ValueError` inside the gathering is answered as a hole and logged, not raised. Tests on well-formed fixtures show it as a hole nobody expected.

## Disconfirmation

- **Falsifier.** A fixture vault or topic whose read fails with an operating-system or git error makes the call fail, or any rendered answer holds the fixture's root path or an error's text; or a programming error of another kind injected into a topic's read (a `TypeError`) is answered as a hole; or a failure in the pure computation over gathered values is answered as a hole.
- **Steelmanned runner-up.** Catch the operating system's and git's failures only: a malformed record is skipped by its own reader as today, and anything else is a defect that should fail loudly so that a test sees it, where a guard that also takes `ValueError` can hide a bad slice or a refused name as a hole for a long time.
- **Reversal trigger.** A defect found late because it read as a hole (a `ValueError` from a programming error inside the gathering that tests on well-formed data did not show): the guard then drops `ValueError` and each reader is made to tolerate what it must.
