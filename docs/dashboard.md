# Dashboard

The dashboard is a Preact web app that drives the self-improvement loop through knotica's MCP
tools — no parallel REST API, no separate backend. It has two levels. The level above is the
[overview](#the-overview), one card per vault on this machine. Below it, one vault is seen through
six process lanes: one cross-topic attention inbox (`home`) and five ordered workflows, each
dispatching to lane-specific and shared tools.

## Contents

- [Open it](#open-it)
- [The overview](#the-overview)
  - [Vault cards](#vault-cards)
  - [Make default](#make-default)
  - [When no vault is configured](#when-no-vault-is-configured)
- [Query parameters](#query-parameters)
- [Chrome](#chrome)
- [The six lanes](#the-six-lanes)
- [Lane reference](#lane-reference)
- [Handoff Stages](#handoff-stages)
- [Legacy `?pane=` routing](#legacy-pane-routing)
- [Shared components](#shared-components)
  - [What every action tells you](#what-every-action-tells-you)
  - [Who the dashboard acts as](#who-the-dashboard-acts-as)
- [Design language](#design-language)
- [Obsidian links](#obsidian-links)
- [Develop / rebuild](#develop--rebuild)

## Open it

One built artifact, two mount points. Use whichever your client supports.

| Mount | Audience | Invocation |
|-------|----------|------------|
| MCP App (`ui://knotica/dashboard`) | Claude Desktop Chat, claude.ai | Ask Claude to call the `open_dashboard` tool (args: `topic`, `vault`, `lane`, `focus`; given none of them, it opens the [overview](#the-overview)) |
| HTTP (`GET /`) | Any browser, Claude Code's Browser pane | `knotica mcp --http --port 8765`, then open `http://127.0.0.1:8765/?topic=agentic-systems`; a bare `http://127.0.0.1:8765/` opens the [overview](#the-overview) |

`open_dashboard` returns an MCP-Apps resource (`mime_type: text/html;profile=mcp-app`, SEP-1865)
that hosts supporting MCP Apps render inline in an iframe, talking to the server over the
`@modelcontextprotocol/ext-apps` postMessage bridge (`connect-src` is blocked there — no `fetch`
to `localhost` from inside the App). Hosts without Apps support get a text reply pointing at the
HTTP mount instead, which talks to the same tools over `StreamableHTTPClientTransport`. The app
auto-detects which transport to use; `?mount=bridge`/`?mount=http` forces one.

The top row shows the version of the server that answers, beside the name `knotica`, on the
overview and inside a vault. Hover it to see when that server's process started. A server keeps the
code it started with, so after a release the row shows the old version until the server is
restarted, and the new one at its first answer after that: the page needs no reload. It makes no
call of its own for this. The version comes with every answer the page already asks for
([which build a server holds](reference.md#which-build-a-server-holds)). A host that does not pass
a result's metadata on to the page shows no version.

> [!NOTE]
> End-user Desktop install lives in [`CLAUDE_DESKTOP.md`](CLAUDE_DESKTOP.md). The process lanes
> call headless MCP tools and need LLM credentials in Desktop's MCP `env` block —
> see that guide's headless-credentials section.

## The overview

The overview is the level above the vaults. It opens when the address names no vault, topic, lane,
pane or focus, and it shows one card for each vault the machine's configuration names, and one for the catalog when there is one. Each card is the
server's read of its vault. A line above the cards gives the mount, the time of the last read and its
age.

The overview reads when it is shown, then again 10 seconds after each read settles. The read pauses
while the page is hidden and is asked again when the page comes back. Nothing in the overview changes
a vault or the configured default except the [make default](#make-default) control.

If a read fails, the last answer stays on screen under an alert that names the failure, the time of
the answer shown and its age. The next read is 10 seconds away.

### Vault cards

Each card is headed by the vault's name, a `default` mark on the configured default, and a word for
how the vault stands with the catalog. A vault that was read links to its own lanes. The word is one of:

- **`connected`**: the catalog lists this vault at its newest commit, with its approved charter.
- **`stale`**: the catalog lists an older commit of this vault. A build refreshes it, and the
  popover on the word gives the command: `knotica vault catalog --apply`.
- **`standalone`**, followed by its reason after a dash: the vault is managed on its own, and the
  popover on the word says why and the act that changes it. Any other word is shown as itself.

| Reason | What it says | The act |
|---|---|---|
| `no charter` | the catalog cannot speak for a vault with no approved charter | a person approves one with `/knotica:charter --vault <name>` |
| `charter unreadable` | its charter cannot be read | a person approves it again with `/knotica:charter --vault <name>` |
| `no catalog` | this machine has no catalog | a person creates one with `knotica vault catalog create --name NAME --path PATH` |
| `catalog unreadable` | the registered catalog cannot be read | none: the catalog's own card says why |
| `not listed` | the catalog was built before this vault was configured | a build lists it: `knotica vault catalog --apply` |

A reason the dashboard does not know is shown spaced, with no sentence, and a server that sends no
reason leaves the word alone. The word colours its own text only (`connected` green, `stale` neutral,
`standalone` muted); the card's border is the attention line's, which no state touches.

A card for a vault that was read shows, in order:

- **The attention line** counts the vault's `blocked` and `waiting` signals and its running loops,
  as `no runner` or `N runners running`. A signal whose urgency is none of those three reads as
  `blocked`, in the overview and in Home.
- **The last activity line** gives the newest commit of each kind of author that has one, newest
  first, each with its word and its age. The kinds are `person`, `agent`, `gate`, `loop` (the loop
  policy's commits) and `unattributed` (a commit with no trailer saying who made it). A vault with no
  commit reads `no commit yet`; a history that cannot be read reads `history unreadable`. The words
  `all five kinds` beside it open the second look: all five kinds in that fixed order, each with its exact UTC time to the second
  or `none`, and what is counted. A commit's time is its committer date on the default branch.
- **The topic table** has one row per topic, with eight columns:
  - *autonomy*: `on` or `off`, with the sentence beside it. `on` says that the loop works on the topic from its next cycle and its passes may bill; `off` says that the loop leaves the topic alone. An absent or unreadable switch reads `off`.
  - *score*: four decimals, with `±` and the band's spread only where a noise band is in use; `no score yet`
    when there is none.
  - *trend*: `rising`, `falling` or `level`, or `unknown` with the reason it is unknown.
  - *goals*: the topic's pass rate as `N of M passing`; `no goals` when the topic has no goals
    record, `no approved goals` when it has a charter and no approved goal, or `goals unreadable`
    with the reason as a hint. A rate is a count, not a verdict: no state is coloured good or bad.
  - *in flight*: the topic's session work as `N claimed · N at the gate · N refused`, all three
    named when any is above zero, and marked for attention when refused work awaits rework; `none`
    when all three are zero; a dash when the server gave no numbers (a server before the column,
    or a vault whose branches could not be read).
  - *floors*: the switch's word, then the recorded verdicts: `on · N judged, M failed` or `off · N judged, M failed`, with
    the counts of each outcome and the switch's sentence as a hint. `none judged` when the topic has no verdict yet, and
    `verdicts unreadable` with the reason as a hint when a record cannot be read. The word carries no colour. See
    [the floors' verdicts](reference.md#the-floors-verdicts-improve-floors).
  - *last activity*: the newest `person` or `agent` commit, falling back to the newest of `gate`,
    `loop` and `unattributed` when neither exists.
  - *needs you*: the topic's signals, each with an icon and its words.

  The table is a table of scores, not a ranking: it has no bar, no sort and no colour by value. A
  topic that cannot be listed says why in its row.

A vault with no topics says so, and says that opening it creates one. A vault that cannot be read is not a table: its
card gives the reason (no path is configured, its folder is missing, its folder is not a git
repository, its folder has no `SCHEMA.md` at its root, or it cannot be read) and the fix, which is to
run `/knotica:use` with no name.

### The catalog's card

The catalog is not a vault, so it has a card of its own, first in the list above the vault cards
wherever it sorts. The card is headed by the word `Catalog` and the catalog's name, with no link into
the lanes and no make default control, and the catalog is never offered as a vault to open. The line
above the cards counts the knowledge vaults only.

The card gives the catalog's state in words, and by colour only beside them: `current` (green),
`stale` (neutral) or `changed by hand` (a warning). Below it one line says when the newest build was
made, the first eight characters of the commit it was made at, and how many vaults it lists, as
`built 2 d ago · a1b2c3d4 · lists 3 vaults`; a catalog whose history holds no build reads
`no build yet`. For `stale` the card says that a build refreshes it, and for `changed by hand` that a
build restores it, and holds the command `knotica vault catalog --apply` with a button that copies it.
A catalog that cannot be read gets the hole's layout, `unavailable` and its reason. With no catalog
registered there is no card, and each vault's card says `standalone — no catalog`.

### Make default

The make default control is offered on a card whose vault was read and is not the configured default.
It is the dashboard's one way to move the default, and it is a two-phase act: the first click arms
it, and the panel then says what the act moves. Nothing changes before the second click.

The panel says that this makes the vault the configured default, names the default now (or says that
no vault is the default), and says what the default chooses: the vault an act acts on when it names
none. It says that the loop works only on topics switched on, in whichever vault is the default, so
the act starts no loop work, and that nothing in any vault changes.

Confirming makes one call to write the default in the configuration. The overview then reads at once,
and the card's default mark comes from that read, not from the act. The outcome line on the card says:

- **Ready vault made the default**: that the vault is the default now, that an act which names no
  vault acts on it, and that the loop works only on topics switched on, in any vault. The next step is
  stated as: nothing follows here, since the overview shows the new default mark.
- **Vault not ready**: that it is the default now, that the loop has nothing to work on there until
  the vault is ready, and that its card says why. Nothing follows: no next step is offered until the
  vault is ready.
- **Refused**: that the default was not changed, with the server's message. A refusal for access or
  for the argument comes before the write, so the default is known to be unchanged; any other
  failure may come after the write.
- **No answer**: that whether the vault became the default is not known. The overview reads again,
  and the default mark shows what it finds.

The creation drawer's new knowledge base does not become the default. The make default control is
the only way the dashboard moves it.

### When no vault is configured

A read that finds no vault configured shows the not-configured state in one of two forms, chosen by
the cause the server gives for the refusal:

- **No configuration file, or a file that names no vault**: the title "No knowledge base is
  configured", the sentence that knotica lists the vaults its configuration names and that it names
  none yet, a copyable `/knotica:setup` command for Claude, and the line "or run `knotica init` in a
  terminal".
- **A file that cannot be read or is not valid TOML, or a cause this build does not know**: the same
  title, then the server's own message and, under it, `To fix:` with the server's fix. What the server
  said is shown as it said it.

Any other failure shows "The overview could not be read" with the server's message and the next read's
time. A failure that is not a server refusal also suggests checking that the knotica server is
running.

## Query parameters

Read once at load, in `App.tsx`. Pane/topic/vault selection round-trips into the URL as you
navigate, so a reload preserves your view.

| Param | Default | Effect |
|-------|---------|--------|
| `?topic=` | (vault-wide) | Initial topic. Reconciled against the vault's real topic list on load; falls back to the first real topic if the requested one doesn't exist. When opening a lane, topic narrows the data to that topic only. |
| `?vault=` | (none) | Names the vault shown. With no `vault`, `topic`, `lane`, `pane` or `focus` the page opens the [overview](#the-overview) instead. With one of the others and no `vault`, the vault level shows the configured default as the server resolves it at that read, and writes that name into the address, so a reload shows the same vault. The dashboard never follows a default changed elsewhere, and only the [make default](#make-default) control moves it. |
| `?pane=` | (none) | **Deprecated.** Legacy routing for bookmarks and old links — maps to the lane that absorbed the pane's content. See [Legacy `?pane=` Routing](#legacy-pane-routing) for the full table. Accepts old pane names (`ask`, `sources`, `ingest`, `improve`, `tend`) and deprecated aliases. Anything unrecognized falls back to `home` (the default landing). Use `lane=` instead. |
| `?lane=` | (none) | Initial process lane. Accepts `home`, `learn`, `answer`, `fill`, `improve`, `tend`. Unrecognized values fall back to `home`. `home` is a flat cross-topic inbox with no stages; other lanes stage their workflows as ordered rails. Use with `focus=` to anchor a stage within a lane. |
| `?focus=` | (none) | Stage name or object ID within the active lane. Unrecognized values degrade to the lane's default view. Requires `?lane=` to be meaningful. |
| `?mcp=` | same-origin `/mcp` on an `http:`/`https:` page; `http://127.0.0.1:8765/mcp` otherwise (e.g. a `file://` open of the built artifact) | HTTP-mount MCP endpoint override — point the client at a different streamable-HTTP server. The same-origin default follows whatever `--port` the server was started with, so it never polls a stale server the way a hardcoded port would. |
| `?mount=` | (auto) | `bridge` or `http` forces the transport, overriding the framed-window auto-detect. |

## Chrome

The header (`<header class="app-chrome">`) is two rows: a **context row** and a **pill nav**.

**Context row** — left side is the brand block: the `◈` mark, `knotica`, a vault picker
(a plain `<select>`, replacing the earlier "New KB" heading + picker pair once a vault list
exists — falls back to a static, Obsidian-linked heading when there is nothing to pick from),
a topic picker, and a `⊕` **creation-drawer trigger** (`aria-expanded` mirrors the drawer's open
state). Right side is a row of **status chips** — server LLM, gate baseline, and compile flywheel
— each a `<span class="health-chip ...">` tone badge paired with a sibling `InfoPopover` inside a
`.chrome-chip` wrapper (never merged into one control, to avoid two components fighting over
hardcoded dimensions), plus the mount/last-updated meta text.

**Vault shown.** The brand block opens with an `‹‹ Overview` link back to the [overview](#the-overview);
a plain click is followed in place. The vault picker lists the configured vaults, and each option takes
one of four forms:

- `<name>`: a ready vault that is not the default.
- `<name> (default)`: a ready vault that is the configured default.
- `<name> (not ready)`: a vault that is not ready. It is disabled, so it cannot be shown.
- `<name> (default, not ready)`: the configured default, not ready. It keeps its `default` mark and is
  disabled too.

Choosing a vault is view only. It changes the vault shown and the address, and nothing else: the
configured default stays where it is. A `default` chip beside the picker appears only when the vault
shown is the default.

The `⊕` trigger opens the **creation drawer**, which renders inline below the context row and
holds the "New knowledge base" and "New topic" forms together in one panel — the two were
previously separate inline forms, each with its own show/hide toggle. The drawer stays mounted
(so in-progress field text survives a close/reopen) and simply returns nothing when closed. A new topic is created in the vault shown. A new knowledge base is
added to the machine's vaults and shown; it does not become the default.

**Pill nav** (`<nav class="pane-tabs">`, second row) is six icon-plus-label buttons, one per
lane, in `process_model.py`'s canonical `LANES` order (Home, Learn, Answer, Improve, Fill, Tend).

**InfoPopover**, the non-modal `ⓘ` overlay behind every status chip, lane card, and rail stage
explanation, is a shared primitive (`InfoPopover.tsx`): click to open, click outside / press
Escape / focus-out to close, and only one is ever open at a time (a module-level signal closes
whatever else was open). It renders up to three slots — *What this is*, an optional
*What the states mean*, an optional *What to do next* — and positions itself via one of three
static alignment variants (`start`/`end`/`center`), never a measured/portaled popover.

## The six lanes

The dashboard is structured around six process lanes, each declared once in
`src/knotica/core/process_model.py`; the dashboard is a projection of that declaration.

**`home`** is the cross-topic attention inbox: a flat, rail-less lane listing what needs your
attention across all topics right now, without choosing a single topic first. The other five
lanes (`learn`, `answer`, `fill`, `improve`, `tend`) are each a complete workflow from trigger to
completion, arranged as an ordered rail of stages.

A stage is `complete` when its work finishes, `active` when it is the position the process has
reached, `blocked` when it requires human input or external action, `pending` when waiting for a
prior stage, or `unknown` — the server found no evidence either way. `unknown` is deliberately not
a guess: it is what a stage reads when nothing was recorded for it at all, rendered neutral rather
than as a warning, and it is distinct from `pending` (which asserts the stage genuinely has not
been reached yet). The rail accepts clicks to expand a stage and trigger its actions. A
**Handoff Stage** pauses the lane and hands the work back to your client's own LLM via a slash
command (`/knotica:fill`, `/knotica:ingest`) — when that work completes, you resume the lane.

Every railed lane also carries a **loop strip** above its rail — a row of small state-icon nodes
that mirrors the rail's stages, with a one-line headline (e.g. `IMPROVE · GATE ACTIVE — in
progress`) and its own `ⓘ` explaining the rail's shape and the five-state vocabulary. The strip's
shape follows the lane: `improve` is a **cycle** (its last node draws a return arc back to the
first, annotated "Prove returns to Instrument"); `tend` is **checks** (independent peer chips,
no track); every other railed lane is a straight **sequence**. Today, `improve` is the only lane
where a strip node or a rail row's disclosure toggle actually opens that stage's body (including
a "Start here" cue on the stage most in need of attention) — the other four railed lanes render
the strip as a read-only overview above their (always-visible) rail rows.

### Lane reference

#### Home

**Home** is the cross-topic attention inbox — a flat landing page showing what needs your attention
right now, across every topic in the vault shown, without filtering to a single topic. It is the
lane a vault opens on when its address names no lane, and the lane an unrecognized one lands on.

**No stages.** Home is not a rail-based workflow. It displays:

1. **Lane card grid** — six icon-led cards, one per lane, in canonical `LANES` order. Each card is
   a whole-card button (name, blurb, and a one-line stat drawn entirely from the same attention
   payload — e.g. "`N` ready · `N` running" for Improve, "`N` pending · `N` refused" for Fill) plus
   a sibling `ⓘ` explaining the lane. `Learn` and `Answer` show `—` with a popover noting they carry
   no cross-topic signal yet; open the lane to see its own state.
2. **Attention queue** — an urgency-tinted table (`AttentionTable`) listing every open signal, one
   row per signal rather than one per topic (a topic can appear more than once). Each row shows an
   urgency icon plus its word (`blocked`, `waiting`, or `running` — never colour alone), the topic,
   what needs attention, and an `[Open]` (or `[Watch]` for a running loop) button that jumps to that
   lane. The two unattended kinds, `instrument_changed` (`blocked`, the `improve` lane's Instrument stage) and `unattended_commits` (`waiting`, the `tend` lane's doctor stage), open those stages. When there is nothing to show, the queue is replaced by an empty state ("Nothing needs
   you") with a button into `Improve`.
   A topic whose canary alarm has fired adds a `waiting` row in the `improve` lane: its text is the
   server's own sentence about the fall (for example "The canary fell 3.4 standard errors below its
   baseline at main generation 7, while the main set's answers held against the main baseline's.")
   and, on a line of its own beginning `What to do next:` (the card's label), the server's sentence
   saying what to do ("Whether this means the main scalar is fitting its own questions is a
   person's decision. A person reads both lines in improve → observe; ..."), so the row says what
   to do without opening anything and tells it apart from what happened. Its button reads `[Open]`, and it
   lands on Observe with the SCALAR TREND card already open (see
   [The canary on the trend card](#the-canary-on-the-trend-card-observe)). The row appears for a
   fired alarm only: a quiet or unarmed alarm adds no row, and a topic with no canary adds none.
   Nothing in the dashboard acts on the row: it asks a person to look.
3. **Human-touch row** — a line between the queue and the drift row, `Human touches per merged change`,
   with the vault's ratio and its counts: the touches over the attributed changes, and the unattributed
   changes apart. It reads `no attributed change` when there is no attributed change to divide by, and
   `unavailable (history could not be read)` when the history cannot be read. Its `ⓘ` defines a touch:
   a commit a person made as a decision, inside a change the history attributes to someone. A server
   that predates the metric sends none, and then the row is absent.
4. **Drift row** — a fixed statement below the queue ("Note drift — not checked...") with a `ⓘ`
   explaining what drift means and offering a copyable `tend action=notes notes_action=drift
   topic=<topic>` call for your Claude client (there is no CLI subcommand for the drift scan).
   There is no button that runs the check from Home — resolving anchors is the one cost the
   attention view does not pay unconditionally, so the honest affordance is the copy-for-Claude
   call, not a client-side action with nothing wired behind it.

**Poll behavior**: Home polls `wiki_status(view="attention")` every 10 seconds (paused while the
browser tab is hidden, resuming on return) — independent of the other lanes' 2-second
`view="summary"` poll. The lane-card stats and the attention queue both read this single payload;
Home makes no other call.

#### Learn

**Learn** is the topic-scoped ingest-and-review lane: **Source → Fetch / parse → Pages → Curate**.
It absorbs the ingest journal's own progress reporting, folding its finer-grained stages onto
these four rail positions.

**Four stages, in order:**

1. **Source** — the topic and its schema are resolved and the source is stored in the vault.
2. **Fetch / parse** — the full text is fetched and parsed into page-sized sections. Runs on its
   own once a source is stored.
3. **Pages** — a **Handoff Stage** (`/knotica:ingest`): Claude writes the parsed sections into
   wiki pages under the topic while the dashboard watches and reports progress. Reaching this
   stage's terminal condition (a committed page) is the lane's actual outcome.
4. **Curate** — reviewing the written pages into a training example is its own workflow,
   deliberately decoupled from the ingest run: `Pages` reads `complete` as soon as its run ends,
   even with no curation yet, so an un-curated ingest is never "stuck" on this rail.

#### Answer

**Answer** is the topic-scoped question-answering lane: **Ask → Cite → React**.

**Three stages, in order:**

1. **Ask** — a question textarea and an `Ask` button. Submitting calls the compiled `query_engine`
   for this topic.
2. **Cite** — once the answer resolves, shows it together with the pages it cites (`AnswerCard`).
   Before that, reads "Ask a question to see its answer and citations."
3. **React** — four actions, all of which terminate inside Answer rather than navigating elsewhere:
   **Good example** / **Bad example** (curates the question into the trainset), **Note it**
   (captures the exchange as a personal note), and **Report gap** (files a knowledge gap for the
   `Fill` lane to pick up later).

#### Improve

**Improve** is the topic-scoped iterative loop, and the one **cycle**-shaped lane: **Instrument →
Observe → Gate → Heal → Promote → Prove**, with Prove looping back to Instrument.

The lane's topic header names the topic's autonomy in words, `Autonomy: on.` or `Autonomy: off.`, with the sentence the topic table uses. The dashboard shows the switch and sets nothing; the command line sets it.

Every stage body below is built from one shared **stage-body grammar** — a small set of
presentation primitives (`SectionCard`, `Stat`/`StatGrid`, `StateList`, `TermHint`) reused across
all six stages rather than each stage inventing its own layout; see
[Shared components](#shared-components). Every billed control (a call that spends model tokens or
writes files) carries a visible `billed` chip next to its button, and either arms on the first
click and bills on an explicit second confirm (`ArmedButton`), or previews on the first click and
bills on an explicit second confirm (the server-nonce two-phase flow) — never a single click.

**Six stages, in order:**

1. **Instrument** — build the golden set. Three cards: **PIPELINE** (candidates / reviewed /
   held-out counts, a seal chip, and the **Bootstrap** / **Freeze golden** controls), **TRAINSET**
   (the trainset count and **Bootstrap trainset**), and **FILES & OVERLAPS** (the train∩held-out /
   train∩reviewed / train∩candidates overlap counts, plus — behind a disclosure — the per-role
   breakdown, grouped into its `GOLDEN PIPELINE` and `LOOP CORPORA` families, drawn as the
   candidates → reviewed → held-out chain, each role name explaining itself on click).
   **Bootstrap**,
   **Bootstrap trainset**, and **Freeze golden** are billed, each behind a `billed` chip and a
   two-click armed→confirm control. **Freeze golden** refuses a reviewed set that overlaps the
   trainset.
2. **Observe** — baseline and eval cadence. Five cards: **MEASUREMENT** (latest generation,
   scalar, the frozen baseline, and the goals' pass rate), **GOALS** (read-only: the topic's charter
   and its goals, each with its state, the citation keys it must cite, its sealed sibling's state and
   its checks; its footer names the billed command that checks the failing goals,
   `knotica improve goals check --topic NAME --failing`, and no control in the card runs one; a topic
   with no goals, or none approved, names `/knotica:charter` instead), **EVAL RUN** (the four `[loop]` settings and the billed eval
   trigger), **SCALAR TREND** (the chart, behind a disclosure), and **LOST MARKS BY CAUSE** (why
   each generation lost marks, [below](#lost-marks-by-cause-observe)). **Run eval now (billed)** is a
   two-phase billed action behind a `billed` chip: the first click only quotes worker, judge, and
   thread count; the second, explicit confirm executes (**Cancel** discards, nothing bills).
   EVAL RUN prints cadence, window, threads, and the arena **SCORER** — each label carries an ⓘ
   naming the `[loop]` key and its default — and switches the scorer in place: **Use eval scorer**
   is a two-click control behind an `arms billing` chip, and the arming is the **server's**, not the
   UI's. The first click calls `improve action=loop loop_action=cadence arena_scorer=eval` with no
   `confirm`; that call writes nothing and returns a preview envelope (`requested_arena_scorer`,
   `estimated_cost`, a single-use `confirm_nonce`, `ttl=300`), which the control renders as the
   quote. The second click repeats the same call carrying that nonce as `confirm`, and only then is
   anything written — so the estimate you confirm is the one the server actually produced, not a
   number the client composed. Both legs are free; what is armed is one golden-set eval per variant
   on every *future* race. Switching back to `heuristic` stays a single click, needs no nonce, and
   applies immediately.
   Switching back to `heuristic` is free and applies in one call, and an unrecognized
   `arena_scorer` is refused with `INVALID_ARGUMENT` before any `[loop]` key is written.
   Both write `[loop] arena_scorer` in
   `~/.config/knotica/config.toml`; see [configuration](configuration.md#loop-eval-cadence-and-the-arena-scorer).
3. **Gate** — review pending `loop/c/*` candidate branches. One **PENDING CANDIDATES** card lists
   them as a state list (branch name and a right-aligned sha), each pending row carrying a
   **Show query.md diff** toggle; **Gate next candidate now** is a billed, two-phase action behind
   a `billed` chip. Requires a frozen baseline and a pending candidate. The **FLOORS** card lists the topic's recorded
   verdicts, newest first: outcome, what was judged, when, what became of it and the failed floors. The command beneath names the newest
   verdict's id. Its states:
   a spinner while it reads; `Verdicts could not be read` with the reason when the read fails; `No candidate has been
   judged yet` when the topic has no record and none is unreadable; the rows otherwise, with `N records could not be
   read` beneath when some are skipped. An outcome shows a word and an icon: `failed` (blocked), `doubtful` (warning),
   `passed` (complete), `not applicable` (pending).
4. **Heal** — live arena variant race. Two cards: **ARENA** (the race's stage word, variant count,
   gate baseline, the scorer that produced the scalars, recent-race count, and the live variant
   standings as a state list) and **COMPILE** (the billed compile trigger). **Compile now** sits
   behind a `billed` chip and a two-click armed→confirm control, since a fresh compile has no free
   preview leg. When a race **aborts** — the heuristic scorer's scalars share no scale with the
   eval-derived gate baseline, so the arena refuses to rank rather than ranking meaninglessly — a
   warn-toned **WHY THE RACE ABORTED** card appears between the two, carrying the server's own
   reason verbatim and the same **Use eval scorer** control Observe offers, so the fix is applied
   where the problem is reported. The hand-edit it performs and the prerequisites (a frozen golden
   set, the `evals` extra) stay named below it.
5. **Promote** — move a merged compile candidate to production. One **BRANCH UNDER REVIEW** card
   shows the branch's identity (name, sha, status), its score / delta / baseline stats, the
   beats-or-misses-baseline verdict, and a prompt diff. **Preview delete** sits left of **Preview
   promote** — the destructive control is deliberately never the rightmost, closest-to-thumb
   target — and each previews before a second, explicit apply.
6. **Prove** — compile and validate the new prompt against a real question, closing the loop back
   to Instrument. One **COMPILED PROGRAM** card shows the compiled version, scalar, and a prompt
   diff against the live program; one **PROBE** card lets you ask the compiled program directly —
   **Probe it** carries a `costs tokens` chip and stays a single click, since a probe is a read
   with nothing to confirm; a **BEFORE / AFTER** card compares a pinned answer against the latest
   one once you have asked.

A runner-liveness chip shows "runner: watching · pid N" or "runner: off". A chart plots the gate
scalar over generations: the horizontal axis is labelled `generation` and ticks whole generations
only (every one while there are twelve or fewer, whole multiples of 2, 5, 10, ... beyond that),
never a time. The label sits in the same 50 px under the plot that the tick numbers alone would
take, so it costs the plot no height. The legend's first row gives the generation under the pointer,
which the thinned ticks alone would not once there are more than twelve.
The chart is 180 px high, which leaves a plot area of about 113 px. The vertical axis writes all
its labels to one precision (`0.775` beside `0.800`, never `0.8` beside `0.775`); hover values
carry four decimals, as the text does. With a single generation the baseline is drawn as a short
horizontal rule at its height through the point, since a dashed line through one point has no
length and a mark would hide the point. The baseline has a legend row and a hover value but no
hover dot, which would sit over the points where the two are close. The chart follows the card's
width in both directions: narrowing the window narrows it, and the card never runs off the page.
A status poll that brings the same data redraws nothing, so the values under a resting pointer
stay; the chart is rebuilt when the data, the theme or the card's size changes.

Each stage's rendered state is derived server-side from vault evidence — dataset counts for
`Instrument`, the last recorded eval scalar for `Observe`, a pending candidate branch for `Gate`,
an unpromoted compile-history entry for `Promote` — rather than a single hand-advanced watermark.
When none of that evidence exists at all, every stage on this rail reads `unknown` instead of the
misleading `pending` ("nothing has run yet" would be a guess the server cannot back up).

##### The canary on the trend card (Observe)

A topic can carry a *canary*: a second frozen set of questions, written from the vault's sources
rather than by the topic's own loop, that nothing improving the wiki, its prompts or the other sets
ever reads. A person takes a look at it by hand (`knotica improve eval --canary --topic NAME`). If
the main scalar rises because the loop is fitting its own questions, the canary does not follow;
the alarm tells a person when the canary fell while the main set's answers held or rose.

The card shows the canary only for a topic that has one. **A topic with no canary shows no trace of
one: no line, no label, no hint that a canary could exist, and a card and chart built the same way
as before it (they take the axis, hover and width behaviour described above like every topic's).** That
is deliberate (a prompt to create a canary on every topic would be noise); the canary is created
and frozen from the command line, described in [the reference](reference.md). An older server that
sends no `canary` information reads the same way.

**Two status lines, always shown, open or closed.** They sit under the card's description, so the
state is readable without opening the chart, and the same text is what a screen reader hears for both charts.

1. **The alarm line**: a glyph, a bold lead, a dash and the server's own sentence, shown as sent
   and wrapping like prose after the dash. **The state is said once**: the server's sentence for
   quiet and unarmed already opens with its state (`Quiet: ...`, `Unarmed: ...`), so the lead is
   `Canary alarm` and the card adds no second word; a fired alarm's sentence opens with the fall,
   so its lead is `Canary alarm fired`. An unloadable canary's alarm is unarmed and its sentence
   says so and why it cannot be loaded, so it too leads with `Canary alarm` and is never called
   unarmed in one place and unloadable in another. Colour is never the only carrier, and the glyph
   differs per state: the alert triangle for fired (the most urgent state on the card), a crossed circle for unarmed, a
   broken (dashed) circle for unloadable (a cross read as a control that dismisses), none for quiet.
2. **The canary's facts**: `Canary <scalar> ± <spread> · baseline <baseline> · <n> looks taken in
   all, <r> of them readings, the rest repeats of noise measurements`. The scalar is the newest scored
   reading, the spread is the noise the canary's band recorded, and the baseline is the canary's
   own. **One noun, one count.** A *look* is what the server counts: every reading a person took
   and every repeat of a noise measurement (each spends the canary). A *reading* is a look the
   panel can draw; the readings are the server's list, and the line says how many of the looks
   taken are readings and that the rest are repeats of noise measurements, with no figure the
   server did not send. When every look is a reading it says `all of them readings`; when none is,
   `all of them repeats of noise measurements`, and with a band in use it adds how many of them set
   the band: `, 5 of which set the band` when they are some of the looks (the band's own count of
   repeats), `that set the band` when they are all of them (the same five are not said twice). One
   look is `1 look taken in all, the one a reading` (or `the one a repeat of a noise measurement`),
   never a plural for one. While the readings are
   not known (the other call has not arrived, or it holds another topic) the line says only
   `<n> looks taken in all`. With no scored reading the scalar part reads `Canary: no reading yet`
   (no reading at all) or `Canary: no scored reading yet` (readings, none scored). Every number is
   the server's, formatted to four decimals; the dashboard computes no difference, margin or state.

When the alarm has fired, a third line, **What to do next**, carries the server's `fix`.

**What each state says, and what to do next**

| State | The alarm line | The facts line | What to do |
|---|---|---|---|
| No canary | nothing | nothing | Nothing here: no canary line or panel. |
| A canary, no band in use | `Canary alarm`, then the server's reason (`Unarmed: no canary band is in use. A person measures the canary's noise and puts its band into use.`) | `Canary: no reading yet`, or `Canary <scalar> (no canary band in use)`, then the looks taken; `(no canary band in use: the adopted band is stale)` when a band exists but is for another canary set or instrument | Follow the sentence: measure the canary's noise and put its band into use. |
| A band, no reading yet | `Canary alarm`, `Unarmed: no scored look has been taken under the canary band now in use. A person takes a canary look.` | `Canary: no reading yet · baseline <baseline> · 5 looks taken in all, all of them repeats of noise measurements that set the band` | Take a canary look. |
| Quiet | `Canary alarm`, `Quiet: the canary's look at main generation 7 did not fall beyond its noise.` (or, when the canary and the main answers both fell, a sentence saying so and that the alarm fires only when the main answers hold or rise) | scalar, spread, baseline, looks taken | Nothing. **Quiet is not good news**: it says the newest look did not fall beyond its noise, not that nothing is wrong; it takes the neutral tone and no glyph. |
| Fired | `Canary alarm fired`, then the fall in standard errors, the main generation and whether the main answers rose or held | scalar, spread, baseline, looks taken | **What to do next** shows the server's fix: whether the main scalar is fitting its own questions is a person's decision; read both lines; the alarm ends only with a person's canary look paired with a higher main generation, a new canary freeze, or the canary's band put into use again. |
| Unarmed, for another reason | `Canary alarm`, then one of the server's sentences: the band is stale; the newest look ran on another instrument or canary set; its commit has no main reading to pair with; the topic has no main baseline, or its baseline is on another instrument, golden set or commit, or its answer quality cannot be derived; the main band is not in use | as above | Each sentence names the person's next act. An unarmed alarm is not a quiet one: it has not looked. |
| Unloadable | `Canary alarm`, then `Unarmed: the canary cannot be loaded (<reason>): <why>.` (`manifest`, `seal` or `equal-text`) and the way out | `Canary: <n> looks taken in all, <r> of them readings, ...` (the readings as above; one colon in the line), or `Canary: looks are not counted while its manifest cannot be read.`; no scalar or baseline | Restore the canary's files from the vault's history, or generate and freeze a replacement. The panel draws nothing and says so. |

**The card opens by itself when the alarm is fired**, and only then: otherwise it is collapsed
under **▸ Show details** (open, the button reads **▾ Hide details**). A person's own click wins: once you close or open the card it stays that way
for as long as you stay on this topic, and a firing that arrives later opens a card you have not
touched. Switching topic forgets your choice.

**The second panel.** Opened, the card holds the main chart, labelled `Main scalar`, and under it
a panel as tall as it (180 px, about 113 px of plot each) labelled in visible text **`Canary — its own scale; its questions are written from
sources`**. The two share the generation axis (whole generations, labelled `generation`, as above)
and a y axis of one width, so their plot areas line up. Hovering one generation draws one vertical
hairline in both and reads both; it carries the generation across and never a height, since the
two scales are not comparable.

- One hollow circle per reading that scored and was paired with a main generation, at that generation.
- Dotted segments only between the newest readings of two adjacent generations; a generation with no
  reading breaks the line, and several readings at one generation are points with no segment.
- The canary's own baseline, dashed, in the baseline colour (a short rule through the point when
  there is a single generation, so the point stays visible). No band is drawn: a band would be a margin the dashboard computed.
- Its own scale, drawn around its own values and its baseline with room either side and never
  narrower than 0.02, so one value still has a scale of several numbers.
- Magenta for the canary's points, a token that clears the 3:1 non-text floor on both themes;
  the circles, the dotted line and the text lines carry the meaning as well as the colour.

**Why a gap between the canary's level and the main scalar's is not evidence of anything.** The
canary's questions are written from sources, not by the loop, so they are harder or easier than the
golden set in ways nobody measured: the two scalars sit on different scales, which is why the panel
has its own axis. Only the canary's movement against its own baseline, in units of its own noise,
means anything, and the alarm already says that. Do not read the distance between the two lines.

**What a panel with nothing to draw says** (one muted line in the panel's slot; the status lines
still show):

| Case | Line |
|---|---|
| The canary has no reading | `No canary reading yet. Its first point appears after a person takes a canary look (knotica improve eval --canary).` (the command is never broken across two lines; the facts line may say looks were taken, all of them repeats of noise measurements) |
| Readings, none can be drawn | One line, the lead and what was left out: `Nothing to draw. Not drawn: 1 stopped at a per-run ceiling (no score recorded).` or `Nothing to draw. Not drawn: 1 scored reading with no main generation to pair with.` |
| The canary cannot be loaded | `Nothing can be drawn while the canary cannot be loaded.` (never the no-reading line, and never the command, which would be refused) |
| The topic has no main reading | No canary panel, and no chart: the card shows its description and the canary's status lines. (`No eval has run for this topic yet.` is the MEASUREMENT card's line, not this card's.) |

**A reading that did not score is named, never drawn as zero.** A reading ends `scored`, or without
a score: `ceiling` (a per-run ceiling was passed), `failed` (a request failed or a question could
not be graded) or `interrupted`. Such a reading has no score and no pairing, so it has no point;
under the chart a muted line accounts for what was left out, for example `Not drawn: 1 stopped at a
per-run ceiling, 2 failed (no score recorded); 1 scored reading with no main generation to pair with.`
It accounts for the readings not drawn and nothing else: the repeats of noise measurements in the
facts line's count were never readings to draw. A scored reading whose commit has no main reading
in the window cannot be placed on a generation, and is named the same way. When no reading can be
drawn at all, the same sentence is the panel's one line (above) and is not said twice.

**Defaults, in one place**: the card is collapsed unless the alarm is fired; decimals are four (in
the text and on hover); both charts are 180 px high (a plot of about 113 px each) with the x axis' 50 px shared by the numbers and the label; the numbers are the server's; a topic with no canary shows nothing of it; the
Home row appears only for a fired alarm. The card reads the canary from two calls it already
makes (`wiki_status` summary and `metrics_read`) and adds none.

##### Lost marks by cause (Observe)

The fourth card of Observe answers *why* the topic lost marks, generation by generation, beside the scalar it comes from. It is read-only and free: no button, no `billed` chip. What it shows is explained in [Why a question lost marks](self-improvement.md#why-a-question-lost-marks); every field is in the [reference](reference.md#why-a-question-lost-marks-improve-diagnose-and-diagnostics_read).

**Where its data comes from.** One tool call and no other: `improve` with `action=diagnostics_read`, for the open topic and the vault shown, sending no `limit`. The window is therefore the server's default, the newest `100` generations, shown **oldest first**. The card does not say when older generations exist beyond them; read those one at a time with `knotica improve diagnose --topic NAME --generation N`. A caption under the heading says what a row is and that shares are of the questions that lost marks.

**One row per generation**, with these columns:

| Column | Shows |
|---|---|
| `gen` | The generation number. A `new golden set` chip sits beside it when the golden set changed (below). |
| `recall` | The generation's `recall` with three decimals; `—` when it has none. |
| `missed without loss` | Questions that missed a cited page and kept full marks, in muted text. Not a cause. |
| `lost` | `lost_marks` out of `questions`, such as `4/6`. |
| `questions that lost marks` | A bar. Its track is all the questions, and each cause's segment is that cause's count over `questions`, so one lost question stays one question wide and the unfilled part is the questions that kept full marks. A cause with no question draws no segment. |
| `knowledge absent`, `not retrieved`, `synthesis wrong`, `unclassified` | Each cause's share of the lost marks as a whole percent. When nothing was lost the four cells read `no lost marks` instead. |

**The four causes are the legend.** Each cause's column header carries its swatch and its name. The headers `recall`, `missed without loss`, `lost` and the four causes open an explanation on click, as every ⓘ term does; the cause headers define the cause. The colours fill the bar and the swatches only and are never the colour of a text; each is tested to the 3:1 contrast of a non-text mark on both themes, and the build fails if a text takes its colour from one. A colour is never the only signal: the label names every cause, and `unclassified` is hatched where the other three are solid.

**A skipped generation** is one row that reads `skipped: <reason> — <gloss>` across the row, the gloss being one of: `manifest_unreadable` (its manifest cannot be read), `no_trace` (its manifest holds no retrieval trace), `commit_unavailable` (its commit is not in this vault), `golden_set_unavailable` (its golden set cannot be read). The generations around it are rows as usual.

**The golden-set mark.** A diagnosed generation whose `dataset_sha256` differs from that of the nearest diagnosed generation before it carries the `new golden set` chip and a dashed line above its row: its questions are not the previous row's. A skipped row holds no digest, so it neither marks nor resets the comparison, and the first diagnosed row is never marked. Two rows of one digest with a skipped row between them are neither marked.

**States.**

| State | The card shows |
|---|---|
| Before the first answer for this topic and vault, and when the dashboard has no client | `Reading lost marks by cause…` |
| The topic has no generation | `no evaluation recorded for this topic yet — run one from EVAL RUN above, and its lost marks appear here.` |
| One generation | One row, and the caption adds `One generation so far: nothing to compare yet.` |
| The read failed | The server's message and its fix as one muted line. The card does not retry; the next opening or rise reads again. |
| More than 24 rows | The table scrolls inside the card, up to 24 rows and the header at a time, and it opens on the newest row. It never scrolls the page. |

A reading belongs to the topic and vault it was taken on: after a switch the card shows the loading line until the new answer arrives, never the previous topic's rows.

**The two moments it reads, and no other.**

1. When Observe opens on a topic, and again when the topic or the vault shown changes.
2. Each time the newest generation of the topic's scalar history **rises from a known value**, such as after a run from EVAL RUN completes and the history gains a generation. An empty loaded history counts as zero, so a topic's first evaluation reads. A history that first loads after the stage opened sets the known value and reads nothing.

**What it never reads on:** a status poll, a change of theme, opening or closing the scalar chart's details, a history that is unchanged, or a newest generation that did not rise. A rise costs one read, so the card costs one call per new evaluation.

**One redundant read after a switch between vaults.** The scalar history the card watches carries a topic and no vault. After a switch to another vault that holds a topic of the same name, the first vault's history still counts as a known value; when the new vault's newest generation is higher, its arrival reads as a rise and one more read follows. That read answers what the switch's own read already answered, so it is harmless, and there is at most one per switch.

#### Fill

**Fill** is the per-topic gap-filling workflow: **Gap → Discover → Approve → Ingest → Gate**. See
[gap-fill.md](gap-fill.md) for the full context.

**Five stages, in order:**

1. **Gap** — browse diagnosed gaps waiting for sources. Lists open gaps from `fill action=gaps_read`.
   Each card shows the fault class, filed date, the unanswered question, and reference pages, plus
   the one gap-side decision: **Dismiss…** opens a reason form (a non-empty reason is required,
   mirroring the reject form) and confirming marks the gap dismissed — which also closes the gap's
   still-open suggestions as rejected in the same commit; the outcome sentence says how many closed
   with it. An `approved` suggestion that already has a live candidate branch is spared the cascade —
   the gate dispositions it. Reopening a dismissed gap is MCP/CLI-only
   (`fill action=review_gap decision=reopen`) since this page lists open gaps; a re-drain then
   re-proposes its sources, because a cascade closure does not dedup discovery.
2. **Discover** — runs source discovery directly from the dashboard, not a handoff: **Discover
   sources…** is a two-phase billed action (a preview click quotes how many gaps would be drained
   and the estimated cost; a second, explicit confirm runs it and stages ranked suggestions). The
   outcome sentence also reports what the drain declined or cleaned up: candidates skipped as
   already ingested in the vault, and stale queue records closed (already-in-vault sources and
   per-gap duplicates of one source).
3. **Approve** — triage discovered source suggestions. One toolbar carries the filter pills
   **pending** / **accepted** (the underlying filter value is `approved`; the label reads
   "accepted" to avoid colliding with the row's own `Approve` button) / **all** with their counts,
   a **Refresh** control, the topic-wide **refused** and **ingested** outcome chips, and the sort
   order.
   - **Sort**: **priority** (the default — reputability score descending, ties broken by discovery
     rank, unrated sources last) or **newest** (the server's own order). Sorting is client-side
     over the records already loaded; when the read has more to give, the toolbar says so.
   - Each suggestion is a collapsed row: a reputability-tier-toned left edge with the tier word,
     the source title as the link, `rep` and `rank` as tabular values, and one provenance line
     (venue · citations · open access · gap-origin badge). The row's disclosure expands the failed
     question, references, snippet, authors, DOI, reputability signals, and fault class /
     generation / provider.
   - Actions on an undecided suggestion: **Approve**, **Reject…** (requires a reason), **Defer** —
     three equal-weight quiet buttons, distinguished by tone rather than by weight. Opening the
     reject form expands the row, so the reason is written against visible evidence.
   - Decided suggestions show the recorded decision inline; rejected-by-gate outcomes show the
     score delta and worst-regressed questions behind the disclosure.
   - The list paginates with a **Load more** cursor.

   > [!IMPORTANT]
   > There is no "mark as ingested" button here. Marking a suggestion ingested is reachable only
   > by calling the underlying tool directly, not from the UI.

4. **Ingest** — a **Handoff Stage** (`/knotica:fill`): Claude writes approved sources and their
   pages into the vault, then gates the ingest. When complete, you resume.
5. **Gate** — see the ingest result (merged, refused with regressed questions, refused by the floors, or blocked
   pending a baseline). A refusal by the floors names each failed floor with its count, in the GATE VERDICT card and
   beside the refusal in the list. No action — the result is final.

#### Tend

**Tend** is the per-vault maintenance lane: **Doctor → Lint → OKF → Migrate → Drift**. It merges
the old VaultPane Checks surface with personal marginalia.

**Five stages, in order:**

1. **Doctor** — vault mutation consistency check. Run/refresh; "Show fix guidance" (CLI commands
   only, not automatic restore); "Repair dry-run" lists tracked/untracked paths with checkboxes,
   then **Apply selected** or **Apply all tracked** (both confirm before running). Health chip:
   green (no warnings), yellow (warnings present), red (failures present).
2. **Lint** — schema and markup validation. Scope picker (topic / whole vault); inspect-only, no
   auto-repair — fix flagged pages via Claude or Obsidian. Health chip: green (no violations),
   yellow (<10 violations), red (10+).
3. **OKF** — consistency of owned-knowledge fields (OKF). Check, then dry-run / apply repair
   (apply confirms; it writes files and creates one git commit). Health chip: green (no issues),
   yellow (warnings), red (failures).
4. **Migrate** — schema evolution. When the vault's top-level `SCHEMA.md` changes, this stage
   signals that pages need refresh. No automated action — the stage remains pending, signalling
   that human review is warranted before running `knotica tend migrate --dry-run` to preview and
   `--apply` to execute.
5. **Drift** — personal notes anchor resolution. Browse your own [notes](notes.md) and resolve
   anchor drift. Two views: **Browse** (filter by intent and anchor status; recheck/promote/archive
   actions) and **Review drift** (one item per anchor needing attention; re-anchor/detach actions).
   Every mutating action previews on the first click and applies only on the second. **Promote…**
   offers **Training example** always and **Knowledge gap** only for dispute/gap/question notes.

## Handoff Stages

Two stages carry **Handoff Stages**, where the dashboard pauses and hands work back to your
client's own LLM via a slash command. When the command completes, you resume the lane.

Every handoff line ends with the vault shown, so the command works in that vault and never falls back
to the configured default: `/knotica:<command> <suggestion-id> <topic> <vault>`. The prose above the
line names the same vault.

The Handoff Stage carries:
1. **Narration** — a plain-English explanation of what just happened and what needs to happen next.
2. **Dispatch button** — if your host supports it (Claude Desktop Chat with the ext-apps bridge),
   a clickable button that invokes the `/knotica:*` command directly. It disables and shows the
   busy spinner while the send is in flight, and reports the failure inline if the host rejects it.
3. **Copyable command** — the full slash-command text, always copyable, for any client or host.
   The button copies the command *plus* its one-line narration, because a host without slash
   commands routes on the prose. Present at every tier: where a dispatch button exists it sits
   beside it as **Copy it instead**; where none does it is labelled **Copy the instruction**.

**Confirmation follows the only honest signal the tier has.** At tiers A and B — a host that can
dispatch — the stage confirms on a successful *send*. At tiers C and D there is no send, so a
successful clipboard write is the only evidence the payload left the dashboard at all; the stage
confirms on the copy instead (**Copied.** Paste it into your Claude session). Either way, the same
**NEXT STEP → Fill → Gate** block renders once the handoff is confirmed — including on the plain
HTTP mount, which has no dispatch bridge and previously reached no confirmed state at all.

### When it is your turn

On the states where the session is waiting on *you* rather than on Claude — a session not yet
opened, a candidate written and awaiting submission, a refused candidate to rework, a session
swept after 24 hours — the stage shows the in-lane control for that state (**Open a session**,
**Submit**, **Rework it**, **Reopen**). Clicking it opens a panel underneath, it does not act:

- it says why the step happens in your Claude session rather than in the dashboard — the dashboard
  can *read* a candidate session, but only Claude can write into one;
- it offers the dispatch button your host's tier supports, plus the copyable command;
- after a dispatch resolves it states **Sent to your Claude session**, and keeps saying so while
  the 3-second session poll watches for the write. The panel stays open and updates on its own.

Dispatch is always a second, explicit click — opening the panel never sends anything. The command
is the same for all four states (`/knotica:fill <suggestion-id> <topic> <vault>`): it branches on the
session's own state, so one command serves four entry points.

The one exception is **blocked** — a session with no frozen gate baseline — which gets no control
at all, because no in-lane click can freeze a baseline. The stage's narration names the fix
instead: freeze one in `improve` · instrument.

**Handoff targets:**
- `/knotica:ingest` — continues the `Learn` lane's **Pages** stage: writes the stored source's
  content into wiki pages. See [../commands/ingest.md](../commands/ingest.md).
- `/knotica:fill` — continues a gap-fill session from the `Fill` lane's **Ingest** stage: writes
  an approved source's pages into the vault and gates the ingest. `Discover` (Fill's second
  stage) is *not* a handoff — it runs as a two-phase billed dashboard action instead. See
  [../commands/fill.md](../commands/fill.md) and [gap-fill.md](gap-fill.md) for the full protocol.

## Legacy `?pane=` Routing

The dashboard's earlier panes (`ask`, `sources`, `ingest`, `improve`, `tend`) are now lanes. Old
bookmarks and URLs using `?pane=` are automatically rerouted to the lane that absorbed their
functionality. The mapping is:

| Legacy `?pane=` | Routed to | Lane | Stage |
|---|---|---|---|
| `ask` | `Answer` | `answer` | Ask |
| `sources` | `Fill` | `fill` | Approve |
| `ingest` | *(removed — no dashboard surface)* | — | — |
| `improve` | `Improve` | `improve` | Observe |
| `tend` | `Tend` | `tend` | Doctor |
| `loop`, `arena`, `datasets`, `golden` | `Improve` | `improve` | Observe |
| `vault`, `notes` | `Tend` | `tend` | Doctor |
| `home`, `learn`, `answer`, `fill` | corresponding lane | — | default stage |

Any unrecognized `?pane=` value defaults to `home` — the same landing a bare URL gets.

## Shared components

Embedded inside other lanes, not top-level:

| Component | Lives in | What it does |
|-----------|----------|---------------|
| Icon set (`icons.tsx`) | Everywhere | 26 inline stroke-SVG glyphs (lane marks, stage-state marks, six Improve stage marks, plus utility icons) — no icon font, no external fetch, always `aria-hidden` and paired with visible or `sr-only` text. |
| InfoPopover / CopyBlock / EmptyState | Chrome, Home, every railed lane's `ⓘ` explanations | The non-modal `ⓘ` overlay ([Chrome](#chrome)), a mono code block with a copy button, and the shared icon/title/sentence/one-action template used for empty and zero states. |
| LoopStrip | Every railed lane | The state-icon strip above the rail — see [The six lanes](#the-six-lanes). Draws its lane/stage copy from `lanes/laneMeta.ts` and `lanes/stageMeta.ts`. |
| Stage-body grammar (`SectionCard`, `Stat` / `StatGrid`, `StateList`, `TermHint`) | Every Improve stage; Answer's React card; Fill's Ingest/Gate stage | The shared layout primitives every stage interior is built from: a titled card with header/footer slots, a label/value stat grid, a list of state-tinted rows, and a click-to-open term explainer that pairs with `InfoPopover`. |
| Scoreboard, prompt diff, promote/delete preview (`ScoreboardPanel`, `PromptDiff`, `PromotePreview`, `DeletePreview`) | Improve lane (Promote stage mainly; `PromptDiff` also in Gate and Prove) | Per-topic baseline summary, unified prompt diffs, and preview-before-apply confirmation for promoting or deleting a candidate branch. |
| Note-promote dialog (`NotePromoteDialog`) | Tend lane (Drift stage) | Offers **Training example** always and **Knowledge gap** for dispute/gap/question notes, from `DriftStage`. |
| Process brief / outcome (`ProcessBrief`, `ProcessOutcome`) | Beside every process trigger, in every lane | The lifecycle contract, rendered — see below. |

### What every action tells you

Every action that spends, changes the wiki, or hands work to your Claude session answers the same
six questions, in the same order, everywhere on the surface:

| | Question | Where you see it |
|---|---|---|
| 1 | *Something here wants me.* | The control, where you are standing — and on Home when it is why a topic is stuck |
| 2 | *Why is this necessary?* | The **why …** link beside the control, first half |
| 3 | *What will happen, and what will it cost?* | The same link's second half, plus the spend chip (`billed`, `arms billing`, `costs tokens`) and whichever confirm the action uses |
| 4 | *What is happening now?* | The control's own spinner and busy state |
| 5 | *What was done?* | A line that states what changed — never a list that silently re-reads itself |
| 6 | *What's next, and why?* | A **NEXT STEP** line naming a lane and stage, or saying plainly that nothing follows |

The answers are data, not habit: they live in `dashboard/src/lanes/processMeta.ts`, one row per
process, and a test suite refuses a build where a mutating action has no row, a row nothing wires,
a follow-up pointing at a stage that does not exist, or two processes sharing copy. Two consequences
are worth knowing as a reader. A handoff — Fill's ingest, Learn's pages, `tend migrate` — will only
ever tell you that the instruction was sent, how often the panel re-reads, and where the work lands;
it will never claim the work is progressing or done, because the dashboard cannot see it. And
**Ask** and **Probe it** are the two deliberate exceptions to two-phase billing: both call a model
on a single click, both wear a `costs tokens` chip, and they are the only two rows in the registry
that do.

### Who the dashboard acts as

Every tool call the dashboard makes declares `principal_surface="dashboard"`, attached where the
call leaves the client so no lane can omit it. It leaves `principal_kind` and `principal_id` empty
(the default for both), so a commit made from a dashboard click is recorded as the owner, a person,
acting through the `dashboard` surface. Read-only calls carry it too and the server ignores it. The
declaration is self-declared and not authenticated: see
[Who acted](reference.md#who-acted-trailers-the-declaration-and-the-human-touch-metric). Because of
that record, a commit made from a dashboard click counts as a person's when its operation is a
decision. Home's [human-touch row](#home) shows the vault's metric; `knotica status` prints the same
metric.

## Design language

The dashboard is dark-first, mono-voiced, and grayscale-led — a structural grammar (borders,
spacing, uppercase micro-labels) carrying most of the hierarchy, with a small set of semantic
hues (danger/warning/success/info/neutral) reserved for state, never for decoration. A light theme
is still supported via `prefers-color-scheme`; all tokens live in `dashboard/src/theme.css`.

## Obsidian links

Most file, page, and citation references render as clickable `obsidian://` links once the vault
path is known — citations, lint hits, doctor paths, and the metadata tree open directly in
Obsidian instead of as inert text. A few paths stay plain text by design: a note's own path, a
suggestion's reference pages, and the dataset file paths.

## Develop / rebuild

The dashboard is a single Preact app (Vite, inlined into one self-contained
`dist/index.html`) packaged into the wheel at build time.

> [!TIP]
> An installed end user needs no Node/npm toolchain. The built artifact ships pre-built inside
> the wheel; only someone rebuilding the dashboard itself needs the steps below.

```sh
cd dashboard
npm install
npm run lint
npm test
npm run build
```

This regenerates `dist/index.html` and copies it into `src/knotica/dashboard/app.html`, the file
the server reads at runtime (falling back to `dashboard/dist/index.html` for a source checkout
without a packaged build).

Style is enforced by [Biome](https://biomejs.dev/), pinned to an exact version in
`dashboard/package.json`. `npm run lint` (`biome check .`) lints **and** format-checks in one
pass, so it is the whole style gate; `npm run lint:fix` applies the safe fixes and the
formatter. The same check runs as `make dashboard-lint` — a prerequisite of `make verify`, so
the canonical chain covers TypeScript and CSS the way `ruff` covers Python — and as the first
step of the `Dashboard` CI workflow. The configuration lives in `dashboard/biome.jsonc`, whose
comments record why each setting and each disabled rule is what it is.

Local HTTP preview, with the loop watcher running alongside so the Improve lane has live data:

```sh
knotica mcp --http --port 8765 &
knotica improve loop --topic agentic-systems &
open 'http://127.0.0.1:8765/?lane=improve&topic=agentic-systems'
```

See [architecture.md](architecture.md) for how the dashboard's two mounts fit into the MCP
server as a whole.
