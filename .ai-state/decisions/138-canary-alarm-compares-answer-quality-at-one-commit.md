---
id: dec-138
draft_id: dec-draft-2fe8d0be
title: The canary alarm compares answer quality on both sides, from baselines taken at one commit
status: accepted
category: architectural
date: 2026-12-13
summary: The alarm is two new members of the closed set of comparisons, M13 (the canary against its baseline) and M14 (the paired main reading's answer quality against the main baseline's, under the main band in answer-quality units), assembled in a new member module core/canary_comparisons.py and decided, from one ordered tuple of reasons, in core/canary_alarm.py; it is armed only when both baselines were taken at one commit, its main side reads the topic's whole evaluation history through one reader, each scored look records a central and a conservative loss figure, and the record states the false-alarm rate by a simulation and a resampling.
tags: [canary, comparison, alarm, noise-band, statistics]
made_by: agent
agent_type: systems-architect
branch: wip/canary-holdout
pipeline_tier: full
affected_files:
  - src/knotica/core/comparison.py
  - src/knotica/core/band.py
  - src/knotica/core/canary_comparisons.py
  - src/knotica/core/canary_alarm.py
  - src/knotica/core/canary_band_stats.py
  - src/knotica/core/status_canary.py
  - src/knotica/core/noise_stats.py
  - src/knotica/core/operations/adopt_canary_band.py
  - scripts/canary_holdout_rates.py
  - tests/test_comparison_fitness.py
affected_reqs: [REQ-11, REQ-12, REQ-13, REQ-14, REQ-15, REQ-16, REQ-17, REQ-18, REQ-27, REQ-28]
dissent: "Measuring the main side against a reading recorded at the canary's adoption would keep the alarm armed through every move of the main baseline, at the honest price of a wider threshold; the chosen design leaves the alarm unarmed whenever the main baseline moves, until a person re-measures the canary (10 billed repeats)."
---

## Context

Roadmap step 1.4 adds a second frozen set per topic, the canary, and an alarm when the canary falls beyond its noise while the main set does not. Step 1.3 made every comparison of a scalar with a baseline go through one decision (`core/comparison.py::decide`) at a closed set of twelve members, held by a fitness scan. A statistician's consult on the specification (four challenges, each disposed `switch-now` by the owner on 2026-12-13) found that a main side compared on the full scalar lets a lint or token-cost change alone fire or silence the alarm (CH-01), that the two sides measured movement from different commits (CH-03), that a loss figure from the band's point estimate credits silence too much (CH-04), and that a Gaussian simulation understates the false-alarm rate when a few questions carry the variance (CH-02).

## Decision

As the owner decided after the consult:

- **Answer quality on both sides.** The canary scalar is answer quality only. M13 compares a scored canary reading (one run) with the canary's baseline under the canary's band; M14 compares the answer quality of the main reading paired with it (its `qa_accuracy` and `citation_validity` weighed by the `w_qa` and `w_cite` its own evaluation's manifest records, so a reading whose weights cannot be read pairs with nothing) with the main baseline's answer quality (for a mean baseline, the mean over its measurements' kept repeats of each repeat's mean quality; for one run, the matching evaluation lines when they agree, and underivable, leaving the look `unarmed` (`main-no-baseline-quality`), when none matches or two disagree), under the main band's spread divided by 0.85 (`noise_stats.QUALITY_WEIGHT`). A decided look also records, on each side, `standard_errors`: the difference divided by the standard error of that member's own comparison, negative for a fall, computed beside the comparison and the one figure the fired message states. The main scalar, its band, its baseline, the loop's gate and the twelve existing members are unchanged.
- **Both baselines at one commit.** A look is `unarmed` (`main-baseline-commit`) when the stored main baseline records no commit or another than the canary baseline's; the canary's measurement defaults to the main baseline's commit. Seven of the nine reasons a look can be unarmed read only what is stored (`no-band`, `band-stale`, `main-no-baseline`, `main-baseline-mismatch`, `main-baseline-commit`, `main-no-baseline-quality`, `main-no-band`); two read the reading (`reading-mismatch`, `unpaired`). On read, the topic's alarm decides the seven again on what is stored now through the one function a look uses (`canary_alarm.reasons_independent_of_readings`; with no paired reading to read, the main baseline's instrument is compared with the canary baseline's and its golden set is not compared), so a change of the main side, a move of the main baseline to another commit among them, unarms a `quiet` or `unarmed` alarm at once, and leaves a `fired` one standing. A firing ends only with a look decided at a higher main generation, a new freeze, or a person's act on the canary's band.
- **One reader of the main side's history.** Everything the alarm reads of the main evaluations (the pairing of a look, at its preview and again when it is scored, and a one-run baseline's answer quality, at a look and on read) comes from `status_canary.main_evaluations`, which reads every evaluation line of `metrics.jsonl`, oldest first. The loop and the gate keep their own reader of the newest hundred (`loop_state.eval_records`), pinned and untouched.
- **Looks are ordered by their number.** Wherever the alarm decides which look is the newest (the reason an unarmed alarm reads, the word and standard errors of a firing), looks are ordered by the number the one writer gives each inside the vault's lock (`dec-141`), never by a record's id or time.
- **Two loss figures.** Each scored look with the canary band in use records `detectable_loss` from the band's spread and `detectable_loss_upper` from `spread_upper`, each the fall the alarm catches with probability 0.8, (alarm multiple + 0.8416) x spread x sqrt(1 + 1 / baseline runs), and each also in questions (times the canary's size). `spread_upper` is the band's one-sided 95% upper bound, stored at adoption: the 95th percentile, by linear interpolation between the two nearest ranks, of 2,000 question-cluster bootstrap draws from a generator seeded with the SHA-256 of the sorted measurement ids; the chi-square bound on the spread of runs when the independence check failed; never below the spread, which is stored in its place when the bound falls below it, and which `CanaryBand`'s constructor refuses to hold otherwise. The percentile and the seed are defined once (`core/canary_band_stats.py`), for the adoption and for the record's script alike. Reports show only the conservative figure.
- **The false-alarm rate by two methods.** The evidence-base record states the simulation and a resampling of the canary's own repeats, each with its interval, computed by a script outside the package (`scripts/canary_holdout_rates.py`); a resampled world the adoption would put no band into use for (too few repeats, a pooled spread of zero) has no alarm and fires nothing, and the script names the interpreter it ran on. Where the two methods differ by more than 1.5 times at 10 looks, the larger is the honest figure. The alarm multiple stays 3 in this step; step 3.2 sets it before anything automatic reads the alarm.

