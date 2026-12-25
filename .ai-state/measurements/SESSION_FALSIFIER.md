# Session protocol falsifier: measurement record

**Drafted:** 2026-12-18. **Status:** read on 2026-12-25: fired, 10 of 10 counted sessions needing more.
**Topic:** `build-journal` of `knotica-memory`. **Rule:** approved by the owner on 2026-12-17, with every
principal counted.

This record is committed before the first session that calls `end` on the topic. Its landing commit and
its counted entries are appended as they occur; the rule and its thresholds do not change after the first
counted entry. A change of the rule after a reading is the owner's act and never a change to this record.

## The falsifier

The roadmap's falsifier for step 2.2:

> Sessions that routinely need information the bearings do not carry.

It is read from committed journal entries, not from anyone's memory.

## The rule

**Sessions read.** The entries of the journal of `build-journal` of `knotica-memory` committed after the
landing commit below, in the journal's order, whatever their principal. The owner's sessions count as
well as the coordinator's. One entry stands for one session.

**What each session records.** Its entry's body holds one line that begins with the fixed words
"Needed beyond the bearings:". The line ends either with "none", or with one item for each thing the
session had to look up before it could choose or start its work item and that the bearings did not hold.
Each item names what was needed and where it was found. What the work itself reads (the pages and
sources it edits) is not listed.

**Counted.** The first ten entries that carry the line, within 60 days of the landing commit. Entries
without the line are not counted, and how many there were is reported.

**Needing more.** A counted session needed more when its line names at least one item.

**Verdict.** The first that applies:

1. **Cannot tell**: fewer than ten entries within the 60 days carry the line.
2. **Fired**: at least five of the ten needed more.
3. **Not fired**: at most two of the ten needed more.
4. **Cannot tell**: otherwise.

**Reported beside the verdict, descriptive only.** The counted entries and the entries needing more,
each split by principal. The items grouped by what they name. Any group that three or more sessions name
is reported as a candidate bearing.

**When it is read.** When the tenth counted entry lands, or on the 60th day if that comes first. The
reading is recorded as a dated row of `ROADMAP.md` section 4, with the counts and the verdict.

## Parameters

| Parameter | Value |
|---|---|
| Vault and topic | `knotica-memory`, `build-journal` |
| Fixed words of the line | `Needed beyond the bearings:` |
| Entries counted | the first 10 carrying the line |
| Window | 60 days from the landing commit |
| Fired bound | at least 5 of 10 needing more |
| Not fired bound | at most 2 of 10 needing more |
| Principals counted | every principal |
| Landing commit | `7d759d8` (2026-12-18), the commit that lands step 2.2's tracker row |
| Window ends | 2027-02-16, the landing commit's date plus 60 days |

The bounds and the window are fixed by this record. They may change only in a commit made before the
first counted entry; the history of this file shows which.

## Counted entries

Ten entries are counted, in the journal's order. The rows were not added as each entry landed: all ten
were filled in one pass on 2026-12-25, by a script that copies each line from the journal as written
(vault commit `6790474`). Each line is the session's own report, written at its `end`.

| # | Entry id | Date | Principal | Work item | The line, as written | Needed more |
|---|---|---|---|---|---|---|
| 1 | `2026-12-19T07:01:33Z` | 2026-12-19 | agent/coordinator | none | Needed beyond the bearings: the list of the topic's pages and the current text of its three running pages, read from the vault before writing them, and the previous capture's manifest for the form of the sources. | yes |
| 2 | `2026-12-22T02:42:13Z` | 2026-12-22 | agent/coordinator | none | Needed beyond the bearings: the handoff note of the step before, the journal tooling's README for how sources and pages are written, and each shared page's own text read from the vault. The bearings said nothing was in flight and the health checks were clean, which is all they can say for a topic with no goals, no gaps and no hot layer. | yes |
| 3 | `2026-12-22T09:16:05Z` | 2026-12-22 | agent/coordinator | none | Needed beyond the bearings: the roadmap's rule for a stage boundary and its decision rows since stage 1's merge, one of which the handoff had dropped; how the finalize hook numbers drafts, read from its scripts; and which build each install on the laptop runs, which was written nowhere and had to be found by inspection. The bearings said nothing was in flight and the health checks were clean; they cannot say what a merge of the code repository needs. | yes |
| 4 | `2026-12-22T23:00:04Z` | 2026-12-22 | agent/coordinator | none | Needed beyond the bearings: the roadmap's block for each step of stage 2 and what each leaves to the owner; who may make each call, learned by trying each on a copy; what the catalog reads from a vault's index, read from its code; and how the daemon reads its configuration, to know the scorer change needs no restart. The bearings said that no goal list exists and nothing is in flight; they cannot say that a vault's index is grouped wrongly. | yes |
| 5 | `2026-12-23T00:08:17Z` | 2026-12-23 | agent/coordinator | none | Needed beyond the bearings: the approved specification and the code of the index's reading; the test topology's rule for a new file and the file-size ceiling, which the brief to the scenarios' designer missed; and what the check answers on the real catalog, learned only by asking it. The bearings said nothing was in flight and the checks were clean; they cannot say that a topic's entries stand under another topic's heading. | yes |
| 6 | `2026-12-23T03:33:54Z` | 2026-12-23 | agent/coordinator | none | Needed beyond the bearings: the roadmap's blocks for steps 2.1, 2.3 and 2.4 and the goals falsifier's record, for each question's context; the plugin's charter command, for what the owner's words may hold; the loop's rule for content and the vault's loop state, for the check before the switch; the release workflow. The bearings cannot say which decisions wait for the owner, nor that a dialog returns no typed text with an option. | yes |
| 7 | `2026-12-23T10:12:00Z` | 2026-12-23 | agent/coordinator | none | Needed beyond the bearings: the release workflow and the versioning settings; how the instrument's fingerprint is computed and what a fresh install resolves today, learned by installing into an isolated folder; which build each running server holds, found by listing processes by start time and client. The bearings said nothing was in flight and every check was clean; `below_writer_floor` and `instrument_changed` read the vault and this build, and cannot see an older server or a tool installed with other pins. | yes |
| 8 | `2026-12-23T20:09:35Z` | 2026-12-23 | agent/coordinator | none | Needed beyond the bearings: the hand-off notes and the owner's answers of 2026-12-22 in the worktree's ignored folder, for the order of the acts and how to declare the catalog's build; the loop's rule for what counts as content, read in the code; the charter's validator; the journal tools' notes. The bearings do not say that the catalog is stale after a vault's commit, nor which of a stage's acts are still open. | yes |
| 9 | `2026-12-23T20:42:49Z` | 2026-12-23 | agent/coordinator | none | Needed beyond the bearings: the three charters, read again to write the questions; how the check scores and where its threshold comes from, read in the code; the catalog's seven scored pages, counted word by word; td-150's row. The bearings carry no reading of the coverage check: nothing in them says that the catalog answers a question from common words. | yes |
| 10 | `2026-12-24T13:02:35Z` | 2026-12-24 | agent/coordinator | none | Needed beyond the bearings: the check's code and the search's query builder, read to state the rule; the catalog's specification and the falsifier's record; the catalog's seven scored pages, counted word by word for the reading's notes. The journal's last entry said the fix came next; what the rule should be was in none of the vault's pages. | yes |

