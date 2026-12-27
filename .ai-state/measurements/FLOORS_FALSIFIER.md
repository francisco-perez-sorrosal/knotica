# Floors falsifier: measurement record

**Drafted:** 2026-12-26. **Status:** the rule is adopted; its mechanics are fixed before the first reading;
nothing is counted.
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

The step's design settles these, and they are written here before the first reading:

- which commits a replay reads, and how a merge commit is read;
- the id of a replayed verdict;
- the sampling seed;
- where the owner's answers are kept.

## Audited verdicts

Nothing is audited yet. One row is added per audited verdict, in the order of the audit.

| # | Stream | Verdict id | Vault and topic | Floors that failed | The owner's answer | Wrong |
|---|---|---|---|---|---|---|
| | | | | | | |

## Readings

No reading has been taken.

| Date | Stream | Verdicts read | Failing | Audited | Wrong | Planted faults | Reading |
|---|---|---|---|---|---|---|---|
| | | | | | | | |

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
