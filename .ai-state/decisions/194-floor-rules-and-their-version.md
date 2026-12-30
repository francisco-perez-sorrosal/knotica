---
id: dec-194
draft_id: dec-draft-b1098839
title: "What each floor decides, the version of its rules, and that only a trial a person applied clears a lost source"
status: accepted
category: behavioral
date: 2026-12-26
summary: "The four floors decide as the owner approved on 2026-12-26: a claim cites a stored source itself; a quotation of five words or more matches by four rules in order and never by likeness; lint may add no finding; no cited source is lost and no stored body changes. Only a guillotine trial whose newest commit names a person clears a loss. A commit that names no one asks for a look. The rules carry a whole-number version that a pinned test ties to their code."
tags: [floors, quotations, citations, guillotine, lint]
made_by: agent
agent_type: systems-architect
branch: wip-deterministic-floors
pipeline_tier: full
affected_files:
  - src/knotica/core/floors/traceability.py
  - src/knotica/core/floors/quotations.py
  - src/knotica/core/floors/structure.py
  - src/knotica/core/floors/preservation.py
  - src/knotica/core/floors/folding.py
  - src/knotica/core/floors/verdict.py
affected_reqs: [REQ-02, REQ-03, REQ-04, REQ-05, REQ-06, REQ-07, REQ-10]
dissent: "The quotation rule was shaped on the pages it will be read on, and its five-word bound and its exemption for the wiki's own words fit those pages; on another vault a set-off phrase may fail and a short false quotation passes. Refuted by the falsifier's own rule: 4 wrong among the first 10 audited failures, 5 in 20 or 7 in 30."
---

## Context

The owner approved the floors' rules at the review of the specification, and changed one: a lost source is cleared by "a trial a person applied". Recording an applied trial is a `write` act, so an agent may do it. A trial names a claim and passages, not a source, and its file does not say who applied it.

The rules will change: the falsifier exists to change them. A stored verdict must say which rules gave it.

## Decision

1. **The rules are those of REQ-02 to REQ-07.** They are not restated here.
2. **Folding is a closed list**, by composition (NFC) and named folds. Compatibility folding (NFKC) is not used: it turns a raised figure into a plain one.
3. **No likeness score decides anything.**
4. **Who applied a trial is read from git:** the newest commit that wrote the trial's record as it now stands, through the one reader of trailer blocks. It counts as applying the trial only when its message holds exactly one trailer block and that block names the guillotine's own operation. Such a block that names `human` clears; one that names another kind clears nothing and is named; anything else (no block, two blocks, another operation) asks for a look.
5. **A trial applied twice belongs to whoever applied it last**, through the guillotine's own operation. A repair that restores a trial's record applies nothing. A commit that only renames the record and carries a person's complete guillotine block reads as that person's apply; no route of knotica makes one, and the reference states it as a limit.
5a. **What a trial clears is what its page shows.** A trial's passage counts only when it is a passage of a page of the topic, cut exactly from the record's own lines at the trial's commit, without what a comment hides.
5b. **Four rules the owner settled on 2026-12-27, after the floors' reviews.** A quotation whose only citation is a source that is not stored fails, wherever else its words stand. A quotation may run across two passages that stand next to each other in its source; only two passages that do not, joined with no mark, fail. A word broken at a line-break hyphen is read as one word, and the false failure of a quotation that starts inside a suspended hyphen is accepted. A stored source is damaged when the bytes of its body differ, readable or not.
6. **The version is a whole number raised by hand.** A test pins a digest of the rule modules' code, lint's and the link reader's included, beside it. The author of a change either raises the version or states that no outcome moves.
7. **The shrink threshold is part of the rules.** Changing it raises the version.

## Considered Options

### Who applied the trial
- **From the newest commit that wrote the record, when it is the guillotine's own (chosen).** Tells the three cases apart, for trials already recorded too. The reviews measured why the operation must be named: a person's repair that restored an agent's record, and a fixup that left only a person's block, each read as the person's apply; and a squashed commit with two blocks named the last one.
- **From the commit that first added the file.** Wrong when an agent's dry run is applied by a person on the same day, since both write one file.
- **From a new field in the trial's record.** Clearer to read, but it changes the guillotine, says nothing of older trials, and repeats what the commit already says.

### The version
- **Raised by hand, held by a test (chosen).**
- **A digest of the code.** Nobody can forget it, but a comment would have every waiting candidate judged again and every stored refusal expire.

## Consequences

- A trial applied before commits named a principal, or recorded by hand, reads look. None exists today: the three trials on the owner's vaults are dry runs and clear nothing.
- A trial's passage holds the lines around its hits. A citation on a later line of a long wrapped bullet may lie outside, and the trial then clears nothing for that source.
- Nothing proves a principal: a caller that declares itself a person is one, as everywhere in knotica, and an apply made with no principal declared is recorded as a person's. A history rewritten by hand can leave a person's block on a trial no person applied.
- The rule for who applied a trial took four reviews and three fixes before the last one passed, within knotica's own operations and one ordinary git command.

## Disconfirmation

- **Falsifier:** the rule in `.ai-state/measurements/FLOORS_FALSIFIER.md`, with its suite of planted faults.
- **Steelmanned runner-up:** checks that only advise, as the nearest live wikis have. The switch keeps that as the default.
- **Reversal trigger:** a stream that reads fired; or step 5.3, which needs a way to shrink a retired source in place that the preservation floor does not fail.
