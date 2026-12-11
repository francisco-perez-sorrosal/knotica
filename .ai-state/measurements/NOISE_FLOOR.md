# Noise floor of the scalar: the measurement on `memory-core`

**Status:** measured, ten repeats in two sessions; the falsifier's verdict is cannot tell; a band is in use on `memory-core` since 2026-12-11T03:27Z, by the owner's act
**Date the rules were fixed:** 2026-12-08, in the commit that adds this file, before the first billed repeat.
**Topic and vault:** `memory-core` in `knotica-memory`. Every billed run is the owner's; no agent bills.

This file holds the two rules that govern the measurement, then the report. The rules are fixed
here and are not edited after the first billed repeat: a verdict reached by changing them is not
a verdict. The report is written from the measurement records, never copied from the research,
and it fills the headings below once the runs are done. "Cannot tell" is a legitimate verdict.

## The stopping rule

> Run 5 repeats of `memory-core` in a first session and 5 more on a later day at the same commit. Compute the pooled spread, its effective degrees of freedom (the square of the sum of the questions' variances, divided by the sum of each variance's square divided by K − 1) and its question-cluster bootstrap 95% interval (2,000 resamples of the 42 questions with replacement, each question carrying its scores in every repeat). Stop at 10 repeats, whatever the result (about $10.40 at list prices); report the effective degrees of freedom and the interval as they fall, a wide interval being a reading and not a reason to run more. Never stop early or extend because of where the spread falls against 0.005, 0.00354 or any threshold.

## The falsifier's rule

> The estimand is the spread of one run's scalar on a 20-question golden set drawn like `memory-core`'s: the pooled spread at 42 questions times √(42 ÷ 20), its bounds from the question-cluster bootstrap at the stopping point. Let U and L be its one-sided 95% upper and lower bounds. Fired, the spread at 20 questions is under the roadmap's 0.005 (a statement about the spread, not that the fixed margins were fine): U below 0.005. Not fired: L at least 0.005. Cannot tell: otherwise. Read beside it, with the same bounds, the line 0.00354, the spread at which a fixed 0.01 margin against a one-run baseline refuses 2.3% of unchanged readings: below it when U is below 0.00354, above it when L is at least 0.00354, cannot tell otherwise. If the independence check failed, use the spread of runs scaled by √(42 ÷ 20) with its chi-square interval. The independent check is `decision-making`'s six pairs of unchanged evaluations at 21 questions, spread 0.00409 scaled by √(21 ÷ 20) with its chi-square interval (0.00269 to 0.00922, which cannot tell); when the two knowledge bases give conclusive and opposite readings, the verdict is cannot tell, the knowledge bases disagree.

## Report

### Date and commit measured

Written on 2026-12-10 (Pacific), after the second session. The vault is `knotica-memory`, the topic `memory-core`, and both sessions read the vault at one commit, `9dc7c25c979a3d604fa12c83a3955e1cc0552426`: the second names it with `--ref`, because the first session's own record moved the vault's head. The golden set is the one in force (42 questions, manifest `18d34d30…`) and the instrument is the one the stored baseline was taken on (`harness_version` `6d9a19b5…`). Both sessions ran the build of knotica at `72302bd`, exported into a folder of its own, from the owner's terminal.

Every number below is printed by `scripts/noise_floor_analysis.py` on the two records, with its default seed `20261208`, 2,000 bootstrap resamples and 10,000 draws for the exact null:

```
uv run --extra evals python scripts/noise_floor_analysis.py \
  <vault>/memory-core/.knotica/noise/20261210T043823Z-da2e1939.json \
  <vault>/memory-core/.knotica/noise/20261211T031035Z-593dc5fc.json
```

The coordinator recomputed the numbers that take no random draw with a second implementation that imports nothing from knotica (the pooled spread, the degrees of freedom, the spread of runs and its interval, the scaling, the session means and their bound, the counts of moves, the independent check): all agree to the digits shown. Its own bootstrap, drawn with another seed, puts the one-sided upper bound at 0.00431 where the script's is 0.00410; the verdict below is the same under both.

### Repeats and sessions run, each session's date, and their cost at list prices

Ten repeats in two sessions of five, as the stopping rule fixes, and no more. Every repeat asked for was kept.

| Session | Taken at (UTC) | Evening of (Pacific) | Measurement | Repeats | Cost | Scalars |
|---|---|---|---|---|---|---|
| 1 | 2026-12-10T04:38:23Z | 9 December | `20261210T043823Z-da2e1939` | 5 of 5 | $5.2107 | 0.961190, 0.963315, 0.963315, 0.961899, 0.964024 |
| 2 | 2026-12-11T03:10:35Z | 10 December | `20261211T031035Z-593dc5fc` | 5 of 5 | $5.2048 | 0.966958, 0.966250, 0.960887, 0.966250, 0.966958 |

