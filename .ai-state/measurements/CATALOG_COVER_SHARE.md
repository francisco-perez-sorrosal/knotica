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

The sealed reading, made once on 2026-12-24 between 10:24:15 and 10:24:26 UTC with the product's own check
(`knotica vault coverage --json`, declared as an agent) from the build at `ddbcc375`, whose commit
`32f0a991` lands the rule, on the owner's catalog, current at `73adef59`. Each answer stated the cover
share `0.6` and the close threshold `1.44675`. The sealed file's whole SHA-256 is
`ef08a4be86f7ff2403dd5822b397adaf894e420b1d2d267c0f45e51f55d89da2`; it was checked against the file
before the questions were asked. The 24 questions, in the file's order, with every listed entry:

| # | Question | Held by | Expected | The check's answer | Listed entries: level, score, share |
|---|---|---|---|---|---|
| 1 | How does ReAct interleave reasoning and acting, and why does that beat reasoning alone? | pages | `agentic-systems` | covered, `agentic-systems` / `agentic-systems`; open | `agentic-systems` / `agentic-systems` covers 5.7189, 0.7429; `agentic-systems` close 4.8615, 0.3603; `knotica-memory` / `build-journal` close 2.5976, 0.2571 |
| 2 | What is the difference between an agent improving its scaffold and improving its weights? | pages | `agentic-systems` | covered, `agentic-systems` / `agentic-systems`; open | `agentic-systems` / `agentic-systems` covers 4.6163, 1.0000; `agentic-systems` covers 3.9858, 1.0000; `decision-making` close 1.5925, 0.3975 |
| 3 | My coding agent loses track of what it was doing after a few hours. What techniques keep a long-running agent on course? | pages | `agentic-systems` | nothing covers; search `agentic-systems` first | `agentic-systems` / `agentic-systems` close 4.7717, 0.1639; `knotica-memory` / `memory-core` close 3.4466, 0.1247; `agentic-systems` close 3.2479, 0.0869; `decision-making` / `decision-making` close 2.8610, 0.1390; `knotica-memory` / `build-journal` close 2.2448, 0.0595; `decision-making` close 1.5018, 0.0403; `knotica-memory` close 1.4623, 0.0351 |
| 4 | Can an agent learn reusable procedures from tasks it has already solved? | pages | `agentic-systems` | nothing covers; search `agentic-systems` first | `agentic-systems` / `agentic-systems` close 6.0360, 0.4078; `knotica-memory` / `build-journal` close 2.6312, 0.1447; `decision-making` close 2.3276, 0.1087; `decision-making` / `decision-making` close 2.3058, 0.1351 |
| 5 | What is the recognition heuristic and when does it work? | pages | `decision-making` | covered, `decision-making` / `decision-making`; open | `decision-making` / `decision-making` covers 4.1494, 0.8613; `decision-making` covers 3.7868, 0.8613 |
| 6 | Why would a simple rule that ignores most of the information ever beat a complex model? | pages | `decision-making` | nothing covers; search `decision-making` first | `decision-making` / `decision-making` close 6.6900, 0.2992; `knotica-memory` / `memory-core` close 2.8048, 0.1153; `knotica-memory` / `build-journal` close 2.4498, 0.0948; `agentic-systems` / `agentic-systems` close 2.1872, 0.1441; `knotica-memory` close 1.8688, 0.0632 |
| 7 | How do people weigh small probabilities differently from large ones? | pages | `decision-making` | nothing covers; search `decision-making` first | `decision-making` close 3.1600, 0.1678; `decision-making` / `decision-making` close 1.8620, 0.1297; `agentic-systems` / `agentic-systems` close 1.7405, 0.1297 |
| 8 | What is the noise floor of knotica's eval scalar and how was it measured? | pages | `knotica-memory` / `memory-core` | covered, `knotica-memory` / `build-journal`; open | `knotica-memory` / `build-journal` covers 8.6682, 0.8794; `knotica-memory` close 5.6282, 0.5315; `knotica-memory` / `memory-core` close 5.5674, 0.5861 |
| 9 | Which parts of knotica's memory are meant to live on Wasmer Edge and which stay local? | pages | `knotica-memory` / `memory-core` | nothing covers; search `knotica-memory` first | `knotica-memory` / `memory-core` close 9.1614, 0.5338; `knotica-memory` close 6.5752, 0.3523; `agentic-systems` / `agentic-systems` close 2.8203, 0.2014; `knotica-memory` / `build-journal` close 2.4092, 0.1589 |
| 10 | How does knotica keep the thing that judges answers out of reach of the thing that improves them? | pages | `knotica-memory` / `memory-core` | nothing covers; search `knotica-memory` first | `knotica-memory` / `memory-core` close 7.9569, 0.4476; `agentic-systems` / `agentic-systems` close 2.3874, 0.1704; `knotica-memory` / `build-journal` close 2.2843, 0.0931; `knotica-memory` close 1.4623, 0.0549 |
| 11 | What did the retrospective of the session-protocol step say about what went well and what did not? | pages | `knotica-memory` / `build-journal` | nothing covers; search `knotica-memory` first | `knotica-memory` / `build-journal` close 5.5888, 0.3193; `knotica-memory` close 4.3151, 0.2242; `knotica-memory` / `memory-core` close 3.3144, 0.2242 |
| 12 | How many times did the owner have to step in during the canary holdout step? | pages | `knotica-memory` / `build-journal` | nothing covers; search `knotica-memory` first | `knotica-memory` / `build-journal` close 5.1457, 0.2712; `knotica-memory` / `memory-core` close 3.9422, 0.2712; `knotica-memory` close 1.9319, 0.0924 |
| 13 | What is a dominant strategy, and how is it different from a Nash equilibrium? | a charter's area, no page | `decision-making` | nothing covers; search `agentic-systems` first | `agentic-systems` / `agentic-systems` close 2.1951, 0.2870 |
| 14 | How do I build a decision tree for choosing whether to launch a product now or run a pilot first? | a charter's area, no page | `decision-making` | nothing covers; search `agentic-systems` first | `agentic-systems` / `agentic-systems` close 4.7104, 0.3032; `decision-making` / `decision-making` close 3.3810, 0.1893; `knotica-memory` / `memory-core` close 2.9513, 0.1535; `knotica-memory` / `build-journal` close 2.7053, 0.1033; `knotica-memory` close 2.1973, 0.0805 |
| 15 | How should a reinforcement-learning agent trade off exploring new options against exploiting what it knows? | a charter's area, no page | `decision-making` | nothing covers; search `decision-making` first | `decision-making` / `decision-making` close 3.8693, 0.1951; `agentic-systems` / `agentic-systems` close 3.7423, 0.1951; `decision-making` close 2.6632, 0.0920; `knotica-memory` / `memory-core` close 2.3758, 0.1490; `agentic-systems` close 1.6386, 0.0492 |
| 16 | I keep postponing a decision about moving to another city. Is there a method for making it? | a charter's area, no page | `decision-making` | nothing covers; search `decision-making` first | `decision-making` / `decision-making` close 4.6463, 0.1924; `knotica-memory` / `build-journal` close 4.3282, 0.1924; `decision-making` close 2.9329, 0.0921; `knotica-memory` / `memory-core` close 2.5917, 0.1618; `agentic-systems` close 2.0456, 0.0697; `agentic-systems` / `agentic-systems` close 1.9377, 0.1394 |
| 17 | How much memory does a Postgres connection pool need per connection? | nothing |  | nothing covers; search `knotica-memory` first | `knotica-memory` / `memory-core` close 4.1834, 0.2704; `knotica-memory` / `build-journal` close 1.9925, 0.1236 |
| 18 | Which agent should I hire to sell my apartment, and what commission is normal? | nothing |  | nothing covers; search `knotica-memory` first | `knotica-memory` / `memory-core` close 1.7561, 0.1288 |
| 19 | How do I loop over the rows of a pandas DataFrame efficiently? | nothing |  | nothing covers; search `knotica-memory` first | `knotica-memory` / `memory-core` close 2.7056, 0.2535; `agentic-systems` / `agentic-systems` close 1.7336, 0.1033 |
| 20 | How do banks build a vault door to resist drilling? | nothing |  | nothing covers; search `knotica-memory` first | `knotica-memory` / `build-journal` close 2.6823, 0.1122; `knotica-memory` close 2.3116, 0.1122; `knotica-memory` / `memory-core` close 2.0187, 0.1122 |
| 21 | What causes the northern lights? | nothing |  | nothing covers; no vault near | none |
| 22 | How do I make a roux without burning it? | nothing |  | nothing covers; search `decision-making` first | `decision-making` / `decision-making` close 3.0534, 0.2955 |
| 23 | When was the Treaty of Westphalia signed and what did it end? | nothing |  | nothing covers; search `knotica-memory` first | `knotica-memory` / `build-journal` close 2.6521, 0.1626; `knotica-memory` / `memory-core` close 2.5549, 0.1626; `agentic-systems` / `agentic-systems` close 2.0446, 0.2609; `knotica-memory` close 1.4623, 0.0959 |
| 24 | What is the offside rule in football? | nothing |  | nothing covers; no vault near | none |

