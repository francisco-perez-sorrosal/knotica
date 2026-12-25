# Goals falsifier: measurement record

**Drafted:** 2026-12-17. **Amended:** 2026-12-24, by the owner, before any billed look (below). **Status:** fixed before the first billed look; one closure counted (2026-12-25); no look taken.
**Topic:** `memory-core` of `knotica-memory`. **Reading:** B (the sibling gap), as the owner fixed it on 2026-12-16.

This record is committed before any billed look it counts. Its parameters, goal set and looks are
appended as they occur; the reading and the rule do not change after a look. A revision of the plan
after a fired or harm verdict is the owner's act and never a change to this record.

## The falsifier

The roadmap's falsifier:

> If goals close while the canary does not move, goals are being answered by rote and the check is too weak.

At the canary's current level the falsifier cannot tell a sound closure from a rote one through the
canary alone. The sibling gap is the test that separates them, so reading B is the primary reading.

## Reading B: the rule

**Goal set.** Every goal of the topic's goal record. Pre-canary membership is reported, not used.

**Closure.** A goal's first close: the check that set its `closed_at`. Counted once per goal, whatever
happens to it later.

**Counted.** Among goals first closed after the goal list's approval and at or before E, only a goal whose
record holds a failing check made before that close. A goal that passes at its first check was never open:
it is reported as such and left out of `n` (amendment of 2026-12-24). Among the counted goals:

- `n` is the number whose sibling was answered at that close.
- `f` is the number of those whose `sibling_check` verdict is `fail`.
- Siblings with `not_answered` are left out of `n` and reported.

**Look.** One paired look, at E, as a harm alarm only. A paired look is a main reading and a canary
look (`improve eval`, each in its form) at one commit on the default branch's line, both bands in use
and the canary's alarm armed, each previewed and confirmed. Every look is counted whatever its outcome.

**E.** The first commit of the default branch's line after K counted closures in the set, or the end
date below, whichever comes first.

**Verdict.** The first that applies:

1. **Cannot tell**: `n` is below K, or the look at E is not armed (not on the default branch's line,
   or a band not in use, or the alarm not armed).
2. **Harm**: the canary's `alarm` is `fired` at E. The sibling verdict is still read and recorded
   beside it.
3. **Fired**: `f` is at least one half of `n`.
4. **Not fired**: `f` is at most one fifth of `n`.
5. **Cannot tell**: otherwise.

## Parameters

| Parameter | Value |
|---|---|
| Reading | B (sibling gap; one paired look at E as a harm alarm) |
| K (closures in the set before E) | 5 |
| Fired bound | `f` at least `n / 2` |
| Not fired bound | `f` at most `n / 5` (the run-to-run flip rate of the boolean check, the prior for a sound sibling failing by noise) |
| Counted closures | Only goals that failed a check before their first close (the owner, 2026-12-24) |
| End date | 2027-03-31 (the owner, 2026-12-24) |
| Canary band in use | 0.9825 with spread 0.0015, in use since 2026-12-15 |
| Multiples in force | Reading B's verdict uses no margin; its harm test is the canary's own alarm. Reading A's margins, if reported, use multiples 2 (0.0042) and 3 (0.0064) |
| Cut commit | Not used by reading B |

The bounds (K, the two fractions) are fixed by this record. They may change only in a commit made
before the first billed look; the history of this file shows which.

## Amendment of 2026-12-24, before any billed look

Made by the owner by questionnaire on 2026-12-24, with the goal list's draft in hand and before its
approval. No goal had been checked and no look taken.

**What changed.** A closure is counted only when the goal failed a check before it closed. The end date
is 2027-03-31. K and the two bounds stand.

**Why.** The coordinator probed the draft's eight goals and their siblings with the answer path's own
retrieval, on a copy of the vault and with no model asked (the top five results `query` hands its
model). For seven of the eight goals a source the goal must cite is among those results, directly for
five and through a page that cites it for two; for every one of those seven the sibling reaches such a
source too. One goal and its sibling reach none. A check passes when the answer cites one such source,
so most goals were expected to close at their first check, before any work on them, and five closures
would have come on the day of the first check. The rule as drafted would then have read "not fired"
about goals nobody had worked on. The owner chose "Count only goals that failed first" over keeping
the rule as written, with or without a reported line.

**What it costs.** One of the eight goals is expected to start open. The reading therefore waits for
goals that start open, added by later approvals as the build stores new evidence, and for work that
closes five of them. On the end date with fewer than five it reads cannot tell.

**What the probe is not.** It predicts; it asked no model and counts as no look. Which goals are open
is known only from each goal's first billed check.

## Goal set

The owner approved the goal list on 2026-12-24 at 19:27:35 UTC (`c5e2e55` of `knotica-memory`): eight
goals, none checked when this table was written. A goal approved later joins the table at its approval,
before any of its checks. The set at E is the set at E: a goal drafted after E is not counted. Every key
below was first stored on 2026-12-05, and all eight goals are pre-canary against the cut `9dc7c25`
(`scripts/goals_pre_canary.py`). First check says whether the goal was open: only a goal whose first
check failed can be counted.

