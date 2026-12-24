# The coverage check's cover share: measurement record

**Drafted:** 2026-12-24. **Status:** fixed before the reading; nothing has been read.
**Subject:** the share of a question's content words an entry must hold for the coverage check to say it
covers the question, on the owner's own catalog. **Rule and cut:** approved by the owner on 2026-12-24.

This record is committed before the code that applies the rule and before the reading below. Its rule,
its cut and its two bars do not change after that. A reading that fails a bar goes to the owner; a
change made after the reading is the owner's act and is recorded here as a new dated section, never by
editing what stands above it. `CATALOG_FALSIFIER.md` is a different record: it is not changed, and the
cover threshold it set is no longer applied by the check.

## The rule

- **Content words.** The words the query builder of the headless query keeps (`question_to_search_query`),
  in lower case, each once.
- **Score.** The existing search's score of an entry's coverage text, with the content words as its query.
- **Weight.** A content word weighs ln(1 + (N - n + 0.5) / (n + 0.5)), where N is the number of pages of
  the catalog's listing and n the number of them whose text holds the word, matched as the search matches
  it.
- **Share.** The weight of the content words an entry's coverage text holds over the weight of all the
  question's content words.
- **Covers.** An entry covers the question exactly when its share is at or above the cover share, or when
  the floor of ten words held by that entry alone holds.
- **Close.** An entry that does not cover is close when its score is at or above the close threshold.

## Parameters

| Parameter | Value |
|---|---|
| Cover share | 0.6 |
| Close threshold | 1.4467, one half of the falsifier record's cover threshold; unchanged |
| Floor of words held by one entry alone | 10; unchanged |
| Catalog | the owner's, as built at the time of each reading; its commit is recorded with the reading |

## What the cut was chosen on

29 questions asked of the owner's catalog at `73adef59` (three vaults, seven scored pages) on 2026-12-23,
with the rule above computed outside the product (`tmp/journal-tools/coverage-fix/candidate.py` in the
roadmap worktree, not in git). They are the 14 test questions of 2026-12-22, the seven of the "See"
read and eight short ones written that day. Every one was seen before the cut was chosen, so none of
them is evidence for it.

