---
id: dec-195
draft_id: dec-draft-379923c6
title: A citation key is a whole word that holds a year, outside code; the scalar formula goes to v3 and the judge's sample count joins the fingerprint
status: accepted
category: behavioral
date: 2026-12-28
summary: Lint read any small letters followed by four digits as a citation of a stored source, code included, so pages naming the driver pg8000 were scored down. A key is now a whole word with a year from 1500 to 2099, outside fenced blocks and code spans. The count feeds the eval scalar, so SCALAR_FORMULA_VERSION goes 2 to 3 (dec-110's rule), the floors' RULES_VERSION goes 1 to 2, and the judge's sample count joins harness_version in the same range, so baselines and bands are measured again once.
tags: [lint, eval, scalar, instrument, citations, floors]
made_by: user
branch: wip-deterministic-floors
pipeline_tier: lightweight
affected_files:
  - src/knotica/core/lint.py
  - src/knotica/core/links.py
  - src/knotica/evals/scalar.py
  - src/knotica/evals/config.py
  - src/knotica/core/floors/verdict.py
  - tests/test_lint_citation_keys.py
dissent: "The four false findings cost memory-core 0.0122 of its scalar and nobody was misled by them; retiring a ten-run baseline and a canary band, about 20 dollars to measure again, is a high price for a lint fix. Holding the scalar on the old count until an instrument change forced by a model rotation would have cost nothing."
---

# A citation key is a whole word that holds a year, outside code

## Context

dec-011 finds the sources a page cites by the shape of a word: letters, four digits, a tag. Its
falsifier says to narrow the rule if real vaults gather false findings. They did: on 2026-12-28 all four
of the findings of this kind in the owner's three vaults were the Python driver `pg8000`, in a code span
each time, and no finding was true. The first audited false failure of the deterministic floors was the
same word, and a floor may come to refuse work.

Lint's count is an input of the eval scalar. On `memory-core` (49 pages) four findings weigh 0.0122,
against a noise band of 0.0029: fixed silently, the next evaluation would read as four spreads better with
no page changed. The owner decided on 2026-12-05 that a later fix to the linter is recorded as a change of
the instrument, and dec-110 fixes how: the scalar formula's version moves.

## Decision

- A key found in a page's text is a whole word: two small letters or more, a year from 1500 to 2099, then
  small letters, digits and hyphens. A word inside a fenced block or an inline code span is not read, as
  a wikilink there is not. What a page declares under `sources` is a key whatever its shape, as before.
- `SCALAR_FORMULA_VERSION` goes from 2 to 3. The expression is unchanged.
- The judge's sample count joins `harness_version` in the same range (`td-107`, which waited for the next
  change of the instrument), so both changes cost one measurement and not two.
- The floors' `RULES_VERSION` goes from 1 to 2: a change that newly names `pg8000` failed the structure
  floor and no longer does. Verdicts already audited stand as they were counted.

## Considered Options

### Raise the version, measure once (chosen by the owner)

- Pro: one counting rule everywhere (dec-110), and a gain that is the instrument's is never read as the
  knowledge's.
- Con: `memory-core`'s ten-run baseline and band (10.42 dollars at list prices) and its canary's band
  (9.51) go out of use when this build is installed, until the owner measures again. The next evaluation
  of `decision-making` starts a new baseline instead of comparing.

### Fix lint and let the scalar count by the old rule for now

- Rejected: two counts of one thing would disagree on four pages, which dec-110 exists to prevent, and the
  old rule would have to be removed later at the same price.

### Leave lint, and have the structure floor pass over such findings

- Rejected: status, doctor and the score would go on reporting four faults that are none.

### For the rule itself: mask code only, or ask for a year only

- Either clears today's four findings. Both were taken, because each change of this rule costs a
  measurement: masking alone leaves `pg8000` in plain text, and the year alone leaves `es2022` in code.
  Checked on the three vaults: none of the 1,269 stored keys loses its shape, and no key a page's text
  cites without declaring it stops being read.

## Consequences

- A key named only in code, of a source that is not stored, is no longer reported. The traceability floor
  never took a key in code for a citation, so the two now agree.
- A name with a year in plain text (`ubuntu2004`) is still reported. The reference says so.
- A key between underscores (`_wang2024awm_`) is read as part of a longer word and is not checked.
- Every stored baseline, band and scalar taken before this reads as another instrument's.

## Disconfirmation

- **Falsifier:** a false finding of this kind on a real vault after this change, or a page that outran its
  evidence and went unreported because its key stood in code.
- **Steelmanned runner-up:** read only the declared `sources`. On these vaults the text adds almost
  nothing the frontmatter lacks. It loses the page that cites in its text and forgets to declare, which is
  the case dec-011 was written for.
- **Reversal trigger:** a third narrowing of the shape. The shape would then be the wrong instrument, and a
  citation should be a link (as the ingest prompt already asks).