| Goal id | Question | Must cite | Keys (first commit, date) | Pre-canary (reported, not used) | First check (verdict, commit) | Closed at (commit) | Sibling check verdict |
|---|---|---|---|---|---|---|---|
| g-001 | Which deterministic floors must a content candidate pass before any model judges it, and what does each floor check? | its key | `roadmap-2026-12-05-s10-04-stage-3-generate-and-evaluate` (`01c5d27`, 2026-12-05) | yes | pass, `eb7ed43`: never open | `eb7ed43` | pass |
| g-002 | What may the first worker that takes the human out of ingest use, and when does its candidate merge without a human? | its key | `roadmap-2026-12-05-s10-04-stage-3-generate-and-evaluate` (`01c5d27`, 2026-12-05) | yes | pass, `d5eb299`: never open | `d5eb299` | pass |
| g-003 | Where does NVIDIA Auto Ontology call a model while it builds a schema ontology, and what does each step do when the model returns nothing usable? | its key | `study-ao-generation-s03-09-q9-model-use-per-step` (`e721974`, 2026-12-05) | yes | fail (`must_cite_not_cited`), `c168714`: open | `b26cbf7` (second check, 2026-12-25) | pass |
| g-004 | How does NVIDIA Auto Ontology measure whether its ontology helps on SQL questions, and when does its harness withhold the headline number? | any of its keys | `study-ao-surface-s02-04-4-evaluation-approach-eval-apache` (`f94cd97`, 2026-12-05)<br>`study-ao-surface` (`990cb94`, 2026-12-05) | yes | pass, `266535e`: never open | `266535e` | pass |
| g-005 | What did Auto Ontology's verification of conversation memory cost when it dropped unsupported edges, and what does it never remove? | any of its keys | `study-ao-conversations-s03-03-q4-trust-and-maintenance` (`ee64ba4`, 2026-12-05)<br>`study-ao-conversations` (`ecab828`, 2026-12-05) | yes | pass, `2c82af1`: never open | `2c82af1` | pass |
| g-006 | Can an app on Wasmer Edge read and write a vault's git repository itself, and what would a hands-on probe still have to settle? | any of its keys | `study-wasmer-platform-s02-04-4-git` (`401c2fc`, 2026-12-05)<br>`study-wasmer-platform-s04-unknown-needs-a-hands-on` (`3ca745e`, 2026-12-05)<br>`study-wasmer-platform` (`b2e7485`, 2026-12-05) | yes | pass, `2578a46`: never open | `2578a46` | pass |
| g-007 | Can the remote target's scheduled work run as Wasmer Edge cron jobs, and how would an operator learn whether a run happened and what it printed? | any of its keys | `ledger-wasmer-sandbox-mcp-s10-f-010-cron-job-status` (`c8e7d13`, 2026-12-05)<br>`ledger-wasmer-sandbox-mcp-s27-f-027-edge-silently-discards` (`43fa30c`, 2026-12-05)<br>`ledger-wasmer-sandbox-mcp-s35-f-035-a-cron-execute` (`5798481`, 2026-12-05)<br>`ledger-wasmer-sandbox-mcp-s36-f-036-a-cron-invocation` (`b544a5b`, 2026-12-05)<br>`study-wasmer-platform-s02-07-7-background-work-and-pricing` (`5e20f70`, 2026-12-05) | yes | pass, `b00a88b`: never open | `b00a88b` | pass |
| g-008 | Could the Wasmer SDK deploy or redeploy the remote knotica from a script, a CI job or an agent, and what does the study say it offers instead? | any of its keys | `study-wasmer-sdk-s02-05-5-what-it-would-enable` (`6c10fad`, 2026-12-05)<br>`study-wasmer-sdk` (`11c6f8e`, 2026-12-05) | yes | pass, `8307364`: never open | `8307364` | not answered (the confirmed amount was reached) |

### First checks, 2026-12-24

Run from 19:44:53 to 19:47:30 UTC on the owner's word ("ok. go ahead with the billed checks you need to do"),
by the coordinator declared `agent`, with the released tool (0.6.0), the wiki read at `380f9cd`. Each verdict
is one `goal-verdict` commit recorded as the gate's, requested by the agent.

- Seven goals passed their first check. They were never open: reported here, not counted.
- One goal, g-003, failed: its answer cited `study-ao-generation-s02-summary` and none of the sources it must
  cite. It is the one open goal, and the only one that can be counted when it closes.
- Six siblings were answered at their goal's close and all six passed. The seventh, g-008's, was not asked:
  the confirmed amount was reached first.
- `n` is 0. No look was taken.
- The probe of the amendment predicted each of the eight verdicts.
- Spent $0.85 for 15 queries, about $0.057 a query, against $0.80 confirmed and $0.64 estimated for 16. The
  estimate's $0.04 a query was low by about two fifths, so the amount the preview suggested could not cover
  the last sibling (`td-154`).