| # | Question | Held by | Expected | The rule's answer | Best share |
|---|---|---|---|---|---|
| 1 | Why do people prefer a sure gain over a larger gamble with the same expected value? | pages | `decision-making` | nothing covers; nearest `decision-making` | 0.39 |
| 2 | What is satisficing and how does an aspiration level make search stop? | pages | `decision-making` | covered, `decision-making` / `decision-making` | 1.00 |
| 3 | When can knowing less lead to more accurate inferences? | pages | `decision-making` | covered, `decision-making` / `decision-making` | 0.71 |
| 4 | How does the Darwin Gödel Machine validate a change an agent makes to its own code? | pages | `agentic-systems` | covered, `agentic-systems` / `agentic-systems` | 0.93 |
| 5 | What are the forms and functions of memory in LLM agents? | pages | `agentic-systems` | covered, `agentic-systems` / `agentic-systems` | 1.00 |
| 6 | What is the Ralph loop for autonomous coding? | pages | `agentic-systems` | covered, `agentic-systems` / `agentic-systems` | 1.00 |
| 7 | Which data must stay in git and which may live in a database in knotica's memory core? | pages | `knotica-memory` / `memory-core` | covered, `knotica-memory` / `memory-core` | 0.73 |
| 8 | Why does psycopg crash on Wasmer Edge and which Postgres driver works? | pages | `knotica-memory` / `memory-core` | covered, `knotica-memory` / `memory-core` | 0.74 |
| 9 | What did the retrospective of roadmap step 2.1 say went wrong? | pages | `knotica-memory` / `build-journal` | covered, `knotica-memory` / `build-journal` | 0.67 |
| 10 | How do I rotate a signing key in AWS KMS? | nothing |  | nothing covers; no vault near | 0.00 |
| 11 | What is the best sourdough hydration for a beginner? | nothing |  | nothing covers; nearest `decision-making` | 0.12 |
| 12 | How does the transformer attention mechanism scale with sequence length? | nothing |  | nothing covers; nearest `decision-making` | 0.33 |
| 13 | What is a Nash equilibrium and when does a game have one? | a charter's area, no page | `decision-making` | nothing covers; nearest `decision-making` | 0.24 |
| 14 | How should I choose between two job offers? | a charter's area, no page | `decision-making` | nothing covers; nearest `knotica-memory` | 0.47 |
| 15 | When an agent tidies its notes overnight and calls it dreaming, is that real memory consolidation or summarizing with a nicer name? | pages | `agentic-systems` | nothing covers; nearest `agentic-systems` | 0.28 |
| 16 | If an agent rewrites its own code every night and is graded on a benchmark, what stops it from gaming the grader instead of getting better at the work? | pages | `agentic-systems` | nothing covers; nearest `agentic-systems` | 0.25 |
| 17 | What would have to happen for us to conclude that knotica's self-improving loop is not worth its cost, and stop building it? | pages | `knotica-memory` | nothing covers; nearest `knotica-memory` | 0.37 |
| 18 | Why does losing fifty euros hurt more than finding fifty feels good, and is that a flaw in my thinking or a sensible rule of thumb? | pages | `decision-making` | nothing covers; nearest `decision-making` | 0.12 |
| 19 | Should an AI agent on a token budget take the first plan that is good enough or keep looking for a better one, and how does it know when to stop? | a charter's area, no page | `decision-making` | nothing covers; nearest `knotica-memory` | 0.53 |
| 20 | What does the hippocampus replay during sleep, and how does that turn a day's experiences into long-term memory? | nothing |  | nothing covers; nearest `knotica-memory` | 0.17 |
| 21 | What did the Supreme Court decide in Marbury v. Madison, and why does that decision still matter? | nothing |  | nothing covers; nearest `knotica-memory` | 0.17 |
| 22 | What is satisficing? | pages | `decision-making` | covered, `decision-making` / `decision-making` | 1.00 |
| 23 | What is prospect theory? | pages | `decision-making` | covered, `decision-making` / `decision-making` | 1.00 |
| 24 | What is the Ralph loop? | pages | `agentic-systems` | covered, `agentic-systems` / `agentic-systems` | 1.00 |
| 25 | What is workflow induction? | pages | `agentic-systems` | home `agentic-systems`, no topic | 1.00 |
| 26 | What is the noise floor? | pages | `knotica-memory` / `memory-core` | covered, `knotica-memory` / `memory-core` | 1.00 |
| 27 | What is the canary? | pages | `knotica-memory` / `memory-core` | covered, `knotica-memory` / `build-journal` | 1.00 |
| 28 | What is photosynthesis? | nothing |  | nothing covers; no vault near | 0.00 |
| 29 | What is memory? | nothing |  | covered, `agentic-systems` / `agentic-systems` | 1.00 |

Read from the table: among the 19 questions a page holds, the vault the answer names (to open, as a
home or as nearest) is the expected one for all 19, and 13 are answered covered. None of the three
questions in a charter's area is answered covered, and the charter's vault is named for one. One of
the seven questions nothing covers is answered covered (row 29). On the 21 longer questions (rows
1 to 21) the highest share of a wrong entry on a question no page holds was 0.53, and the lowest share of
the right entry of a question worded like the listing was 0.67.

## The sealed reading

**Questions.** 24, written by the coordinator from the three charters and sealed on 2026-12-23 at
20:52:15 UTC, before any experiment was run: 12 that a vault's pages hold (4 `agentic-systems`,
3 `decision-making`, 3 `memory-core`, 2 `build-journal`), 4 in an area `decision-making`'s charter covers
and no page holds, and 8 that nothing covers, of which 4 share a loaded word with a vault and 4 share
none. The file's SHA-256 is `ef08a4be86f7ff2403dd`... (its first twenty characters); the whole digest
and the questions are added to this record with the reading. Until then the file stays outside git, so
that no one building the rule reads it.

**How it is read.** Once, with the product's own check from the build that lands the rule, on the owner's
catalog as it then stands, declared as an agent. Each question's verdict, the vault named and every
listed entry's score and share are recorded.

**The two bars**, stated before the reading:

1. Of the 8 questions nothing covers, at most 1 is answered covered.
2. Of the 12 questions a page holds, the vault the answer names is the expected one for at least 10.

The four questions in a charter's area are reported and carry no bar: the rule is known not to reach
them unless they use the charter's words.

**What follows.** Both bars met: the rule stands. A bar missed: the reading is recorded as read and goes
to the owner, and the cut is not moved to meet it.

## What the reading cannot tell

- The questions are the coordinator's, who had read the catalog and seen the check score. They were
  written before any experiment, and they are not the owner's.
- Three vaults and seven scored pages are one size. A share is a ratio and does not carry the catalog's
  size as a score does, which nothing has measured on a larger catalog.
- It reads the vault named, never whether a search of that vault then answers the question.

## Reading

None yet.
