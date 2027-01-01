# Roadmap — the self-improving memory core

<!-- Plan of record for turning knotica's careful but human-heavy loop into one autonomous core that
     runs both topic wikis and agent memory, and that can later be deployed and driven by a remote
     personal agent. Tool-agnostic on purpose: plain Markdown, readable and updatable with or
     without any pipeline. The design canon stays .ai-state/DESIGN.md; decisions stay ADRs. This
     file says what is built in which order, how each step is proven, and where it stands. -->

| Field | Value |
|---|---|
| **Status** | Plan of record. Steps 0.1, 0.2, 1.1 to 1.6 and 2.1 to 2.4 landed; stage 1 merged into `main` on 2026-12-15 and stage 2 on 2026-12-22; step 0.3 waits for the second machine |
| **Created** | 2026-11-22 |
| **Refined** | 2026-12-05 — sharing, the storage rule, the sync protocol, the vault catalog, first-hand Wasmer evidence ([§ 4](#4-decisions)) |
| **Baseline** | knotica 0.4.0 at `d93b1b3` — 21 MCP tools, 123 finalized ADRs, 3,589 tests |
| **Origin** | The proposal "Knotica: a self-improving memory core" (2026-11), reviewed against the code and its four source posts on 2026-11-22 — see [§ 6](#6-what-changed-from-the-proposal) |
| **Evidence base** | Private vault `knotica-memory` (repo `francisco-perez-sorrosal/knotica-memory`), the knotica project's own vault, with two topics, `memory-core` for reference knowledge and `build-journal` for build experience: a knotica knowledge base about building this feature, updated at the end of every step |

## 1. Goal

Today knotica improves itself only while a person keeps feeding it: ten kinds of step need a human
(ingest, curation, golden review, compile promotion, re-baselining, source approval, the ingest
handshake, guillotine verdicts, note drift, billed confirms). The goal is one core in which a person
owns **direction** (the charter and the goal list) and the **instrument** (judge, rubric, golden,
canary), and everything between the two runs on its own, measured, budgeted and reversible. The same
core serves two profiles — a topic wiki and an agent's memory — and can run locally or behind an
authenticated remote endpoint that a personal agent operates.

Knowledge is held in one vault per project. A generated catalog tells an agent which vault covers a
question, and a vault is shared — across the owner's machines, with remote agents and with named
collaborators — through one sync protocol in which the gate is the only writer to a vault's main
line. Self-improvement belongs to the memory profile exactly as it does to a wiki topic: whatever
the loop improves is versioned, measured and gated.

Done means all of these hold on the evidence base:

- Human touches per merged change fall from the baseline recorded in step 0.2 to four kinds only:
  charter, instrument, escalations, audits.
- The canary scalar stays flat or rises while the main scalar rises.
- Goals close without a human in the loop, and audited merges agree with the human at least 90% of
  the time.
- A remote personal agent can read, write and operate a vault through an authenticated endpoint,
  restricted to an allowlist of principals.
- An agent on any machine finds the right vault through the catalog, and a change it makes reaches
  every other copy only through the gate.
- The owner watches the whole memory system from one control center: every vault, connected to
  the catalog or managed on its own, with its state and what needs attention.

Non-goals: changing model weights; a multi-tenant hosted product (named collaborators on the
owner's own deployment are in scope, self-serve tenants are not); letting the system edit its own
instrument; replacing Obsidian as the reading surface, where it is read-only.

## 2. How to use this file

- **The tracker in [§ 3](#3-progress-tracker) is the single place progress is recorded.** The commits
  that land a step update its row in the same change.
- **One integration branch, one commit range per step.** Every step lands as direct commits on
  `docs/memory-core-roadmap`, which is kept rebased on `main` and stays open as a draft pull request
  so that CI runs on every push. The branch merges into `main` at each stage boundary, so decision
  records receive their permanent numbers stage by stage. A step that moves an invariant starts
  with its ADR draft and the `DESIGN.md` amendment, before code.
- **Step ids are stable.** Never renumber; a new step takes the next free number in its stage. Code
  and tests never cite a step id — the id-citation gate treats them as ephemeral. They cite ADRs.
- **Changing the plan is a commit to this file** plus an entry in
  [§ 4](#4-decisions). Reordering inside a stage is free; moving a step across a dependency named in
  its block is not.
- **Each step begins by re-reading its block** and restating its falsifier. A step whose falsifier
  fires is recorded as such and the plan is revised, not the measurement.

## 3. Progress tracker

Status values: `planned` · `in progress` · `landed` · `dropped`.

| Id | Step | Proposal | Bills | Status | Commits | ADRs |
|---|---|---|---|---|---|---|
| 0.1 | Timing-independent baseline | — | no | landed | `54fdb4b` | |
| 0.2 | Knotica project vault, version 0 | — | first scalar only | landed | `knotica-memory@b0c964d` | |
| 0.3 | Second-machine baseline | — | no | planned | | |
| 1.1 | Principals, audit trail, human-touch metric | PR 1 | no | landed | `3a609d8`..`f21d7c4` | `dec-124`..`dec-126` |
| 1.2 | Capabilities, access seam, portability ratchet | — | no | landed | `b635f4a`..`b54a4db` | `dec-127`..`dec-129` |
| 1.3 | Noise floor of the scalar | — | yes | landed | `97cc438`..`5bd9230` | `dec-130`..`dec-132` |
| 1.4 | Canary holdout | PR 2 | yes | landed | `c1f7545`..`d2af4f8` | `dec-138`..`dec-142` |
| 1.5 | Retrieval diagnostics | — | no | landed | `f3c9bd3`..`58110e2` | `dec-133`..`dec-137` |
| 1.6 | Control center: the cross-vault view | — | no | landed | `db3239a`..`676dd0a` | `dec-143`..`dec-149` |
| 2.1 | Goals, progress, hot layer, charter | PR 3 | goal checks only | landed | `788683a`..`fadfcbb` | `dec-150`, `dec-151`, `dec-154`..`dec-157`, `dec-159`, `dec-161` |
| 2.2 | Session protocol | PR 4 | no | landed | `49631e0`..`2d3f79d` | `dec-166`..`dec-169` |
| 2.3 | Charters and the vault catalog | — | no | landed | `6d8cb83`..`f36937a` | `dec-171`..`dec-184`, `dec-185` |
| 2.4 | Unattended writers | — | no | landed | `a3a55ef`..`7d21fcd` | `dec-152`, `dec-153`, `dec-158`, `dec-160`, `dec-162`..`dec-165` |
| 3.1 | Deterministic floors and content candidates | PR 6 (half) | no | landed | `6eab8cec`..`594d6a6f` | `dec-189`..`dec-197` |
| 3.2 | Real arena | PR 5 | yes | in progress | | |
| 3.3 | Budgets and adaptive depth | — | no | planned | | |
| 3.4 | Worker seam and the headless-client worker | PR 7 | yes | planned | | |
| 3.5 | Rubric evaluator | PR 6 (half) | yes | planned | | |
| 3.6 | Scale benchmark | — | no | planned | | |
| 3.7 | Sync protocol for shared vaults | — | no | planned | | |
| 4.1 | Autonomy levels and escalation | PR 8 | yes | planned | | |
| 4.2 | Sampled audits and circuit breaker | PR 9 | no | planned | | |
| 4.3 | Screener-assisted instrument review | PR 10 | yes | planned | | |
| 5.1 | Episodes and capture | PR 11 | no | planned | | |
| 5.2 | Profiles and memory tools | PR 14 | replay grading only | planned | | |
| 5.3 | Dream passes and claim status | PR 12, PR 13 | yes | planned | | |
| 5.4 | Outer loop | PR 15 | yes | planned | | |
| 6.1 | Ref-targeted transactions and the version-control port | — | no | planned | | |
| 6.2 | Remote spike on Wasmer Edge | — | no | planned | | |
| 6.3 | Edge version-control adapter | — | no | planned | | |
| 6.4 | Stateless runtime state | — | no | planned | | |
| 6.5 | Authentication and authorization | — | no | planned | | |
| 6.6 | Jobs and the worker plane | — | yes | planned | | |
| 6.7 | Deploy and connect agents | — | no | planned | | |
| 6.8 | Database tier | — | no | planned | | |

"Bills" means the step cannot be demonstrated without an LLM credential
(`CLAUDE_CODE_OAUTH_TOKEN` preferred, `ANTHROPIC_API_KEY` as the metered fallback).

## 4. Decisions

### Made

| Date | Decision |
|---|---|
| 2026-11-22 | The worker is a **headless client first**: a non-interactive Claude Code (or other agent) session that fulfils the existing `handoff` stage through the MCP surface, behind a `Worker` seam. A server-side generator may follow as a second adapter. Client-as-brain is not amended |
| 2026-11-22 | The evidence base is the private repo `knotica-meta-memory`, vault name `meta-memory`, first topic `memory-core`, built with knotica 0.4.0 as it is so the starting state is on record. Renamed on 2026-12-05 |
| 2026-11-22 | One branch and one pull request per step. Superseded on 2026-12-04 |
| 2026-11-22 | The LLM credential is supplied on request, at the first step that bills |
| 2026-11-22 | This file is the plan of record and lives at the repository root |
| 2026-11-22 | The remote target is Wasmer Edge, driven by a remote personal agent, behind authorization. Everything runs locally first; the architecture is kept deployable from step 1.2 on ([§ 8](#8-deployment-readiness-rules)) |
| 2026-12-04 | Every step lands as direct commits on the integration branch `docs/memory-core-roadmap`, one commit range per step, with no pull request per step. The branch is kept rebased on `main` and stays open as a draft pull request, which is what runs CI on each push. It is developed from two machines, which meet only in the remote. Supersedes the 2026-11-22 decision of one branch and one pull request per step |
| 2026-12-05 | The integration branch merges into `main` at each stage boundary. Closes O-10 |
| 2026-12-05 | Step 0.1 fixes only the timing-dependent test that reddens CI. The two tests that fail only on the second machine move to step 0.3, done when that machine is in use |
| 2026-12-05 | Audiences: the owner and their agents on two machines, remote personal agents, named collaborators, and other projects. Sharing with people means named collaborators granted rights per vault on the owner's deployment |
| 2026-12-05 | One vault per project. A catalog, generated from each vault's own charter, tells an agent which vault covers a question. Vault repositories live on a git forge; the hosted app holds the catalog and never the repositories |
| 2026-12-05 | The storage rule: whatever the loop improves, measures against or gates lives in git; what it learns from (session notes, episodes) and whatever can be rebuilt from git may live in a database; evaluations read frozen exports of database content. A plain local vault needs no database |
| 2026-12-05 | The sync protocol: an agent finds the vault in the catalog, clones or pulls it, works on a branch, pushes that branch, and the gate merges or quarantines it. Only the gate writes a shared vault's main line. Related micro-edits share one work-item branch. Until step 3.7 lands, a shared vault has one writing machine at a time, handed over by a push and a pull |
| 2026-12-05 | Self-improvement is part of the memory profile: its capture and consolidation prompts are evolvable substrate in the vault and pass the same gate as a wiki topic's |
| 2026-12-05 | Capture is two-tier: a session note only when a session produced a decision, a correction, a surprise or a measurement, and one retrospective per step distilled from those notes |
| 2026-12-05 | Obsidian is read-only on these vaults. The owner's own thoughts enter through note capture |
| 2026-12-05 | Wasmer Edge stays the remote target. The evidence for what it carries is the owner's two deployment ledgers and Wasmer's own Edge skill ([§ 13](#13-sources)), which outrank vendor posts |
| 2026-12-05 | The review and the three research reports of 2026-11-22 no longer exist. Their conclusions survive in [§ 6](#6-what-changed-from-the-proposal) and [§ 11](#11-remote-target), and step 0.2 ingests the sources that replace them. Research reports are ingested as sources from now on |
| 2026-12-05 | The evidence base starts with two topics: `memory-core` for reference knowledge and `build-journal` for build experience. Each keeps its own score, and the second becomes the memory profile at step 5.2. Closes O-11 |
| 2026-12-05 | NVIDIA Auto Ontology is not adopted: it models database schemas and single chat transcripts, detects no topics, builds no hierarchy, and runs as a multi-service stack. Three ideas stay as candidates, each built only when a measurement asks for it: closed relations between claims (supersedes, contradicts, refines, precedes), computed where possible and each carrying a quoted source; a coverage score for the catalog's answerability check; and aliases in a page's frontmatter that search matches. Closes O-12 |
| 2026-12-05 | The hosted memory uses Wasmer's free plan for the experiment and for read-only hosting, and the paid plan from the moment a hosted vault holds episodes that exist nowhere else. Closes O-13 |
| 2026-12-05 | Ephemeral knowledge is recognized when it enters, and retiring it rewrites no pointers. A source declares its lifetime at ingest — durable, or ephemeral with a review date — and may name the source it supersedes. Retirement shrinks a source in place, under the same citation key, to the passages pages cite, a short abstract and the commit that holds the full text. Staleness travels as claim status: a claim resting only on ephemeral or superseded sources is flagged and re-grounded one at a time, when the verify pass reaches it or something contradicts it, never in bulk. Closes O-15 |
| 2026-12-05 | A visual control center covers the whole memory system: every vault, whether connected to the catalog or managed on its own. It is the existing dashboard generalized by one level, not a second application. It is built in parallel with the system — each step adds its view in the same commit range — so the memory can be watched from it as it grows |
| 2026-12-05 | The evidence base is named `knotica-memory`, vault and repository alike: it is the knotica project's own vault. "Meta-memory" now names the general layer, the catalog and the control center. Supersedes the names in the 2026-11-22 decision |
| 2026-12-05 | Vaults come in three kinds, which the catalog records. A subject vault holds knowledge about a subject, like the owner's `agentic-systems` and `decision-making` vaults. A project vault holds what one project draws on and the journal of building it; `knotica-memory` is the first. A personal vault holds what follows the owner across projects; it is wanted and not yet scheduled |
| 2026-12-05 | The proposal's four source posts and the LLM-wiki gist are ingested into the subject vault `agentic-systems`, which already covers agent memory and self-improving agents. `knotica-memory` keeps what is specific to the project; its pages report the posts' claims as the proposal used them. Closes O-16 |
| 2026-12-05 | The baseline is taken with the system as it is, false lint findings included. A later fix to the linter is an instrument change and is recorded as one, not as an improvement of the knowledge |
| 2026-12-05 | The actor of each vault operation is recorded as git commit trailers on the vault commit, naming the principal's kind, id and surface. Git history is the audit trail, and the `log.md` grammar is unchanged: the log keeps only the latest entry per page (td-078), so it cannot be one. Closes O-2 |
| 2026-12-06 | The timing-dependent watch-mode test is fixed now and leaves step 0.3: it failed CI on a documents-only push, so it was never a second-machine problem. Step 0.3 keeps the `uvx` test. Amends the 2026-12-05 decision that moved both tests to step 0.3 |
| 2026-12-06 | A call that declares no principal is the owner's: it records `human` / `owner` on the command line, over MCP and from the dashboard. A worker or a script declares itself an `agent`, the loop on its schedule records `policy` / `loop`, and a gate's verdict records `gate`. A forgotten declaration can then only over-count the owner. Tool and flag descriptions tell a caller to leave the declaration empty unless told to declare |
| 2026-12-06 | A merged change is each commit on a vault's default branch, following first parents; a merge counts once and holds the commits it brought in. A human touch is a commit a person made whose operation is a decision; run records and vault upkeep never count. The metric counts commits, not messages, so it does not continue the hand count of step 0.2 |
| 2026-12-06 | A fourth trailer, `Knotica-Operation`, names the exact operation from a closed set that can only grow, and the classifier reads it. Commit subjects reuse one name for several things (`loop` covers a re-baseline and loop bookkeeping), so reading the subject would have meant matching title wording. Amends the 2026-12-05 decision, which named three trailers |
| 2026-12-06 | In a long pipeline the whole suite is run at three or four strategic checkpoints, not at every commit; each step is gated on its own targeted check. The final state still passes the full verification chain |
| 2026-12-06 | The access check of step 1.2 binds every entry point: an MCP tool call, a command of the command line and a loop pass on its schedule. The step's text named one seam, `vault_ctx.py`, which does not carry every call |
| 2026-12-06 | Any baseline set by hand is an `instrument` act, in either direction: setting it, re-freezing it from history, and choosing its policy. Replaces "lowering a baseline" in the class list of step 1.2 |
| 2026-12-06 | An arena promotion inside a loop pass is the gate's commit, like any other verdict. The code changes at step 3.2, which rebuilds the promotion path. Closes O-17 |
| 2026-12-06 | The coordinator's writes to `build-journal` name the principal `agent` / `coordinator`, every one. An unnamed write counts as the owner's, and the journal is a standing instruction the owner does not review before it lands |
| 2026-12-06 | Answers to the intent questions of step 1.2. Every published MCP tool but `home` takes the principal declaration. The shipped policy grants `agent`, `gate` and `policy` every class but `instrument`. "Never `instrument`" binds every policy and covers `gate`. A pass started by a call is one `operate` act and keeps its own baseline bookkeeping. The trainset is not part of the instrument. CI checks only the lean import on Python 3.13; the whole suite stays on 3.12. Only the shipped policy exists, and nothing selects another. For the portability ratchet a use is the act, not the import |
| 2026-12-07 | Where the access check runs was decided by a criterion the owner set: more quality and flexibility, even at more refactoring. One decision is called at each entry point's edge, over a request that carries the unit, the whole principal, the vault and the topic, so that a richer policy later changes no call site. Behind the edges the vault writer refuses an instrument change recorded for a principal that is not a person, on any path. The classification lives in a module of its own, so rule D3 names no file |
| 2026-12-07 | A refusal never tells a caller to name itself as a different principal. Its fix says whose act it is and to ask them. On a self-declared principal, any other wording coaches an honest agent to claim to be a person |
| 2026-12-07 | A loop pass whose reading its caller supplies (`improve loop` with the hidden `--fake-scalar` flag) is an `instrument` act: the caller chooses the value, so it is a baseline set by hand. Verification found an agent able to re-freeze a person's baseline through it; the owner's decisions of 2026-12-06 on hand-set baselines and on a pass's own bookkeeping already covered the case |
| 2026-12-07 | A record of the loop's own state changes a baseline only when it carries the reading the baseline was taken from. Without one the stored baseline is kept and the rest of the record is written; a reading that does not match is refused; and such a record never changes the baseline's policy, which only the hand-set act changes. A first version refused every unmeasured change, and was dropped before it was committed: it turned a baseline set by hand during a pass into a failed pass |
| 2026-12-07 | Step 1.3 changes every comparison of a scalar with a baseline, and not only the loop's verdict. The intake counted 11 in 6 modules; the code research found more (the arena's clearance of its best variant and the "baseline unreachable" finding among them), and the spec lists them as a closed set. One decision gives a three-way verdict (better, worse, within noise) and each site states which verdicts pass. A topic with no band in use behaves as before. The owner chose the widest of three scopes. The reason is in the history of `decision-making`: the loop there recorded 15 verdicts, 11 of them regressions, one 0.0002 under its baseline with no file changed, and two of the arena races that followed promoted the same sentence into the query prompt |
| 2026-12-07 | Putting a measured spread into use for a topic is an `instrument` act, a person's alone: thresholds are multiples of the spread, so whoever sets it sets how strict the gate is. Measuring is `operate`; a measurement an agent ran is recorded and waits |
| 2026-12-07 | Step 1.3 also closes td-086 and corrects the eval's price table. It rewrites the decision td-086 sits in, and its repeat mode previews a cost that the table overstates 2.9 times: the table still holds the prices of the models pinned before |
| 2026-12-07 | A person may set a topic's baseline as the mean of a repeat measurement. A one-run baseline carries its own noise into every later comparison, so a lucky reading makes later runs look like regressions; with ten repeats the noise of a comparison falls from 1.41 spreads to about 1.05. A pass's own first reading stays a one-run baseline. This changes what a baseline is, and the reading rule of step 1.2 grows with it |
| 2026-12-07 | The arena's best variant must beat the baseline beyond noise from step 1.3 on. Picking the best of several noisy scores still promotes an unchanged prompt in about 7% of races by the step's research, so step 3.2, which rebuilds the arena, also confirms the winner with a fresh run before promotion. Step 1.3 adds no billed call to a race |
| 2026-12-07 | Step 1.3 leaves the three per-question comparisons as they are (td-087). It gives every scalar-level comparison a band, which stops the cascade from starting on noise; the research gives a sound rule for the scalar and none for a single question. The repeat measurement keeps each question's flip rate for the step that takes them on |
| 2026-12-07 | Design review of step 1.3. Each margin is a multiple of the standard error of its comparison, which depends on the spread and on how many runs each side averages: 2 for a gate, 3 for a comparison made on every pass (the loop's verdict, the status gate and the raise under the `best` policy). "Multiples of the spread" would have hidden a factor of the square root of two. An independent statistics review raised four challenges; three changed the design and the fourth, a shift shared by a whole day, waits for the step's own measurement (td-088) |
| 2026-12-07 | A band can be taken out of use by the same person's act that puts one into use, with no new unit: what raises autonomy is switched on per topic and must be switchable off without a new billed measurement. A band also stops applying at once when the golden set in force differs from the one it was measured on; a topic with no band behaves as before |
| 2026-12-07 | The evidence base is measured in two sessions of five repeats on different days, so that day-to-day drift is inside the band, with the stopping rule and the falsifier's rule fixed in the plan before the first billed run. Step 1.3 therefore lands no earlier than the day after its code is green. `decision-making` is not measured before the stage merge: each measurement commit there would trigger a billed observation by the installed daemon |
| 2026-12-08 | The code of step 1.3 is complete: the measurement mode (`improve eval --repeats`), the noise record, the band and its adoption by a person (`band-adopt`, `improve loop --adopt-band`, `loop action=adopt_band`), the one comparison decision at its twelve members, the guards on the loop state and on a merge, td-086 closed, and the scalar reported with its band. The step is not landed: the second session of five repeats on a later day, the report `.ai-state/measurements/NOISE_FLOOR.md` and the falsifier's verdict are pending, and td-087 and td-088 stay open |
| 2026-12-09 | Step 1.3's merge guard also protects a topic's frozen golden set. The step's final verification showed that a merged change to the golden set's manifest made a band stale, so a non-person took a band out of use. A merge that would change a topic's `golden.jsonl` or `MANIFEST.json` is now refused, and a golden set reaches the default branch only by a person's freeze. The review's staging files stay outside the guard (td-092). |
| 2026-12-09 | Step 1.3's merge guard is a list, and the list is the limit. Three verification rounds each got something past it with a branch built by raw git outside knotica (a link standing in for a folder, a criss-cross history, a link under the vault's own machine folder, a `.gitattributes` line), and nothing with knotica's own tools. The step fixes each finding, states plainly that a hand-built branch can still disturb a vault in ways the list does not name, as a commit made by hand can, and leaves the complete answer to step 3.7, where branches from other machines arrive: there the gate admits a candidate by an allowlist of what knotica's own flows write (td-094). Two rules the rounds produced hold on every vault: the store never writes or deletes through a symbolic link, and the guard judges what a merge would commit, not a prediction of it. |
| 2026-12-09 | Step 1.5 (retrieval diagnostics) is built before step 1.4 (canary holdout). Step 1.3 had to wait a day for its second billed session, and of the stage's remaining steps 1.5 is the one that does not depend on the noise band, where the canary's alarm is measured in it. Reordering inside a stage is free by § 2; step 1.4 stays next in order after 1.3. Step 1.5 is built on a side branch of the integration branch and rebased onto step 1.3's landing. |
| 2026-12-10 | Step 1.3's falsifier reads **cannot tell**, by the rule fixed before the first billed repeat. Ten repeats of `memory-core` in two sessions on different days give a pooled spread of 0.002881 at 42 questions; scaled to 20 questions that is 0.004174, with one-sided 95% bounds of 0.001351 and 0.005936, on both sides of the roadmap's 0.005. The decision that replaces the fixed margins by multiples of the measured spread is not refuted: that needs an upper bound under 0.00354. The roadmap's sentence for the falsifier is left as it is. |
| 2026-12-10 | The owner put the measured band into use on `memory-core`, with the baseline set to the mean of the ten repeats: the evidence base now reads 0.9641 ± 0.0029, its baseline an average of 10 runs where it was one run at 0.9644. A later reading is called better or worse beyond 0.0060 and raises the recurring alarm beyond 0.0091. Set aside: keeping the one-run baseline, with thresholds of 0.0081 and 0.0122; not putting a band into use yet. |
| 2026-12-10 | Step 1.5's diagnostic keeps its exact reading of whether a cited page existed at a commit: it asks git, the same on every machine. Its first verification showed that the loop's fault classifier asks the filesystem of its clone instead, which on macOS folds letter case and Unicode form and follows links, so the two named different causes for such a name. The owner chose to state the limit and change neither reader: the agreement is claimed only where each cited name is the exact name of a regular file at the commit or matches nothing at all, and td-095 records that the classifier's own answer depends on the machine it runs on. |
| 2026-12-10 | A step adds no new minimum version of an external tool unless it buys something important. A fix in step 1.5 read names NUL-delimited, which needs git 2.38; the owner chose to avoid it, and the read went back to a form any git serves. |
| 2026-12-10 | Step 1.5's falsifier reads **not fired**, by the rule fixed before the product measured (the ceiling is exactly 1.0, at the newest generation of every topic of every configured vault): recall is 1.0000 on `agentic-systems`, 0.8810 on `decision-making` and 0.9762 on `memory-core`. The roadmap's sentence runs one way: recall at the ceiling everywhere would have meant the diagnostic could wait for step 3.6; recall below it on two topics does not by itself show that it could not have. The record takes no decision ([measurement](.ai-state/measurements/RETRIEVAL_FALSIFIER.md)). |
| 2026-12-10 | Steps of stage 1 run in parallel sessions that share the one worktree. Step 1.4's intake, research and specification started in a fresh session while step 1.5 was finishing, writing only under its own working folder until the tree is handed over; step 1.6's front half starts the same way in the session that landed step 1.5. One working tree serves one branch and one set of running tests at a time, so each hand-over goes through the owner. |
| 2026-12-12 | A topic's canary is a second frozen set written from its stored sources, screened inside its generation and signed by a person from a summary. The screen is the criteria, deterministic flags and a model reviewer; no person reads every candidate. The person who freezes sees the totals, the flags, and who stored each document and when, with a sheet to spot-check, and generation draws as of a commit that person names. This is step 1.4's answer to O-4 for the canary. |
| 2026-12-12 | The canary's alarm is "the canary is worse and the main scalar is not", wider than step 1.4's sentence, decided and recorded at each look with both bands in use. The canary has its own measured band, put into use by a person, and is evaluated on request only, at commits on the default branch's line. The merge guard protects the canary's folder and golden's reviewed file (td-092 closed). No unit of knotica returns canary text: a report carries the canary's scalar, its band, its looks and the alarm, and nothing for a single question, no seed and no coverage. |
| 2026-12-13 | Hostile vault data is closed by construction, not by a list of cases. Step 1.5's third verification found seven checks at six sites, each named for the case that broke it, and six new breaks each just outside one of them; over MCP's real stdio transport a record holding a lone surrogate closed the session. The owner chose to close all four places the verifier named, the two in shared code at the shared point: every tool answer is made safe for the transport where a result is built, git's text is UTF-8 whatever the locale, a generation is read in guarded steps, and a cited page exists when one listing of the commit's tree holds its path. The owner also fixed the stop rule before the next look: one bounded verification of the rework, and anything new outside it goes to the ledger unless it is a wrong answer on well-formed data or a regression. |
| 2026-12-13 | Every act on a canary is a person's, of class `instrument`: its generation, its freeze, an evaluation, a measurement and putting its band into use. This reverses "any principal, counted" of 2026-12-12: a canary an improver can read stops measuring what the improver has not seen. Every look is counted and recorded whatever its outcome, nothing of a score is shown before its record exists, and only a person's look clears a fired alarm. |
| 2026-12-13 | After the statistician's consult on step 1.4: the alarm's main side compares answer quality, and the alarm is armed only when both baselines were taken at one commit; a look records a central and a conservative figure of the loss it could have seen, and reports show the conservative one; the measurement record states the false-alarm rate by two methods and names the honest one by a rule fixed beforehand. |
| 2026-12-13 | The other choices of step 1.4's specification stand as the owner decided them on 2026-12-12 and 2026-12-13; the archived specification gives them under its key decisions (`.ai-state/specs/SPEC_canary-holdout_2026-12-15.md`). |
| 2026-12-14 | Step 1.4's code is complete, verified and on the branch, and every one of its commands was rehearsed against real models on a copy of the vault before any act on it. Its measurement needs a second session of repeats on a later day, so the owner decided that the working tree is handed to step 1.6 before step 1.4 lands. Step 1.4 finishes from copies of its own: its acts on `memory-core` are typed from the build they were rehearsed at, and from here it adds to the branch its measurement record, its roadmap rows and its state files, and source code only if an act shows a defect. Step 1.6 builds on the branch as it stands and rebases onto what step 1.4 adds; whichever of the two lands second rebases, and step 1.4's commit range may then be in two parts. |
| 2026-12-14 | A billed canary act bounds its own spend from inside and records it: a look stops new requests at the amount confirmed, a preview whose estimate is what the last run cost asks for the estimate and a quarter, and a generation's estimate is one figure whatever seed is drawn. These came from rehearsing every command against real models on a copy of the vault, which the owner asked for before any act on it; the rehearsal found five defects no test had. |
| 2026-12-14 | The owner had step 1.4's coordinator, an agent, type the canary's acts on `memory-core` in the owner's stead ("run them as me"). The records say `human` / `owner`, which there stands for the owner's word and not the owner's hands; the measurement record says so at its head. The lift holds for the canary's acts of step 1.4 and for nothing else. |
| 2026-12-14 | `improve eval`, `improve freeze` and `improve bootstrap-train` take `--vault NAME`, and every command they print carries it when the flag chose the vault. The commands that bill were the ones that could not name their vault (td-074, which now covers `improve compile` and `improve promote` only). |
| 2026-12-14 | Step 1.6's choices, as the owner made them at intake, at the specification's review and at the design's review: the attention rule is one rule on the server, read by every surface; selecting a vault is view only and one "make default" control, in two steps with its consequence shown, is the only act of the dashboard that moves the configured default (the owner added the control; the recommendation was to leave the default to the command line); a vault or a topic that cannot be read, or whose content cannot be parsed, is a listed hole; a trend compares the newest evaluation with the one before it and moves only beyond the noise band; last activity is the newest commit of each kind of author; the human-touch metric is shown in a vault's lanes; the falsifier is read by two fixed questions. The archived specification lists them all under "Key Decisions" |
| 2026-12-15 | The canary of `memory-core` is in use at 0.9825 ± 0.0015: the mean and the pooled spread of ten repeats in two sessions, at the commit the main baseline stands on. By the rules fixed before the first repeat, one lost question shows, and an unchanged wiki fires the alarm in 3.2% of runs of 10 looks at the multiple 3. The set was frozen as generated, on the owner's word, with no candidate dropped by a person. |
| 2026-12-15 | Before step 1.6's verification the owner decided four points put as a questionnaire. The overview's `NOT_CONFIGURED` refusal names its cause from a closed set of four (`no_file`, `unreadable_file`, `invalid_file`, `no_vault`), so that a surface chooses its words from the cause: the owner's choice over the recommendation, which was to show the server's message beside the setup text and file the typed cause as debt. Three presentation choices change: a default vault that is not ready keeps its default mark in the switcher, making a vault that is not ready the default ends with no next step, and a signal whose urgency is none of the three reads as blocked. Six items outside the step are filed as debt and none is fixed in it (`td-118` to `td-123`). And step 1.6 lands after step 1.4, on the conditions step 1.4's coordinator named |
| 2026-12-15 | The overview's time bound on the owner's three vaults is 3 seconds, changed from 2 by the measurement the specification left it to (`.ai-state/measurements/CONTROL_CENTER.md`): all eighteen calls measured were within 2 seconds, but the slowest, the first call of a session with the file cache cold, by 33 milliseconds. The verifier judged the change supported and noted that the record would also have confirmed 2. The owner kept it at 3 seconds the same day |
| 2026-12-15 | Stage 1 merges into `main`, at the owner's word, as a fast-forward of `main` to the integration branch; the finalize hook on `main` numbers its 26 decision drafts `dec-124` to `dec-149`. Seventeen architectural drafts were first given the dissent a numbered record must carry, each from its own considered options, since a draft is not checked for it and the health check refuses a numbered record without one. The tracker's ADR column names each step's records |
| 2026-12-15 | Step 1.6's falsifier, first reading, on the day stage 1 merged into `main` and the overview landed: to "Since the overview landed, did you open vaults in turn to learn their state?" the owner answered "No"; to "What was missing?", "Nothing was missing". Not fired. The second reading is due fourteen days after this one, on 2026-12-29, or at the owner's first session after that day |
| 2026-12-16 | Step 2.1's intake. O-3 is closed: `HOT.md` is not scored. It serves sessions only, printed at session start and returned by step 2.2's `begin`, never read by `query`'s answer path, refused above a hard cap at write, and its edits pass no gate. A goal closes only by its check: no unit sets `passes`; the check's own verdict does, recorded as the gate in the same commit as the check's evidence, and requesting a check is an `operate` act, previewed and confirmed. This replaces the block's "one operation that only the gate principal may call": principal kinds are self-declared, so any caller that declared `gate` could have closed a goal with no check behind it. The step is built at the Full tier in two parts, goals and the session layer, from one specification and one design |
| 2026-12-16 | At 00:18 PST the owner made `knotica-memory` the default from the dashboard. The loop daemon works on every topic of the default vault, and its process had loaded its code before stage 1 reached `main`; it followed within seconds. In eight minutes it made 16 commits on `knotica-memory`, none pushed: an evaluation of `memory-core` at 0.9633 that it called a regression below 0.9641, though the band in use put it inside noise; a billed arena race of four prompts that promoted one as the topic's own `query.md`; and a rewrite of the loop state that dropped the band, the baseline's run count and its measurements. About $12 to $15 at list prices, $2.98 of it recorded. The canary was not touched. The owner unloaded the daemon, put the default back on `decision-making`, reloaded the daemon on the current build, and chose to reset `knotica-memory` by hand to its pushed state, keeping the 16 commits in a bundle |
| 2026-12-16 | Step 2.4, "Unattended writers", is added to stage 2 from the incident of the same day. The owner asked whether reset and repair could be automated. The answer, accepted: prevent and detect automatically, and repair by a plan prepared per scenario that a person applies with one confirm. Fully automatic repair was set aside because every change to the instrument is a person's act (the decisions of 2026-12-07 and 2026-12-13). The step bills nothing and runs as a lane beside step 2.1; the files both steps touch are edited in sequence |
| 2026-12-16 | Choices at the review of the specifications of steps 2.1 and 2.4, each as recommended. Step 2.1's falsifier is read by the sibling gap: each goal carries a held-out sibling question drafted with the charter and sealed until the goal first closes; the reading fires when at least half the siblings of closed goals fail, reads not fired when at most a fifth fail, and cannot tell below five closures or in between; one paired look of the canary serves as a harm alarm. The canary as the primary test was set aside: at 0.9825 on 42 questions one question is worth 0.024 and the headroom is 0.0175, so it can show harm but not gain. The rule is fixed in `.ai-state/measurements/GOALS_FALSIFIER.md` before the first billed look and read after the step lands, once five goals have closed, and the session that drafts the siblings does no goal work. Revealed siblings are offered to the golden review; only a person's freeze adds them. Approving a goal list and switching a topic's autonomy are both `instrument` acts, a person's alone. Autonomy is on or off per topic, off when no record says on, and the loop daemon works on every topic switched on in every configured vault instead of following the configured default |
| 2026-12-16 | Choices at the review of the designs of steps 2.1 and 2.4. The owner approved step 2.4's six amendments of `DESIGN.md` § 7: the checks inside `core` grow from two to four (the writer floor, and the per-topic switch for an unattended principal); the repair's undo is a second exception to one commit per operation, a branch move backed by a bundle verified first and made only on a person's confirm; whole-file rewrites keep the fields they do not know and never replace a record they cannot read, and each vault records its lowest allowed writer; the merge guard protects `autonomy.json` and `.knotica/format.json`; `instrument` widens to whether the loop may act unattended; the daemon ticks only topics switched on. The owner accepted step 2.1's four choices beyond its specification: its writers refuse a vault off its default branch, a check whose model or runner changed since its preview re-previews, a stored answer is capped at 2,000 characters and marked when cut, and a fallback for structured parameters (not needed: the lane carries them) |
| 2026-12-17 | Step 2.4's build, at the owner's review of its verification. The owner accepted two rules the forced reviews drove beyond the specification: a revert never restores six records (each loop state, golden set, golden review and canary folder, the autonomy record and `.knotica/format.json`), and it restores each path to the parent of the oldest flagged commit that changed that path, keeping any path an attended commit or another machine's pushed commit changed later. Neither touches how a switched-on topic learns; a repair leaves more for a person to settle. The falsifier's reading in the block is corrected to the specification's words (the overview read-only, by the owner; prevention against older builds is not what is falsified), since nothing had been read. Three forced reviews found ref moves outside the writer floor's admission, a cross-topic merge of a source candidate, and a revert rewinding a person's page, each closed before the step's end; the final verification passed with findings, none blocking |
| 2026-12-17 | `memory-core` is restored, at the owner's word. The coordinator saved the old daemon's 16 commits in a verified bundle and reset `knotica-memory` to its pushed state (`ed134d1`); the overview reads the band in use again (± 0.0029 from 10 repeats), the score 0.9644, no signal. The daemon was reloaded by the owner on 2026-12-16 on the current build, following `decision-making`; it reaches step 2.4's build only at stage 2's merge, after its unload |
| 2026-12-17 | Vault pushes. The coordinator has pushed the evidence base by hand after each journal write; the owner asked for it to be automated. The journal tool now pushes after it stores, and step 3.7 gains a knotica push after a write, switched on per vault with a remote by a person |
| 2026-12-17 | Choices after step 2.1 landed, put as a questionnaire, each as recommended. A renamed source counts as stored from its rename when a goal's pre-canary membership is reported: the rule the specification left provisional stands, so no goal is reported pre-canary on the strength of a name the cut never held (reading B reports the column and does not use it). The canary's look plan no longer counts a folder named like a source record as that record (`td-128`, the shape step 2.1 fixed in the goals' listing); the fix can change which measurements refuse for missing records and no score, and the instrument's version does not depend on that file. The owner's acts of step 2.1 on `memory-core` come before stage 2's merge, from the stage branch's build, after a rehearsal of the goal check on a copy of `knotica-memory`; each billed run still waits for the owner's yes with its cost. Step 2.2's intake starts in the same session |
| 2026-12-17 | Step 2.2's intake, four choices put as a questionnaire, each as recommended. A work item's claim creates its work-in-progress branch and refuses a second claimant; a session may put its page edits on that branch through the write path that exists, and `end` publishes it for the gate, while edits made as today still commit to the default branch: every edit on the branch stays step 3.7's. The one recommended work item follows one order: an item claimed and never ended, then a blocking condition the caller may act on, then the first failing goal, then the first open gap, then "nothing to do" as an answer; what only a person may do is reported and never recommended to a caller that is not a person. `begin` says that no budget is tracked yet and gives the per-run ceilings as facts; step 3.3 fills the field. The first real sessions are the coordinator's on `build-journal` of `knotica-memory`, declared `agent` / `coordinator`, from the step's closing onward. No goal list or journal exists yet on the owner's vaults, so each criterion is verified on a scratch vault |
| 2026-12-17 | Choices at the review of step 2.2's specification, put as a questionnaire, each as the coordinator recommended. The gate's kind for published session work comes forward from step 3.1 into step 2.2, without 3.1's floors: judged as a source candidate is, kept when refused, never raced through the arena; step 3.1 then adds its floors to that kind. This is a change of plan (§ 2). `end` takes an outcome, against the architect's first recommendation: a session publishes its claim or keeps it open, so an item that spans sessions is judged once, when it is published, and a session that stops partway names its item in its entry and hands nothing half-done to the gate. The falsifier is read from committed journal entries: each entry made through `end` on `build-journal` carries one fixed line saying what the session needed beyond the bearings, the first ten such entries within 60 days of landing are counted whatever their principal, and the reading is fired at five or more needing something, not fired at two or fewer, and cannot tell otherwise; the rule is committed under `.ai-state/measurements/` before the first real session. A person's `begin` is recommended all five checks only a person can clear (the writer floor, an unreachable baseline, a changed instrument, a fired canary alarm, flagged unattended commits) ahead of failing goals. The specification makes three acts of the two the roadmap names: `begin` reads, the claim is its own write, and `end` writes, so each unit keeps one capability class. After the specification the estimate is 40 to 50 agent runs, up from the intake's 32 to 40 |
| 2026-12-18 | Step 2.2, the claim's branch as a place to work. The interface design showed three holes that follow from the two choices above (edits may go on the claim; a session may end and keep its claim open): `write_page` replaces a page whole while `read_page` read only the default branch, so a session continuing a kept-open claim would overwrite the earlier session's edit unseen; a gap's source would land off the claim that holds its pages; and a claim on an item whose work the gate refused would start from the default branch, blind. The owner chose to fix all three in this step: `read_page` reads a claim's branch when given its handle and the default branch exactly as before without one, `store_source` stores on a claim, and a claim on refused work starts from that work. One optional argument on a published tool, no new tool and no new unit. Stepping back to a claim that is only a marker was offered and not taken. The estimate is 45 to 55 agent runs |
| 2026-12-18 | Choices at the review of step 2.2's design, put as a questionnaire, each as recommended. The owner approved two amendments of `DESIGN.md` § 7, each one added sentence and no change of meaning: to one commit per mutating operation, that a ref move (creating, publishing or removing a work item's claim) is not a commit, is made inside the vault's mutation span, and that `end` is one operation making one commit and at most one ref move, a failure between the two leaving the entry committed and the claim open; to loops working on a clone, that a claim and its copy are on the live vault as an ingest session's are, are not a loop, and that the gate still judges published work on a clone. The surface is one verb, `session`, on the `improve` lane with the actions `begin`, `claim` and `end`; `knotica improve session` reads the bearings and `session claim` and `session end` act; `end` takes `claim_outcome` of `publish` or `keep_open` with no default; the new codes are `CLAIM_HELD` and `UNCLEAN_EXIT`; the plugin commands are `/knotica:begin` and `/knotica:end`. Claims are named outside every sweep; refused work is kept and never pruned until a later step adds a person's prune; `td-127` stays open and seven census and field pins of landed steps move. Production code may start |
| 2026-12-18 | Step 2.2, the gate after a trial. Before any gate code, one work branch was published by hand on a scratch vault and the loop run once with a stand-in evaluation, for a pass, a refusal, a failed evaluation and a merge the guard refuses. It showed five places where the design did not match the code, and the owner adopted four amendments. Published work whose evaluation fails is kept as work that failed evaluation, listed by `begin` with that reason, and judged again when republished; it was stranded before. Refused and failed work are kept under names of their own (`work/refused/`, `work/failed/`) and claims under `work/claim/`: the quarantine's prune keeps only the newest five branches of a topic, with no filter, and would have deleted refused session work. Republishing unchanged work is judged again, at one more evaluation when the gate runs. "Exactly one commit" is reworded to what is true: one merge commit holding the work's commits, beside the gate's own records, which change no page or source. A merge the guard refuses now ends as refused work with a result, where it stayed published and was evaluated again at every pass. The build's format level stays 1: a build without this step deletes refused published work, but no deployed build both honours the writer floor and lacks the new kind, so until stage 2's merge no work is published on a vault that an older build's loop follows |
| 2026-12-18 | Step 2.2, choices during the build. Three were the owner's, by questionnaire, each as recommended. A claim takes writes of its own topic only: `write_page` and `store_source` refuse a page or a source of another topic on a claim's handle, because at the gate a claim's work is judged and merged as its own topic's; a commit made by hand inside the claim's copy is not stopped, which is a stated limit with a debt row for a check at the gate. Two behaviours of the landed loop that the gate's reviews found (its candidate scan covers the whole vault, so one topic's runner can judge another topic's source or prompt candidate with its own billed evaluation; and on a vault left on a person's branch it writes its `evaluating` record there and can repeat an evaluation at every pass) are fixed in this step for published work only, and get two debt rows and a small step of their own inside stage 2, before the daemon is reloaded. The run count, quoted at 45 to 55, was taken to 62 to 66 with one run that removes the duplication the parallel lanes left. Four were the coordinator's, each reported and open to the owner's reversal. When a vault's branches cannot be read the overview's row carries `null` for the work in flight and every topic is still read, as it is when the history cannot be read; the interface design had made the topic a hole, which would have taken a landed guarantee away. The overview reads the work in flight once per vault, at a git cost that does not grow with its topics, which a landed test requires. A claim that holds no commit is listed before every claim that holds one. The commits bearing of `begin` carries its ten newest and whether there are more, and no total, which would cost a second read of the whole history |
| 2026-12-19 | After step 2.2 landed, three choices put as a questionnaire, each as recommended. The loop's two landed behaviours (`td-132`, `td-133`) are fixed in a small step of their own before step 2.3's build, by two rules (`dec-170`). A tick does nothing while the vault's checkout is off its default branch or detached, and says why: no observation, no verdict, no evaluation, no commit and no moved checkout, at every entry (the daemon, the watcher, `run_once`, `run_eval`), with the state named as a hold in the unbilled previews. A runner passes over every candidate named for another topic of the vault, for every kind; a candidate whose name carries no topic is judged as before. The owner also said yes to one billed run, made by the coordinator: the rehearsal of step 2.1's goal check on a copy of `knotica-memory` (`tmp/rehearsal-2-1/`), capped at $0.30. Its four unbilled stages and the check all worked on the copy: three goals approved in one commit, two closed and the one built to fail failed, each verdict one commit. It spent $0.278 for five queries against an estimate of $0.24 for six, about $0.056 a query where the estimate assumes $0.04; a cap of 1.25 times the estimate would have stopped a sixth query, so the real checks on `memory-core` are confirmed at a higher multiple |
| 2026-12-19 | Step 2.3's intake, eight choices put as a questionnaire, each as recommended. The step runs at full tier as one step, quoted at 60 to 70 agent runs from its breadth and step 2.2's 63. A vault's charter is a record at the vault's root, `.knotica/charter.json`, approved only by a person through a dry run and an apply and guarded against merges, as a topic's charter is; no agent can write it. The catalog is a generated git vault, registered in the configuration and written only by one act that builds it: one commit a rebuild, none when nothing changed; the existing search reads it by name, it shows in the overview as the catalog, and it never lists itself. The answerability check decides from search alone and asks no model, so it is a read and is never billed; what counts as nothing covering a question is a threshold the falsifier's measurement sets. A question no topic covers, whether a vault is its home or no vault is about it, is answered as such with a gap report ready to file; filing is a separate write on a person's go-ahead, through the existing gap report into an existing topic, and where none fits the answer says a new topic or vault is wanted, which stays a person's act. The falsifier's rule is fixed in a measurement record before any reading; it is read now by a free, offline script on throwaway synthetic vaults of about a hundred pages, and again at step 3.6's sizes. The catalog names a vault's repository by reading its git remote, and says so when there is none. A vault reads connected when it has an approved charter and the catalog as last built lists it at its present state; a vault with no charter is still listed, by name and topics only, and reads on its own; a catalog built before a vault's latest change reads stale |
| 2026-12-19 | Choices at the review of step 2.3's specification (30 requirements, 48 criteria), put as a questionnaire. The first build of the catalog, which creates its folder and registers it in the machine's configuration, is a person's act and is refused to every other caller; a rebuild is open to any caller the policy allows. The architect had recommended one act of class `admin`, open to every kind; the owner took the coordinator's recommendation, since no agent adds or creates a vault in a machine's configuration. A vault with no charter is listed by its name, its repository, its newest commit and its topics, each topic with what it covers from its own charter and the index. The falsifier's rule is approved as written: at least four synthetic vaults of about a hundred pages, at least 20 questions a vault made from page bodies and at least 20 that no vault covers, half to set the thresholds and half to read; fired when routing through the catalog is right no more often than searching each vault directly; not fired when the catalog wins by at least 3 questions and by twice the square root of the questions the two disagree on; the step's verdict is the one at 10,000 pages, so it reads cannot tell until step 3.6. Step 2.1's specification had left to this step the reconciling of a topic's charter with the topic's own `SCHEMA.md`; that promise is withdrawn, with a debt row (`td-137`), and the catalog reads charters and the index only. Five smaller choices stand as specified: the vault charter is drafted through a form of `/knotica:charter`, with no new command; a question to the check is capped at 1,000 characters; a chartered topic is matched on its charter and its index lines, never on what it leaves out or on the owner's own words; the build refuses when the catalog holds changes not committed; and after landing the step's See is read once on five questions the owner writes |
| 2026-12-19 | The loop's fix step landed (`3dda97a`..`3024b49`), resolving `td-132` and `td-133` by the two rules of `dec-170`. One guard, worded once in `core/loop_observe.py`, is asked first at a tick's two entries (`observe_default`, forced or not, and `candidate_gate.poll_once`): off the default branch or detached, a tick asks no evaluation, makes no commit and moves no ref or checkout, and the daemon, the watcher, a single tick and a source submit each say why. One predicate of the scan passes over every candidate named for another topic. A forced review measured the guarantee on nine entries (no evaluation asked; refs, head and status equal) and asked for one revision: `knotica improve loop --once` declined in silence with exit 0, and a source submit off the default branch spun twenty empty cycles and named the wrong cause; both now print or raise the guard's own reason. Verified by the whole verify chain on `3024b49` (16,847 passed, 2 skipped). Two limits of the default branch's resolver predate the step and are recorded as `td-139`; `cli/loop.py` stands at the 800-line ceiling (`td-138`). The daemon's reload stays the owner's act at the stage's merge |
| 2026-12-19 | Step 2.3, the interface and the design, put as questionnaires. On the interface designer's challenge the owner amended the specification: the command line gains a 14th top-level command, `knotica vault`, the `vault` tool's twin, and the step's five acts live under it; the tools stay 21 and the census grows by 11 units (five `read`, two `write`, four `instrument`). At the design's review the owner approved the design to build, approved two sentences for `DESIGN.md` § 7 (the catalog is a generated vault that only its build writes, refused to every other operation where the commit is made, a fifth check inside `core/`; the configuration's `catalog_vault` key names it), and changed two of the architect's recommendations. Switching the machine's default vault to the catalog is refused (the architect had recommended leaving `use` as it is). And a build on a machine with no catalog is not a bare refusal: in the owner's words, it asks the user whether the system should create it for them. The coordinator reads this as an offer: the build answers that there is no catalog, puts the question to the person with what the creation needs, and the creation stays its own act and a person's, made on their yes; the owner may correct the reading. Accepted as recommended: no raise of the format level, the rename of the code's names for the configured list of vaults, the overview row's shape, and one static routing text that names the coverage check first. The check searches only the catalog's `vaults` folder, so the catalog's own log moves no score. Six trials on scratch vaults run before any production code |
| 2026-12-19 | A local model for redirecting questions, asked by the owner during step 2.3's build: would the coverage check be better built on a fast local decision model such as Laya, or on the best local alternative? The coordinator answered no for step 2.3: a decision model's input (512 to 1,024 tokens) cannot hold the catalog, so search would still pick the candidates; its shipped scores are reported over-confident, and the check's verdict rests on a threshold; and it would add a machine-learning dependency and a model load to an install and a server that have neither. Word-matching search is weakest on paraphrase, which nothing has measured, and the standard remedy there is a small embedding model, with a decision model at most as the judge of a short list. Put as a questionnaire, the owner chose to keep step 2.3 as designed, to measure later (O-21), and to have one research pass now name the candidates: its record is `.ai-state/measurements/SPIKE_ROUTING_MODELS.md` (nothing measured; every number the makers' own) |
| 2026-12-20 | Step 2.3, the design after its trials. Before any production code, six trials on scratch vaults read the landed code at each place the design leans on it. Three assumptions held as written (the check's search scoped to the catalog's `vaults` folder gives the same scores beside a 3-line and a 5,002-line log; the configuration keeps a top-level `catalog_vault` key through every writer; the merge guard takes a record at the vault's root) and eleven did not, the gravest that today's code takes a configured catalog for a knowledge vault in the vault list and status, the switcher, the overview, the daemon's list of topics, every per-vault tool and the default-vault paths. The design was fitted: the configured listing says which vaults are knowledge vaults and every walk over them leaves the catalog out, the daemon first; what the check never scores moves out of the scanned folder; the catalog's first commit carries the floor's record and an ignore file; no raw git error reaches a caller. Two choices were the owner's, by questionnaire, each as recommended. A call that names the catalog as its vault is refused at one place, except `search`, `read_page` and `vault` with `status`, so no billed act can run on it. And approving a vault's charter is refused while the vault's checkout is off its default branch, as a topic charter's approval already is, since a charter committed elsewhere can never be merged and the catalog would never read it. The `make verify` job's limit went from 30 to 45 minutes after a green run ended 28 seconds inside it (`td-140`: split the suite across jobs) |
| 2026-12-20 | Step 2.3, the plan. 61 steps in eight lanes, nine forced reviews and four whole-suite checkpoints, with 308 outer-loop scenarios designed from the specification before any code (300 red at the base on a plain assertion that the surface does not exist yet, 8 guards). The quote moved from 60 to 70 agent runs to about 74 to 84 and the owner was told: the plan has 61 steps against step 2.2's 60, and the design stage took 15 runs where 9 were counted, the specification having been amended four times. The planner found a hole the design had left: a configuration edited by hand so that the catalog's key names a knowledge vault would have had the build's rule (remove every file it did not generate) delete that vault's pages; the build now refuses, before any lock or delete, a registered folder whose newest commit holds no catalog record, and the specification carries the criterion. One choice was the owner's, by questionnaire, as recommended: the rule for a vault's repository address is wider than first approved. In an http or https address the whole user part is removed, as before; in any other address with a scheme a password is removed and the user kept, so the address still clones; a query string and a fragment are removed from every address with a scheme; the short form and a local path are listed as git holds them |
| 2026-12-21 | Step 2.3, the build: the falsifier's first reading and three answers of the owner, by questionnaire. The reading, from the committed script on four synthetic vaults of 100 pages (seed 20261219), in the script's words: "100 pages: reading half 60; catalog correct 58; direct correct 58; b 2; c 2; verdict fired; cover threshold 2.8935; direct threshold 15.5052; close threshold 1.4467". The rule fires when the catalog is not ahead, so a tie fires; the record says a reading at 100 pages cannot fire the falsifier on its own. Beside the verdict: both routers 46 of 48 in scope and 12 of 12 out of scope, the first covering topic the question's for 15 of 48, and a question answered in 0.0033 s through the catalog against 0.0315 s directly. One disclosure goes with it: before the script was committed an earlier draft was run once and also read fired (catalog 50, direct 58); the script was then shortened, which changed its random draws; nothing was changed after either reading to move the verdict. The owner's answer: "Record it, keep building": the reading stands as read, the check applies the threshold it set, and step 3.6 gives the step's verdict at 1,000 and 10,000 pages (it bears on O-21). The second answer, "List no repository": a vault's address whose host and port cannot be read is listed with no repository, where the rule had listed a piece of a password for an address git cannot use. The third, "Keep both", confirmed two rulings the coordinator had made where the specification was silent: a configuration entry on the catalog's folder under another name is declined as the catalog is, and `add`, `create` and `init` refuse to make one; and a vault the catalog's build could not read stays listed with its reason and is never a question's nearest vault or a gap report's target |
| 2026-12-22 | Step 2.3 landed on the stage branch (`6d8cb83`..`f36937a`, with its records after). 61 planned steps and five added by the reviews, in sixteen lanes of local clones; the last third of the plan, first drawn as one serial chain, was run in parallel pieces at the owner's prompt. Ten forced reviews measured their guarantees on scratch vaults and five asked for a revision: a merge begun while a charter's approval waited for the lock was aborted and committed over (now refused at the single writer's entry, for a claim and the build too); the daemon walked the catalog through a second entry on its folder; the one-writer guard missed spans and a subfolder; the build could delete in a folder whose record was removed under its lock; creating the catalog accepted a folder another vault named. The outer loop, run against the published surface for the first time at the wiring, exposed what no unit test could: on a machine with no git identity every build after the first commit failed. Rulings of the coordinator where a scenario did not match the built product, each in the archived specification's amendments: the catalog reads changed by hand only when a generated file differs; a catalog's log holds a build's entry as every vault's log does; after an approval a search answers the same pages in the same order with scores within 0.001; `knotica init` is refused for the name it registers when the catalog holds it, and for the catalog's folder. The quote was 74 to 84 agent runs, moved to 82 to 90 and told; about 85 ran. Left to the owner: the falsifier record's header still says nothing has been read, and its reading names the commit of a lane's clone (`90d1d38a`) where the script is `5563771` in this history; the record says changes after a reading are the owner's. The stage's merge, the daemon's reload and the three acts of the step's "See" stay the owner's |
| 2026-12-22 | Stage 2 merges into `main`. After step 2.3 landed the owner said: "continue here the next session with your hand off merging the branch in main if that's the best and making the decisions towards the completion of the stage". The coordinator judged the merge best made at once and made it: a fast-forward of `main` from `4ab2659` to the integration branch's `22e8513` (331 commits), from the main checkout, after a rehearsal of the numbering on a scratch clone. The finalize hook on `main` numbered the stage's 35 decision drafts `dec-150` to `dec-184`: steps 2.1 and 2.4 share `dec-150` to `dec-165`, step 2.2 has `dec-166` to `dec-169`, the loop's fix step `dec-170` and step 2.3 `dec-171` to `dec-184`; the tracker names each step's. The whole verify chain passed on the numbering commit `04740b3` before `main` was pushed (19,144 passed, 2 skipped). CI on the pushed head then failed on one landed test of step 2.2: it compared two dry runs of `end` whole, the entry's time included, and the two fell a second apart. The test now gives both runs one clock (`41f0c93`), a new commit on `main`; `td-142` had put that test's failures down to load. Four decisions were the coordinator's under that word, and the owner may reverse each. The merge comes before step 2.1's acts on `memory-core`, against the order chosen on 2026-12-17: that order let the acts begin while two steps were still to build, the rehearsal of 2026-12-19 has since run the goal check end to end on a copy, and after the merge the acts are made from the merged build. The loop daemon, which ran from the main checkout's environment on code it had loaded on 2026-12-16, was unloaded by the coordinator before `main` moved and loaded again on the merged build after it: every topic of the three vaults reads `off`, so it idles, and in its first cycles it logged nothing and no vault changed; the switch of `decision-making`'s topic stays the owner's act, and step 2.4's fourteen days start from it. The four rulings of step 2.3's build stand (the catalog reads changed by hand only when a generated file differs; its repository keeps a committer of its own on a machine with no git identity; an address read as a host and a port with an at-sign further on is listed with no repository; the vault charter's conversation stops on a checkout problem). The catalog falsifier's record stays as it stands, because it says a change after a reading is never made to that file: the row above carries what its header and its reading's commit should say, and requirement 29's "ten units" in the archived specification likewise stays as approved. Found at the merge, for the owner: only the daemon runs `main`; the `knotica` command on the terminal's path is a separate install of version 0.3.0 and the installed plugin is the release 0.4.0, 865 commits behind `main`, so neither has `knotica vault`, the switch or `/knotica:charter`, and the owner's acts are made with the checkout's build or after a release, which is the owner's. `decision-making` has no band and its arena scorer is the billed one, so once switched on any reading below its baseline starts a billed race: a choice for the owner before the switch. Still the owner's: the switch, a charter on each vault, the catalog's creation, the "See" read of five questions, step 2.1's acts on `memory-core`, and step 1.6's second reading from 2026-12-29 |
| 2026-12-22 | Stage 2's remaining acts are rehearsed, the catalog's reading of the index is fixed, and the catalog is created. After the merge the owner asked for everything the stage's completion needs. Every remaining act ran on copies of the three vaults with the merged build: a charter on each vault, the catalog's creation and build, the switch of a topic and the scorer's change. Each worked, and an agent was refused where a person is required, dry run included. The rehearsal found the coverage check sending 4 of 12 test questions to the right vault and topic. `decision-making`'s index has no topic heading and the 48 entries of `memory-core` stand under `### build-journal`, where an older build's writer left them, while the build read a topic's entries from its own section alone. By questionnaire the owner chose a fix in code over regrouping the two indexes by hand; the free arena scorer before the switch; to type each person's act; and to write the charters' words. The coordinator set `[loop] arena_scorer` from `eval` to `heuristic` through the product, declared as an agent (the change is of class `admin`). The owner approved the fix's specification and its design before any test or code. The fix amends requirement 10 of the catalog's specification and adds three criteria: an index entry is listed for the topic its link names, in that topic's section, in another topic's or above the first section (`topic_sections` in `core/catalog/index_sections.py`; `sections_of` is unchanged). It was built against six outer-loop scenarios designed from the specification alone, four of them failing before it, with 27 unit tests, one decision draft with its dissent, and `td-149` for the index writer, which the fix leaves alone. A verifier's run found the rule held on every probe and failed the change on a test file past the 800-line ceiling; the scenarios moved to a module of their own and five wordings were corrected. The whole chain passed on a fixed clone at `58daf4f`: 19,188 passed, 2 skipped. On fresh copies of the three vaults, with no index edited, the fixed build routed 11 of 12. On the owner's word ("you create the catalog with the fixed build") the coordinator created the catalog `knotica-catalog` at `~/dev/data/knotica-catalog` with the branch's build. The call was undeclared, so its commit (`4a3197b`) records the owner; the hand was the coordinator's. It lists the three vaults, none with a charter yet. On it 9 of 9 on-topic test questions reach the right vault and topic, and none of 3 off-topic ones comes back uncovered: with no charter text on the vaults' pages, function words alone clear the cover threshold (`td-150`, for step 3.6). On the copies, with a draft charter approved on each vault, 2 of the 3 did. Left to the owner: the word for `main`'s fast-forward, which this fix waits for; the words and the approval of a charter on each vault; the switch of `decision-making`'s topic; the "See" read of five questions, after the charters and a rebuild; and step 2.1's acts on `memory-core`. |
| 2026-12-22 | The owner answers nine questions put one at a time, and `main` moves to the catalog's fix. The owner asked for the open decisions "with context and your recommendations one by one". (1) The word for `main`: "Yes, move it now". (2) to (4) The words of the three vault charters. Earlier that day the owner had chosen to write them; asked for the first, the owner said "I meant you to help me with the sentences". The coordinator then proposed sentences for each vault and the owner adopted or changed them: for `agentic-systems`, typed back with "seems about right"; for `knotica-memory`, "Right as proposed"; for `decision-making`, "right as proposed but also including decision-making by AI agents, game theory and formal decision analysis beyond the stored papers, and practical advice for a personal or business decision. I want a holistic view of decision making". Each charter's `owner_words` holds what the owner typed or adopted, and the journal's hand count says the drafting was the coordinator's. `decision-making`'s draft now covers the three areas it had left out (twelve areas, the limit) and leaves nothing out. (5) The switch of `decision-making`'s topic: after `main` is green and the charters are approved, once the coordinator has checked that the switch alone starts no evaluation. Told with it: an evaluation is 21 questions, about $1 by the coordinator's estimate (the product shows no figure), at most one every 8 hours on a content change, and the topic has no band, so any reading under its baseline of 0.959 is a regression. (6) The coordinator pushes all three vaults after each of the owner's acts. (7) The owner writes all five questions of the "See" read. (8) Step 2.1's acts on `memory-core` start after that read, in a session of its own. (9) A release once `main` is green; the dispatch is the owner's. The move: a fast-forward of `main` from `198098e` to `9b82bab` (8 commits) from the main checkout, after a rehearsal on a scratch clone. The finalize hook numbered the fix's decision `dec-185` (`5a47cf0`), and the whole chain passed on that commit before `main` was pushed (19,188 passed, 2 skipped). The daemon ended on the code change with status 75 and its service manager started it again on the new build; every topic still reads `off`. The three final charters were rehearsed on fresh copies of the vaults: each is approved in one commit, and with them 9 of 9 on-topic test questions reach the right vault and topic and 2 of 3 off-topic ones come back uncovered. A question on an area that `decision-making`'s charter now covers and its pages do not hold is not sent there: "What is a Nash equilibrium and when does a game have one?" is answered covered by `agentic-systems`' topic at 3.4, with `decision-making`'s vault entry at 3.6, and "How should I choose between two job offers?" by `memory-core` at 5.7, both on common words (`td-150`, which now carries them). Checked on the real vault before the switch is typed: the loop's cursor is one commit behind the head, a commit of bookkeeping alone, and no candidate branch waits, so the switch starts no evaluation; a charter's commit changes no content either. |
| 2026-12-23 | Release 0.5.0 is cut, one step at a time. The owner said: "ok. let's go step by step and let's do the release". Each step was put as one question and the owner gave each to the coordinator: "Claude dispatches it", "Claude makes the bump", "Claude runs it", "Claude updates it". Before the dispatch the bump was rehearsed on a scratch clone of `main`: 0.4.0 to 0.5.0, one commit moving four files (`pyproject.toml`, `uv.lock`, `.claude-plugin/plugin.json` and 486 new lines of `CHANGELOG.md`). The release workflow pushes with its own token, so the release commit gets no CI run (0.4.0's has none); the whole chain was therefore run on the rehearsed tree and passed (19,188 passed, 2 skipped), and the released commit `6788afeb` has the same tree, byte for byte. `main` and the integration branch are at it, tagged `v0.5.0`. The marketplace lists 0.5.0 (`bit-agora` `8a79254`), the plugin's install record says 0.5.0 at the release commit, and the terminal's `knotica` went from 0.3.0 to 0.5.0, so no install older than step 2.4 is left. Found by the rehearsal: `make install` and the documented install lines resolve the `evals` extra afresh, and on this day pick dspy 3.5.1 where the lock pins 3.2.1, so the instrument's fingerprint is not the recorded one. The terminal tool was installed with the lock's versions as constraints and gives the recorded fingerprint; the finding is filed as `td-151`, not fixed. Also seen: a server that a client started keeps the code it started with (`dec-165` leaves the MCP server out of scope), so four Claude Code sessions opened before stage 2 and Claude Desktop hold older builds until the owner restarts them. |
| 2026-12-23 | The owner approves the three vault charters, and the catalog is rebuilt on them. The owner typed each dry run and each approval in their own shell through `acts.sh`, which runs the build undeclared. Each approval is one commit whose trailers record a person, the owner, on the command line: `agentic-systems` `123a633`, `decision-making` `08976b5`, `knotica-memory` `ca020b6`. One approval line reached the coordinator as a chat message instead of running. The coordinator did not run it, because the call would have recorded the owner for an agent's hand, and the owner typed it again. Three changes came out of the dry runs, each the owner's choice. (1) `agentic-systems`: the owner's words held ".:" between their two sentences, left by the dialog of 2026-12-22 joining the two parts of the coordinator's draft and quoted so by the owner. The owner chose to drop the colon. (2) `decision-making`: the stored words were the owner's reply to that dialog ("right as proposed but also including …") and did not stand alone. The coordinator proposed sentences that spell the proposal out, and the owner answered: "Or you can generalized your proposed line, making it more holistic itself regarding the study of decision making with the classic topics and the evolution of the field and application of all different techniques". The coordinator redrafted them and the owner chose "Right as proposed": "The study of decision making, seen whole: its classic topics, the evolution of the field and the application of all its different techniques. That takes in rational choice and expected utility, Simon's bounded rationality, Kahneman and Tversky's prospect theory and Gigerenzer's fast-and-frugal heuristics; game theory and formal decision analysis; decision-making by AI agents; and practical advice for a personal or business decision, beyond the papers stored so far. I want a holistic view of decision making." The summary, the twelve areas and the empty list of what the vault leaves out did not change. (3) `knotica-memory`: the owner changed the summary's opening from "The memory of one project: building knotica's self-improving memory core." to "The memory of the building process of knotica's self-improving memory core." and chose the same opening for the owner's words. That opening is the owner's own typing; every other sentence of the three charters' words was drafted by the coordinator and adopted by the owner. The drafts of (2) and (3) passed the charter's validator before the owner's dry run. On `agentic-systems` and `decision-making` the approval was this build's first write and also added `.knotica/format.json` with `writer_floor` 1, as rehearsed. No topic is switched on in any of the three vaults, and the loop made no commit after `decision-making`'s. The coordinator pushed each vault after its approval, each level with its remote, and rebuilt the catalog as an agent (`f159cf3`: three vaults listed, each with its charter). On the rebuilt catalog the test questions of 2026-12-22 read as they did on the copies: 9 of 9 on-topic ones reach the right vault and topic, and 2 of 3 off-topic ones come back uncovered, where none did before the charters. The third, on transformer attention, is still covered by `decision-making` on shared words. Two questions on the areas the owner added to `decision-making` still go to another vault's topic: a Nash equilibrium to `agentic-systems` and a choice between two job offers to `memory-core` (`td-150`). Left of stage 2, in the owner's order: the switch of `decision-making`'s topic after the coordinator's check, the "See" read on five questions of the owner's, and step 2.1's acts on `memory-core`. |
| 2026-12-23 | The owner switches `decision-making`'s topic on, and step 2.4's 14 days start. Before the owner's line the coordinator repeated the read-only check of 2026-12-22 on the real vault. The loop's cursor stood at `484e6b2`; between it and the head only `.knotica/charter.json`, `.knotica/format.json`, the topic's `loop-state.json` and `log.md` had changed, none of which the loop counts as content; and no `loop/c/` branch existed, local or remote. The owner typed `acts.sh switch on` at 20:04:26 UTC: one commit (`adcb61a`) whose trailers record a person, the owner, on the command line, writing the topic's `.knotica/autonomy.json` with `state` `on` and one line of the log. The coordinator pushed the vault. The daemon beats every 30 seconds; five minutes after the switch its attempt marker, the topic's loop state and the vault's head were unchanged, so the switch alone started no evaluation. From here a content change on that topic starts one, at most every 8 hours: 21 questions, about $1 by the coordinator's estimate, no band, the free arena scorer. Step 2.4's reading falls on or after 2027-01-06. The session's record is in the journal: the source `session-2026-12-23-vault-charters-and-the-switch`, three pages extended and the entry made through `end` at 20:09:35 UTC (vault head `399621f`, pushed). `begin` was called after the switch and not at the session's first event, for the second time. The catalog was rebuilt after the switch and the journal's commits (`67a35df`): it reads current and the three vaults read connected. Left of stage 2: the "See" read on five questions of the owner's, then step 2.1's acts on `memory-core`. Still the owner's from the release: to quit and reopen Claude Desktop and to exit the Claude Code sessions whose servers predate stage 2. Servers started on 12-02, 12-05, 12-07 and 12-16 were alive at the switch. |
| 2026-12-23 | The "See" read of step 2.3 is made, on seven questions the coordinator proposed, and the owner brings the coverage check's fix forward. On 2026-12-22 the owner had chosen to write the read's five questions. On the day the owner asked instead: "let's ultrathink and continue with what you think would be the 5 questions that you expect the vault to cover and 2 that none should. be bold and interesting when proposing the questions". The coordinator said what that costs, since the questions then come from a writer who has read the catalog and seen its check score, and kept what it could: the questions were written from the three charters and not from the pages, none repeats a test question, each expected home was fixed before any run, and the owner adopted the seven ("Run these seven") before the check was asked. So the read has seven questions, five expected covered and two expected to come back as gaps, where the plan said three and two. Each was asked once on the catalog at `67a35df`, declared as an agent. Expected covered: (1) "When an agent tidies its notes overnight and calls it dreaming, is that real memory consolidation or summarizing with a nicer name?": `agentic-systems`, as expected. (2) "If an agent rewrites its own code every night and is graded on a benchmark, what stops it from gaming the grader instead of getting better at the work?": `agentic-systems`, as expected, with `memory-core` next. (3) "What would have to happen for us to conclude that knotica's self-improving loop is not worth its cost, and stop building it?": `knotica-memory`, the expected vault, at `build-journal` and not at the expected `memory-core`. (4) "Why does losing fifty euros hurt more than finding fifty feels good, and is that a flaw in my thinking or a sensible rule of thumb?": `decision-making`, as expected, at 6.2 against `memory-core`'s 5.9. (5) "Should an AI agent on a token budget take the first plan that is good enough or keep looking for a better one, and how does it know when to stop?": expected `decision-making`, whose charter covers bounded rationality and, since that day, decision-making by AI agents; answered `memory-core` (13.2), then `agentic-systems` (11.6), with `decision-making` third (5.4). Expected gaps: (6) "What does the hippocampus replay during sleep, and how does that turn a day's experiences into long-term memory?" and (7) "What did the Supreme Court decide in Marbury v. Madison, and why does that decision still matter?": both answered `covered` by `memory-core` (5.0 and 7.3 against a cover threshold of 2.89), neither as a gap. The reading: an agent names the right vault before opening any on four of five questions a vault covers, and the right topic on three; a question nothing covers came back as a guess both times. All three wrong answers went to `memory-core`, the largest of the catalog's seven scored pages. Counting each question's words on each page gave the cause: `memory-core`'s page holds no content word of question 7 and matched on "what", "why", "still", "does", "in", "that", "and" and "the" alone. This is `td-150` on real sentences. Setting such words aside would not settle it by itself: question 7 would then meet `decision-making` on "decision" and question 6 `agentic-systems` on "memory", so a rule on content words is needed too. Asked when to fix the check, the owner chose "Next, before step 2.1's acts" over "After step 2.1's acts, before stage 3" and "Leave it to step 3.6". A fix step comes next, in a session of its own, with its specification and design shown to the owner before any test or code; the read is then repeated on the same seven questions, which are kept with their answers beside the acts' script. Step 2.1's acts on `memory-core` follow it. |
| 2026-12-24 | The coverage check covers by the share of a question's content words and names a vault to search first, and `td-150` is closed. The owner said: "ok. let's continue with the coverage check fix". A research run on the 29 questions seen so far (the 14 test questions, the seven of the "See" read and eight short ones) found that no cut on matched words tells a question worded differently from its coverage text (its right entry held 8% to 39% of the question's content words by weight) from a near miss (a wrong entry held 12% to 53%), and that the order holds where the level does not: the expected vault came first for all 19 questions a page holds. The coordinator therefore proposed a rule in two parts, and the owner decided each by questionnaire before any test or code. What the check tells its reader when it names a home or a nearest vault and does not say covered: "Search that vault first". The rule, the cut at 0.6, its record and the two bars of a sealed reading: "Approved as proposed". The rule: the question is cut to its content words by the headless query's own builder; an entry covers when its coverage text holds at least 0.6 of their weight, a word's weight being the search's own measure of how few pages of the listing hold it, or by the floor of ten words it alone holds; an entry that does not cover is close at half the falsifier's threshold, as before; and a verdict that names a home or a nearest vault says to search it first, to answer only from what its pages hold, and to offer the ready gap report if they do not answer. The answer states `thresholds.cover_share` and each entry's `share`; `thresholds.cover` and the acts `offer_gap` and `offer_new_topic` are no longer given, a breaking change of release 0.5.0's answer that the commit `b6c5f0b7` notes. The falsifier's script keeps its own score rule, and its record still reproduces byte for byte. The fix amends requirements 18, 19 and 25 of the catalog's specification, changes four criteria and adds three, and revises `dec-175` in part by a draft numbered at the next merge to `main`. Its order: the cut's record `.ai-state/measurements/CATALOG_COVER_SHARE.md`, the amended specification and the decision (`27e6afeb`), the outer loop designed from the specification alone, 36 of its nodes failing first (`a7a8f29b`), the code (`32f0a991`), the documents (`ddbcc375`). A verifier's run computed 3,000 answers independently, all equal to the product's, and failed the change on two points outside the rule: a printed line that could pass 80 columns, and a list missing from the task's own record. Both are closed (`b6c5f0b7`), with the two unit tests its mutations asked for (`255c064a`) and seven sentences of the reference corrected, four of them older than the fix (`99ac87ca`). The whole chain passed on `ddbcc375` (19,234 passed, 2 skipped) and on `2f56a0c6` with this landing's state records in its tree (19,238 passed, 2 skipped). The sealed reading (`2f56a0c6`): 24 questions the coordinator wrote from the three charters and sealed before any experiment, read once with the built check on the owner's catalog at `73adef59`. Both bars stated before it are met: none of the 8 questions nothing covers is answered covered, where at most 1 was allowed, and the expected vault is named for 12 of the 12 questions a page holds, where at least 10 were asked, 4 of them as covered and 8 as the vault to search first. Its cost shows in the same reading: 6 of the 8 questions nothing covers name a vault to search first, on ordinary words such as "memory", "build" and "make", so their reader makes one search that finds nothing before offering the gap; of 4 questions in an area a charter covers and no page holds, 2 name another vault; and one of the 4 covered answers names the expected vault's other topic. The "See" read was repeated on its seven questions, which were seen before the cut and are no evidence for it: the first reading answered all seven covered, three of them wrongly; now none is answered covered, four of the five a vault covers name that vault to search first, the fifth names `knotica-memory`, and both questions nothing covers name `knotica-memory` to search first. What the fix does not do: it matches words and not meaning, which O-21 measures at step 3.6; it names the topic rightly less often than the vault; and it never says whether the search it asks for finds an answer. Filed beside it: an unread vault's entry is not listed with its reason, as `dec-184` says it is (`td-152`, older than the fix). Seven agent runs against a quote of eight to ten, two runs of the whole chain as quoted, and no billed run. Step 2.1's acts on `memory-core` come next, in a session of its own. |
| 2026-12-24 | The owner's open items are closed on one word of the owner's: `td-152` is fixed, `main` moves, and release 0.6.0 is cut. After the fix step's report the owner said: "ok. do all the best  actions required to fullfill all the actions that are open for me. do the releases etc." The report had listed four items: the breaking-change note on the fix, `td-152`, the move of `main`, and the restarts left from release 0.5.0. The coordinator read the request as a go-ahead for all four and for every step of a release, said so, and did not stop at each. (1) `td-152`: of its two ways the coordinator took the one that keeps `dec-184` as written. Each entry of the check's answer holds `unread_reason`, `null` for a vault the build read and otherwise the build's reason for that vault, and the command prints `(not read: <reason>)` after the entry's name, within 80 columns: a field added, nothing removed (`0ec37f29`, two outer-loop scenarios and four unit tests, each failing first). (2) The breaking-change note stays, so the release is a minor bump. (3) `main`: the move and the bump were rehearsed on scratch clones first, and the rehearsal found a defect before it reached `main`. The fix's decision is the first in this repository to narrow another, and the index's generator marks the narrowed record "accepted (narrowed by dec-186)"; the repository's health check read a row's status as one bare word, found `dec-175` absent from the index, and failed the chain. The check now sets the note aside (`f4a5233b`, two tests). `main` then moved by fast-forward from the main checkout: the hook numbered the draft `dec-186`, `dec-175` names it back, the archived specification names it by its number, and `td-150` and `td-152` moved to the resolved ledger (`42a165cd`). CI passed on it (run 51618344467). Two things went wrong on the way and neither reached a commit. The hook, run again after the reciprocal edge was added by hand, does not regenerate the index; and the generator called by hand through the hook's shim was this repository's own older copy, which rewrote 17 rows and wrote no note. The file was restored from the staged copy and regenerated with the plugin's generator, tried on a scratch clone first (`td-153`). (4) Release 0.6.0: dispatched at 16:30:10 UTC (run 51625164417, green). The release commit `d2693c6c`, made by the workflow, moves four files (`pyproject.toml`, `uv.lock`, `.claude-plugin/plugin.json` and 16 new lines of `CHANGELOG.md`), is tagged `v0.6.0`, and has the tree rehearsed on a clone of `main` after its move, byte for byte. `main` and the integration branch are at it. The whole chain was run on that tree before the dispatch (19,245 passed, 2 skipped, with the dashboard's lint, tests and build and CI's lean job under Python 3.12 and 3.13), since a release commit gets no CI run. The marketplace lists 0.6.0 (`bit-agora` `1124381`, read back from GitHub), the plugin's install record says 0.6.0 at the release commit, and the terminal's `knotica` is 0.6.0, installed with the lock's versions as constraints: dspy 3.2.1 and the recorded instrument fingerprint. (5) The restarts: Claude Desktop was not running and needed none. Three Claude Code sessions opened on 12-02, 12-05 and 12-07 held four knotica servers from before stage 2, one of them started on 12-16 from the worktree's build; the coordinator stopped the four server processes and left the sessions open, where `/mcp` reconnects knotica on the current build. Two servers started on 12-23 hold release 0.5.0 and were left running: they honour a vault's writer floor and give the check's old answer until reconnected. The loop daemon ended on the code change and was started again by launchd; it made no attempt on `decision-making`. No agent run and no billed run. Step 2.1's acts on `memory-core` come next, in a session of its own. |
| 2026-12-24 | The index's generator is made one (`td-153`), and step 2.1's acts on `memory-core` are prepared: the owner adopts the topic's charter and eight goals, and amends the goals falsifier before any look. The owner said: "ok. knotica's mcp is reconnected in this session. make sure we have installed the last version. and fix td-153 if des make sense then commit and push. then continue". (1) Installs: the session's reconnected server runs the main checkout at `v0.6.0` and gives the check's new answer; the plugin, the terminal tool, the marketplace and GitHub's latest release all read 0.6.0. (2) `td-153`: the fix the coordinator had recommended, deleting the repository's copy of the generator, was wrong, because the index's own header, which the plugin's generator writes, names that script. The script now finds the installed plugin's generator and runs it on the repository, and refuses with nothing written when none is installed (`6ede220c`, seven tests failing first). The failing run was itself the evidence: the old copy, run as a program, rewrote 18 rows of the committed index, and a check through the hook's shim did the same in the main checkout; both files were restored. The main checkout keeps the old copy until `main` next moves. (3) "Continue" was taken as the next item, step 2.1's acts, in this session and not one of its own; by the record's own rule the session that drafts the siblings does no goal work afterwards. The coordinator drafted the charter and eight goals, each with a sealed sibling, from the topic's 164 stored records, repeating no golden question and leaving the canary's folder unread. On a copy of the vault the draft validated with no problem; the approval is one `goals-approve` commit recorded as a person's, after which the pass rate reads 0 of 8; checking all eight previews as 16 queries and $0.64; and all eight rest on sources stored before the canary was drawn (`9dc7c25`). The goals, in the order the roadmap needs them: the floors of step 3.1, the first worker of step 3.4, where Auto Ontology calls a model and what it does with a bad answer, how it measures that its ontology helps, what its verification cost, whether an app on Wasmer Edge can work a vault's git itself, whether scheduled work can run as its cron jobs, and whether the Wasmer SDK can deploy the remote knotica. Four answers by questionnaire, one at a time. The owner's words for the charter, drafted by the coordinator: "Adopt as drafted". The list: "Adopt these eight". The falsifier's counting: "Count only goals that failed first". Its end date: "2027-03-31". The third answer rests on a probe: with the answer path's own retrieval and no model, seven of the eight goals already reach a source they must cite, and so does each of their siblings; one goal reaches none. Five closures would therefore have come at the first check, before any work, and the rule as drafted would have read "not fired" about goals nobody had worked on. The record is amended before any billed look (`.ai-state/measurements/GOALS_FALSIFIER.md`): a goal that passes its first check was never open and is reported, not counted. Its cost is stated there: one goal is expected to start open, so the reading waits for goals added later and for work that closes five of them, and reads cannot tell on 2027-03-31 with fewer. A limit the probe showed and the record now lists: a check's bar is one citation of one listed source, which retrieval alone can supply, so a passing sibling shows reach and not integration. The owner then typed the dry run and the approval in their own shell (`acts.sh goals`, then `acts.sh goals --apply`), reading the charter, the goals and the siblings in the first: one commit on `knotica-memory` at 19:27:35 UTC (`c5e2e55`), whose trailers record a person, the owner, over MCP, writing the topic's charter and its eight goals; the pass rate reads 0 of 8. The coordinator pushed the vault and wrote the eight goals into the record's table before any check, each with its sources' first commits; a column for the first check's verdict was added, since only a goal whose first check failed can be counted. Left: the billed checks, which are the owner's, then the falsifier's reading on its terms. |
| 2026-12-24 | The eight goals of `memory-core` get their first checks, run by the coordinator on the owner's word: seven pass and one is open. The owner said: "ok. go ahead with the billed checks you need to do". Billed runs had been the owner's to type until then; the coordinator took the sentence as the word for the eight first checks and not for the falsifier's paired look, ran them declared as an agent (the check's class is `operate`, which an agent is granted), and counted them as a measurement and not as goal work, which the session that drafted the siblings may not do. A preview on the real vault came first: 16 queries, $0.64 estimated, `--confirm-usd 0.8` suggested. The run, from 19:44:53 to 19:47:30 UTC with the released tool and the wiki read at `380f9cd`, made eight `goal-verdict` commits recorded as the gate's (`eb7ed43` to `8307364`). Seven goals passed and closed at once; the third, on where Auto Ontology calls a model, failed, its answer citing the study's summary and not the section it must cite. That is the verdict the free probe had predicted for each of the eight. Six siblings were answered at their goal's close and all six passed. By the amended falsifier the seven were never open and are reported, not counted; one goal is open; no closure is counted yet and no look was taken (`.ai-state/measurements/GOALS_FALSIFIER.md`). The pass rate reads 7 of 8. What the run showed about the check itself: it spent $0.85 on 15 queries, about $0.057 each, against $0.80 confirmed and an estimate of $0.04 a query, so the amount the preview suggested ran out before the last goal's sibling, which was not asked and now reads `not_answered` for good; with every goal checked the command still ended with status 1 and named an empty list of goals not checked (`td-154`). It billed the metered API key, the subscription's token not being set in that shell. The six revealed siblings are offered to the golden review; adding any to the golden set is a person's freeze. Left: work on the one open goal, by a session other than this one; the falsifier's reading on its terms. |
| 2026-12-25 | The goal check's amount rule is fixed (`td-154`), and the one open goal of `memory-core` is worked on by a separate worker and closes with its sibling: the first counted closure. The owner said: "fix td-154 and move main, work on g003 without contaminating teh trial. update main when you think it's best time". **The fix** (`74890c6e`, decision `dec-187`): a bulk run starts a goal's check only while what is left of the confirmed amount covers its estimate, and finishes a check it started, so a first close always asks its sibling; the estimate assumes 25,000 input tokens a query, $0.06 at the default model, a little above the $0.057 measured; a pass line says when a sibling's own request failed; a sibling left unasked is still not asked at a later check. On the figures of 2026-12-24 the run would have stopped before the eighth goal at $0.79 of $0.80 and named it. Whole chain on a clone at the fix: 19,258 passed, 2 skipped. **The goal work.** The session that drafted the siblings did none. It started a fresh worker whose whole task was a brief with no advice on content (stored with the session's record in the journal): read the goal only through knotica's units; read only the topic's pages and sources, the vault's schema and ingest protocol and the product's documentation; call nothing billed; write only pages. The drafts file holding the siblings was made unreadable for the run. The worker (`agent` / `goal-worker`) found that no page cited the source the goal must cite, wrote one page from it (`69b5875`), linked it from the overview (`6b4024a`) and ended its session with an entry (`a16e127`). The coordinator did not review the content. Its audit of the worker's transcript, by script and printing no text a tool returned: every file read was on the brief's list, no git command ran in the vault, no billed tool was called, and the sealed sibling's text appears nowhere in the transcript, the worker's folder or the two pages. **The check**, on the owner's answer to one question ("Run it now"), run by the coordinator declared as an agent with the fixed build, the wiki read at `a16e127`: 2 queries, $0.126 against $0.12 estimated and $0.15 confirmed, billed to the metered API key. The goal passed, citing the section it must cite, and closed (`b26cbf7`); its sibling was answered at that close and passed, its answer drawing on the new page and citing the same section. The pass rate reads 8 of 8. **The falsifier** (`.ai-state/measurements/GOALS_FALSIFIER.md`): this goal failed a check before it closed, so its closure is counted: `n` is 1 and `f` is 0. Five are needed; no look was taken. What limits the closure as evidence is recorded there: the worker was started by the drafting session and is kept apart by its brief and the audit, not by construction; its harness put the project's instructions and a memory index into its context, which hold no sealed text; it tested its page against the goal's question with the free search. `main` moves with the fix and these records. Left: goals that start open, from later approvals; the golden review of the seven revealed siblings, a person's; the falsifier's reading on its terms. |
| 2026-12-25 | Release 0.6.1 carries the two fixes made since 0.6.0, on the owner's word: "do the release with the two fixes". It is a patch: the goal check's amount rule (`td-154`, `dec-187`) and the index generator that runs the hook's (`td-153`). CI on `main` at `0f0f4c3a` was green first (run 51692938411). The bump was rehearsed on a clone of `main` and the whole chain run on that exact tree, a release commit getting no CI of its own: 19,258 passed, 2 skipped, and every other step passing. The workflow's run 51698359626 made the commit `40a3e7be` and the tag `v0.6.1`; the released tree equals the rehearsed one byte for byte. The marketplace names 0.6.1 (`bit-agora` `475b315`, read back from GitHub); the plugin's install record reads 0.6.1 at the release commit; the terminal's tool is 0.6.1 with the lock's pins and the recorded instrument fingerprint, and its preview quotes $0.06 a query. The plugin reads disabled in the owner's own settings, which the coordinator did not change. Both checkouts are at the release commit; the loop daemon already ran this code. |
| 2026-12-25 | Every server names the build it holds, and release 0.7.0 carries it. The owner said: "if we don't show the current version of knotica in the frontend of the servers, we must show it", and to the question of how far to take it answered "Release it". **What was missing**: the dashboard showed no version, and the MCP handshake reported the SDK's version (`1.28.1`) as knotica's. **The change** (`b649a441`, `533f7287`, decision `dec-188`): a server takes its installed version and the time once, when its process loads the package, and never reads them again; the handshake names the version, `vault action=status` answers both in a `server` block, and every tool result carries both in its protocol metadata under `knotica/server`, beside the payload; the dashboard shows the version beside the brand on both levels from that metadata, with no call of its own. The tests were written first (5 of 7 failing), and each of the two wiring lines was removed to see its tests fail. Looked at in a browser against the branch build. **The move and the release**: both were rehearsed on a clone and the whole chain run on the release's exact tree: 19,267 passed, 2 skipped, every other step passing. `main` moved to `95dcfaa7` with the rehearsal's tree; CI green (run 51778477419). The workflow's run 51783215825 made the commit `29c325b5` and the tag `v0.7.0`; the released tree equals the rehearsed one byte for byte. The marketplace names 0.7.0 (`bit-agora` `f0d73b9`, read back from GitHub). **The installs**: the plugin `knotica@bit-agora` was enabled at user scope on the owner's word. It had been off since 2026-12-18 at the latest, so no `/knotica:` command worked anywhere and no project but this repository had knotica. It reads 0.7.0, and the terminal's tool is 0.7.0 with the lock's pins and the recorded instrument fingerprint. The plugin's server, the repository's and the terminal tool's each name 0.7.0 in all three places, asked through the command a client starts them by. The two servers on old code were stopped; their sessions reconnect through `/mcp`. **Found**: a session opened in this repository now has two knotica servers, the plugin's and the repository's own; and Cursor starts the enabled plugin's server too, holding 0.6.1 until it starts it again. Nothing was billed. |
| 2026-12-25 | Step 2.2's falsifier is read: fired. The rule reads it when the tenth journal entry carrying the line "Needed beyond the bearings:" lands. That entry landed on 2026-12-24 at 13:02 UTC (`knotica-memory@d02786f`); the reading was taken a day late, because the coordinator had carried it as a date, the window's end, and had not counted the entries. **The counts**: 10 entries counted, 10 needing more, all 10 the coordinator's and none the owner's, no entry without the line; five or more fires it. The journal held 16 entries that day; the six after the tenth are not counted and each names at least one item. **Beside the verdict**, the items grouped by what they name, with the counted sessions naming each: the repository's code, scripts and workflows (8); the vault's own content (5); the repository's records, which are specifications, measurement records, debt rows and the test topology (4); the plan of record (3); handoff notes and the working tools' notes, kept in an ignored folder of one working copy (3); what the system does, learned only by trying it (3); which build each install and server holds (2). Every group but the last is a candidate bearing by the rule. **What the reading can and cannot say**: no counted session worked on a goal or a gap of the topic, which has none, and has no hot layer either, so its bearings held little; the reading says these sessions routinely needed what the bearings do not carry, and says nothing of a session that works on a topic's own goal. The counted entries, the grouping and the limits are in `.ai-state/measurements/SESSION_FALSIFIER.md`. The plan's revision is the owner's and gets its own row |
| 2026-12-25 | The plan is revised after step 2.2's falsifier fired, without code, and a second reading is opened. To "How should the plan be revised?" the owner answered "Use what exists, read again"; to "Which wording do you adopt?", "Reachable". **What changes**: `build-journal`'s hot layer, empty until now, is an index of pointers of 1,000 bytes (the current step by its heading, the readings due and their records, the owner's open acts, the debt that bites first), rewritten whole when the state changes and saying that the repository holds where the two disagree (`knotica-memory@7a09957`); every journal entry ends with fixed handoff lines (`Next:`, `Open for the owner:`, `Read first:`, `Not verified:`) before the falsifier's line; and the working rules and the release procedure, kept until now in an ignored folder of one working copy, are the page `how-we-work` of the topic, with the four notes behind it stored as sources (`knotica-memory@ec3f5f6`). `begin` and `end` are unchanged: changes to them wait for step 3.4, whose worker can read only the vault, so a pointer into the code repository is of no use to it. **The second reading** has a record of its own, `.ai-state/measurements/SESSION_FALSIFIER_2.md`, with the first record's bounds (the first ten entries carrying the line, fired at five or more needing more, not fired at two or fewer, 60 days, every principal) and two sentences the owner adopted: what the work item changes or examines is the work's own and is not listed; and the bearings held a thing when `begin`'s answer contained it, or named it precisely enough that one read, without searching, gave it. It counts from the entry after the session that wrote the hot layer, and its window ends on 2027-02-23. The size of `begin`'s answer in bytes is reported beside the verdict, so the count cannot be won by loading more, and every session that ends counts the entries, so the reading is taken when the tenth lands. The first record is closed and its ten entries are not re-scored. **From the research behind the two questions**: measured results that a handoff note cuts a successor's rediscovery and that a stale instruction file is followed over the code; no study found says what a session's first read should hold, and the first rule could be satisfied by loading more, which practice counts as a cost |
| 2026-12-26 | Step 3.1's intake, six choices put one at a time, each as the coordinator recommended; this is a change of plan (§ 2). The owner started it with: "let's follow your recommendations, so ultrathink and use the best context engineering and agentic software engineering techniques to improve knotica's self-improving knowledge bases with the latest and greatest techniques and codebases". Two research runs came first: a survey of the code and a study of prior art. **What the survey found against the block's wording**: the third candidate kind exists since step 2.2 as `work`; every candidate is evaluated, billed, before any judgement, and no floor exists; the gates keep their verdicts in three unrelated ways, and a work item's refusal reason is not kept per item; there is no claim unit, no quote syntax and no profile cap to check. **The six answers**: (1) floors run on `work` and `source` candidates, the two kinds that carry content, before the evaluation; (2) floors always run and always record, and whether a failed floor refuses is a switch per topic, off at landing and turned on by a person, since a check that blocks is held to no wrong refusals where one in ten is the bar for a check that advises; (3) the falsifier is read from audited verdicts, on real candidates and on a replay of each vault's history kept apart, not fired at 29 audited with none wrong and fired at 4 wrong in the first 10, 5 in 20 or 7 in 30, with a suite of planted faults the floors must catch in full, so that a gate that refuses nothing cannot pass (`.ai-state/measurements/FLOORS_FALSIFIER.md`); (4) "grounding of new claims" becomes traceability: every new or changed claim carries a citation that resolves to a stored source, and whether the source supports the claim is left to step 3.5, because a check without a model cannot show it (one measured study: 98% of claims quoted word for word, 37% fully supported); (5) size is measured and not capped: each verdict records pages over sources and each changed page's growth or shrinkage, a sharp shrinkage is marked for a person's look, and the cap waits for the profile of step 5.2, since the measured harm of a model rewriting its notes is shrinkage, which an upper cap pushes toward; (6) full tier, one specification, built in two parts that each land green (the floors, the record, the replay and the planted faults; then the gate, the switch, the refusal paths and the surfaces), quoted at 45 to 60 agent runs from about fourteen behaviours and 60 to 80 files against the 51 to 85 runs of steps 2.1 to 2.4, with four whole-suite checkpoints and file-disjoint lanes run through workflows. Left to the specification, for the owner's review before acceptance tests are designed: what counts as a claim and as a quotation, how a quotation is matched, what "lost" means for a source, and what each surface shows |
| 2026-12-26 | Step 3.1, the specification's review, four questions put one at a time. The specification holds 19 requirements, 11 for the first part and 8 for the second, and 21 choices made on the way. (1) What a claim must carry: "A stored source, always", as specified. A claim is a bullet under "Key claims" and cites a stored source itself; a link to a wiki page does not count, though one topic's overlay allows it. All 2,182 claims of the four topics cite a stored source today. (2) What clears a lost source: "A trial a person applied", against the specification, which cleared it with any applied trial. Recording an applied trial is a `write` act, so an agent may do it; only a trial whose commit names a person clears a loss, and step 4.1 may relax that with measurements in hand. (3) A candidate that carries another topic's files (`td-134`): "Look, as specified", against the coordinator's recommendation to fail it. The verdict names the files as not judged and asks a person to look, four floors stay four, and the debt stays open until step 3.7. (4) The rest, approved as one list: a claim is new when no claim anywhere in the topic has the same words and sources; a quotation is five or more words in double quotation marks in a passage that cites a source, matched as written, then with layout, typography and capitals folded, then without line-break hyphens, then as the pieces of an ellipsis in order, and no similarity score decides; a source is lost when no page of the topic cites it any more, and a stored source that is changed or deleted always fails; a candidate is compared with the point it forked from; lint not worse means no finding the base did not have, by check, page and message; four outcomes, of which only failed can refuse; a page that loses a fifth of its text asks for a look, the fifth being provisional until the replay; the replay is a command-line read that writes nothing; floors run with no frozen baseline; one verdict record for each judged candidate, kept for good; `begin` names the failed floors, and status, the overview and the dashboard show the switch and the counts. **Measured for the choices, on the pages as they stood**: of 190 quotations, 179 are in the cited source, 10 are lesson titles that read look, and 1 was a real misquotation, a heading cited with a word left out on a page the coordinator had written the day before, since corrected (`knotica-memory@fcd89a3`). The survey's 38 claims without a citation were bullets that run over several lines. **Stated limits**: a false quotation of fewer than five words passes; a claim written as prose outside "Key claims" is not seen; step 5.3's shrinking of sources in place fails the preservation floor and needs its own exit; and knotica cannot check the condition the falsifier sets on the switch, so the switch's preview states it |
| 2026-12-26 | Step 3.1, the design's review, five questions put one at a time, each as the coordinator recommended. Two agents wrote the design apart: the architect, for everything behind the surface, and an interface designer, for the names and what each surface shows; they agree where they meet. (1) A trial whose commit names no principal: "It asks for a look", the coordinator's own reading at the specification's review, now confirmed; the design tells a person's commit, another principal's and an unnamed one apart. (2) An older knotica on the same vault, which ignores a floors' switch and whose merge guard protects neither new record: "Keep the level; the preview warns". The format level stays 1, as for every new record so far, nothing is locked out at landing, and the switch's preview states that every install writing the vault must be on a release that knows the floors; the rule is held by the owner and not by the code. (3) The word for the outcome that asks a person to look and never refuses: "doubtful", since a look already names a billed reading of the canary. (4) The replay's command: "knotica improve floors replay", against the interface designer's `knotica improve replay`, because steps 3.3 and 5.2 bring two more replays; part one therefore adds two `read` units, the replay and its command group, and the specification's clause was amended. (5) The rest, approved as one list: a floor is a pure function over two git trees, read with no checkout, no clone and no lock, and lint runs unchanged through a read-only store over a tree (the same findings as on the folder for all four topics; a tree of 1,000 pages and 1,000 sources loads and lints in about 0.3 seconds); the replay and the gate share one judge; each verdict is one small record named by what it was decided from, two more commits for each candidate, kept for good; the rules carry a version raised by hand, with a test that stops a change to their code until its author answers for it; a trial applied twice belongs to whoever applied it last; part two starts by folding the two gates into one with no floor in it; no file at the size ceiling is touched, no invariant of the design moves and one is added; `floors` is one new verb of the `improve` lane, the new refusal reason is `floors_failed`, and the dashboard shows the switch and the counts and lists the newest verdicts. **Before the design**, the acceptance tests were written from the specification alone: 256 tests in eleven files, 250 red by design, on the side branch `wip/deterministic-floors` (`a3ee1702`); the designer's three questions were answered in the requirement text, and a landed defect it found is `td-156`. Five decision drafts carry the design, and a sixth the surface |
| 2026-12-28 | Step 3.1, part one is built: ten answers of the owner, put one at a time on 2026-12-27 and 2026-12-28, each as the coordinator recommended. How it was built: every floor gets a forced review; what the reviews found is fixed, with one last scoped look; the default branch gets one definition for all readers, which became 24 files where the coordinator had said one resolver; and part one lands with part two's four scenario files marked as expected failures, for an unbound driver and no other cause. Five rules, from six answers: (1) a quotation whose only citation is a source that is not stored fails; (2) a quotation may run across two passages that stand next to each other in its source, and only a real splice fails, for which the folding also drops list bullets, heading marks and table pipes (two answers); (3) a word broken at a line-break hyphen is one word, and the false failure of a suspended hyphen is a stated limit; (4) a stored source is damaged when its body's bytes differ, readable or not; (5) an unsourced claim reads doubtful while a page of its topic cannot be read on the base, since whether it is new cannot be told. The coordinator had written rule 5 into the specification with no answer behind it; the verifier found that, and the owner then decided it. The verifier also found rule 1 built narrower than the answer, and the code was fixed. The count moved: the pipeline planned 32 agent runs and took more than 50, because the forced reviews kept finding defects. Nothing was billed. Next, between the parts: the replay runs on scratch clones of the vaults, the owner audits, and the shrink threshold is confirmed or changed. |
| 2026-12-28 | Step 3.1, the first replay ran on scratch copies of the owner's vaults, and the audit's unit changes before any verdict is audited: "Judge a run of commits as one", as the coordinator recommended. Of 283 commits judged, 43 failed, 37 of them only on a link to a page written one to five commits later. A run is the commits to one topic that follow each other within ten minutes. The choice was made with the counts in view, and `.ai-state/measurements/FLOORS_FALSIFIER.md` says so. |
| 2026-12-28 | Step 3.1, the floors' falsifier is read for the first time: cannot tell yet. The replay over the three vaults, in runs of ten minutes, gives 56 verdicts: 2 failed, 6 doubtful, 47 passed, 1 not applicable. The owner audited both failures: a quotation that dropped a word, rightly failed; and `pg8000` read as a missing source, wrongly failed (`td-073`). The owner also chose one stream over all vaults (asked after the audit, where the record said before; it changed nothing that was read) and kept the shrink mark at one fifth: no verdict of the replay reached it. First size ratios, pages over sources: `memory-core` 0.56, `decision-making` 0.53, `agentic-systems` 0.28, `build-journal` 0.09. |
| 2026-12-28 | Lint's false citation is fixed before a floor may refuse (`td-073`). A citation key in a page's text is a whole word that holds a year, outside code, so `pg8000` is none. It clears all four false findings of the three vaults and loses no stored key's shape. The count feeds the score, where the four weigh 0.0122 on `memory-core` against a band of 0.0029, so by the row of 2026-12-05 it is a change of the instrument. The owner's answer to how it is recorded: "New version, measure once". The score's formula goes to version 3, the judge's sample count joins the fingerprint with it (`td-107`), and the floors' rules go to version 2. Once this build is installed, `memory-core`'s baseline and band and its canary's band are out of use until the owner measures them again, about $20 at list prices, before step 3.2 needs the canary; `decision-making`'s next evaluation starts a new baseline. Replayed at version 2, one verdict of 56 moved: the one the owner had audited as wrong now passes |
| 2026-12-28 | The floors judge what would land: a candidate is merged in a throwaway clone and the result is compared with the default branch's tip, in place of the candidate against the point it forked from (step 3.1, choice 9). If the topic changes during the evaluation, they judge again just before the merge. A candidate that conflicts has no merged result: the floors ask for a look and never refuse it. | The fork point failed a sound candidate that cites what the wiki gained later, for good, and missed two changes that break only together. In five probes on throwaway vaults the merged result was right each time, with the reader unchanged. |
| 2026-12-28 | A source that passes its evaluation but cannot be merged is kept as refused work, tried once, and its author can reopen it. | It was tried again on every pass, its second failure ended the daemon, and no tool brought it back. The approved note that it is not judged again was false. Two sources open at once are enough to meet it. |
| 2026-12-28 | While the floors' audit reads "cannot tell yet", a topic's switch may go on when the planted faults pass on the installed build and every failed verdict of that topic under the current rules is audited with none wrong. The owner still decides, and the preview says how many were audited. | 29 audited failures need about 800 to 1,600 candidates at the first reading's rate, and the replay's stream holds a wrong verdict for good. |
| 2026-12-28 | Lint no longer stops at a wiki link that leaves the vault (`td-162`) or at a list where frontmatter wants a word (`td-163`): each is one finding on its page. The floors' rules go to version 3; the score's formula stays at 3. | Either one turned a failed structure floor into a doubtful one, which never refuses. Fixed before the owner's one paid measurement, so that it is not asked for twice. No count changes where lint ran to its end before. |
| 2026-12-29 | Step 3.1, part two: the amended specification is approved, the stored verdict's form with it. Parallel candidates keep both catalog lines in `index.md`; a candidate the trial merge shows cannot be merged is refused at once and not evaluated; reopening a source that conflicted brings the wiki's newer state into it; the person states the audited count when asking for a switch. | Two candidates of one topic that each add a page always conflicted on `index.md`. A conflict is now known before the evaluation is paid. Knotica cannot read the audits, which are kept in this repository. |
| 2026-12-30 | Step 3.1, part two, two choices of the owner, each as the coordinator recommended. The commit that brings the wiki's newer state into a reopened source is named `source-refresh` (answered 2026-12-29). A source refused only because its evaluation failed is kept and does not count towards the five that are kept: "Keep, don't count". | A failed evaluation says nothing about the source, so it must not push out one that was judged. Such branches have no limit, so they pile up if evaluations keep failing. |
| 2026-12-30 | `main` moves to step 3.1: the owner chose "Move main now", and no release. The move was made from a fresh clone and pushed, not from the main checkout, so what is installed on the owner's laptop stays at 0.7.0. | The loop's daemon runs from the main checkout. Moving that would have put the new gate and the third version of the score's formula to work at once on a topic whose evaluations are billed, and the question put to the owner had said that nothing would be installed. The checkout is moved on the owner's word, with the paid measurement in view. |
| 2026-12-31 | Release 0.8.0 is cut and installed, and the first half of the paid re-measurement is run by the coordinator: the owner answered "do all the next steps that you mention" to a list that named both. | The release (`bc4688c6`, tag `v0.8.0`) has the tree that was rehearsed and tested whole. The main checkout, the loop's daemon, the plugin and the terminal tool are on it; the instrument's fingerprint is now `7246fa29…` (it was `6d9a19b5…`). The first half, at the vault's commit `145bc876`: main `20261230T232356Z-3f416557` (5 of 5 kept, $5.23), canary `20261231T003403Z-79f4835a` (5 of 5 kept, $4.77; the laptop slept during it, and it finished after its connections timed out). The second half is due on a later day at the same commit (`--ref 145bc876`), and putting the new baselines and bands into use stays the owner's act. |
| 2026-12-31 | Release 0.8.1 is cut and installed the same day, for one fix: the loop starts no billed evaluation when git does not answer. The owner answered "go ahead with the relsease if possible and continue with the measurement/experiments". | On 2026-12-30 a git command timed out on an overloaded laptop, the loop read that as changed content, and an evaluation of `decision-making` nobody asked for cost $0.61. The first version of the fix still billed when git failed altogether, because its look for the old commit answers "not there" for any failure; that was found on a reread before the release, reproduced by a test and closed (`d053fbef`). The whole suite passed in CI on that commit (pull request 15). The release (`1b8e5c53`, tag `v0.8.1`) leaves the instrument's fingerprint at `7246fa29…`, so the two halves of the re-measurement stay comparable. The second half waits for 2027-01-01: it must be another day than the first. |
| 2026-12-31 | Claude Code runs one knotica server: the plugin's, or a registered one, never both (`dec-198`). Outside the step order, at the owner's request; the owner chose releases 0.8.2 and 0.8.3 for it. | `/mcp` warned of conflicting scopes in this repository, and its advice would have deleted the plugin's own server definition. The cause was a root `.mcp.json` read in two roles. Two more ways to a second server were found on the way: `/knotica:headless on` registered one that never replaced the plugin's, and `/knotica:setup` registered one from the bare package name `knotica`, which nothing publishes and anyone could have claimed. The owner then set the rule: normal use is one install, done once, and a development server is for one session. The plugin alone was not enough for that: eight commands needed the terminal's `knotica`, and every command read the wrong argument, because Claude Code counts them from zero. Both are fixed in 0.8.3 (`td-176`). |
| 2027-01-01 | The second half of the re-measurement is run for the main set only; the canary's half waits for the owner. Every act on a canary is a person's (class `instrument`), and the code refuses it to an agent. | Main `20270101T084342Z-1fb360b2`, at the vault's commit `145bc876` and the fingerprint `7246fa29…`: 4 of 5 kept, $4.18. The fifth was not started: the limit was the previewed $5.19, and the four before it left less than one repeat's estimate. No repeat is added to replace it. Pooled with `20261230T232356Z-3f416557`, nine repeats give a mean of 0.9743 and a spread of 0.0012; putting them into use is the owner's act. Correction to the first half: the coordinator ran both of its commands without declaring itself, so the records `20261230T232356Z-3f416557` and `20261231T003403Z-79f4835a` name the owner as the actor, and the canary's passed a check that would have refused it. The owner had been told the cost, not that the act was a person's. Two of the owner's acts in the human-touch count are therefore the coordinator's. Whether that canary record is used is the owner's to decide. This day's main run declares `agent` / `coordinator`. |
| 2027-01-01 | The re-measurement is complete and in use. The owner accepted the canary record of 2026-12-31 and had the coordinator type the remaining acts: "yes. I accept the canary. run everything you need to continue with step 3.2 by executing step 2 and 3", and, asked about the one act that sentence left out, "Yes, run step 1". The records of these acts name the owner, and stand for that word. | Canary `20270101T135603Z-76fc45eb`, at `145bc876`: 5 of 5 kept, $4.77, looks 17 to 21. Main band in use: 0.9743 ± 0.0012, nine repeats. Canary band in use: 0.9822 ± 0.0010, ten repeats, upper bound 0.0016; the fall the alarm catches four times in five is 0.0066, about 0.3 of a question. Both stand on `145bc876`. The whole re-measurement cost $18.95 on the metered key. The canary's alarm is unarmed until a person takes a look under the new band, about $1. Step 3.2 starts: its intake research is under way. |
| 2027-01-01 | Step 3.2's intake, four choices put one at a time; this is a change of plan (§ 2). (1) The gate may take canary looks: one per repair, on a winner that already beat the baseline in a fresh run, and the loop learns pass or fail and never the score; the number of looks a canary serves is proposed by the specification (O-19 stays open until then). (2) A whole repair may spend $10, once a day per topic, checked before each call; the switch is per topic, off by default and the owner's. (3) The evaluation scores the prompt that is served, and a winning repair replaces a compiled one. (4) On a topic with no canary the coordinator recommended that a winner wait for the owner, who answered: "can you do option 1 but with the help of an agent instead of me as a human?" | The coordinator's answer to (4): evidence approves and an agent can only hold back. Checks in code, then questions written for that one repair from the topic's sources and never used again, then a reviewer that must first sort a control set; any doubt waits for the owner, who audits afterwards. It brings forward small parts of steps 3.5 and 4.2. Found at the intake: `decision-making` has answered with the prompt compiled on 2026-09-01 while the loop scored another, so the arena's two promotions there (2026-11-30 and 2026-12-02, both the fixed tweak) never reached an answer; and an error while racing for a failed prompt candidate is raced and billed again on every pass, under the paid scorer only, which is not in use. |
| 2027-01-01 | Step 3.2's specification is approved by the owner ("Approve (Recommended)"), after three decisions put one at a time, each as recommended, and O-19 is closed. (1) A winner must be back at the baseline within noise and better than the damaged prompt beyond it, twice; the intake's "already beaten the baseline" was the coordinator's wording and would have refused about 43 perfect repairs in 44, as the landed code does. (2) The last good prompt is tried before a model writes one, whoever made the edit it undoes; one command brings the edit back. (3) The step is built in two parts with the falsifier between them: the writer, the scoring and the money guard first; if the falsifier fires, the writer, the reviewer, the gate's look and the fresh questions are dropped and only the last good prompt is put back. For O-19: the gate takes one look for each repair, under the principal `gate`, 20 for each frozen canary counted apart from persons' looks; the winner is read before it goes into use, at the repair's own commit. | The coordinator settled two points the owner may strike: the reviewer reads on every topic, since most of the query prompt instructs a client with tools and no score runs with tools; and no topic without a noise band is repaired, so `decision-making` is measured first. Two corrections to the intake came from the specification: fresh questions compare the winner with the last good prompt and not the damaged one, and the writer never sees the judge's reasons, which can quote the reference answers. Estimated, not measured: of ten good repairs about 6 go into use without the owner on a topic with a canary and about 8 without one; the canary's margin costs most and is decided again on the count of changed answers from the planted overfit's controls. One repair usually costs $4.18 on `memory-core` and $5.34 on `decision-making`. The step's paid runs come to about $56, $104 at most, and each needs the owner's own yes. |

### Open

| Id | Question | Recommendation | Needed by |
|---|---|---|---|
| O-1 | Install Praxion on the second machine, and by which route? The laptop already has it | Yes — at least a checkout that `scripts/install_git_hooks.sh` can find, so ADR drafts get numbered | the first ADR written on that machine |
| O-4 | Do golden and canary freezes keep a human signature when a screener pre-sorts? | Yes — the instrument stays out of the improver's reach. Step 1.4 answered it for the canary: a model reviewer pre-sorts inside generation and a person signs the freeze | 4.3 |
| O-5 | Who is the first consumer of the memory profile? | Claude Code sessions through the plugin hooks, then any agent over MCP | 5.1 |
| O-6 | Are episodes captured on every `query`, or only on an explicit call? | Explicit — `query` commits nothing today and should stay a read. Batched where episodes are files in the vault, unbatched where they are rows in the database tier | 5.1 |
| O-7 | Where does claim status live: page frontmatter or inline markup? | Decide with a spike on the guillotine's passage model | 5.3 |
| O-8 | Edge version-control adapter: forge HTTP API or a pure-Python git? | Decide from the measurements of step 6.2 | 6.3 |
| O-9 | Which authorization server? | A hosted one that supports both client-ID metadata documents and dynamic registration | 6.5 |
| O-14 | How does the endpoint validate tokens on Wasmer Edge, where `cryptography` has failed to import (ledger entry F-006)? | Decide in the spike: opaque tokens checked by hash, or signatures the standard library can verify | 6.5 |
| O-18 | Five billed actions bill in a single call while two guides call billed actions two-phase (td-084). Make them two-phase, or correct the guides? | Decide with the budgets: a preview for the four that start long work, and `query` described as the billed single call it is by nature. No billed unit added before then ships without a preview (step 1.4's three billed canary acts preview) | 3.3 |
| O-20 | `vault action=add`, `create` and `use` are class `admin`, which the shipped policy grants to every kind of caller, so the rule that no agent adds or creates a vault in a machine's configuration, or changes its default, is held by the owner's instruction and not by the code (found by the architect in step 2.3, which makes only the catalog's creation a person's act). Make the three person-only, grant `admin` by kind in the shipped policy, or leave them open? | Decide before a deployment where an agent is a caller the owner does not instruct. The coordinator leans to a policy that does not grant `admin` to an unattended kind, since a class change of three landed units moves more pins | 4.1 |
| O-21 | Does redirecting a question to the vault and topic that covers it gain a local model beside BM25, and which? The same question stands for retrieval inside a vault | Decide by measurement, never by reputation: at step 3.6, read the incumbent (BM25, with a share of the question's content words to cover and a threshold to be close, since 2026-12-24) against the shortlist of `.ai-state/measurements/SPIKE_ROUTING_MODELS.md`, cheapest first: a static embedding fused with BM25, a small sentence encoder through ONNX Runtime, a small reranker over the top five, and Laya with a fitted head only if a labelled set of a few hundred questions exists. Questions are paraphrases written from the vaults' content and never from the catalog's descriptions, 300 to 500 for each of the three outcomes, with the zero-overlap stratum as the headline and the false-accept rate on questions nothing covers as the first metric. A model is adopted only if it wins by the catalog falsifier's margin, as an optional extra that the lean install never needs | 3.6 |

## 5. Where knotica stands

Verified against the code on 2026-11-22. The design canon is
[`.ai-state/DESIGN.md`](.ai-state/DESIGN.md); the code-verified guide is
[`docs/architecture.md`](docs/architecture.md).

**Already in place, and the reason this is feasible:** one mutation path (`VaultTransaction`), git
as the only durable state, a frozen held-out golden set with a content-addressed manifest, a hashed
judge prompt, candidate branches, a gate that keeps or discards, and a stateless server whose lean
launch path needs only `mcp` and `pydantic`.

**Missing for autonomy:**

- No worker acts without a chat: ingest and lint are client-driven.
- No goal list says what done means; the loop only defends a baseline.
- No handoff file carries state between sessions.
- No policy decides when a change may merge on its own.
- The reactive heal is inert by default: the arena's default scorer is a keyword heuristic that
  aborts the race, and its default mutator appends a fixed sentence
  (`src/knotica/core/arena.py`).
- The outer loop is planned only; `src/knotica/agent/` does not exist.
- Nothing is an agent memory: only the `page` and `source` families are scored, and there is no
  episodic store.

**Missing for remote operation:** the HTTP transport exists (`knotica mcp --http`) but binds to
`127.0.0.1`, allows every origin, and has no authentication. The write path depends on the `git`
binary, `fcntl.flock`, git worktrees on local disk and runtime files under `.knotica/locks/`
([§ 11](#11-remote-target)).

**Missing for sharing:** nothing synchronizes a vault with its own remote — the loop pushes only
from its clone back to the live vault. The list of vaults is a configuration file on each machine.
A vault can list its topic names, but nothing describes what it covers. A normal ingest commits
straight to the main line, so two machines writing the same vault diverge.

**Measured on 2026-12-05,** as a rough probe on synthetic vaults, not the benchmark of step 3.6.
Search has no index and its cost grows with the bytes scanned: about 25 ms over a topic of 100
pages and their sources, 0.2 s over a topic of 1,000, and 2 s over a whole vault of 10,000, with
the pure-Python engine as fast as ripgrep on broad queries. A local commit takes 34 to 67 ms. The
answer path searches one topic and keeps the top five lexical hits, so what limits it is topic
size and a question that uses different words than the page, not vault size.

## 6. What changed from the proposal

The proposal holds up: every repository path it cites exists, every file it calls new is absent, and
of 38 claims about its four source posts none is contradicted. Three are overstated — the memory
post says memory is only "occasionally" a prediction; it floats the volatility and cadence idea as an
open question; and the harness-design author later dropped sprint contracts and per-sprint evaluation
with a stronger model. The roadmap differs from it in these ways:

1. **Margins are expressed in noise units.** On a 20-question golden set one answer flipping moves
   the scalar by about 0.03, more than the proposal's 0.01 and 0.02 margins. Step 1.3 measures the
   noise before any threshold is set.
2. **The canary is a separate frozen set**, not a slice of golden, which would make both noisier.
3. **Goal pass rate is treated as coverage, not generalization.** The generator sees the goals. A
   closed goal proposes a sibling held-out question so the instrument grows with the wiki, and the
   meaning of "answers correctly" for a goal with no reference answer is fixed by an ADR.
4. **The instrument keeps a human signature.** The proposal's own layer table reserves the
   instrument for the human, while its PR 10 lets a screener review golden candidates. Here the
   screener pre-sorts and the human signs the freeze (open decision O-4).
5. **The worker is a client first**, which leaves client-as-brain intact.
6. **Four things the proposal describes but never schedules get steps:** budgets, the charter
   planner, claim status, and a third candidate kind — today any candidate that is not a source is
   raced through the arena when it fails.
7. **Pruning gets a deterministic floor.** A small golden set cannot see a deleted claim, so a
   candidate fails if a cited source drops out without a guillotine trial.
8. **Episodes are captured explicitly**, not on the query path (open decision O-6).
9. **Contract negotiation is deferred and the reviewer starts advisory.** The goal record is the
   contract; the source post reports the evaluator talking itself into approving work.
10. **The actor becomes a principal with capabilities**, because the remote target needs both.
11. **A remote stage is added** for Wasmer Edge, authorization and a worker plane.
12. **Two measurement steps are added** — retrieval diagnostics and a scale benchmark — so quality
    as the vault grows is measured rather than assumed.

## 7. Quality bar

A step is done when all of these hold.

1. **Decision first.** Any change to a seam, an invariant or a record schema starts as an ADR draft
   under `.ai-state/decisions/drafts/`. If an invariant moves, `DESIGN.md` § 7 is amended before
   code. Each ADR names the measurement that would refute it.
2. **Tests carry the behavior.** New behavior is specified by tests; every new invariant gets a
   fitness test that was seen to fail; no test touches the network (`FakeLLMClient`, a scripted fake
   worker); every new test file is registered in `.ai-state/TEST_TOPOLOGY.md`.
3. **The gate is green.** `make verify` locally and CI on the push that lands the step; the 800-line
   file ceiling holds; the dashboard artifact is rebuilt when its source changes.
4. **Docs match the code.** `DESIGN.md` § 3 inventory and `docs/architecture.md` for structure;
   `docs/reference.md` for every verb and flag, each with its default; the feature page for the
   mechanism.
5. **Off by default.** Anything that raises autonomy or spend ships disabled and is switched on per
   topic.
6. **Evidence on the evidence base.** Before and after are measured on `knotica-memory`; a measurement
   an ADR names as its falsifier is written under `.ai-state/measurements/`; a retrospective is
   stored in the knowledge base.
7. **Reversible.** One step's commit range is one revertable unit; every vault effect is a commit or
   a branch.
8. **Deployable.** The rules in [§ 8](#8-deployment-readiness-rules) hold.
9. **Tracked.** The tracker row changes in the same commit range.
10. **Visible.** Whatever a step adds that an operator would watch — a metric, a queue, a state —
    appears in the control center in the same commit range, read through tools alone (rule D7).
    This applies from step 1.6 on.

## 8. Deployment-readiness rules

Everything runs locally first. These rules keep the architecture deployable while it does, and apply
to all new code from step 1.2 on. Step 1.2 turned D2, D3 and D6 into checks.

| Rule | Statement |
|---|---|
| D1 | **No new local state.** Whatever must outlive a call is a commit or a ref in the vault, a row in the database tier of step 6.8, or goes through the runtime-state seam of step 6.4 |
| D2 | **No new process or OS coupling.** No new use of `subprocess`, `fcntl`, the home directory or the temp directory outside the modules that use them today |
| D3 | **Every unit of work is classified.** Each tool, action, command, mode and the scheduled loop pass has one capability class, stated once in `core` (setting a baseline by hand is `instrument`, in either direction); an unclassified unit fails the build, and access is denied by default |
| D4 | **Every commit names its principal** |
| D5 | **Nothing on the MCP surface outlives a call.** Long or billed work is requested and then observed, never awaited. Target: a call returns within 60 seconds |
| D6 | **The lean path stays lean.** In an installation with only the two runtime dependencies (`mcp` and `pydantic`), on Python 3.12 and on 3.13, the server imports, lists its tools, answers `NOT_CONFIGURED` when unconfigured, and loads no third-party distribution outside what those two require. CI checks all four on both versions |
| D7 | **Tools are sufficient.** No capability is reachable only through MCP prompts, resources or the MCP App, because a personal agent may support tools alone |
| D8 | **Time, randomness and identity are injected**, so audits and samples are reproducible |
| D9 | **The loop's substrate is in git.** Pages, sources, the instrument, prompts and schemas — whatever the loop improves, measures against or gates — are versioned in the vault. A database holds only experience and data that can be rebuilt from git, and an evaluation reads database content only through a frozen, content-addressed export |

## 9. Metrics

The baseline column was filled in at step 0.2, on the topic `memory-core` of `knotica-memory`, and
is never rewritten; later values go in the knowledge base. A dash marks a metric that cannot be
measured until its step lands.

| Metric | Measures | Direction | First available | Baseline, 2026-12-05 |
|---|---|---|---|---|
| Human touches per merged change | The headline goal | down | 1.1 (hand count at 0.2) | 9 owner messages to land step 0.2, counted by hand |
| Main scalar, with its noise band | Answer quality on the golden set | up | 0.2, band at 1.3 | 0.9644 on 42 questions: answers 0.985, citations 0.944, 4 lint findings on 48 pages |
| Canary scalar | Improvement that is not overfitting | flat or up | 1.4 | 0.9825 ± 0.0015 on the 42 canary questions of `memory-core`: the mean of ten repeats at the main baseline's commit, put into use on 2026-12-15. The first reading with the band in use is 0.9824, alarm quiet |
| Retrieval recall at k | Whether the right pages are found as the vault grows | flat or up | 1.5 | 0.9762 on `memory-core` at generation 2, the baseline's evaluation, over 42 questions (the trace holds 3 pages); mean reciprocal rank 0.913; of the 9 questions that lost marks, 8 are `synthesis_wrong` and 1 `not_retrieved` |
| Goal pass rate | Coverage of the charter | up | 2.1 | — |
| Catalog routing accuracy | Whether an agent is sent to the vault that holds the answer | up | 2.3 | — |
| Tokens per answered question | Memory efficiency | down | 0.2 | 15,927 median, 16,850 mean |
| Spend per merged change | Cost of autonomy | bounded | 3.3 | — |
| Audit agreement | Whether autonomy is trustworthy | at least 90% | 4.2 | — |
| Rollback rate after merge | Bad merges that got through | down | 4.2 | — |
| Verified-claim share, staleness | Knowledge health | up, down | 5.3 | — |
| Wiki-to-source size ratio | No map as large as the territory | under the profile cap, which step 5.2 sets; measured from step 3.1 | 3.1 | 0.56 (`memory-core`, 2026-12-28) |

## 10. Steps

Each block gives why the step exists, what lands, what you will see on the evidence base, and the
measurement that would prove the step wrong.

### Stage 0 — Ground

No behavior changes.

#### 0.1 Timing-independent baseline

- **Why.** CI runs on every push to the integration branch and is the gate for each step, so a test
  that fails at random makes every red run ambiguous.
  `test_lane_action_matches_the_flat_tool_for_a_verb_that_stays_flat[learn-ingest_progress]`
  compares the payloads of two successive calls, and the event timestamp inside them (`event.ts`,
  one-second resolution) is not among the fields it treats as volatile; it fails whenever the two
  calls straddle a second, as it did in CI on 2026-12-05 (UTC).
- **Lands.** That test made independent of the clock.
- **See.** The test passes with the two calls forced a second apart, and CI stays green.
- **Landed.** 2026-12-05. A second test steps the clock one second per read; it failed on both
  lanes before the fix. Of the six verbs the test covers, only this one carried an unlisted
  clock-derived field. The retrospective is stored when step 0.2 creates the evidence base.

#### 0.2 Knotica project vault, version 0

- **Why.** The starting state has to be on record before anything changes, and every later step
  needs somewhere real to be demonstrated.
- **Lands.** The private repo and vault, built with knotica 0.4.0 as it is, with two topics,
  `memory-core` and `build-journal`. Sources ingested by a normal client-driven session: the
  proposal, this roadmap, the owner's two Wasmer deployment ledgers, Wasmer's Edge skill, and the
  research of 2026-12-05 on Wasmer, on hosted reading surfaces and on Auto Ontology. The proposal's
  four source posts and the LLM-wiki gist go to the subject vault `agentic-systems`. Pages;
  a golden set that the owner reviews and freezes; the first eval. Capture starts in its two tiers,
  with session records stored as sources in `build-journal`: note capture is reserved for the
  owner's own words, so an agent has no unscored channel to write to.
- **See.** A browsable vault, a baseline scalar, and a hand count of every human touch it took.
- **Needs.** The LLM credential for the golden bootstrap and the first eval; the owner's review of
  the golden candidates.
- **Sharing, until step 3.7.** One machine writes the vault at a time: the other pulls before it
  starts, and the writer pushes when it stops. Obsidian only reads.
- **Landed.** 2026-12-05. The vault and its private repository hold eleven project sources as 164
  records, every body identical to its original, 48 pages in `memory-core`, and the journal in
  `build-journal`. The owner approved a golden set of 42 questions, screened from 48 candidates,
  and the first eval set the baseline: scalar 0.9644 for 2.97 US dollars ([§ 9](#9-metrics)). The
  five general sources went to `agentic-systems` as 46 records, with 8 new pages and 10 extended.
  The step took nine owner messages and exposed six defects in knotica, filed as td-073 to td-078
  and left unfixed so the record shows the system as it is. `build-journal` gets its golden set
  when it has the 20 pages the floor asks for. All three of the owner's vaults are now private
  repositories on a git forge. The retrospective is in the vault.

#### 0.3 Second-machine baseline

- **Why.** One test is tied to the machine it was written on, so `make verify` cannot be relied on
  there. `test_uvx_missing_skips_the_nudge_entirely` strips every `PATH` directory holding `uvx`,
  which removes `sh` when uv is system-installed; it fails every time on such a machine.
- **Lands.** That test made independent of machine layout.
- **See.** `make verify` green on Fedora.
- **When.** The first job on the second machine, before any other step is worked on there.
- **Moved out, 2026-12-06.** `test_watch_mode_observes_once_the_quiet_window_elapses` was planned
  here as a second-machine failure. It failed CI on a push that changed only documents, so it was
  fixed at once. It replaced `time.sleep` on the shared module, which counted the standard
  library's own subprocess polling as loop ticks. The five watch-mode tests now replace only the
  loop module's reference, and a test that forces a library sleep during a tick failed before the
  fix.

### Stage 1 — Measure and identify

#### 1.1 Principals, audit trail, human-touch metric

- **Why.** Less human work cannot be shown until it is counted, and the remote target needs to know
  who acted.
- **Lands.** A `Principal` — kind (`human`, `agent`, `gate`, `policy`), id, and surface — resolved at
  the adapter edge and carried into `VaultTransaction`; recorded on every vault commit as git
  commit trailers, with a fourth trailer naming the exact operation; a classification of which
  operations are human decisions; the metric, in a module of its own, and the status payload.
- **See.** Touches per merged change in `knotica status` and the `home` inbox, computed over the
  evidence base's own history. Commits older than this step read as `unknown`.
- **Limit, stated honestly.** Locally the principal is self-declared; it becomes authenticated only
  in step 6.5.
- **Falsifier.** If the metric cannot separate a human-driven ingest from a worker-driven one on
  real history, the classification is wrong.
- **Landed.** 2026-12-06. Every commit knotica makes in a vault ends with four trailers (kind, id,
  surface, exact operation), written by the commit writer from a principal that is a required
  argument at every seam. The operation comes from a closed set of 35 values, 18 of them
  decisions. `knotica status`, `wiki_status` and `knotica home` report human touches per merged
  change from one history read (0.154 s on 10,003 commits). Built by a 37-step plan from a spec of
  18 requirements, with acceptance tests written before the design; verified with no failure and
  eight warnings, each closed or recorded. The falsifier held on `knotica-memory`: an
  owner-steered ingest raised the count by its 3 commits, a worker's 25 declared commits did not
  move it, and all 245 earlier commits read as unknown
  ([measurement](.ai-state/measurements/PRINCIPALS_FALSIFIER.md)). Still open: whether a model
  fills in the declaration unprompted, to be checked on the first sessions after the branch
  merges (td-079), and O-17. The metric counts commits, not messages; the step took five owner
  messages. The installed server runs the older build until the merge, so commits made through
  it keep reading as unknown.

#### 1.2 Capabilities, access seam, portability ratchet

- **Why.** Every verb added from here on should be born classified, and the instrument guardrail
  should be mechanical rather than a convention.
- **Lands.** A capability class per unit of work — `read`, `write`, `operate` (bills or runs a
  loop), `admin` (vault registry and configuration), `instrument` (golden, canary, rubric, judge,
  setting a baseline). One access decision, called at the edge of every entry point: an MCP tool
  call, a command of the command line, and a loop pass on its schedule. The local policy grants
  the owner everything; principals of kind `agent`, `gate` or `policy` are never granted
  `instrument`. A ratchet test freezes today's set of modules that start a program, take a file
  lock, resolve the home directory, reach the temp directory or name `.knotica/locks/`. A check
  that the server import path stays lean, on Python 3.12 and 3.13.
- **See.** A census test listing every verb with its class; a refusal envelope exercised by a test
  policy; the ratchet in `make verify`.
- **Falsifier.** A verb that needs two classes depending on its arguments and cannot be expressed
  through the process model's existing discriminator.
- **Landed.** 2026-12-07. Each of 113 units of work (74 over MCP, 38 commands and modes, and the
  scheduled pass) has one of five classes, stated as data in `core` and held complete against
  the live server and the live command-line parser by the suite; ten units are `instrument`.
  One pure decision is called once at each entry point's edge, before anything else happens: in
  the MCP server's `call_tool`, in the command line's `main`, and at each scheduled tick of the
  service and the watch. A refusal is `ACCESS_DENIED` with telemetry outcome `denied` over MCP
  and exit status 6 on the command line, and its fix never tells a caller to name itself as a
  different principal. A unit nobody classified is refused at each edge, to a person too.
  Behind the edges two rules hold in `core` for a path that skips the check: the vault writer
  refuses the four hand-set instrument operations to a principal that is not a person, and a
  record of the loop's own state changes a baseline only with the reading it was taken from,
  and never its policy.
  Neither stops code inside the process that fabricates an evaluation; nothing in-process can.
  Every published tool but `home` takes the principal declaration. Process and
  OS coupling is frozen at 5, 1, 9, 3 and 5 modules for the five couplings, and a CI job checks
  the lean installation on Python 3.12 and 3.13. Built by a plan of 36 steps, 30 of them driven
  by a step loop, from a spec of 25 requirements, with 45 acceptance scenarios written before
  the design; the suite holds 5,212 tests on the final commit. **Verification failed the first
  time.** An independent
  verifier changed a person's baseline as an agent, through a hidden flag of `improve loop`
  that supplies a pass's reading, and found the writer's rule trusted the label its caller
  passed. Six of the 30 driven steps are that rework, and the second verification found no failure:
  four warnings, each closed or recorded. **The falsifier fired**
  ([measurement](.ai-state/measurements/CAPABILITIES_FALSIFIER.md)): eight units need more than
  the action says. Three vary by arguments (`loop cadence`, the modes of `improve loop`, and
  its supplied reading), and the plan answered by giving the unit's key a part beyond the
  action; five vary by vault state (a loop pass may write a baseline inside an `operate` act),
  which the classification does not express, by the owner's decision that a pass is one act
  whoever starts it. Limit, stated in the reference: a
  local principal is self-declared, so the check stops an honest agent's mistakes and is not a
  security boundary until step 6.5. Still open: the loop daemon's first tick under the new
  check, to be watched after the stage merge; the arena promotion's attribution, decided and due
  at step 3.2; five billed actions that the guides call two-phase and that bill in a single call
  (td-084); and a measured baseline write that can still replace one set by hand during the
  same pass (td-086). The step took five owner messages.

#### 1.3 Noise floor of the scalar

- **Why.** Every later threshold — canary alarm, merge margin, escalation band — is meaningless
  below the instrument's resolution.
- **Lands.** A repeated-eval mode that bypasses the caches and records the spread and the
  per-question flip rate; the scalar reported with its band; thresholds configured as multiples of
  the measured spread.
- **See.** "0.74 ± x" for the evidence base, and an ADR that replaces the proposal's fixed margins.
- **Falsifier.** A spread under 0.005 at 20 questions would mean the fixed margins were fine.
- **Landed.** 2026-12-10. `improve eval --repeats K` evaluates a topic K times cold at one commit,
  previews its cost for free, runs only against an amount the caller confirms, and leaves one
  immutable record per measurement with every question's scores and answers; it writes no
  metrics, no manifest and no loop state. Only a person puts measurements into use as a
  topic's band (`improve loop --adopt-band`, an `instrument` act refused to an agent, a gate
  and a policy at each edge and by the vault writer), optionally setting the baseline to the
  mean of the repeats; the same act takes a band out of use. Every comparison of a scalar with
  a baseline, twelve members in all, goes through one decision in `core/comparison.py` that
  answers better, worse or within noise at a multiple of the comparison's standard error (2, 2
  and 3 by default), and a fitness test fails the build on a comparison made anywhere else.
  With no band in use every member behaves as before, except that the arena no longer clears a
  variant exactly equal to its baseline and a reading that is not a finite number is decided
  worse. Every report shows the scalar with its band. The census has 116 units, 12 of them
  `instrument`. The step also closed td-086 (a person's baseline survives a pass that was
  evaluating), corrected the eval's price table, and gave the store one rule: it never writes
  or deletes through a symbolic link or a path with a parent segment. Built by a plan of 53
  steps, 42 of them driven by a step loop in 84 runs, from a spec of 28 requirements, with 100
  acceptance test functions written before the code they test, 92 of them before the design;
  6,425 tests pass on the final commit. **Verification failed three times**, each time on the merge guard: a branch
  built with raw git outside knotica carried a forged state past it through a link standing in
  for a folder, then undid a person's act through a history with two merge bases, then broke a
  loop state with one line of `.gitattributes`. Each was fixed, and the owner then decided the
  boundary: the guard is a list of what a merge by knotica refuses, a hand-built branch can
  still disturb a vault in ways the list does not name, and an allowlist replaces it at step
  3.7 (td-094). A fresh verifier's fourth round passed with findings. **The falsifier's
  verdict is cannot tell** ([measurement](.ai-state/measurements/NOISE_FLOOR.md)): ten repeats
  of `memory-core` in two sessions on different days give a pooled spread of 0.002881 at 42
  questions (95% interval 0.000801 to 0.004398, 22.59 effective degrees of freedom), which is
  0.004174 at 20 questions with one-sided bounds of 0.001351 and 0.005936, on both sides of
  0.005. The decision that replaces the fixed margins is not refuted. The second session moved
  the estimate threefold: that day the worker's answers changed on a few questions, where on
  the first day only the judge's grades had. The owner put the band into use with the baseline
  at the mean of the ten repeats: `memory-core` reads 0.9641 ± 0.0029. Limits, stated in the
  docs: an MCP call that declares no principal counts as the owner; the band holds almost
  none of a shift shared by a whole session (td-088); the three comparisons of one question's
  score still use no margin (td-087). Still open: a baseline that is not a finite number is
  accepted where it is set (td-089); a second session has to name the first's commit (td-090);
  td-091 to td-093; and the allowlist (td-094). The billed runs cost $10.42, all of them the
  owner's, and the step took 19 owner messages.

#### 1.4 Canary holdout

- **Why.** Once the arena selects prompts by golden score, golden is no longer an unbiased measure.
- **Lands.** A second frozen set with its own manifest (`split: canary`), disjoint from golden and
  from the trainset, written from sources rather than from pages, loadable only by the canary eval
  (fitness test), frozen only with the `instrument` capability. An alarm when the main scalar rises
  and the canary falls by more than the noise band.
- **See.** Two lines on the chart and an attention row when they diverge.
- **Falsifier.** If canary and golden never diverge across the arena runs of step 3.2, the canary is
  not buying anything and its eval cost should be cut.
- **Landed.** 2026-12-15. A topic has a canary: a second frozen set of questions written from the
  topic's stored sources as of a commit a person names, kept under `<topic>/.knotica/canary/` with
  its own manifest (`split: canary`), disjoint by exact text from golden and from the trainset, and
  loadable only by the canary's own evaluation (a fitness test fails the build on any other
  reader). `improve eval --canary --bootstrap` generates candidates and screens them inside the run
  by the criteria, deterministic flags and a model reviewer; `improve freeze --canary` previews
  what a person would sign, with its digest and the exact command, and freezes it; `improve eval
  --canary` takes one look and `--repeats K` a measurement; `improve loop --adopt-band … --canary`
  puts a canary band and baseline into use. Each is an `instrument` act, refused to an agent, and
  each billed one previews for free and runs only against an amount the caller confirms, which
  also stops it from inside. Every look is counted and recorded whatever its outcome, and nothing
  of a score is shown before its record exists. The alarm is decided and recorded at each look:
  fired when the canary is worse than its baseline beyond its noise while the main scalar is not,
  armed only when both baselines stand on one commit, and cleared only by a person's later look.
  No unit returns canary text: reports carry the canary's scalar, band, looks and alarm, the
  dashboard draws the canary in a second panel under the main scalar, and Home shows an attention
  row when the alarm has fired. The census has 122 units, 16 of them `instrument`. The step also
  moved every reader of a path that something else names onto one seam that refuses a dot
  location (`core/named_paths.py`), had the merge guard protect the canary's folder and golden's
  reviewed file (td-092 closed), and gave `improve eval`, `improve freeze` and `improve
  bootstrap-train` a `--vault NAME` flag (td-074 in part). Built in four parts, each with its own
  plan and verification, from a spec of 31 requirements and 27 criteria, with 218 outer-loop tests
  written before the design, in about 140 agent runs; 12,002 tests pass in CI on the code's last
  commit. The final walk passed 24 of the 27 criteria, failed two that were closed the same day (a
  purity rule of the alarm's decision module, and three limits missing from the reference) and
  left the measurement to the acts. **A rehearsal of every command against real models on a copy
  of the vault**, which the owner asked for, found five defects no test had: the generation's
  estimate changed with every seed, so a confirmed amount was refused about half the time; three
  candidates in ten were dropped as unparseable, because the reviewer's output ceiling left no
  room for the model's thinking; a measurement confirmed at the printed amount ended a repeat
  short about half the time; the numbers script listed no look; and the command sheet named a
  commit in words that read two ways. All five were fixed before the first act on the vault.
  **The measurement** ([record](.ai-state/measurements/CANARY_HOLDOUT.md)): the canary of
  `memory-core` is 42 questions, frozen as generated on the owner's word with no candidate dropped
  by a person. Ten repeats in two sessions twenty hours apart give a pooled spread of 0.001480 at
  42 questions (95% interval 0.000000 to 0.002304, 20.59 effective degrees of freedom). The band
  is in use with the baseline at the mean of the ten: the canary reads 0.9825 ± 0.0015, and the
  first reading with the band in use is 0.9824, alarm quiet. By the rules fixed before the first
  repeat, **one lost question shows** (the spread's upper bound 0.002173 is under the line
  0.005909), and an unchanged wiki fires the alarm in 0.36% of looks, 3.23% of runs of 10 looks
  and 12.60% of runs of 50 at the multiple 3. **The falsifier cannot be evaluated before the arena
  runs of step 3.2**: every look is recorded with the loss it could have seen so that it can be
  then, and the canary's silence counts only after it has caught a planted overfit. Limits, stated
  in the docs: the disjointness is by exact text and its refusal is an oracle to whoever may
  append to the trainset (td-101); a canary act killed outright leaves files and records no look
  (td-102); looks are counted but neither capped nor corrected for their number (td-103);
  provenance is self-declared and a record's text can steer the generator and the reviewer
  (td-104); the generator, the reviewer and the judge are one model (td-105). Still open: td-106
  to td-117. The owner had the step's coordinator type the acts on the vault in the owner's
  stead, so the records' `human` / `owner` stands for the owner's word. The billed runs cost
  $11.69 on the vault and about $14.50 on the copies, and the step took 21 owner messages and 9
  question dialogs.

#### 1.5 Retrieval diagnostics

- **Why.** As more information enters the vault, answers fail for three different reasons —
  the knowledge is absent, the right page is not retrieved, or the synthesis is wrong. Only the first
  is fixed by ingesting more.
- **Lands.** Recall at k and reciprocal rank per golden question, computed from the retrieval trace
  the eval manifest already records against the pages each golden answer cites. Diagnostics only: no
  change to the scalar or the harness fingerprint, so no baseline re-freezes.
- **See.** The share of failures by cause over time.
- **Falsifier.** If recall is at ceiling on every topic, the diagnostic can wait for step 3.6.
- **Landed.** 2026-12-13. `improve action=diagnostics_read` and `knotica improve diagnose` read,
  with no model and nothing billed, why each golden question of a recorded evaluation lost marks:
  for each question the pages its golden answer cites, the ones absent at the evaluated commit, the
  trace, recall, the rank of the first cited page found and its reciprocal, and one of six outcomes,
  four of them causes (`knowledge_absent`, `not_retrieved`, `synthesis_wrong`, `unclassified`); for
  each generation a summary with the count and share of each cause. A generation is read as it was
  scored: its golden set and the existence of its cited pages come from git at the commit its
  manifest names, and the golden set is verified against the digest the evaluation recorded, so a
  page ingested later does not rewrite an earlier cause. A generation that cannot be diagnosed is
  listed as skipped with one of four reasons and hides no other. The Observe stage of the `improve`
  lane shows `Lost marks by cause`, a table with a bar for each generation. The diagnostic is
  computed on read: it stores nothing, files nothing, and nothing in the loop reads it; no scalar,
  baseline, band or harness fingerprint moved. The census has 118 units, the two new ones of class
  `read`. The step also gave the shared topic check the write side's rule for a name (a dot, two
  dots, a backslash and a name the filesystem cannot look up are refused as not found, for every
  caller, the golden freeze and review included), gave the store a read-only query for a link on a
  path, made its read refuse anything but a regular file, made every tool's answer safe for MCP's
  transports (text that cannot be encoded is written out as its escape where a result is built), and
  made git's text UTF-8 whatever the locale. Built by a plan of 30 steps, 18 of them driven by a
  step loop in 37 runs, from a spec of 17 requirements, with 229 outer-loop test cases written
  before the design and 82 more before the reworks they test; 7,295 tests pass on the final commit.
  **Verification failed three times**, each time on defects the verifier's own attacks found. First
  the diagnostic contradicted the loop's fault classifier where a cited name matched a file only up
  to letter case or Unicode form, or was a link: the diagnostic asks git, the classifier asks the
  filesystem of its clone. The owner decided it: the diagnostic keeps its exact reading, the same on
  every machine, the documents say where the agreement stops, and td-095 records that the
  classifier's own answer depends on the machine. Then, on macOS, a topic given in another Unicode
  form found its golden set and missed every page, because git folds a name given as an argument and
  not one given on standard input, and one cited name holding a lone surrogate failed a whole
  window. Both were fixed, with three smaller findings. The third round, by a third verifier, was
  the first to drive the server over MCP's real stdio transport: a record holding a lone surrogate
  answered in process and closed the session over stdio, git's text followed the locale, and one
  unreadable generation failed a window. It judged the handling of hostile data a list that does not
  close, and the owner chose to close it at four places, two of them in shared code (§ 4). The
  fourth verification, bounded by a stop rule the owner fixed before it ran, passed with findings:
  every finding of the third round was closed, with no wrong answer on well-formed data and no
  regression, and its three warnings were sentences wider than the code, since narrowed. **The
  falsifier's verdict is not fired** ([measurement](.ai-state/measurements/RETRIEVAL_FALSIFIER.md)):
  at the newest generation recall is 1.0000 on `agentic-systems`, 0.8810 on `decision-making` and
  0.9762 on `memory-core`, by a rule fixed before the product measured. The roadmap's sentence runs
  one way, and the record takes no decision. Read again with the final code after each rework, the
  four answers were equal in every field. At those generations 15 of the 17 questions that lost
  marks are `synthesis_wrong`, 2 are `not_retrieved` and none is `knowledge_absent`. Limits, stated
  in the docs: losing marks is a noisy label (td-087); every stored trace holds three pages and two
  sources, so recall at 4 and 5 equals recall at 3 and precision is not reported; the depth of the
  trace is outside the harness fingerprint, so a change to retrieval can move recall with no mark in
  the data; the agreement with the classifier is claimed only for a cited name that is exactly a
  regular file at the commit or matches nothing; a topic named in another letter case or Unicode
  form than its folder's reads as skipped on a filesystem that folds them; a commit whose tree holds
  a name that is not UTF-8 reads as skipped. Still open: td-095, the rule for a topic's name
  (td-096), and text no transport can carry outside tool results (td-097). Nothing was billed, and
  the step took 11 owner messages.

#### 1.6 Control center: the cross-vault view

- **Why.** The dashboard works on one vault at a time, so nothing shows the memory system as a
  whole. The owner wants to watch it grow from one place, starting now and not after the remote
  stage.
- **Lands.** One level above the vault in the existing dashboard: a landing view that lists every
  vault this machine knows, each with its topics, its score and trend, its last activity, what
  needs attention, and whether it is managed on its own or connected to the catalog. Selecting a
  vault opens the six lanes on it, as today. The view reads only through tools, so an agent can
  ask for the same overview. It is not a second application: one codebase, one design language
  and, later, one login.
- **Grows with the plan.** From here on a step adds its own view in the same commit range
  (quality bar, item 10): the human-touch metric of step 1.1, the noise band of 1.3, the canary
  of 1.4, the catalog of 2.3, the sync state of 3.7. On the hosted plane the catalog app opens on
  this view (step 6.7).
- **See.** One screen showing the evidence base beside the owner's other vaults, their states side
  by side.
- **Order.** May run first in its stage, so the steps after it have somewhere to show their work.
- **Falsifier.** If the owner still opens each vault in turn to learn its state, the overview is
  not carrying the right information.
- **How the falsifier is read.** By two questions to the owner, fixed here before the view is built
  (the owner's decision of 2026-12-14): "Since the overview landed, did you open vaults in turn to
  learn their state?" and "What was missing?" The coordinator asks both, in this wording, on the day
  the integration branch merges into `main` at the end of stage 1 (or at the owner's first session
  after it), and again fourteen days after that first reading (or at the owner's first session after
  that day). Each reading is a dated row of § 4 quoting both questions, the owner's two answers and
  the verdict: fired when the owner answers yes to the first, not fired when no. Once fired, it
  stays fired, and neither reading is skipped because of the other.
- **Landed.** 2026-12-15. `vault` with `action` `overview` over MCP and `knotica overview` on the
  command line answer, in one read of class `read` with no model and nothing billed, every vault
  this machine's configuration names: for each vault whether it is the default, how it is managed
  (`standalone` today), its last activity by kind of author, how many things are blocked, waiting
  and running, and its topics; for each topic its score with its noise band, its trend, its last
  activity and its signals. A vault or a topic that cannot be read is a listed hole with a reason
  and hides no other; the listing of vaults every surface shares survives one too. What needs
  attention is decided once, on the server, and read by four surfaces that used to decide it apart:
  the overview, the status tool's attention view, the Home lane and the command line's nudge. A
  trend is `rising`, `falling` or `level` only beyond the topic's noise band, and `unknown` with its
  reason otherwise. The dashboard opens one level above the lanes, on a card per vault; selecting a
  vault only changes what is shown, topics and knowledge bases are created in the vault shown, a
  handoff names it, and one control, in two steps with its consequence shown, is the only act that
  moves the configured default, which the loop does not follow (step 2.4 switches the loop per topic). With no usable configuration the
  refusal names its cause from a closed set of four, and the command line and the dashboard choose
  their words from it. Measured on the owner's three vaults
  (`.ai-state/measurements/CONTROL_CENTER.md`): about half a second a call in a running server, 1.97
  seconds for the first call of a session at worst, so the bound is 3 seconds; on a fixture of 20
  vaults of 20 topics, about six. Today every one of the owner's four topics reads `unknown`, each
  for its own reason. The falsifier is read by its two fixed questions at the merge of stage 1 into
  `main` and fourteen days after. Specification:
  `.ai-state/specs/SPEC_control-center_2026-12-15.md`; seven decision drafts; debt rows `td-118` to
  `td-124`.

### Stage 2 — Harness

Still client-driven. No invariant changes.

#### 2.1 Goals, progress, hot layer, charter

- **Why.** A goal list turns the loop from defending a baseline into closing named goals; a handoff
  file lets a fresh session get its bearings; a small injected layer carries what every session
  must know.
- **Lands.** `<topic>/.knotica/goals.json` as a versioned record family, whose `passes` only the
  goal check's own verdict sets, recorded as the gate. `progress.md`, one entry per session.
  `HOT.md` with a hard cap, not scored (O-3, closed on 2026-12-16). A charter step, client-driven: the owner writes a few
  sentences, the client drafts goals and coverage areas, the owner approves the list. The charter is
  also the topic's self-description — what it covers and what it leaves out — which step 2.3 reads.
  The goal check defined by an ADR: answered through the real `query` path, citing a source that matches
  `must_cite`, with full citation validity. Each goal carries a sibling held-out question, sealed
  until the goal first closes and then offered to the golden review.
- **See.** A goal pass rate starting at 0 of N; the hot layer printed at session start.
- **Falsifier.** If goals close while the canary does not move, goals are being answered by rote and
  the check is too weak. Read by the sibling gap, with the canary as a harm alarm (decision of
  2026-12-16).
- **Landed.** Built on the stage branch on 2026-12-17 and merged to `main` on 2026-12-22. A topic's charter and
  goals are two records with one writer; the owner approves them together through `/knotica:charter`, an
  `instrument` act. A goal closes only by its check (`improve action=goals goals_action=check`, two-phase and
  billed; `knotica improve goals check` runs a capped batch), which answers through `query`'s own path,
  decides by exact citation keys, records its verdict as the gate, and at a goal's first close answers its
  sealed sibling and offers it to the golden review. The pass rate shows on `status`, the overview and the
  dashboard (a column, a stat and a read-only GOALS card). The hot layer (2,048 bytes at most) prints at
  session start, and the progress journal is append-only to the byte. The census grows by twelve units, to
  142. Not done, each the owner's: the charter on `memory-core` of `knotica-memory`, the pre-canary goal set
  for it in `.ai-state/measurements/GOALS_FALSIFIER.md`, the billed goal checks and the one paired canary
  look, and the falsifier's reading once five goals have closed. A rehearsal on a copy of the vault comes
  before the first billed act.

#### 2.2 Session protocol

- **Why.** The two harness posts name the failures an unattended run hits: doing too much at once,
  declaring victory early, leaving half-done state. The cure is a protocol backed by tools, not more
  prompt.
- **Lands.** A deterministic `begin` that returns bearings — the tail of `progress.md`, recent
  commits, failing goals by priority, open gaps, the hot layer, budget left, a quick health check —
  and exactly one recommended work item. A deterministic `end` that refuses an unclean exit, appends
  the progress entry and makes one commit. The claim on a work item is the existence of its
  work-in-progress branch, so two sessions cannot take the same item and no new local state is
  needed. Related micro-edits are commits on that one branch, so the gate judges them once, as a
  group.
- **See.** One `progress.md` entry per working session on the evidence base — the build journal of
  this feature.
- **Falsifier.** Sessions that routinely need information the bearings do not carry.
- **Landed.** Built on the stage branch on 2026-12-18 and merged to `main` on 2026-12-22. A session starts
  with `begin` (`improve action=session session_action=begin`, `knotica improve session`,
  `/knotica:begin`): one read that writes nothing, asks no model, and answers one recommendation and
  eight bearings, each with a stated state: the work in flight, a health check of twelve checks in a
  fixed order, the failing goals, the open gaps, the hot layer, the journal's tail, the topic's ten
  newest commits, and a budget that says it is not tracked and gives one run's ceilings. The
  recommendation follows the owner's order: an open claim, a failing check the caller may clear, the
  first failing goal not in flight, the first open gap not in flight, or nothing. A claim is a
  branch, `work/claim/<topic>/<item>`, with a copy of the vault of its own; a second claim of the
  item is refused and names the holder git shows; `write_page`, `store_source` and `read_page` take
  the claim's handle, for the claim's own topic only. `end` refuses an unclean exit by five named
  conditions, appends one journal entry in one commit, and then publishes the claim to the gate or
  keeps it open, as the session says. The gate judges published work as a kind of its own: one merge
  commit when it is not worse; otherwise the work is kept whole under `work/refused/` or
  `work/failed/` for a later claim to rework, never raced and never pruned. A runner judges only its
  own topic's published work, on a vault whose checkout is on its default branch. The overview's row
  and the dashboard show each topic's work in flight. The census grew by six units to 148 and the
  error codes by two; no tool and no top-level command was added. Measured on 10,000 pages and 1,000
  commits, `begin` answers in 0.8 s, and in 2.5 s with 60 items in flight. Verified by 16,808 tests
  under the whole verify chain at the last checkpoint before the landing records, eight forced
  reviews at step boundaries (four asked for a revision) and the verifier's pass with four findings,
  each fixed. The falsifier's record, `.ai-state/measurements/SESSION_FALSIFIER.md`, fixes its rule
  and its window; from this landing every coordinator session on `build-journal` begins with `begin`
  and ends with `end`. Until stage 2's merge, no session work is published on a vault that an older
  build's loop follows. Debt: td-132 and td-133, the landed loop's vault-wide candidate scan and its
  writes off the default branch, to be fixed in a step of their own before the daemon is reloaded;
  td-134 and td-135. The specification is archived in
  `.ai-state/specs/SPEC_session-protocol_2026-12-18.md`.
- **Falsifier read.** 2026-12-25: fired. All ten counted sessions needed more than the bearings carried;
  none of them worked on a goal or a gap of the topic, which had no hot layer (§ 4). The plan was revised
  without code: a hot layer of pointers on `build-journal`, fixed handoff lines at the end of each journal
  entry, and the working rules as a page of the topic. A second reading, under wording the owner adopted,
  is fixed in `.ai-state/measurements/SESSION_FALSIFIER_2.md`. Changes to `begin` and `end` wait for step
  3.4.

#### 2.3 Charters and the vault catalog

- **Why.** With one vault per project and an open-ended number of topics, an agent first has to
  find where an answer lives. Today the list of vaults is a configuration file on each machine, and
  nothing describes what a vault covers.
- **Lands.** A charter at the vault root, beside the topic charters of step 2.1: what the vault
  covers, in the owner's words, and which kind it is — subject, project or personal. A catalog generated mechanically from those charters and from each
  vault's index — never edited by hand, so it cannot drift — listing every vault with its
  repository, its topics and what each covers. An answerability check over the catalog: for a
  question, the vaults and topics that cover it, how well, and what nothing covers, which is filed
  as a gap. Locally the catalog is a small generated vault that the existing search reads; its
  hosted form arrives with step 6.8.
- **See.** An agent asked about something it has no vault open for names the right vault before
  opening any, and a question nothing covers comes back as a gap, not a guess.
- **Falsifier.** If routing through the catalog is no more accurate than searching every vault
  directly at the sizes of step 3.6, the catalog is overhead and only the shared list of vaults
  should be kept.
- **Landed.** Built on the stage branch on 2026-12-22 and merged to `main` the same day. A vault has a
  charter, `.knotica/charter.json` at its root: its kind (subject, project or personal), a summary,
  what it covers and leaves out, and the owner's words. Only a person approves it (`vault
  action=charter`, `knotica vault charter approve`, `/knotica:charter --vault`), dry run first, in
  one commit, and a merge may not bring one in. The catalog is a small generated git vault named by
  the configuration's `catalog_vault` key, created once by a person (`knotica vault catalog create`)
  and rebuilt by any caller the policy grants `write` (`vault action=catalog_build`, `knotica vault
  catalog`): one commit when the listing changed and none otherwise, from each knowledge vault's
  charter, topic charters and index at its newest commit, with each vault's repository address
  listed with no credential. Only its build writes it: every other operation is refused where a
  transaction or a span begins, and every unit that names it, or names an entry on its folder, is
  declined except `search`, `read_page` and `vault` with `status`; the daemon never walks it and it
  is never the default vault. The answerability check (`vault action=coverage`, `knotica vault
  coverage`) asks the existing search about the catalog's listing, with no model, and answers which
  vaults and topics cover a question and how well, or that a vault covers it and no topic does, or
  that nothing does, with the nearest vault and a gap report ready to file on a person's go-ahead;
  the server's instructions send a question to it before any vault is opened. The overview, `knotica
  overview` and the dashboard show each vault as connected, stale or on its own with a reason, and
  the catalog on a row of its own. The surface is five actions on the `vault` tool and a fourteenth
  top-level command, `knotica vault`: eleven units (five `read`, two `write`, four `instrument`),
  with 21 tools as before and a census of 159. Verified by 329 outer-loop scenarios in eight files
  designed from the specification, by the whole chain green on `193a84c` (19,137 passed, 2 skipped)
  at the third of three whole-suite checkpoints, by ten forced reviews, five of which asked for a
  revision that its lane made, and by the verifier (pass with findings, each closed or recorded).
  The falsifier's first reading, at 100 pages, read fired on a tie, 58 of 60 questions routed
  correctly both ways: it is recorded as read, by the owner's decision, and the step's verdict stays
  with step 3.6. The archived specification lists every amendment; the limits are in the reference
  and what the reviews could not close is in `td-141` to `td-148`. Three acts stay the owner's
  after the stage's merge: a charter approved on each vault, the catalog created on the machine,
  and the "See" read on five questions. A fix step of 2026-12-22 changed how the build reads the index: an entry is
  listed for the topic its link names (§ 4). The catalog was created that day on the owner's word, and
  the owner approved the three charters on 2026-12-23 (§ 4). The read was made that day on seven questions (§ 4): the right vault on four of
  five questions a vault covers, and neither of two questions nothing covers came back as a gap
  (`td-150`). By the owner's choice the check's fix came next. It landed on 2026-12-24 (§ 4): an
  entry covers by the share of a question's content words, and a vault the check names without
  saying covered is to be searched first. The read was repeated on the same seven questions:
  none is answered covered, and four of the five a vault covers name that vault to search first.

#### 2.4 Unattended writers

- **Why.** On 2026-12-16 the loop daemon followed a change of the default vault onto the evidence
  base, ran code older than the vault's records, dropped `memory-core`'s band from its loop state and
  promoted a prompt on a reading inside noise. Three causes, each in the code: the scheduled loop
  works on every topic of whichever vault is the default; a whole-file rewrite drops the fields its
  writer does not know; a long-running daemon keeps the code it loaded at start.
- **Lands.** Prevent: a per-topic autonomy record, off when absent and switched only by a person,
  read by every unattended pass and again where its commits are made, with the daemon working on the
  topics switched on in every configured vault instead of following the default; whole-file
  rewriters that keep unknown fields and never replace a record they cannot read; a writer floor per
  vault, raised by a newer build's first write, refusing an older build at every commit and ref move;
  a daemon that restarts when its code on disk changes. Detect: two signals in the one attention
  rule, an instrument changed by something other than a person's act and unattended commits on a
  topic switched off. Repair: a plan prepared per scenario from a closed table and applied by one
  person's confirm; unpushed unattended commits at the tip are undone with a verified bundle kept,
  anything else is reverted forward, and the instrument comes back only by its own person's acts.
- **See.** The incident of 2026-12-16, replayed on a scratch vault, raises both signals and is
  repaired to the state before it with one confirm; making a vault the default starts no loop work.
- **Falsifier.** If, in the 14 days after the owner switches on the topic of `decision-making`, the
  loop works on a topic of the owner's vaults that no person switched on, or one of this step's two
  signals names a commit on the owner's vaults that no unattended writer made, then the switch or the
  signals' predicates are wrong.
- **How the falsifier is read.** By two questions to the owner, fixed here: "Since step 2.4 landed,
  did the loop work on any topic you had not switched on?" and "Did `instrument_changed` or
  `unattended_commits` name a commit that no unattended writer made?" The coordinator asks both, in
  this wording, 14 days after the migration act (or at the owner's first session after that day), with
  the overview's answer for the owner's vaults at hand (read-only, by the owner). The reading is a dated
  row of § 4 quoting both questions, the owner's answers and the verdict: fired when either answer is
  yes. Prevention against a build older than this step is not what is falsified: the scope's first limit
  states it cannot be.
- **Landed.** Built on the stage branch on 2026-12-17 and merged to `main` on 2026-12-22: the switch and its record, the writer floor and the format level, the daemon and the watcher held to the switch and ending on a code change, the two signal kinds, the repair's plan with its preview and its apply on the command line and over MCP, and the make-default control's words, which now say that the loop works only on topics switched on. The migration act on `decision-making`, which is the owner's switch of its topic, was made on 2026-12-23 (`adcb61a`, § 4). Not done: the falsifier's reading, 14 days after that act, on or after 2027-01-06. At the stage's merge the daemon was unloaded before `main` moved and loaded again on this build (§ 4, 2026-12-22): until the owner's act it idled and the overview showed the topic `off`. A daemon running a build before this one is stopped only by its unload, since this build cannot stop it, and `unattended_commits` names its commits on any `off` topic.

### Stage 3 — Generate and evaluate

#### 3.1 Deterministic floors and content candidates

- **Why.** The cheapest reliable checks should run first and always, and candidates that carry
  content must never be raced through the prompt arena.
- **Lands.** Floors as pure functions over a candidate and its base, run before the billed
  evaluation on the two kinds of candidate that carry content, `work` and `source`. Four floors:
  traceability (every new or changed claim carries a citation that resolves to a stored source),
  verbatim quote fidelity against `sources/`, structure (topic lint not worse), and source
  preservation (no cited source lost without a guillotine trial). One measure beside them: the size
  of pages over sources, and how much each changed page grew or shrank, with a page that shrinks
  sharply marked for a person's look. The gate's verdict becomes a record listing each floor. Floors
  always run and always record; whether a failed floor refuses is a switch per topic, off at
  landing and turned on by a person. A replay of the floors over a vault's history, and a suite of
  planted faults that the floors must catch in full.
- **See.** A candidate's verdict names each floor it failed. No model call, so no cost.
- **Falsifier.** Floors that refuse candidates a human audit would have accepted more than one time
  in ten. Read by the rule fixed in `.ai-state/measurements/FLOORS_FALSIFIER.md` (decision of
  2026-12-26).
- **Revised at intake, 2026-12-26.** By six answers of the owner (§ 4). Against the first wording:
  the third candidate kind is not built here, since step 2.2 brought it forward as `work`; "grounding
  of new claims" is traceability, because no check without a model shows that a source supports a
  claim, which is left to step 3.5; the size cap waits for the profile of step 5.2, and this step
  measures; a floor reports before it may refuse. Built in two parts that each land green: the
  floors, the record, the replay and the planted faults; then the gate, the switch, the refusal
  paths and the surfaces.
- **Part one, built 2026-12-28.** The four floors, the size measure and the judge, as pure functions
  over two git trees (`src/knotica/core/floors/`); `knotica improve floors replay`, which judges a
  vault's history, writes nothing and calls no model; the planted faults; the rules at version 1,
  pinned to their code by a digest; and the reference, with every known limit. No candidate is
  judged yet: the gate, the verdict's record, the switch and the surfaces are part two.
- **Between the parts.** The replay on scratch clones of the owner's vaults, after a check that no
  page links out of its vault (`td-162`); the owner's choice of what one stream of the replay is; the
  owner's audit, which is the falsifier's first reading; the size ratio's first value; and the
  shrink threshold confirmed or changed.
- **Part two, built 2026-12-30.** One gate judges work and source candidates, the floors first, on
  the result of merging the candidate in a throwaway clone; it judges again just before the merge
  when the wiki or the switch has changed. Each verdict is a record on the default branch. A failed
  floor refuses only on a topic whose switch a person turned on, and every switch is off. A
  candidate that cannot be merged is refused before it is evaluated, a refused one is kept whole,
  and a refusal whose pass was stopped is finished later without a second evaluation. The verdicts
  show in `improve floors`, `wiki_status`, `begin`, a source's submission and the dashboard. The
  accepted limits are `td-168` to `td-175`.

#### 3.2 Real arena

- **Why.** The only reactive heal knotica has does nothing by default.
- **Lands.** A model-backed mutator that reads the regressed examples and chooses to refine or to
  pivot. The eval scorer when a credential and budget allow. The winner confirmed on the canary,
  and by a fresh run against the baseline before promotion (decided at step 1.3). A
  configuration switch that also covers the daemon, which today has none (td-050).
- **See.** A regression planted in the evidence base's `query.md` heals without a human, with the
  diff and its rationale in the arena history.
- **Before the canary's silence counts.** The canary's silence counts only after it has caught a
  planted overfit: a prompt fitted to the golden set's questions on a branch, which the canary must
  flag before any race's silence is read as the falsifier's evidence. Every act on the canary is a
  person's (step 1.4) but one, decided at this step: the gate takes one look for each repair, 20
  for each frozen canary, and learns pass or fail (§ 4, 2027-01-01). Every look stays counted and
  recorded. The overfit is planted on a damaged prompt, since golden answers added to a healthy
  prompt harm nothing and leave the canary level. The canary's alarm multiple is set from the
  false-alarm rate measured in step 1.4's record before anything automatic reads the alarm.
- **Proposed, not decided.** Beside the planted overfit, a negative control: a change to the wiki
  that should move neither set, so that a firing is not read as fitting when its cause is a change
  that moves questions written from sources and questions written from pages differently.
- **Falsifier.** If model-written variants do not beat the fixed tweak over ten planted regressions,
  the mutator is not worth its cost.

#### 3.3 Budgets and adaptive depth

- **Why.** Every autonomous step bills, and nothing in the proposal's roadmap stops a runaway.
- **Lands.** Ceilings per session and per day in tokens and dollars, on top of the existing per-run
  ceilings. Spend is derived from committed eval manifests and metrics, so the ledger needs no local
  file. Adaptive depth: floors always; a scoped pre-check on the questions whose retrieval trace
  touches the changed pages plus a random sample; the full eval before a merge.
- **See.** Spend and remaining budget in the status payload, and a hard stop demonstrated.
- **Falsifier.** A scoped verdict that disagrees with the full verdict on more than one candidate in
  twenty, replayed over history.

#### 3.4 Worker seam and the headless-client worker

- **Why.** This is the step that removes the human from ingest.
- **Lands.** A `Worker` protocol in core with no model imports. The first adapter launches a
  non-interactive Claude Code session restricted to the knotica MCP tools — no shell, no web access;
  source text is fetched beforehand by `store_source` — under a spend cap, following the session
  protocol and the vault's own ingest prompt. A scripted fake worker for tests. Level L1: a content
  candidate merges only when every floor passes with margin; otherwise it is escalated. An ADR that
  states autonomous clients are sanctioned workers.
- **See.** One goal on the evidence base closed with zero human touches, and the metric of step 1.1
  dropping.
- **Remote note.** A second adapter for another agent — omp in print mode, for example — is the same
  seam.
- **Falsifier.** Worker candidates that pass the floors but that audits reject more than one time in
  ten.

#### 3.5 Rubric evaluator

- **Why.** Floors cannot judge whether an answer addresses its goal.
- **Lands.** A packaged, hashed rubric with its own fingerprint, separate from the harness
  fingerprint so existing baselines do not re-freeze. A control set of known-good and known-bad
  answers that the evaluator must sort correctly before its verdict counts. Calibration examples
  drawn from the owner's own corrected answers. A diff reviewer that starts advisory.
- **See.** Control-set accuracy, and evaluator agreement with human audits.
- **Falsifier.** A reviewer whose advisory findings do not predict audit disagreements should not be
  promoted to a gate.

#### 3.6 Scale benchmark

- **Why.** Search is a live BM25 pass with no index, and the eval grows with the golden set. Both are
  fine today; neither has a measured limit.
- **Lands.** Synthetic vaults at 100, 1,000 and 10,000 pages; latency of the read tools and of
  search; eval cost growth; and thresholds, recorded in an ADR, at which an index or hybrid retrieval
  is introduced behind the existing `SearchBackend` seam.
- **See.** A measurement report and a go or no-go on a retrieval upgrade.

#### 3.7 Sync protocol for shared vaults

- **Why.** A vault is now worked on from several machines and by several principals. A normal
  ingest commits straight to the main line, so two writers diverge, and nothing synchronizes a
  vault with its own remote.
- **Lands.** The candidate path the loop already uses on one machine, extended across machines. An
  agent finds the vault in the catalog, clones or pulls it, and works on a work-item branch. It
  pushes that branch to the vault's remote under the candidate namespace, never the main line. The
  gate, on the worker plane, takes the candidate against the latest main line and merges or
  quarantines it; a candidate that conflicts returns to its author, and nothing is resolved
  automatically except the append-only log. The gate admits a candidate by an allowlist: a merge may
  bring in only regular files at the paths knotica's own flows write, and everything else is
  refused, which replaces the list of refused shapes that step 1.3 built for one machine (td-094). On a merge, derived data is rebuilt from the new head
  and stamped with the commit it was built from, and batched session notes are uploaded under
  unique ids, so a repeated upload changes nothing. The vault's `index.md` is regenerated at merge
  rather than edited page by page. Every edit takes this path, interactive ones included; the
  deterministic floors of step 3.1 and the adaptive depth of step 3.3 keep a small edit from
  costing a full evaluation. For a vault with a remote, the push that follows a write is knotica's,
  switched on per vault by a person: a person writing on one machine no longer pushes by hand.
- **Amends.** "One git commit per mutating vault operation" holds on the work-item branch. The
  main line of a shared vault gains one rule: only the gate writes it.
- **See.** Two machines edit the same vault in the same hour, and both changes reach both machines
  through the gate with no manual merge.
- **Depends on.** Steps 2.2, 3.1 and 3.3. Until it lands, the one-writer rule of step 0.2 holds.
- **Falsifier.** Any sequence of pushes that leaves two copies with different main lines, found by
  a planted-divergence test; or interactive edits whose wait at the gate makes people bypass it.

### Stage 4 — Autonomy

#### 4.1 Autonomy levels and escalation

- **Lands.** A level per topic, L0 to L4 as in the proposal, earned from audit records and never
  assumed. Escalation rules in noise units: a criterion near its floor, judge samples that disagree,
  a retraction or deletion, a contradiction with a high-confidence page, a low-reputability source,
  any instrument change. At L2 a discovered source above the reputability floor is approved without a
  human.
- **See.** The `fill` lane running end to end at L2 on the evidence base.

#### 4.2 Sampled audits and circuit breaker

- **Lands.** A share of autonomous merges sent to the `home` inbox for review, sampled
  deterministically from the commit id so an audit is reproducible. Disagreement lowers the level.
  The rollback-rate metric.
- **See.** Audit rows; a level dropping after planted disagreements.

#### 4.3 Screener-assisted instrument review

- **Lands.** An independent screener pre-sorts golden, canary and trainset candidates; the owner
  approves batches instead of every item (open decision O-4). Auto-accepted trainset rows are tagged
  and never promoted to golden.
- **See.** The human time to grow the instrument falls while its size grows.

### Stage 5 — Memory

#### 5.1 Episodes and capture

- **Lands.** An unscored, append-only, secret-scrubbed `episodes` family: experience as it happened —
  task outcomes, corrections, session summaries. It sits behind an experience-store seam with two
  adapters: files in the vault, which is all a plain local wiki needs, and rows in the database
  tier of step 6.8. Capture is explicit (open decision O-6). The plugin gains a hook that records a
  session summary. A retention rule: episodes age out after they are distilled. The session notes
  kept since step 0.2 move into it.
- **Reproducible.** An evaluation that reads episodes reads a frozen export named by its content
  hash (rule D9).
- **See.** The sessions that build this feature land in the evidence base as raw experience.
- **Care.** Episodes can hold private text and are pushed to the vault's remote.

#### 5.2 Profiles and memory tools

- **Lands.** A `Profile` protocol with two implementations, `wiki` and `memory`: inputs, planner
  goals, rubric, dream passes, retention, hot-layer cap. Tools `remember`, `recall` and
  `hot_context`. Grading for the memory profile by replay: build memory from episodes up to a point
  in time and test it on what came after.
- **Self-improving.** The memory profile's capture and consolidation prompts live in the vault's
  prompt directory beside the wiki ones, so the arena and the gate improve them the same way, with
  replay as their instrument.
- **See.** A memory-profile topic beside the wiki one in the evidence base.

#### 5.3 Dream passes and claim status

- **Lands.** Consolidation passes, each emitting a content candidate through the gate, in this
  order: link repair, driven by lint's unresolved links; verify, which re-grounds claims against
  sources and episodes and records a status and an evidence pointer (open decision O-7); dedupe;
  promote and demote for the hot layer, verified claims only; prune. Guillotine trials for
  retractions. Source lifetime: a source declares at ingest whether it is durable or ephemeral,
  with a review date, and may name the source it supersedes. Retiring a source shrinks it in
  place, under the same citation key, to the passages pages cite, an abstract and the commit that
  holds the full text, so no citation is rewritten. A claim that rests only on ephemeral or
  superseded sources is flagged and re-grounded one at a time, never in bulk. A budgeted
  scheduler: after sessions and nightly.
- **See.** Dangling links and stale claims fixed overnight as reviewable candidates.
- **Falsifier.** Passes whose candidates the gate refuses more often than it keeps.

#### 5.4 Outer loop

- **Lands.** Reflection on gate failures proposes changes to `ingest.md` and to the topic schema,
  rebuilds on a clone and goes through the gate. L4: every such change needs the owner's approval to
  land. This is the `src/knotica/agent/` package `DESIGN.md` already lists as planned.

### Stage 6 — Remote

Runs after the local stages, except step 6.2, which is a spike worth doing early. The target design
is [§ 11](#11-remote-target).

#### 6.1 Ref-targeted transactions and the version-control port

- **Lands.** The write path restated as "commit these changes onto this ref, given this base
  commit", with the current behavior as its first adapter (the `git` binary, `flock`, a worktree).
  A conformance suite any second adapter must pass. No behavior change.
- **Amends.** The "one git commit per mutating operation, flock-guarded" invariant becomes "one
  commit per mutating operation, serialized" — by `flock` locally, by ref compare-and-swap remotely.

#### 6.2 Remote spike on Wasmer Edge

- **Why.** Several facts about the platform are unknown and decide the design of step 6.3.
- **Lands.** A time-boxed experiment, not a feature: the lean server booted on Python 3.13 on the
  platform; read tools against a snapshot; a commit and a push attempted two ways, through a forge's
  HTTP API and through a pure-Python git; a Postgres round trip with a pure-Python driver; token
  validation without `cryptography`; request timeout, memory ceiling and cold start measured.
- **See.** A measurement report and the answers to open decisions O-8 and O-14.
- **Needs.** A Wasmer account and CLI, both of which the owner has. The platform has no local
  emulator, so every run is a real deploy. May run any time after step 1.2.

#### 6.3 Edge version-control adapter

- **Lands.** The second adapter chosen in step 6.2, with compare-and-swap commits and bounded retry;
  a snapshot cache keyed by commit id, which is safe because a commit id is immutable; search through
  the pure-Python path that already exists.

#### 6.4 Stateless runtime state

- **Lands.** Confirmation tokens signed by the server and bound to the principal, the action, the
  vault and its head commit, replacing the nonce files. Ingest sessions held as remote branches
  rather than local worktrees. No use of `.knotica/locks/` on the control plane. Switching the
  default vault disabled in remote mode, where every call names its vault.

#### 6.5 Authentication and authorization

- **Lands.** The server as an OAuth 2.1 resource server: protected-resource metadata, a 401
  challenge that points to it, audience validation, no token passthrough. A second credential type
  for agents without a browser: pre-issued tokens, stored hashed, revocable. Identity mapped to a
  principal, deny by default; grants per vault and capability held in deployment configuration,
  never in the vault. Origin and host checks in place of the wildcard; rate limits per principal.
- **See.** A principal outside the allowlist receives no data; a read-only principal cannot write; an
  agent principal cannot touch the instrument.

#### 6.6 Jobs and the worker plane

- **Lands.** Every `operate` verb becomes request-then-observe in remote mode. Workers that reach the
  vault only through its git remote: the local daemon, and scheduled or dispatched CI runs on the
  vault repository. Budgets per principal.
- **See.** An eval requested by a remote agent, executed by a worker, observed through the status
  payload.

#### 6.7 Deploy and connect agents

- **Lands.** The app configuration, secrets and domain; a runbook; connections from Claude Code, omp
  and Grok Bot; the dashboard on the remote mount. One app per vault and one catalog app, because
  the platform gives each app one database. The catalog app is the hub: it opens on the control
  center of step 1.6 and lists every vault with its repository and current head. A local Obsidian
  copy stays current by pulling the vault's repository.
- **See.** A personal agent that checks the `home` inbox on a schedule and acts on it.

#### 6.8 Database tier

- **Why.** On the hosted plane a commit is several web requests, so frequent small writes are slow
  there, and search without an index reads every file. Rule D9 says what may leave git.
- **Lands.** Managed Postgres, one database per app, reached with a pure-Python driver. Three
  uses, each behind a seam with a file-backed counterpart, so a plain local vault needs none of
  them: the experience store of step 5.1; derived data — the search index and the catalog of step
  2.3 — rebuilt from git and stamped with the commit it came from; and runtime state such as jobs
  and ingest staging. Hosted writes to git are batched: one commit per ingest or consolidation,
  made by the worker plane.
- **See.** A hosted vault answers a search from its index, records an episode in milliseconds, and
  is rebuilt in full from its repository after its database is dropped — losing only episodes not
  yet distilled, which is why the paid plan and its backups start when hosted episodes do.
- **Falsifier.** If the index and the repository disagree after the planted-divergence test of
  step 3.7, derived data is not being rebuilt from the right commit.

## 11. Remote target

Researched on 2026-11-22 and revised on 2026-12-05 against first-hand evidence: the owner's two
Wasmer deployment ledgers and Wasmer's own Edge skill ([§ 13](#13-sources)). Each fact names its
ground — *run*: the owner deployed it; *skill*: Wasmer's skill file, verified by its authors
against CLI 7.2.1; *docs*: vendor documentation only. Facts marked *unverified* are settled by
step 6.2.

### Five planes

| Plane | Does | Runs on | Requires |
|---|---|---|---|
| Control | MCP tools, authorization, dashboard, catalog | Wasmer Edge, one app per vault and one catalog app; or any ASGI host | `mcp` and `pydantic`; no `git` binary; no local state outside its database |
| Data | The vaults | A git forge, private repositories | It is the source of truth and, through ref compare-and-swap, the lock |
| Database | Episodes, search index, catalog, job state | Managed Postgres, one per app | Rebuildable from git, except episodes not yet distilled (rule D9) |
| Worker | Evals, gate, arena, compile, worker sessions, dream passes | The owner's machine and CI on the vault repository | git, Python, an LLM credential |
| Agents | Reading, writing, operating | Claude, omp, Grok Bot | HTTPS and a bearer credential |

Workers and the control plane never share a filesystem. They meet only in git: candidates are
branches, results are commits. That is already an invariant — loops work on a clone and return
branches — so the remote design extends the current one rather than replacing it.

### What the platform allows

| Fact about Wasmer Edge | Ground | Consequence |
|---|---|---|
| A stateless MCP server over Streamable HTTP runs there. It must bind `0.0.0.0` on the injected port and accept the platform's host header | run | The transport needs no change; bind and host handling are deployment configuration |
| Managed Postgres and MySQL: one database per app, in a database-capable region to which the app is then pinned. Credentials arrive as five `DB_*` variables, and TLS uses a private CA | run, skill | One app per vault and one catalog app (step 6.8) |
| From Python, `pg8000` works; `psycopg-binary` crashed the instance and `asyncpg` took 17 seconds to connect | run | The database tier uses a pure-Python driver |
| Native wheels come from a platform index that lags PyPI. A rebuild under an unchanged version has changed a wheel's ABI, and `cryptography` has failed to import through `cffi` | run | Native pins on the lean path are explicit and checked on every deploy; token validation does not assume `cryptography` (O-14) |
| The Python image ships no CA certificate store | run | Outbound HTTPS carries its own certificate bundle |
| A native-extension crash surfaces as a bare HTTP 500 with no traceback or log line, and there is no local emulator | run | A health endpoint reports what is loaded; every end-to-end check is a real deploy |
| Python apps were announced as beta and no general-availability notice was found; the registry's Python is 3.13 | docs | The lean path is tested on 3.13 (rule D6) |
| There is no `git` program, and running child processes has open defects | docs | The control plane cannot shell out to git (steps 6.1, 6.3) |
| `flock` is very likely unavailable | docs | Exclusion is by ref compare-and-swap |
| Instances are stateless, stop after minutes idle and live about an hour. A warmed snapshot removes most of the cold-start cost | skill | No local state on the control plane (rule D1, step 6.4) |
| Volumes are persistent and S3-accessible, but a write reaches other instances seconds later | skill | The vault is not kept on a volume |
| Cron jobs call the app or run a command in its image, at a uniform interval of five minutes or more. A run's output is readable only through the GraphQL API | run, skill | Short maintenance runs as a job; long work runs on the worker plane (step 6.6) |
| Each deploy is a version with its own URL, and an earlier version can be reactivated | skill | A deploy is checked on its own URL before it serves, and is reversible |
| There is no built-in access control | docs | Authorization is in the app (step 6.5) |
| The Wasmer SDK runs sandboxes on the host. It cannot run on Edge and does not deploy to it | run, docs | It plays no part in hosting |
| *Unverified:* request timeout, memory ceiling, cold-start time for this server, and whether a pure-Python git or a forge commit over HTTPS works from an app | — | Step 6.2 |

The documentation page first cited for this target (`docs.wasmer.io/runtime/python/`) describes
embedding the runtime inside a Python program. Deploying Python apps is documented under
`docs.wasmer.io/edge`.

**Fallback.** Any container host with a disk runs the same server with the current adapter
unchanged. If step 6.2 shows the platform cannot carry the vault layer, only the host changes.

### Authorization

- **Standard.** The MCP specification's current revision is 2026-07-28; the SDK line knotica uses
  (`mcp` 1.x) implements 2025-11-25. That is the target for now. The 2.x SDK is reported to drop
  the `mcp.server.fastmcp` module the server is built on — knotica already bounds the dependency
  below 2 — so that migration is its own piece of work and is tracked as a risk.
- **Two ways to obtain a credential, one way to present it.** Every request carries
  `Authorization: Bearer`. Interactive users obtain a token through the authorization-code flow with
  PKCE at an external authorization server. Agents without a browser use a pre-issued token.
- **What the authorization server must support.** Client-ID metadata documents, which the
  specification now prefers, and dynamic client registration, which it deprecates but which omp and
  Grok Bot use today. Redirects for Claude's hosted clients, for loopback on any port (Claude Code,
  omp) and for Grok Bot's callback addresses, including its custom-scheme one.
- **Where the allowlist lives.** In two places: at the authorization server, so a stranger gets no
  token; and in the server, as a deny-by-default map from verified identity to principal and grants,
  resolved per call. Token scopes are an upper bound, never the check itself.
- **What an agent can never do.** Hold the `instrument` capability.

### What personal agents need

| Agent | Connects from | Credential | Design consequence |
|---|---|---|---|
| Claude Code | The user's machine | OAuth, or a static header | Either path works |
| Claude hosted clients | Anthropic's cloud | OAuth; static headers are a limited beta | The endpoint must be public |
| omp | The user's machine | OAuth with dynamic registration, or a header read from the environment | A scheduled run uses print mode and a header |
| Grok Bot | Its vendor's cloud, address ranges unpublished | OAuth with dynamic registration, a static client id and secret, or headers | The endpoint must be public; no reliance on network location; calls return within two minutes; routines can poll the `home` inbox |

Lowest common denominator: one public HTTPS Streamable HTTP endpoint, tools only, bearer
credential, short calls. Rules D5 and D7 exist because of this table.

## 12. Risks

| Risk | Mitigation |
|---|---|
| Cost. A full harness run in the source post cost about twenty times a solo run | Budgets (3.3), adaptive depth, floors before any model call |
| Goodhart. A small golden set is a narrow target | Canary (1.4), goals as coverage only, held-out growth rule (2.1) |
| Judge leniency between models of one family | Control set (3.5), audits (4.2), a different model for the evaluator where possible |
| Silent knowledge loss from pruning | Source-preservation floor (3.1), guillotine trials (5.3) |
| A wrong entry in the hot layer is carried into every session | Verified claims only, hard cap, higher audit rate for promotions |
| Prompt injection through ingested sources | The worker has no shell and no web tool; its writes are confined to a candidate branch |
| Auto-ingested web sources and licensing | Reputability floor, human approval below L2 |
| Episodes holding private text | Unscored, scrubbed, explicit capture, private remote |
| The platform cannot carry the vault layer | Early spike (6.2), container fallback |
| The 1.x SDK line ends before the remote stage ships | Keep the `mcp<2` bound; schedule the migration as its own step when 6.5 starts. The owner's two Edge servers already run the 2.x line, so the migration has a worked example |
| Unattended prompt mutation with no off switch (td-050) | The switch lands with step 3.2, before the arena is made real |
| The platform's index changes a native wheel under an unchanged version and the app stops starting | Explicit native pins, a health endpoint that reports what loaded, a new version checked on its own URL before it serves |
| Two stores with different guarantees drift apart | Rule D9; derived data stamped with its commit; the planted-divergence test of step 3.7 |
| Episodes not yet distilled exist only in the database | Backups on the paid plan, which starts when hosted episodes do; short distillation cycles |
| A shared vault's copies diverge before step 3.7 lands | One writing machine at a time, handed over by a push and a pull |
| The gate makes a small interactive edit slow or costly, and people bypass it | Floors before any model call (3.1), adaptive depth (3.3), related micro-edits judged once as a group (2.2) |

## 13. Sources

- The proposal: <https://knotica-a-self-improving-memory-core-wmed.pages.grok.bot/>
- Its sources: [The components of agent memory](https://www.anthropic.com/research/components-of-agent-memory) ·
  [Effective harnesses for long-running agents](https://www.anthropic.com/research/effective-harnesses-for-long-running-agents) ·
  [Harness design for long-running application development](https://www.anthropic.com/research/harness-design-long-running-apps) ·
  [When AI builds itself](https://www.anthropic.com/institute/recursive-self-improvement) ·
  [LLM Wiki](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f)
- MCP authorization: <https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization> ·
  <https://claude.com/docs/connectors/building/authentication> · <https://code.claude.com/docs/en/mcp>
- Wasmer Edge: <https://docs.wasmer.io/edge> ·
  <https://docs.wasmer.io/edge/learn/supported-frameworks-and-languages> ·
  <https://docs.wasmer.io/edge/learn/volumes>
- Personal agents: <https://docs.x.ai/grok-bot/computer-and-apps> · <https://omp.sh/docs/mcp>
- First-hand Wasmer evidence: the deployment ledgers (`FEEDBACK.md`) in the owner's `cv-forge` and
  `wasmer-sandbox-mcp` repositories, and Wasmer's Edge skill:
  <https://github.com/wasmerio/docs.wasmer.io/blob/main/.agents/skills/wasmer-edge/SKILL.md>
- Auto Ontology, studied on 2026-12-05 and not adopted: <https://github.com/NVIDIA/auto-ontology>
- Wasmer's own MCP server, pointed out by the owner on 2026-12-06 and not yet evaluated:
  <https://wasmer.io/wasmer/wasmer-mcp>. By its own page it inspects apps and packages and deploys
  apps (29 tools: deploy a repository, follow a build, read runtime logs, set environment variables,
  manage domains), over local stdio or authenticated remote HTTP, and can itself be hosted on
  Edge. It bears on stage 6 twice: as the way an agent operates the deployment (steps 6.2, 6.6,
  6.7), and as a worked example of a remote MCP endpoint on Edge (a bearer token on every request,
  protected-resource metadata, tool annotations marking read-only and destructive tools), which
  is evidence for step 6.5 and open decisions O-9 and O-14. Its page lists no database, volume or
  cron tool

The review and the three research reports of 2026-11-22 no longer exist. The research of
2026-12-05 — on Wasmer Edge, the Wasmer SDK, hosted reading surfaces and Auto Ontology — was
ingested into the evidence base at step 0.2 with the project's own sources above. The proposal's
four source posts and the LLM-wiki gist are in the subject vault `agentic-systems`.
