# SPEC — knotica session protocol: `begin` with eight bearings and one recommendation, a claim that is a branch, an `end` that refuses an unclean exit, and a gate that judges published session work as one change

| Field | Value |
|---|---|
| **Feature** | A session on a topic gets its bearings and exactly one recommended work item from one read-only call, `begin`. It may claim that item as a work-in-progress branch with a copy of the vault of its own, which no second claim can take. It ends through one call, `end`, which refuses an unclean exit, appends one progress entry in one commit, and then publishes the claim's commits to the gate as one change or keeps the claim open. The gate judges published work as a kind of its own: merged as one merge commit when it is not worse, and otherwise kept whole for rework. The overview shows each topic's work in flight. |
| **Status** | Built on the side branch `wip/session-protocol` on 2026-12-18 (base `c43f068`; last code commit `2d3f79d`; 83 commits, 123 files, +20,993 and -547 lines before the landing records; 16 new modules and 43 new test files); landed on the integration branch `docs/memory-core-roadmap` by fast-forward and not yet merged to `main`. The plan ran as 54 steps in ten lanes, each lane in a clone of its own under its own slug, with six steps added during the build (17a, 22a, 32a, 36a, 48a, 49a): drivers bound first, a trial of the gate before any gate code, a serial foundation lane, then the reads, the writes, the gate and the overview in parallel, the surfaces, the pins and the documents. 63 agent runs were charged, against quotes of 32 to 40 at the intake, 40 to 50 after the specification and 45 to 55 with the plan. |
| **Tier** | Full |
| **Sources** | The pipeline's `SYSTEMS_PLAN.md` (24 requirements, 52 acceptance criteria, four dated amendments), its `INTERFACE_DESIGN.md` (the public contract), its `ACCEPTANCE_TESTS.md` (268 scenarios in six files), its `traceability.yml` (583 entries, merged from six lane fragments), its `IMPLEMENTATION_PLAN.md` (the coordinator's thirteen amendments and rulings) and its `VERIFICATION_REPORT.md` |
| **Date** | 2026-12-18 |

Roadmap step: "Session protocol" in `ROADMAP.md` § 10 (step 2.2).

## Goal

A session on a topic gets its bearings and exactly one recommended work item from one read-only call. It may then claim that item as a work-in-progress branch that no second claim can take. It ends through one call that refuses an unclean exit and appends one progress entry in one commit. That call then does what the session says with the claim: hands its commits to the gate as one change, or keeps it open for a later session.

## Acceptance criteria

Every criterion except AC-47 and AC-48 is verified on a scratch vault that a test builds. The test writes whatever goal list, journal, hot layer, gaps, claims and history the criterion needs, and, wherever a model would be asked, uses `FakeLLMClient` or a deterministic stand-in that calls no model and bills nothing. None of these criteria reads the owner's vaults.

**Landed steps' acceptance tests.** A landed step's acceptance test may hold a pin on a total or a closed set that this step grows by necessity: the census totals, the fields of the overview's row, the set of error codes, and the count of plugin commands. Each such pin may move by exactly what this step adds, and each move is listed in the step's archive. No other line of a landed acceptance test changes.

"Writes nothing" means: no commit; no branch or other ref created, moved or deleted; no file that git tracks changed; and no file created that git would show as untracked. Files that git ignores are not counted, and neither are git's own internal files.

**The bearings (`begin`)**

- [ ] AC-01 (REQ-01): On a topic that holds a goal list, a journal, a hot layer, gaps, claims and commits, `begin` answers all eight bearings and exactly one recommendation in one call, on the tool surface and on the command line.
- [ ] AC-02 (REQ-01): On a topic that has no journal, no goal list, no hot layer, no gap record and no claim, `begin` does not refuse. Every bearing is present in its stated state: `absent`, an empty list with zero counts, or not tracked.
- [ ] AC-03 (REQ-01): Make one record unreadable at a time: a journal that is not UTF-8, then a malformed goal list. Its bearing reads `unreadable` with its reason, and every other bearing is answered as it is on the same topic with that record readable.
- [ ] AC-04 (REQ-01): In every vault state the suite builds for these criteria, `begin` writes nothing.
- [ ] AC-05 (REQ-01): `begin` refuses an unknown topic with `TOPIC_NOT_FOUND` and an installation with no vault configured with `NOT_CONFIGURED`, writing nothing in either case.
- [ ] AC-06 (REQ-01, REQ-21): `begin` is of class `read`. A principal of each of the four kinds gets the bearings, and so does a principal under a test policy that grants only `read`.
- [ ] AC-07 (REQ-02): The progress tail equals the answer of `progress.read` on the tool surface for the same topic at its default limit, `topic` included and `next_stage` left out, in each of the states `absent`, `present` (with more than five entries) and `unreadable`.
- [ ] AC-08 (REQ-03): The topic has 15 commits that change its files, and the history also holds 5 commits that change only another topic and 2 that change only the vault's own files. The recent commits are the 10 newest of the 15, newest first. Each shows its id, its time, its subject, and the principal's kind and id when the commit carries a principal block. A commit made without that block shows no principal.
- [ ] AC-09 (REQ-04): The topic has 12 approved goals. One passes, 3 have failed a check and 8 were never checked. The bearing reads `counted` with `passing` 1 and `total` 12, and 11 failing, and lists the first 10 failing goals in the goal list's order. Each listed goal shows its rank, its question, the number of checks run, and its last verdict and time when it has one.
- [ ] AC-10 (REQ-04): With no goal list (`absent`), and again with a charter whose goals were never approved (`none_approved`), the bearing gives that state and says that approving a goal list is a person's act.
- [ ] AC-11 (REQ-05): The topic's gap record holds:
  - open `measured` gaps whose quality changes have sizes 0.3, 0.1 and 0.3;
  - open `reported` and `retracted` gaps detected at two different times;
  - one `resolved` gap and one `dismissed` gap;
  - one line that cannot be read.

  The bearing counts the open gaps by origin, with their total, and leaves out the resolved and dismissed ones. It lists the measured gaps first by the size of their change, largest first, ties broken by id; then the unmeasured gaps, the most recently detected first. The unreadable line is skipped and nothing refuses.
- [ ] AC-12 (REQ-06): The hot-layer bearing equals the answer of `hot.read` on the tool surface for the same topic, `topic` included and `next_stage` left out, in each state: absent, present, present but stored over the cap, and unreadable.
- [ ] AC-13 (REQ-07): The budget bearing reads not tracked. It gives 5,000,000 tokens and 10 US dollars, each labelled as the ceiling of one evaluation run. No field of `begin`'s answer is named or labelled as an amount remaining, left, spent or a balance. On the lean installation, without the `evals` extra, the bearing is the same.
- [ ] AC-14 (REQ-08): A vault with no condition holding shows every check of the health check as ok. For each of the twelve checks, a vault built so that only that condition holds shows exactly that check failing, in its place in the list, with whose act clears it and its fix.
- [ ] AC-15 (REQ-08): Checks 7 to 12 fail exactly when the attention rule raises their signal for the topic on the same vault. This is shown on vaults that raise each signal and on a vault that raises none.
- [ ] AC-16 (REQ-09): The topic has two open claims (one holding commits, one holding none), one published work item awaiting the gate and one refused work item. The work-in-flight bearing lists each under its state with its work-item name and branch. The claim that holds commits shows its count, the principal of its first commit and the time of its newest. Once the refused item is claimed again, it no longer counts as awaiting rework.

**The recommendation**

- [ ] AC-17 (REQ-10): Each vault state below yields the recommendation shown, once for a caller declared `agent` and once for a person.

  | Vault state | Recommended to `agent` | Recommended to a person |
  |---|---|---|
  | (a) two open claims, a file of the topic changed and not committed, a failing goal and an open gap | the open claim whose branch's newest commit is older | the same |
  | (b) no claim; a file of the topic changed and not committed; a failing goal; an open gap | that condition (check 3) | the same |
  | (c) no claim; the instrument changed without a person's act; a failing goal | the failing goal | the changed instrument (check 10) |
  | (d) no claim and no failing check; goals g-001 (claimed and published, awaiting the gate), g-002 and g-003 failing | g-002 | g-002 |
  | (e) no claim, no failing check, no failing goal; two open gaps | the first gap in the bearing's order that is not in flight | the same |
  | (f) no claim, no failing check, no failing goal, no open gap | nothing to do, with its reason | the same |
  | (g) only the canary alarm fired | nothing to do; the alarm shows in the health check | the canary alarm (check 11) |
- [ ] AC-18 (REQ-10): Every recommendation names its kind, the principal kind it was judged for, and one line of reason. When its kind is a claim, a goal or a gap, it also names the work-item name. An undeclared call is judged for a person.
- [ ] AC-19 (REQ-10): For every vault state the suite builds, the recommendation made to a caller that is not a person never names a check that is a person's act.

**Determinism, cost and bounds**

- [ ] AC-20 (REQ-11): Two calls of `begin` with the same arguments on an unchanged vault give the same answer, with the injected clock moved by one day between them.
- [ ] AC-21 (REQ-11): Run `end` with dry-run twice in the same state. The two answers differ only in the entry's time and its id.
- [ ] AC-22 (REQ-11): `FakeLLMClient` records no request during any call of `begin`, the claim or `end`, and none of these calls writes a spend or evaluation record.
- [ ] AC-23 (REQ-11): The scratch vault has 10,000 pages in the topic and 1,000 commits. On it, `begin`, a claim with apply, and `end` with dry-run and with apply each return within 60 seconds.
- [ ] AC-24 (REQ-12): A goal's sibling question holds a unique marker, tested once before the goal closes and once after its first close. No answer of `begin`, the claim or `end`, on either surface and in either mode, holds the marker, the sibling's length, or a digest of the sibling.

