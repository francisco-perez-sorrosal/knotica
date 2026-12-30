# Self-improvement

Knotica gets better at answering questions about a topic without touching a model weight. The
system's "weights" are its **prompts** and its **schemas** — ordinary files in the vault, under git.
This page covers what the loop measures, when it acts, what it changes, and what it costs.

- [The two loops](#the-two-loops) · [The cycle](#the-cycle-observe-gate-heal) · [Why a tick did nothing](#why-a-tick-did-nothing) · [Branch namespaces](#branch-namespaces) · [Baseline policy](#baseline-policy)
- [The arena](#the-arena) · [Compile](#the-compile-flywheel) · [The scalar](#what-the-scalar-measures) · [Why a question lost marks](#why-a-question-lost-marks) · [Cadence](#cadence-throttling-and-threads) · [What bills money](#what-bills-money) · [Running the loop](#running-the-loop)

## The two loops

| Loop | Changes | Driver |
|---|---|---|
| Inner | operation prompts (`.knotica/prompts/query.md`) and the compiled query program | DSPy compile (proactive), the arena (reactive) |
| Outer | topic schemas and page structure | SIA, human-reviewed, deliberately slow |

This page covers the inner loop — what `knotica improve loop` runs. A compile produces a JSON artifact; the
arena rewrites one markdown prompt. Both land as git branches you can inspect, revert, or delete.
Four engines share the word "loop". All four heal in the arena; what differs is what one invocation
does:

| Engine | Command | One invocation |
|---|---|---|
| Foreground watcher | `knotica improve loop --topic <t>` | observe, then gate one candidate — polling every **5.0 s**, and in watch mode behind the **20.0 s** debounce |
| OS-supervised daemon | `knotica service install` | observe, then gate one candidate — supervised every **30 s**, no debounce |
| Synchronous MCP tick | `improve action=loop loop_action=run_once` | observe, then gate one candidate — once, no debounce |
| Forced MCP eval | `improve action=loop loop_action=run_eval` | observe **only**, forced past the cadence hold |

`--no-arena` is the one off switch, and it belongs to `knotica improve loop` alone; under it a regression
records `"observation regression (arena disabled)"` and stops.

## The cycle: observe, gate, heal

One tick does three things in order. Any of them can be a no-op.

A tick acts only while the vault's checkout is on its default branch. Off it (another branch, or a
detached head) the observation and the gate each decline first: they read no loop state, ask no
evaluation, write no commit and move no ref and no checkout, in every engine above, forced or not.
The answer names the branch checked out (or says the head is detached), names the default branch,
and says that checking it out resumes the loop. That one line is what each tick prints where the
loop runs unattended (the daemon's log, the watcher's output), and what `run_once`, `run_eval` and
their previews answer; no other declined tick prints anything there.

**1. Observe.** Has the default branch's *content* changed since the last observation? If so, clone
the vault at that commit, run the topic's frozen golden set against the clone, and compare the scalar
to the topic's baseline. The eval always runs on a throwaway clone — a guard refuses to start if the
clone destination resolves to the live vault root — and the loop never reverts default-branch
content. On success it fetches the clone tip onto `loop/r/<sha[:12]>` and merges it into the default
branch with a regular merge (this is how `metrics.jsonl` comes home; `--no-ff` is reserved for
compile promote), then decides. First match wins:

| Condition | Result |
|---|---|
| No baseline yet | Freeze the baseline here: `"first observation auto-froze baseline at X"` |
| The measuring instrument changed | Re-freeze here. **Not** a regression |
| `scalar > baseline` and policy is `best` | Raise the bar: `"new high-water baseline X (was Y)"` |
| `scalar >= baseline` | Pass, baseline unchanged |
| Otherwise | Regression — route to heal |

A fresh topic self-baselines on its first successful observation. There is no setup step.

**2. Gate.** Independently, the tick picks **at most one** unhandled `loop/c/*` tip and evaluates it
*at that branch's commit*. The branch name alone decides the route:
`loop/c/<topic>/source-<id8>` is a **source** candidate; `loop/c/<topic>/work-<item>.<sha12>` is
published session **work**; anything else is a **prompt** candidate.

A runner judges only its own topic's candidates. The scan passes over, unrecorded and unevaluated,
a source candidate or published work named for any topic but the runner's (its name's form carries
its topic, so one named for a topic the vault does not hold is passed over by every runner), and any
other `loop/c/<name>/...` whose `<name>` is another topic of the vault; that topic's runner judges
it. Only a candidate of another form whose name carries no topic of the vault is judged by whichever
runner reaches it, as before.

| Verdict | Prompt candidate | Source candidate |
|---|---|---|
| `scalar >= baseline` | keep: merge into default, delete the branch | keep, then stamp the linked suggestion `approved → ingested` |
| below baseline | try the arena; failing that, discard (delete the branch, default untouched) | refuse |

A refused source candidate is **renamed**, not deleted — `loop/c/<topic>/source-<id8>` becomes
`loop/x/<topic>/source-<id8>` — and a bounded diff of the top 10 regressed questions is committed to
`<topic>/.knotica/quarantine/source-<id8>.json`. The suggestion stays `approved`, so you can rework it.

Published session work (a claim that a session's `end` published, see
[Working sessions](session-protocol.md)) has a gate of its own. Like every kind, it is judged
only by its own topic's runner and only while the vault is on its default branch. Work that is not worse than the baseline is merged as one merge
commit holding every commit of the work, and its `loop/c/` name is deleted. Work is never raced in
the arena and never deleted: when it is worse, when the merge guard refuses its merge or when the
merge conflicts, it is renamed to `work/refused/<topic>/<item>.<sha12>`; when its evaluation fails,
to `work/failed/<topic>/<item>.<sha12>`. Each verdict is one record in the loop state. A session
reworks kept work by claiming the item again.

> [!IMPORTANT]
> Source candidates are never raced through the arena, on either outcome. Content dilution is not a
> prompt problem, and a prompt variant that masks a dilution is exactly the reward-hacking hazard the
> gate exists to prevent.