Cost at list prices: $10.42 for the ten repeats (the rule expected about $10.40). The mean of the ten scalars is 0.964105.

### Pooled spread at 42 questions, with its question-cluster bootstrap 95% interval

**0.002881**, 95% interval 0.000801 to 0.004398; one-sided 95% bounds 0.000932 (lower) and 0.004097 (upper). The interval is wide, and the rule says a wide interval is a reading and not a reason to run more.

Each session's own pooled spread, as its record holds it: 0.000950 for the first and 0.002797 for the second. The first session, read alone, would have given a band a third as wide.

### Spread of runs, with its chi-square interval, and the independence check

The spread of the ten scalars is **0.002368**, chi-square 95% interval 0.001629 to 0.004323; one-sided 95% bounds 0.001727 and 0.003895. The independence check passed: the spread of runs is 0.822 times the pooled spread, under the limit of 1.371. So the spread in use is the pooled one, 0.002881.

### Effective degrees of freedom

**22.59**, of a possible 378 (42 questions times nine). The variance is concentrated: two questions carry 44% of it each.

### Spread scaled to 20 questions, with its interval; the spread over subsets of 20 of the 42 questions as a secondary reading

The pooled spread times √(42 ÷ 20): **0.004174**, 95% interval 0.001160 to 0.006373; one-sided 95% bounds 0.001351 and 0.005936. This is the falsifier's estimand.

Secondary readings, not used by the rule: resampling 20 questions with replacement gives 0.004174 with a 95% interval of 0.000470 to 0.007159; the mean over subsets of 20 of the 42 questions gives 0.003796, 95% interval 0.000665 to 0.005980.

### Each question's flip rates and variance share; how many moves changed the answer and how many changed only its grade

Nine of the 42 questions moved in some way between repeats: eight changed score, and one changed its answer with no change of grade. The other 33 gave the same answer and the same grades ten times. Over the 1,890 pairs of repeats, **59 changed the answer and 109 changed only its grade**.

In the first session no answer changed at all: every one of the 42 answers was the same text in its five repeats, and the only movement was the judge grading the same answer differently, on five questions. In the second session the answer to one question differed between repeats, and the answers to three questions differ between the two sessions. Two of those three hold most of the variance, `golden-c31b8dcdd1252f76` and `golden-b05795b8a4d2b2d4` with 44% each; the third, `golden-f4d7dc31d97b1c7f`, changed its answer without changing its grade.