| Group | Questions | Result | Bar |
|---|---|---|---|
| A page holds it | 12 | the expected vault is named for 12: 4 answered covered, 8 with that vault to search first | at least 10: met |
| Nothing covers it | 8 | 0 answered covered; 6 name a vault to search first, 2 name none | at most 1 answered covered: met |
| A charter's area, no page | 4 | 0 answered covered; the charter's vault is named for 2 (rows 15 and 16) | none |

Both bars are met, so the rule stands as written above.

Read from the table, beside the bars:

- **Six of the eight questions nothing covers send their reader to a vault.** Rows 17 to 20 and 23 name
  `knotica-memory` and row 22 names `decision-making`, on ordinary words a coverage text also holds
  ("memory", "agent", "loop", "build", "vault", "make", "without", "was", "end"). Their reader searches
  that vault, finds no answer, and then offers the gap. Rows 21 and 24 come back with no vault near: no
  page holds a content word of row 21, and row 24 shares only "rule", which leaves every score under
  the close threshold.
- **Eight of the twelve questions a page holds are not answered covered.** Their words differ from the
  coverage text's, and the answer is the right vault to search first; the first listed entry's share
  runs from 0.16 to 0.53.
- **The topic is right less often than the vault.** Row 8 is answered covered at `build-journal` and its
  expected topic is `memory-core`. Counting it with row 27 of the seen questions, two of the six answers
  that name a topic of `knotica-memory` as covering, in that table and this one, name the other topic.
  It is the one vault with two topics.
