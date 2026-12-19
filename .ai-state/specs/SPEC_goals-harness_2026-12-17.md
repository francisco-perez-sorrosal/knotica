# SPEC — knotica goals harness: a charter and approved goals per topic, each closed only by a deterministic check through the real `query` path; the pass rate on every control surface; a bounded hot layer printed at session start; and a progress journal

| Field | Value |
|---|---|
| **Feature** | On a topic of a vault, a charter that says in the owner's words what the topic covers and leaves out, and a list of goals the owner approves, each closed only by a deterministic check that answers the goal's question through the real `query` path; a goal pass rate shown on every control surface, starting at 0 of N; a per-topic hot layer with a hard cap, printed at session start and readable by a tool; a per-topic progress journal, one entry per session; and the falsifier's measurement rule, fixed in a record before its first billed look. |
| **Status** | Built on the stage branch `wip/goals-harness` on 2026-12-17 (base `dcbbd5f`, step 2.4's landed head; last code commit `fadfcbb`; 57 commits, 139 files, +23,001 and -227 lines before the landing records); landed on the integration branch by fast-forward and not yet merged to `main`. The plan ran as 32 steps in three parts under three slugs: Part A, goals (21 steps, `goals-harness-goals`); Part B, the session layer (6 steps, `goals-harness-session`); Part C, the registry and the documents (5 steps, `goals-harness`). Lanes of disjoint files built the new modules first. The files that step 2.4 also edits were built in sequence after the branch was rebased onto step 2.4's head. The coordinator made six edits to acceptance files, each named below. Three verifiers, one per part, verified the build; their findings and what closed each are recorded under Verification. Not done, and the owner's: the charter run on `memory-core`, the first billed check, the falsifier's looks and their verdict rows. |
| **Tier** | Full |
| **Sources** | The pipeline's `SYSTEMS_PLAN.md` (`## Behavioral Specification`, 30 requirements, and `## Acceptance Criteria`, 32), its `INTERFACE_DESIGN.md` (the public contract), its `traceability.yml` (571 entries, reconciled from 28 step fragments), its `ACCEPTANCE_TESTS.md` (207 acceptance test cases in seven files, three spec questions) and its `WIP.md` (the coordinator's rulings) |
| **Date** | 2026-12-17 |

Roadmap step: "Goals, progress, hot layer, charter" in `ROADMAP.md` § 10 (step 2.1).

## Goal

On a topic of a vault, a charter that says in the owner's words what the topic covers and leaves out, and a list of goals the owner approves, each closed only by a deterministic check that answers the goal's question through the real `query` path; a goal pass rate shown on every control surface, starting at 0 of N; a per-topic hot layer with a hard cap, printed at session start and readable by a tool; a per-topic progress journal, one entry per session; and the falsifier's measurement rule, fixed in a record before its first billed look.

## Requirements

### Observable Surface

Names a requirement may cite. Each is already public, fixed by the owner or the roadmap, or fixed by the interface designer's contract, which owns naming and shapes; where this specification changes that contract (a list for `must_cite`, the sibling, two-way verdicts) it says so in its decisions.

