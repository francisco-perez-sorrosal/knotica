# Floors falsifier: measurement record

**Drafted:** 2026-12-26. **Status:** the rule is adopted; its mechanics were written on 2026-12-28, before
the replay ran on any vault of the owner's; two verdicts are audited, and the first reading is "cannot tell yet".
**Step:** 3.1, deterministic floors. **Rule:** adopted by the owner on 2026-12-26, at the step's intake.

This record is committed before any floor exists. The rule and its bounds do not change after the first
audited verdict. A change of the rule after a reading is the owner's act and never a change to this record.

## The falsifier

The roadmap's falsifier for step 3.1:

> Floors that refuse candidates a human audit would have accepted more than one time in ten.

## What the sentence left open

Found by the research run before the intake:

- It does not say whether the ten are refusals or all the candidates a person would accept.
- A gate that refuses nothing meets it.
- With small numbers it settles nothing: three wrong in ten is neither over nor under one in ten at any
  usual confidence.
- One in ten is the bar practice sets for a check that advises. For a check that blocks, the stated goal
  is no wrong refusal at all. The owner's answer to that is the switch: a floor reports before it may
  refuse (`ROADMAP.md` section 4, 2026-12-26).

## The rule

**Verdicts read.** Every verdict in which at least one floor fails, from two streams that are counted and
reported apart:

1. **Real candidates.** The `work` and `source` candidates judged at the gate, whether the topic's switch
   lets a failed floor refuse or only report.
2. **Replay.** The floors run over the history of a vault's default branch: each commit that changed a
   page of a topic, read against its parent.

A change that several floors fail is one verdict. The floors that failed are reported beside it.

**Sampling.** When a stream holds more than 30 failing verdicts at a reading, the owner audits a random
sample of 30, drawn with a seed that is written into this record before the draw.

**The audit.** The owner reads each counted verdict with the change it judged, and answers one question:
"Would you have accepted this change?" A yes makes the verdict wrong. Each answer is recorded with the
verdict's id and the floors that failed.

**Reading of a stream.** The first that applies, in the order the verdicts were audited:

1. **Fired**: 4 wrong in the first 10 audited, 5 in the first 20, or 7 in the first 30. Each shows a rate
   over one in ten at 95% confidence, one-sided.
2. **Not fired**: 29 audited with none wrong. That bounds the rate under one in ten at 95% confidence.
3. **Cannot tell yet**: otherwise.

**The companion: planted faults.** A reading counts only when the suite of planted faults passes in full
at the commit that is read. The suite holds changes that must fail a floor and changes that must not:

| Must fail a floor | Must not fail any floor |
|---|---|
| A number swapped inside a quotation | White space and line wrapping changed in a quotation |
| A negation added to a quotation | Typographic quotes and dashes in place of plain ones |
| Two passages of a source that do not stand next to each other, joined into one quotation with no mark | A capital at the start of a quoted sentence |
| A quotation that is in no stored source | A word hyphenated at a line break |
| A new claim with no citation | Text left out of a quotation and marked with an ellipsis |
| A claim that cites a source that is not stored | A claim moved to another page with its citation |
| A cited source that the topic no longer cites anywhere | A lint finding that moved to another line |
| A stored source whose body was changed, or that was deleted | A page that gains text and loses none |
| A new lint finding | A quotation that runs across two passages standing next to each other in its source |

The suite is `tests/acceptance/test_floors_planted_faults.py`, and it holds every row but the last of
the right column. That row came with the owner's answer of 2026-12-27 and is held by
`test_a_quotation_may_run_across_two_passages_that_stand_next_to_each_other` in
`tests/core/floors/test_quotations.py`; a reading counts only when that test passes as well.

The owner worded the splice on 2026-12-27, before any floor was read: a quotation that runs across two
passages standing next to each other in its source leaves nothing out, so it is no splice and passes. The
same day the owner settled three more rules, each recorded in `ROADMAP.md` section 4: a quotation whose
only citation is a source that is not stored fails; a word broken at a line-break hyphen is read as one
word, with its known false failure named as a limit; and a stored source is damaged when its body's bytes
differ, readable or not.

