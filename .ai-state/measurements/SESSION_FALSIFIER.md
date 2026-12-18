# Session protocol falsifier: measurement record

**Drafted:** 2026-12-18. **Status:** fixed before the first real session; no entry counted.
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
| Landing commit | **Filled at landing:** the commit that lands step 2.2's tracker row |
| Window ends | **Filled at landing:** the landing commit's date plus 60 days |

The bounds and the window are fixed by this record. They may change only in a commit made before the
first counted entry; the history of this file shows which.

## Counted entries

No entry is counted yet. One row is added per counted entry, in the journal's order.

| # | Entry id | Date | Principal | Work item | The line, as written | Needed more |
|---|---|---|---|---|---|---|
| | | | | | | |

Entries without the line, within the window: 0.

## Reading

No reading has been taken.

| Date | Counted | Needing more | By the coordinator (counted / needing more) | By the owner (counted / needing more) | Entries without the line | Verdict |
|---|---|---|---|---|---|---|
| | | | | | | |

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
