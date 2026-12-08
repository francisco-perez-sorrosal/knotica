# Noise floor of the scalar: the measurement on `memory-core`

**Status:** pre-registered, runs pending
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

### Repeats and sessions run, each session's date, and their cost at list prices

### Pooled spread at 42 questions, with its question-cluster bootstrap 95% interval

### Spread of runs, with its chi-square interval, and the independence check

### Effective degrees of freedom

### Spread scaled to 20 questions, with its interval; the spread over subsets of 20 of the 42 questions as a secondary reading

### Each question's flip rates and variance share; how many moves changed the answer and how many changed only its grade

### Each session's mean, their difference against 2 × spread × √(2 ÷ 5), and the between-session component of the spread

### The band put into use, shown as the scalar ± its spread, if the owner put one into use

### The falsifier's verdict, reached by the rule above (fired, not fired, or cannot tell)

### What the verdict implies by the decision that names it as its refutation (the owner decides any consequence)
