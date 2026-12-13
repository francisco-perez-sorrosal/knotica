# Retrieval diagnostics: the roadmap's falsifier, measured on the owner's three vaults

**Date:** 2026-12-10. **Cost:** zero billed calls; no model was reached. **Writes:** none seen: each vault's head and `git status --porcelain` are the same before and after.
**Build:** knotica at `f03df7bda5dc2258d6e26c7803ac746ceb41e51e` (branch `wip/retrieval-diagnostics`; the branch was later rebased onto step 1.3's landing, where the same change is `49e36043b0bb32e55472086336dd7f29c9130c5d`), served from the worktree with
`uv run --extra evals knotica ...`, not an installed copy. The worktree held one uncommitted file, `.ai-state/observations_summary.jsonl`, unrelated to the code that ran.
**Method:** `knotica improve diagnose --vault <name> --topic <topic> --json` once per topic of the population, and once more with
`--generation 3` on `decision-making`; each vault's head and `git status --porcelain` read before and after. Nothing else was run against a vault. The three
vaults' roots were given by the coordinator; the configuration file was not read.

| Vault | Head commit (both captures) | Changed files (both captures) |
|---|---|---|
| `agentic-systems` | `329c31f2f01792abfe318f5ea131a8b8a233bdb4` | none |
| `decision-making` | `c0e87d3cae9f7cfdb48a07f72c3fa059c531a4b0` | none |
| `knotica-memory` | `115898e988d9ad083a901584c736ac5d3f66e6eb` | none |

The roadmap's falsifier for this step reads: "If recall is at ceiling on every topic, the diagnostic can wait for step 3.6". It does not fire. The numbers follow.

---

## The rule, fixed on 2026-12-09 before the product measured

The rule was fixed before the product's code measured anything, and it was not blind: the coordinator and the researcher had already seen scratch numbers from read-only scripts that were not the product's code (recall of 0.976 on `memory-core`, 0.881 on `decision-making` and 1.000 on `agentic-systems` at their newest generations), and the specification says so. This measurement returns the same three values.

Quoted from the specification's requirement for the falsifier's rule (the text inside its quotation marks). It is one line:

```
Population: every topic, of every vault the owner's knotica configuration names on the machine that measures (on 2026-12-09 `agentic-systems`, `decision-making` and `knotica-memory`), whose `eval-runs` folder holds at least one generation. Reading: each such topic's newest generation (the highest number) and its `recall` as `knotica improve diagnose` reports it with its defaults: for each question that cites at least one page, the share of its cited pages found anywhere in its recorded trace, averaged over those questions. Ceiling: 1.0, the most recall can be, every cited page of every such question retrieved; no margin below it. Fired (the diagnostic could have waited for step 3.6): every topic of the population has a diagnosed newest generation with a `recall` of 1.0. Not fired: at least one topic of the population has a diagnosed newest generation with a `recall` below 1.0. Cannot tell: otherwise, that is, the population is empty, or no diagnosed newest generation is below 1.0 while at least one topic's newest generation is skipped or has no question that cites a page. A topic with a single generation counts like any other, its one generation being its newest. A question that missed a cited page and scored full marks counts against the ceiling, as recall does not read the score. Earlier generations do not enter the verdict; they are reported beside it.
```

Both texts were extracted by one Python command each (the line of the step's specification that begins `**the system's** records apply this rule`, in the pipeline's plan while the step is built and archived under `.ai-state/specs/` when it lands, cut between
`verbatim: "` and its last `"`; and the line between the two fences above, in this file) and compared with `diff`; the command printed nothing.

## Verdict by the rule: not fired

| Topic | Newest generation | Diagnosed | Recall | Below 1.0 |
|---|---|---|---|---|
| `agentic-systems` | 6 | yes | 1.0000 | no |
| `decision-making` | 23 | yes | 0.8810 | yes |
| `memory-core` | 2 | yes | 0.9762 | yes |

Two topics of the population have a diagnosed newest generation with a recall below 1.0, which is the rule's condition for not fired. No generation of any topic was skipped, so
the rule's third branch ("cannot tell") has nothing to rest on. `agentic-systems` is at the ceiling at its newest generation (and at no earlier one; see its series), so judged on that topic alone the falsifier would have fired; on the population it does not.

### Population

A topic is in the population when its folder holds `.knotica/eval-runs` with at least one generation folder, read by a directory listing of each root.

| Vault | Topics in the population | Folders listed | Generation folders |
|---|---|---|---|
| `agentic-systems` | `agentic-systems` | `agentic-systems`, `sources` | 2, 3, 4, 5, 6 |
| `decision-making` | `decision-making` | `decision-making`, `notes`, `sources` | 2 to 16, 18 to 23 (no folder 17) |
| `knotica-memory` | `memory-core` | `build-journal`, `memory-core`, `sources` | 2 |

`build-journal` (in `knotica-memory`) has no `eval-runs` folder and is outside the population. No topic has a folder for generation 1, and `decision-making` has none for generation 17, so none is listed: a missing folder is not a skipped generation, the diagnostic lists the folders that exist. The step's research found that a baseline probe writes a metrics record and no manifest, which would account for generation 1; the cause for generation 17 was not established, here or there. No generation of any topic is `skipped`: every stored manifest read. Had one not, its reason would be recorded here before anything is built on it.

---

## Each topic's generations

Every figure is the product's, from the call's JSON (`k` is 5 on every generation). Recall is the share of cited pages found in the stored trace, averaged over the questions that cite a page.

### `agentic-systems` (25 questions, one dataset digest throughout)

| Generation | Questions | Recall | Mean reciprocal rank | Lost marks | knowledge_absent | not_retrieved | synthesis_wrong | unclassified | Missed without loss |
|---|---|---|---|---|---|---|---|---|---|
| 2 | 25 | 0.6400 | 0.5067 | 7 | 0 | 6 | 1 | 0 | 3 |
| 3 | 25 | 0.6400 | 0.5067 | 7 | 0 | 6 | 1 | 0 | 3 |
| 4 | 25 | 0.6400 | 0.5067 | 5 | 0 | 4 | 1 | 0 | 5 |
| 5 | 25 | 0.6400 | 0.5067 | 7 | 0 | 6 | 1 | 0 | 3 |
| 6 | 25 | 1.0000 | 0.9467 | 1 | 0 | 0 | 1 | 0 | 0 |

### `decision-making`

The dataset digest changes once, between generations 2 and 3 (9 questions, then 21); generations 3 to 23 share one. Generation 3 is the evaluation that followed the new golden set.

| Generation | Questions | Recall | Mean reciprocal rank | Lost marks | knowledge_absent | not_retrieved | synthesis_wrong | unclassified | Missed without loss |
|---|---|---|---|---|---|---|---|---|---|
| 2 | 9 | 1.0000 | 0.9259 | 1 | 0 | 0 | 1 | 0 | 0 |
| 3 | 21 | 0.4524 | 0.4444 | 13 | 11 | 0 | 2 | 0 | 0 |
| 4 | 21 | 0.9048 | 0.9206 | 8 | 0 | 1 | 7 | 0 | 2 |
| 5 | 21 | 0.9048 | 0.9206 | 8 | 0 | 1 | 7 | 0 | 1 |
| 6 | 21 | 0.8810 | 0.9206 | 8 | 0 | 1 | 7 | 0 | 3 |
| 7 | 21 | 0.8810 | 0.9206 | 9 | 0 | 1 | 8 | 0 | 2 |
| 8 | 21 | 0.8810 | 0.9286 | 8 | 0 | 1 | 7 | 0 | 3 |
| 9 | 21 | 0.8810 | 0.9286 | 10 | 0 | 1 | 9 | 0 | 2 |
| 10 | 21 | 0.8810 | 0.9206 | 9 | 0 | 1 | 8 | 0 | 2 |
| 11 | 21 | 0.8810 | 0.9206 | 10 | 0 | 1 | 9 | 0 | 3 |
| 12 | 21 | 0.8810 | 0.9286 | 9 | 0 | 1 | 8 | 0 | 3 |
| 13 | 21 | 0.8810 | 0.9286 | 8 | 0 | 1 | 7 | 0 | 3 |
| 14 | 21 | 0.8810 | 0.9286 | 8 | 0 | 1 | 7 | 0 | 3 |
| 15 | 21 | 0.8810 | 0.9286 | 8 | 0 | 1 | 7 | 0 | 3 |
| 16 | 21 | 0.8810 | 0.9286 | 8 | 0 | 1 | 7 | 0 | 3 |
| 18 | 21 | 0.8810 | 0.9286 | 8 | 0 | 1 | 7 | 0 | 2 |
| 19 | 21 | 0.8810 | 0.9286 | 9 | 0 | 1 | 8 | 0 | 1 |
| 20 | 21 | 0.8810 | 0.9286 | 9 | 0 | 1 | 8 | 0 | 1 |
| 21 | 21 | 0.8810 | 0.9286 | 7 | 0 | 1 | 6 | 0 | 3 |
| 22 | 21 | 0.8810 | 0.9286 | 8 | 0 | 1 | 7 | 0 | 3 |
| 23 | 21 | 0.8810 | 0.9286 | 7 | 0 | 1 | 6 | 0 | 3 |

### `memory-core` (one generation)

| Generation | Questions | Recall | Mean reciprocal rank | Lost marks | knowledge_absent | not_retrieved | synthesis_wrong | unclassified | Missed without loss |
|---|---|---|---|---|---|---|---|---|---|
| 2 | 42 | 0.9762 | 0.9127 | 9 | 0 | 1 | 8 | 0 | 0 |

---

## The nearest alternatives

Each alternative reading the specification lists, on the numbers above:

| Alternative | Reading on this measurement | Says |
|---|---|---|
| A ceiling with a margin (recall of at least 0.95) | `decision-making` at 0.8810 is below 0.95 | not fired |
| Every generation in place of the newest | `decision-making` is below 1.0 at 20 of its 21 generations (generation 2 is at 1.0000), `agentic-systems` at generations 2 to 5 (0.6400), `memory-core` at its one (0.9762) | not fired |
| Counting only misses that cost marks | `not_retrieved` is 1 at `decision-making` generation 23 and 1 at `memory-core` generation 2 (0 at `agentic-systems` generation 6) | not fired |
| The share of questions with every cited page retrieved | a recall below 1.0 means at least one question has a cited page missing: `decision-making` and `memory-core` are not at 100% | not fired |
| The evidence base's topic alone (`memory-core`) | 0.9762 | not fired |

The fourth row is derived from the recall: the window calls carry no per-question rows, so the counts of the specification's scratch numbers (41 of 42 and 17 of 21) were not recomputed. The ceiling
that would fire the rule on this measurement is one at 0.8810 or lower.

---

## Knowledge-absent questions at generation 3 of `decision-making`

| Source | Count |
|---|---|
| The product (`--generation 3`, rows with outcome `knowledge_absent`; the window call's `causes` says the same) | **11** |
| The research and the specification's recount | 11 |
| The coordinator's | 12 |

The product agrees with the research and the recount. The coordinator's twelve matches the number of the 21 questions that have at least one cited page absent from the vault: 11 `knowledge_absent`
(every cited page absent), plus one `synthesis_wrong` with one of its two cited pages absent and recall 0.5. That is an inference from the rows, not a claim about how the coordinator counted:
by the product's rule a question is `knowledge_absent` only when it lost marks and every one of its cited pages is absent, so that twelfth question is one of the two `synthesis_wrong` questions of that generation.

---

## The vaults, before and after

Each vault's head and `git status --porcelain` were read before the calls and again after the last one. The two captures are identical for each vault (compared with `diff` on the saved captures; it printed nothing).
The default vault was not changed (no `vault` command ran) and no commit was made. `git status --porcelain` showed no changed and no untracked file in any vault, before or after; it does not list files that git ignores, so a write to an ignored path would not show in it.

## Wall time of each call

Measured around the whole `uv run` command, so it holds the start of the interpreter and the import of the package. Every call exited 0 and wrote nothing to standard error.

| Call | Wall time |
|---|---|
| `--vault agentic-systems --topic agentic-systems --json` | 0.53 s |
| `--vault decision-making --topic decision-making --json` | 0.74 s |
| `--vault knotica-memory --topic memory-core --json` | 0.37 s |
| `--vault decision-making --topic decision-making --generation 3 --json` | 0.36 s |

---

## Read again with the final code

The step's verification led to four reworks of the reader after this measurement: existence at a commit is now read exactly for every kind of entry, from one listing of the topic's tree; a generation is read only from a real folder and a regular file, and a failure to read one is that generation's skip reason; the golden set is asked of git under the topic's exact name; git's text is read as UTF-8 in every locale; and a name that cannot be a topic's is refused. On 2026-12-10 the same four calls were made again, read-only, after the second rework (knotica at `a2a125abb5352487158e68d916b177b45c6d4519`) and after the third (`5f0127830982de5222249b27d7fea33773565c01`), and on 2026-12-13 after the fourth (`ce0251d236801ce7a4f17a8383a002d6ccdc6980`), with the same result each time.

| Call | Compared with the answer this record was written from |
|---|---|
| `agentic-systems` | equal in every field |
| `decision-making` | equal in every field |
| `memory-core` | equal in every field |
| `decision-making`, generation 3 | equal in every field |

Each vault's head and `git status --porcelain` were read before and after: no head moved during the run and no file was changed. The heads were `329c31f` (`agentic-systems`) and `c0e87d3` (`decision-making`), as at the measurement, and `6791b9e` for `knotica-memory`, which had gained the commits of step 1.3's two noise measurements, its band and the build journal since; none of them adds or changes an evaluation record of `memory-core`. The verdict and every number above stand for the code that ships.

## What this does not show

- Recall reads the stored traces: three pages from two sources per question. It says whether the cited pages were among them, not whether retrieval would have found them at another depth.
- `agentic-systems` reaches 1.0 at generation 6 after four generations (2 to 5) at 0.64 on one dataset; the record does not say what changed in the vault between them.
- The rule is about recall at the ceiling only. It does not say how much of a topic's lost marks retrieval explains (see below).
- One evaluation per generation: this record cannot say whether a difference of one question between two generations of a topic is more than a repeated run of the same code would move. The specification notes that about a fifth of questions change score between two runs of an unchanged topic (ledger row td-087); the scalar's own run-to-run spread on `memory-core` is the subject of `NOISE_FLOOR.md`, whose runs were pending when this was written.

## For the owner to decide

- The falsifier did not fire. The roadmap's sentence runs one way: recall at the ceiling on every topic would have meant the diagnostic could wait for step 3.6. Recall below the ceiling on two topics does not by itself show that it could not have waited, or that building it now was right. Whether the plan changes is the owner's decision; this record takes none.
- At each topic's newest generation the lost marks are mostly `synthesis_wrong`, not `not_retrieved`: `decision-making` 6 of 7 (1 `not_retrieved`), `memory-core` 8 of 9 (1 `not_retrieved`), `agentic-systems` 1 of 1.
  Whether that bears on what the roadmap does next is the owner's to read; the record only states it.
- `decision-making` holds three questions at its newest generation that missed a cited page and lost no marks (`missed_without_loss`); the diagnostic shows them apart from the lost marks, as the specification asks.