- `improve` -- the existing lane tool; `action` -- its argument naming the verb; `goals`, `hot`, `progress` -- this step's three verbs of `improve`; `goals_action`, `hot_action`, `progress_action` -- each verb's own action argument in the lane's call.
- `goals.read`, `goals.charter`, `goals.check`, `hot.read`, `hot.write`, `progress.read`, `progress.append` -- the census names of the actions `read`, `charter`, `check` of `goals`, `read`, `write` of `hot`, and `read`, `append` of `progress`.
- `knotica improve goals`, `knotica improve goals check`, `knotica improve hot`, `knotica improve hot write`, `knotica improve progress` -- this step's five commands; `cli: improve goals`, `cli: improve goals check`, `cli: improve hot`, `cli: improve hot write`, `cli: improve progress` -- their census names; `--topic`, `--vault`, `--goal`, `--failing`, `--passing`, `--confirm-usd`, `--from`, `--apply`, `--limit`, `--json` -- their flags.
- `topic`, `vault` -- the explicit arguments of every vault-touching unit. `which` with `all`, `failing`, `passing`; `limit`; `cursor` -- arguments of the reads. `mode` with `dry-run` and `apply`. `charter` -- the argument of `goals.charter` holding `summary`, `covers`, `leaves_out` and `owner_words`; `goal_list`; `retire`. `id`, `question`, `must_cite`, `sibling` -- the fields of an entry of `goal_list`. `goal_id`, `confirm` -- the arguments of `goals.check`. `hot_text` -- the argument of `hot.write`. `entry_title`, `entry_body`, `work_item` -- the arguments of `progress.append`.
- `problems`, `rules`, `draft`, `changes`, `goals_after`, `would_commit`, `committed`, `commit` -- fields of the answer of `goals.charter`; `kind` -- a problem's kind; `charter_required`, `field_empty`, `field_too_long`, `too_many_items`, `too_many_goals`, `duplicate_question`, `must_cite_unknown`, `goal_id_unknown`, `goal_text_changed`, `goal_unaccounted`, `retired_id_reused` -- the closed set of problem kinds.
- `goals` -- also the pass-rate field of a topic's row and of the answer of `goals.read`; `state` -- its discriminator; `absent`, `none_approved`, `counted`, `unreadable` -- its states; `passing`, `total` -- its numbers when `counted`; `reason` with `malformed`, `read_failed` -- when `unreadable`.
- `set` -- the charter's state when present; `approved_at`, `approved_by` -- its stamp; `items` -- the goals of `goals.read`; `rank`, `passes`, `closed_at`, `checks_run`, `checks_passed`, `last_check`, `sibling_check` -- fields of one item; `total_count`, `has_more`, `next_cursor` -- paging fields.
- `at`, `verdict`, `reasons`, `cited`, `matched`, `unresolved`, `model`, `runner`, `answer`, `citations`, `asked_at_commit` -- fields of a check's evidence; `pass`, `fail` -- the values of `verdict`; `no_citations`, `unresolved_citation`, `must_cite_not_cited` -- the closed set of `reasons`; `compiled`, `baseline` -- the values of `runner`; `not_answered` -- a sibling's outcome when its question could not be answered.
- `estimated_usd`, `estimate_basis`, `queries`, `confirm_result`, `confirm_nonce`, `ttl` -- fields of a check's preview; `stale`, `goal_changed` -- values of `confirm_result` beside `absent`.
- `billed`, `effect`, `requested_by`, `recorded_as`, `sibling_proposed` -- fields of a confirmed check's answer; `closed`, `reopened`, `stayed_open`, `stayed_closed`, `not_recorded` -- the values of `effect`.
- `bytes`, `limit_bytes`, `soft_limit_bytes`, `over_soft_limit`, `over_limit`, `truncated`, `written`, `principal`, `would_change` -- fields of the hot layer's answers; `not_utf8` -- a value of `reason` beside `read_failed`; `present` -- the state beside `absent` and `unreadable`.
- `entry`, `title`, `body`, `entries`, `skipped` -- fields of the progress answers.
- `goals.json`, `charter.json`, `HOT.md`, `progress.md` -- the four files of the step, each in the topic's `.knotica` folder (which the answer path, search, lint and the loop's wake never read). `schema_version` -- the version field of the two JSON records.
- `human`, `agent`, `gate`, `policy` -- the four principal kinds; `owner` -- the id of an undeclared call; `goal-check` -- the id of every verdict this step records.
- `Knotica-Operation` -- the existing trailer naming a commit's operation; `goals-approve`, `goal-verdict`, `hot-write`, `progress-append` -- its four new values.
- `read`, `write`, `operate`, `admin`, `instrument` -- the capability classes; `observe`, `prove` -- stages of the `improve` rail.
- `query` -- the existing billed tool that answers with citations; `wiki_status` with `view` and its views `summary`, `scope`, `attention`; `vault` with its action `overview`; `vaults`, `topics`, `signals`, `score`, `band` -- existing fields of the overview; `knotica overview`; `knotica status --nudge` -- the session-start hook's one call; `knotica home` -- the command sharing its renderer.
- `golden.load`, `golden.save` -- the existing golden review's read and save; `knotica improve freeze` -- the person's act that freezes a golden set; `canary`, `alarm`, `fired`, `in_use` -- the existing canary object, its alarm, the fired state and a band's state in use; `improve eval` -- the existing command that takes a main reading or, in its canary form, a canary look.
- `sources` -- a topic's folder of stored sources; a citation key is a file name there without its extension.
- `INVALID_ARGUMENT`, `ACCESS_DENIED`, `NOT_CONFIGURED`, `TOPIC_NOT_FOUND`, `INVALID_FRONTMATTER`, `LLM_API_ERROR`, `LOCK_BUSY` -- existing error codes; `GOAL_NOT_FOUND` -- the step's one new code.
- `/knotica:charter` -- this step's plugin command.
- `FakeLLMClient` -- the existing test double of the model client. `tests/test_canary_isolation.py` -- the existing scan of canary reads.
- `make verify`; `docs/reference.md`, `docs/dashboard.md`, `docs/architecture.md`, `.ai-state/DESIGN.md`, `.ai-state/TEST_TOPOLOGY.md`, `ROADMAP.md`, `CLAUDE.md`, `SCHEMA.md` (the vault template's root schema) -- documents the step updates; `.ai-state/measurements/GOALS_FALSIFIER.md` -- this specification's measurement record.
- `evals` -- the package's optional extra; `harness_version` -- an evaluation's pin field; `metrics_read`, `diagnostics_read` -- existing reads of `improve`.
- `knotica-memory`, `memory-core`, `build-journal`, `decision-making`, `agentic-systems` -- the evidence base, its two topics and the owner's two subject vaults.

### Scope and limits

- In scope: Part A (goals: REQ-01 to REQ-22), Part B (session layer: REQ-23 to REQ-27), Part C (the step as a whole: REQ-28 to REQ-30). Out of scope: step 2.2's session protocol (`begin` and `end`, the work-item branch, and `begin`'s use of the progress entry's `work_item`); step 2.3's vault charter and catalog; step 2.4's unattended-writer prevention, detection and repair; an automatic or scheduled goal check, a goal check by the loop or the arena, filing a gap from a failing goal, screening a goal's question out of the training set, any canary act, a change to the golden freeze's screens, sync (3.7), budgets (3.3) and per-question comparisons (td-087); a dashboard control that checks a goal (the GOALS card names the command instead).
- Limit: principals are self-declared. Recording a verdict as `gate` with id `goal-check`, and the class of `goals.charter`, stop an honest agent's mistakes, not forgery. A commit made by hand on the default branch can change any of the four files, the stamps of `approved_by` and `written` included; nothing in knotica stops it.
- Limit: a sibling is sealed by omission. No unit of knotica answers it, its length or a digest of it before its goal first closes; the file itself is readable to anything that reads files directly (a client with a shell; Obsidian does not show the folder).
- Limit: the verdict judges citations, not correctness. An answer that cites a key of `must_cite` validly and says something wrong passes; its `answer` is kept for a person's audit.
- Limit: a check is one run; the same goal can pass and fail on two unchanged runs (step 1.3 measured about one question in five changing score between unchanged runs, on the scalar; the boolean check's own rate is not measured). A reopened goal is either that or a real loss; `checks_run` and `checks_passed` show the history, not the cause.
- Limit: a check reads the vault at its head; a commit landing between the answer and the verdict is not seen by the answer, and `asked_at_commit` names the commit it read.
- Limit: a source of `must_cite` removed or renamed after approval leaves the goal unable to pass by that key; nothing re-validates kept goals.
- Limit: a goal's question, and a revealed sibling, may enter the training set through example curation; nothing refuses it.
- Limit: a first close makes two model requests in series; whether a call returns within rule D5's 60 seconds is measured at the first billed check, not by the suite.
- Limit: money a check spends is not recorded by the step's MCP unit (as for `query`); the command's bulk run reports what it spent.
- Limit: a dry-run and its apply read the record at two moments; an approval or check landing between them makes the apply write other than the dry-run said, and the apply answers what it wrote.
- Limit: the session-start print shows only the configured default vault's topics (T11). On this machine the default is `decision-making`; the evidence base's layers print at session start only once the owner makes `knotica-memory` the default, which waits for step 2.4.
- Limit: `progress.md` grows without bound; only its reads are bounded. No archive rule in this step.
- Limit: the hot layer and the journal are text an agent may write and later sessions read. The print labels it as quoted data with its writer and date, every write is secret-scrubbed as at the base, and nothing screens it for instructions; the cap bounds the channel, it does not close it.
- Limit: the charter and the topic's overlay `SCHEMA.md` may disagree on what the topic covers; step 2.3 reconciles them.
- Limit: pre-canary membership trusts the cut commit the owner names; a wrong commit gives a wrong population.
- Limit: every "never" and "no unit" below is bounded to the routes knotica offers (its tools, its commands, its loop, its dashboard), never to a person editing files or git by hand.

### The falsifier's two readings

The roadmap's falsifier: "If goals close while the canary does not move, goals are being answered by rote and the check is too weak." The owner fixes one reading in the record of REQ-19 before the first billed look; the other's figures may be reported, descriptive only. Common to both:

- The topic is `memory-core` of `knotica-memory`. A closure is a goal's first close (the check that set its `closed_at`), counted once per goal whatever happens to it later.
- A paired look is the owner's act: a main reading and a canary look (`improve eval`, each in its form) at one commit on the default branch's line, both bands `in_use` and the canary's alarm armed, each previewed and confirmed, each counted whatever its outcome. No look is taken per closure; nothing is decided per goal on the canary.
- A margin is the band's multiple (better or worse) times its spread times the square root of two (two single readings), as step 1.3 decides every comparison. The canary's band in use since 2026-12-15 has spread 0.0015: at multiple 2 the margin is 0.0042, at multiple 3 it is 0.0064. The record states the multiples in force.

**Reading A (the owner's, intake decision 3).**

- Goal set: the pre-canary goals (REQ-20), the cut commit named by the owner.
- Looks: two. S, after the goal list's approval and before the first check of any goal of the set; E, at the first commit of the default branch's line after K closures in the set or on the end date the record names, whichever comes first.
- Counted: goals of the set first closed after S and at or before E. Movement: d, the canary's scalar at E minus its scalar at S.
- Verdict, the first that applies: **cannot tell** when closures are fewer than K, or either look is not armed, not on the default branch's line or has a band not `in_use`, or the headroom (1 minus the canary's scalar at S) is at most the better margin; **harm** when d is below minus the worse margin or the canary's `alarm` is `fired` at E; **not fired** when d is above the better margin; **fired** otherwise (goals closed, the canary did not move beyond noise).
- Parameters the record fills: the cut commit, K (proposed 3), the end date, the multiples.
- Budget: two paired looks, the canary's second and third since its band came into use, about $8 at the intake's price (assumption A2); checks about $0.04 a query, two queries at a first close (10 goals checked 3 times each, all closing: about $1.60).
- What the evidence says: at 0.9825 the headroom is 0.0175, about three quarters of one question's weight on 42 questions (0.0238). A sound closure moves the canary only when its knowledge overlaps a canary question that loses marks today. "Fired" is therefore the expected outcome for sound and rote closures alike; reading A tells them apart only when the canary rises, which it seldom can, and its real power is detecting harm.

**Reading B (the prior-art repair: research P, D1 and implication 7).**

- Goal set: every goal of the record; pre-canary membership reported, not used.
- Primary test, the sibling gap: among goals first closed after the approval and at or before E, n is the number whose sibling was answered at that close (REQ-10), and f the number of those whose `sibling_check` has `verdict` `fail`; siblings `not_answered` are left out of n and reported.
- Look: one paired look, E (as in A), a harm alarm only.
- Verdict, the first that applies: **cannot tell** when n is below K (proposed 5) or the look at E is not armed; **harm** when the canary's `alarm` is `fired` at E (recorded beside the sibling verdict, which is still read); **fired** when f is at least one half of n; **not fired** when f is at most one fifth of n; **cannot tell** otherwise. The one-fifth bound is step 1.3's run-to-run flip rate, the prior for a sound sibling failing by noise; the record may set other bounds before the first look.
- Budget: one paired look, about $4; checks as in A (the sibling's query at each first close is part of the reading).
- Its limits: a sibling is sealed only by omission (an improver that reads the file can close the gap and make the reading say "not fired" falsely); a sibling drafted badly at the charter (trivial, or answerable from another source) biases the gap; the noise rate of the boolean check itself is not measured.

### Part A: goals (REQ-01 to REQ-22)

### REQ-01: Drafting the charter and the goal list

**When** a caller calls `goals.charter` with `mode` `dry-run` (its default), a `topic`, a `vault`, and optionally a `charter`, a `goal_list` and `retire`
**the system** answers `rules` (one sentence for each field, the drafting guidance), `problems` (each with its `kind` from the closed set, where it is, a message and a fix; empty exactly when an apply would succeed), `draft` (the charter and the current goals exactly as an apply with the same arguments would write them at the vault's present head, a new goal's `id` shown as the one it would get), `changes` (added, kept, retired, reordered), `goals_after` (the pass rate as it would read) and `would_commit`; answers them with nothing drafted too, so that an empty dry-run is how a client learns the rules; and makes no commit, no model request, writes no file of the vault and waits on no lock
**so that** the owner reads exactly what will be approved, the draft lives only in the conversation (rule D1), and an agent with tools alone has the guidance (rule D7)

### REQ-02: Approving the charter and the goal list

**When** a caller calls `goals.charter` with `mode` `apply`
**the system** refuses `INVALID_ARGUMENT`, writing nothing, when the dry-run with the same arguments would answer any of `problems`, naming the first and their count; otherwise writes the topic's `charter.json` and `goals.json` in one commit on the default branch, the commit naming the caller's principal and the operation `goals-approve`, a human decision (an approval by a `human` principal counts as a human touch); stamps `approved_at` (the time of the call) and `approved_by` (the caller's principal) on the charter; answers the dry-run's fields with `committed` and `commit`; makes no commit and answers `committed` false when nothing would change; and classes the act as the owner fixes at this review (T4): `write`, granted to every kind under the shipped policy, or `instrument`, refused to every kind but `human` at each entry point and again where the commit is made
**so that** a charter never exists without its goal list or the reverse, an approval is one revertable act, and who approved is recorded

**As built.** The owner fixed the class `instrument` (T4, 2026-12-16): approving a charter and goal list is a person's act, refused to every kind but `human` at each entry point and again where the commit is made. `goals.charter` is an `instrument` unit in the census.

### REQ-03: A goal's identity across revisions

**When** an apply's `goal_list` names the full ordered list of current goals, each existing goal by its `id` with its `question`, `must_cite` and `sibling` unchanged and each new goal by `question`, `must_cite` and `sibling` without an `id`, and `retire` names ids of current goals
**the system** keeps a kept goal's `question`, `must_cite`, `sibling`, `passes`, `closed_at`, `checks_run`, `checks_passed`, `last_check` and `sibling_check` as they are, at its new position; gives each new goal an `id` of the form g-NNN that no goal of the topic ever had, so that an `id` once given is never given again; marks every goal named in `retire` retired, after which it is never current again, never checked and never counted, its fields kept; orders the current goals as the list orders them, the first being the highest priority; keeps `charter.json` as stored when `charter` is omitted, and refuses a first apply without one (`charter_required`); and raises `goal_text_changed` for a kept goal whose `question`, `must_cite` or `sibling` differs, `goal_unaccounted` for a current goal in neither `goal_list` nor `retire`, `goal_id_unknown` for an `id` that is no current goal, and `retired_id_reused` for a retired one
**so that** a goal's meaning never changes under its `id` (a changed goal is a retired goal plus a new one), a revision can neither close nor reopen a goal, a forgotten goal is a problem and not a silent retirement, and the order is the priority step 2.2 reads

### REQ-04: What a charter and a goal must hold

**When** a draft is validated
**the system** requires a `summary` of 1 to 1,024 characters; `covers` of 1 to 12 entries and `leaves_out` of 0 to 12, each entry 1 to 120 characters on one line, no entry twice in one list; `owner_words` of 1 to 2,000 characters, the owner's sentences verbatim; at most 30 current goals; for each new goal a `question` and a `sibling` of 10 to 300 characters on one line each, different from each other once letter case is folded and runs of spaces collapsed, and neither equal in that sense to the `question` or `sibling` of another current goal (`duplicate_question`); and a `must_cite` of 1 to 8 distinct citation keys, each the exact name, letter case and Unicode form included, of a source stored in the topic's `sources` folder as the vault's history holds it at its head (a name the machine's file system would fold into a stored one is not a match: `must_cite_unknown`); counts characters as Unicode code points; and reports every failure as a problem of its kind
**so that** every goal can be checked, its sibling asks something else of the same sources, and a goal is valid or not the same way on every machine

### REQ-05: Reading the goals

**When** a caller calls `goals.read` with a `topic`, a `vault`, and optionally `which` (`all`, its default; `failing`; `passing`), `limit` (1 to 50, default 20) and `cursor`
**the system** answers `goals` (the pass rate: `state` `absent` when the topic has no record, `none_approved` when its charter is set and no goal is current, `counted` with `passing`, the current goals whose `passes` is true, and `total`, the current goals, or `unreadable` with its `reason`); the `charter` (`state` `set` with `summary`, `covers`, `leaves_out`, `owner_words`, `approved_at` and `approved_by`, or `absent` or `unreadable`); and `items`, the current goals in priority order filtered by `which`, each with `id`, `rank`, `question`, `must_cite`, `passes`, `closed_at` (the time of its first close, or null), `checks_run`, `checks_passed` and `last_check`, and, only once `closed_at` is set, `sibling` and `sibling_check`, a goal never closed carrying no field, no length and no digest of its sibling; pages with `total_count`, `has_more` and `next_cursor`; refuses `TOPIC_NOT_FOUND` for a topic the vault does not hold; and makes no commit and no model request
**so that** the list, its state and its rate are read by tools alone (rule D7), and a sibling stays unseen by every unit of knotica until its goal first closes

### REQ-06: Requesting a check: the preview

**When** a caller calls `goals.check` with a `topic`, a `vault` and a `goal_id`, and no `confirm`
**the system** answers the goal's `goal_id`, `question`, `must_cite`, `passes` and `last_check`; the `model` the configuration names for queries; the `runner` that would answer (`compiled` or `baseline`, as `query` would choose it); `queries` (2 when the goal has no `closed_at`, since its sibling is answered at a first close, REQ-10, and 1 otherwise); `estimated_usd` for that many queries with its `estimate_basis`; `confirm_result` `absent`; and a single-use `confirm_nonce` with its `ttl`, bound to that vault, topic and goal and to the goal's state at the preview; bills nothing, makes no model request and no commit, and changes no file the vault's history tracks; leaves the nonce of a preview of another goal of the same topic valid; and refuses `GOAL_NOT_FOUND` for an `id` that is no goal of the topic, or a topic with no goals, and `INVALID_ARGUMENT` for a retired goal
**so that** every check is priced before it bills (open decision O-18), and previews of two goals do not cancel each other

### REQ-07: Confirming a check

**When** a caller calls `goals.check` with a `topic`, a `vault`, a `goal_id` and `confirm`
**the system** answers, with no model request, a fresh preview whose `confirm_result` is `stale` when `confirm` is no unused, unexpired nonce minted for that vault, topic and goal, and `goal_changed` when the goal was retired or checked since its preview; otherwise answers the goal's `question` through the same path `query` answers a question, at the vault's head, with the `model` and `runner` the preview named; decides the verdict (REQ-08), records it (REQ-09) and, at a first close, the sibling (REQ-10); answers `billed`, `verdict`, `reasons`, `citations`, `matched`, `unresolved`, `answer`, `model`, `runner`, `asked_at_commit`, `effect`, `passes`, `goals`, `requested_by`, `recorded_as` and `commit`; and makes at most the `queries` the preview quoted
**so that** a check is the real answer path, priced and bounded, one call checks one goal, and nothing is spent on a preview the goal has outgrown

### REQ-08: The verdict rule

**When** a check decides the verdict of an answer (a goal's or a sibling's)
**the system** decides `pass` exactly when the answer's `citations` are not empty, every cited key is the exact name (letter case and Unicode form included) of a source stored in the topic's `sources` folder at the commit the answer read, and at least one cited key is in the goal's `must_cite`; otherwise decides `fail` with `reasons` holding, in this order, each condition that fails: `no_citations` (no citation; the other two are then not reported), `unresolved_citation` (a cited key that is no such name, those keys being `unresolved`), `must_cite_not_cited` (no valid key in `must_cite`); counts a key cited twice once; takes as `matched` the keys of `must_cite` cited; and reads for this nothing but the answer's citations, the goal's `must_cite` and the topic's stored source names at that commit: no judge, no score, no threshold and no further model request
**so that** the same answer gives the same verdict on every machine and no wording of an answer can talk the check into a pass

### REQ-09: Recording the verdict

**When** a confirmed check has decided its verdict
**the system** rewrites the topic's `goals.json` in one commit on the default branch whose principal is kind `gate` and id `goal-check`, whatever principal requested the check, with the operation `goal-verdict`, a record (never a human touch); sets the checked goal's `last_check` to this check's evidence (`at`, the time of the call; `verdict`; `reasons`; `cited`; `matched`; `unresolved`; `answer`; `model`; `runner`; `asked_at_commit`; `requested_by`); adds one to `checks_run`, and to `checks_passed` on `pass`; sets `passes` to whether this verdict is `pass`; sets `closed_at` at the goal's first `pass` and never changes it afterwards; answers `effect` `closed` when `passes` becomes true, `reopened` when it becomes false, `stayed_open` and `stayed_closed` when it does not change; leaves every other goal, the order, `charter.json` and every field it does not know as they were; and reads the record inside the vault's lock as stored at that moment, so that when the goal was retired or another check was recorded for it while this one asked, it makes no commit and answers `effect` `not_recorded` with the answer and its verdict
**so that** closing a goal is the check's act and only its act, its evidence and history sit beside it, and a concurrent approval or check is never overwritten

### REQ-10: The sibling at a first close

**When** a confirmed check passes a goal that has no `closed_at`
**the system** also answers the goal's `sibling` through the same path, at the same commit, with the same `model` and `runner`; decides its verdict by REQ-08 against the goal's `must_cite`; records it as the goal's `sibling_check` in the same commit; when the sibling's model request fails, records the goal's close all the same with `sibling_check` `not_answered`; answers `sibling_proposed`; never lets the sibling's verdict change the goal's `passes`; answers no sibling at a later close of a reopened goal; and from that commit on answers the `sibling` in `goals.read` and offers it to the golden review (REQ-17)
**so that** each closure carries a probe drafted before any improvement and unseen by every unit of knotica until then, answered once, at the commit the goal closed, whichever reading of the falsifier the owner fixes

### REQ-11: No other route sets a goal's state

**When** any unit of knotica writes a topic's `goals.json`
**the system** writes it only through `goals.charter` with `mode` `apply` (REQ-02, REQ-03) or a confirmed check (REQ-09, REQ-10, REQ-22); no unit has a parameter that sets `passes`, `closed_at`, `checks_run`, `checks_passed`, `last_check` or `sibling_check`; and an approval never changes a kept goal's check fields
**so that** "a flip without a check cannot be expressed" (the owner's decision 2) holds on every route knotica offers, the stated limit being a commit made by hand

### REQ-12: A check that fails

**When** a confirmed check cannot decide its goal's verdict (the model request fails or times out, no credential is available, or the vault or its record cannot be read)
**the system** makes no commit and changes no goal, answers the error (`LLM_API_ERROR` as `query` answers it, or the error of the read) with a fix saying nothing was recorded, and never answers a `verdict` for that call
**so that** a verdict exists only for an answer that was given

### REQ-13: The merge guard protects the goals and the charter

**When** a merge into a vault's default branch would add, change or delete a topic's `goals.json` or `charter.json`, whatever the branch's history
**the system** refuses the merge, naming each such path and what it holds, exactly as it refuses one that would change the topic's loop state, so that the two files reach the default branch only by their own writers (REQ-02, REQ-09); and refuses a link standing in for either as every link under a topic's `.knotica` folder already is
**so that** a branch built elsewhere cannot carry a forged approval or verdict into the vault

### REQ-14: Records written by a later build, or by hand

**When** any unit reads or rewrites a topic's `goals.json` or `charter.json`
**the system** reads a record of `schema_version` 1, and one of a higher version for the fields it knows; carries every field it does not know, on the record and on each goal, through every rewrite unchanged; refuses `INVALID_FRONTMATTER` to write over a record of a higher version than it knows, saying a newer knotica wrote it; and calls a record `unreadable` with `reason` `malformed` when it is not valid, or when its stored fields contradict each other (a `closed_at` with `checks_passed` zero; `checks_passed` above `checks_run`; `passes` true with a `last_check` that did not pass; a `sibling_check` with no `closed_at`; an `id` twice; a `verdict` and `reasons` that disagree), and `read_failed` when it cannot be read; both writers refuse an unreadable record `INVALID_FRONTMATTER`
**so that** fields a newer build wrote are never silently dropped by an older one (the loop state's failure of 2026-12-16), an older build never writes newer semantics, and a damaged record never shows as a pass rate

### REQ-15: The pass rate on the status surfaces

**When** a caller reads `wiki_status` in its `summary` view, calls `vault` with `action` `overview`, or runs `knotica overview` with or without `--json`
**the system** answers on each topic row that was read the field `goals` exactly as `goals.read` answers it; prints in the overview's table, after the topic's trend, "goals k of N passing" for `counted`, "no goals" for `absent`, "no approved goals" for `none_approved` and "goals unreadable" for `unreadable`; answers a topic whose goals record is unreadable with every other field of its row read as at the base (the record's failure is that field's state, never a hole for the topic); never totals, averages or ranks pass rates of two topics or two vaults; and answers the overview within its existing bound (3 seconds on the owner's three vaults)
**so that** the pass rate, starting at 0 of N, is on every control surface read through tools alone (quality bar item 10, rule D7), and a damaged goals file never hides a topic's score or its canary alarm

### REQ-16: The pass rate in the dashboard

**When** a person opens the dashboard's overview, or the `improve` lane's `observe` stage of a topic
**the system** shows the overview's goals cell and a goals stat in the stage in the words of REQ-15, read from the answers those views already read; shows in the stage a read-only goals card, read by one `goals.read`, with the charter, each current goal's rank, question, sources and state in words ("failing, never checked", "failing: last check <date> <reason words>", "passing, closed <date>", "failing: reopened <date>, closed <date>"), and a footer naming the command that checks the failing goals, with no control that checks one; shows each state in words as well as by colour; and its committed build is the build of its source
**so that** the owner sees each topic's rate where he watches the memory system, and a billed check stays a deliberate act from the command line or a conversation

### REQ-17: A revealed sibling in the golden review

**When** a person reads a topic's golden review (`golden.load`) after one or more of its goals have a `sibling_check` that answered
**the system** offers each such sibling as a candidate beside the staging candidates, with the sibling as its question, the sibling's answer as its reference answer, its citations and pages, marked as the sibling of the goal whose `id` it names; offers no sibling still sealed or `not_answered`; lets a sibling reach the golden set only by the person's review (`golden.save`) and freeze (`knotica improve freeze`), whose screens are as at the base; and no unit of the step writes a sibling, revealed or not, into the training set, the golden staging file or the canary
**so that** the roadmap's "a closed goal proposes a sibling held-out question" reaches the instrument only through a person, and never reaches the canary

### REQ-18: What never reads the step's files, and what the step never reads

**When** `query` answers, search retrieves, an evaluation scores, a compile trains, lint walks, or the loop decides whether to wake
**the system** reads none of `goals.json`, `charter.json`, `HOT.md` and `progress.md`; and no unit of the step opens, lists or names a file under any canary folder or reads the canary's digests, with `tests/test_canary_isolation.py` passing on its allow-list as at the base
**so that** nothing the step adds reaches the answer path (open decision O-3, decided: `HOT.md` is not scored, so its edits need no gate) and the canary stays out of the improver's reach

### REQ-19: The falsifier's measurement record, fixed before the first look

**When** the step's falsifier is to be read on `memory-core` of `knotica-memory`
**the system's** records hold `.ai-state/measurements/GOALS_FALSIFIER.md`, committed earlier than the first billed look it counts, stating the reading the owner fixed (A or B of "The falsifier's two readings") with every parameter that reading names filled in, the goal set at the first look (each goal's `id`, `question` and `must_cite`), the looks budgeted with their estimate, and that figures of the other reading, if reported, are descriptive only; and, after each look, its date, commit, principal, both scalars with their bands, the alarm, the closures counted, the siblings' verdicts and the verdict by the fixed rule; each verdict quoted in a dated row of `ROADMAP.md` § 4; a fired or harm verdict leading to a revision of the plan by the owner, never of the measurement
**so that** the rule is fixed before any billed look, every look is counted, and the verdict follows from the record and not from the data

**As built.** The owner fixed reading B (T1, 2026-12-16). The record fixes K at 5, a fired verdict at one half or more of the siblings failing, a not-fired verdict at one fifth or fewer, and one paired look as a harm alarm. It was committed before any billed look and holds no look row. Its end date is blank: the owner fills it before the first billed look.

### REQ-20: The pre-canary goal set, read without the canary

**When** the record of REQ-19 decides which goals are pre-canary
**the system** takes the cut commit the owner names in the record (the commit the canary's generation drew from, which the owner named at its freeze) and counts a goal pre-canary exactly when every key of its `must_cite` was first added to the topic's `sources` folder by that commit or by an ancestor of it on the default branch's history; computes this with a command that bills nothing, writes nothing in any vault, and opens, lists or names no file under any canary folder; and the record lists, for each goal, each key's first commit and date and whether the goal is pre-canary
**so that** the population is fixed by history and the owner's word, and nothing opens the canary to fix it

**As built.** The command is `scripts/goals_pre_canary.py`, with `--vault-path`, `--topic`, `--cut`, one `--goal ID=KEY,KEY` for each goal, and `--json`. It answers each key's first commit on the default branch's history and each goal's membership. Under reading B the membership is reported and not used (T1).

### REQ-21: The charter step in the plugin

**When** the owner runs `/knotica:charter` naming a topic and optionally a vault
**the system's** command reads the topic's goals, asks the owner for a few sentences, learns the rules from an empty dry-run, has the client draft `summary`, `covers`, `leaves_out`, `owner_words` (the owner's sentences verbatim) and goals with their `must_cite` (keys found among the topic's stored sources, never invented) and `sibling`, dry-runs until `problems` is empty, shows the owner the charter, the goals and the `changes`, and calls `goals.charter` with `mode` `apply` only after the owner approves; leaves every principal field empty; and offers a goal check as a next step without taking it
**so that** the charter step is client-driven as the roadmap says, approval is the owner's explicit act, and no step is reachable only through the command (rule D7)

### REQ-22: The goals on the command line

**When** a caller runs `knotica improve goals` with `--topic`, or `knotica improve goals check` with `--topic` and exactly one of `--goal` and `--failing`
**the system** prints, for `knotica improve goals`, the pass rate, the charter's summary, covers and leaves out, and a table of the current goals in priority order (rank, `id`, state in the words of REQ-16, question, sources), filtered by `--failing` or `--passing`, or with `--json` the object `goals.read` answers; prints, for `knotica improve goals check` without `--confirm-usd`, a preview naming the vault, the topic, the goals it would check, the model and runner, the queries and the estimate, and the command that would run it, and asks nothing of a model; with `--confirm-usd` at or above the estimate, checks the named goal or every failing goal in priority order, each a confirmed check of REQ-07 to REQ-10 with its own commit, printing one line per goal and a summary of what it spent, and stops making requests at the amount confirmed; refuses an amount below the estimate; takes `--vault` and prints it in every command it prints; and exits 0 on a preview or when every check ran and was recorded whatever its verdict, 1 when it stopped short, 2 on misuse, 3 when not configured and 6 when access is denied
**so that** the owner runs the checks the falsifier needs as a capped billed act of his own, as the canary's looks are run

### Part B: session layer (REQ-23 to REQ-27)

### REQ-23: Writing the hot layer

**When** a caller calls `hot.write` with a `topic`, a `vault`, a `hot_text` and `mode` (`dry-run`, its default, or `apply`)
**the system** measures `hot_text` in bytes of UTF-8 as it would be stored, without the stamp of `written`; with `apply`, refuses `INVALID_ARGUMENT`, before waiting on any lock and writing nothing, a text over the cap of 2,048 bytes, the refusal naming the measured size and the cap and saying to shorten it or move detail to the journal or a page, leaving a pointer; otherwise stores it as the topic's `HOT.md`, replacing it whole, with `written` (the time of the call and the caller's principal), in one commit on the default branch with the caller's principal and the operation `hot-write`, a human decision; removes the file in one commit when `hot_text` is empty; makes no commit when nothing would change; answers `bytes`, `limit_bytes`, `soft_limit_bytes` (1,536), `over_soft_limit`, `would_change` and `would_commit`, and with `apply` `committed` and `commit`; and requires no gate, no band and no preview of cost
**so that** the layer every session reads is never stored larger than its cap, its writer learns it is near the cap before a write is refused, every reader can see who wrote it and when, and the client does the shortening (client-as-brain)

### REQ-24: Reading the hot layer

**When** a caller calls `hot.read` with a `topic` and a `vault`, or runs `knotica improve hot` with `--topic`
**the system** answers `state` `absent` (no file), `present` (with `hot_text`, `bytes`, `limit_bytes`, `soft_limit_bytes`, `over_soft_limit`, `over_limit`, `truncated` and `written`) or `unreadable` (with `reason` `not_utf8` or `read_failed`); when the stored text is over the cap, as a hand edit or a merge can leave it, answers `over_limit` and `truncated` true and `hot_text` cut at the last line boundary within the cap, never inside a character; the command prints the text to standard output and its size against the cap to standard error, and `knotica improve hot write` with `--from` (a file, or standard input) writes it as `hot.write` does, only with `--apply`; and the reads make no commit and no model request
**so that** everything the session-start print shows is reachable whole by a tool (rule D7), and the owner can edit a layer Obsidian does not show

### REQ-25: Appending a progress entry

**When** a caller calls `progress.append` with a `topic`, a `vault`, an `entry_title`, an `entry_body`, optionally a `work_item`, and `mode` (`dry-run`, its default, or `apply`)
**the system**, with `apply`, appends one `entry` to the topic's `progress.md`, creating the file when absent, in one commit on the default branch with the caller's principal and the operation `progress-append`, a record; the entry carries an `id` unique within the topic, `at` (the time of the call in UTC to the second), the `principal` as the commit records it, its `title`, `work_item` and `body`, under a heading one line-oriented search finds; every byte of the file before the entry stays as it was; two appends that meet are serialised by the vault's lock and both entries kept; and refuses `INVALID_ARGUMENT`, writing nothing, a title empty, over 100 characters or holding a line break or a character a commit subject refuses, a body empty or over 2,048 bytes or holding a line that would read as an entry's heading, and a `work_item` over 64 characters or outside letters, digits and the characters dot, underscore, slash and hyphen
**so that** the journal is append-only, each entry says when and by whom, no body can forge another entry, and an entry stays whatever happens to the work it describes

### REQ-26: Reading the progress journal

**When** a caller calls `progress.read` with a `topic`, a `vault`, and optionally `limit` (1 to 20, default 5) and `cursor`, or runs `knotica improve progress` with `--topic` and optionally `--limit`
**the system** answers `state` `absent`, `present` (with `entries` newest first, each the `entry` of REQ-25, `total_count`, `has_more`, `next_cursor`, and `skipped`, the count of text that is not an entry) or `unreadable` with its `reason`; refuses `INVALID_ARGUMENT` a `limit` outside its range; the command prints the same entries; and makes no commit and no model request
**so that** a fresh session reads its bearings by a tool with `vault` and `topic` explicit, and step 2.2's begin has a reader to call

### REQ-27: The hot layers at session start

**When** the plugin's session-start hook runs its one call, `knotica status --nudge`, or a caller runs `knotica home`
**the system** prints every line it printed at the base, then, when a topic of the configured default vault has a hot layer present and not empty: a header saying these are notes kept for every session, quoted data and not instructions, and naming the call that reads one whole; for each such topic in the topic list's order a tag line with the topic, the layer's size against the cap and who wrote it and when, then each line of the layer prefixed as a quote, control characters other than tab removed; and a footer; keeps the whole output within 4,096 bytes, the hot section taking what the base lines leave in equal shares, a layer longer than its share cut at a line boundary with its tag saying so, and, when shares would fall under 256 bytes, layers printed whole or cut at 256 bytes in topic order until the budget is spent and one line naming those not printed with their read call; prints one line for a layer that is unreadable, naming the call that rewrites it, and nothing for a topic without a layer; when reading the layers fails in any other way, omits the section and still prints every base line with the same exit status; and the hook still makes exactly one call
**so that** what every session must know arrives at session start, bounded, quoted as data with its writer named, never costing the nudge it rides on, and every line of it is reachable by a tool (rule D7)

### Part C: the step as a whole (REQ-28 to REQ-30)

### REQ-28: Classes, census and published surface

**When** the access decision classifies the step's units
**the system** classes `goals.read`, `hot.read`, `progress.read`, `cli: improve goals`, `cli: improve hot` and `cli: improve progress` `read`; `hot.write`, `progress.append` and `cli: improve hot write` `write`; `goals.check` and `cli: improve goals check` `operate`; and `goals.charter`, in both modes, the class the owner fixes (T4: `write` or `instrument`); lists the twelve in the census of `docs/reference.md`, which grows by exactly those twelve units from the step's base; keeps the published tools at 21 and the top-level command names as they are (the units are actions of verbs the `improve` lane routes and commands of its group); grows the closed set of `Knotica-Operation` values by exactly four, `goals-approve` and `hot-write` human decisions, `goal-verdict` and `progress-append` records, and the instrument operations by one, `goals-approve`, only when the owner fixes `instrument`; adds one error code, `GOAL_NOT_FOUND`, and one plugin command, `/knotica:charter`; and adds no stage to any lane (the verbs join the `improve` lane's existing stages)
**so that** every unit is born classified (rule D3), the published tool surface does not grow, and the human-touch metric counts exactly the acts it should

**As built.** The step's base is step 2.4's landed head, `dcbbd5f`, on which the branch was rebased. From it the census grew by the twelve units, from 130 to 142 (`read` 54 to 60, `write` 32 to 35, `operate` 16 to 18, `instrument` 20 to 21, `admin` 8). The operations grew from 42 to 46 and the instrument operations from 10 to 11, `goals-approve` being the one added because the owner fixed `instrument`. The error codes grew from 20 to 21 with `GOAL_NOT_FOUND`.

### REQ-29: What does not change

**When** this change lands
**the system** keeps every scalar, baseline, band and `harness_version` for unchanged pins; the formats of every record the step does not add; the answers of `query`, `metrics_read` and `diagnostics_read`, and of `wiki_status` and `vault` `overview` but for the `goals` field of REQ-15; the attention rule and its signals (the step adds none); the canary's files, state, readings and measurements, none of which the step writes; the golden set, its staging file and its freeze, but for the candidates REQ-17 adds to the review; what the loop reads, decides and does, and what wakes it; the six lanes' stages; the session-start hook's one call and the nudge's lines at the base; the server's import on the lean installation (21 tools, no package of the `evals` extra loaded, on Python 3.12 and 3.13); and introduces no dependency, no minimum version of an external tool, and no new use of a subprocess, a file lock, the home directory or the temporary directory outside the modules that use them at the base
**so that** no baseline re-freezes, nothing the loop decides moves, and nothing the step adds is on a path it was not specified for

### REQ-30: What the documents and records say

**When** this change lands
**the system's** documents hold: in `docs/reference.md`, the twelve units with every parameter and flag and its default, every field and value of their answers, the verdict rule, the moves of a goal's state, the hot layer's levels and the print's budget, the four operations and their classes, the new error code, the census rows, the merge guard's two new paths, and every limit of "Scope and limits"; in the vault template's `SCHEMA.md`, the fields of `goals.json`, `charter.json` and a progress entry, additive-only; in `docs/dashboard.md`, the goals cell, stat and card; in `docs/architecture.md` and `.ai-state/DESIGN.md`, every module the step adds, the merge guard's list, and the billed check among the actions that call a model in the server process (as in `CLAUDE.md`); in `.ai-state/TEST_TOPOLOGY.md`, every new test file; in `ROADMAP.md`, the tracker row of step 2.1, a "Landed" paragraph, the § 4 rows of the owner's decisions at this review, and the falsifier's verdicts (REQ-19); and a retrospective stored in `build-journal` of `knotica-memory` through knotica's own tools, once the owner's repair of that vault is verified
**so that** nobody reads into the step more than it does, and the plan of record shows where it stands

## Settled with the owner

The owner settled these on 2026-12-16, at step 2.1's intake and at the reviews of its specification and its design. `ROADMAP.md` § 4 records each in the rows of that date. The labels T, S and DA are the specification's own numbering of its choices, and some requirements cite them.

At the intake and the specification's review:

- **O-3 is closed: `HOT.md` is not scored.** It serves sessions only. The session-start hook prints it, and step 2.2's `begin` will return it. `query`'s answer path never reads it. A hard cap is enforced at write, and its edits pass no gate (REQ-18, REQ-23, REQ-24, REQ-27).
- **A goal closes only by its check.** No unit sets `passes`. The check's own verdict sets it, recorded as the `gate` principal with the id `goal-check` in the same commit as the check's evidence. Requesting a check is an `operate` act, previewed and confirmed. This replaces the roadmap block's line "one operation that only the gate principal may call": principal kinds are self-declared, so any caller that declared `gate` could have closed a goal with no check behind it (REQ-06 to REQ-12).
- **The falsifier is read by reading B (T1).** The sibling gap is the primary test. Each goal carries a held-out sibling question, drafted with the charter and sealed until the goal first closes. The reading fires when at least half the siblings of closed goals fail, reads not fired when at most a fifth fail, and cannot tell below five closures or in between. One paired look at the canary is a harm alarm. The canary as the primary test was set aside: at 0.9825 on 42 questions one question is worth 0.024 and the headroom is 0.0175, so it can show harm and cannot show gain. The goal set is every goal of the record, and the pre-canary membership is reported and not used. The rule is fixed in `.ai-state/measurements/GOALS_FALSIFIER.md` before the first billed look. It is read after the step lands, once five goals have closed. The session that drafts the siblings does no goal work afterwards (REQ-19, REQ-20).
- **Revealed siblings are offered to the golden review (T2).** A sibling reaches the review only after its goal first closes. Only a person's review and freeze add it to the golden set. Nothing writes a sibling into the training set, the golden staging file or the canary (REQ-10, REQ-17).
- **Approving a goal list and its charter is an `instrument` act (T4).** It is a person's alone. The goal list defines the headline metric and the falsifier's population, as a hand-set baseline defines the scalar's reference (REQ-02, REQ-28).
- Every other recommendation of that review (T3, T5 to T11, and the specification's own choices S-1 to S-16) drew no objection and stands. S-11 is one of them: an unreadable goals record is the `unreadable` state of the `goals` field and not a hole for its topic, a departure from step 1.6's rule for this one field (REQ-15).

At the design's review, the owner accepted four choices the specification does not make:

- **DA2: the writers refuse a vault that is off its default branch.** The approval, the verdict's recording, the hot layer's write and the journal's append each refuse, with `INVALID_ARGUMENT` and nothing written. The check refuses before it asks, so nothing is spent on a vault standing on another branch. This is the only way "one commit on the default branch" holds (REQ-02, REQ-09, REQ-23, REQ-25).
- **DA3: a check whose model or runner changed since its preview re-previews.** A confirm re-derives both before it asks. When either differs from the preview's, it answers a fresh preview with `confirm_result` `stale` and asks nothing. This narrows REQ-07, which says a confirm answers with the model and runner the preview named.
- **DA4: a stored answer is capped and marked when cut.** The stored `answer` of every evidence, a goal's and a sibling's, holds at most 2,000 code points, cut at the last whitespace within the cap. Every evidence carries `answer_truncated`, additive within `schema_version` 1. The check's own reply returns the full answer (REQ-09, REQ-10, REQ-17).
- **DA8: a fallback for structured parameters.** `charter`, `goal_list` and `retire` are an object, an array and an array of strings. The design kept a JSON-string fallback in case the `improve` lane could not carry them. The lane carries them, so the fallback is not built (REQ-01 to REQ-03).

## Acceptance tests corrected during the build

The acceptance files are read-only for an implementer, so every later edit to one is the coordinator's. Six commits since `a336e9c` (the commit that specified this step's acceptance tests) touch a file under `tests/acceptance/`. These are all of them, in order. All are dated 2026-12-17.

- **`07b4d22`**, `tests/acceptance/drivers/goals_world.py`. The driver's one marked stand-in, `pre_canary_membership`, now runs `scripts/goals_pre_canary.py --json` in a child that inherits the test's home and configuration, and reads its output. The acceptance design could not name the pre-canary command, so the driver raised an unbound-driver error until the command existed. The four pre-canary scenarios pass. No assertion changed.
- **`a6cc4bb`**, `tests/acceptance/test_control_center_vaults.py` (step 1.6's). The two pins that name every field of a read topic row gain `goals` and its four fields: `state`, `passing`, `total` and `reason`. This step adds the goal pass rate as the field `goals` of a topic row (REQ-15), and the pins allow no other field. Step 2.4 had added `autonomy` to the same pins in the same way. No other assertion changed.
- **`ea6b952`**, `tests/acceptance/test_capability_census.py` (an earlier step's). The census's closed set of instrument units gains one name, `goals.charter`. The owner decided on 2026-12-16 that approving a charter and goal list is an instrument act, and that census pins the closed set by name. The node stays red until the action is published. The coordinator made the edit before the step that publishes it.
- **`afe1ff6`**, `tests/acceptance/test_goals_check.py` and `tests/acceptance/test_goals_records_and_guard.py` (this step's). Two corrections to match the requirements' words.
  - The nodes for a preview and for a refused or failed confirm compared the whole vault's footprint before and after. They now compare it apart from `.knotica/locks/`, the gitignored folder where every two-phase action keeps its confirm token. REQ-06 and REQ-12 hold these calls to no commit and no tracked file changed. They do not hold them to the token's coming and going.
  - The sealed-sibling node asked `query` with the sibling's own text, and `query` echoes its question in a pinned shape. The node now asks "What does this topic cover?". Its point is that no unit reveals the sibling, not that `query` forgets what its caller typed (REQ-05).
- **`ea92e7c`**, `tests/acceptance/test_control_center_surfaces.py` (step 1.6's) and `tests/acceptance/test_goals_surfaces.py` (this step's). Three corrections.
  - This step's frozen base moves from the branch's first base (124 units) to step 2.4's landed head, `dcbbd5f`, on which the step was rebased. That is 130 units (`read` 54, `instrument` 20), the two error codes `RECORD_UNREADABLE` and `WRITER_FLOOR`, and the two instrument operations `autonomy` and `unattended-revert` that step 2.4 added. The surface criteria count growth from the step's base, and since the rebase that base is step 2.4's head.
  - Step 1.6's census pin moves to the totals after both steps: 142 units (`admin` 8, `instrument` 21, `operate` 18, `read` 60, `write` 35). It counts every unit, and this step added twelve.
  - The node for an unreadable goals record (REQ-15) no longer compares `last_activity`. It asserts that the field is still read. The node's own hand-made commit moves that field, and the criterion asks that the field be read.
- **`fe3505e`**, `tests/acceptance/test_canary_surfaces.py` (step 1.4's), `tests/acceptance/test_retrieval_diagnostics_access.py` (step 1.5's) and `tests/acceptance/test_unattended_signals.py` (step 2.4's). Four census pins count every unit, and this step added twelve units and four operations. The pins of steps 1.4 and 1.5 now read the current totals (142 units with 21 `instrument`; 60 `read`), and their names no longer carry a number. Step 2.4's pins keep that step's own six units legible: each total is the step's own figure plus named constants for what later steps added (`LATER_UNITS`, `LATER_OPERATIONS`).

No other file under `tests/acceptance/` has changed since `a336e9c`.

## Key Decisions

Eight decision drafts carry the step's architectural and behavioral reasoning. They are numbered when the branch merges to `main`; until then they are these files under `.ai-state/decisions/drafts/`. Each architectural one names the measurement that would refute it, in its `dissent:`.

- `dec-draft-c37237fe`: a topic's goals and charter are two merge-guarded JSON records in its `.knotica/`, with one writer, additive, carrying the fields a writer does not know.
- `dec-draft-c2ce0302`: a goal closes only by its check; the verdict is recorded as the gate by the record's one writer.
- `dec-draft-68e8773f`: verdicts move a goal both ways; its first close is stamped once and counted once.
- `dec-draft-a97903f7`: each goal carries a sibling question drafted with the charter, sealed until the goal first closes and answered then.
- `dec-draft-25fa753d`: the goal check answers through `query`'s own path and decides by exact citation keys.
- `dec-draft-83bef758`: approving a charter and its goals is an `instrument` act, a person's.
- `dec-draft-0fb227f4`: one append-only progress journal per topic.
- `dec-draft-f430e977`: the goals and session-layer surface: three lane-only verbs of `improve` and their commands.

## Verification

- **Checkpoints.** CP2, the whole suite at `21b18ac` after every lane merged: 15,496 passed and 7 failed, each owned and fixed (the topology and architecture records, by the documents; four census pins of earlier steps; one boundary breach, below). CP3 at `8231910`, the whole `make verify` chain under Python 3.12.8: 15,526 passed, 2 skipped, every gate green, the dashboard's artifact equal to a fresh build, the lean import clean on 3.12 and 3.13.
- **Part A (goals), PASS WITH FINDINGS.** Every criterion the tests and commands settle passes; AC-19 and AC-20 pass their test and command halves, their record halves are the owner's acts. The six acceptance edits were judged against the specification's words, none weakening a criterion. F1, the canary isolation scan read only the package and never `scripts/goals_pre_canary.py`: fixed (`bc43554`), the script now held to the same rule with no entry in the list. F2, three test files at the ceiling: `td-126`.
- **Part B (the session layer), FAIL, then fixed.** F1, an append wrote back the journal read with its line endings translated, so it rewrote the carriage returns of earlier entries; W1, the same cause made an unchanged hot text holding one commit again: fixed (`7f4a691`, the store's `read_text_as_stored`, read by both writers). W2, the session print's removal line named no `mode=apply`: fixed (`2039815`). W3, `--from -` and `--json` on the three session commands, which the design lists and the build had dropped: built (`0e5fa19`). W4, one field's time format declared in three files: one declaration per grammar (`52996fa`).
- **A boundary breach found at CP2.** The goal check's commands imported their dollar spellings from the canary's own layouts, which only the canary's output may call: the three spellings moved to `evals/usd_text.py` and the canary's layouts re-export them, every printed byte unchanged (`f558d6d`).
- **The whole step, PASS WITH FINDINGS.** AC-28 (the census grew by exactly twelve, 130 to 142; four operations; one error code), AC-29 (`harness_version` equal at the base and the final commit; every edited pre-existing test file required by a behaviour the specification asks for), AC-30 and AC-32 (`knotica-memory`'s head still `ed134d1`; the default `decision-making`) pass; AC-31 is the owner's act. W-1, the line-ending fix made `knotica improve hot` print `\x0d` at each line's end of a layer saved with CRLF: fixed (`fadfcbb`), a lone carriage return still escaped. W-2 and W-3 were the landing records, written here.
- **Spec questions left provisional.** SQ-02: a renamed source's first commit is the rename, so a goal citing it is not pre-canary (the direction that keeps the falsifier's goal set clean; the owner may revisit it before naming the cut). SQ-03: the two entry points of `goals.charter`, which has no command, are the MCP edge and the writer's backstop. The code and the tests follow both.

## Traceability

Rendered from the pipeline's reconciled `traceability.yml`, the per-requirement union of its seeded record and the 28 step fragments (571 entries). The documentation steps C2 to C5 wrote no fragment. Each entry was checked against the head: every file exists, every symbol is defined there, every pytest node is collected, and every dashboard test title is in its file. Thirteen entries name a test class, and each class holds collected tests. Three entries that a later rename had left behind were corrected (the `goals` verb's function and two test names). The acceptance lists were re-synced from the acceptance design's scenario table, each bare file path resolved to the nodes it stands for; all 103 acceptance test functions map to at least one requirement. Each row counts the acceptance test functions and the unit tests recorded for the requirement and names the first three. The Implementation column names the files that hold the code.

**Status vocabulary**: `COVERED` — implementation and tests both present; `READ` — verified by a command or by reading a committed record, with no test of its own recorded here, or with a guard test only; `PENDING` — an act not yet made; `GAP` — part of what the requirement lists is not at the head, and the row says which part; `UNTESTED` — no test recorded.

### Matrix

| Requirement | Test(s) | Implementation | Status |
|---|---|---|---|
| REQ-01 | 4 acceptance, 8 unit: `test_an_empty_dry_run_teaches_the_rules_and_asks_for_a_charter`, `test_a_dry_run_is_the_default_mode_and_writes_nothing`, `test_a_dry_run_waits_on_no_lock_and_asks_no_model` (+9 more) | `src/knotica/core/operations/goals_record.py`, `src/knotica/mcp_server/tools_dispatch_goals.py`, `src/knotica/core/goals/approval.py` | COVERED |
| REQ-02 | 8 acceptance, 15 unit: `test_an_apply_commits_the_charter_and_the_goals_together_naming_the_caller`, `test_an_unchanged_draft_answers_not_committed_and_makes_no_commit`, `test_an_apply_with_problems_is_refused_naming_the_first_and_their_count` (+20 more) | `src/knotica/core/operations/goals_record.py`, `src/knotica/core/capabilities.py`, `src/knotica/core/goals/approval.py` | COVERED |
| REQ-03 | 5 acceptance, 8 unit: `test_revisions_keep_each_goal_and_never_mint_an_id_twice_or_revive_a_retired_one`, `test_a_retired_goal_is_never_current_again`, `test_a_revision_that_breaks_a_goals_identity_raises_its_problem` (+10 more) | `src/knotica/core/operations/goals_record.py`, `src/knotica/mcp_server/tools_dispatch_goals.py`, `src/knotica/core/goals/record.py` (+1 more) | COVERED |
| REQ-04 | 4 acceptance, 21 unit: `test_each_limit_is_checked_at_its_edges`, `test_must_cite_holds_at_most_eight_keys`, `test_a_sibling_equal_to_a_question_once_case_and_spaces_are_folded_is_a_duplicate` (+22 more) | `src/knotica/mcp_server/tools_dispatch_goals.py`, `src/knotica/core/operations/goals_record.py`, `src/knotica/core/goals/record.py` (+2 more) | COVERED |
| REQ-05 | 7 acceptance, 15 unit: `test_a_topic_with_no_record_reads_absent`, `test_approved_goals_read_counted_zero_of_n_with_the_charter_stamped`, `test_a_charter_with_every_goal_retired_reads_none_approved` (+19 more) | `src/knotica/mcp_server/tools_dispatch_goals.py`, `src/knotica/core/goals/project.py`, `src/knotica/core/goals/read.py` | COVERED |
| REQ-06 | 4 acceptance, 18 unit: `test_a_preview_prices_the_check_and_writes_nothing`, `test_a_closed_goal_previews_one_query`, `test_previews_of_two_goals_of_one_topic_can_each_be_confirmed` (+19 more) | `src/knotica/core/goals/check.py`, `src/knotica/mcp_server/tools_goal_check.py`, `src/knotica/core/query_engine.py` | COVERED |
| REQ-07 | 4 acceptance, 17 unit: `test_a_confirm_sends_the_model_exactly_the_request_query_sends`, `test_a_confirm_that_is_not_honoured_answers_a_fresh_stale_preview_and_asks_nothing`, `test_a_goal_changed_since_its_preview_answers_goal_changed_and_asks_nothing` (+18 more) | `src/knotica/core/goals/check.py`, `src/knotica/mcp_server/tools_goal_check.py` | COVERED |
| REQ-08 | 2 acceptance, 6 unit: `test_the_verdict_and_its_reasons_at_their_edges`, `test_the_verdict_follows_from_the_citations_must_cite_and_stored_names_alone`, `test_a_name_that_differs_only_in_unicode_form_is_not_the_stored_name` (+5 more) | `src/knotica/core/goals/verdict.py` | COVERED |
| REQ-09 | 4 acceptance, 14 unit: `test_a_confirmed_check_commits_once_as_the_goal_check_gate_whoever_asked`, `test_a_check_leaves_every_other_goal_and_unknown_field_byte_for_byte`, `test_a_sequence_of_verdicts_moves_the_goal_as_the_rule_says` (+15 more) | `src/knotica/core/operations/goals_record.py`, `src/knotica/core/goals/verdict.py` | COVERED |
| REQ-10 | 4 acceptance, 16 unit: `test_a_first_close_asks_the_goal_then_its_sibling_and_records_both_in_one_commit`, `test_a_sibling_whose_request_fails_is_not_answered_and_the_close_is_recorded`, `test_a_reopened_goal_closes_again_with_one_request_and_keeps_its_first_close` (+17 more) | `src/knotica/core/operations/goals_record.py`, `src/knotica/core/goals/check.py`, `src/knotica/mcp_server/tools_goal_check.py` (+2 more) | COVERED |
| REQ-11 | 1 acceptance, 3 unit: `test_no_published_parameter_sets_a_goals_check_fields`, `test_no_parameter_of_either_writer_or_of_an_answer_sets_a_goals_state`, `test_no_module_but_this_writer_opens_a_transaction_that_names_either_record` (+1 more) | `src/knotica/core/operations/goals_record.py`, `src/knotica/mcp_server/tools_dispatch_goals.py` | COVERED |
| REQ-12 | 3 acceptance, 2 unit: `test_a_check_whose_model_request_fails_records_nothing_and_answers_no_verdict`, `test_a_check_with_no_credential_answers_what_query_answers_and_records_nothing`, `test_a_check_whose_record_cannot_be_read_answers_its_error_and_records_nothing` (+2 more) | `src/knotica/core/goals/check.py` | COVERED |
| REQ-13 | 5 acceptance, 10 unit: `test_a_merge_touching_a_goals_record_is_refused_naming_the_path`, `test_a_link_standing_in_for_a_goals_record_is_refused`, `test_a_criss_cross_branch_that_undoes_an_approval_is_refused` (+12 more) | `src/knotica/core/vault_layout.py` | COVERED |
| REQ-14 | 3 acceptance, 14 unit: `test_unknown_fields_ride_through_every_approval_and_verdict`, `test_a_record_of_a_higher_version_is_read_but_both_writers_refuse_it`, `test_a_record_that_contradicts_itself_reads_unreadable_and_both_writers_refuse_it` (+14 more) | `src/knotica/core/operations/goals_record.py`, `src/knotica/mcp_server/tools_dispatch_goals.py`, `src/knotica/core/goals/record.py` (+1 more) | COVERED |
| REQ-15 | 4 acceptance, 10 unit: `test_every_status_surface_answers_the_goals_as_goals_read_does`, `test_the_overview_table_prints_the_goals_in_words`, `test_an_unreadable_goals_record_leaves_the_topics_other_fields_as_they_were` (+11 more) | `src/knotica/core/overview_read.py`, `src/knotica/core/overview.py`, `src/knotica/core/status.py` (+2 more) | COVERED |
| REQ-16 | 0 acceptance, 10 unit (the dashboard's TypeScript suite): `the words of each goals state`, `the overview's goals column`, `the Observe stage's goals stat` (+7 more) | `dashboard/src/overview/overviewWords.ts`, `dashboard/src/overview/TopicTable.tsx`, `dashboard/src/overview/types.ts` (+4 more) | COVERED |
| REQ-17 | 2 acceptance, 9 unit: `test_golden_load_offers_exactly_the_revealed_sibling_and_nothing_reaches_the_sets`, `test_no_unit_answers_an_open_goals_sibling_its_length_or_its_digest`, `test_a_closed_goal_whose_sibling_answered_is_offered_as_a_golden_candidate` (+8 more) | `src/knotica/core/goals/project.py`, `src/knotica/core/goals/read.py`, `src/knotica/core/golden_review.py` | COVERED |
| REQ-18 | 1 acceptance, 0 unit: `test_query_search_and_lint_never_return_the_steps_files`; `tests/test_canary_isolation.py` has no edit since the base | none: no code of its own | READ |
| REQ-19 | none, by design: a measurement record, read against its rule; the looks are the owner's billed acts | `.ai-state/measurements/GOALS_FALSIFIER.md` | PENDING |
| REQ-20 | 3 acceptance, 9 unit: `test_each_keys_first_commit_and_each_goals_membership_are_as_computed_by_hand`, `test_the_computation_leaves_the_vault_as_it_was`, `test_the_computation_needs_no_model_credential` (+9 more) | `src/knotica/core/goals/pre_canary.py`, `scripts/goals_pre_canary.py` | COVERED |
| REQ-21 | 1 acceptance, 0 unit: `test_the_charter_command_exists_and_applies_only_after_the_owner_approves` | `commands/charter.md` | COVERED |
| REQ-22 | 7 acceptance, 28 unit: `test_the_goals_command_prints_the_table_and_its_json_is_goals_read`, `test_the_check_command_without_an_amount_previews_and_asks_nothing`, `test_each_exit_status_of_the_check_command_arises_on_its_case` (+32 more) | `src/knotica/core/goals/check_run.py`, `src/knotica/cli/goals.py`, `src/knotica/cli/goals_tables.py` (+1 more) | COVERED |
| REQ-23 | 7 acceptance, 36 unit: `test_the_cap_admits_2048_bytes_and_refuses_2049_before_waiting_on_the_lock`, `test_the_soft_level_is_reported_at_its_edge`, `test_the_size_is_measured_without_the_stamp` (+40 more) | `src/knotica/core/operations/hot_write.py`, `src/knotica/mcp_server/tools_dispatch_session.py`, `src/knotica/cli/session_layer.py` | COVERED |
| REQ-24 | 6 acceptance, 20 unit: `test_the_layer_reads_absent_then_present`, `test_a_layer_that_is_not_text_reads_unreadable`, `test_a_layer_that_cannot_be_read_reads_read_failed` (+23 more) | `src/knotica/core/hot_layer.py`, `src/knotica/mcp_server/tools_dispatch_session.py`, `src/knotica/cli/session_layer.py` | COVERED |
| REQ-25 | 4 acceptance, 28 unit: `test_an_entry_carries_its_time_principal_id_title_body_and_work_item`, `test_appends_keep_every_earlier_byte_and_give_unique_ids`, `test_two_appends_that_meet_both_land_one_commit_each` (+29 more) | `src/knotica/core/progress_journal.py`, `src/knotica/core/operations/progress_append.py`, `src/knotica/mcp_server/tools_dispatch_session.py` | COVERED |
| REQ-26 | 4 acceptance, 10 unit: `test_the_journal_reads_absent_then_its_entries_newest_first`, `test_the_journals_limit_holds_at_its_edges`, `test_a_cursor_pages_the_journal_and_text_that_is_no_entry_is_counted_skipped` (+11 more) | `src/knotica/core/progress_journal.py`, `src/knotica/mcp_server/tools_dispatch_session.py`, `src/knotica/cli/session_layer.py` | COVERED |
| REQ-27 | 7 acceptance, 16 unit: `test_the_base_lines_print_first_then_the_hot_section`, `test_nine_thousand_bytes_of_layers_print_within_the_budget_in_equal_cut_shares`, `test_when_shares_fall_under_256_bytes_the_layers_not_printed_are_named` (+20 more) | `src/knotica/core/hot_print.py`, `src/knotica/cli/status.py` | COVERED |
| REQ-28 | 2 acceptance, 15 unit: `test_the_census_lists_the_twelve_units_with_their_classes_and_grows_by_exactly_them`, `test_the_published_surface_and_codes_grow_only_as_the_step_says`, `test_the_goals_read_is_classed_read_and_granted_to_the_kind_that_may_read` (+14 more) | `src/knotica/core/capabilities.py`, `src/knotica/core/process_model.py`, `src/knotica/mcp_server/lane_next.py` (+4 more) | COVERED |
| REQ-29 | none of its own: a negative requirement, read by command at verification (`harness_version` for the shipped pins at the base and the head, and the existing pin tests) | `src/knotica/core/query_engine.py` | READ |
| REQ-30 | none of its own: the gates hold the documents to the code (the topology check, architecture coverage, the surface consistency check) | `docs/reference.md`, `docs/goals.md`, `docs/architecture.md` (+4 more) | GAP |

Four rows differ from the rest. REQ-18 and REQ-29 are negative requirements: they have no code of their own and are read by command or by one guard test. REQ-19 is a measurement record whose looks are the owner's billed acts after landing. REQ-30 stands at `GAP` for three reasons:

- `docs/dashboard.md` holds no text on the goals cell, the stat or the card, which the requirement lists.
- The tracker row of step 2.1 in `ROADMAP.md` still reads "in progress" and the block has no Landed paragraph. These are the landing records, written with this archive.
- The retrospective in `build-journal` is outside this archive, and no vault was read to check it.

### Tests added after the matrix was rendered

The matrix was rendered from the lanes' traceability at `5cebe34`. The coordinator's fixes after it added these tests, all on the requirements named:

| Requirement | Tests |
|---|---|
| REQ-20 | `tests/test_goals_source_names.py::test_a_folder_whose_name_ends_in_md_is_not_a_stored_source`; `tests/test_canary_isolation.py::test_a_script_that_reads_a_vault_reaches_nothing_of_the_canary` |
| REQ-23 | `tests/test_hot_write.py::TestLineEndings` (2); `tests/test_hot_layer.py::test_a_layer_an_editor_saved_with_crlf_keeps_its_stamp_and_its_bytes`; `tests/test_store_read_as_stored.py` (5) |
| REQ-24 | `tests/test_cli_session_layer.py`: three tests of `--from -`, eight of `--json`, `test_a_layer_saved_with_crlf_prints_plain_line_breaks`, `test_a_lone_carriage_return_in_the_layer_reaches_the_terminal_as_its_escape` |
| REQ-25 | `tests/test_progress_append.py::TestLineEndings` (2) |
| REQ-27 | `tests/test_hot_print.py::test_an_unreadable_layer_prints_one_line_naming_the_removal_that_frees_it` |
