# Consultation Prior Register

Append-only, two tables written at two moments. **Single writer: the convener.** The consultant never writes this file and never reads it — it is the convener's compressed statement of the concerns it already held about the very draft the consultant's independent first round is kept away from, which is what makes "did the consult surface anything new?" answerable at all.

`## Sealed Priors` is written **and committed before the spawn** — the seal is the commit, not the working-tree write. `## Challenge Classification` is written at disposition time, alongside that consult's `CONSULT_LEDGER.md` rows.

**Blind classification begins**: 2026-12-08T04:16:46Z

Challenge classification for consults at or after this instant is made by a blind second reader (a `general-purpose` agent, spawned at `opus`) rather than by the convener; the convener records the reader's `novel`/`matched` call verbatim, in the same `## Challenge Classification` table below, and never overrides it. The table's shape does not change — there is no per-row marker of which regime produced a given row, so no mechanical check can prove any individual row was blind-classified. This boundary and this paragraph are the contract. The convener records no view of its own: the reader's call is the record. The packet carries each challenge's full text with its `Disposition:` and `Rationale:` lines removed.

**Append new rows as the last row of the table they belong to — never after a prose section.** No row is ever edited or deleted.

## Sealed Priors

| timestamp | task-slug | discipline | stage | prior-id | source | concern |
|---|---|---|---|---|---|---|
| 2026-12-08T04:16:46Z | noise-floor-scalar | statistician | architecture | P-01 | prior | Statistical design item 2, the independence check: at 5 to 10 repeats its power to detect a shock shared by all questions of a run is not stated, so a `passed` check is taken as licence to use the pooled spread when the true run-to-run spread may be wider |
| 2026-12-08T04:16:46Z | noise-floor-scalar | statistician | architecture | P-02 | prior | Statistical design item 8 with design choice D8: a band from 5 repeats goes into use with multiples that are not widened for the spread's own uncertainty, so the stated false-alarm rates do not hold for it |
| 2026-12-08T04:16:46Z | noise-floor-scalar | statistician | architecture | P-03 | prior | Spec limit and choice 13: a band stays in use as the topic's content and scalar level change, with staleness triggered only by an instrument or golden-set change, so the error model is applied outside the conditions it was measured in |
| 2026-12-08T04:16:46Z | noise-floor-scalar | statistician | architecture | P-04 | prior | Statistical design item 1, the estimator: it is built from per-question quality only, so noise from the cost factor switching near the token target is outside the error model and nothing checks for it at adoption |
| 2026-12-08T04:16:46Z | noise-floor-scalar | statistician | architecture | P-05 | lens | Statistical design item 5 with spec choice 3: the baseline-unreachable finding uses the multiple 2 on every evaluation, so its false-positive rate compounds over repeated evaluations while only the alarm was sized for repeated use |
| 2026-12-08T04:16:46Z | noise-floor-scalar | statistician | architecture | P-06 | prior | Statistical design item 7: the high-water raise under policy `best` fires on `better` at multiple 2 and `rebaseline` in mode `best` still picks the maximum reading, so selection biases the baseline upward and the design sizes neither |
| 2026-12-08T04:16:46Z | noise-floor-scalar | statistician | architecture | P-07 | lens | Statistical design item 9 and the falsifier's rule: its independent check uses six pairs of one vault's history chosen after looking at the data, and the 20-question figure is an extrapolation from 42 questions, so the verdict can rest on a post hoc selection |
| 2026-12-08T04:16:46Z | noise-floor-scalar | statistician | architecture | P-08 | prior | Statistical design item 4 and the minimum for use: a band from a single session can be put into use although comparisons span days, so the day-to-day component is outside the standard error it is used with |
| 2026-12-08T04:16:46Z | noise-floor-scalar | statistician | architecture | P-09 | lens | Statistical design item 5, the default multiples: they are chosen from false-alarm rates alone and no smallest drop worth detecting is declared, so the run counts on each side of a comparison were never sized against an effect |
| 2026-12-13T17:17:48Z | canary-holdout | statistician | architecture | P-01 | lens | REQ-17 with REQ-14: the canary's baseline is the mean of its repeats at one commit and the main baseline is the one stored, taken at another commit and moved by its own policy, so the alarm compares two movements from different starting points; a rise and a fall of both sets between the two commits fires, and a main fall before the canary's baseline withholds a firing |
| 2026-12-13T17:17:48Z | canary-holdout | statistician | architecture | P-02 | lens | REQ-17 and the limit on the level gap: a change to the wiki that moves questions written from sources and questions written from pages differently (the retrieval mix, a new page displacing a record) gives the alarm's signature without any fitting of golden, and no negative control is planned beside step 3.2's planted overfit |
| 2026-12-13T17:17:48Z | canary-holdout | statistician | architecture | P-03 | lens | REQ-12 `detectable_loss`: it is computed from the point estimate of the spread with a known-variance formula, so the stated probability 0.8 does not hold for a band from 10 repeats with few effective degrees of freedom; the false-alarm side is simulated with the band's uncertainty and the power side is not |
| 2026-12-13T17:17:48Z | canary-holdout | statistician | architecture | P-04 | lens | REQ-27 false-alarm simulation: it draws each reading as normal, while the canary scalar is a mean of 42 bounded, discrete qualities near a ceiling with a heavier lower tail; the measurement's own per-question repeats would give a resampled rate and the record is not asked for one |
| 2026-12-13T17:17:48Z | canary-holdout | statistician | architecture | P-05 | lens | REQ-28 run count: 10 repeats are fixed without the chance of each of the size check's three verdicts at a plausible spread, so `cannot tell` may be the likely outcome and that was not weighed before collection |
| 2026-12-13T17:17:48Z | canary-holdout | statistician | architecture | P-06 | prior | REQ-14 band with REQ-27's between-session component: the band put into use is the pooled spread, the day-to-day component is estimated from two session means (one degree of freedom) and reported only, while every later look is taken on another day |
| 2026-12-13T17:17:48Z | canary-holdout | statistician | architecture | P-07 | lens | REQ-28 rules fixed before the runs: no rule says what a between-session difference beyond its bound, or a failed independence check, does to the band and baseline put into use, so that choice is left until the data is seen |
| 2026-12-13T17:17:48Z | canary-holdout | statistician | architecture | P-08 | prior | REQ-13 with REQ-28, the independence check at 10 repeats: its power to detect a shock shared by all questions of a run is not stated, so a pass licenses the pooled spread where the run-to-run spread may be wider |
| 2026-12-13T17:17:48Z | canary-holdout | statistician | architecture | P-09 | lens | REQ-17 clearing a firing: one later look that does not fire clears it, so a real fall near `detectable_loss` is cleared with the alarm's own miss probability at each later look and looks can be repeated until one is quiet; the chance that a true firing is cleared with no recovery is neither sized nor reported |
| 2026-12-13T17:17:48Z | canary-holdout | statistician | architecture | P-10 | lens | REQ-17 thresholds: the canary side fires at its alarm multiple and the main side withholds at its worse multiple, set independently; the width of the window in which a fall shared by both sets fires the alarm is stated as a limit and not derived from the two bands or reported |
| 2026-12-13T17:17:48Z | canary-holdout | statistician | architecture | P-11 | lens | REQ-28 effective degrees of freedom: the formula divides by K − 1 without saying what K is when two measurements of 5 repeats are pooled (9 over all ten, 8 within sessions), and that number sets the simulated false-alarm rate |

