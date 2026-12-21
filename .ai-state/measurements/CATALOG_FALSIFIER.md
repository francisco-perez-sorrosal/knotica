# Vault catalog falsifier: measurement record

**Drafted:** 2026-12-21. **Status:** fixed before the first reading; nothing has been read.
**Subject:** routing a question through the catalog against searching every knowledge vault directly, on
throwaway synthetic vaults. **Rule:** approved by the owner on 2026-12-19; the parameters the rule leaves
to this record are fixed by the commit that adds this file.

This record is committed before the script that makes the first reading, and so before the reading. Its
rule and its parameters do not change after that. A fired verdict leads to a revision of the plan by the
owner and never to a change of this record; a change made after a reading is the owner's act and is never
made to this file.

## The falsifier

The roadmap's falsifier for step 2.3:

> If routing through the catalog is no more accurate than searching every vault directly at the sizes of
> step 3.6, the catalog is overhead and only the shared list of vaults should be kept.

## The rule

**Vaults.** A script builds, from a fixed seed, at least four synthetic knowledge vaults of about a hundred
pages each, with four to six topics each. Part of their vocabulary is shared between vaults. Each vault has
an approved charter, and half of each vault's topics have an approved topic charter; the other topics are
described only by their index line and their pages' entries. The record names the seed and the generator's
version.

**Questions.** In-scope questions are each made from the body of one page, never from a charter or from the
index, and are labelled with that page's vault and topic: at least 20 for each vault. Out-of-scope questions
are made from words found in no vault, and are labelled none: at least 20 in all.

**Split.** The seed splits the questions into a calibration half and a reading half. Each half holds half of
each vault's in-scope questions and half of the out-of-scope ones.

**Routing through the catalog.** The check, asked the question, names the vault of its first entry that
covers it, and names nothing when nothing covers it.

**Routing directly, and the rule for merging per-vault results.** The existing search, asked the question
once on each knowledge vault, gives each vault the score of its best hit. The direct router names the vault
with the highest such score, equal scores in name order, and names nothing when that score is below the
direct threshold. Other merging rules may be reported beside the verdict, descriptive only.

**Thresholds.** On the calibration half, the cover threshold is the value at which routing through the
catalog routes the most questions correctly, and the direct threshold is the value at which the direct
router does; equal counts go to the lower value. The cover threshold set at 100 pages is the one the check
applies until step 3.6.

**Correct.** An in-scope question is routed correctly when the vault named is its vault, and an out-of-scope
one when nothing is named.

**Verdict at one size**, read on the reading half, where b is the number of questions routed correctly
through the catalog and not directly, and c the number routed correctly directly and not through the
catalog. The first that applies:

1. **Cannot tell**, when the reading half holds fewer than 40 questions.
2. **Fired**, when b is at most c: the catalog is no more accurate.
3. **Not fired**, when b minus c is at least 3 and at least twice the square root of b plus c.
4. **Cannot tell**, otherwise.

**Sizes.** Read now at 100 pages for each vault. Read at step 3.6 at 1,000 and at 10,000 pages, with the same
generator, the same form of questions and the same rule, and with the thresholds set again on each size's
calibration half. Until then both of those sizes read cannot tell.

**The step's verdict** is the verdict at 10,000 pages; until step 3.6 it is cannot tell. The readings at 100
and at 1,000 pages are recorded beside it.

**Reported beside the verdict, descriptive only.** Each router's accuracy on in-scope and on out-of-scope
questions; how often the catalog's first covering topic is the question's topic; the time a question takes
each way.

## Parameters