**The claim**

- [ ] AC-25 (REQ-13): For an item with no refused work awaiting rework, a claim with apply creates the item's branch from the default branch's tip, answers its handle, and says it started from no refused work. It makes no commit. The default branch does not move, and the vault's own checkout stays on the default branch with every tracked file unchanged and no new file shown. The answer names where the claim's own copy lies, and that copy is on the claim's branch.
- [ ] AC-26 (REQ-13): A claim with dry-run answers the handle it would create and writes nothing.
- [ ] AC-27 (REQ-13): A second claim of the same item is refused, and so is a claim whose name differs only in letter case. The refusal carries a code that is not `INVALID_ARGUMENT`, names the item and the open claim's branch, and writes nothing. When the open claim holds commits, the refusal names the principal of its first commit and the time of its newest. When it holds none, the refusal says that git shows no holder.
- [ ] AC-28 (REQ-13): Two claims of one item started together from two processes: exactly one succeeds and the other is refused as held.
- [ ] AC-29 (REQ-13): A claim is refused, writing nothing, for each of these: an empty name; a name of 65 characters; a name holding a character outside the work-item alphabet; a name a branch cannot carry (two dots in a row, a trailing dot, a trailing slash, a part that begins with a dot, a name ending in ".lock"); an unknown topic; and a build below the vault's writer floor. Each refusal names its cause and its fix.
- [ ] AC-30 (REQ-14): `write_page` with an open claim's handle as `candidate` lands one commit on the claim, and the default branch does not move. While the claim is open, `write_page` with `candidate` empty commits on the default branch, as it did before the step.
- [ ] AC-31 (REQ-14): After `end` has published or removed a claim, `write_page` passing that claim's handle is refused, writing nothing. The refusal says that no open claim has that handle and that a claim is how work continues. After an `end` that keeps a claim open, `write_page` passing its handle still writes on the claim. `write_page` passing an open ingest session's branch still writes there, as it did before the step.
- [ ] AC-50 (REQ-13, REQ-18): g-001's published work, holding pages P1 and P2, was refused. A claim of g-001 with apply holds the refused work's commits, and its answer names that refused work. The refused work's branch keeps its commits unchanged, and it no longer counts as awaiting rework. When the new claim writes one page and is published:
  - if the gate merges it, the default branch holds P1, P2 and the new page, and the refused work is still kept unchanged and not awaiting rework;
  - if the gate refuses it, the new refused work awaits rework, and the earlier refused work is still kept unchanged and not awaiting rework.
- [ ] AC-51 (REQ-14, REQ-16): Session A writes page P on claim c and ends with keep open. Session B, using only knotica's tools, reads P with `read_page` given c's handle and gets A's version. `read_page` with no handle still gives the default branch's version of P, or refuses as before when P is not there. `read_page` given a handle that names neither an open claim nor an open ingest session is refused, writing nothing.
- [ ] AC-52 (REQ-14): Gap item q has an open claim. `store_source` with q's handle as `candidate`, then `write_page` with the same handle, land one commit each on the claim, and the default branch does not move. After an `end` with the outcome publish, the published work holds both. `store_source` with `candidate` empty still stores on the default branch as before; with an open ingest session's branch it still stores there as before; with a handle naming neither, it is refused, writing nothing.

**The end (`end`)**

- [ ] AC-32 (REQ-15): For each of the five conditions of the unclean exit, a vault is built in which only that condition holds. Each is tested with the outcome publish, and conditions 1 to 4 also with the outcome keep open. In each case, `end` with dry-run answers the condition, with its fix, and writes nothing. `end` with apply refuses with a code that is not `INVALID_ARGUMENT` and names the condition and its fix. Nothing is written: no entry, no commit, and the claim unchanged. Condition 4 is built by changing a file in the copy that the claim's answer names.
- [ ] AC-33 (REQ-15): When three conditions hold at once, the refusal names all three.
- [ ] AC-34 (REQ-15): Only condition 5 holds, and the outcome is keep open. `end` with apply does not refuse. It appends the entry in one commit, keeps the claim exactly as it was, and its answer reports condition 5 as a note naming the files and the fix. The dry-run answers the same note and writes nothing.
- [ ] AC-35 (REQ-15): None of the following refuses `end`: another topic's file changed and not committed; commits not pushed; a lint violation in the topic; a file that git ignores; a failing goal.
- [ ] AC-36 (REQ-16): A clean `end` with apply, naming a claim that holds commits and the outcome publish, does all of the following:
  - appends one entry, and every byte of the journal before the entry is unchanged;
  - makes exactly one new commit, on the default branch, carrying the caller's principal and the operation `progress-append`;
  - publishes the claim with its commits unchanged, removes the claim's copy, and answers that it was published, with the branch's new name;
  - adds no commit to any other branch.
- [ ] AC-37 (REQ-16): A clean `end` naming a claim that holds no commits, with the outcome publish, appends the entry in one commit, removes the claim and its copy, and answers that it was removed.
- [ ] AC-38 (REQ-16): A clean `end` naming no work item, or naming an item that has no open claim, given no outcome, appends the entry in one commit, moves no branch, and answers none for the claim.
- [ ] AC-39 (REQ-16, REQ-10): A clean `end` with apply, naming a claim that holds commits and the outcome keep open, does all of the following:
  - appends one entry whose `work_item` is the item;
  - makes exactly one new commit, on the default branch;
  - keeps the claim and its copy exactly as they were: same branch name, same newest commit, the copy where the claim's answer named it, and no branch created, moved or deleted;
  - answers that the claim was kept open.

  The next `begin` on the topic recommends that claim, and a later `end` that names it with the outcome publish publishes it. The same holds for a claim that holds no commits, which stays open.
- [ ] AC-40 (REQ-17): An `end` naming an item that has an open claim, with no outcome given, is refused with `INVALID_ARGUMENT` in both modes, writing nothing. The refusal names the two outcomes, publish and keep open.
- [ ] AC-41 (REQ-17): An `end` that gives an outcome while naming no work item, or while naming an item that has no open claim, is refused with `INVALID_ARGUMENT` in both modes, writing nothing. The refusal says that there is no open claim to publish or keep.
- [ ] AC-42 (REQ-17): For each title, body or work-item name that `progress.append` refuses, `end` refuses with the same code (`INVALID_ARGUMENT`) and names the same rule, writing nothing. It also refuses an unknown topic, an unreadable journal and a build below the writer floor, writing nothing. With apply, it answers `LOCK_BUSY` when the vault's lock is held past its wait.

**The gate, the control center and the surfaces**

- [ ] AC-43 (REQ-18): The gate runs a loop pass on a published work item that holds three commits, with a frozen baseline and an evaluation that calls no model and bills nothing (a deterministic stand-in, as the landed gate scenarios use).
  - When the work is not worse, the gate merges it in exactly one merge commit, which holds the three. Every other commit the pass adds to the default branch changes no page or source of the topic. A second pass does not judge the work again.
  - When the work is worse, the gate keeps it with all three commits unchanged. It is not deleted, the arena does not start, it is no longer listed as published work awaiting the gate, and `begin` lists it as refused work awaiting rework.
  - When the work changes the goal list, the merge guard refuses the merge. The pass answers a result, not an error. The work is kept with all three commits unchanged, is no longer listed as published work awaiting the gate, and is listed by `begin` as refused work awaiting rework.
  - When the evaluation raises, the work is kept the same way, the pass answers a result and not an error, and `begin` lists it as refused work whose evaluation failed.
  - Refused work whose item is claimed again and published with no new commit is judged again on the next pass.
- [ ] AC-44 (REQ-19): An open claim's newest commit is dated more than 24 hours before the test. After a loop pass on the topic, and after an ingest session on the topic is opened and submitted, the claim is still open with the same commits.
- [ ] AC-45 (REQ-20): On a scratch vault where one topic has two open claims, one published work item and one refused work item, the overview's row for that topic reports 2, 1 and 1. A topic with none of them reports zeros. The dashboard shows the three numbers where it shows that topic's row. A landed step's pins on the overview's row move only as "Landed steps' acceptance tests" above allows.
- [ ] AC-46 (REQ-21, REQ-22): All of the following hold:
  - The census grows by exactly six units from the step's base: two `read`, four `write`. Each new unit has a class.
  - The number of published tools and the top-level command names are as at the base.
  - The set of error codes grows by at most two.
  - For each act, the command line with `--json` prints the same fields and values as the tool's answer for the same arguments.
  - The plugin has two more commands than at the base: one that starts a session through `begin`, and one that ends it through `end`. The end command shows a dry run before any apply, asks for the outcome when the item has an open claim, and asks what the session needed beyond the bearings, giving the line's fixed words "Needed beyond the bearings:".
  - On the lean installation, the server imports and lists its tools with no package of the `evals` extra loaded, on Python 3.12 and on 3.13.
  - `harness_version` is unchanged, the merge guard's list is unchanged, and no unit of the step writes a goal list, charter, golden set, canary, baseline, band, autonomy or loop-state file.
  - `make verify` passes.

**Observed after the build, on the real vault**

