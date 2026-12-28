# Session protocol falsifier, second reading: measurement record

**Drafted:** 2026-12-25. **Status:** open; 3 entries counted of 10, 1 needing more.
**Topic:** `build-journal` of `knotica-memory`. **Rule:** adopted by the owner on 2026-12-25, with every
principal counted.

The first reading fired on 2026-12-25 (`SESSION_FALSIFIER.md`). The roadmap says a fired falsifier
revises the plan and not the measurement. The owner revised the plan without code and opened this second
reading. The first record is closed: this record changes nothing in it, and its ten entries are not
re-scored.

The owner's two answers, by questionnaire, on 2026-12-25:

- To "How should the plan be revised?": "Use what exists, read again".
- To "Which wording do you adopt?": "Reachable".

## The falsifier

The roadmap's falsifier for step 2.2, unchanged:

> Sessions that routinely need information the bearings do not carry.

## What was revised before this reading

No code changed: `begin` and `end` are as they landed.

- **The hot layer.** `build-journal` had none. It is now an index of pointers, 1,000 bytes at its first
  write (vault commit `7a09957`): the current step by its heading, the readings that are due and their
  records, the owner's open acts, the debt that bites first. It is rewritten whole when the state changes,
  and it says that the repository holds where the two disagree.
- **The handoff.** Every journal entry ends with fixed lines, before the falsifier's line: `Next:`,
  `Open for the owner:`, `Read first:` and `Not verified:`. A line with nothing to say reads "none".
- **The working rules.** The coordinator's brief, the handoff note and the release notes were files in an
  ignored folder of one working copy. They are stored as four sources of the topic, and the rules they
  hold are the page `how-we-work` (vault commit `ec3f5f6`).

## The rule

**Sessions read.** The entries of the journal of `build-journal` of `knotica-memory` committed after the
marker below, in the journal's order, whatever their principal. The entry of the session that wrote the
hot layer is not counted: that session's `begin` came before the layer existed. One entry stands for one
session.

**What each session records.** Its entry's body holds one line that begins with the fixed words
"Needed beyond the bearings:". The line ends either with "none", or with one item for each thing the
session had to look up before it could choose or start its work item and that the bearings did not hold.
Each item names what was needed and where it was found.

**The work's own.** As the owner adopted it: "What the work item changes or examines (code, pages,
sources, and what is learned only by running them) is the work's own and is not listed."

**Held.** As the owner adopted it: "The bearings held a thing when `begin`'s answer contained it, or
named it precisely enough (a page, a path and heading, a record id, a commit, or a tool call) that one
read, without searching, gave it. A thing the session had to search for, or that the named place did not
give, was not held."

**Counted.** The first ten entries that carry the line, within 60 days of the marker. Entries without the
line are not counted, and how many there were is reported.

**Needing more.** A counted session needed more when its line names at least one item.

**Verdict.** The first that applies:

1. **Cannot tell**: fewer than ten entries within the 60 days carry the line.
2. **Fired**: at least five of the ten needed more.
3. **Not fired**: at most two of the ten needed more.
4. **Cannot tell**: otherwise.

**Reported beside the verdict, descriptive only.**

- The counted entries and the entries needing more, each split by principal.
- The items grouped by what they name. Any group that three or more sessions name is reported as a
  candidate bearing.
- The size of `begin`'s answer in bytes at each counted session's start, as the session wrote it in its
  entry (a line `Bearings: <n> bytes`), so that the count cannot be won by loading more. An entry without
  the size is reported as such.
- How many counted entries carry each of the four handoff lines.

**When it is read.** When the tenth counted entry lands, or on the 60th day if that comes first. The
first reading was taken a day late because no session counted the entries. So every session that ends on
the topic counts the entries that carry the line since the marker, and the session whose entry is the
tenth takes the reading in the same session, with the committed script that filled the first record's
rows. The reading is recorded as a dated row of `ROADMAP.md` section 4, with the counts and the verdict.

## Parameters

| Parameter | Value |
|---|---|
| Vault and topic | `knotica-memory`, `build-journal` |
| Fixed words of the line | `Needed beyond the bearings:` |
| Marker | vault commit `7a09957` (2026-12-25 18:58 UTC), the hot layer's first write |
| Entries counted | the first 10 carrying the line after the marker, the entry of the session that wrote the layer excluded |
| Window | 60 days from the marker |
| Fired bound | at least 5 of 10 needing more |
| Not fired bound | at most 2 of 10 needing more |
| Principals counted | every principal |
| Window ends | 2027-02-23 |

The bounds, the two adopted sentences and the window are fixed by this record. They may change only in a
commit made before the first counted entry; the history of this file shows which.

## Counted entries

One row is added per counted entry, in the journal's order, by the session that made the entry. The entry of 2026-12-26 12:29 UTC is not counted: its session wrote the hot layer.

| # | Entry id | Date | Principal | Work item | The line, as written | Bearings, bytes | Needed more |
|---|---|---|---|---|---|---|---|
| 1 | `2026-12-26T22:44:26Z` | 2026-12-26 | agent/coordinator | none | Needed beyond the bearings: how build lanes are driven (the previous step's lane workflow, found by listing the worktree's ignored folder, and the step-loop procedure in Praxion's skills) | 16,699 | yes |
| 2 | `2026-12-27T18:51:48Z` | 2026-12-27 | agent/coordinator | none | Needed beyond the bearings: none | 16,291 | no |
| 3 | `2026-12-28T12:37:40Z` | 2026-12-28 | agent/coordinator | none | Needed beyond the bearings: none | 15,980 | no |

Entries without the line, after the marker: 0.

## Reading

No reading has been taken.

| Date | Counted | Needing more | By the coordinator (counted / needing more) | By the owner (counted / needing more) | Entries without the line | Verdict |
|---|---|---|---|---|---|---|
| | | | | | | |

## What the rule cannot tell

- A session that never calls `end` leaves no entry, so it cannot be seen.
- The line is the session's own report. A session that did not notice what it lacked, or that worked
  around it silently, counts too low. The coordinator writes both the hot layer and the lines that judge
  it.
- "One read, without searching" is the session's own judgment. A session may count a search as a read.
- The sentence on the work's own moves the count more than the wording on pointers does. The ten lines
  of the first reading, re-sorted in the most generous way under both sentences, would give 4 of 10, which
  the rule calls "cannot tell". That figure is a bound worked out at the research for this record, not a
  reading.
- A pointer can be stale. The rule sees it only when a session follows the pointer and reports that the
  named place did not give the thing.
- It reads one topic of one vault, and so far the coordinator's sessions on the code repository. It does
  not read the worker of step 3.4, which can read only the vault: a pointer into the code repository is of
  no use to that worker.
- The size in bytes covers the side the count does not measure, but only descriptively: no bound is set
  on it.
- Ten sessions by one or two principals in one period are not independent samples.
