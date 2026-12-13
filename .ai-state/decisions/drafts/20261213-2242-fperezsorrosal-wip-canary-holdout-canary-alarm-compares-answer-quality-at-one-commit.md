---
id: dec-draft-2fe8d0be
title: The canary alarm compares answer quality on both sides, from baselines taken at one commit
status: proposed
category: architectural
date: 2026-12-13
summary: The alarm is two new members of the closed set of comparisons, M13 (the canary against its baseline) and M14 (the paired main reading's answer quality against the main baseline's, under the main band in answer-quality units), decided in a new member module core/canary_alarm.py and armed only when both baselines were taken at one commit; each scored look records a central and a conservative loss figure, and the record states the false-alarm rate by a simulation and a resampling.
tags: [canary, comparison, alarm, noise-band, statistics]
made_by: agent
agent_type: systems-architect
branch: wip/canary-holdout
pipeline_tier: full
affected_files:
  - src/knotica/core/comparison.py
  - src/knotica/core/band.py
  - src/knotica/core/canary_alarm.py
  - src/knotica/core/noise_stats.py
  - tests/test_comparison_fitness.py
affected_reqs: [REQ-11, REQ-12, REQ-13, REQ-14, REQ-15, REQ-16, REQ-17, REQ-18, REQ-27, REQ-28]
---

## Context

Roadmap step 1.4 adds a second frozen set per topic, the canary, and an alarm when the canary falls beyond its noise while the main set does not. Step 1.3 made every comparison of a scalar with a baseline go through one decision (`core/comparison.py::decide`) at a closed set of twelve members, held by a fitness scan. A statistician's consult on the specification (four challenges, each disposed `switch-now` by the owner on 2026-12-13) found that a main side compared on the full scalar lets a lint or token-cost change alone fire or silence the alarm (CH-01), that the two sides measured movement from different commits (CH-03), that a loss figure from the band's point estimate credits silence too much (CH-04), and that a Gaussian simulation understates the false-alarm rate when a few questions carry the variance (CH-02).

## Decision

As the owner decided after the consult:

- **Answer quality on both sides.** The canary scalar is answer quality only. M13 compares a scored canary reading (one run) with the canary's baseline under the canary's band; M14 compares the answer quality of the main reading paired with it (0.7 x `qa_accuracy` + 0.3 x `citation_validity` of its `metrics.jsonl` line) with the main baseline's answer quality (for a mean baseline, the mean over its measurements' kept repeats of each repeat's mean quality; for one run, the matching evaluation lines when they agree, and underivable, leaving the look `unarmed` (`main-no-baseline-quality`), when none matches or two disagree), under the main band's spread divided by 0.85. A decided look also records, on each side, `standard_errors`: the difference divided by the standard error of that member's own comparison, negative for a fall, computed in the member module and the one figure the fired message states. The main scalar, its band, its baseline, the loop's gate and the twelve existing members are unchanged.
- **Both baselines at one commit.** A look is `unarmed` (`main-baseline-commit`) when the stored main baseline records no commit or another than the canary baseline's; the canary's measurement defaults to the main baseline's commit; on read, the topic's alarm re-decides every reason that depends on no reading (`main-no-baseline`, the instrument half of `main-baseline-mismatch`, `main-baseline-commit`, `main-no-baseline-quality`, `main-no-band`) by the one function a look uses, so a change of the main side, a move of the main baseline to another commit among them, unarms a `quiet` or `unarmed` alarm at once, and leaves a `fired` one standing.
- **Two loss figures.** Each scored look with the canary band in use records `detectable_loss` from the band's spread and `detectable_loss_upper` from `spread_upper`, the band's one-sided 95% upper bound stored at adoption (the question-cluster bootstrap's 95th percentile, seeded from the measurement ids; the chi-square bound when the independence check failed; never below the spread, which is stored in its place when the bound falls below it). Reports show only the conservative figure.
- **The false-alarm rate by two methods.** The evidence-base record states the simulation and a resampling of the canary's own repeats; where they differ by more than 1.5 times at 10 looks, the larger is the honest figure. The alarm multiple stays 3 in this step; step 3.2 sets it before anything automatic reads the alarm.

Structurally: `MemberRule` gains a column `reads` (`main-scalar`, `main-answers`, `canary`); `band.comparison_for` assembles every member's comparison, converting the main band into answer-quality units for a `main-answers` row and refusing a status its row does not read; `core/canary_alarm.py` becomes the eleventh member module, holding the per-look order of reasons and the on-read rule as ordered data. The fitness scan's scalar words gain `quality`, seen to fail on a probe first.

**Activation:** fired (one-way door for the record format of every look, and the owner's consult).

## Considered Options

### Option 1: answer quality on both sides, one commit (chosen)

Pros: lint and token cost can neither fire nor silence the alarm; both sides measure movement over the same interval; the main side keeps its mean-of-10 precision. Cons: the alarm is unarmed whenever the main baseline moves until the canary is measured again (10 billed repeats); a one-run main baseline's answer quality is found by value, and is underivable when two matching evaluation lines disagree; a report reads the main baseline's records to re-decide the alarm on read.

### Option 2: the main side on the full scalar (the specification before the consult)

Pros: no derivation; reuses the status gate's verdict. Cons: on `memory-core` one lint violation moves the main scalar 1.03 standard errors and a 10% token overage 9.6 (the consult's arithmetic), so the alarm would compare lint, not answers.

### Option 3: M14 against a main reading recorded at the canary's adoption

Pros: always armed after adoption. Cons: one run against one run widens M14's threshold from 0.0091 to 0.0122 on golden's band; the owner set it aside.

## Consequences

Positive: the alarm's claim (the canary fell while the main set's answers held or rose) is a comparison of like with like over one interval, decided through the one decision, and every look keeps what it could have seen, conservatively. Negative: the closed set grows to fourteen; a person must re-measure the canary after every move of the main baseline; four gaps found at the design stage were settled by the coordinator on 2026-12-13 under the owner's instruction to decide for quality: the on-read rule re-checks every reason that depends on no reading; a one-run baseline whose matching lines disagree is underivable; `spread_upper` is never below the spread; the commit-spelling gap was dismissed, a baseline set by hand recording no commit. The attention view reads the main baseline's records for each topic with a canary.

## Disconfirmation

- **Falsifier:** on `memory-core`, after the band and baseline are put into use, a look whose main answers are unchanged fires or is silenced by a main-side change in lint or token cost alone; or the resampled false-alarm rate at 10 looks exceeds the simulated one by more than 1.5 times and the alarm is read at multiple 3 anyway.
- **Steelmanned runner-up:** Option 3 keeps the alarm armed through every move of the main baseline, which under the policy `best` happens at every raise; for a topic that raises often it is the only arrangement under which the alarm ever reads anything, and its wider threshold is the honest price of one-run-against-one-run.
- **Reversal trigger:** if, at step 3.2, the main baseline moves more often than the canary can be re-measured (the alarm reads `main-baseline-commit` on most looks), revisit Option 3 for topics under `best`.