Structurally: `MemberRule` gains a column `reads` (`main-scalar`, `main-answers`, `canary`); `band.comparison_for` assembles every member's comparison, converting the main band into answer-quality units for a `main-answers` row and refusing a status its row does not read. `core/canary_comparisons.py` is the eleventh member module, the only place either side's comparison is assembled and decided. `core/canary_alarm.py` holds the reasons as one ordered tuple walked first to last (the order is the data, never an `if` chain), `decide_at_look`, `loss_figures` and `alarm_on_read`, and reaches the decision only through the member module, which the fitness scan holds it to. `core/operations/adopt_canary_band.py` is the only writer of the canary's band and baseline. The fitness scan's scalar words gain `quality`, seen to fail on a probe first.

**Activation:** fired (one-way door for the record format of every look, and the owner's consult).

## Considered Options

### Option 1: answer quality on both sides, one commit (chosen)

Pros: lint and token cost can neither fire nor silence the alarm; both sides measure movement over the same interval; the main side keeps its mean-of-10 precision. Cons: the alarm is unarmed whenever the main baseline moves until the canary is measured again (10 billed repeats); a one-run main baseline's answer quality is found by value, and is underivable when two matching evaluation lines disagree; a report reads the main baseline's records to re-decide the alarm on read.

### Option 2: the main side on the full scalar (the specification before the consult)

Pros: no derivation; reuses the status gate's verdict. Cons: on `memory-core` one lint violation moves the main scalar 1.03 standard errors and a 10% token overage 9.6 (the consult's arithmetic), so the alarm would compare lint, not answers.

### Option 3: M14 against a main reading recorded at the canary's adoption

Pros: always armed after adoption. Cons: one run against one run widens M14's threshold from 0.0091 to 0.0122 on golden's band; the owner set it aside.

### For the main side's history: one reader for the loop and the canary

Pros: one predicate for what an evaluation line is. Cons: the loop and the gate rank on the newest hundred lines and are held unchanged to the byte by this step; reading the whole file on every pass changes what they cost for no decision of theirs. The canary's single window was the first build and failed: a one-run baseline stays in force while the loop appends a line each pass, so past a hundred evaluations its line fell out of the window and every look read `main-no-baseline-quality`. Set aside for two readers, each with one question.

## Consequences

Positive: the alarm's claim (the canary fell while the main set's answers held or rose) is a comparison of like with like over one interval, decided through the one decision, and every look keeps what it could have seen, conservatively. An independent recomputation with exact fractions agreed with the adoption's spread, bound, baseline and multiples to the last digit in either order of ids, with the decision on the whole grid and at the band's edges, and with the order of the unarmed reasons and the alarm's life on read; the seeded bound is identical on Python 3.11 to 3.14. Negative: the closed set grows to fourteen; a person must re-measure the canary after every move of the main baseline; four gaps found at the design stage were settled by the coordinator on 2026-12-13 under the owner's instruction to decide for quality: the on-read rule re-checks every reason that depends on no reading; a one-run baseline whose matching lines disagree is underivable; `spread_upper` is never below the spread; the commit-spelling gap was dismissed, a baseline set by hand recording no commit. The main side's reads grow with the topic's history: `main_evaluations` reads the whole metrics file, and the attention view reads 29 times for a topic with a band in use (12 for one with no canary), past the nine-read row budget of `dec-092`. The bootstrap draws with `random.choices`, whose mapping the standard library does not promise across versions, so the bound's first draws are pinned as literals in the tests and a change of interpreter that moves them fails by value. The predicate that leaves a baseline probe out of the evaluation lines is written twice, once in each reader.

## Disconfirmation

- **Falsifier:** on `memory-core`, after the band and baseline are put into use, a look whose main answers are unchanged fires or is silenced by a main-side change in lint or token cost alone; or the resampled false-alarm rate at 10 looks exceeds the simulated one by more than 1.5 times and the alarm is read at multiple 3 anyway.
- **Steelmanned runner-up:** Option 3 keeps the alarm armed through every move of the main baseline, which under the policy `best` happens at every raise; for a topic that raises often it is the only arrangement under which the alarm ever reads anything, and its wider threshold is the honest price of one-run-against-one-run.
- **Reversal trigger:** if, at step 3.2, the main baseline moves more often than the canary can be re-measured (the alarm reads `main-baseline-commit` on most looks), revisit Option 3 for topics under `best`.