**3. Heal.** A regression is first classified against the eval run's manifest. If **every** regressed
question is a knowledge cause, the arena is skipped and the failures are filed as gap records
(`"regression logged as N gaps; arena skipped"`) — racing prompt variants against a page that does
not exist is futile. Knowledge-cause verdicts are persisted to the live vault regardless of route;
[gap-fill](gap-fill.md) covers the diagnose → discover → approve → ingest spine that consumes them.
Otherwise the [arena](#the-arena) runs.

## Why a tick did nothing

Most ticks are no-ops by design. Each guard returns a readable reason, in this order.

| Guard | Fires when | Default |
|---|---|---|
| Off the default branch | the vault's checkout is another branch or a detached head; both the observation and the gate decline, forced or not | — |
| Cursor unchanged | HEAD equals the last observed commit | — |
| Bookkeeping-only diff | only `log.md` / `.knotica/` state moved | — |
| Ingest hold | an ingest session is active | stale after **600 s** |
| Quiet window | HEAD is not yet stable (watch mode only) | **20.0 s** |
| Failure retry hold | re-attempting the same content that just failed | **60 s**, or **3600 s** if blocked |
| Cadence hold | `eval_min_interval_hours` has not elapsed, or the clock sits outside `eval_window` | **0.0** and unset (both off) |

The bookkeeping filter is precise. `log.md` never counts. Anything under a `.knotica/` path segment
never counts — **except** `.knotica/prompts/`, which does, because a human prompt edit deserves a
fresh observation. Only the `page` and `source` families are scored, so hand-authoring a personal
note in `notes/` can never wake the loop or bill an eval (see [notes](notes.md)). An unclassifiable
path, or an unknown base commit from rewritten history, counts as content.

The quiet window is a debounce: a burst of commits — a multi-page ingest, a batch of edits —
coalesces into one eval at its natural boundary, and any change to HEAD restarts the 20-second timer;
`--once` forces it to `0.0`. The two retry floors key on the error's own contract: **60 s** for a
transient failure, **3600 s** when the error reports itself non-retryable (no frozen golden set, no
credential). If a blocked topic sits idle for an hour, that is why. Both are independent of cadence,
and both pace the **unattended** watcher only: `improve action=loop loop_action=run_eval`'s confirmed leg clears them,
because the remedy for a blocked topic — freezing a golden set — is a `.knotica/` write that the
content-change check ignores by design, so no correct action would otherwise clear the floor before
it expired.

## Branch namespaces

Everything in flight is a branch. The set is declared once, in
[`branch_namespaces.py`](../src/knotica/core/branch_namespaces.py).

| Prefix | Created by | Means | Pruned by |
|---|---|---|---|
| `loop/c/` | a source-ingest publish, a session's `end` publishing a claim, or any external producer | a proposed change awaiting the gate | deleted on keep and on discard; **renamed** to `loop/x/` on source refusal, and to `work/refused/` or `work/failed/` when session work is kept |
| `loop/r/` | every observation merge and every keep | audit pointer at the eval clone tip, carrying the metrics commit | newest 5, **merged pointers only** — an unmerged pointer is evidence of an interrupted run and is left alone |
| `loop/x/` | a source-gate refusal | a refused source candidate, kept as audit trail, invisible to the gate scan | five per topic, not counting a source refused only because its evaluation failed (kept, never pruned) |
| `loop/wip/` | an ingest session opening, on a private worktree | work in progress, invisible to the gate | renamed to its `loop/c/` name at publish; idle sessions swept after **24 h** |
| `work/claim/<topic>/` | a session's claim, on a private worktree | a work item a session holds, invisible to the gate and to every loop scan | renamed to its `loop/c/` name when `end` publishes it, deleted when it is published holding no commit; **never** pruned |
| `work/refused/<topic>/`, `work/failed/<topic>/` | the gate, keeping session work it did not merge | work awaiting rework, invisible to every loop scan | **never** pruned |
| `compile/<topic>/` | `improve action=compile compile_action=run` | a compile artifact awaiting human promotion | **never** auto-pruned |

`compile/*` is the one namespace that accumulates. Clear it with `improve action=branches branches_action=delete`, which
refuses the default branch and the checked-out HEAD.

## Baseline policy

The baseline is the frozen scalar the gate defends, stored per topic in
`<topic>/.knotica/loop-state.json`. It is **`latest` by default**.

| Policy | Behavior |
|---|---|
| `latest` | The baseline tracks reality. It moves on exactly two events: the first-observation auto-freeze, and an instrument-change re-freeze. A better observation does **not** raise it |
| `best` | High-water mark. Any observation with `scalar > baseline` raises the bar to that scalar |

`improve action=loop loop_action=rebaseline mode=best` re-picks the high-water mark from metrics history — but **refuses
to freeze a bar above the newest measurement** on the current instrument: such a bar fails every
candidate and arena variant by construction (the `baseline_unreachable` state `wiki_status` reports
and the Home attention inbox surfaces as a blocked row). The refusal names both scalars and points
at `mode=latest`. **`improve action=loop loop_action=set_baseline` shares that refusal** — a manual
freeze jams the queue exactly as a `mode=best` re-pick does, and the guard is skipped honestly when
the topic has no same-instrument history to compare against. `set_baseline` also records the
*current* instrument on the frozen baseline rather than leaving it null; a null would silently
disarm both guards keyed on it (the gate's mismatch branch and the first-observation re-freeze).
Drift *after* a legitimate freeze still requires a human rebaseline — lowering the
bar forgives a regression, so it is never automatic. No aspirational-bar override exists (`dec-109`).

An **instrument change** means the harness fingerprint rotated. That fingerprint hashes the judge
prompt, the judge and worker model snapshots, how many samples the judge draws, the scalar formula
version, and a runner config hash folding the installed `dspy` version and the failure score — so a
judge-prompt edit, a model rotation, another sample count, a formula bump, a `dspy` upgrade, or a
`failure_score` change all rotate it. Thread count
is deliberately excluded; changing `--eval-threads` never invalidates a baseline.

The judge's **output budget** is deliberately outside that hash. A ceiling bounds how long a
response may be; it does not change what the judge writes within the bound, so raising it leaves
every score it ever produced still comparable. That matters because the budget was raised (512 →
2048) after real runs aborted on truncated judge responses — folding it in would have retired every
baseline in every topic for a change that alters no score.

**The candidate gate is the fourth reader of that mismatch, and the only one that merges branches.**
When a candidate's `harness_version` differs from the one the baseline was frozen under, the gate
neither merges nor reverts: it records the measurement, marks the candidate processed so the refusal
costs one eval rather than one per tick, and names the way out —
`improve action=loop loop_action=rebaseline mode=latest`, then re-submit. It is a returned result,
not an exception, because the condition persists until a human re-freezes and raising it every tick
would kill an unattended watcher. A formula bump that merely rescaled the ruler must not read as the
candidate having got better or worse.

On the first observation under a new instrument the old baseline is discarded and the new scalar
becomes the baseline. That auto-refreeze is **by definition not a regression**, so no arena race
fires: cross-instrument scalars are incomparable, and pretending otherwise would manufacture a false
alarm on every model rotation. For the same reason the [dashboard](dashboard.md) reads `unknown` —
not `fail` — when the last eval's harness version differs from the baseline's, or when no baseline
exists.

Three operator levers, none of which runs an eval:

| Lever | CLI | MCP |
|---|---|---|
| Switch policy | `knotica improve loop --baseline-policy latest\|best` | `improve action=loop loop_action=baseline_policy policy=…` |
| Re-freeze from history | `knotica improve loop --rebaseline best\|latest` | `improve action=loop loop_action=rebaseline mode=…` (default `best`) |
| Adopt HEAD as observed | `knotica improve loop --mark-observed` | — |

`--rebaseline` re-freezes from `metrics.jsonl`, restricted to records sharing the *newest* record's
harness version, and raises if the topic has no metrics history. `--mark-observed` is the recovery
escape hatch — advance the cursor, set stage `idle`, evaluate nothing — for an observation that was
interrupted and reconciled by hand.

## The arena

The reactive heal: when a prompt-recoverable regression lands, the arena races variants of the
topic's `query.md` and promotes a winner.

| Question | Answer |
|---|---|
| What races | Four bodies by default, derived from the topic's resolved `query.md`; override with `--arena-variants <JSON file>` (`[{id,label,body},…]`) |
| How variants are made | The shipped mutator appends a fixed text tweak, deterministically, with no model call |
| How a winner is picked | Highest score wins, and "clears" means meeting or beating the topic's eval baseline — but only if the scorer's scalars can be ranked against that baseline at all. See **Which scorer, and whether it can be compared** below |
| What lands | The winning body, written to `<topic>/.knotica/prompts/query.md` in its own commit — the only thing the arena mutates. It never touches page content |
| Where to look | `<topic>/.knotica/arena-state.json` (stages `idle`, `racing`, `promoting`, `completed`, `reverted`, `aborted`; variant statuses `pending`, `scored`, `winner`, `lost`) and the append-only `arena-history.jsonl`, via `improve action=arena arena_action=status\|history` (`limit` defaults to 20). Each race and each variant also records `scorer_id`, `n_examples` and `golden_manifest_sha` |

After healing a failed gate candidate the wound `loop/c/*` branch is deleted, win or lose. After
healing an observation regression nothing is reverted — default-branch content is human-owned.

### Which scorer, and whether it can be compared

`[loop] arena_scorer` picks between two, and the difference is not a matter of accuracy — it is
whether the comparison the arena makes is meaningful at all.

| | `heuristic` (default) | `eval` |
|---|---|---|
| What it measures | Keyword matches in the prompt text. No model call, so it does not bill | The real golden-set harness, with only the `query.md` body swapped |
| Comparable to the gate baseline? | **No.** Different scale entirely | **Yes.** Same golden set, same judge, same scalar formula |
| What a race does | **Aborts** before scoring, stage `aborted`, with the reason on the record | Races normally |
| Cost | Free | One full eval **per variant** |

The default is deliberately inert. Ranking a keyword count against an eval-derived bar is not a
close contest, it is a category error — and it produced a real one: a race in which four variants
scored 0.79/0.80/0.81/0.82 was reverted for failing to clear a 0.9548 baseline, on a topic whose own
corpus scored 0.6562 on the same golden set. Every variant had beaten the live corpus. Nothing on
the record said which scorer ran, and `reverted` is also what a fair race nobody won looks like.

So the arena now refuses that comparison rather than losing it, and `aborted` is a distinct stage
from `reverted` for exactly that reason. Races recorded before this carry no `scorer_id` and are
reported `unverified: true` — they cannot be re-interpreted after the fact.

Switching to `eval` makes a win mean something and makes a race cost money; see
[configuration](configuration.md#arena_scorer-what-a-prompt-race-actually-measures).

## The compile flywheel

The proactive half: DSPy optimizes the query program against the topic's curated trainset. A compile
**refuses** unless all three gates hold.

| Gate | Threshold |
|---|---|
| `doctor --quick` reports no `FAIL`, and the vault worktree is clean | — |
| Query-style train examples in `qa.jsonl` | **≥ 30** |
| Records in the frozen golden set | **≥ 20** |

"Query-style" is exact: a `qa.jsonl` record whose verdict is `good` or `corrected` and whose query
does not start with `ingest `. Ingest curations do not count toward the 30.

Compile then clones, optimizes on the clone, post-evaluates, and branches. The optimizer tries
`MIPROv2(auto="light")`; **any** exception falls back to a bootstrap path, which is a valid route
rather than a failure. Bootstrap takes the topic's resolved `query.md` verbatim as the instructions —
the vault stays the single source of truth for prompt text — and attaches up to **8** few-shot demos
distilled from the trainset, preferring human-curated records over cold-start seeds. The fallback is
never silent: the artifact records `optimizer="bootstrap"` plus a `fallback_reason` naming the
exception. The post-eval gate then requires the compiled program to **strictly beat** the baseline; a
tie fails with `compiled_not_better`, and with no LLM client the compile refuses rather than
fabricating scores.

Compile produces `<topic>/.knotica/compiled/query_v1.json` and a manifest on branch
`compile/<topic>/<clone-head[:12]>`. **It never merges for you.** `improve action=compile compile_action=promote` requires
that `branch` and defaults to `mode=dry-run`, which returns a plan; `mode=apply` takes the vault
lock, merges `--no-ff`, resolves conflicts on two known audit paths only (anything else aborts the
merge), and appends a compile metrics record so the promoted scalar shows on the loop chart. The
next `query` call then uses the compiled engine automatically — no second tool name, no engine field
in the envelope.

## What the scalar measures

Every eval produces one number in `[0,1]`, composed rather than measured. Per example:

```text
quality = clamp01( 0.7 * qa_accuracy + 0.3 * citation_validity )
```

`qa_accuracy` is the judge: a reference-based grader on `claude-sonnet-5` by default — overridable per
install via `[models].judge`, which rotates the harness fingerprint — drawn **3 times**
and scored by the **median** (the count is odd so the median is a real drawn sample; Sonnet 5 rejects
the `temperature` argument, so the samples are not temperature-pinned and the median is the
mitigation). `citation_validity` is deterministic with no model — if the golden reference carries
citations and the candidate cites nothing, that leg is `0.0`, not a vacuous `1.0`. Across the run
(`lint_violations` counts only findings attributable to the scored topic — its directory plus its
`sources/<topic>/` — never vault-level findings like `log.md` or the root schema — by the same
attribution rule `wiki_status` buckets with; the formula is at version 3, since lint stopped taking a
word in code, or one that holds no year, for a citation key):

```text
lint_cleanliness = max(0, 1 - lint_violations / max(1, n_content_pages))
Q                = 0.85 * mean(quality) + 0.15 * lint_cleanliness
cost_factor      = clamp01( 1 - 0.3 * max(0, (T - T_target) / T_target) )
scalar           = clamp01( Q * cost_factor )
```

`T` is the median per-example total tokens for the run. `T_target` is computed on the topic's first
eval as `1.3 * T` and **frozen** into `<topic>/.knotica/eval.toml`, read back unchanged forever
after. The penalty is a hinge — under budget costs nothing — and multiplies rather than adds, so a
terse degenerate answer earns no bonus and a cheap low-quality answer cannot buy score.

Each run appends one line to `<topic>/.knotica/metrics.jsonl` — the scalar, its components, the
harness version, the example count, a `corpus_ref` of the form `git:<sha>` — pointing at
`<topic>/.knotica/eval-runs/gen-<N>/manifest.json`, which holds what the frozen record cannot: the
dataset hash, the weights actually used, exact token usage by model snapshot, `cost_usd`, the auth
mode, separate runner and judge cache hit rates, and per-example detail. One behavior surprises
people: an example whose prediction lacks usage accounting is an *instrument* failure — a malformed
runner response, an unparseable judge score — and the run **aborts loudly** rather than diluting the
scalar with a silent `0.0`.

## Why a question lost marks

The scalar says how much a topic lost; the diagnostic says where. For each golden question of a recorded evaluation (a **generation**) it tells whether the question lost marks and, if it did, at which of three places it failed: the page it needed was not in the vault when the evaluation ran, the page was there and search did not bring it, or search brought it and the answer was still wrong. It is computed at each call from the stored manifests, the golden set and the vault's history. It stores nothing, calls no model and bills nothing; a principal of any kind may read it. Every field, flag, default and limit is in the [reference](reference.md#why-a-question-lost-marks-improve-diagnose-and-diagnostics_read); this section says what it means and how to read it.

**What it reports.** For a generation: how many questions it held, its `recall` and `mean_reciprocal_rank`, how many questions lost marks (`lost_marks`), how many lost them for each of four causes (`causes`) and each cause's share of the lost marks (`shares`), and how many questions missed a cited page and cost nothing (`missed_without_loss`). For one generation asked for by number, a row per question: the pages its golden answer cites, the ones among them that did not exist at the generation's commit, the pages the answer retrieved (its trace), `recall`, `rank`, the two grades and the outcome. A generation whose evidence cannot be read is listed as **skipped** with one reason, and the topic's other generations are diagnosed all the same.

**Judged at the commit it ran at.** The pages and the golden set are read from the vault's history at the commit the generation's manifest names, never as they stand at the call. A page ingested after an evaluation never rewrites that evaluation's cause.

**What "existed at the commit" means.** A cited page existed when the commit's tree held, at exactly the page's path, a file, a symbolic link (the link itself, never followed) or a folder, compared byte for byte with its letter case and Unicode form as written. Nothing there, a submodule, or a path beyond a folder that is a link is absence. The answer comes from git, so it is the same on every machine.

### How an outcome is decided

A question *lost marks* when its `qa_accuracy` or its `citation_validity` is below `1`, however slightly. Each question gets the first outcome that applies, in this order:

| Order | Outcome | When |
|---|---|---|
| 1 | `full_marks` | Full marks and a `recall` of `1` or null. |
| 2 | `missed_without_loss` | Full marks and a `recall` below `1`: a cited page was missed and it cost nothing. Never counted as a failure. |
| 3 | `unclassified` | Lost marks and a null `recall`: the question cites no page, or its `id` has no golden record. |
| 4 | `knowledge_absent` | Lost marks and none of its cited pages existed at the generation's commit. |
| 5 | `synthesis_wrong` | Lost marks and at least one cited page is in its trace. |
| 6 | `not_retrieved` | Lost marks, at least one cited page existed at the commit, and none is in its trace. |

The last four are the **causes**. "Retrieved" means *at least one* cited page is in the trace, the loop classifier's own rule, so a question that lost marks and found one of its two cited pages is `synthesis_wrong`, its `recall` of `0.5` showing the partial miss.

**It never contradicts the loop's fault classifier.** The classifier (see [gap-fill](gap-fill.md#p1--diagnose)) keeps five classes for the questions that regressed; each class maps to one cause, and the map has no inverse:

| Classifier class | Cause |
|---|---|
| `genuine_gap` | `knowledge_absent` |
| `retrieval_fault` | `not_retrieved` |
| `dilution` | `not_retrieved` |
| `generation_fault` | `synthesis_wrong` |
| `unclassified` | `unclassified` |

So `not_retrieved` includes `dilution`, a cited page pushed out of the trace by newer pages, which the loop files as a gap. The cause says where the question failed; it does not say what the loop does about it. The conditions under which the agreement is guaranteed, and the skip reasons, are in the [reference](reference.md#why-a-question-lost-marks-improve-diagnose-and-diagnostics_read). The classifier itself is unchanged.

**Where the agreement stops.** The agreement is claimed only where each cited name is the exact name of a regular file at the commit or matches no entry at all. The two readers ask different things: the diagnostic asks git for the exact path, while the classifier asks the filesystem of its clone, which on macOS's default filesystem folds letter case and Unicode form and follows symbolic links. For a cited name that matches a file only up to case or form, or that is or lies beyond a link, the classifier can find a page the diagnostic calls absent, or the reverse, and the two can name different causes. The classifier's own answer there depends on the machine it runs on; the diagnostic's does not.

### Recall and reciprocal rank

A question's **cited pages** are the distinct pages its golden record cites. Its **trace** is the pages the answer retrieved, as the manifest stored them.

- **`recall`** is the share of the cited pages found anywhere in the trace, from `0` to `1`; null when the question cites no page.
- **`rank`** is the 1-based position in the trace of the first cited page found; null when none was found or none is cited. **Reciprocal rank** is `1` over the rank, `0` when the question cites pages and none is in the trace, null when it cites none.
- A generation's `recall` and `mean_reciprocal_rank` are the means of these over the questions whose `recall` is not null; null when there is no such question.

Both come from lexical search with no model, so unlike a grade they do not carry the judge's noise.

**Why there is no recall at 4 and at 5.** Every stored trace holds three concept pages followed by two stored sources, and golden answers cite concept pages only. A cited page can therefore be at position 1, 2 or 3 or absent; recall at 4 and at 5 cannot differ from recall at 3, and the diagnostic reports one `recall`, over the whole trace. For the same reason **precision** (the share of the trace that is relevant) is not defined and not reported. `k` is the length of the recorded trace; no caller sets it.

### How to read the shares

- **A one-question move is noise.** About a fifth of the questions change score between two runs of an unchanged topic, so a question can move between `full_marks` and a cause with nothing changed in the vault. A share is a count divided by `lost_marks`: with four lost questions each is 25%, so one question moving moves a share by 25 points. Read the counts (`causes`, `lost_marks` out of `questions`) beside the shares, and trust a change that is larger than a question or two, or that repeats.
- **Shares have no value when nothing was lost.** A generation with no lost marks has `shares` null, and the card writes "no lost marks" in their place. The command's tables show counts, not shares; `--json` carries the shares.
- **Recall moves for another reason.** It reads the trace, not the grades, so a change in `recall` between generations is a change in what search returned. `harness_version` does not include `k`, the split of the trace between pages and sources, or how a question is reduced to a search, and the manifest does not record `k`; a change to retrieval can move `recall` with no mark in the data.
- **A golden set that changed is marked.** A diagnosed generation whose `dataset_sha256` differs from that of the nearest diagnosed generation before it was scored on other questions, so the two rows are not one series: the command's table marks it with `*`, and the card writes `new golden set` beside its number and draws a dashed line above the row. A skipped generation holds no digest, so it neither marks nor resets the comparison, and the first diagnosed generation is never marked. Read a step across a mark as a change of test, not of the topic.
- **One generation is one point.** A topic with a single generation has no trend.
- **`knowledge_absent` sees only the pages the golden record cites.** Knowledge on a page the record does not cite is invisible to it.

### Three ways to read it

All three give the same answer; they differ in how much of it they show.

| Surface | What it shows | Default |
|---|---|---|
| `improve action=diagnostics_read topic=NAME` | The answer as one object: `topic`, `has_more` and `generations`. | The newest `100` generations, oldest first, each as a summary; `generation=N` reads one with its rows. |
| `knotica improve diagnose --topic NAME` | A table of generations, or with `--generation N` a table of that generation's questions; `--json` prints the object. | The window of the newest `100`; `--limit N` (1 to 100) sizes it, and not together with `--generation`. |
| The card `Lost marks by cause` in the dashboard's [Observe stage](dashboard.md#improve) | One row per generation of the default window, with the shares as a bar and as percentages. | The newest `100` generations; no control changes it. |

### A worked reading

An invented topic with two recorded generations, recorded by the test suite's own helpers, not read from any vault. The window first (`knotica improve diagnose --topic my-topic`):

```text
knotica improve diagnose    topic: my-topic

   gen  questions  recall    mrr  lost  absent  not-ret  synth  unclass  missed
     1          2   0.500  0.500     1       0        1      0        0       0
     2*         6   0.500  0.600     4       1        1      1        1       1

  * scored on a different golden set than the diagnosed generation above it.
```

The `*` on generation 2 says its golden set is not generation 1's, and it holds 6 questions against 2: the two rows are different tests. Generation 1 lost one question of two, for `not_retrieved`. Then generation 2 in detail (`--generation 2`):

```text
  questions 6   lost 4   missed_without_loss 1
  recall 0.500   mrr 0.600   k 2
  knowledge_absent 1  not_retrieved 1  synthesis_wrong 1  unclassified 1

  id                       recall  rank     qa   cite  outcome
  q-retries                 1.000     1  1.000  1.000  full_marks
  q-both-pages              0.500     1  1.000  1.000  missed_without_loss
  q-backoff                 0.000     -  0.500  1.000  not_retrieved
  q-escalation              0.000     -  0.000  1.000  knowledge_absent
  q-ordering                1.000     1  1.000  0.000  synthesis_wrong
  q-glossary                    -     -  0.500  1.000  unclassified
```

(The two lines naming the commit and the golden set's digest are left out. `k` is 2 here because this invented example stores two-page traces; a stored trace holds five.)

- `q-retries` kept full marks and found its page: `full_marks`.
- `q-both-pages` cites two pages and found one, so its `recall` is `0.500`, but it kept full marks: `missed_without_loss`. It is in `missed`, not in `lost`.
- `q-backoff` lost marks on the answer, its cited page existed at the commit and is not in the trace: `not_retrieved`.
- `q-escalation` lost marks and its cited page did not exist at the commit: `knowledge_absent`.
- `q-ordering` retrieved its page, its answer was graded right and its citations wrong: `synthesis_wrong`. The `qa` and `cite` columns tell this from a wrong answer.
- `q-glossary` cites no page, so its `recall` has no value: `unclassified`.

The four lost questions give `lost 4` and one of each cause, so each share is 25%, which here is one question each and says nothing about a trend. The generation's `recall` of `0.500` is the mean of `1`, `0.5`, `0`, `0` and `1` over the five questions that cite a page (`q-glossary` has no recall and is left out), and its `mrr` of `0.600` is the mean of `1`, `1`, `0`, `0` and `1` over the same five.

## Measuring the noise

The scalar of one run is a reading with noise: two runs of the same topic at the same commit do not return the same number. `knotica improve eval --topic NAME --repeats K` measures how much, so a later comparison can know what a difference of a few hundredths is worth. The flags, the preview and the exit statuses are in the [reference](reference.md#measuring-the-noise-improve-eval---repeats).

**What a repeat run records.** It evaluates the topic K times, each repeat **cold** (a cache of its own that starts empty, never the shared one) at the one commit it names, and keeps every question's grades and answer text in every repeat. Two or more kept repeats become **one record** at `<topic>/.knotica/noise/<measurement_id>.json`, committed once as the operation `noise-record`. The spread of the scalar, its per-question flip rates and variance shares are computed from those kept scores, so each number in the record can be recomputed from it. A record is written once and never rewritten; a run with fewer than two kept repeats records nothing, because one repeat has no spread.

**What it never touches.** The run writes no line of `metrics.jsonl` and no eval-run manifest, and it never writes the loop's state: no baseline is frozen, raised or replaced, no policy changes, and no gate or observation pass reads a repeat as an evaluation. Its clones are discarded as each repeat ends, and nothing is cached on disk or carried between repeats. Without `--confirm-usd` it makes no request to a model and writes nothing at all.

**What it costs.** Each repeat is one full evaluation, billed at the packaged list prices of [What bills money](#what-bills-money). The preview prices the run before it starts, and the run starts no repeat that would take its spend past the amount confirmed; a confirmed run bills the credential in use.

## The band and the one decision

A measurement tells you how much the scalar moves; the **band** is that movement put to work. A person puts one or more [recorded measurements](reference.md#putting-the-measurements-into-use-improve-loop---adopt-band) into use as the topic's band (`improve loop --adopt-band ID [ID ...]`, or `loop_action=adopt_band` over MCP), and from then on every comparison of that topic's scalar with a baseline asks how far apart the two are **in standard errors**, not whether one number is bigger.

**Putting a band into use, and out of use.** The act pools the named measurements as one (the spread is recomputed from the kept repeats, never read from a record's summary), needs at least `5` repeats in all and a spread above zero, and refuses measurements taken at different commits, under different instruments or against another golden set than the one in force. It stores the band with its three multiples in `loop-state.json` in one commit, the operation `band-adopt`. It is a person's act (class `instrument`): an agent, a gate or the loop can measure the noise but never decide how strict the gate is. With `--baseline-from mean` it also sets the baseline to the mean of the pooled repeats (`baseline_runs` becomes the number of repeats); with the default `keep` the baseline stays as it is. Naming the single id `none` takes the band and its multiples out of use in the same way, leaving the baseline and its policy as stored. The fields a report shows, and what "±" means, are in the [reference](reference.md#the-scalar-with-its-band).

**The one decision.** Every comparison goes through `core/comparison.py::decide`, which answers `better`, `worse` or `within_noise`. The standard error of a comparison is `SE = σ × √(1/a + 1/b)`, where σ is the band and `a` and `b` are the runs the reading and the reference each average (a reading is one run; a baseline set by hand is one run, a mean put into use is the number of pooled repeats). A reading is `better` when it exceeds the reference by more than the better multiple times SE, `worse` when it falls short by more than the worse multiple times SE, and `within_noise` otherwise; a difference exactly on a threshold is `within_noise`. A reading or reference that is not a finite number is always `worse`. With no band in use the SE is zero and the answer is the sign of the difference, so a topic nobody put a band into use for behaves as it did before.

A band is **in use** only while it rests on the topic's golden set and instrument: when the golden set in force differs from the band's, or the baseline is re-frozen under another instrument, the band reads `stale`, is not applied, and every comparison is decided as with no band.

The decision has fourteen members, a closed set declared as data in `core/comparison.py` (`Member`, `MEMBER_RULES`); a test fails the build when knotica's own source compares a scalar with a baseline anywhere else.

| Member | What it decides | Passes, fires or flags on | Multiple |
|---|---|---|---|
| `loop_verdict` | the loop's observation: the pass holds, or regressed | holds on `better` or `within_noise` | alarm |
| `high_water_raise` | the raise of the baseline under the policy `best` | raises on `better` | alarm |
| `status_gate` | the `state` of `gate` | `pass` on `better` or `within_noise` | alarm for `worse`, better for `better` |
| `unreachable_baseline_finding` | the `baseline_unreachable` finding | fires on `worse` | worse |
| `unreachable_baseline_refusal` | the refusal to freeze a baseline above the newest reading | refuses on `worse` | worse |
| `source_candidate_gate` | a source candidate merged, or refused and quarantined | passes on `better` or `within_noise` | worse |
| `prompt_candidate_gate` | a prompt candidate kept, or raced or discarded | passes on `better` or `within_noise` | worse |
| `compile_acceptance` | `compiled_not_better` | accepted on `better` | better; never a band |
| `arena_clearance` | the arena's best variant becoming `winner` | clears on `better` | better |
| `scoreboard_beats_baseline` | a scoreboard row's `beats_baseline` and the `promotable` that needs it | true on `better` | better; never a band on a compile row |
| `scoreboard_compile_against_baseline` | a compile row against the baseline | `ready-to-promote` only on `better` | better; never a band |
| `scoreboard_compile_against_before` | a compile row against its score before | `ready-to-promote` only on `better` | better; never a band |
| `canary_alarm_canary` | the canary side of the canary's alarm: a look's scalar against the canary's baseline, under the canary's band | fires on `worse` | alarm |
| `canary_alarm_main` | the main side of the same alarm: the paired main reading's answer quality against the main baseline's, under the main band | holds on `better` or `within_noise` | alarm for `worse`, better for `better` |

A compile's scores are a word-overlap score on at most 20 golden questions, not the topic's evaluation scalar, so no band applies to them. The one outcome that differs with no band is the arena: `arena_clearance` now passes only `better`, so a best variant exactly equal to its baseline no longer clears.

**The multiples, and what they cost in false alarms.** Each is a number from `0` to `10`, stored with the band and changed only by the act that puts a band into use: `better` `2`, `worse` `2`, `alarm` `3`. The alarm is the margin of the comparisons made on every pass, where false alarms add up, so it is the wider one. Under the policy `latest` and a normal approximation, on an unchanged topic:

| Multiple | A false `worse` (or `better`) in one comparison | At least one false alarm over 15 evaluations | Over 50 |
|---|---|---|---|
| `2` | 2.28% | 29% | — |
| `3` | 0.135% | 2.0% | 6.5% |

Under the policy `best` the raise installs a selected one-run reading, so a false raise followed by false alarms is more likely: over 50 passes a false `worse` reaches 5.8% from a one-run baseline and 11.2% from a mean of 10 (simulated). That is a stated limit, and `latest` is the default policy. A wider multiple buys fewer false alarms and misses more real drops: with σ = 0.0041 on 21 questions and a one-run baseline, a true drop of 0.01 passes as not worse 61% of the time at multiple 2 and 90% at multiple 3, and a drop of 0.02 passes 7.4% and 33% of the time (an illustration, not a measurement of any topic).

**td-086 is closed.** A pass reads its state, evaluates for minutes and writes the outcome; a baseline a person set meanwhile used to be replaceable by that stale pass. Now the pass, and a candidate's gate, re-read the stored baseline inside the vault's lock after evaluating and decide against it; when the stored baseline (value, instrument, golden set or `baseline_runs`) is not the one read before evaluating, the pass writes no baseline of its own, whatever its reading, and whatever follows a verdict (the gap redirect, the arena race, a failed stage) uses the baseline the verdict was decided against. A write of the loop's own state that carries no reading keeps the baseline stored at the moment it commits, and none changes the baseline's policy, the band or its multiples. A merge into the default branch, a promote included, is refused when what it would commit changes a topic's `loop-state.json`, a measurement record or its frozen golden set (`golden.jsonl` or `MANIFEST.json` in `.knotica/datasets/`), naming the file and leaving nothing merged; so is one that would leave a link (a symbolic link or a git submodule) at the vault's top level, at a topic's `.knotica` folder or anywhere under it, anywhere under the vault's own `.knotica` folder (where knotica writes its activity journal, markers and nonces directly), or a file where `.knotica`, `.knotica/noise` or `.knotica/datasets` belongs, because knotica reads the records through those folders and would follow the link to a forged copy. So is one that adds, changes or deletes one of git's own control files (`.gitattributes`, `.gitignore` or `.gitmodules`, anywhere in the vault): they change how git reads, writes and tracks every other file, and a merged attribute could re-encode the loop state at its next write and leave the band unreadable, so no merge brings one in; they are written on the default branch directly, by a person's own commit, by the scaffold and the migration that install the template's, and by the loop's own repair of the log's `merge=union` rule in `.gitattributes`. A merged golden set would make the band in use stale, taking it out of use with no person's act; so a golden set reaches the default branch only by a person's freeze, and those records only by their own writers. The guard judges what the merge itself would commit, whatever the branch's history: a branch that merged the default branch and then put a record back as it was before a person's act is refused, though seen from one of its fork points it changed nothing, and a conflicted merge that would bring a record in is aborted rather than left for a promote to resolve. What the default branch wrote after a branch forked never counts against it: a branch that changes the golden set and changes it back, or that forked before a person froze a new one, still merges. A link among a topic's pages, the review's staging files, the training set (`qa.jsonl`) and a compile's `compiled/MANIFEST.json` still merge; a page link pointing at a record stays harmless because knotica never writes or deletes through a link (see [the vault's write refusals](reference.md#symbolic-links-inside-a-vault)).

**What the band does not cover.**

- **A band measured cold is applied to warm comparisons.** The repeats are cold; the loop's evaluations share a cache and move less, so the band is cautious at the members that need `better` and lenient at the ones that pass on `within_noise`.
- **Selection in the arena.** The best of several variants is the maximum of noisy readings, with an upward bias of about one σ for the best of four. At multiple 2 the best of four equal variants clears the baseline in 7.2% of races (simulated), against 80% under today's zero margin. The same bias is in `rebaseline mode=best`, which still picks the highest reading; the remedy is a mean put into use. A confirming run is a later step of the roadmap.
- **Per-question comparisons stay at zero margin** (`td-087`). Whether one question's score changed uses no band; its research gives a sound rule for the scalar and none for a single question.
- **A band reads stale when the golden set changes**, and from then on nothing is applied until a person measures again and puts the new measurement into use. It never carries a margin to new questions.
- **What a band is not.** It says nothing about other questions than the golden set's, about a scalar far from the level measured (the variance shrinks near the ceiling of `1.0`), or about a day-to-day component when the band comes from one session.
- **An older knotica drops the band.** The loop state's schema version stays `1`, so an older knotica on another machine that rewrites `loop-state.json` ignores and loses the band; the topic then behaves as with no band, and one act puts the band back into use.

## The canary's place in the loop

A topic's **canary** is a second frozen set of questions, written from its stored sources and kept apart from its golden set ([the reference](reference.md#the-canary-a-second-frozen-exam) has the acts). **Nothing that improves the wiki, the prompts or the other sets reads it.** No loop pass, gate, arena race, compile or promotion consults it, the other sets' writers refuse its questions by comparing digests, and no unit returns its text. The loop never takes a look: **every look is a person's**, billed to that person, recorded and counted.

A look is recorded on the vault's default branch or nowhere: a look scored while another branch was checked out is billed and not recorded. Looks are counted from what is committed and read in the order of their number. A look stops asking the model once what it has spent reaches the amount confirmed or `--max-usd`, by what the requests then in flight cost (and the vendor client's own retries of them); an interrupt, or a SIGTERM or SIGHUP, ends it the same way and records it `interrupted`. The main side of the alarm is read over the topic's whole history of main evaluations, so a baseline that stays in force while the loop appends lines is still found. The acts' amounts, waits and refusals are in [the reference](reference.md#the-canary-a-second-frozen-exam).

Its one purpose is to answer a question the main scalar cannot answer about itself: when the main scalar rises, is the wiki better, or is the loop fitting the golden questions it is scored on? The canary's questions were never in front of the loop, so if the main set's answers rise or hold while the canary falls beyond its own noise, something other than better answers may be going on. **The alarm only tells a person to look**: it reads the recorded looks, fires or stays quiet, and does nothing else. It fires only when the canary's band and baseline are in use and were taken at the same commit as the main baseline, so a stretch of unarmed alarm is the normal state of a topic whose canary has not been measured at its main baseline's commit; unarmed is not an all-clear.

A canary level is not comparable with the main scalar's, and a gap between them is not evidence of anything: only each set's movement against its own baseline is compared. What the alarm may one day be allowed to do, a gate that a candidate must clear, a budget of looks, how often it may be read and where its false-alarm rate must sit before anything automatic reads it, is decided in a later step; until then it is a signal for a person.

## Cadence, throttling, and threads

The `[loop]` table in `config.toml` carries three keys. See [configuration](configuration.md).

| Key | Default | Effect |
|---|---|---|
| `eval_min_interval_hours` | `0.0` | Minimum hours between eval starts |
| `eval_window` | unset | Local-clock `"HH:MM-HH:MM"` range; an observation outside it holds |
| `eval_num_threads` | `4` | Bounded `1..8`. Only the MCP `improve action=loop loop_action=run_eval` path reads it |

Both cadence knobs are resolved once, on the shared runner construction path, so both apply to all
four engines. `eval_window` accepts a midnight wrap — `22:00-06:00` means overnight, not never.

At all defaults the cadence check short-circuits before touching either knob. When it holds, it says
which one: `"cadence held: 0.42h since last eval start < 24h interval"`, or `"cadence held: outside
eval window 22:00:00-06:00:00"`. The candidate-gate path bypasses cadence entirely and is always
eager, and `improve action=loop loop_action=run_eval` forces the observation. Forcing clears both **pacing** holds —
cadence and the retry floors — since both exist to pace the unattended watcher and `force` arrives
only from a two-phase, cost-quoted human confirm that cannot loop. The **ingest hold** and **quiet
window** still apply: those say the vault is mid-write, which no amount of human intent makes safe
to evaluate through.

Every eval resolves the `[models]` table: the watcher, the daemon, `improve action=loop loop_action=run_once`, the
candidate gate, `improve action=loop loop_action=run_eval`, and `knotica improve eval` all score with the operator's worker and
judge snapshots. The packaged defaults are `claude-haiku-4-5-20251001` (worker) and `claude-sonnet-5`
(judge). `[models].query` is a separate key naming the model behind the compiled query engine — its
packaged value is also `claude-sonnet-5`, not the Haiku worker — and it never folds into the harness
fingerprint, so editing it cannot disturb a baseline.

Worker and judge **do** fold into it. So setting either one is an instrument change: the next eval
rotates `harness_version` and auto-refreezes the baseline once, by design and not a regression. With
no `[models]` table — the default — the packaged snapshots apply and nothing rotates.

## What bills money

**Bills:**

- Any eval — the observation eval, a candidate-gate eval, `improve action=loop loop_action=run_eval`,
  `improve action=loop loop_action=run_once` with content pending, `knotica improve eval`. Roughly one worker call plus up to
  three judge samples **per golden question**, minus cache hits.
- `improve action=compile compile_action=run` — the optimization plus the baseline-vs-compiled post-eval.
- `knotica improve eval --repeats K` — K cold evaluations, a preview first and a confirmed amount to run it (see [Measuring the noise](#measuring-the-noise)).
- Golden bootstrap, trainset bootstrap, and the best-effort trainset grower that runs after a source
  candidate passes the gate.
- The opt-in gap-discovery drain (external search API), capped at **5** gaps per regression. Off by
  default; it auto-enables only when a valid discovery key is configured. An explicit `config.toml`
  `false` always wins; an explicit `true` is honored only when a key resolves, and otherwise fails
  closed to off.

**Does not bill:** the arena at its default `heuristic` scorer (under `arena_scorer = "eval"` it
bills one full eval per variant); `set_baseline`, `baseline_policy`, `rebaseline`, `mark_observed`, and
cadence reads/writes; `improve action=branches branches_action=scoreboard`, `improve action=arena arena_action=status|history`,
`improve action=compile compile_action=status`, `wiki_status`, `metrics_read`; `improve action=compile compile_action=promote` and branch deletes
(git only); a warm-cache re-run on a frozen corpus; and any tick that returns "did nothing".

Two ceilings abort a run post-hoc, before any record is committed: **5,000,000 tokens** and
**$10.00** per run. The run cannot un-spend what it spent, but it refuses to commit the record.
Override with `--max-total-tokens` and `--max-usd`. Cost comes from a packaged table:

| Snapshot | Input $/Mtok | Output $/Mtok |
|---|---|---|
| `claude-sonnet-5` (judge) | 2.00 | 10.00 |
| `claude-haiku-4-5-20251001` (worker) | 1.00 | 5.00 |

A snapshot absent from that table contributes `$0` — so a `[models]` override to a snapshot the price
map does not know zeroes the USD figure for every eval, background ones included, and the token
ceiling becomes the only live guard. Under OAuth the cost figure is notional, which the manifest's
`auth_mode` field lets you detect.

Both caches — the runner's synthesis cache and the judge's score cache — sit *above* the usage
accounting, at `<tmp>/knotica-eval-cache/<corpus_sha>/`, namespaced per corpus and never in the
vault. A warm hit makes no API call, so it contributes zero to the billed total, the ceiling, and the
cost figure, while its replayed usage still feeds the token median. That is why a warm re-run
reproduces the scalar exactly yet passes a ceiling a cold run breached.

> [!IMPORTANT]
> `improve action=loop loop_action=run_eval` and `improve action=loop loop_action=run_once` never bill on a bare call. The first call mints a
> single-use nonce with a **300-second** TTL and returns a preview — estimated cost, the nonce, the
> TTL, the holds that would decline it now (a checkout off the default branch among them), plus
> (for `run_eval` only) the worker and judge snapshots and the thread count. Only a second
> call passing that nonce as `confirm` executes. The nonce file is deleted unconditionally on read,
> so a wrong `confirm` cannot probe a live nonce, and the two actions use separate files: a nonce
> minted by one can never confirm the other.

## Running the loop

```bash
knotica improve loop --topic quantum          # watch forever; Ctrl-C exits cleanly
knotica improve loop --topic quantum --once   # one tick; exit code 1 if an acted step failed its gate
```

`--topic` is required; everything else has a default. `--once`, `--set-baseline SCALAR`, `--baseline-policy`, `--rebaseline`, `--mark-observed`, `--adopt-band` and `--autonomy` are mutually exclusive modes. Every one except `--once` runs and exits without evaluating anything. Tuning knobs: `--interval` (`5.0` s, floored at 0.2),
`--observe-quiet` (`20.0` s), `--eval-threads` (`4`, range 1–8), `--push REMOTE`, `--no-arena`,
`--no-observe`, `--branch-prefix` (`loop/c/`), and `--arena-variants`. The MCP `loop` dispatcher
exposes `run_once`, `set_baseline`, `baseline_policy`, `rebaseline`, `cadence`, and `run_eval`;
`branches`, `arena`, and `compile` cover the rest. Full parameter lists: [reference](reference.md).

`knotica service install` registers the loop with launchd (macOS) or systemd `--user` (Linux),
supervising every 30 seconds. Each cycle it works on every topic switched on in every configured vault, read fresh, so a topic switched on after install needs no reinstall. The configured default vault chooses nothing, and a topic that reads `off` gets no tick. The daemon ends with status `75` when the code on disk changes, and its service manager starts it again. A topic is switched on by a person's act, `knotica improve loop --topic T --vault V --autonomy on`, which makes one commit and bills nothing itself; the passes that follow may bill. The switch, the writer floor and the repair are in [unattended writes](reference.md#unattended-writes-the-switch-the-writer-floor-and-the-repair). Each cycle is the same observe-then-gate tick the foreground watcher
runs, arena included; the one difference is the debounce, which the daemon does not apply.

Unattended writes are bounded three ways. The writer floor, in the vault's `.knotica/format.json`, refuses
every write from a build below it; a newer build raises it on its first write. Two attention kinds
surface what got through: `instrument_changed` (`blocked`) counts instrument parts that moved without a
person's act, and `unattended_commits` (`waiting`) counts unpushed commits that name the loop while their
topic read `off`, or that lack a trailer block where a valid one is expected. `knotica tend doctor
unattended` prints the repair plan for a vault, and `--apply PLAN_ID` makes that plan as a person's act.
The rules, flags and limits are in [unattended writes](reference.md#unattended-writes-the-switch-the-writer-floor-and-the-repair).

Runtime liveness lives in gitignored files under `<vault>/.knotica/locks/`: a per-topic heartbeat, an
eval progress file, and the attempt clock the retry floors read. A runner counts as dead once its
last beat is older than three poll intervals — staleness, not absence, is the signal. The only
orchestration metadata the live vault commits is `loop-state.json`.