**Reported beside each reading, descriptive only.**

- The verdicts read in each stream, failing or not, so the share that fails is seen.
- For each floor: the failing verdicts and the wrong ones.
- Ten passing verdicts drawn at random and read by the owner for misses.

**When it is read.** First on the replay, when the step's first part lands: the floors exist and the gate
is not yet wired to them. Then whenever a stream reaches its next bound of 10, 20 or 29 audited verdicts.
Each reading is a dated row of `ROADMAP.md` section 4, with the counts and the reading of each stream.

**What a reading changes.** A fired stream is recorded as such and the plan is revised, not the
measurement. A topic's switch is turned on by a person, once that topic's replay over its own history and
its audits support it; no switch is turned on while a stream reads fired.

**What supports a switch while a stream reads "cannot tell yet"** (the owner's rule of 2026-12-28; the
bounds above and the streams' readings stay as they are). All three hold for the topic: the planted faults
pass on the installed build; every failed verdict of the topic under the current rules is audited; none of
those was wrong. Few or no failures make this weak evidence, so the switch's preview says how many were
audited, and the owner decides.

**The rule as the switch's preview shows it** (written on 2026-12-29, with the switch). A topic's switch may
go on when the falsifier's reading supports it. While that reading is "cannot tell yet", it may go on when
all four of these hold. The first two rows are the three conditions above, the second row holding two of
them. The third was already stated. The fourth is the owner's answer of 2026-12-26: the preview warns of
older builds and the vault's format level stays.

| Condition | What the preview shows |
|---|---|
| The planted faults pass on the installed build | The build and the version of its rules, and how to run the suite. Always "not checked": the suite is not part of the installation |
| Every failed verdict of the topic under the current rules is audited, and none was wrong | How many candidates have a failed recorded verdict under these rules, by knotica's own count; how many failed verdicts were audited and how many were wrong, as the person states them in the call. "Met", "not met", "not stated" when the person gives no numbers, or "unreadable" when the records are. The replay's failures count too: the preview names the command that lists them, because knotica does not count them |
| No stream of the falsifier reads fired | Always "not checked": the readings are here, not in a vault |
| Every install that writes the vault knows the floors | Always "not checked". An older build ignores the switch, and its merge can bring in a forged switch or record that a newer build then obeys |

No condition blocks the switch: the person decides. The numbers the person states are kept in the title of
the commit that turns it.

**How a candidate is counted.** The gate may keep more than one verdict on a candidate, because it is judged
again when the wiki, the rules or the switch change. A candidate counts once, however many records it has. It
counts as failed when any of its records under the current rules failed, because the switch would have
refused it there.

**Which record of a candidate is audited.** The draw of the first stream reads the records of the current
rules and takes each candidate once: by its newest failed record when it has one, otherwise by its newest
record. The bounds, the sample of 30 and the audit's question are those above.

## Parameters

| Parameter | Value |
|---|---|
| Counted unit | a verdict with at least one failing floor: a candidate, or a replayed commit |
| Streams | real candidates; replay of a vault's history; reported apart |
| Audit question | "Would you have accepted this change?" |
| Fired bounds | 4 wrong in the first 10; 5 in the first 20; 7 in the first 30 |
| Not fired bound | 29 audited, none wrong |
| Sample | 30 at random when a stream holds more, seed written here before the draw |
| Auditor | the owner |
| Companion | the planted-fault suite passes in full at the commit that is read |

The bounds and the audit question are fixed by this record. They may change only in a commit made before
the first audited verdict; the history of this file shows which.

## Fixed before the first reading

Written on 2026-12-28, when the first part's build ended and before the replay was run on any vault of the
owner's. Until then it had run only on scratch vaults that tests and reviews built.

- **The commits a replay reads.** For each topic of a vault: the first-parent line of the vault's default
  branch, read as `refs/heads/<name>`, from its root to its tip. A commit is judged when it has a parent and
  adds, changes or removes a page of the topic. A merge is one change, read against its first parent. A
  commit that changes only a stored source, or only files outside the topic, is counted and not judged. The
  command is `knotica improve floors replay`, run on a scratch clone of the vault and never on the vault, at
  the commit of this repository that the reading's row names, with the rules' version it prints.
- **The id of a replayed verdict.** `<topic>.<the first twelve characters of the commit's id>`. It names one
  verdict within a vault; a row names the vault beside it.
- **The sampling seed.** `floors-reading-1` for the first reading of every vault's replay, given to the
  command as `--seed`. The command ranks each verdict's id by the SHA-256 of the seed, a NUL byte and the
  id, and takes the first 30 failed verdicts and the first 10 passed ones, for each topic. The order drawn
  is the order of the audit. A later reading uses the seed written into its row before its draw.
- **Where the owner's answers are kept.** In the table "Audited verdicts" below: one row for each verdict,
  in the order of the audit, written by the coordinator from the owner's own words and committed in the
  session of the audit. A row names the verdict by its id; nothing of a vault's text is copied here.

**The unit was changed on 2026-12-28, by the owner, with the first counts in view and no verdict audited.**
The replay ran on scratch copies of the three vaults (`agentic-systems` at `123a633`, `decision-making` at
`adcb61a`, `knotica-memory` at `a32cdb7`) and judged 283 commits: 43 failed. 37 of those failed only on a
link to a page written one to five commits later, and each such link resolved within ten minutes. The gate
judges a finished candidate, not each commit of it. So one verdict of the replay now covers a run: the
commits that change pages of one topic, each at most ten minutes after the one before, read from the first
one's parent to the last. This replaces "a replayed commit" as the counted unit above and in the table of
parameters; the bounds, the audit question and the seed stand. It lowers the count of failures, and it was
chosen after they were seen: a reader should weigh a first reading with that in mind.

**One stream of the replay is all vaults together**, by the owner's answer of 2026-12-28. The coordinator asked
it after the first two verdicts were audited, where this record said before. It could not change which were
read: only two verdicts had failed, and both were audited. The passing verdicts are drawn from the one stream
by the same ranking.

## Audited verdicts

One row is added per audited verdict, in the order of the audit.

| # | Stream | Verdict id | Vault and topic | Floors that failed | The owner's answer | Wrong |
|---|---|---|---|---|---|---|
| 1 | replay | `build-journal.ec3f5f64364f` | `knotica-memory`, `build-journal` | quotations | "No, not as it was" | no |
| 2 | replay | `memory-core.9f5e336a09cf` | `knotica-memory`, `memory-core` | structure (lint reads `pg8000` as a key, `td-073`) | "Yes, I would have accepted it" | yes |

Both were judged under version 1 of the rules. Version 2 came on 2026-12-28, after the first reading, and fixes
the cause of row 2 (`td-073`). Row 2 stays in the stream, and stays wrong: a rule mended after an audit does not
undo what the audit counted. Replayed at version 2 with the same flags on the same vault commits, one verdict of
the 56 moves, row 2's, from failed to passed. That replay is no reading.

## Readings

The first reading ran the replay with `--within 10 --seed floors-reading-1` at `2d9f13f7`, rules version 1, on the
vault commits named above. The owner's reading of ten passing verdicts is still to come.

| Date | Stream | Verdicts read | Failing | Audited | Wrong | Planted faults | Reading |
|---|---|---|---|---|---|---|---|
| 2026-12-28 | replay | 56 | 2 | 2 | 1 | pass in full | cannot tell yet |

## What the rule cannot tell

- It audits failures. A fault the floors let through is seen only by the planted faults and by the ten
  passing verdicts read beside each reading.
- A stream that has one wrong verdict and has not fired stays "cannot tell yet" however many more are
  audited. The bounds that would let it read not fired (46 audited with one wrong, 61 with two) are not
  adopted here.
- The replay reads a history that was written without floors, by the same sessions whose pages shaped the
  rules. A rule that fits these vaults may not fit another.
- The owner audits with the floor's reason in view, so the audit is not blind.
- Planted faults read optimistic when the same faults shaped the rules.
- Floors add up. Five floors that are each wrong 2% of the time fail a good change about one time in ten
  together.
- It counts verdicts. A floor that is often wrong but rarely fails alone shows only in the table for each
  floor.
