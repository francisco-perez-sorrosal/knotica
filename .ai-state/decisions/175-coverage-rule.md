---
id: dec-175
draft_id: dec-draft-254ea041
title: "The answerability check scores the catalog's listing with the existing search and two thresholds"
status: accepted
category: behavioral
date: 2026-12-19
summary: "vault action=coverage searches the catalog with topic=vaults, so corpus statistics are the listing's alone; maps vault.md and topics/<t>.md hits to entries; an entry covers at or above the cover threshold (set by the falsifier's measurement) and is close at or above half of it; the verdict is covered, no_topic or uncovered, with a ready gap_report for the last two. No model, nothing billed, nothing written."
tags: [coverage, routing, search, thresholds, gap]
made_by: agent
agent_type: systems-architect
branch: wip-vault-catalog
pipeline_tier: full
affected_files:
  - src/knotica/search/ripgrep.py
  - src/knotica/mcp_server/tools_gaps.py
affected_reqs: []
superseded_in_part_by: [dec-186]
dissent: "A model judging coverage would read meaning where BM25 reads words, and a client-side judgement would let the client's LLM decide how well; both lose determinism and testability, and the first bills. Refuted if the owner's questions after landing are routed wrongly mostly because of wording rather than coverage text."
---

## Context

The owner decided the check decides from search alone and asks no model, and that nothing covering is a threshold the measurement sets. BM25 scores are corpus-relative; the search's statistics follow its topic scope (_corpus_stats over scan_dirs).

## Decision

core/catalog/coverage.py validates the question (1 to 1,000 code points), resolves the catalog (else answers no_catalog), searches with topic=vaults paging while scores stay at or above close, maps hits through the stamp's folders, sorts by REQ-18's order, lists at most twenty, derives the verdict and the ready report, and states both thresholds (core/catalog/thresholds.py, one declaration).

Fitted to the trials of 2026-12-19. The scanned folder vaults/ holds only coverage texts: what the check never scores lives in about/<folder>.md at the catalog's root, so the search's corpus statistics are the coverage texts' alone and a word found only there is no hit (trial T1 found the about pages moving every score). SCHEMA.md and log.md move no score under topic=vaults (identical to four decimals with a 3-line and a 5,002-line log), so the log is the transaction's ordinary dated entry and the fixed-form log fallback is withdrawn.

## Considered Options

### Search scoped to the listing, two thresholds (chosen)

Deterministic, free, testable from the answer alone.

### Search over the whole catalog

SCHEMA.md and the growing log.md would move every score with history.

### A server-side model

Billed, two-phase, untestable offline.

## Consequences

Positive: scores depend only on the listing. Negative: lexical; a question worded unlike the coverage text is not covered; scores move when a vault is added.

## Amended during the build

What the build fixed in the rule's open places, 2026-12-21.

- **The cover threshold is 2.8935**, set by the first reading at 100 pages, and the close threshold is half of it. `core/catalog/thresholds.py` holds the one declaration; a test reads the record's number and asserts the module equals it.
- **The floor of ten unique words is a count**: the words of the question, split on white space and lowercased, that occur in one entry's text and in no other's.
- **A vault the build could not read is listed and never chosen**, recorded in the decision of that title.
- **The check asks the search in process.** The question never reaches a child process's command line, so a question holding a control character is answered and not a crash.
- **The answer's freshness message is bounded** to the first five names of each list and a count of the rest, so the answer stays under 8 KB with sixty vaults.

## Disconfirmation

- **Falsifier.** Refuted if, on the falsifier's reading half, routing through the check is no more accurate than routing directly (b at most c) at step 3.6's sizes; and, for the scoping, if two catalogs with the same listing and different histories give different scores (AC-18).
- **Steelmanned runner-up.** A term-share rule (the fraction of a question's words an entry holds) is easier to read and independent of corpus size; it needs a stop list and per-term searches and still needs a measured cut.
- **Reversal trigger.** The falsifier fires, or the owner's AC-48 reading routes two of five questions wrongly.