## Challenge Classification

| timestamp | task-slug | discipline | stage | challenge-id | classification | matched-prior-id | seal-witness | prompt-areas |
|---|---|---|---|---|---|---|---|---|
| 2026-12-08T04:27:03Z | noise-floor-scalar | statistician | architecture | CH-01 | matched | P-06 | bc8a569a8d0c2e3f4b8852ef0042f721356bdcd6 | 7 |
| 2026-12-08T04:27:03Z | noise-floor-scalar | statistician | architecture | CH-02 | matched | P-08 | bc8a569a8d0c2e3f4b8852ef0042f721356bdcd6 | 7 |
| 2026-12-08T04:27:03Z | noise-floor-scalar | statistician | architecture | CH-03 | novel |  | bc8a569a8d0c2e3f4b8852ef0042f721356bdcd6 | 7 |
| 2026-12-08T04:27:03Z | noise-floor-scalar | statistician | architecture | CH-04 | novel |  | bc8a569a8d0c2e3f4b8852ef0042f721356bdcd6 | 7 |
| 2026-12-13T23:14:44Z | canary-holdout | statistician | architecture | CH-01 | novel |  | bda8b28f3bfcf1a9c63d49d02974d0324ef8a9dc | 0 |
| 2026-12-13T23:14:44Z | canary-holdout | statistician | architecture | CH-02 | matched | P-04 | bda8b28f3bfcf1a9c63d49d02974d0324ef8a9dc | 0 |
| 2026-12-13T23:14:44Z | canary-holdout | statistician | architecture | CH-03 | matched | P-01 | bda8b28f3bfcf1a9c63d49d02974d0324ef8a9dc | 0 |
| 2026-12-13T23:14:44Z | canary-holdout | statistician | architecture | CH-04 | matched | P-03 | bda8b28f3bfcf1a9c63d49d02974d0324ef8a9dc | 0 |

## Column Definitions

**`## Sealed Priors`** — written before the spawn:

- **timestamp** — ISO 8601 UTC of the seal write; must be *earlier* than this consult's ledger rows.
- **task-slug** / **discipline** / **stage** — the consult's identity triple; the join key to the sibling ledgers.
- **prior-id** — `P-01`, `P-02`, … unique within the triple. The reserved value `NONE` is the explicit empty declaration; when present it must be the only row for the triple.
- **source** — `lens` (surfaced by the pass over the discipline's bound skill) | `prior` (already held before that pass). Recording provenance costs one column and lets a later reader separate what the lens found from what the convener knew anyway.
- **concern** — one line naming the element of the draft and the property at issue, not the topic — specific enough that a reader can judge whether a given challenge is the same concern. **One concern = one `challenge-obligations` clause of the bound skill, failing at one identified site**: two sites failing one clause are two rows; one site failing two clauses is two rows. Escape any literal `|` as `\|`.

**`## Challenge Classification`** — written at disposition:

- **timestamp** — matches this consult's `CONSULT_LEDGER.md` rows.
- **task-slug** / **discipline** / **stage** — the same triple.
- **challenge-id** — the `### CH-NN` id; the same value the ledger row carries.
- **classification** — `novel` | `matched`. `matched` means the sealed list already held this concern.
- **matched-prior-id** — the `P-NN` when `matched`; **empty** when `novel`. Must resolve to a `Sealed Priors` row of the same triple.
- **seal-witness** — the consultant's `**Round-0 HEAD:**` sha, transcribed verbatim.
- **prompt-areas** — how many attack areas the spawn prompt explicitly enumerated; `0` when it named none. The convener writes both the spawn prompt and the sealed list, and prompt specificity moves the novelty rate without touching either — so the series records it to stratify on it rather than be silently confounded by it.

The two enums are deliberately **disjoint** (`{lens, prior}` vs `{novel, matched}`) so a `grep` can tell the two tables apart on a single cell match, with no parser.
