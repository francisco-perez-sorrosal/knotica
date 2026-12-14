# The canary holdout: the measurement on `memory-core`

**Status:** rules fixed; nothing run. The canary of `memory-core` does not exist yet.
**Date the rules were fixed:** 2026-12-14, in the commit that adds this file, before the first billed canary repeat.
**Topic and vault:** `memory-core` in `knotica-memory`. Every act on a canary is a person's by its class, and on `memory-core` it is the owner's, as is every billed run; no agent generates, freezes, evaluates, measures or adopts.

This file holds the four rules that govern the measurement, then the report. The rules are fixed
here and are not edited after the first billed canary repeat: a verdict reached by changing them is
not a verdict. The report is written from the vault's records, never copied from the research, and
it fills the headings below once the runs are done. "Cannot tell" is a legitimate verdict. The
report holds no canary question, answer, id or per-question result.

## The stopping rule

> Run 5 repeats of the canary of `memory-core` in a first session and 5 more on a later day at the same commit, the second naming the first's commit with `--ref`. Compute the pooled spread, its effective degrees of freedom (the square of the sum of the questions' variances, divided by the sum of each variance's square divided by K − 1, K being the number of kept repeats pooled: the two sessions are pooled as one measurement, as the adoption pools them, each question's variance taken across all their repeats, so that K − 1 is 9 when all ten are kept) and its question-cluster bootstrap (2,000 resamples of the 42 questions with replacement, each carrying its scores in every repeat, drawn from the seed the adoption takes for the band's upper bound, the SHA-256 of the measurement ids sorted and joined by newlines). Stop at 10 repeats whatever the result; report the 95% interval (the bootstrap's 2.5th and 97.5th percentiles) as it falls, a wide interval being a reading and not a reason to run more. Never stop early or extend because of where the spread falls.

## The size check

> Let U and L be the one-sided 95% upper and lower bounds of the pooled spread at 42 questions: the bootstrap's 95th and 5th percentiles, U being the upper bound the adoption stores with the band (the spread itself where the 95th percentile falls below it). One lost question moves the canary by 1 ÷ 42. It shows, with probability 0.8 for a one-run reading against a baseline of 10 runs at the alarm multiple 3, when the spread is under (1 ÷ 42) ÷ ((3 + 0.8416) × √1.1) = 0.00591. Shows: U below 0.00591. Does not show: L at least 0.00591. Cannot tell: otherwise. If the independence check failed, use the spread of runs with its chi-square one-sided 95% bounds.

## The band

> Put into use the spread of the ten pooled repeats as the adoption computes it: their pooled spread when the independence check over all of them passes, their spread of runs when it fails. A difference of the session means beyond 2 × spread × √(2 ÷ 5) changes neither the band nor the baseline; the difference, its bound and the check are reported.

## The false-alarm rate

> State the false-alarm rate of the canary's side by the simulation and by the resampling. Where the two differ by more than 1.5 times at 10 looks, the larger of the two is stated as the honest one, the other beside it; otherwise the simulated figure is, the resampled one beside it. Either way, state beside the resampled figure that a resampling cannot produce a flip never seen in the recorded repeats, so a resampled figure below the simulated one never replaces it.

Two figures differ by more than 1.5 times when the larger is more than 1.5 times the smaller, a
figure of zero against one above zero included, in either direction.

## What is run, in order

Each act is the owner's, in the owner's terminal, with `--topic memory-core` on every call. `improve
eval` and `improve freeze` take no `--vault`: they act on the vault the configuration in force
names as its default, so each is run under the configuration that names `knotica-memory`, as the
noise-floor measurement was, and never by changing the stored default; `improve loop` takes
`--vault`. A preview costs nothing; the amount a run may spend is the one the owner confirms after
reading the preview.

| # | Act | Bills | Commits on `memory-core` |
|---|---|---|---|
| 1 | `improve eval --canary --bootstrap --ref 9dc7c25`: preview, then the confirmed run | up to the amount confirmed | none (two local files git ignores) |
| 2 | Read the review sheet; `improve freeze --canary`: preview, then the command the preview prints | nothing | one `canary-freeze` |
| 3 | `improve eval --canary --repeats 5` (it runs at the commit the main baseline records): preview, then confirmed | about five cold evaluations of 42 questions | one `canary-noise-record` |
| 4 | On a later day, `improve eval --canary --repeats 5 --ref <the commit of act 3>`: preview, then confirmed | as act 3 | one `canary-noise-record` |
| 5 | `improve loop --adopt-band <id of act 3> <id of act 4> --canary --baseline-from mean` | nothing | one `band-adopt` |
| 6 | `improve eval --canary`: preview, then confirmed: the first reading with the band in use | one evaluation | one `canary-record` |
| 7 | `scripts/canary_holdout_numbers.py` on the topic's canary folder: the numbers below, read-only | nothing | none |

The sources are drawn at `9dc7c25`, the commit the main baseline of `memory-core` was measured at,
so every record a canary question is written from exists at the commit both baselines stand on.

### The commands, as typed

Run each from a checkout of the build that carries this step, in one shell whose `KNOTICA_CONFIG`
names the configuration file that has `knotica-memory` as its default vault (the variable holds
for that shell only and changes no stored default). Before the first act: `knotica-memory` is on
its default branch, clean, and up to date with its remote.