- **Rows 13 and 14 name `agentic-systems`** for a question in `decision-making`'s area. No page of
  `decision-making` holds any of row 13's five content words, and `agentic-systems`'s topic holds two
  of them ("different", "equilibrium"). Of row 14's eleven, that topic holds six and
  `decision-making`'s topic five.

### The "See" read repeated

The owner's seven questions of the "See" read (rows 15 to 21 of the seen questions above) were asked again
on 2026-12-24 at 11:32:51 UTC, with the same build's check and the same catalog. They were seen before the
cut was chosen, so this is a comparison with the first reading, made on 2026-12-23 with the check as
release 0.5.0 has it, and not evidence for the cut. The first reading answered all seven covered: three
at the expected vault and topic, one at the expected vault's other topic, one at another vault, and both
questions nothing covers.

| # | Question | Held by | Expected | The check's answer | Listed entries: level, score, share |
|---|---|---|---|---|---|
| 1 | When an agent tidies its notes overnight and calls it dreaming, is that real memory consolidation or summarizing with a nicer name? | pages | `agentic-systems` | nothing covers; search `agentic-systems` first | `agentic-systems` / `agentic-systems` close 5.6417, 0.2846; `knotica-memory` / `memory-core` close 4.3670, 0.2049; `agentic-systems` close 3.3433, 0.0941; `knotica-memory` / `build-journal` close 2.5184, 0.0763 |
| 2 | If an agent rewrites its own code every night and is graded on a benchmark, what stops it from gaming the grader instead of getting better at the work? | pages | `agentic-systems` | nothing covers; search `agentic-systems` first | `agentic-systems` / `agentic-systems` close 8.0164, 0.2533; `knotica-memory` / `memory-core` close 4.6800, 0.1318; `knotica-memory` / `build-journal` close 4.4845, 0.0882; `agentic-systems` close 3.8702, 0.0718; `knotica-memory` close 1.8724, 0.0460 |
| 3 | What would have to happen for us to conclude that knotica's self-improving loop is not worth its cost, and stop building it? | pages | `knotica-memory` / `memory-core` | nothing covers; search `knotica-memory` first | `knotica-memory` / `build-journal` close 8.3425, 0.3701; `knotica-memory` close 4.7533, 0.1773; `decision-making` / `decision-making` close 3.7052, 0.1562; `agentic-systems` / `agentic-systems` close 3.4004, 0.1730; `knotica-memory` / `memory-core` close 2.5830, 0.1441; `agentic-systems` close 1.6553, 0.0573 |
| 4 | Why does losing fifty euros hurt more than finding fifty feels good, and is that a flaw in my thinking or a sensible rule of thumb? | pages | `decision-making` | nothing covers; search `decision-making` first | `decision-making` / `decision-making` close 3.0955, 0.0807; `knotica-memory` close 3.0915, 0.0690; `knotica-memory` / `memory-core` close 2.8790, 0.0690; `agentic-systems` / `agentic-systems` close 2.7886, 0.1168; `knotica-memory` / `build-journal` close 2.2836, 0.0690; `decision-making` close 1.6341, 0.0406 |
| 5 | Should an AI agent on a token budget take the first plan that is good enough or keep looking for a better one, and how does it know when to stop? | pages | `decision-making` | nothing covers; search `knotica-memory` first | `knotica-memory` / `memory-core` close 9.4387, 0.5263; `agentic-systems` / `agentic-systems` close 8.3882, 0.4475; `decision-making` / `decision-making` close 5.0289, 0.2206; `knotica-memory` close 3.1257, 0.1126; `knotica-memory` / `build-journal` close 2.4154, 0.0813; `decision-making` close 1.8549, 0.0640 |
| 6 | What does the hippocampus replay during sleep, and how does that turn a day's experiences into long-term memory? | nothing |  | nothing covers; search `knotica-memory` first | `knotica-memory` / `memory-core` close 3.2005, 0.1730; `agentic-systems` / `agentic-systems` close 2.1841, 0.0715; `knotica-memory` / `build-journal` close 1.9765, 0.0715 |
| 7 | What did the Supreme Court decide in Marbury v. Madison, and why does that decision still matter? | nothing |  | nothing covers; search `knotica-memory` first | `knotica-memory` close 4.3484, 0.1750; `knotica-memory` / `memory-core` close 2.6324, 0.1258; `decision-making` / `decision-making` close 2.1764, 0.1057; `decision-making` close 1.9415, 0.0715 |

None of the seven is answered covered. Of the five the owner expected a vault to cover, four name that
vault to search first and one (row 5) names `knotica-memory`; row 5 is row 19 of the seen questions, which
that table counts as a charter's area with no page. The two questions nothing covers both name
`knotica-memory` to search first.