| Question | Flip | Accuracy flip | Citation flip | Answer change | Regrade flip | Variance share |
|---|---|---|---|---|---|---|
| `golden-932b55e1efa80993` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-2e188c3a06981481` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-05a43ea16523a159` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-2a574ed528ea259c` | 0.2000 | 0.2000 | 0.0000 | 0.0000 | 0.2000 | 0.0060 |
| `golden-187c3eaa72088407` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-2f8b8fe3b5e5f0fe` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-d92661120227df24` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-e45bc701c702e686` | 0.6889 | 0.6889 | 0.0000 | 0.0000 | 0.6889 | 0.0511 |
| `golden-f4d7dc31d97b1c7f` | 0.0000 | 0.0000 | 0.0000 | 0.5556 | 0.0000 | 0.0000 |
| `golden-492177690e61295f` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-bd432ab037198b84` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-c34590ede6f74100` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-dd13534ca7972c8c` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-34f2a7acd74d289f` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-bf2c31d16ac3d3c6` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-62e5e8847316f59a` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-927ff66c4c1fdd23` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-2544296992c1dd94` | 0.3556 | 0.3556 | 0.0000 | 0.0000 | 0.3556 | 0.0107 |
| `golden-f8c57b257e611292` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-5a9a052db67ad3aa` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-82f5cf3304c2eab3` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-b755f5c6d7bedd60` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-e652e96139e6ee2a` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-12ed07ecd194aaf2` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-e2c8295e4bb78081` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-0ec29dd3f93893f6` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-04e262b975a76894` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-eb1739d9fac991e4` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-9fbf4df661725b98` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-1e2d1179ed31c3c9` | 0.6222 | 0.6222 | 0.0000 | 0.0000 | 0.6222 | 0.0269 |
| `golden-c31b8dcdd1252f76` | 0.2000 | 0.0000 | 0.2000 | 0.2000 | 0.0000 | 0.4442 |
| `golden-19a399d976955ad5` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-40ca833e83372a4a` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-40179f83731f0539` | 0.2000 | 0.2000 | 0.0000 | 0.0000 | 0.2000 | 0.0060 |
| `golden-b05795b8a4d2b2d4` | 0.5556 | 0.5556 | 0.5556 | 0.5556 | 0.0000 | 0.4442 |
| `golden-8c4b8eec0cf16379` | 0.3556 | 0.3556 | 0.0000 | 0.0000 | 0.3556 | 0.0107 |
| `golden-b39896fd0079b459` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-9800322db70af239` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-de6947dbc06c0971` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-2adb1b12635f2db4` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-92300e460be8fd85` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `golden-e98ea44ae51836d7` | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |

### Each session's mean, their difference against 2 × spread × √(2 ÷ 5), and the between-session component of the spread

Session means 0.962749 and 0.965461. Their difference, 0.002712, is **within** the bound of 0.003644. The variance of the session means beyond what the within-session spread explains is +2.018e-06, a between-session component of 0.001420 as a spread.

The exact null of a difference between two single runs, 10,000 draws with one repeat per question on each side: at a multiple of 2 (a threshold of 0.008148 against a one-run baseline) a reading of an unchanged topic is called worse 2.34% of the time and better 2.59%, inside the 1% to 5% the design aimed at. A fixed margin of 0.01 would refuse 0.81%.

### The band put into use, shown as the scalar ± its spread, if the owner put one into use

**0.9641 ± 0.0029.** The owner put the two measurements into use on `memory-core` after reading this report, with the baseline set to the mean of the ten repeats: `improve loop --adopt-band 20261210T043823Z-da2e1939 20261211T031035Z-593dc5fc --baseline-from mean`, run from the owner's terminal at 2026-12-11T03:27:24Z (the evening of 10 December, Pacific). It is one commit in `knotica-memory`, `21ce31e`, operation `band-adopt`, by a person (the owner, over the command line), and it billed nothing.

| What the vault now holds for `memory-core` | Value |
|---|---|
| Band | in use: spread 0.002881, from 10 repeats over 42 questions, the two measurements above |
| Multiples | 2 for better, 2 for worse, 3 for the recurring alarm (the defaults) |
| Baseline | 0.964105, the mean of 10 runs, at vault commit `9dc7c25`; before the act it was 0.964408 from one run |
| Standard error of a one-run reading against this baseline | 0.003021, so better or worse beyond 0.006042 and the alarm beyond 0.009064 |
| What the status reports | the band `in_use`; the gate `pass` with the verdict `within_noise` (the last reading, 0.964408, is 0.000304 above the baseline); the baseline shown with its 10 runs |

Had the baseline been kept at its one run, the standard error would have been 0.004074 and the thresholds 0.008148 and 0.012221.

### The falsifier's verdict, reached by the rule above (fired, not fired, or cannot tell)

**Cannot tell.** The estimand, the spread of one run's scalar on a 20-question golden set, is 0.004174 with one-sided 95% bounds L = 0.001351 and U = 0.005936. Against the roadmap's 0.005, U is not below it and L is not at or above it. Against 0.00354, the same: cannot tell.

The independence check passed, so the rule's fallback to the spread of runs does not apply.

The independent check on `decision-making`, six pairs of unchanged evaluations at 21 questions: 0.004191 scaled to 20 questions, chi-square 95% interval 0.002701 to 0.009229, one-sided bounds 0.002893 and 0.008028: cannot tell. The rule quotes this interval as 0.00269 to 0.00922; the script computes it from the spread rounded to 0.00409, which moves the last digit. The rule is left as it was fixed, and the reading is the same either way. The two knowledge bases do not give conclusive and opposite readings.

### What the verdict implies by the decision that names it as its refutation (the owner decides any consequence)

The decision that replaces the proposal's fixed margins by multiples of the measured spread names this measurement as what would refute it: a spread at 20 questions below 0.00354 by its one-sided upper bound, at every golden-set size in use. The upper bound here is 0.005936, so the decision is not refuted; and that decision says a "cannot tell" does not refute it either.

What the measurement does show, without deciding anything: the point estimate at 20 questions, 0.004174, sits under the roadmap's 0.005 and over 0.00354, and the interval reaches both sides of each. The second session moved the estimate a great deal (the first alone gave a pooled spread of 0.000950 at 42 questions), because that day the worker's answers changed on a few questions and not only the judge's grades. Ten repeats on one topic are a thin basis: 22.59 effective degrees of freedom, with two questions carrying most of the variance.

Any consequence is the owner's to decide. One has been decided since this was first written: the owner put the band into use on `memory-core` with the baseline at the mean of the ten repeats (the section on the band, above). Whether the roadmap's wording of the falsifier or its line needs a change is still the owner's.
