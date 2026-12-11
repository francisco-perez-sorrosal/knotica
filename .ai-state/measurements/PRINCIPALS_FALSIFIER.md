# Principals and the human-touch metric — the roadmap's falsifier, measured on real history

**Date:** 2026-12-06. **Cost:** zero billed calls. **Writes:** 32 commits to the owner's real
vault `knotica-memory`, topic `build-journal`, made with the owner's go-ahead and pushed.
**Build:** this branch at `844b34f`, served from the worktree; the installed server is an older
build and was not used.
**Method:** read the vault's `human_touch` block through `wiki_status` (view `summary`) of the new
build before and after each of two ingests, and read each new commit's trailer block back with git.

The roadmap's step for principals carries this falsifier:

> *If the metric cannot separate a human-driven ingest from a worker-driven one on real history,
> the classification is wrong.*

It can. The numbers follow.

---

## Result

| When | Human touches | Attributed changes | Unattributed changes | Touches per change |
|---|---|---|---|---|
| Before (vault at `cefcf76`, 245 commits) | 0 | 0 | 245 | none |
| After the owner-steered ingest (3 commits) | 3 | 3 | 245 | 1.00 |
| After the worker's ingest (25 commits) | 3 | 28 | 245 | 0.107 |
| After four index fixes by the steered session | 7 | 32 | 245 | 0.219 |

- **The steered ingest raised the count by exactly its commits.** One source stored and two pages
  written, with no declaration sent: three commits, three touches.
- **The worker's ingest did not move it.** 24 source records and one page, every call declaring
  `agent` / `spec-worker`: 25 commits, 25 more attributed changes, no touch.
- **Every commit made before the change reads as unknown.** All 245 stay unattributed; none was
  rewritten.

## What each commit recorded

Read back from `cefcf76..` with `git log --format=%(trailers...)`:

| Commits | Kind | Id | Surface | Operation |
|---|---|---|---|---|
| 1 | `human` | `owner` | `mcp` | `store-source` |
| 2 + 4 | `human` | `owner` | `mcp` | `write-page` |
| 24 | `agent` | `spec-worker` | `mcp` | `store-source` |
| 1 | `agent` | `spec-worker` | `mcp` | `write-page` |

The first commit of the measurement, in full:

```
knotica(store_source): build-journal — Session record: 2026-12-06, step 1.1 implemented

Knotica-Principal-Kind: human
Knotica-Principal-Id: owner
Knotica-Surface: mcp
Knotica-Operation: store-source
```

The subject line is the one the operation always had.

## The declaration was left empty by the steered session

None of the seven commits of the steered session carries a declared kind: each reads `human` /
`owner`, the default of an undeclared call.

**What this does not show.** The steered session's writes went through a small script that builds
the arguments and sends no declaration. So they do not show whether a model, seeing the declaration
parameters in a tool's schema, would fill them in unprompted, which would record an owner-steered
session as an agent's. Two things bear on that, and neither settles it:

- **A paper test, n = 2.** Two models (a small one and a mid one) were each given the published
  definition of `write_page` from this build and a plain request to save a short page. Both
  returned arguments with `topic`, `page`, `content` and `summary` only. Neither sent a declaration.
- **The real test is a live session on this build.** It becomes possible when the branch merges and
  the installed server runs it. Until then the risk stays open, as the pre-mortem recorded it.

## What the number is, and is not

The metric counts committed decisions: a commit a person made whose recorded operation is a
decision. It does not count messages. The hand count taken when the project vault was built was
nine owner messages for that step; this step took five. Neither figure is comparable with the
table above, because a message that commits nothing leaves no trace in a vault.

The index fixes show the unit plainly: correcting four index lines was one instruction and counts
as four touches, because each rewrite is a page write made under the owner's default.

## Found on the way

`write_page` prefixes the index line with the page's link itself. An `index_entry` that already
starts with the link shows it twice. Four lines of this vault's index carried that doubling, two
from the earlier step and two from this measurement, and were rewritten. The tool's description
does not say that it adds the link.