Entries without the line, up to the tenth counted entry: 0. On the day of the reading the journal held 16
entries, every one carrying the line; the six made after the tenth are not counted, and each names at
least one item.

## Reading

One reading, taken on 2026-12-25. It was due a day earlier: the tenth counted entry landed on 2026-12-24
at 13:02 UTC (vault commit `d02786f`). The coordinator had carried the reading as a date, the window's
end, and had not counted the entries; six sessions ended between the day it was due and the day it was
taken.

| Date | Counted | Needing more | By the coordinator (counted / needing more) | By the owner (counted / needing more) | Entries without the line | Verdict |
|---|---|---|---|---|---|---|
| 2026-12-25 | 10 | 10 | 10 / 10 | 0 / 0 | 0 | Fired |

### Beside the verdict, descriptive only

The items of the ten lines, grouped by what they name. The grouping is the coordinator's, made at the
reading. One session may name several groups. A group that three or more sessions name is a candidate
bearing, as the rule says.

| Group | Counted entries naming it | Sessions | Candidate bearing |
|---|---|---|---|
| The repository's code, scripts and workflows, read to learn how a thing works | 3, 4, 5, 6, 7, 8, 9, 10 | 8 | yes |
| The vault's own content: a topic's pages, the charters, the catalog's pages, a vault's loop state | 1, 2, 6, 9, 10 | 5 | yes |
| The repository's records: specifications, measurement records, debt rows, the test topology | 5, 6, 9, 10 | 4 | yes |
| The plan of record: the roadmap's step blocks, its rules and its decision rows | 3, 4, 6 | 3 | yes |
| Handoff notes, the owner's answers and the working tools' notes, kept in the worktree's ignored folder | 1, 2, 8 | 3 | yes |
| What the system does, learned only by trying it on a copy or by asking it | 4, 5, 7 | 3 | yes |
| The state of this machine: which build each install and each running server holds | 3, 7 | 2 | no |

What the lines themselves show, beyond the counts:

- **No counted session worked on a goal or a gap of the topic.** The first two filed a step's journal into
  the topic. The other eight were the coordinator's work on knotica's own build and on the owner's acts: a
  merge, a release, two fixes, the charters, the catalog, a read of the coverage check. The topic has no
  goal and no gap to recommend, and each session's work came from the owner's request.
- **The bearings had little to carry.** Nine of the ten lines (all but the first) add what the bearings
  said or could not say. `build-journal` has no goal list, no gap and no hot layer, so its bearings held
  the health checks, the work in flight, the journal's tail and the topic's recent commits.
- **Some items may be the work's own reading.** The rule says what the work itself reads is not listed.
  The vault's own content, and part of the code, may be that (the third limit below). The verdict does not
  depend on it: each of the ten lines also names an item of another group.
- **Three groups name things a bearing could point to and did not:** the plan of record, the
  repository's records, and the handoff notes. The handoff notes are in no repository: they are files in
  an ignored folder of one working copy on one machine.

The reading says that these sessions routinely needed information the bearings do not carry. It cannot
say whether a session that works on a topic's own goal or gap would: none of the ten was one, and the
record's limits say it does not read the worker of step 3.4.

## What the rule cannot tell

- A session that never calls `end` leaves no entry, so it cannot be seen.
- The line is the session's own report. A session that did not notice what it lacked, or that worked
  around it silently, counts too low.
- A listed item may really be the work's own content, filed as a missing bearing.
- It reads one topic of one vault. It does not read the worker of step 3.4 or any other topic.
- It counts the owner's and the coordinator's sessions together, so the verdict alone cannot say which of
  them needs more. Only the split reported beside it can, and ten sessions are too few to compare the two.
- A person's entry carries the line only when the plugin's end command asks for it, or when the person
  writes it. A person who ends a session another way may leave entries without the line; those are not
  counted.
- It says nothing about bearings that carry too much.
- Ten sessions by two principals in one period are not independent samples.
