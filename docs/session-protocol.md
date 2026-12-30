# Working sessions

A working session on a topic has three acts. `begin` reads where the topic stands and recommends one work item, and writes nothing. `claim` takes that item as a branch to write on, with a copy of the vault of its own. `end` appends the session's journal entry, then either publishes the claim to the gate or keeps it open for a later session.

The acts are the same on the tool surface (`improve action=session`) and on the command line (`knotica improve session`). The plugin commands `/knotica:begin` and `/knotica:end` wrap them. This page explains how a session uses the acts. The arguments and their defaults, every answer, every refusal and the full list of limits are in the [reference](reference.md#working-sessions-begin-claim-and-end).

> [!IMPORTANT]
> The protocol is advisory. Nothing requires a session to call `begin`, `claim` or `end`. An edit made without a claim commits to the default branch as it does today. A session that stops before `end` leaves only what git shows: an open claim, or files not committed.

## The shape of a session

1. Run `begin` on the topic. It recommends one work item.
2. If the recommendation is a goal or a gap, preview its claim, then make it.
3. Write on the claim, passing its `candidate` to `write_page` and `store_source`, and read it with `read_page`.
4. Preview `end` with the entry, then append the entry and settle the claim.

A session that finds an open claim in its recommendation continues that claim instead of starting new work.

## Start with `begin`

```bash
knotica improve session --topic build-journal
```

`begin` prints the topic's bearings and one recommendation. The bearings are the health checks that fail, the work in flight, the goals and gaps still open, the hot layer, the last journal entries and the recent commits. The recommendation names an item, the question or check behind it, and one line of why. `begin` reads the vault only. It calls no model, reads no clock and writes nothing.

The recommendation takes the first answer that applies to the caller, in a fixed order. An open claim always comes first, so the next session continues it before it starts anything else. The order is listed in the [reference](reference.md#the-recommendations-order).

Some health checks are a person's act. Every caller sees them in the health list, with `cleared_by` naming who clears each one. A check that only a person clears is recommended to a person alone. The reference lists the twelve checks and what fails each.

If one of the sources of the bearings cannot be read, the health answers `unreadable` with a reason, and no partial list. The reference explains which check each source feeds.

## Claim the item with `claim`

```bash
knotica improve session claim --topic build-journal --work-item g-002
knotica improve session claim --topic build-journal --work-item g-002 --apply
```

The work item is a goal's or a gap's id, or a name of 1 to 64 letters, digits, `.`, `_`, `/` or `-`. Without `--apply` (on the tool, `mode=dry-run`, the default), `claim` answers the branch it would make and writes nothing. With `--apply` it makes two things:

- a branch named `work/claim/<topic>/<item>`;
- a copy of the vault on that branch, in the vault's `.knotica/worktrees/<topic>/` folder. The answer gives its absolute path as `copy`.

`claim` makes no commit. The vault's own checkout and the default branch stay as they were. A claim is a branch of this vault's local repository and is never pushed, so a shared vault has one writing machine at a time.

A claim starts from the default branch's tip. It starts from the item's refused work instead when that work awaits rework, as described under [Rework](#rework-refused-work).

**One claim per item.** A second claim of the same item is refused with `CLAIM_HELD`. The refusal names the open claim and whoever holds it, as far as git shows. A claim cannot sit beside another whose name is the same once letter case is folded, or one of whose path segments it is a prefix of. To continue a claim instead, pass its `candidate` to the write and read tools, and name its item when you end.

**Claims exclude claims, not writers.** Anyone who knows an open claim's handle can still write on it or end it. Principals are declared by the caller and are not proven.

## Write on the claim

Pass the claim's `candidate` to `write_page` and `store_source`. Each write commits on the claim's branch, from the copy, one commit per write. The default branch does not move.

`read_page`, given the handle, reads the page as the claim holds it. Every other read sees only the default branch: search, `query`, the status reads and the rest of `begin`. A page written on a claim is therefore invisible to those reads until the claim is published and the gate merges it.

A write names a claim of its own topic only. A write that names a claim of another topic is refused with `INVALID_ARGUMENT`. A commit a person makes by hand inside the copy is not stopped.

## End with `end`

```bash
knotica improve session end --topic build-journal --entry-title "Checked the gap list" --entry-body "What happened, what is left."
knotica improve session end --topic build-journal --work-item g-002 --claim-outcome publish \
    --entry-title "Sourced the timeline" --entry-body "What happened, what is left." --apply
```

`end` appends one journal entry. The title is one line of 1 to 100 characters. The body is 1 to 2,048 bytes. The entry is one commit on the default branch, and it changes the topic's journal and the vault's `log.md`. Without `--apply` (the default) `end` writes nothing and lists each condition that would refuse it.

A `--work-item` with an open claim needs an outcome, and no outcome is chosen for you:

- `--claim-outcome publish` hands the claim's commits to the gate as one change. A claim that holds no commit is removed instead. The claim's copy is removed, and its branch moves to `loop/c/<topic>/work-<item>.<sha12>`, where `sha12` is the first twelve characters of its tip.
- `--claim-outcome keep_open` leaves the claim as it is. The next `begin` recommends it first.

`end` refuses to apply while a condition of an unclean exit holds. It writes nothing then, and names every condition with its fix. The [reference](reference.md#the-unclean-exit) lists the conditions. A dry run shows the same ones.

If the entry is committed but the claim cannot move, `end` refuses with `GIT_ERROR`. The entry stands and the claim stays open. Call `end` again with the same arguments. It appends a second entry and publishes the claim.

`end` judges no content. It does not check that the item is done or that the entry is true. Only a goal's check closes a goal, and only the gate merges published work. `end` also does not predict a conflict between published work and the default branch. The gate refuses such a merge and keeps the work.

## How published work is judged

Published work waits at its `loop/c/` name until the gate judges it. The gate runs on a topic switched on for the loop, or in a person's loop run. It judges a topic's work only from that topic's own runner, and only while the vault's checkout is on the default branch. With no frozen baseline for the topic it evaluates and merges nothing. It still judges the floors, and the work keeps waiting unless a refusal below needs no evaluation.

The floors come first: four checks that call no model, on what the merge would land. Their verdict is recorded whatever it says. A failed floor refuses the work only when the topic's floors' switch is `on`, and then nothing is evaluated or billed. Work that cannot be merged is refused before the evaluation too. The floors judge again just before the merge when the wiki or the switch has changed. The [reference](reference.md#how-a-source-ends-at-the-gate) gives the whole order.

When no failed floor refuses the work, the reading is not worse than the baseline, the merge does not conflict, and the merge guard allows every file, the gate makes one `--no-ff` merge commit of the published tip. The merge holds every commit of the work, so the default branch gains one commit for the session. The gate writes its own loop-state records as well, and they change no page or source. When the loop has a push remote, the gate pushes the default branch after a merge.

Otherwise the gate keeps the work. It renames the branch to a `work/refused/` name, or to a `work/failed/` name when its evaluation raised, with every commit kept. It merges nothing. The [reference](reference.md#branch-names-and-the-gates-records) lists the reasons a refusal can name.

The gate judges a published tip once. No knotica unit adds a commit to published work, so nothing makes the gate judge it again. A commit a person makes on it by hand makes the gate judge it again. An item that spans several sessions, each ending with `keep_open`, is judged once, when one of them publishes it. Republishing a tip unchanged is judged again, because the verdict on the tip removes its entry.

## Rework refused work

Refused and failed work stays under its own name. `begin` lists it as work awaiting rework, and the health check for it names claiming the item again as the fix. For work the floors judged, `begin` also shows which floors failed and their first findings.

Claim the item again. The new claim starts from the newest refused or failed work of the item, and the answer names that work as `restored_from`. Make the fixes on the claim, then publish it. The gate judges the whole as one change.

A claim of an item that has published work waiting at the gate starts from the default branch instead, and the answer carries a note that the published work awaits the gate.

## The closing line of the entry

The last line of an entry's body records what the bearings did not give the session:

```text
Needed beyond the bearings: none
```

When the session had to look something up before it could choose or start its work item, and the bearings did not hold it, the line names one item for each thing, with what was needed and where it was found:

```text
Needed beyond the bearings: <what was needed> (found in <where>); <what was needed> (found in <where>)
```

The pages and sources that the work itself writes are not listed. Nothing in the code checks for this line. The plugin command `/knotica:end` drafts it and asks the person to use it or edit it. The line is read from committed journal entries by the [session protocol measurement](../.ai-state/measurements/SESSION_FALSIFIER.md).

## The plugin commands

- `/knotica:begin [topic] [vault]` runs `begin`, shows the recommendation with each failing check's cleared-by, and offers the claim. It claims only when the person chooses an item.
- `/knotica:end [topic] [work-item] [vault]` runs a dry run first, asks the person for the outcome and the entry, and ends only on the person's yes.

Neither command claims an item or ends a session without the person's choice in the conversation.

## Keep a claim open

`keep_open` leaves the claim's branch and its copy as they are. The next `begin` on the topic recommends the open claim first, whoever made it and whether it was kept open on purpose or left by a session that stopped. The claim's holder is known only from the principal block of its own commits, so a claim with no commits names no holder.

When two sessions run on one topic at the same time, the second session's `begin` recommends the first session's open claim. The protocol does not solve that case.