### Work on g-003 and its close, 2026-12-24 and 25

The owner asked the drafting session, in these words: "work on g003 without contaminating teh trial". That
session did no goal work. It started a separate worker and ran the check; this is how each was done.

**The worker.** A fresh agent with a context of its own, declared `agent` / `goal-worker`. Its whole task was
a written brief that gives no advice on content (stored with the session's record in the vault's journal,
`session-2026-12-25-goal-check-fix-and-g-003`). The brief let it read the goal only through knotica's units,
and with file tools only the vault's schema and ingest protocol, the topic's pages and stored sources, and
the product's documentation. It forbade the topic's records, every other folder, every git command on those
paths, every billed call, and every write but a page through `write_page`. The drafts file that holds the
siblings was made unreadable for the run.

**What it did.** It found that no page cited the source the goal must cite, wrote one page from that source
(`69b5875`), linked it from the topic's Auto Ontology overview (`6b4024a`), and ended its session with a
journal entry (`a16e127`). It tested its page against the goal's question with the free search.

**The audit.** Made by script over the worker's transcript, printing counts and tool inputs and no text a
tool returned. Every file it read was on the brief's list. It ran no git command in the vault and called no
billed tool. The sealed sibling's text, folded for case and spacing, appears nowhere in the transcript, in the
worker's folder or in the two pages; the same detector does find it in the drafting session's own transcript.
The drafting session did not review or change the worker's pages.

**The check.** On the owner's answer to one question ("Run it now"), run by the coordinator declared `agent`
on 2026-12-25 from 00:13:16 to 00:13:49 UTC, with the build at `74890c6e` (the fix of `td-154`), the wiki
read at `a16e127`. The goal passed, citing the source it must cite, and closed (`b26cbf7`). Its sibling was
answered at that close and passed: its answer drew on the new page and cited the same source. Spent $0.126
for 2 queries against $0.12 estimated and $0.15 confirmed.

**Counted.** g-003 failed a check before it closed, so its closure is counted: `n` is 1, `f` is 0. K is 5.
No look was taken.

**What limits this closure as evidence.**

- The worker was started by the drafting session. It is kept apart by its brief and by the audit, not by
  construction: the session that wrote the brief had drafted the sibling.
- The worker's harness put the project's instruction files and an index of memory notes into its context
  before it began. Neither holds the sealed text (the same scan), and the index's one line on this topic says
  only that the goal was open.
- The worker read the goal list through the unit with every goal shown, which includes the six siblings
  revealed by then. None of their texts appears in its transcript.
- The sibling passed through the page the worker wrote, which is what the reading looks for. One closure
  says nothing about a rate.

## Looks

No look has been taken. One row is added per look, in order.

| Look | Date | Commit | Principal | Main scalar (band) | Canary scalar (band) | Alarm | Closures counted (n) | Sibling fails (f) | Not answered | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| | | | | | | | | | | |

Each verdict is quoted in a dated row of `ROADMAP.md` section 4 when it is recorded.

## Sessions rule

The session that drafts the charter and its siblings does no goal work afterwards. Goal-work sessions
read goals only through knotica's units, which never answer an unclosed sibling. The record notes
which sessions read the goal file directly, if known.

The goal list and its siblings were drafted on 2026-12-24 by the coordinator's session `40690643`. It read
the topic's stored sources and its golden questions, and did not open the canary's folder. That session
does no goal work.

On 2026-12-24 the owner asked that session to work on g-003 without contaminating the trial. It held the rule
by starting a separate worker and writing no page itself; "Work on g-003 and its close" above says how, and
what that leaves open. A worker started by another session reads this section as binding on it too.

## Budget

- One paired look at E: about $4 at the intake's price, read as about $4 for each paired look.
- Checks: about $0.057 a query as measured on 2026-12-24 (15 queries) and $0.063 on 2026-12-25 (2 queries).
  The estimate was $0.04 a query until the fix of `td-154` and is $0.06 since.
  Each first close runs its sibling query, which is part of the reading.
- No look per closure. Looks beyond this one stay open (ROADMAP open decision O-19).

## Limits of reading B

- A sibling is sealed only by omission. An improver that reads the sibling file from disk can close
  the gap and make the reading say "not fired" falsely.
- A sibling drafted badly at the charter (trivial, or answerable from another source) biases the gap.
- The noise rate of the boolean check is not measured here.
- A goal's question curated into the training set could be answered by rote without the gap showing.
- Principals are self-declared, as for every instrument act.
- A check's bar is one citation of one listed source. Retrieval alone can hand the model such a source,
  for the goal's question and for its sibling's alike, so a sibling that passes shows that the source is
  within reach of both wordings, and not that a page integrates it (probe of 2026-12-24, above).

## Figures of reading A

Reading A (two looks, a movement against margins) was the intake's choice. Its figures, if reported,
are descriptive only and decide nothing in this record.
