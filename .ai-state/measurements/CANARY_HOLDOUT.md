# The canary holdout: the measurement on `memory-core`

**Status:** measured. The canary of `memory-core` was frozen on 2026-12-14, measured in two sessions of five repeats on 2026-12-14 and 2026-12-15, and its band put into use on 2026-12-15 (the owner's dates). The size check's verdict is that one lost question shows; the roadmap's falsifier waits for step 3.2. The rules below were not edited after the first billed repeat. Every command was rehearsed on a copy of the vault first (see "The rehearsal on a copy").
**Date the rules were fixed:** 2026-12-14, in the commit that adds this file, before the first billed canary repeat.
**Topic and vault:** `memory-core` in `knotica-memory`. Every act on a canary is a person's by its class, and on `memory-core` it is the owner's, as is every billed run.
**Who types the acts:** on 2026-12-14 the owner, shown each act below with its cost, told the step's coordinator, an agent, to run them in the owner's stead ("I want you to drive so run them as me"). The coordinator types each command, in the order below, from the owner's checkout and under the owner's credential, and decides none of them. The records say `human` / `owner`: that is what a call from the command line with no declaration is recorded as, and it stands here for the owner's word, not for the owner's hands. The owner reads the review sheet and says what is dropped before the freeze; the coordinator opens no file of the canary's set, its sheet or its staging file.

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

Each act is the owner's, typed as the head of this file says, with `--topic memory-core` on every call. `improve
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
| 4 | On a later day, `improve eval --canary --repeats 5 --ref 9dc7c25` (the commit act 3 ran at, which act 3's closing lines print): preview, then confirmed | as act 3 | one `canary-noise-record` |
| 5 | `improve loop --adopt-band <id of act 3> <id of act 4> --canary --baseline-from mean` | nothing | one `band-adopt` |
| 6 | `improve eval --canary`: preview, then confirmed: the first reading with the band in use | one evaluation | one `canary-record` |
| 7 | `scripts/canary_holdout_numbers.py --eligible-records 148` on the topic's folder: the numbers below and one line for each look, read-only | nothing | none |

The sources are drawn at `9dc7c25`, the commit the main baseline of `memory-core` was measured at,
so every record a canary question is written from exists at the commit both baselines stand on.

### The commands, as typed

Run each from a checkout of the build that carries this step, in one shell whose `KNOTICA_CONFIG`
names the configuration file that has `knotica-memory` as its default vault (the variable holds
for that shell only and changes no stored default). The acts of this measurement are all typed
from the build at `70784f3`, the one the commands were rehearsed at, so that no code changes under
the canary between its sessions. Later builds also take `--vault knotica-memory` on `improve eval`
and `improve freeze`, and print it in every command they suggest; the measurement does not use it. Before the first act: `knotica-memory` is on
its default branch, clean, and up to date with its remote.

**Check before every confirmation:** each preview names the vault it will act on in a row labelled
`vault`. If that row does not read `knotica-memory`, stop: the shell is under another configuration.
A preview makes no request and writes nothing. knotica never pushes a vault: after an act that
commits, push `knotica-memory` by hand.

**The amount to confirm** is the one each preview prints after `--confirm-usd`, typed as it
stands. For the generation it is a ceiling, the same figure whatever seed is drawn. For a look or
a measurement the estimate is what the last run cost, and the amount printed is that estimate and
a quarter: the run stops at what is confirmed, and a measurement confirmed at exactly what the
last one cost starts no fifth repeat about half the time. The run spends what it spends; the
amount only bounds it.

| # | Type | Then |
|---|---|---|
| 0 (optional) | `uv run --extra evals knotica improve eval --topic memory-core --canary --bootstrap --ref 9dc7c25 --size 4` | A trial of the whole write side on four questions, for cents. Read the preview, repeat with `--confirm-usd` and the amount it prints, open the sheet whose path the run prints, run act 2's preview, and confirm nothing: act 1 replaces the staged files. Its spend is reported in the record beside the generation's. |
| 1 | `uv run --extra evals knotica improve eval --topic memory-core --canary --bootstrap --ref 9dc7c25` | Read the estimate (a ceiling: twice the target of 53 accepted candidates, three calls each at their limits), then the same line with `--confirm-usd` and the amount printed. It stops at 53 accepted, at the amount, or at the end of the records, and says which. No seed is passed: it is drawn at random. |
| 2 | `uv run --extra evals knotica improve freeze --topic memory-core --canary` | Read the sheet (`canary.review.md`, at the path act 1 printed) and the summary. To leave candidates out, add `--drop <id> ...` and preview again. Then run the command the preview prints, which carries `--confirm-digest`. A preview that prints no command says what stands in the way. |
| 3 | `uv run --extra evals knotica improve eval --topic memory-core --canary --repeats 5` | Read the preview, then the same line with `--confirm-usd` and the amount printed. Its closing lines print the measurement's id and the next command. |
| 4 | On a later day: `uv run --extra evals knotica improve eval --topic memory-core --canary --repeats 5 --ref 9dc7c25` | As act 3. `9dc7c25` is the commit act 3 ran at (the main baseline's), not the commit act 3 made; act 3's closing lines print this command. Its own closing lines print act 5's command with both ids. |
| 5 | `uv run --extra evals knotica improve loop --topic memory-core --adopt-band <id of act 3> <id of act 4> --canary --baseline-from mean` | Free. It says where the alarm stands afterwards. It prints on the error stream: to keep its lines, keep both streams (`2>&1`). |
| 6 | `uv run --extra evals knotica improve eval --topic memory-core --canary` | Read the preview, then the same line with `--confirm-usd` and the amount printed: the first reading with the band in use. It looks at the commit of the newest main reading, which the preview names. |
| 7 | `uv run --extra evals python scripts/canary_holdout_numbers.py --eligible-records 148 <path of knotica-memory>/memory-core > tmp/canary_holdout_numbers.txt` | Read-only, two seconds. The numbers of the report below and one line for each look. The report is written from that file and from the lines the acts printed, so that nobody opens a file of the canary to write it. `148` is the count of eligible records the generation's preview prints. |

**What to expect to pay, at list prices.** The only authority is each preview. As a guide, from the
rehearsal on a copy: the generation's ceiling was $7.89 and it spent $1.25 in about ten minutes;
each session of five repeats spent $4.70 in about six minutes (act 3 previews near $5.19, scaled
from the last main evaluation, and asks for about $6.49; act 4 previews what act 3 cost and asks
for a quarter more); the first reading spent $0.94 in about a minute. About $12 in all. Inside a
look, `--confirm-usd` and `--max-usd` stop new requests once the bill reaches them; requests
already in flight finish, so the bill can pass the amount by what those cost (a look capped at
$0.05 on the copy stopped at $0.07).

**If an act stops short.** A look that is interrupted, fails or breaches a ceiling is recorded and
counted with its outcome and shows no score; a measurement that stops early is recorded with every
repeat it made, and its pooled numbers exist only from two kept repeats on. A generation that stops short keeps the candidates it paid for; the freeze's
preview then says whether enough were accepted. Nothing is retried by itself.

### The rehearsal on a copy (2026-12-14)

Before any act on `knotica-memory`, every command above was run with real models on a clone of the
vault kept outside it and deleted afterwards: the trial, the generation, the freeze with and
without a drop, two sessions of five repeats on the same day, the adoption, a reading, a look
stopped by its own limit, and the script. It drew its own questions, so nothing of it is the
measurement: none of its numbers is reported below, and the four rules above stand as they were
committed before it. It found five defects in the commands, all fixed before the first real act:
the generation's estimate changed with every draw, so the amount a preview printed was refused
by the run about half the time; the criteria review's output ceiling left no room for the model's
thinking, so three candidates in ten were dropped as unparseable; the amount a look's or a
measurement's preview printed was the bare estimate, which ends a measurement a repeat short
about half the time; the script printed no line for each look; and this file named the commit
of act 4 in words that read two ways.

## Report

Written on 2026-12-15 from the script's output (act 7) and the lines the acts printed. Every
number below is the vault's; none is the rehearsal's.

### Dates and commits

Every act was typed from the build at `70784f3` under CPython 3.13.1, with the owner's metered
key. Judge, generator and reviewer `claude-sonnet-5`; worker `claude-haiku-4-5-20251001`. Times
are UTC, as the records stamp them; the owner's clock (PST) is eight hours behind.

| # | Act | When (UTC) | Wiki read at | Vault commit | Record | Spent |
|---|---|---|---|---|---|---|
| 1 | Generation | 2026-12-14, ended 19:00 | `9dc7c25c` | none | two local files, removed by the freeze | $1.2286 |
| 2 | Freeze | 2026-12-15 04:02 | — | `989be94` | 42 questions, sha256 `0f72e31373556ea9fc3320265606542f198a417b94242ed7b96ecb232fa775b2` | — |
| 3 | First session, 5 repeats | 2026-12-15 04:02:56 to 04:08:07 | `9dc7c25c` | `c833e8f` | measurement `20261215T040806Z-86991e97` | $4.7537 |
| 4 | Second session, 5 repeats | 2026-12-16 00:07:29 to 00:13:30 | `9dc7c25c` (`--ref`) | `15f40d3` | measurement `20261216T001329Z-db25711c` | $4.7557 |
| 5 | Adoption | 2026-12-16 00:13 | — | `6b38192` | band and baseline in the canary's state | — |
| 6 | First reading | 2026-12-16 00:14:00 to 00:15:17 | `3bef923b` | `40be19c` | reading `20261216T001516Z-f6a0d279` | $0.9515 |
| 7 | Numbers | 2026-12-16 00:15 | read-only | none | — | — |

The measurement cost $11.69 at list prices. No trial generation was run on the vault. The two
sessions are twenty hours apart and fall on different days in both calendars: the evening of the
14th and the afternoon of the 15th in PST, the 15th and the 16th in UTC. Each act's commit records
`human` / `owner`, the command line and its own operation, and touched only its own files and the
vault's log. The freeze was typed on the owner's word of 2026-12-14, with no candidate dropped.
The rehearsal on copies cost about $14.50 more and is no part of these numbers.

### The generation, by totals only

Drawn from `9dc7c25c`, where the topic holds 148 eligible records in 11 documents. The run made
60 candidates and accepted 53: the first 42 in the selection order are the set and 11 are spares.
It dropped 7: overlap 5, answer-in-question 1, unparseable 1, and none for any other reason
(not-grounded, not-standalone, living-count, trivial, equal-text, person, unreviewed). Flags raised
for the person: quote-not-found 2, refers-to-document 3, copied-wording 4, answer-in-question 0,
near-duplicate 0. The scrub changed none. No document and no record of a canary in force was left
out. All 11 documents read `unknown` in their provenance, and all 148 records were stored by a
principal of kind `unknown` on 2026-12-05, before stored records carried a principal. It stopped
at its target of 53 accepted, having spent $1.2286 of the $7.894292 confirmed. The nine flagged
candidates were not dropped at the freeze; this record does not say how many of them are among
the 42.

### The canary's first scalar, its pairing, and golden's scalar there

The first reading with the band in use, look 11, is **0.9824 ± 0.0015** (0.982381) at `3bef923b`,
paired with main generation 2, whose golden scalar is 0.9644. The alarm recorded quiet: the canary
is within its noise of its baseline. The canary's baseline (0.9825) stands 0.018 above golden's
(0.9641 ± 0.0029). A gap between the two levels is not evidence of anything: the two sets ask
different questions, written from different material.

### The band: pooled spread, spread of runs, the independence check, the degrees of freedom

| Quantity | Value |
|---|---|
| Repeats kept | 5 + 5 of 10 asked; 42 questions |
| Pooled spread | 0.001480; bootstrap 95% interval 0.000000 to 0.002304 (2,000 resamples of the questions) |
| Its one-sided 95% bounds | L 0.000527, U 0.002173 |
| Spread of runs | 0.001459; chi-square 95% interval 0.001004 to 0.002664; one-sided bounds L 0.001064, U 0.002401 |
| Independence check | passed: the spread of runs is 0.986 times the pooled spread, against a limit of 1.371 |
| Effective degrees of freedom | 20.59 |
| Session means | 0.983048 and 0.982048 |
| Their difference | +0.001000, within 2 × spread × √(2 ÷ 5) = 0.001872 |
| Between-session component | 0.000248 |

The bootstrap's seed is the adoption's, as the stopping rule says:
`53386534032651559179744263745795795965115219992354208535182474165938532284339`. The interval's
lower end is zero and is reported as it falls. The ten repeats took three values, 0.001667 apart,
so the variation rests on few questions, and a resample that draws none of them has no spread at
all.

### The band and baseline put into use

The adoption (`6b38192`) put into use the pooled spread, the independence check having passed:
band **± 0.0015** (0.001480) over 10 kept repeats of 42 questions, with the upper bound 0.002173
stored beside it, and the baseline **0.9825** (0.982548), the mean of the 10 repeats. Both were
taken at `9dc7c25c979a3d604fa12c83a3955e1cc0552426`, the commit the main baseline of `memory-core`
(0.9641 ± 0.0029, ten repeats) was also taken at, so the alarm's two sides stand on one commit.
Multiples: better 2, worse 2, alarm 3. The alarm read "unarmed (no-reading)" after the adoption
and "quiet" after the first reading.

### The loss a one-run reading can show against the mean baseline

| Figure | Scalar | Questions |
|---|---|---|
| Central, at the band | 0.005964 | 0.251 |
| Conservative, at the band's upper bound | 0.008756 | 0.368 |

The product shows the conservative one: "0.0088, about 0.4 questions", the fall the alarm catches
four times in five with one look against a baseline of ten runs at the alarm multiple 3.

### The size check and its verdict

U is 0.002173 and L is 0.000527, against the line 0.005909. U is below the line: **one lost
question shows.** The independence check passed, so the pooled spread and its bootstrap bounds are
the ones used, as the rule says.

### The false-alarm rate of the canary's side, by both methods

Over 40,000 worlds of an unchanged wiki per method, as the share of worlds with at least one fire.
The alarm fires when a one-run reading falls below the baseline by more than 3 × the band ×
√(1 + 1 ÷ 10); the band has 20.59 degrees of freedom. Intervals are 95% (Wilson) and carry the
draws' sampling error only; the records are taken as given.

| Method | Seed | 1 look | 10 looks | 50 looks |
|---|---|---|---|---|
| Simulation | `10204412129235393160` | 0.36% (0.30% to 0.42%) | 3.23% (3.06% to 3.41%) | 12.60% (12.27% to 12.92%) |
| Resampling | `17179800897071502724` | 0.47% (0.41% to 0.54%) | 3.88% (3.70% to 4.08%) | 13.31% (12.98% to 13.65%) |

**The honest figure is the simulated one: 3.23% at 10 looks**, with the resampled 3.88% beside it.
The two differ by 1.20 times at 10 looks, within 1.5 times. A resampling cannot produce a flip
never seen in the recorded repeats, so a resampled figure below the simulated one never replaces
it. None of the 40,000 resampled worlds was left without a band.

- The simulation assumes Gaussian readings of one spread, a band measured with the degrees of
  freedom above, and no shift between sessions.
- The resampling assumes the recorded repeats are the truth, questions independent of each other,
  and a shift between sessions of 0.000248, the measured component, at every look.
- The exact-band figure, Gaussian readings with the band taken as known, is 0.13% a look. It is
  stated as that figure only: the band is measured, not known.
- The rule also fires, with no noise, on a shared shift that moves the canary past its threshold
  while the main scalar stays within its own.
- Damage confined to one record is reached by a canary question in 28.38% of cases (42 ÷ 148).
- The draws were made on CPython 3.13.1 with `gauss`, `gammavariate` and `choices`, which the
  standard library does not promise equal across versions: a figure reproduces on that interpreter
  under the seeds above.

### Every look so far

Eleven looks at this canary set: two measurements of five repeats and one reading. All were taken
by a principal of kind `human`, and all were scored.

| Look | Recorded (UTC) | Kind | Commit | Outcome | Scalar |
|---|---|---|---|---|---|
| 1 | 2026-12-15 04:08:06 | measurement | `9dc7c25c` | scored | 0.984048 |
| 2 | 2026-12-15 04:08:06 | measurement | `9dc7c25c` | scored | 0.980714 |
| 3 | 2026-12-15 04:08:06 | measurement | `9dc7c25c` | scored | 0.982381 |
| 4 | 2026-12-15 04:08:06 | measurement | `9dc7c25c` | scored | 0.984048 |
| 5 | 2026-12-15 04:08:06 | measurement | `9dc7c25c` | scored | 0.984048 |
| 6 | 2026-12-16 00:13:29 | measurement | `9dc7c25c` | scored | 0.982381 |
| 7 | 2026-12-16 00:13:29 | measurement | `9dc7c25c` | scored | 0.984048 |
| 8 | 2026-12-16 00:13:29 | measurement | `9dc7c25c` | scored | 0.980714 |
| 9 | 2026-12-16 00:13:29 | measurement | `9dc7c25c` | scored | 0.982381 |
| 10 | 2026-12-16 00:13:29 | measurement | `9dc7c25c` | scored | 0.980714 |
| 11 | 2026-12-16 00:15:16 | reading | `3bef923b` | scored | 0.982381 |

Look 11 is paired with main generation 2, recorded the alarm as quiet, and carries the
conservative loss figure 0.008756 (0.368 questions). A measurement stamps its repeats with the
time it was recorded, so the five looks of a session share one time.

### What this does and does not show

- **The roadmap's falsifier cannot be evaluated yet.** It asks whether canary and golden ever
  diverge across the arena runs of step 3.2, and no arena has run. What this step records so that
  it can be evaluated then: every look, with its commit, its pairing, the alarm state it recorded
  and the loss it could have seen.
- **The canary's silence does not count yet.** It must first be shown catching a planted overfit.
  The first reading is quiet, and nothing has yet been selected by golden's score, so the reading
  says only that the canary at `3bef923b` is within its noise of its baseline.
- **The size check's verdict holds for one lost question and for this band.** The band holds the
  spread within a session and the small component between two sessions twenty hours apart. A
  shift shared by a whole later session is not in it.
- **The canary reads near its ceiling**, and its ten repeats took three values. Its spread is
  about half the main scalar's (0.0015 against 0.0029), and the bootstrap interval reaches zero.
- **The set was frozen as generated.** No candidate was dropped by a person, the nine flagged ones
  included, and the generator, the reviewer and the judge are one model.
- **Who took the looks.** Every record says `human` / `owner`. The commands were typed by the
  step's coordinator, an agent, on the owner's word, as the head of this file says.
- **Every look is counted, and 11 are spent.** At the alarm multiple 3 an unchanged wiki fires in
  about 3% of runs of 10 looks and 13% of runs of 50. Step 3.2 sets the look budget and the
  multiple from these figures before anything automatic reads the alarm.
- **The acts showed no defect.** The build did not change between the first act and the last.
