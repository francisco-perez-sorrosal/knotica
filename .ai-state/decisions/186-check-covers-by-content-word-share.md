---
id: dec-186
draft_id: dec-draft-94d61b95
title: "The check covers by the share of content words and names a vault to search first"
status: accepted
category: behavioral
date: 2026-12-24
summary: "vault action=coverage asks the search with the question's content words; an entry covers exactly when its coverage text holds at least 60% of them by weight, and is close when it does not cover and its score reaches the close threshold. A verdict that names a home or a nearest vault tells its reader to search that vault first and to offer the gap report only when its pages do not answer. The falsifier's cover threshold is no longer applied by the check."
tags: [coverage, routing, search, thresholds, gap]
made_by: agent
agent_type: coordinator
branch: wip-coverage-check-fix
pipeline_tier: full
affected_files:
  - src/knotica/core/catalog/coverage.py
  - src/knotica/core/catalog/thresholds.py
  - src/knotica/mcp_server/server.py
  - scripts/measure_catalog_routing.py
affected_reqs: [REQ-18, REQ-19, REQ-25]
supersedes_in_part: [dec-175]
dissent: "Telling the client to search a named vault gives up the one sentence that kept an agent from stretching a vault over a question it does not cover; a strict check that only ever says covered or not answered is simpler to reason about and loses nothing that step 3.6's measurement of meaning would not return. Refuted if, in use, questions sent to a vault to search first are mostly answered from it rightly."
---

## Context

The owner's "See" read of 2026-12-23 put seven questions to the check on his real catalog, three vaults and seven scored pages. It named the right vault for four of five questions a vault covers and answered `covered` both questions nothing covers. All three wrong answers went to the largest page, which answered one question holding none of its content words: the search's score let function words decide.

Measured the same day on 29 questions asked of that catalog, with no model:

- The cover threshold set on the falsifier's synthetic text does not fit a small listing either way. It lets function-word mass through, and it refuses short exact questions: "What is prospect theory?" is answered that nothing covers it.
- No cut on matched words separates a question a page answers in other words from a question nothing covers. The right entry of the first kind holds 8% to 39% of the question's content words by weight; a wrong entry of the second holds 12% to 53%.
- A cut does separate questions worded like the listing: their right entry holds 67% or more, and no wrong entry reaches 60%.
- With function words set aside, the first listed entry is of the right vault for 19 of 19 questions a page holds, and for 46 of 48 in each half of the falsifier's synthetic questions.

So the order the search gives is reliable where a verdict from words is not, and a cut strict enough to stop the guessing would tell every reader of a differently worded question that it is not answered.

## Decision

The check takes the question's content words from the query builder the headless query already uses, in lower case, each once, and asks the existing search with them. An entry covers exactly when its coverage text holds at least 60% of those words by weight, a word weighing what the search gives it over the listing; the floor of ten words held by one entry alone stays. An entry that does not cover is close when its score reaches the close threshold, unchanged. The three verdicts are unchanged.

A verdict that names a vault as a question's home or as its nearest tells its reader to search that vault first, to answer only from what its pages hold, and to offer the ready gap report when they do not answer. A verdict that names no vault says, as before, that the question is not answered here.

The cut is fixed in a record of its own, committed before a reading on 24 questions sealed before any experiment. The falsifier's record is not changed, and its script keeps the score rule it measured.

The owner chose "Search that vault first" and approved the rule and its design on 2026-12-24, before any test or code was written.

## Considered Options

### Share of content words, and search a named vault first (chosen)

It stops the wrong `covered` answers and keeps the right vault named for every seen question a page holds. It costs one search of a vault for a question that turns out not to be there.

### Share of content words, and "not answered here" for every other verdict

The same cut with the stance unchanged. Wrong `covered` answers stop, and on the seen questions 5 of 19 that a page holds are told they are not answered; on the falsifier's synthetic vaults the check would cover 2 and 4 of 48 in-scope questions per half.

### Function words set aside, the score threshold kept

The smallest change. On the seen questions it still answers `covered` three of five questions nothing covers, on one or two shared content words, and still refuses short exact questions.

### The client judges from the charters

When the words do not decide, the answer would carry the nearest vaults' charters for the client's model to judge. It reads meaning, and `dec-175` set it aside because the outcome is then neither deterministic nor testable offline.

### Wait for step 3.6

O-21 measures a local model against this check on paraphrases. Until then the check would go on guessing on a catalog the owner uses daily.

## Consequences

The check asserts `covered` less often: only for a question worded like the listing. Most real questions come back with a vault to search first, so the check's worth is now mostly in its order, which is what the falsifier's reading at step 3.6 will have to count. A question in an area a charter covers and no page holds reaches that vault only when it uses the charter's words. The answer's `thresholds` and each entry gain a field and `next.act` gains a value, which every reader of the answer must learn. The check now depends on the query builder's list of dropped words, which belongs to the eval's retrieval and is not changed here.

## Prior Decision

`dec-175` decided that an entry covers at or above a cover threshold on the search's score, set by the falsifier's measurement, and that every verdict other than covered says the question is not answered here. Those two clauses are replaced: `covers` is now decided by the share of content words, and a named vault is searched first. Its reversal trigger, "the owner's AC-48 reading routes two of five questions wrongly", was met by the read of 2026-12-23. Everything else in it stands: the search scoped to the catalog's listing, hits mapped to entries, the close threshold at half of the falsifier's cover threshold, the three verdicts, the ready gap report, no model, nothing billed and nothing written.

## Disconfirmation

- **Falsifier.** The sealed reading: more than 1 of its 8 questions nothing covers is answered `covered`, or the right vault is named for fewer than 10 of its 12 questions a page holds. Either sends the rule back to the owner, and the cut is not moved after the reading.
- **Steelmanned runner-up.** Keep "not answered here". A check with two honest answers, covered or not, cannot be misread, never sends an agent into a vault that does not hold the answer, and leaves paraphrase wholly to step 3.6, where it is measured. It was not chosen because the lean install stays lexical after step 3.6, so its users would be told "not answered" for most questions asked in their own words.
- **Reversal trigger.** Step 3.6's reading shows that questions sent to a vault to search first are answered from it wrongly more often than a strict check loses them; or a model is adopted there that makes the cut on words unnecessary.
