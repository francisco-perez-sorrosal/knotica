# Spike: local models for redirecting a question to the vault that covers it

**Date:** 2026-12-19. **Cost:** zero: reading only, no code, no install, no model weights downloaded, nothing billed.
**Verdict:** **nothing measured.** A shortlist of candidates and the design of the measurement that would
decide between them, for roadmap step 3.6. Step 2.3 ships the coverage check as search alone (BM25 over
the catalog's listing, two thresholds, no model), and this record changes nothing in it.

**Why it was asked.** During step 2.3's build the owner asked whether the check should use a fast local
model such as Laya, an open decision model, or the best local alternative. The coordinator's answer was
no for step 2.3 (a decision model's input cannot hold the catalog, its shipped scores are reported
over-confident, and it would add a machine-learning dependency to an install that has none) and that
word-matching search is weakest on paraphrase, which nothing has measured. The owner chose to keep step
2.3 as designed, to record the question as an open decision (`ROADMAP.md` section 4, O-21), and to have
this pass name the candidates now.

**How to read it.** Every number is marked by who measured it; most are the makers' own and none was
found measured independently. The researcher worked from the task stated generically and read nothing of
this repository. A model is adopted only if it wins the measurement below on paraphrased questions by the
margin rule of the catalog's falsifier, and then as an optional extra, never as a requirement of the lean
install.

---

**Date**: 2026-12-19. **Tier**: Spike. **Completed phases**: 1, 3, 4, 4.5, 5 (Phase 2 not run, see Codebase Findings).
Marks: **NV** = could not trace to a primary source. "maker" = the model's own authors measured it. "none" = nobody measured.

## Research Goal

Name the local models worth measuring against a BM25 + two-threshold router on paraphrased questions, and design that measurement.

## Research Questions

1. Which families and named models exist, with primary-source facts?
2. What does the out-of-scope literature say about a reject outcome and thresholds from a small labelled set?
3. What is the evidence for BM25 + dense fusion on short descriptions and short questions?
4. What does each family cost in cold start, stored vectors and install?
5. Which 3-5 to measure, and how to measure.

## Assumptions surfaced

- Interpretation: the router returns one of three outcomes (covered / parent group only / nothing). Today's BM25 + two thresholds is the incumbent and is itself an arm of the measurement.
- Nothing about this repository was searched or fetched; every query used the generic task wording. Phase 2 (codebase) was not run: the brief settles that step 2.3 does not change, and the question is external.
- I did not read Jev's own pages (hosted, closed). Every Jev number below is as quoted inside Laya's own materials.
- Several PDFs would not render through the fetch tool; two (CLINC, the thresholds paper) I read by extracting text locally. Others were read as abstracts only and are marked.

## Codebase Findings

Not explored (Spike, external question). The brief and task statement give the incumbent: BM25 over the descriptions, two thresholds, no model, base install without machine-learning dependencies, destination store byte-deterministic.

## External Findings

### Q1. Candidates by family

Sizes are as stated on the page unless marked. Latency is quoted only where a page states hardware.

| Model | Params / disk | Runtime, install | Max input | Licence | Langs | Published quality (who) | CPU latency, one query (who) | Last release |
|---|---|---|---|---|---|---|---|---|
| **Static** `minishlab/blink-8M` | 7.68M / 31 MB fp32 | model2vec: numpy + tokenizers + Rust backend, no torch | NV | MIT | en | MTEB(eng,v2) mean 55.35, retrieval 38.86, 256d (maker); BEIR-12 decontaminated 46.71 (maker) | none stated | NV (page shows no date) |
| **Static sparse** `minishlab/shimmer` | 76k (page) or 183k (hub) / 851 KB | tokenizer + sparse lookup, no model at query time | NV | MIT | en | BEIR-15 nDCG@10 43.0 vs BM25 41.3; MIRACL-en 36.2 vs 34.6; BRIGHT 17.2 vs 14.2 (maker) | "hundreds of thousands of docs/s", no hardware (maker) | NV |
| Static `potion-base-8M` | 7.56M / NV | model2vec | NV | MIT | en | MTEB avg 51.08 = 91.96% of all-MiniLM-L6-v2's 55.80 (maker) | none | NV |
| Static `blink-multilingual-64M` | 64.0M / 256 MB fp32 | model2vec | NV | MIT | 117 tagged | MMTEB 131 tasks mean 51.60; NanoBEIR-en 47.57 (maker, mteb 2.27.1) | none | NV |
| Static `static-retrieval-mrl-en-v1` (Sentence Transformers) | NV | sentence-transformers | NV | Apache-2.0 (training script) | en | NanoBEIR NDCG@10 0.5032 vs MiniLM 0.5623 (maker, blog 2025-01-15) | ~107,420 sent/s vs 1,739 for MiniLM on i7-13700K, batch throughput not single-query (my arithmetic from the blog's table) | 2025-01 |
| Bi-encoder `BAAI/bge-small-en-v1.5` | 33.4M / NV | ONNX files in repo | 512 | MIT | en | MTEB avg 62.17, retrieval 51.68, classification 74.14 (maker) | none | NV |
| Bi-encoder `all-MiniLM-L6-v2` | 22.7M / NV | ONNX tag | 256 word pieces | Apache-2.0 | en | NanoBEIR 0.5623 (via the static-embeddings post, maker-adjacent) | none on card | NV |
| Bi-encoder `granite-embedding-97m-multilingual-r2` | 97.4M / NV | ONNX and OpenVINO INT8 in repo | 32,768 | Apache-2.0 | 52 trained for retrieval, 200+ pretrain | MTEB v2 English retrieval 50.1 (maker) | none; 2,894 docs/s on H100 only | 2026-04-29 |
| Bi-encoder `google/embeddinggemma-300m` | 0.3B / NV | gated: licence must be accepted on the hub | 2048 | Gemma terms (redistribution terms not read) | 100+ | MTEB(eng,v2) 69.67; multilingual v2 61.15 (maker) | none | paper 2025-09-24 |
| Cross-encoder `ms-marco-MiniLM-L6-v2` | ~22.7M / NV | ONNX tag | NV | Apache-2.0 | en | NDCG@10 TREC DL19 74.30, MRR@10 MS MARCO dev 39.01 (maker) | 1,800 docs/s on a V100 GPU (maker); "~5 ms/pair on a laptop CPU" is one secondary page, NV | NV |
| Cross-encoder `jina-reranker-v1-tiny-en` | ~33M / NV | ONNX export in repo (via mirror) | NV | Apache-2.0 | en | BEIR 48.54 (Jina's own table, seen only in a search snippet: NV) | none | NV |
| Decision model **Laya** `convaiinnovations/laya` | 421M English (ModernBERT-large), 322M multilingual / ~808 MB and ~647 MB downloads | torch is a core dependency; `onnx` extra exists; Python 3.10+ | 512 (English), 1,024 (multilingual), 8,192 with `max_len`, "73,728" for the engine: README and card disagree | Apache-2.0 | en; multilingual "100+" claimed, 45 of 51 tested usable | see below (maker only) | 113 ms/question, 28 threads, Intel Mac Pro; multilingual 192 ms; encoder 0.14 s vs engine 1.45 s on 2 Apple M5 performance cores (all maker) | 0.6.0; date NV |
| Label-aware `knowledgator/gliclass-edge-v3.0` | 32.7M / 131 MB | transformers pipeline; ONNX not mentioned | NV | Apache-2.0 | en | zero-shot avg F1 0.4900 over 14 sets, `snips` 0.5257 (maker) | none (GPU: 97 ex/s on A6000) | paper 2025-08-11 |
| NLI zero-shot `deberta-v3-large-zeroshot-v2.0` | 0.4B | transformers | 512 | MIT base; some variants carry training-data licence caveats, `-c` variants avoid them | en | mean F1 0.673 over 28 datasets (maker) | none | NV |
| Few-shot `SetFit` | body is a sentence-transformer + head | PyTorch, `datasets` | per body | Apache-2.0 | per body | "8 examples per class" (maker) | none | NV |
| Small generative | `gemma-3-270m` QAT GGUF exists (ggml-org); Qwen3-0.6B ~500 MB | llama.cpp / Ollama | n/a | NV | NV | none | no usable number: one secondary page gives 25-36 tok/s for Qwen3-0.6B on Ollama, internally inconsistent | NV |

**Laya, what the repository and card themselves state** (read 2026-12-19; README is 190k characters, I read the first 100k plus a targeted pass over the rest):
- Inputs: a text state plus typed questions (`choice`, `score`, `noul`). Outputs per question: answer, `probabilities`, `answer_confidence`, `prediction_set`, `abstain`, `unbound` (an out-of-distribution flag), `route`.
- Option budget: `MAX_CHOICE_OPTIONS = 100` in `laya/serve.py`; the README's own 77-option example gets "about 3-4 tokens per label". The 512-token English budget cannot hold even two 300-word descriptions, so descriptions cannot be the options; only short names can, or a classifier head fitted on labelled questions.
- Accuracy (maker only; the README states Jev figures are "third-party published, never measured here"): zero-shot base checkpoints are "near chance on typed-decisions" (0.362 vs 0.461 majority baseline); fine-tuned `laya-typed-decisions` 0.766; Banking77 87.5%, ECE 0.028 with a 4B reader on 924 held-out rows; but routed zero-shot Banking77 0.425 vs Jev 0.870 ("above 20 options, Jev leads"). `laya` "collapses outside English" (Khmer 0.000 at 95.2% raw confidence). "Zero-shot on generic public suites a large hosted model leads." The English-only checkpoint fits our case; the 4B/engine path is 1.45 s on CPU and out of budget.
- Calibration (maker): checkpoints ship over-confident; one temperature per question type moves mean ECE 0.466 to 0.081 (`laya`) and 0.314 to 0.106 (multilingual); `fit` is "a head per question over frozen features, seconds"; conformal prediction sets at alpha 0.10 and an abstain line; "no review line can certify 0.95 precision with a 95% bound on fewer than about 50 rows". Also: "Confidence orders decisions; it does not establish that a decision is correct."
- Fine-tuning: README says "on decisions from your own domain is where accuracy jumps"; Kaggle notebook on 2x T4, RLCD training; the card gives no minimum row count.
- Cold start: "startup can take tens of seconds" with the fast-path warm-up; no base load time stated. ONNX: one line (`ONNXAgent.decide_batch`), no numbers, and ONNX "refuses checkpoints that use the parallel option layout".
- Independence: none found; the figures are the authors' on a T4 and an Apple M-series machine. One external per-row result set is cited (zhlei07/open-system-one), which I did not open.

**Routing libraries.** `semantic-router` (aurelio-labs, MIT): routes are example utterances compared in embedding space; one global `confidence_threshold`; a "none" outcome appears only after `router.fit()` on labelled queries including `None` labels; quickstart uses FastEmbed with `bge-small-en-v1.5`. It adds threshold fitting and a none route; it adds nothing to quality beyond the encoder. Torch requirement, release date, per-route thresholds: NV (page silent).

**Noteworthy 2026 items not shortlisted.** OmniDeBERTa (arXiv 2612.11176, 2026-12-07, v2 2026-12-08): compact encoders, embedder 66.3 on MTEB(eng,v2) (maker), weights said to be on the hub, licence of weights NV, params 30M or 115M active; one week old, no independent number. Model2Vec 0.13.0 released 2026-12-12 (PyPI), so the static family is maintained.

### Q2. The "nothing covers it" outcome (literature)

- **CLINC150** (Larson et al., EMNLP-IJCNLP 2019, read from the PDF text): 23,700 queries, 150 intents, 10 domains; full split has 100 train / 20 val / 30 test per intent, and out-of-scope 100 / 100 / 1,000. Strategies: out-of-scope as its own class (oos-train), a threshold on the max class probability (oos-threshold), binary prefilter. Results: classifiers reach 89-97% in-scope accuracy but "struggle to identify out-of-scope queries". BERT oos-threshold on Full: 96.2% in-scope, 52.3% out-of-scope recall; oos-train BERT 96.9% / 40.3%. With the threshold, "several models" gave "erratic results" on the small and imbalanced variants (Rasa 1.0% recall on Small, 0.0% on Imbalanced; SVM 0.0% on Imbalanced). The threshold there was chosen on the validation score, which included 100 out-of-scope validation queries.
- **Threshold transfer** (Khosla and Gangadharaiah, Insights from Negative Results in NLP workshop, 2022, read from PDF): thresholds chosen on a validation set "do not generalize well" to test for distance-based confidence scores (Mahalanobis, cosine); setting aside a hold-out of in-domain validation data for threshold choice fixes it, with relative gains "as high as 100%" and parity with the best open-intent methods on seven datasets.
- **Max-softmax is brittle** (DROID, arXiv 2510.14110, 2025-10-15, read via HTML): threshold grid 0.00-1.00 step 0.02, best 0.70; internally inconsistent about the calibration objective (stated by the page). Preprint, not peer-reviewed as far as I could tell.
- **Calibration then abstain** (Cheng et al., arXiv 2610.00262, v2 2026-11-18, abstract only): two features, the gap between top-2 scores plus a signed lexical score, with a threshold from separate calibration data and an upper bound on error; area under the risk-coverage curve down 15.1% on CLINC150, 15.8% BANKING77, 11.8% HWU64; at a 2% error target an acceptance rule existed in all 30 runs. The out-of-scope handling and calibration-set sizes were not on the page.
- **In-domain out-of-scope is harder than off-domain**: IBM/Apple (arXiv 2301.06544) separates the two; I saw only the search summary: NV. CLINC's out-of-scope queries are off-domain; "nothing covers it" for a vault is often near-domain.
- **Across families**: Laya states raw confidence is over-confident and calibrates by temperature; BM25 scores are unbounded and corpus-dependent; cosine similarity is bounded but its scale differs per model; cross-encoder logits are trained for ranking, not rejection (my reasoning; no source stating otherwise or in support was read).
- **Implication for two thresholds from a small set** (derived, not from a source): (1) thresholds belong to a (model, corpus, N) triple and are not portable; (2) choose them on a split disjoint from the test split; (3) for a zero-error certificate the rule of three gives about 3/n at 95%: certifying a false-accept rate at or below 5% takes at least 60 "nothing" questions with no failure, which is the same order as Laya's "about 50 rows" remark; (4) prefer scale-free features (top-1 minus top-2 gap, rank-normalised scores) over raw scores, as the Cheng et al. and DROID results suggest; (5) report threshold-free AUROC next to the threshold-bound metrics so a bad threshold is not read as a bad model.

### Q3. Lexical plus dense on short descriptions and short questions

- **Direct evidence is thin.** I found no peer-reviewed study of BM25+dense fusion where the documents are 50-300-word destination descriptions and the queries are short questions. Closest items, all weak: SCOUT (arXiv 2608.23992, 2026-08-25, abstract only) fuses BM25 with dense search by RRF over 2,000+ tool descriptions at one company; no retrieval numbers or embedding model on the page. Cheng et al. above add lexical evidence to a neural intent classifier and report a gain. A MDPI paper (vol 8 issue 4 article 91, seen only in a search snippet: NV) says dense retrievers are strong on short queries and weak on specific keywords.
- **Fusion rule.** Bruch, Gai and Ingber, "An Analysis of Fusion Functions for Hybrid Retrieval" (arXiv 2210.11934, v2 2023-05-04; abstract read; venue not confirmed from the page): RRF is sensitive to its parameter, convex combination (CC) beats RRF in and out of domain, is insensitive to the choice of normalisation when learned, and its single weight is sample-efficient to tune. Opposed: Elastic's hybrid-retrieval blog (vendor) argues RRF needs no calibration and optimal CC weights vary across datasets and models; a 2026 earth-observation paper (arXiv 2607.02387, snippet only) sides with min-max CC. For two thresholds on a small set, CC adds a third parameter (alpha) to the same labelled set; RRF adds none but yields rank scores that make threshold-setting awkward (RRF values are tiny and bounded by the list lengths). The decision belongs to the measurement: run CC with alpha tuned on the calibration split and RRF with k=60, and report both.
- **Short-text hybrid is not a retrieval question.** With 50-300 words per destination the dense vectors average over many topics, while the question is one topic; a max over description sentences or an extra vector per "covers" list item may matter more than the fusion rule. No source tests this; it is a measurable arm, not a finding.

### Q4. Fit: cold start, stored vectors, install

- **Cold start.** No primary source gives a load time for any candidate except Laya's "tens of seconds" warm-up note. Static models are an embedding table (blink-8M 31 MB, blink-multilingual-64M 256 MB, shimmer 851 KB), so load is a file read plus tokenizer construction (my reasoning; unmeasured). Transformer ONNX models add session creation and graph optimisation each process (unmeasured here). The measurement must therefore record process start to first answer, cold and warm file cache.
- **Do vectors need storing?** Destination vectors can be computed once and stored for every dense family; for static models a destination vector is cheap enough to recompute at start (N up to a few hundred times ~300 words, a table lookup and mean) which removes the question. Cross-encoders and Laya cannot precompute: they score (question, destination) pairs or run per-question forward passes over option text.
- **Bit-identical across machines and versions: not verified.** No source read states it either way. My reasoning, to be tested rather than assumed: a static model is a gather and a float32 mean, deterministic for fixed library code but sensitive to summation order if the library or BLAS changes; ONNX Runtime float kernels are chosen per CPU instruction set and per version, so last-bit differences across machines are expected. So a byte-deterministic store should not hold raw float vectors as truth. Options for the architect: store a hash of (model id, revision, runtime version) and recompute on mismatch, or quantise to int8 or rounded float16 and compare with a tolerance.
- **Install additions.** Static: `model2vec` needs numpy, tokenizers and its Rust backend; no torch or transformers; Python 3.10-3.13 listed (a 3.14 interpreter is not listed); extras include `onnx`, `distill`, `train`. ONNX bi-encoder and cross-encoder: `onnxruntime` plus a tokenizer package (FastEmbed is the common wrapper; I did not read its page). Laya: torch, transformers 5.x, huggingface_hub 1.x are core; 0.6.0 also pulls `vegaml`. GLiClass, SetFit, NLI: transformers + torch. Generative: a compiled runtime plus a 0.3-0.6 GB GGUF.
- **Generative baseline cost.** Putting N descriptions in a prompt is not feasible: 300 destinations of 50-300 words is 15,000-90,000 words, far past a sub-second CPU prompt-processing budget for a sub-1B model; the usable shape is a top-3 shortlist plus a decision, which needs a first stage anyway. NLI zero-shot likewise needs one forward pass per destination per question (N passes), so it is O(N) and fails at a few hundred destinations (my reasoning).

## Comparative Analysis

| Criterion | BM25 + 2 thresholds (incumbent) | Static + BM25 (blink-8M, shimmer) | ONNX bi-encoder (bge-small) | + cross-encoder rerank (MiniLM-L6) | Laya, fitted | Generative 0.3-0.6B |
|---|---|---|---|---|---|---|
| Install adds | none | numpy, tokenizers, Rust wheel | onnxruntime + tokenizer | same + second model | torch, transformers | llama.cpp + GGUF |
| Paraphrase gain | none | possible, unmeasured | possible, unmeasured | possible on the shortlist only | possible after fitting | possible on a shortlist |
| Reject outcome | threshold on BM25 | thresholds, new scale | thresholds, new scale | ranking logits, not for rejection [certainty: low - reasoning only] | built-in abstain/`unbound` claims, maker-measured | prompt-based, uncalibrated |
| Stored vectors | n/a | cheap to recompute | store or recompute | none | none | none |
| Quality evidence | n/a | maker only, retrieval benchmarks | maker (MTEB), widely used | maker, passage ranking | maker only | none |
| Cold start | none | file read (small) | session creation | two sessions | tens of seconds noted | model load |

### Trade-offs Summary
- **Static**: no neural inference, smallest install, English; quality is retrieval-benchmark-only and maker-reported, and these are new models with no independent number found.
- **ONNX bi-encoder**: strongest evidence base (bge-small is MIT, 33.4M, ONNX in repo); needs onnxruntime and costs load time; no CPU latency from any maker.
- **Cross-encoder**: scores pairs, so cost is k times a forward pass; best as a reranker of a short list; not calibrated for "nothing".
- **Laya**: the only one with built-in abstain and calibration claims, but 421M parameters, torch, small option budget, needs labelled questions, all numbers maker-only.
- **Generative**: highest cost, no calibration, no primary latency.

## Continuous Improvement Signals

### Static-embedding hybrid may supersede BM25-only for paraphrase
- **Current**: BM25 over descriptions with two thresholds (no model).
- **Suggested**: `minishlab/blink-8M` and `shimmer` (MIT, no torch).
- **Why**: shimmer's maker reports beating BM25 on BEIR-15 (43.0 vs 41.3) and MIRACL-en (36.2 vs 34.6) with no neural inference; static models were 107k sentences/s on a desktop CPU in the Hugging Face post. These are document-retrieval numbers, not routing numbers [certainty: low - maker-only, wrong task shape].
- **Costs**: a new dependency and a new threshold scale; no independent evaluation found.
- **Urgency**: evaluate-now at step 3.6, as an optional extra only. **Source(s)**: model pages and HF static-embeddings post, dated above.

## Divergence Map

- **RRF vs convex combination.** Bruch et al. (preprint, tier 2-3): CC beats RRF, tuning is sample-efficient. Elastic (vendor blog, tier 3): RRF needs no calibration, CC weights vary. SCOUT (preprint, tier 3) uses RRF with no numbers. Not settled for short descriptions [certainty: low - no source tests this shape].
- **Laya input budget.** README and card: 512 (English), 1,024 (multilingual), 8,192 (`max_len`), 73,728 ("engine"). The card states the 73,728 figure does not match its own table; unreconciled.
- **Laya on Banking77.** 87.5% (fitted, 4B reader, maker) vs 0.425 (routed zero-shot, maker) vs Jev 0.870 (third party): different settings, not a measurement error; the zero-shot figure is the one that matters if no labelled questions exist.
- **Static-model release dates.** A search summary put potion-base-32M at 2024-01-30; the Hugging Face post is dated 2025-01-15. Treat the summary as wrong; no model page gives its own date: NV.
- **Static speed.** "Up to 30,000 times faster" (model2vec README, no hardware) vs "100x-400x on CPU" (HF post, i7-13700K, batch); my arithmetic vs MiniLM from the same post is ~62x. Use the last.

## Open Questions

- Is there a labelled set of real questions with the three outcomes, or must it be built? Laya, SetFit and the thresholds all need one.
- Are non-English questions in scope for step 3.6? It selects between `blink-8M` and `blink-multilingual-64M` or `granite-...-multilingual-r2`.
- Does the store accept non-bit-identical vectors with a tolerance, or must it hold only recomputable data?
- Which Python versions must the extra support (model2vec lists 3.10-3.13)?
- Discipline consult: none nominated.

## Recommendation (candidates for measurement; the architect decides)

Order tried, cheapest first, each with its kill condition. The incumbent (BM25 + 2 thresholds) is arm 0 and is scored by the same harness.
1. **`minishlab/blink-8M` fused with BM25**, with `shimmer` as a swap-in for BM25. Skip if: it cannot beat arm 0 by the margin rule on the zero-overlap paraphrase stratum, or if the extra's Rust wheel is unavailable on a target platform.
2. **`BAAI/bge-small-en-v1.5` through ONNX Runtime** (MIT, 33.4M, ONNX in repo), dense alone and fused with BM25 (CC and RRF). Skip if: load plus one query exceeds 1 s on the laptop, or it does not beat arm 1.
3. **`cross-encoder/ms-marco-MiniLM-L6-v2` over the top-5 of arm 1 or 2** (Apache-2.0, ~22.7M). Skip if: it does not lift top-1 accuracy by the margin rule, or its scores do not separate "nothing" questions (AUROC no better than arm 2).
4. **Laya English (`laya`) with a fitted head** on labelled questions, destination names as options (not descriptions). Skip if: no labelled set of at least a few hundred questions exists, the extra may not carry torch, or N exceeds 100 options.
5. **Multilingual arm, only if multilingual matters**: `blink-multilingual-64M`, then `granite-embedding-97m-multilingual-r2` (ONNX, Apache-2.0, 2026-04-29). Skip otherwise.
Not shortlisted: NLI zero-shot (O(N) passes), small generative (no first-stage shape, no calibration, no primary latency), `embeddinggemma-300m` (gated hub licence, redistribution terms unread), GLiClass-edge (zero-shot avg F1 0.49, maker, no CPU number; revisit if arm 4 is blocked), OmniDeBERTa (one week old).

### Measurement design

- **Sample size.** Let b and c be the questions only router A and only router B get right. The rule is |b - c| >= max(3, 2 sqrt(b + c)). Let d be the disagreement rate and delta the true accuracy gap to detect. The observed gap clears the rule when N is about 4 d / delta^2 (about 50% power when the true gap equals delta; about 8 d / delta^2 for about 80%; normal approximation, my derivation). Examples: d 0.15, delta 0.05: 240 / 480 questions; d 0.10, delta 0.05: 160 / 320; d 0.20, delta 0.03: about 890 / 1,780. The floor of 3 binds only below 60 questions at delta 0.05. Plan for 300-500 questions per outcome stratum, not per router. Reuse the same questions for every router (paired).
- **Splits.** Calibration split (choose thresholds, alpha) disjoint from test; hold-out within validation as Khosla and Gangadharaiah advise. At least 60 "nothing" questions in calibration for a 5% false-accept certificate by the rule of three; fewer is exploratory.
- **Paraphrase without leaking vocabulary.** (a) Write questions from the destinations' underlying content or from real logs, not from the descriptions; (b) if a model writes them, use a generator unrelated to any model being measured, and give it the content, never the description; (c) drop any question whose BM25 score against its own description exceeds a cutoff fixed in advance, or whose content-word overlap with it exceeds, say, 20%; (d) report results by overlap stratum, with the zero-overlap stratum as the headline; (e) build "nothing" questions in two kinds, near-domain (same vocabulary, not covered) and off-domain; (f) hand-check a sample of 50 for label errors. The target stratum is where BM25 is weak, so the margin rule is computed there, and again overall.
- **Metrics per outcome.** Covered: top-1 destination accuracy and top-3 recall. Group only: the parent group identified when no destination covers it (recall and precision). Nothing: false-accept rate (a "nothing" question sent to a destination) as the primary, plus recall of "nothing". Report the 3x3 confusion matrix, macro-F1, and threshold-free AUROC for covered vs not-covered and for group vs nothing. Weight false accepts higher than misses if the owner says so, and fix the weighting before looking at results.
- **What to record** so a later reading compares: model id and hub commit SHA, file sha256, runtime and version (onnxruntime, model2vec, numpy), tokenizer version, quantisation, embedding dimension and truncation, query and document prefixes, max length, fusion rule and alpha or k, thresholds with the split and method that chose them, description set hash, question set hash and generator, seed, hardware (CPU model, threads, OS), install size (wheels plus weights), cold start (process start to first answer; median and p95 of at least 10 runs; file cache cold and warm), warm per-query latency, peak resident memory, and per-question top-k with raw scores so any metric can be recomputed. Store the date and the incumbent's numbers in the same file.

## Sources (all fetched 2026-12-19 unless noted)

- [Laya repository README](https://github.com/NandhaKishorM/laya) (undated; PyPI 0.6.0) and [model card](https://huggingface.co/convaiinnovations/laya): inputs, outputs, budgets, accuracy, calibration, latency (maker).
- [Laya on PyPI](https://pypi.org/project/laya/): 0.6.0, torch core, extras, no dates.
- [Static embeddings post, 2025-01-15](https://huggingface.co/blog/static-embeddings); [potion-base-8M](https://huggingface.co/minishlab/potion-base-8M); [blink-8M](https://huggingface.co/minishlab/blink-8M); [blink-multilingual-64M](https://huggingface.co/minishlab/blink-multilingual-64M); [shimmer](https://huggingface.co/minishlab/shimmer); [model2vec repo](https://github.com/MinishLab/model2vec); [model2vec PyPI, 0.13.0, 2026-12-12](https://pypi.org/project/model2vec/).
- [bge-small-en-v1.5](https://huggingface.co/BAAI/bge-small-en-v1.5); [all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2); [granite-embedding-97m-multilingual-r2, 2026-04-29](https://huggingface.co/ibm-granite/granite-embedding-97m-multilingual-r2); [embeddinggemma-300m](https://huggingface.co/google/embeddinggemma-300m); [ms-marco-MiniLM-L6-v2](https://huggingface.co/cross-encoder/ms-marco-MiniLM-L6-v2); [GLiClass-edge-v3.0](https://huggingface.co/knowledgator/gliclass-edge-v3.0); [deberta-v3-large-zeroshot-v2.0](https://huggingface.co/MoritzLaurer/deberta-v3-large-zeroshot-v2.0); [SetFit](https://github.com/huggingface/setfit); [semantic-router](https://github.com/aurelio-labs/semantic-router).
- [CLINC150 paper, EMNLP-IJCNLP 2019](https://aclanthology.org/D19-1131.pdf) and [dataset repository](https://github.com/clinc/oos-eval); [Khosla and Gangadharaiah, 2022](https://aclanthology.org/2022.insights-1.3.pdf); [DROID, 2025-10-15](https://arxiv.org/html/2510.14110v1); [Cheng et al., v2 2026-11-18](https://arxiv.org/abs/2610.00262); [Bruch et al., 2022/2023](https://arxiv.org/abs/2210.11934); [SCOUT, 2026-08-25](https://arxiv.org/abs/2608.23992); [OmniDeBERTa, 2026-12-07](https://arxiv.org/abs/2612.11176).
- Search-snippet only (NV): jina-reranker-v1-tiny-en table, IBM/Apple OOS paper 2301.06544, MDPI 8/4/91, arXiv 2607.02387, Elastic hybrid-retrieval blog, Qwen3-0.6B Ollama numbers.
