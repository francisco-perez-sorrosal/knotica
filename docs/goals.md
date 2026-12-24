# Goals

A topic's goals are the questions its wiki must keep answering, each with the sources an answer has to
cite. A goal's check asks the wiki its question through `query`, records the verdict, and feeds a pass
rate that every status surface shows. The topic also keeps a short hot layer that each session reads,
and an append-only progress journal.

Every flag and tool parameter is listed in [reference](reference.md).

## Charter and goals

A topic has one charter and up to 30 current goals. Draft them with the owner in a conversation:
run `/knotica:charter` (see `commands/charter.md`). The charter says what the topic covers and what it
leaves out. Each goal has:

- `question`: the question the wiki should answer.
- `must_cite`: 1 to 8 keys of the topic's stored sources. An answer must cite at least one of them.
- `sibling` (optional): a second question on the same sources. It stays sealed until its goal first
  closes.

Write 3 to 10 goals, most important first. Goal ids look like `g-001`.

Approval is a person's act. The draft is previewed first: `mode=dry-run` is the default, and it writes
nothing. `mode=apply` writes the charter and the goals in one commit, and only a `human` principal may
apply it. An approved goal starts failing, because it has no check yet. Retire a goal by listing its id
in `retire`; a retired goal leaves the pass rate.

## Reading goals

```
knotica improve goals --topic NAME [--failing | --passing] [--json] [--vault NAME]
```

The command prints the pass rate, the charter and a table of the current goals in priority order. It
is read-only: it calls no model and writes nothing. `--failing` and `--passing` filter the table. The
same read is `improve action=goals goals_action=read` over MCP, with `which` (`all` by default, or
`failing` or `passing`), `limit` (20 by default, 1 to 50) and `cursor`.

## The check and its cost

A check asks one goal's question through the same answer path `query` uses, then records a verdict:

- **Pass**: the answer cites at least one source, every citation names a stored source, and the answer
  cites at least one `must_cite` key.
- **Fail**: any other answer. The record keeps the reasons: `no_citations`, `unresolved_citation` or
  `must_cite_not_cited`.

No judge model scores the answer, so the same answer always gives the same verdict.

A goal's `passes` flag follows its latest verdict, in both directions. Its `closed_at` is set once, at the
first pass, and never changes. At that first pass the sibling is asked too. Its answer is kept beside the
close time and offered to the golden review. A sibling's answer never changes the pass rate.

### Preview and confirm

```
knotica improve goals check --topic NAME (--goal ID ... | --failing) [--confirm-usd USD] [--vault NAME] [--json]
```

- Without `--confirm-usd` the command previews. It asks no model, writes nothing, and prints the
  estimate and the command that would run the check.
- With `--confirm-usd` at or above the estimate, it checks the goals named by `--goal` (repeatable) or
  every failing goal with `--failing`. Give exactly one of the two.
- Each goal makes one commit.
- A goal's check starts only while what is left of the amount covers its estimate: two queries for a
  goal that has never closed, one for a closed goal. When it does not, the run stops with exit status 1
  and names the goals it did not check.
- A check that started is finished. A first close therefore always asks its sibling, which is asked at
  that close and at no later check. The bill passes the amount only when the last check costs more than
  its estimate, and by no more than that difference.
- A pass line says `sibling offered` when the sibling was answered. It says `sibling not answered` when
  the sibling's own request failed; the close stands and the sibling stays unanswered.

Over MCP, `improve action=goals goals_action=check goal_id=<id>` returns a preview and a single-use
`confirm_nonce`. A second call that passes the nonce as `confirm` makes the check. Each preview has its
own nonce, which expires after 300 seconds.

### What a check costs

The estimate prices each query at 25,000 input tokens and 1,000 output tokens, at the query model's price
in the price table: $0.06 a query at the default model. A goal that has never closed costs two queries: the
goal and its sibling at the first pass. A closed goal costs one query. The preview's suggested
`--confirm-usd` is 1.25 times the estimate.

The size is an assumption, not a measurement of your topic. A query sends the five best-matching pages
and stored sources whole, so a topic with longer pages costs more. The figure was set a little above the
first measured run: 15 queries of one topic on 2026-12-24 cost $0.057 each. The run's summary line prints
what was spent, which is the figure to plan the next run by.

The query model is set in the `[models]` table of `~/.config/knotica/config.toml`. Its default is
`claude-sonnet-5`. If the price table does not price the model, no amount can cap the spend, so the check
refuses to run with exit status 2.

## The pass rate

The pass rate counts the current goals that pass, out of the current goals: `N of M passing`. Retired
goals are not counted. The status surfaces show the same figure, with three other states:

- `no goals`: the topic has no goals record and no charter.
- `no approved goals`: a charter exists, but no goal is current.
- A damaged goals or charter file is reported as damaged, and it is not counted.

## Hot layer

The hot layer is a short note that every session reads. It holds at most 2,048 bytes of UTF-8 text. The
writer reports when a layer passes 1,536 bytes, and it refuses a write over 2,048 bytes.

```
knotica improve hot --topic NAME [--vault NAME] [--json]
knotica improve hot write --topic NAME --from PATH [--apply] [--vault NAME] [--json]
```

The first command prints the layer. `write` replaces the layer with the text at `PATH`, or with standard
input when `PATH` is `-`, read as UTF-8 with its line endings kept. Without `--apply` it previews and
writes nothing. With `--apply` it makes one commit. An empty text removes the layer. `--json` (off)
prints the answer the MCP verb gives, as one JSON document.

At session start, the SessionStart hook runs `knotica status --nudge`. That command prints the hot layers
of the default vault's topics after its own lines. The whole section fits in 4,096 bytes. Each layer is
quoted. Topics share the budget equally, and a short layer passes its unused bytes to the next one. When an
equal share would fall under 256 bytes, the layers print in topic order at that 256-byte floor until the
budget is spent. One line then names each layer that did not fit, with the call that reads it.

Over MCP, the verb is `improve action=hot hot_action=read` or `hot_action=write`. A write takes `hot_text`
and defaults to `mode=dry-run`.

## Progress journal

The progress journal records one entry per session. Entries are appended and never edited or removed.
Each entry carries its time, the caller, a title, a work item and a body.

- A title holds at most 100 characters.
- A work item holds at most 64 characters, from letters, digits, `.`, `_`, `/` and `-`.
- A body holds at most 2,048 bytes.

Read the newest entries with:

```
knotica improve progress --topic NAME [--limit N] [--vault NAME] [--json]
```

`--limit` sets how many entries print, from 1 to 20. It defaults to 5. `--json` (off) prints the answer
the MCP verb gives. The command is read-only.

Only MCP appends. Call `improve action=progress progress_action=append` with `entry_title`, `entry_body` and
`work_item`. The call defaults to `mode=dry-run`, which returns the entry and writes nothing. `mode=apply`
makes one commit.

## Where the data lives

Each topic keeps four files under `<topic>/.knotica/`: `goals.json`, `charter.json`, `HOT.md` and
`progress.md`. Obsidian hides dot paths, so these files do not appear in the notes. The answer path,
search, evaluations, compile, lint and the autonomous loop read none of them. A merge into the default
branch that changes `goals.json` or `charter.json` is refused, so both reach the branch only through their
own writer.