**Check before every confirmation:** each preview names the vault it will act on in a row labelled
`vault`. If that row does not read `knotica-memory`, stop: the shell is under another configuration.
A preview makes no request and writes nothing. knotica never pushes a vault: after an act that
commits, push `knotica-memory` by hand.

| # | Type | Then |
|---|---|---|
| 0 (optional) | `uv run --extra evals knotica improve eval --topic memory-core --canary --bootstrap --ref 9dc7c25 --size 4` | A trial of the whole write side on four questions, the first time real models meet the generator and the reviewer. Read the estimate, repeat with `--confirm-usd <estimate>`, open the sheet whose path the run prints, run act 2's preview, and confirm nothing: act 1 replaces the staged files. Its spend is reported in the record beside the generation's. |
| 1 | `uv run --extra evals knotica improve eval --topic memory-core --canary --bootstrap --ref 9dc7c25` | Read the estimate (a ceiling: twice the target of 53 accepted candidates, three calls each at their limits), then the same line with `--confirm-usd <estimate>`. It stops at 53 accepted, at the amount, or at the end of the records, and says which. No seed is passed: it is drawn at random. |
| 2 | `uv run --extra evals knotica improve freeze --topic memory-core --canary` | Read the sheet (`canary.review.md`, at the path act 1 printed) and the summary. To leave candidates out, add `--drop <id> ...` and preview again. Then run the command the preview prints, which carries `--confirm-digest`. A preview that prints no command says what stands in the way. |
| 3 | `uv run --extra evals knotica improve eval --topic memory-core --canary --repeats 5` | Read the estimate, then the same line with `--confirm-usd <estimate>`. Its closing lines print the measurement's id and the next command, with the commit to name. |
| 4 | On a later day: `uv run --extra evals knotica improve eval --topic memory-core --canary --repeats 5 --ref <commit of act 3>` | As act 3. Keep the measurement id. |
| 5 | `uv run --extra evals knotica improve loop --topic memory-core --adopt-band <id of act 3> <id of act 4> --canary --baseline-from mean` | Free. It says where the alarm stands afterwards. |
| 6 | `uv run --extra evals knotica improve eval --topic memory-core --canary` | Read the estimate, then the same line with `--confirm-usd <estimate>`: the first reading with the band in use. |
| 7 | `uv run --extra evals python scripts/canary_holdout_numbers.py <path of knotica-memory>/memory-core` | Read-only. The numbers of the report below. Keep its output (redirect it to a file): the report is written from it and from the lines the acts printed, so that nobody opens a file of the canary to write it. |

**What to expect to pay, at list prices.** The only authority is each preview. As a guide: one
evaluation of the 42 golden questions of `memory-core` cost $1.04 in the noise-floor measurement
(ten repeats for $10.42), and a canary look asks 42 questions with the same retrieval and models,
so acts 3 and 4 should preview near $5.20 each and act 6 near $1.04. Generation has never been run
against real models, so it has no measured cost; its preview is a ceiling and the run stops well
short of it when most candidates are accepted. Inside a look, `--confirm-usd` and `--max-usd` stop
new requests once the bill reaches them; requests already in flight finish, so the bill can pass
the amount by what those cost.

**If an act stops short.** A look that is interrupted, fails or breaches a ceiling is recorded and
counted with its outcome and shows no score; a measurement that stops early is recorded with every
repeat it made, and its pooled numbers exist only from two kept repeats on. A generation that stops short keeps the candidates it paid for; the freeze's
preview then says whether enough were accepted. Nothing is retried by itself.

## Report

Not written: nothing has been run. Each heading is filled from the vault's records and the
script's output once the acts above are done.

### Dates and commits

### The generation, by totals only

The commit drawn from; candidates, accepted, drops by reason, flag counts; how many the scrub
changed; how many documents and in-force records were left out; how many documents read `unknown`
in their provenance and how many records each kind of principal stored; the spend and why it
stopped. No seed, no coverage by document, no document's name.

### The canary's first scalar, its pairing, and golden's scalar there

With the note that a gap between the two levels is not evidence of anything.

### The band: pooled spread, spread of runs, the independence check, the degrees of freedom

The pooled spread with its question-cluster bootstrap 95% interval; the spread of runs with its
chi-square interval; the independence check; the effective degrees of freedom; each session's
mean, their difference against 2 × spread × √(2 ÷ 5), and the between-session component.

### The band and baseline put into use

With the upper bound stored and the commit both baselines were taken at.

### The loss a one-run reading can show against the mean baseline

Both figures, in scalar and in questions; the conservative one is the one shown by the product.

### The size check and its verdict

### The false-alarm rate of the canary's side, by both methods

Over 40,000 worlds of an unchanged wiki each, with the seeds recorded, as the share of worlds with
at least one fire, for 1, 10 and 50 looks; the figure stated as the honest one by the rule above;
the Gaussian 0.13% a look stated beside them as the exact-band figure only; that the rule also
fires, with no noise, on a shared shift that moves the canary past its threshold while the main
scalar stays within its own; the share of damage confined to one record that a canary question
reaches (42 ÷ 148).

### Every look so far

Each reading and each repeat of a canary measurement, every attempt included: its date, commit,
the kind of principal that took it, its outcome, its scalar when scored, and, for a reading, its
paired generation, the alarm state and reason it recorded and the conservative loss figure.

### What this does and does not show

The roadmap's falsifier cannot be evaluated before the arena runs of a later step; what this step
records so that it can be then (each look with the loss it could have seen); and that the canary
must first be shown catching a planted overfit before its silence counts.
