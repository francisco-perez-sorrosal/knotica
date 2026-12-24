# Goals falsifier: measurement record

**Drafted:** 2026-12-17. **Amended:** 2026-12-24, by the owner, before any billed look (below). **Status:** fixed before the first billed look; no look taken.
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

No goal is approved yet. Each goal of the topic joins the table below when the owner approves the goal
list, before any of its checks. The set at E is the set at E: a goal drafted after E is not counted.

| Goal id | Question | Must cite | Keys (first commit, date) | Pre-canary (reported, not used) | Closed at (commit) | Sibling check verdict |
|---|---|---|---|---|---|---|
| | | | | | | |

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

## Budget

- One paired look at E: about $4 at the intake's price, read as about $4 for each paired look.
- Checks: about $0.04 a query. Each first close runs its sibling query, which is part of the reading.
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