| Parameter | Value |
|---|---|
| Seed | `20261219` |
| Generator version | `1` |
| Knowledge vaults | 4, named so that name order is the order below |
| Pages per vault (the size read now) | 100 |
| Topics per vault, in name order | 4, 5, 5 and 6 |
| Words of a page | one third drawn from a pool of 300 words shared by every vault, the rest from the vault's own pool of 600 |
| Vault charter | every vault has an approved one |
| Topic charters | half of each vault's topics, rounded down, in name order: 2, 2, 2 and 3 |
| In-scope questions | 24 for each vault, 12 to each half; made from one page's body |
| Out-of-scope questions | 24 in all, 12 to each half; made from words found in no vault |
| Questions in each half | 60: 48 in scope and 12 out of scope, above the rule's floor of 40 |
| Candidate cover threshold | each distinct score the catalog's first covering entry's score can take on the calibration half; the most correct routings wins, equal counts to the lower |
| Candidate direct threshold | each distinct best-vault score the direct router meets on the calibration half; the most correct routings wins, equal counts to the lower |
| Close fraction | one half: the close threshold is the cover threshold times one half |
| Verdict bounds | the first that applies of the four above: floor of 40; fired at b not above c; not fired at b minus c of at least 3 and at least twice the square root of b plus c |
| Sizes read now | 100 pages for each vault |
| Sizes that read cannot tell until step 3.6 | 1,000 and 10,000 pages for each vault |

The pools, the counts of vaults and topics, the questions and the close fraction hold at every size; only
the number of pages for each vault scales. A score of zero covers nothing at any threshold.

What the table does not name (a vault's name, how pages are divided among a vault's topics, a question's
length, how a word is drawn) is the script's, named by the generator's version: version 1 is the behaviour
of the script at the commit that adds it. A change of any of it is a new version and a new record.

## The script and its output

The script is `scripts/measure_catalog_routing.py`. It takes the seed and the size, builds its vaults in a
throwaway folder it removes, loads no model client, makes no network request and reads neither the owner's
vaults nor the owner's configuration. Run twice with the same seed it prints the same bytes.

Its output is plain text, one line for each size read, in this form:

```
catalog falsifier: generator 1, seed 20261219
100 pages: reading half 60; catalog correct <n>; direct correct <n>; b <n>; c <n>; verdict <word>; cover threshold <x>; direct threshold <y>; close threshold <z>
1000 pages: cannot tell (read at step 3.6)
10000 pages: cannot tell (read at step 3.6)
```

The descriptive figures (each router's accuracy on in-scope and on out-of-scope questions, how often the
first covering topic is the question's topic) follow on lines of their own. The time a question takes cannot
repeat byte for byte, so it is printed only when the script is asked for it and is not part of the reading.
Each reading is quoted in a dated row of `ROADMAP.md` section 4.

## Reading

The first reading, at 100 pages for each vault, made on 2026-12-21 by `scripts/measure_catalog_routing.py`
at commit `90d1d38a`, offline, with the seed and the size the parameters above fix. The script's whole
output:

```
catalog falsifier: generator 1, seed 20261219
100 pages: reading half 60; catalog correct 58; direct correct 58; b 2; c 2; verdict fired; cover threshold 2.8935; direct threshold 15.5052; close threshold 1.4467
1000 pages: cannot tell (read at step 3.6)
10000 pages: cannot tell (read at step 3.6)
catalog: in scope 46 of 48, out of scope 12 of 12; first covering topic is the question's topic for 15 of 48
direct: in scope 46 of 48, out of scope 12 of 12
```

| Date | Size | Catalog correct | Direct correct | b | c | Cover threshold | Verdict |
|---|---|---|---|---|---|---|---|
| 2026-12-21 | 100 pages | 58 | 58 | 2 | 2 | 2.8935 | fired |

### What the owner decided

On 2026-12-21 the owner read the verdict above and answered "Record it, keep building": the reading is
written as it is, the check's cover threshold is set from it, step 2.3 is finished whole, and step 3.6
gives the step's verdict at 1,000 and 10,000 pages. One disclosure goes with it: before the script was
committed an earlier draft was run once and also read fired (catalog 50, direct 58, b 2, c 10); the script
was then shortened to its line bound, which changed the order of its random draws; nothing was changed
after either reading to move the verdict. The rule and the parameters of this record are not touched.

## What the rule cannot tell

- Synthetic text is not the owner's, and one generator supplies the words of both routers' inputs.
- Questions made from page bodies favour direct search, on purpose: the catalog sees only coverage text.
- The owner's vaults are not read.
- A reading at 100 pages cannot fire the falsifier on its own.
- Deterministic routers have no run-to-run noise; the bound of the third verdict rule is about the sample of
  questions, not about repeated runs.
- The thresholds are set on the calibration half and read on the other; with 60 questions in each half, a
  threshold that suits the calibration half may not suit the reading half.