- [ ] AC-47 (REQ-23, the step's "See"): From the step's closing onward, every session of the coordinator on `build-journal` of `knotica-memory` (principal `agent`, id `coordinator`) leaves one entry made through `end`. This is observed in that topic's journal, and no call is billed.
- [ ] AC-48 (REQ-23): The falsifier's record, under `.ai-state/measurements/`, is committed before the first of those sessions. It counts the entries of every principal that carry the line. The falsifier is read by its rule.
- [ ] AC-49 (REQ-24): The documents and records listed in REQ-24 hold what it lists.

**What depends on real data.** These criteria show nothing unless the record family they read exists. Each test therefore builds that family on its scratch vault:

- the journal: AC-07, AC-21, AC-36 to AC-42;
- the goal list: AC-09, AC-10, AC-17 (d), AC-24;
- the gap record: AC-11 and AC-17 (e);
- the hot layer: AC-12;
- claims and published work: AC-16, AC-17 (a), AC-25 to AC-45, AC-50 to AC-52;
- a frozen baseline and an evaluation: AC-43.

None of these families exists yet on the owner's vaults. A real `begin` there today would show those bearings in their empty states, and would recommend only from claims, checks and gaps. Only AC-47 and AC-48 need the real vault, and they are read after the build.

## Requirements

### Observable Surface

These are the names a requirement may cite. Each one is already public, or is fixed by the roadmap or by the owner. Each act's name on each surface, its lane or command group, and its arguments' names belong to the design, with the interface designer. The plain words "the claim", "the bearings" and "the recommendation" stand in until the design names them.

- `begin`, `end`: the roadmap's names for the session's two acts. `begin` reads the bearings and gives the one recommendation; `end` ends the session. The third act, claiming a work item, is called "the claim" here.
- `topic`, `vault`: the explicit arguments of every unit that touches a vault. `mode`, with `dry-run` (the default) and `apply`: the two modes every write in the codebase has.
- `entry_title`, `entry_body`, `work_item`: the arguments of `progress.append`. `end` applies their rules to its entry.
- `progress.read`, `progress.append`, `hot.read`, `goals.read`: existing units of step 2.1. `progress.md`, `HOT.md`, `goals.json`: the topic's journal, hot layer and goal list.
- `write_page` with its argument `candidate`: the existing write path onto a branch that already exists. `store_source`, which takes `candidate` in the same way. `read_page`: the existing read of one page. `search`: the existing search. `query`: the existing billed tool that answers with citations.
- `next_stage`: the routing hint a lane adds beside a read's answer, naming the stage that follows.
- `goals`: step 2.1's pass-rate field, with its states `absent`, `none_approved`, `counted` and `unreadable`, and its numbers `passing` and `total`. `present`: the state of a record that exists and can be read.
- `measured`, `reported`, `retracted`: the origins of a gap. `open`, `resolved`, `dismissed`: its statuses.
- `refused_rework`, `arena_aborted`, `baseline_unreachable`, `instrument_changed`, `canary_alarm`, `unattended_commits`: existing kinds of attention signal. `blocked`, `waiting`: their urgencies.
- `human`, `agent`, `gate`, `policy`: the four principal kinds. `owner`: the id given to an undeclared call. `coordinator`: the id the first real sessions declare. `principal_kind`, `principal_id`, `--principal-kind`, `--principal-id`: how a principal is declared on each surface.
- `read`, `write`, `operate`, `admin`, `instrument`: the capability classes.
- `Knotica-Operation`: the commit trailer naming a commit's operation. `progress-append`: its value for a journal append.
- `INVALID_ARGUMENT`, `TOPIC_NOT_FOUND`, `NOT_CONFIGURED`, `ACCESS_DENIED`, `LOCK_BUSY`, `RECORD_UNREADABLE`, `WRITER_FLOOR`: existing error codes.
- `knotica`: the command line. `--json`: its machine-readable output. `knotica status --nudge`: the one call made by the session-start hook. `vault` with its action `overview`, and `knotica overview`: the control center's read.
- `/knotica:charter`: the plugin's existing charter command.
- `FakeLLMClient`: the test double of the model client.
- `evals`: the package's optional extra. `mcp` and `pydantic`: the two runtime dependencies of the lean installation. `harness_version`: an evaluation's pin.
- `make verify`, `docs/reference.md`, `docs/architecture.md`, `.ai-state/DESIGN.md`, `.ai-state/TEST_TOPOLOGY.md`, `ROADMAP.md`: the documents this step updates. `.ai-state/measurements/`: the folder of measurement records.
- `knotica-memory`, `build-journal`: the evidence base, and its topic for build experience.

### Terms

- **Session.** A session is one conversation of one client on one topic of one vault. Knotica keeps no record of it: `begin` and `end` know only their arguments and what the vault shows. Nothing makes a client call either act, so the protocol is advisory until a worker calls it (step 3.4).
- **Person.** A person is a caller whose declared principal kind is `human`. A call that declares no principal is the owner, a person, as it is on every other unit.
- **Work item.** A work item is named by a work-item name. That is a name `progress.append` accepts as `work_item` (1 to 64 letters, digits, dots, underscores, slashes and hyphens) that a branch can also carry. A goal's work-item name is its id and a gap's is its id. Any other name is a free item. Two names that differ only in letter case name the same item.
- **Claim.** A claim on a work item is the item's work-in-progress branch in the vault. It is open from the moment it is made until an `end` with the outcome publish ends it, by publishing it or removing it. While it is open, a claim has a copy of the vault of its own, on its branch (REQ-13). A claim holds commits when its branch has commits that the default branch does not.
- **Outcome.** When `end` names an item that has an open claim, the caller states one of two outcomes. Publish ends the claim. Keep open leaves the claim exactly as it was, for a later session.
- **Published and refused work.** Published work is a claim that `end` handed to the gate. It awaits the gate until the gate merges or refuses it. Refused work is published work that the gate refused, or whose evaluation failed, and it is kept. Refused work awaits rework while its item has no open claim and no later published work, so at most one refused work of an item awaits rework at a time. Refused work is kept in every case: when its item is claimed again, and when that later work is merged or refused in turn. Once a later claim of its item exists, it never again awaits rework.
- **In flight.** An item is in flight when it has an open claim, published work awaiting the gate, or refused work awaiting rework.
- **The topic's files.** These are the topic's pages, its sources and its records, the journal and the hot layer included.
- **Writes nothing.** To write nothing is to make no commit; to create, move or delete no branch or other ref; to change no file that git tracks; and to create no file that git would show as untracked. Files that git ignores are not counted.
- **Refusals.** Every refusal of the step's units names its cause and its fix. When the fix is a person's act, it says so and says to ask the person. It never tells a caller to declare itself as a different principal (decision of 2026-12-07).

### Scope and limits

- **In scope:**
  - the bearings and the one recommendation;
  - the claim, which starts from the item's refused work when it has some;
  - working on a claim: writing pages and storing sources through the existing write path, and reading a page from the claim;
  - `end`;
  - the gate's judgement of published work;
  - the work in flight in the control center;
  - each act's command-line form and two plugin commands;
  - the falsifier's record.
- **Out of scope.** Each of these belongs to a later step or is left out on purpose:
  - putting every edit on a branch (step 3.7);
  - a tracked budget for a session or a day (step 3.3);
  - a worker that calls the protocol (step 3.4);
  - any hook: the session-start hook keeps its one call, and no hook runs when a session stops;
  - the floors of step 3.1 applied to published work;
  - pushing or fetching a vault (step 3.7);
  - a sweep of old claims, and a way to abandon a claim that holds commits;
  - a change to the attention rule;
  - a billed call of any kind by the step's units.
- **Limit: advisory.** Nothing forces a session to call `begin`, the claim or `end`. Edits made without a claim commit to the default branch as they do today. A session that never ends leaves only what git shows: an open claim, or files not committed.
- **Limit: a claim excludes claims, not writers.** A second claim of an item is refused. Anyone who knows an open claim's handle can still write on it or end it. Principals are declared by the caller, not proven.
- **Limit: a live session and an abandoned one look the same.** An open claim is recommended first to the next session, whoever made it, and whether it was kept open on purpose or left by a session that never ended. Its holder is known only from the principal block of its own commits, so a claim with no commits names no holder. When two sessions run on one topic at the same time, the second session's `begin` recommends the first session's open claim. This step states that case and does not solve it.
- **Limit: one machine.** Claims are branches of the vault's local repository and are never pushed. Until step 3.7, a shared vault has one writing machine at a time (decision of 2026-12-05).
- **Limit: the gate judges only when it runs.** It runs on a topic switched on for the loop, or in a person's loop run. With no frozen baseline it judges nothing, and published work waits until it does.
- **Limit: "judged once".** An item that spans several sessions, each ending with keep open, is judged once, when one of them publishes it. Published work is judged once because no knotica unit adds a commit to it. A commit made on it by hand makes the gate judge it again.
- **Limit: `end` judges no content.** It does not judge whether the work item is done or whether the entry is true. Only a goal's check closes a goal, and only the gate merges published work. `end` also does not predict a conflict between published work and the default branch; the gate refuses a merge that conflicts, and keeps the work.
- **Limit: an interrupted end.** If an `end` with the outcome publish fails between the entry's commit and the claim's move (a crash, or a killed process), the entry stays committed and the claim stays open, and the next `begin` recommends that claim first. Every refusal comes before anything is written or moved.
- **Limit: keep open and the merge guard.** Keep open never refuses a claim whose commits change a file that no merge may bring in. It reports that as a note (REQ-15), and the refusal comes only when the claim is published.
- **Limit: bounded bearings.** The bearings carry five journal entries, ten commits, ten failing goals, ten open gaps and twenty of each kind of work in flight, each with its total. A session that needs more reads more through the existing reads. Whether it routinely does is what the falsifier reads.
- **Limit: a quick check.** The health check runs no lint pass, reads no page's content and contacts no remote. It cannot see lint violations, broken links or another machine's work.
- **Limit: the recommendation follows the owner's order and nothing else.** It does not weigh cost, size or value.
- **Limit: only one read sees a claim.** Only `read_page`, given a claim's handle, and `begin`'s work in flight read a claim. Every other read sees only the default branch: search, `query`, the status reads, and every other bearing of `begin`.
- **Limit: a copy changed by hand.** What happens to a claim whose copy a person removed or moved by hand is not specified. Condition 4 of REQ-15 covers only changes not committed inside the copy.
- **Limit: "never".** Every "never" and "no unit" below covers only the routes knotica offers. It never covers a person editing files or git by hand.

### The falsifier's reading (approved by the owner on 2026-12-17, with every principal counted)

The roadmap's falsifier is: "Sessions that routinely need information the bearings do not carry." The rule reads it from committed journal entries, not from anyone's memory.

- **Sessions read.** The entries of the journal of `build-journal` of `knotica-memory` committed after the commit that lands this step's tracker row, in the journal's order, whatever their principal. The owner's sessions count as well as the coordinator's. One entry stands for one session; that is the protocol's own rule.
- **What each session records.** Its entry's body holds one line that begins with the fixed words "Needed beyond the bearings:". The line ends either with "none", or with one item for each thing the session had to look up before it could choose or start its work item and that the bearings did not hold. Each item names what was needed and where it was found. What the work itself reads (the pages and sources it edits) is not listed.
- **Counted.** The first ten entries that carry the line, within 60 days of the landing commit. Entries without the line are not counted, and how many there were is reported.
- **Needing more.** A counted session needed more when its line names at least one item.
- **Verdict.** The first of these that applies:
  1. **cannot tell**, when fewer than ten entries within the 60 days carry the line;
  2. **fired**, when at least five of the ten needed more;
  3. **not fired**, when at most two of the ten needed more;
  4. **cannot tell**, otherwise.
- **Reported beside the verdict, descriptive only.** The counted entries and the entries needing more, each split by principal. The items grouped by what they name. Any group that three or more sessions name is reported as a candidate bearing.
- **When it is fixed and read.** The rule is fixed in a measurement record under `.ai-state/measurements/` before the first real session. It is read when the tenth counted entry lands, or on the 60th day if that comes first. The reading is recorded as a dated row of the roadmap's decisions, with the counts and the verdict.
- **What it cannot tell:**
  - A session that never calls `end` leaves no entry, so it cannot be seen.
  - The line is the session's own report. A session that did not notice what it lacked, or that worked around it silently, counts too low.
  - A listed item may really be the work's own content, filed as a missing bearing.
  - It reads one topic of one vault. It does not read the worker of step 3.4 or any other topic.
  - It counts the owner's and the coordinator's sessions together, so the verdict alone cannot say which of them needs more. Only the split reported beside it can, and ten sessions are too few to compare the two.
  - A person's entry carries the line only when the plugin's end command asks for it, or when the person writes it. A person who ends a session another way may leave entries without the line; those are not counted.
  - It says nothing about bearings that carry too much.
  - Ten sessions by two principals in one period are not independent samples.

### Part A: the bearings and the recommendation (REQ-01 to REQ-12)

### REQ-01: Asking for the bearings

**When** a caller calls `begin` with a `topic` and a `vault`, on the tool surface or on the command line,
**the system** does the following:

- It answers, in one call, eight bearings and exactly one recommended work item (REQ-10). The bearings are the progress tail (REQ-02), the recent commits (REQ-03), the failing goals by priority (REQ-04), the open gaps (REQ-05), the hot layer (REQ-06), the budget (REQ-07), the quick health check (REQ-08) and the work in flight (REQ-09).
- Each bearing is either a value or a stated state: `absent`, `unreadable` with its reason, or not tracked. A bearing is never a missing field, and a bearing that cannot be read leaves every other bearing answered.
- It refuses only three things: an unknown topic (`TOPIC_NOT_FOUND`), an installation with no vault configured (`NOT_CONFIGURED`), and a principal that is not granted its class (`ACCESS_DENIED`).
- It is of class `read`, so the shipped policy lets every principal kind call it.
- It writes nothing.

**so that** a fresh session gets its bearings from a tool in one call, on any topic, and getting them can never change the vault.

### REQ-02: The progress tail

**When** `begin` answers its progress tail,
**the system** answers exactly what `progress.read` answers on the tool surface for the same topic at its default limit: the five newest entries, newest first, with the total count and whether there are more. The bearing holds every field of that read's own answer, `topic` included, and none of the routing hints the lane adds beside it (`next_stage`, or any line naming a next act). It does so in each of the states `absent`, `present` and `unreadable`.
**so that** a session sees the last sessions' entries in a shape it already knows.

### REQ-03: Recent commits

**When** `begin` answers its recent commits,
**the system** does the following:

- It lists the ten newest commits reachable from the default branch's tip that change a file of the topic, newest first, or fewer when fewer exist.
- Each commit shows its id, its time, its subject, and the principal's kind and id when the commit carries a principal block. A commit without that block shows no principal.
- It leaves out commits that change only another topic's files or only the vault's own files.
- When the history cannot be read, the bearing is `unreadable` with its reason.

**so that** a session sees what last happened to its topic, and who did it, without reading the log itself.

### REQ-04: Failing goals by priority

**When** `begin` answers its failing goals,
**the system** does the following:

- It answers the topic's `goals` state as step 2.1's pass-rate field does: `absent`, `none_approved`, `counted` with `passing` and `total`, or `unreadable` with its reason.
- When the state is `counted`, it answers the number of failing goals and lists the first ten of them in the goal list's order. A goal fails when it does not pass, so a goal never checked fails. Each listed goal shows its id, its rank, its question, the number of checks run, and the verdict and time of its last check when it has one.
- When the state is `absent` or `none_approved`, it says that approving a goal list is a person's act, done through `/knotica:charter`.
- It never answers a goal's sibling question (REQ-12).

**so that** the session sees what the topic is trying to close, in the owner's order, and a goal's held-out question stays held out.

### REQ-05: Open gaps

**When** `begin` answers its open gaps,
**the system** does the following:

- It counts the topic's gaps of status `open` by origin (`measured`, `reported`, `retracted`), with their total and the number that the vault already answers.
- It lists the first ten open gaps in one fixed order:
  1. gaps with a measured quality change, the largest change by size first;
  2. then gaps without a measured change, the most recently detected first.

  Ties are broken by the gap's id. Each listed gap shows its id, its origin, its question and its detection time.
- It counts no gap that is `resolved` or `dismissed`.
- With no gap record, it gives zero counts and an empty list. A line it cannot read is skipped, as the status counts skip it.

**so that** the session sees the knowledge the topic is known to lack, in a fixed order the recommendation can follow.

### REQ-06: The hot layer

**When** `begin` answers its hot layer,
**the system** answers exactly what `hot.read` answers on the tool surface for the topic. The bearing holds every field of that read's own answer, `topic` included, and none of the routing hints the lane adds beside it (`next_stage`, or any line naming a next act). That is `absent`; `present`, with the text cut at the cap when it is stored over it, and with who wrote it and when; or `unreadable` with its reason.
**so that** everything the session-start print shows of the topic is also in the bearings, whole.

### REQ-07: The budget

**When** `begin` answers its budget,
**the system** does the following:

- It answers the state not tracked, and says in words that no budget for a session or a day is tracked yet.
- It gives as facts the default ceilings of one evaluation run: 5,000,000 tokens and 10 US dollars, each labelled as the ceiling of one run.
- No field of `begin`'s answer reads as an amount spent or remaining.
- The answer is the same on the full installation and on the lean one.
- The bearing is a stated state, so step 3.3 can later answer a tracked state in the same place, with amounts remaining, without removing or renaming anything this step answers.

**so that** no session mistakes a ceiling for a balance, and the budget arrives where step 3.3 will fill it.

### REQ-08: The quick health check

**When** `begin` answers its health check,
**the system** answers every check of one closed list, in the order below. For each check it gives the result (ok, or the condition, with how many things it counts where it counts any), whose act clears it, and its fix in words.

1. The vault's own checkout is on its default branch, not on another branch and not detached. Cleared by: anyone.
2. No merge is in progress in that checkout, and no file is left unmerged. Cleared by: anyone.
3. No file of the topic holds a change that is not committed in that checkout: a changed file, a deleted file, or a new file that git does not ignore. Cleared by: anyone.
4. The vault admits this build's writes: its writer floor is not above this build. Cleared by: a person.
5. The topic's journal, when it exists, can be read. Cleared by: anyone.
6. No refused work of the topic awaits rework (REQ-09). Cleared by: anyone.
7. No refused source candidate of the topic awaits rework (the `refused_rework` signal). Cleared by: anyone.
8. The topic's last arena race did not abort (the `arena_aborted` signal). Cleared by: anyone.
9. The topic's frozen baseline is reachable (the `baseline_unreachable` signal). Cleared by: a person.
10. The topic's instrument has not changed without a person's act (the `instrument_changed` signal). Cleared by: a person.
11. The topic's canary alarm has not fired (the `canary_alarm` signal). Cleared by: a person.
12. The topic has no flagged unattended commit (the `unattended_commits` signal). Cleared by: a person.

Checks 7 to 12 fail exactly when the attention rule raises their signal for the topic, decided from the same facts. The check runs no lint pass, reads no page's content, contacts no remote and asks no model.
**so that** a session learns, cheaply and before it starts, what is wrong that would block its work, and whose act fixes it.

### REQ-09: The work in flight

**When** `begin` answers its work in flight,
**the system** does the following:

- It lists the topic's open claims, its published work awaiting the gate, and its refused work awaiting rework. Each entry shows its work-item name and its branch's name.
- An open claim also shows how many commits it holds and, when it holds any, the principal of its first commit and the time of its newest.
- Published and refused work also show the time of their newest commit. Refused work also shows whether the gate refused it or its evaluation failed.
- It lists at most twenty of each kind, with each kind's total.

**so that** a session sees what is already taken, what waits on the gate and what came back refused.

### REQ-10: The one recommended work item

**When** `begin` recommends,
**the system** answers exactly one recommendation for the caller's principal kind: the first of these that applies.

1. An open claim of the topic: the one whose branch's newest commit is oldest, ties broken by work-item name.
2. Otherwise, a failing check of the health check (REQ-08) whose act the caller may take: the first such check in the list's order. Every caller may take the checks that anyone clears; only a person may take a person's checks.
3. Otherwise, the first failing goal in the goal list's order whose item is not in flight.
4. Otherwise, the first open gap in REQ-05's order whose item is not in flight.
5. Otherwise, nothing to do, given as an answer that names why: no open claim, no failing check the caller may act on, and no failing goal or open gap that is free.

The recommendation names:

- its kind: claimed work, check, goal, gap or nothing;
- the work-item name, when its kind is claimed work, a goal or a gap;
- one line saying why it was chosen;
- the principal kind it was judged for.

A person's check never reaches a caller that is not a person. A caller that declares no principal is judged as a person, as on every unit.
**so that** every session starts on one item in the owner's order, half-done work is picked up before new work, and what only a person may do is shown to everyone but asked only of a person.

### REQ-11: Deterministic, unbilled and bounded

**When** a caller calls `begin`, the claim or `end`,
**the system** does the following:

- It decides every answer from the vault's state (its commits, branches and files), the configuration, the arguments and the declared principal alone.
- `begin` answers the same for the same arguments on an unchanged vault, at whatever time it is called.
- Two calls of the claim, or two of `end`, in the same state differ only in the time `end` records and what derives from that time: the entry's time and its id.
- No unit asks a model, bills, or writes a spend record.
- Each unit returns within 60 seconds (rule D5) on a vault of 10,000 pages and 1,000 commits.

**so that** the protocol is a tool and not a prompt: two sessions in the same state get the same bearings, and starting or ending a session costs nothing.

### REQ-12: The sealed sibling

**When** `begin`, the claim or `end` answers, on either surface and in either mode,
**the system** never answers a goal's sibling question, any part of it, its length or a digest of it, whether or not its goal has closed.
**so that** the held-out question that step 2.1 seals stays outside every session's context.

### Part B: the claim and the end (REQ-13 to REQ-17)

### REQ-13: Claiming a work item

**When** a caller makes a claim with a `topic`, a `vault`, a work-item name and a `mode` (`dry-run`, its default, or `apply`),
**the system** does the following:

- With apply, it creates the item's claim, starting from where the item's work last stood. When the item has refused work awaiting rework, the claim starts from that work's newest commit, so it holds the refused work's commits. Otherwise it starts from the tip of the default branch. Its answer names the refused work it started from, or says it started from none, and gives the claim's handle: its branch's name, which is the value the existing write path takes (REQ-14). It makes no commit, leaves the default branch where it was, and leaves the vault's own checkout on the default branch with its files unchanged.
- With apply, the claim also gets a copy of the vault of its own, on the claim's branch. The copy exists from the moment the claim is made until an `end` ends the claim. It is where the existing write path puts the claim's commits (REQ-14), and the claim's answer names where it lies. Making it leaves the vault's own checkout showing no new or changed file.
- With dry-run, it answers the handle it would create and the refused work it would start from, or none, and writes nothing.
- The refused work it starts from stays as it was, with every commit unchanged (REQ-18).
- In both modes it refuses the following, writing nothing, and each refusal names its cause and its fix:
  - an item that has an open claim, or whose name differs from an open claim's only in letter case. This refusal carries a code that is not an argument error's. It names the item and the open claim's branch, and its holder as far as git shows: the principal of the claim's first commit and the time of its newest when it holds commits, or that git shows no holder when it holds none;
  - a name that is empty, longer than 64 characters, outside the work-item alphabet, or one a branch cannot carry (`INVALID_ARGUMENT`, naming the rule);
  - an unknown topic (`TOPIC_NOT_FOUND`);
  - a build below the vault's writer floor (`WRITER_FLOOR`).
- With apply, it also refuses a vault whose lock is held past its wait (`LOCK_BUSY`).
- Of two claims of one item made at the same moment, exactly one succeeds.
- The claim is of class `write`.

**so that** two sessions cannot take the same item, a claim needs no state outside the vault's git, and making one disturbs nothing a session reads or writes without it.

### REQ-14: Working on a claim

**When** a caller writes a page with `write_page`, stores a source with `store_source`, or reads a page with `read_page`,
**the system** does the following:

- When `candidate` is an open claim's handle, it commits the page on the claim, one commit per write as for any write, with the caller's principal, and leaves the default branch where it was.
- When `candidate` is empty or omitted, it commits on the default branch exactly as before this step, whether or not claims are open.
- When `candidate` names an open ingest session's branch, it writes exactly as before this step.
- When `candidate` names neither an open claim nor an open ingest session (a claim that `end` has ended included), it refuses and writes nothing. The refusal says that no open claim has that handle, and that making a claim is how work continues.

Storing and reading on a claim:

- `store_source` given an open claim's handle as `candidate` stores the source on the claim, in one commit, under its own rules otherwise unchanged and applied to the claim. With `candidate` empty or omitted, or naming an open ingest session's branch, it does exactly what it did before this step. Naming neither, it refuses as `write_page` does.
- `read_page` given an open claim's handle reads the page as it stands on the claim, and given an open ingest session's handle reads it from that session's branch. With no handle it reads the default branch exactly as before this step. A handle that names neither is refused, writing nothing, saying that no open claim or ingest session has that handle. `read_page` stays of class `read` and writes nothing.

**so that** a session can group one item's sources and pages on its claim and have them judged together, a session continuing a kept-open claim reads the earlier session's pages before it writes over them, sessions that work as they do today are unaffected, and ended work cannot change under the gate.

### REQ-15: The unclean exit

**When** a caller calls `end` with a `topic`, a `vault`, an entry title and an entry body, and optionally a work-item name and an outcome (REQ-16),
**the system** finds which conditions of this closed list hold. Each is decided from the vault alone.

1. The vault's own checkout is not on its default branch.
2. A merge is in progress in that checkout, or a file is left unmerged.
3. A file of the topic holds a change that is not committed in that checkout.
4. The named item has an open claim, and the claim's own copy of the vault (REQ-13) holds a change that is not committed: a changed file, a deleted file, or a new file that git does not ignore.
5. The named item has an open claim, the outcome is publish, and the claim's commits change a file that no merge may bring into the default branch, as the merge guard lists them. Those are the goal list, the charter, the loop state, the autonomy record, the noise records, the golden set, the vault's format record, a link where links are refused, and git's own control files.

Conditions 1 to 4 apply under both outcomes, and when no outcome is given; everything must be committed whatever happens to the claim. Condition 5 applies only to publish. With keep open, claim commits that change such a file are not a condition. The answer reports them, in both modes, as a note naming the files and the fix (remove those changes before publishing), and the end goes on.

What it then does depends on the mode:

- With dry-run, it answers every condition that holds, each with its fix, beside what it would do (REQ-16), and writes nothing.
- With apply, when any condition holds, it refuses and writes nothing: no entry, no commit, and the claim as it was. The refusal carries a code that is not an argument error's and names every condition that holds, each with its fix.

No condition outside this list ever refuses an exit. That includes another topic's change that is not committed, commits not pushed, lint violations, files that git ignores, and failing goals.
**so that** a session cannot end leaving half-done state that git can see, every refusal says what to do, and the list is fixed, so a test can show that each condition refuses and that nothing else does.

### REQ-16: Ending cleanly

**When** `end` is called, its arguments pass REQ-17, and no condition of REQ-15 holds,
**the system** does the following:

- With apply, it appends one entry to the topic's journal under the rules of `progress.append`, using the title, the body, and the work-item name as the entry's `work_item`. Every byte before the entry stays unchanged.
- The append is exactly one commit, on the default branch, with the caller's principal and the operation `progress-append`, which is a record.
- When the named item has an open claim, the caller has given one of two outcomes, and it acts on it:
  - **publish:** it hands the claim to the gate if the claim holds commits, with its commits unchanged, and removes the claim if it holds none. Either way the claim's copy is removed with it;
  - **keep open:** it leaves the claim and its copy exactly as they were, with the same branch, the same commits and no branch moved, and the next `begin` recommends it first (REQ-10).
- When the name has no open claim, or no name is given, it moves no branch.
- It makes no other commit, and no commit on any other branch.
- It answers the entry, the commit, what became of the claim (published, with the branch's new name; removed; kept open; or none) and any note of REQ-15.
- With dry-run, it answers the entry it would append, what it would do to the claim and any note, and writes nothing.

**so that** every session ends in one journal entry and one commit, the entry stands whatever the gate later decides, a claim outlives a session only when the session says so, and an item that spans sessions is judged once, when it is published.

### REQ-17: The end's other refusals

**When** `end` is called,
**the system** refuses the following in both modes, writing nothing:

- a named item that has an open claim, when no outcome is given (`INVALID_ARGUMENT`). The refusal names the two outcomes, publish and keep open, and what each does. No default ever hands work to the gate;
- an outcome given while no work item is named, or while the named item has no open claim (`INVALID_ARGUMENT`). The refusal says there is no open claim to publish or keep;
- a title, body or work-item name that `progress.append` refuses, with the same code (`INVALID_ARGUMENT`) and naming the same rule;
- an unknown topic (`TOPIC_NOT_FOUND`);
- a journal it cannot read (`RECORD_UNREADABLE`);
- a build below the writer floor (`WRITER_FLOOR`).

With apply, it also refuses a vault whose lock is held past its wait (`LOCK_BUSY`). These refusals are decided before the conditions of REQ-15. When one applies, the call refuses with it, and no condition of REQ-15 is reported. `end` is of class `write`.
**so that** `end` refuses exactly what its parts refuse, never guesses what the caller wants done with a claim, and refuses before anything is written. Both modes refuse these alike, so an argument that a dry-run accepts is not refused at apply.

### Part C: the gate, the control center and the step as a whole (REQ-18 to REQ-24)

### REQ-18: The gate judges published work as one change

**When** the gate runs on a topic that holds published work, either on a topic switched on for the loop or in a person's loop run,
**the system** does the following:

- It judges each published work item at its newest commit, with all its commits as one change, by the same evaluation and comparison it applies to a submitted source candidate.
- It does not judge the work again while that commit is still its newest. Work published again after a refusal is judged again, even when its newest commit is unchanged.
- On a pass, it merges the work into the default branch as one change: exactly one merge commit, which holds every commit of the work. The only other commits the gate adds to the default branch are its own loop-state records, and none of them changes a page or a source of the topic. The human-touch metric counts each commit of the work once, inside the merge's change.
- On a refusal, when the merge guard refuses the merge, or when the work's evaluation fails, it keeps the work with every commit unchanged, and the pass answers a result, never an error. The work is no longer listed as published work awaiting the gate, and `begin` lists it as refused work awaiting rework (REQ-09). How the kept work is named is left to the design. The gate never deletes the work and never hands it to the arena.
- It adds no billed unit and never starts on its own: it runs when the loop runs today.

**so that** related micro-edits are judged once, as a group, and a refused group is kept for rework rather than lost.

### REQ-19: Nothing but the end ends a claim

**When** any knotica unit or pass other than `end` runs (a loop pass, a gap-fill drain, an ingest session's opening or submission, or any other),
**the system** never removes or renames an open claim and never adds a commit to it, whatever the claim's age.
**so that** a claim's work is never swept away while its session may still come back.

### REQ-20: The control center shows the work in flight

**When** the overview (`vault` with `overview`, or `knotica overview`) reads a topic,
**the system** answers three numbers for that topic: its open claims, its published work awaiting the gate, and its refused work awaiting rework (REQ-09), each zero when there are none. The dashboard shows the three numbers where it shows the topic's row, and the overview stays within its time bound.
**so that** the queue this step adds is visible in the control center and read through tools alone (rule 10 of the quality bar, rule D7).

### REQ-21: Classes, census and surfaces

**When** the access decision classifies the step's units,
**the system** does the following:

- It classes `begin` as `read`, and the claim and `end` as `write`, on the tool surface and on the command line.
- It lists the six units in the census of `docs/reference.md`. The census grows by exactly those six from the step's base: two `read` and four `write`.
- It keeps the number of published tools and the set of top-level command names as they were at the base. Each unit is an action or a command under a surface that already exists.
- The closed set of error codes grows by at most two, for a held claim and for an unclean exit.
- Each act has a command-line form that takes the same arguments, `--principal-kind` and `--principal-id` among them. Its output with `--json` holds the same fields and values as the tool's answer for the same arguments.
- The plugin gains two commands. One starts a session through `begin` and offers to claim the recommended item. The other ends a session through `end`, on every topic, and does three things before any apply:
  - it shows the dry run;
  - when the item has an open claim, it asks the caller to choose publish or keep open;
  - it asks what the session needed beyond the bearings, and puts the answer into the entry's body as the falsifier's line, which begins with the fixed words "Needed beyond the bearings:" (REQ-23).
- `read_page` gains one optional argument, the claim's handle. `store_source` takes a claim's handle through its existing `candidate`. Neither change adds a tool, a unit or a census row.
- It adds no stage to any lane.

**so that** every unit is classified from birth (rule D3), the published surface does not grow, and every act is reachable through tools alone (rule D7).

### REQ-22: What does not change

**When** this change lands,
**the system** keeps the following as they were:

- the journal's format, and every rule and answer of `progress.append`, `progress.read`, `hot.read` and `goals.read`;
- the format of every existing record (the step adds no record);
- the attention rule and its signals;
- the session-start hook's one call, and the nudge's lines;
- what the loop reads and decides for every kind of candidate it judged at the base;
- the merge guard's list;
- what `write_page` and `store_source` do with an empty `candidate` or with an open ingest session's branch, and what `read_page` answers with no handle;
- every scalar, baseline, band and `harness_version`;
- the server's import on the lean installation: only `mcp`, `pydantic` and what they require, on Python 3.12 and on 3.13, with the published tools listed and no package of the `evals` extra loaded, and with `begin` answering there.

In addition:

- No unit of the step writes a goal list, a charter, a golden set, a canary, a baseline, a band, an autonomy record or a loop-state file.
- The step introduces no dependency, and no new use of a subprocess, a file lock, the home directory or the temporary directory outside the modules that use them at the base.

**so that** nothing outside the protocol moves, and the server stays stateless and deployable.

### REQ-23: The falsifier's record and the first real sessions

**When** the step lands,
**the system's** records hold the following:

- A measurement record under `.ai-state/measurements/` states the falsifier's reading rule as the owner approved it on 2026-12-17. It counts the entries on `build-journal` of `knotica-memory` that carry the line, whatever their principal, and it is committed before the first real session calls `end` on that topic.
- The first real sessions are the coordinator's on that topic, declared as `agent` with the id `coordinator`. Each leaves one journal entry made through `end` and carrying the line.
- A person who ends a session through the plugin's end command is asked for the line (REQ-21), so the person's entries can count too.

**so that** the falsifier is read from committed entries, by a rule fixed before any entry it counts, over the sessions of everyone who works on the topic.

### REQ-24: What the documents and records say

**When** the step lands,
**the system's** documents hold the following:

- `docs/reference.md` holds:
  - the six units, with every argument and flag and its default;
  - every field and state of their answers;
  - the health check's list, the recommendation's order and the unclean exit's list;
  - every refusal, with its code and its fix;
  - the census rows;
  - every limit of "Scope and limits".
- A feature page describes the protocol.
- `docs/architecture.md` and `.ai-state/DESIGN.md` hold every module the step adds.
- `.ai-state/TEST_TOPOLOGY.md` holds every new test file.
- `ROADMAP.md` holds the tracker row of step 2.2, a "Landed" paragraph, and the § 4 rows of the owner's decisions at this review.
- A retrospective is stored in `build-journal` of `knotica-memory` through knotica's own tools.

**so that** nobody reads more into the step than it does.

## Amended during the build

The requirements above are as the owner approved them on 2026-12-17 and amended them on 2026-12-18 after the gate's trial. The build then found six things the specification had wrong or had not said. Each is recorded in `ROADMAP.md` § 4 (the rows of 2026-12-18) and, where it is a design choice, in the decision drafts named below.

- **Four reasons the gate keeps work, not three (REQ-18).** Work that is not worse but whose merge conflicts on content with the default branch is aborted and kept under `work/refused/` (`merge_conflicted`), beside `worse`, `merge_guarded` and `evaluation_failed`. A session reads the first three as `refused`. Left published, such work was evaluated again at every pass and held the queue.
- **A runner judges only its own topic's published work, on a vault whose checkout is on the default branch (REQ-18, REQ-19).** The loop's candidate scan lists every tip under `loop/c/`, and the evaluation a pass asks for is the runner's own topic's. Other published work is passed over before any record or evaluation, and `begin` lists it as awaiting the gate. A pass pushes the default branch when the loop runs with a push remote.
- **The overview reads the work in flight once per vault, and answers `null` when the branches cannot be read (REQ-20).** A read per topic made the overview's git cost grow with the topics, which a landed test of step 1.6 forbids. The interface design had made a topic whose branches cannot be read a hole; the landed overview keeps reading every topic when its git fails, so the row carries `null` for the three numbers and everything else is read as before.
- **A claim takes writes of its own topic only (REQ-14), the owner's decision.** `write_page` and `store_source` refuse a page or a source of another topic on a claim's handle. A handle is a claim's or an ingest session's branch and nothing else. A commit made by hand inside the claim's copy is not stopped: a stated limit, with a debt row.
- **The commits bearing carries its ten newest and whether there are more, and no total (REQ-03).** A total would cost a second read of the whole history that no requirement asks for.
- **Goals are read at the read's own maximum, fifty, and ten are listed (REQ-04, REQ-10),** so the recommendation can reach a free goal beyond the tenth.

Three smaller things the code decides and the documents state: a claim that holds no commit is listed before every claim that holds one; with a merge in progress in the vault a claim is refused (`GIT_ERROR`, with its cause and fix) and `end` reports the unclean exit before taking the lock, because entering the lock aborts a merge in progress; and `end` predicts the merge guard only when the claim and the default branch share one merge base.

## Settled with the owner

Each was put as a questionnaire with the coordinator's recommendation first, and each answer was the recommended one. `ROADMAP.md` § 4 records them in the rows of 2026-12-17 and 2026-12-18.

At the intake (2026-12-17):

- A claim creates the item's work-in-progress branch and refuses a second claimant; a session's page edits may go on that branch.
- The recommendation's order: an unfinished claim, then a blocking check the caller may clear, then failing goals, then open gaps.
- No budget is tracked yet: `begin` says so and gives one run's ceilings as facts.
- The falsifier is read from the coordinator's own sessions on `build-journal`.

At the review of the specification (2026-12-17):

- The gate's kind for published session work comes forward from step 3.1.
- `end` takes an outcome, publish or keep open, with no default.
- The falsifier's rule, counted over every principal: the first ten entries made through `end` within 60 days; fired at five or more that needed more than the bearings, not fired at two or fewer.
- For a person, `begin` recommends the five checks only a person can clear ahead of failing goals.

On the interface design's three challenges (2026-12-18): `read_page` reads a claim's version given its handle; `store_source` stores on a claim; a claim on refused work starts from that work.

At the review of the design (2026-12-18): two sentences added to `DESIGN.md` § 7 (a claim's branch moves are made in the mutation span, and claims live on the live vault as ingest sessions do); the names as designed; build approved.

After the gate's trial (2026-12-18), four amendments: work whose evaluation fails is kept and listed with that reason; claims, refused work and failed work live under `work/`, outside every prune; every final verdict lets an unchanged republication be judged again; "exactly one commit" is reworded to one merge commit beside the gate's own records.

During the build (2026-12-18): a claim takes its own topic's writes only; the landed loop's vault-wide scan and its writes off the default branch get two debt rows and a step of their own inside stage 2, before the daemon is reloaded; the run count, last quoted at 45 to 55, was allowed to rise with one cleanup run, and ended at 63.

## Acceptance tests corrected during the build

The acceptance files are read-only for an implementer. Eight commits touch a file under `tests/acceptance/`, all dated 2026-12-18; the first is the design itself.

- **`6b27f71`** designs the outer loop from the specification: 265 scenarios in six files, with drivers.
- **`88edc17`** binds the drivers to the designed surface before any production code, and makes a scenario fail plainly when the surface refuses an unknown action, so none passes for the wrong reason.
- **`5a85d86`** amends the gate's scenarios after the trial, to the amended requirements: three scenarios added (268 in all), none naming a branch.
- **`3d93dfb`**, drivers only: the stand-in evaluation and the frozen baseline speak of one instrument, and the stand-in answers the baseline for the vault's own commit. Before it, work a scenario meant as worse was merged, because the loop read an instrument change and froze the baseline again.
- **`55cc5ff`**, two assertions, by the coordinator's ruling. The scenario of a claim named with no outcome read only the refusal's message; the criterion says the refusal names the two outcomes, and `end` names them in its fix: the scenario reads both. The scenario of an `end` that keeps a claim open expected one changed file; every transaction also appends the vault's `log.md`, and no criterion says otherwise.
- **`fc058ff`**, drivers and one assertion, by ruling. The two-process claim asked the refused process's code, which the command line does not print: its two children now claim through the tool surface, still two real processes started together. The comparison of the command line's `--json` with the tool's answer sets aside the one value that names the surface (`principal.surface`), and nothing else.
- **`9ee5db0`** moves the landed pins by exactly what the step adds: the census totals in five files (142 to 148; read 60 to 62; write 35 to 39), the overview row's keys in two tests of `test_control_center_vaults.py` (`work_in_flight` and its three counts), and in `test_goals_surfaces.py` the two new error codes and the plugin-command count (16 to 18). No other line of a landed acceptance test changed.
- **`281695b`**, after the verifier: the scenario that no answer holds the sealed sibling, its length or a digest of it now looks for the length too, and the keep-open scenario is named for what it asserts.

The verifier judged each changed assertion against the specification's words and found none that weakens a criterion.

## Key Decisions

Four decision drafts carry the step's reasoning, each with its `dissent:`. They are numbered when the branch merges to `main`; until then they are files under `.ai-state/decisions/drafts/`.

- `dec-draft-254f5863`: the session protocol is one verb of the `improve` lane, `session`, whose `begin` answers the recommendation first and eight stated bearings. Amended during the build for the overview row's unread state.
- `dec-draft-30980460`: the protocol's logic is a package of its own, `core/session/`, below every adapter and on the lean path.
- `dec-draft-565e3c76`: `core/vcs.py` is split before the step builds on it; the branch, ref and worktree operations became the mixin `core/vcs_branches.py`.
- `dec-draft-4bbfa52d`: work-item branches have their own roots, and the gate judges published work as its own kind. Amended after the trial and again as built.

## Verification

- **Checkpoints, each the whole suite on a fixed clone with six workers.** The baseline at `1e64cfe`: 15,536 passed, red only the 258 scenarios designed for this step. CP1 at `73ccb82`, after the foundation: 15,779 passed, and one regression (the two new git reads unclassified in the writer-floor census), fixed. CP2 at `b50b783`, after the reads, the writes, the gate and the overview: 16,385 passed. CP3 at `9ee5db0`, the whole verify chain under Python 3.12.8: 16,808 passed, 2 skipped, none failed, every gate green, the dashboard's artifact equal to a fresh build, the lean import passing on Python 3.12 and 3.13. The same chain is run once more on the landing commit, and CI runs `make verify` on the pushed branch.
- **Eight forced reviews at step boundaries**, each reading the change against a stated guarantee: the split of `vcs.py` (pass), the health check's cost (revise: check six read every claim's commits to count refused work, so its cost grew with the claims), the handle's resolver (pass), the claim under two processes (revise: a failed copy left a branch that held the item for ever; a claim's entry into the lock aborted a person's merge), `end`'s order and its failure window (revise: a copy deleted by hand stopped every later `end`), the gate's module (revise: a conflicting merge left work published and evaluated at every pass; the checkout guard could never fire), the gate's dispatch (pass) and the tool surface's wiring (pass). Every revision was built with a failing test first.
- **Measured.** On a vault of 10,000 pages and 1,000 commits, `begin` assembles its answer in 0.8 s with nothing in flight and in 2.5 s with 60 items in flight, against a bound of 60 s.
- **The whole step, PASS WITH FINDINGS** (the verifier, at `f48850d`): 82 pass, 5 warn, none fail. Compared with the base, the published tools stay 21 and the top-level commands 13, the error codes go from 21 to 23, `FORMAT_LEVEL` stays 1, and the comparison members and the merge guard are unchanged. `begin` and every dry run leave the refs, the status, the worktrees and the index file as they were, and load no billed client. The four findings were fixed: a refusal that named the wrong cause when a handle named no open claim (`48cd7b6`), a limit of `end`'s prediction the reference did not state and two scenario names that promised more than they checked (`281695b`), and the identifier-citation check, which scanned no file in a clone under a `tmp/` folder (`2d3f79d`; it predates the step). AC-47 and AC-48 are observed after landing: the falsifier's record was committed before any production code and fixes its rule.
- **Left as debt:** td-132 and td-133 (the landed loop's vault-wide scan, and its writes off the default branch; a step of their own before the daemon is reloaded), td-134 (another topic's files on a claim by a hand commit) and td-135 (structural follow-ups).

## Traceability

Rendered from the pipeline's `traceability.yml`, merged by the coordinator from the six lanes' fragments by per-requirement union (583 entries). Each entry was checked at the head: every file exists and every symbol and test is defined in it. Two entries were repointed after a refactoring moved their symbol, two acceptance nodes were renamed by the amendment after the trial, and three were added by it.

**Status vocabulary**: `COVERED`, implementation and tests both present; `READ`, verified by reading a committed record or by a command, with no test of its own; `PENDING`, an act not yet made.

### Matrix

| Requirement | Test(s) | Implementation | Status |
|---|---|---|---|
| REQ-01 | 8 acceptance, 16 unit: `test_a_topic_holding_every_record_answers_all_eight_bearings_and_one_recommendation`, `test_a_topic_with_no_records_answers_every_bearing_in_its_empty_state`, `test_an_unreadable_record_reads_unreadable_with_its_reason_and_leaves_the_others_as_they_were` (+21 more) | `src/knotica/core/session/bearings.py`, `src/knotica/mcp_server/tools_dispatch_work_session.py`, `src/knotica/cli/work_session.py` | COVERED |
| REQ-02 | 1 acceptance, 3 unit: `test_the_progress_tail_is_what_progress_read_answers_at_its_default_limit`, `test_the_adapter_re_exports_the_core_answer_itself`, `test_the_answer_is_defined_in_core_not_in_the_adapter` (+1 more) | `src/knotica/core/session/layer_answers.py`, `src/knotica/core/session/bearings.py` | COVERED |
| REQ-03 | 2 acceptance, 6 unit: `test_the_recent_commits_are_the_ten_newest_of_the_topic_newest_first`, `test_a_commit_shows_its_principal_only_when_it_carries_a_principal_block`, `test_the_log_lists_the_newest_commits_of_the_topic_among_foreign_ones_newest_first` (+5 more) | `src/knotica/core/vcs_branches.py`, `src/knotica/core/session/bearings_parts.py`, `src/knotica/core/session/bearings.py` | COVERED |
| REQ-04 | 3 acceptance, 6 unit: `test_twelve_goals_with_one_passing_read_counted_one_of_twelve_and_list_ten_failing_in_order`, `test_a_listed_goal_shows_its_question_checks_run_and_last_verdict_when_it_has_one`, `test_a_topic_without_approved_goals_says_approving_a_goal_list_is_a_persons_act` (+6 more) | `src/knotica/core/session/bearings_parts.py`, `src/knotica/core/session/bearings.py` | COVERED |
| REQ-05 | 2 acceptance, 4 unit: `test_open_gaps_are_counted_by_origin_leaving_out_resolved_and_dismissed_ones`, `test_open_gaps_list_measured_by_size_then_unmeasured_newest_first_ties_by_id`, `test_open_gaps_are_counted_by_origin_leaving_out_resolved_and_dismissed_ones` (+3 more) | `src/knotica/core/session/bearings_parts.py`, `src/knotica/core/session/bearings.py` | COVERED |
| REQ-06 | 1 acceptance, 3 unit: `test_the_hot_layer_is_what_hot_read_answers`, `test_the_adapter_re_exports_the_core_answer_itself`, `test_the_answer_is_defined_in_core_not_in_the_adapter` (+1 more) | `src/knotica/core/session/layer_answers.py`, `src/knotica/core/session/bearings.py` | COVERED |
| REQ-07 | 3 acceptance, 5 unit: `test_the_budget_is_not_tracked_and_gives_one_runs_ceilings_as_facts`, `test_no_field_of_the_answer_is_named_as_an_amount_remaining_left_spent_or_a_balance`, `test_the_budget_is_the_same_on_the_lean_installation` (+5 more) | `src/knotica/core/run_ceilings.py`, `src/knotica/core/session/bearings_parts.py`, `src/knotica/core/session/bearings.py` | COVERED |
| REQ-08 | 5 acceptance, 24 unit: `test_a_vault_with_no_condition_holding_shows_all_twelve_checks_ok`, `test_a_vault_where_only_one_condition_holds_fails_exactly_that_check_in_its_place`, `test_a_failing_check_says_whose_act_clears_it_and_gives_its_fix` (+26 more) | `src/knotica/core/session/work_item.py`, `src/knotica/core/session/checkout.py`, `src/knotica/core/session/health.py` (+1 more) | COVERED |
| REQ-09 | 4 acceptance, 24 unit: `test_the_work_in_flight_lists_each_item_under_its_state_with_its_branch`, `test_a_claim_holding_commits_shows_its_count_its_first_principal_and_its_newest_time`, `test_refused_work_claimed_again_no_longer_awaits_rework` (+25 more) | `src/knotica/core/branch_namespaces.py`, `src/knotica/core/vcs_branches.py`, `src/knotica/core/session/flight.py` (+2 more) | COVERED |
| REQ-10 | 11 acceptance, 18 unit: `test_open_claims_come_first_the_one_with_the_older_newest_commit`, `test_without_a_claim_an_uncommitted_topic_file_comes_before_goals_and_gaps`, `test_a_changed_instrument_is_recommended_to_a_person_and_the_failing_goal_to_an_agent` (+26 more) | `src/knotica/core/session/flight.py`, `src/knotica/core/session/recommend.py`, `src/knotica/core/session/bearings.py` | COVERED |
| REQ-11 | 4 acceptance, 7 unit: `test_begin_answers_the_same_a_day_later_on_an_unchanged_vault`, `test_two_dry_runs_of_end_differ_only_in_the_entrys_time_and_id`, `test_no_act_asks_the_model_or_writes_a_spend_or_evaluation_record` (+8 more) | `src/knotica/core/session/bearings.py`, `src/knotica/mcp_server/tools_dispatch_work_session.py` | COVERED |
| REQ-12 | 1 acceptance, 3 unit: `test_no_answer_of_any_act_holds_the_sibling_its_length_or_a_digest_of_it`, `test_a_closed_goal_whose_sibling_holds_a_marker_gives_no_projection_a_place_to_hold_it`, `test_no_goals_type_names_a_field_for_a_sibling` (+1 more) | `src/knotica/core/session/bearings_parts.py` | COVERED |
| REQ-13 | 14 acceptance, 30 unit: `test_a_claim_with_apply_makes_the_branch_from_the_default_tip_and_commits_nothing`, `test_a_claim_with_dry_run_answers_the_handle_it_would_make_and_writes_nothing`, `test_a_second_claim_of_a_held_item_is_refused_naming_the_item_and_its_branch` (+41 more) | `src/knotica/core/session/work_item.py`, `src/knotica/mcp_server/tools_dispatch_work_session.py`, `src/knotica/cli/work_session.py` (+3 more) | COVERED |
| REQ-14 | 14 acceptance, 16 unit: `test_write_page_with_a_claims_handle_lands_one_commit_on_the_claim_and_not_on_the_default`, `test_write_page_with_an_empty_candidate_still_commits_on_the_default_branch_while_a_claim_is_open`, `test_write_page_with_the_handle_of_an_ended_claim_is_refused_writing_nothing` (+27 more) | `src/knotica/core/branch_namespaces.py`, `src/knotica/mcp_server/tool_params.py`, `src/knotica/core/operations/candidate_scope.py` (+1 more) | COVERED |
| REQ-15 | 5 acceptance, 22 unit: `test_a_dry_run_answers_the_one_condition_that_holds_with_its_fix_and_writes_nothing`, `test_an_apply_refuses_the_one_condition_that_holds_with_its_fix_and_writes_nothing`, `test_three_conditions_holding_at_once_are_all_named` (+24 more) | `src/knotica/core/session/work_item.py`, `src/knotica/core/session/checkout.py`, `src/knotica/mcp_server/tools_dispatch_work_session.py` (+3 more) | COVERED |
| REQ-16 | 5 acceptance, 20 unit: `test_a_clean_publish_of_a_claim_holding_commits_appends_one_entry_in_one_commit_and_publishes`, `test_a_clean_publish_of_a_claim_holding_no_commits_removes_it`, `test_an_end_naming_no_open_claim_appends_one_entry_and_moves_no_branch` (+22 more) | `src/knotica/mcp_server/tools_dispatch_work_session.py`, `src/knotica/cli/work_session.py`, `src/knotica/core/session/end.py` (+1 more) | COVERED |
| REQ-17 | 5 acceptance, 12 unit: `test_naming_a_claimed_item_without_an_outcome_is_refused_naming_both_outcomes`, `test_an_outcome_with_no_open_claim_is_refused_saying_there_is_none_to_publish_or_keep`, `test_an_entry_progress_append_refuses_is_refused_alike_writing_nothing` (+14 more) | `src/knotica/core/session/work_item.py`, `src/knotica/mcp_server/tools_dispatch_work_session.py`, `src/knotica/cli/work_session.py` (+1 more) | COVERED |
| REQ-18 | 7 acceptance, 47 unit: `test_work_that_is_not_worse_merges_in_exactly_one_merge_commit_holding_all_three`, `test_merged_work_is_not_judged_again_by_a_second_pass`, `test_work_that_is_worse_is_kept_with_its_commits_listed_as_refused_and_no_arena` (+51 more) | `src/knotica/core/branch_namespaces.py`, `src/knotica/core/candidate_gate.py`, `src/knotica/core/source_gate.py` (+1 more) | COVERED |
| REQ-19 | 1 acceptance, 16 unit: `test_an_old_claim_survives_a_loop_pass_and_an_ingest_session`, `test_a_pass_of_another_topics_runner_asks_no_evaluation_and_writes_nothing`, `test_published_work_is_then_judged_by_the_runner_of_its_own_topic` (+14 more) | `src/knotica/core/candidate_gate.py`, `src/knotica/core/work_gate.py`, `src/knotica/core/branch_namespaces.py` | COVERED |
| REQ-20 | 1 acceptance, 19 unit: `test_the_overview_row_counts_two_open_claims_one_published_and_one_refused`, `test_the_counts_of_a_topic_with_nothing_in_flight_are_zero`, `test_the_counts_agree_with_the_totals_of_the_lists_in_every_state` (+17 more) | `src/knotica/core/session/flight.py`, `src/knotica/core/vcs_branches.py`, `src/knotica/core/overview.py` (+4 more) | COVERED |
| REQ-21 | 7 acceptance, 11 unit: `test_the_census_grows_by_exactly_six_units_two_read_and_four_write`, `test_the_published_tools_and_the_top_level_command_names_are_as_at_the_base`, `test_the_error_codes_grow_by_at_most_two` (+15 more) | `src/knotica/core/errors.py`, `src/knotica/mcp_server/tool_params.py`, `src/knotica/cli/improve.py` (+3 more) | COVERED |
| REQ-22 | 2 acceptance, 2 unit: `test_the_published_tools_and_the_top_level_command_names_are_as_at_the_base`, `test_begin_answers_on_the_lean_installation_with_no_evals_package_loaded`, `test_each_outcome_of_the_wire_parses_to_its_member` (+1 more) | `src/knotica/mcp_server/tools_dispatch_work_session.py` | COVERED |
| REQ-23 | none: observed on the evidence base after landing | `.ai-state/measurements/SESSION_FALSIFIER.md` | PENDING |
| REQ-24 | none: the verifier's reading of the documents against the code | `docs/reference.md`, `docs/session-protocol.md`, `docs/architecture.md` (+4 more) | READ |

REQ-23's observation (one entry per coordinator session on `build-journal`, made through `end`) begins with the step's closing and is read by the falsifier's rule within its window. REQ-24 was judged by the verifier's reading of the documents against the code.
