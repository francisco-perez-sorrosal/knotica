# Command & Tool Reference

The complete, dense lookup for every command and tool knotica ships: the `knotica` CLI, the MCP
tool surface, MCP resources and prompts, the `/knotica:*` plugin aliases, the vault's on-disk
layout, and the error codes a caller can actually hit. For a guided first run, see
[tutorial](tutorial.md); for `config.toml` and env vars, see [configuration](configuration.md).

## Table of contents

- [CLI](#cli)
- [MCP tools](#mcp-tools)
- [MCP resources and prompts](#mcp-resources-and-prompts)
- [Plugin aliases](#plugin-aliases)
- [Who acted: trailers, the declaration and the human-touch metric](#who-acted-trailers-the-declaration-and-the-human-touch-metric)
- [Unattended writes: the switch, the writer floor and the repair](#unattended-writes-the-switch-the-writer-floor-and-the-repair)
- [The overview: every configured vault in one read](#the-overview-every-configured-vault-in-one-read)
- [Working sessions: `begin`, `claim` and `end`](#working-sessions-begin-claim-and-end)
- [Capability classes](#capability-classes)
- [Vault layout](#vault-layout)
- [The vault charter and the catalog](#the-vault-charter-and-the-catalog)
- [Error envelope](#error-envelope)

## CLI

`knotica --version` prints the package version and exits 0. Bare `knotica` (no subcommand)
prints help to stderr and exits `2`. `knotica <cmd> --help` prints argparse help on stdout and
exits 0. The 13 registered **top-level** subcommands, in help-listing order — the six
process lanes plus the seven commands that belong to no lane:

```
init, desktop, mcp, status, overview, prompt,
home, learn, answer, improve, fill, tend,
service
```

The lane names are spliced into `COMMAND_NAMES` from `core/process_model.py`, so the CLI, the
MCP lane dispatchers and the dashboard rails all project the one declaration.

Every command that moved under a lane keeps working under its old top-level name: `main` rewrites
the invocation and prints a one-line deprecation notice **to stderr**, never stdout, so a `--json`
pipe and the SessionStart hook's `2>&1` capture both stay clean. The old names are absent from
`--help` from day one.

> [!IMPORTANT]
> **stdout carries data only; stderr carries every message** (info, warnings, errors, debug,
> progress). Scripts that parse `knotica` output must read stdout, never stderr. Three exceptions:
> `tend guillotine`'s human-readable report (not `--json`) prints to stderr, and neither
> `improve loop` nor `tend okf` writes to stdout at all — neither has a `--json` mode.

### Exit codes

| Code | Constant | Meaning |
|---|---|---|
| 0 | `EXIT_SUCCESS` | Success — a check may have WARNed but nothing FAILed. |
| 1 | `EXIT_ERROR` | A check FAILED or the operation failed. |
| 2 | `EXIT_MISUSE` | Bad arguments — argparse also emits this. |
| 3 | `EXIT_NOT_CONFIGURED` | No `config.toml` / vault resolved. |
| 4 | `EXIT_MIGRATION_AVAILABLE` | `tend migrate --check` only; up-to-date is `EXIT_SUCCESS`. |
| 5 | `EXIT_NO_GOLDEN_SET` | `improve eval` only: topic has no golden set — run `improve eval --bootstrap` first. |
| 6 | `EXIT_ACCESS_DENIED` | The call's principal lacks the capability class it needs; nothing ran. |
| 7 | `EXIT_NO_CANARY` | `improve eval --canary` (an evaluation or a measurement) only: the topic has no frozen canary — generate and freeze one first. |
| 75 | `CODE_CHANGED_EXIT_STATUS` | A loop daemon or a watcher ended because the code on disk changed under it. Not a failure: the service manager starts a daemon again, and a person starts a watcher again. |

`tend guillotine` reuses the small integers as **command-local** labels: `EXIT_CLAIM_NOT_FOUND = 1`,
`EXIT_PATCH_FAILED = 3`, `EXIT_APPLY_FAILED = 4` — same values, guillotine-specific meaning.

The unconfigured message is byte-identical everywhere it appears:

```
knotica is not configured — run `/knotica:setup` (Claude Code) or `knotica init` (CLI).
```

### Flags common to every top-level subcommand

| Flag | Default | Meaning |
|---|---|---|
| `--quiet` / `-q` | off | Suppress info lines (warnings/errors still print). |
| `--verbose` / `-v` | off | Emit debug context to stderr. |
| `--no-color` | off | Disable color (also auto-off when not a TTY, `NO_COLOR` set, or `TERM=dumb`). |
| `--no-input` | off | Never prompt; fail fast if required input is missing. |
| `--principal-kind KIND` | empty | Who is acting: `human`, `agent`, `gate` or `policy`. Leave empty unless you were told to declare a principal. See [Who acted](#who-acted-trailers-the-declaration-and-the-human-touch-metric). |
| `--principal-id ID` | empty | The acting principal's id (required with `agent`, `gate` or `policy`). Leave empty unless you were told to declare a principal. |

All 13 top-level parsers take these six, and so does every nested subcommand, at every depth and in
either position — `knotica tend --quiet okf check`, `knotica tend okf --quiet check` and
`knotica tend okf check --quiet` all mean the same thing. A lane suppresses its members' own
defaults on registration, which is what keeps a flag typed *before* a subcommand name from being
silently discarded.

`--json` is **not** common — each of these adds its own: `tend doctor`, `tend doctor repair`,
`status`, `tend migrate`, `tend guillotine`, `improve eval`, `improve bootstrap-train`,
`improve freeze`, `improve compile`, `improve promote`, `service status`.

### Subcommands

The `goals`, `hot` and `progress` verbs, and what a goal check costs, are explained in [goals](goals.md).

| Command | Mutates | Flags (default) | Notes |
|---|---|---|---|
| `init` | Yes | `--yes` off<br>`--vault PATH` prompts, or `~/dev/data/knotica` under `--yes`<br>`--topic NAME` none<br>`--remote {none,gh-private}` `none`<br>`--desktop` off | Setup wizard: scaffold template → `git init` + commit → optional GH remote → write `config.toml` → register MCP server → optional Desktop patch → warm the launch tool. Interactive prompts fire only when not `--yes`/`--no-input` and stdin is a TTY. Env overrides: `KNOTICA_DESKTOP_CONFIG`, `KNOTICA_MCP_FROM`. |
| `desktop install` | Yes | (common only) | Patches (or creates) the Desktop config's `mcpServers.knotica` entry — additive, `.bak` backup, every other server preserved, `env` carried over untouched. |
| `desktop status` | No | (common only) | Read-only. Prints `command`, `args`, `env` (names only, never values). |
| `mcp` | Serves | `--vault NAME` none<br>`--http` off<br>`--host HOST` `127.0.0.1`<br>`--port PORT` `8765` | Serves the MCP tool surface. Stdio mode blocks until disconnect; stdout is the JSON-RPC channel — no diagnostic byte reaches it. `--http` needs the server's HTTP extra (`uvicorn`). |
| `status` | No | `--json` off<br>`--topic NAME` none<br>`--wide` off<br>`--nudge` off | Pure read: pages/curated/unpushed counts per topic, last lint. With `--nudge`: renders the cross-topic attention view using `view="attention"` (cheaper than default: no full-vault lint walk, no note-anchor git subprocess — renders the same signal set the dashboard Home derives: unreachable gate baselines, refused-awaiting-rework, aborted arena races, pending suggestions, open gaps with no discovery run, open gaps the vault already answers, compile-ready topics, live runners — eight signals, the same eight). `--nudge` is used by `knotica home` and kept permanently in the API because the shipped SessionStart hook calls it. Every form also reports the vault's `human_touch` block (table: one `Human touches per merged change` line; `--json`: the `human_touch` key) — see [Who acted](#who-acted-trailers-the-declaration-and-the-human-touch-metric). |
| `overview` | No | `--json` off (a table) | Pure read, never billed, nothing kept: every vault the configuration names, each with its topics' scores, bands and trends, its last activity and what needs attention, from one call of `read_overview` — the same answer the `vault` tool gives with `action="overview"`. `--json` prints exactly that object (`indent=2`, no other byte) on stdout. The table has a title, a header and one line per vault: its name (cut at 17 characters with `…`), `default` for the configuration's default, `managed`, the `blocked`, `waiting` and `running` counts, and the newest commit a person or an agent made as `person 3d ago` or `agent 2h ago` (its date past 30 days, `none yet` when neither has one, `unreadable` when its history could not be read); then one line per topic: its name, its score to four decimals with `±` and the spread where its band is in use (`-` with no score), and its trend, with the reason in parentheses when it is `unknown`, then its goals in words (`goals 2 of 6 passing`, `no goals`, `no approved goals`, `goals unreadable`; on a line of its own at the `needs:` indent when the topic's line would pass 80 columns); under a topic with signals one `needs:` line names their kinds as raw identifiers in the answer's order, continued on further lines at the same indent between two kinds. A vault or a topic that could not be read is a line reading `unavailable` and its reason. No colour, and no line passes 80 columns. Exit `0` once it answered, holes included; `3` with no vault configured or none named, nothing on stdout and a message on stderr that depends on the cause ([when nothing is configured](#when-nothing-is-configured)); `2` for a bad flag. Every field and value of the answer, and how each is decided: [the overview](#the-overview-every-configured-vault-in-one-read) |
| `prompt <operation>` | No | `operation` positional, required (`ingest`\|`query`\|`lint`\|`curate`)<br>`--topic NAME` `""`<br>`--vault NAME` the configured default vault<br>`--source`, `--question`, `--verdict` parity-only, not consumed by this adapter | Renders the vault-resolved operation prompt body verbatim to stdout — byte-identical with the MCP `prompts/get` handler. `--vault` renders that configured vault's prompt; a name that does not resolve is named on standard error, nothing is printed, and the exit is `3`. |
| `home` | No | (common only) | The cross-topic inbox: what needs attention right now, as plain text. Exits `0` **unconditionally** — an unconfigured install is an empty inbox, not an error — and signals emptiness with empty stdout. Polls the MCP `wiki_status` tool with `view="attention"` (no full-vault lint, no note-anchor resolution — only per-topic gap queue and runner liveness). Implemented via `status --nudge` to keep the two surfaces aligned. |
| `learn` | No | (common only) | Guidance only, exits `0`: Learn is a conversational protocol, so it carries no deterministic CLI verb. Points at `/knotica:ingest` and `knotica prompt ingest`. |
| `answer` | No | (common only) | Guidance only, exits `0`: Answer is a conversational protocol, so it carries no deterministic CLI verb. Points at `/knotica:query` and `knotica prompt query`. |
| `improve eval` | Yes (clone's `metrics.jsonl` only; with `--repeats` and `--confirm-usd`, one record on the live vault; with `--canary --bootstrap` and `--confirm-usd`, two local files in the topic's canary folder and no commit; with `--canary` and `--confirm-usd`, one record per look on the live vault, committed before anything of the look is shown, and no `metrics.jsonl` line, manifest or cache anywhere) | `--topic NAME` required<br>`--vault NAME` the configured default vault<br>`--ref COMMIT` source vault's HEAD (with `--canary`: the commit of the topic's newest main reading on the current instrument, else the head, and it must be on the default branch's first-parent line; with `--canary --repeats`: the commit the stored main baseline records, else as with `--canary`)<br>`--bootstrap` off (stages golden candidates and bills their generation in one call with no preview, does not freeze; with `--canary` it generates the canary's candidates instead: a free preview without `--confirm-usd`, billed up to the amount confirmed with it)<br>`--canary` off (acts on the topic's canary, not its golden set: alone it is one look, with `--repeats K` a measurement of its noise, with `--bootstrap` its generation)<br>`--seed HEX` drawn at random when generation runs, as 32 hexadecimal digits (with `--canary --bootstrap`; a seed passed by hand chooses which records are examined; a preview says whether one was passed, never its value)<br>`--size N` `42` (with `--canary --bootstrap`; at least 1)<br>`--exclude-document KEY [KEY ...]` none (with `--canary --bootstrap`; one or more document keys)<br>`--json` off<br>`--max-total-tokens N` packaged ceiling (`5,000,000`; with `--canary` it bounds each look)<br>`--max-usd USD` packaged ceiling (`$10.00`; with `--canary` it bounds each look)<br>`--judge-snapshot MODEL` pinned default<br>`--worker-snapshot MODEL` pinned default<br>`--n-judge-samples N` harness default, must be odd<br>`--num-threads N` `4` (from 1 to `8`; with `--canary` it is used by a look)<br>`--repeats K` none = one evaluation (with `--canary`, K looks at the canary; at least `2`)<br>`--confirm-usd USD` none = preview only (the most a `--repeats` run, a `--canary --bootstrap` generation or a `--canary --repeats` measurement may spend, and with `--canary` alone the amount that must cover a look's estimate) | Headless per-topic eval harness. Clones the source vault at a pinned SHA — **never touches the live vault** (the one exception is a confirmed `--repeats` run, which commits one measurement record; see [Measuring the noise](#measuring-the-noise-improve-eval---repeats)). Credential: `CLAUDE_CODE_OAUTH_TOKEN` preferred, falls back to `ANTHROPIC_API_KEY` (warns on fallback). `--canary` is read before every other flag, so a run that carries it never reaches the golden bootstrap or the repeat measurement: `--canary --bootstrap` is the canary's generation, a unit of class `instrument` of its own: it plans from the sources as they stood at `--ref` (default: the vault's head, on the default branch's first-parent line) and, without `--confirm-usd`, prints a free preview and exits `0`, making no request and writing nothing; with `--confirm-usd` at or above the estimate it asks the model about the records in order, never spends past the amount, writes two local files and commits nothing (exit `0` at its target, `1` when it stopped short). `--canary` alone is one **look** at the frozen canary and `--canary --repeats K` a **measurement** of its noise, each a unit of class `instrument` of its own and each previewed free: a look scores the canary's questions against the wiki as it stood at one commit and commits one reading, a measurement looks up to K times at one commit and commits one record, and both commit before anything of a score is shown. Their flags, what they print and every exit status with the sentence shown are in [The canary](#the-canary-a-second-frozen-exam), with the generation's five ways of stopping. A misused combination of the canary's flags exits `2` naming the flag, before any configuration is read. A `--vault` that names a vault the configuration does not hold, or one whose folder is no vault, exits `3` naming it, before any request to a model and before anything is written. `--max-usd`, `--max-total-tokens` and `--num-threads` are honoured by a look and a measurement (each bounds one look) and refused with `--canary --bootstrap`, whose one ceiling is `--confirm-usd`; `--judge-snapshot`, `--worker-snapshot` and `--n-judge-samples` are refused with every canary act. |
| `improve loop` | Yes | `--topic NAME` required<br>`--vault PATH` config's resolved vault<br>`--once` off<br>`--set-baseline SCALAR`<br>`--baseline-policy {latest,best}`<br>`--rebaseline {best,latest}`<br>`--mark-observed` off<br>`--adopt-band ID [ID ...]` off<br>`--autonomy {on,off}` off (the switch; see [unattended writes](#unattended-writes-the-switch-the-writer-floor-and-the-repair))<br>`--canary` off (with `--adopt-band` only: the ids are canary measurements and the act sets the canary's band, not the main band; alone it is exit `2`)<br>`--baseline-from {keep,mean}` `keep`<br>`--better-multiple M` `2`<br>`--worse-multiple M` `2`<br>`--alarm-multiple M` `3`<br>`--interval SECONDS` `5.0`<br>`--eval-threads N` `4`<br>`--observe-quiet SECONDS` `20.0`<br>`--push REMOTE` none<br>`--no-arena` off<br>`--no-observe` off<br>`--branch-prefix` `DEFAULT_BRANCH_PREFIX`<br>`--arena-variants JSON` none = generated variants | The self-improvement watcher (observe → gate → heal). No mode flag ⇒ watch forever (the default; there is no `--watch` flag); the seven mode flags above (`--once`, `--set-baseline`, `--baseline-policy`, `--rebaseline`, `--mark-observed`, `--adopt-band`, `--autonomy`) are mutually exclusive with each other. `--adopt-band` puts measurements into use as the topic's band and exits without an evaluation; the five flags after it (`--canary`, `--baseline-from` and the three multiples) belong to it and are refused without it (see [Putting the measurements into use](#putting-the-measurements-into-use-improve-loop---adopt-band)). `--autonomy on` or `off` is a person's act (class `instrument`: refused at the edge to an agent, a gate or a policy, exit `6`): it makes one `autonomy` commit, none when the topic already reads as asked, prints the topic's autonomy in words (for `on`: that the loop daemon works on the topic from its next cycle and that its passes may bill) and exits `0`; exit `1` with `RECORD_UNREADABLE` when the stored record cannot be read, `TOPIC_NOT_FOUND` for a topic the vault does not hold, or `WRITER_FLOOR` when the vault needs a newer build. The watcher works only on a topic that reads `on`: it ends at once with exit `1` and one line naming `knotica improve loop --topic T --vault V --autonomy on` when the topic reads `off` (before any heartbeat, clone or commit), and again at the top of any tick that finds it switched off; and it ends with exit `75`, one line saying a person starts it again, when the same changed fingerprint of its code is read at the top of two ticks in a row. `--once` and the other one-call modes are never held to the switch. A refusal by the vault at the entry of a one-call mode or the switch is one line, `knotica loop: <CODE>: <what was wrong> <fix>`, on standard error, exit `6` for `ACCESS_DENIED` and `1` otherwise. **Never writes to stdout** — no `--json` exists here. |
| `improve compile` | Yes | `--topic NAME` required for the top-level run (checked manually)<br>`--json` off<br>`--no-mipro` off — skip MIPROv2, write a bootstrap artifact instead | Clone → gate on ≥30 query-train examples + a held-out golden set → MIPROv2 optimize → write `<topic>/.knotica/compiled/` → return a branch for human review. No auto-merge. |
| `improve promote` | Yes on `--apply` | `--topic NAME` required<br>`--branch NAME` required<br>`--json` off<br>`--dry-run` / `--apply` mutually exclusive, required | Human gate: merges `compile/<topic>/<sha>` into the default branch with `--no-ff`, vault-lock guarded. Refuses arbitrary branch names and dirty trees. |
| `improve bootstrap-train` | Yes | `--topic NAME` required<br>`--vault NAME` the configured default vault<br>`--target N` `30`<br>`--json` off | LLM-synthesizes seeded QA pairs from the topic's own pages, appends to `qa.jsonl`. A candidate whose question equals one of the topic's canary up to case and punctuation is skipped, and the result's `skipped_canary` counts them (`0` when none); the key is present only for a topic that has a canary, and a topic with none gets the result without it. |
| `improve freeze` | Yes | `--topic NAME` required<br>`--vault NAME` the configured default vault<br>`--canary` off (freezes the topic's canary, not its golden set)<br>`--confirm-digest SHA256` none = preview only (with `--canary`; the digest the preview printed, with or without a `sha256:` prefix)<br>`--drop ID [ID ...]` none (with `--canary`; full candidate ids to leave out, repeated unchanged when confirming)<br>`--json` off | Promotes reviewed candidates into `golden.jsonl` + `MANIFEST.json`, one commit. Refuses questions overlapping the trainset, and a question equal to one of the topic's canary up to case and punctuation (it names the count, never the question). With `--canary` it is the canary's freeze, a unit of class `instrument` of its own, and never runs the golden freeze: it reads the two local files a canary generation left. Without `--confirm-digest` it prints a free preview (exit `0`, nothing written): the summary a person signs, the digest of the set that would be stored, and the exact command that freezes it, `--drop` ids included. With `--confirm-digest` it freezes the set that digest names in one `canary-freeze` commit (the two frozen files and the log) and then removes the local files; run again after a stop between the commit and the removal, it commits nothing and only removes what is left (exit `0`). It exits `1` for a digest that is not the staged set's, no staging file or one that does not parse, fewer accepted candidates than the size, a question another set holds, a set the vault writer's secret scrub would still change after it is stored, a failure, or a checked-out branch that is not the default, and `2` for `--confirm-digest` or `--drop` without `--canary` (naming the flag, before any work), a digest that is not 64 hexadecimal digits, or a `--drop` that names no candidate. Every exit status with the sentence shown is in [The canary](#the-canary-a-second-frozen-exam). A `--vault` that names no usable vault exits `3` naming it, before any work. Nothing it prints holds a question, an answer or a quote. |
| `improve diagnose` | No | `--topic NAME` required<br>`--vault NAME` the configured default vault<br>`--generation N` none = a window of generations<br>`--limit N` `100`, from 1 to 100; not with `--generation`<br>`--json` off | Read-only, no model, nothing billed: why each golden question of a recorded evaluation lost marks, as `improve action=diagnostics_read` answers for the same arguments. A table of the newest generations (one line each, means to three decimals, `skipped` with its reason), one line per question with `--generation`, or with `--json` that answer as one JSON object and nothing else on stdout. Plain text whatever the terminal, in standard output's own encoding; a character that cannot be encoded as UTF-8 shown as its escape written out. Exit `0` answered, a skipped generation included; `1` a topic the vault does not hold (or a name that cannot be a topic's, such as `.` or `..`) or a generation `eval-runs` holds no entry for; `2` `--limit` outside 1 to 100, `--generation` below 1, or the two together; `3` no vault configured or `--vault` naming none. |
| `improve goals` | No | `--topic NAME` required<br>`--vault NAME` the configured default vault<br>`--failing` off<br>`--passing` off<br>`--json` off (a table) | Read-only, no model, nothing billed: a topic's goals, as `improve action=goals goals_action=read` answers for the same topic and vault, read whole in one call (`limit` `50`). The table is the topic's pass rate (`1 of 6 passing`, `no goals`, `no approved goals` or `goals unreadable`), its charter's summary, what it covers and what it leaves out, then one row per current goal in priority order: its rank among all current goals, its id, its state in words (`failing, never checked`, `failing: last check 16 Dec <reason words>`, `passing, closed 16 Dec`, `failing: reopened 17 Dec, closed 16 Dec`), its question and its sources (the first it must cite and how many more would also do). `--failing` or `--passing` keeps only the goals in that state, their ranks unchanged; the two together are a misuse. No line passes the width of the terminal (`$COLUMNS`, at least `80`) and none wraps: the question is cut first, then the state words. With `--json` the answer of the read is the whole of standard output. Exit `0` answered, a topic with no goals included; `1` a topic the vault does not hold, or a goals record that cannot be read (`--json` still prints the answer, whose `goals` says `unreadable`); `2` no `--topic`, or `--failing` with `--passing`; `3` no vault configured or `--vault` naming none; `6` the declared principal is not granted the class `read`. |
| `improve goals check` | Yes | `--topic NAME` required<br>`--vault NAME` the configured default vault<br>`--goal ID` none; repeatable<br>`--failing` off<br>`--confirm-usd USD` none = preview only<br>`--json` off | Asks the wiki each goal's question through the path `query` answers by and records the verdict, one `goal-verdict` commit a goal; **billed**. Exactly one of `--goal` and `--failing` names the goals (every failing current goal); they are checked in priority order whatever order `--goal` is given in. Without `--confirm-usd` it only previews: standard output names the vault (and how it was chosen), the topic, the goals, the model (`[models].query`) and runner (`compiled` or `baseline` program), the queries (one a goal, plus one sibling for each goal never closed), the estimate (the price table times a fixed `25,000` input and `1,000` output tokens a query) and the command that runs it with `--vault` and an amount of the estimate and a quarter; no model is built or called and nothing is written. With `--confirm-usd` at or above the estimate it makes each check in turn, then prints one line a goal (`g-001  fail  <reason words>  recorded <commit>`; `pass` lines say what was cited, whether the goal closed, and at a first close whether its sibling was offered or, its request having failed, not answered) and a summary of what was checked, what was spent of the amount and the topic's new pass rate. The lines print when the run returns, not as each commit lands. A check starts only while what is left of the amount covers its estimate (two queries for a goal never closed, one otherwise), and a check that started is finished, its sibling included; so the bill can pass the amount by what the last check cost above its estimate, and no more. A failing verdict is data, not a failure. With `--json` one document holds `schema_version` (`1`), `preview`, `topic`, `vault` (`name`, `path`, `chosen_by`), `goals_to_check`, `model`, `runner`, `queries`, `estimated_usd`, `confirm_usd`, `checks` (one entry a goal reached), `spent_usd`, `stopped` and `goals`. Exit `0` a preview, or every requested check ran and was recorded whatever its verdict, or no goal is failing; `1` a topic the vault does not hold, a goal that is not a current goal of the topic, a record that cannot be read, a vault whose default branch is not checked out, an amount below the estimate (nothing is asked), or a run that stopped short (the amount left not covering the next check, a request that failed, a verdict that could not be recorded; what was checked stays recorded and the unchecked goals are named); `2` neither or both of `--goal` and `--failing`, `--passing`, a `--confirm-usd` that is not a positive amount, or a query model the price table does not price (no amount could cap it, so it refuses with or without an amount); `3` no vault configured, `--vault` naming none, or no credential; `6` the declared principal is not granted the class `operate`. |
| `improve hot` | No | `--topic NAME` required<br>`--vault NAME` the configured default vault<br>`--json` off (the text) | Read-only, no model, nothing billed: a topic's hot layer, as `improve action=hot hot_action=read` answers for the same topic and vault. The text goes to standard output whole and nothing else is written there; its size against the cap (`2,048` bytes), and who wrote it and when, go to standard error (suppressed by `--quiet`). A control character other than the line break and the tab is printed as its escape written out (`\x1b`), so a layer cannot move the cursor. A topic with no layer prints nothing and says so on standard error. With `--json` standard output is one JSON document, the answer of the read with the lane's `next_stage` block, and nothing else; the size line stays on standard error. Exit `0` answered, a topic with no layer included; `1` a topic the vault does not hold (no document), or a layer that is not text (the message names the removal; `--json` still prints the answer, whose `state` says `unreadable`); `2` no `--topic`; `3` no vault configured or `--vault` naming none; `6` the declared principal is not granted the class `read`. |
| `improve hot write` | Yes on `--apply` | `--topic NAME` required<br>`--vault NAME` the configured default vault<br>`--from PATH` required: the UTF-8 text file that becomes the layer, or `-` for standard input, read as a file is (its bytes, line endings kept); an empty file removes the layer<br>`--apply` off (a preview that writes nothing)<br>`--json` off (one line of text) | Replaces the topic's hot layer through the same writer as `improve action=hot hot_action=write`: the text secret-scrubbed, measured against the `2,048`-byte cap, stamped with the time and the declared principal, committed once on the default branch (`hot-write`). Without `--apply` it says what a write would do and writes nothing; a text over the cap previews as "would refuse" and `--apply` refuses it. The preview and the apply print one line on standard output (the commit's short id after an apply); a redaction warning goes to standard error. With `--json` standard output is instead one JSON document, the answer of `improve action=hot hot_action=write` in the mode the flags give, with the lane's `next_stage` block, and nothing else. Exit `0` previewed or written, a text the layer already holds included (nothing committed); `1` a topic the vault does not hold, a text over the cap, a vault not on its default branch, or a layer that is not text (a refusal prints its message on standard error and no document, `--json` or not); `2` no `--topic`, or a `--from` file or standard input that cannot be read as UTF-8 text; `3` no vault configured or `--vault` naming none; `6` the declared principal is not granted the class `write`, in either mode. |
| `improve progress` | No | `--topic NAME` required<br>`--vault NAME` the configured default vault<br>`--limit N` `5`, from 1 to 20<br>`--json` off (the entry blocks) | Read-only, no model, nothing billed: a topic's progress journal, newest entry first, as `improve action=progress progress_action=read` answers for the same topic and vault. One block an entry on standard output (when, `kind:id` of the principal, the title; the work item; the body indented), with each control character but the line break and the tab printed as its escape. Standard error says how many entries are not shown, and how many stretches of text are no entry; a topic with no journal prints nothing and says so there. With `--json` standard output is one JSON document, the answer of the read (the newest `--limit` entries) with the lane's `next_stage` block, and nothing else; the notes on standard error stay. Exit `0` answered, a topic with no journal included; `1` a topic the vault does not hold (no document), or a journal that is not text (`--json` still prints the answer, whose `state` says `unreadable`); `2` no `--topic` or a `--limit` outside 1 to 20; `3` no vault configured or `--vault` naming none; `6` the declared principal is not granted the class `read`. |
| `improve session` | No | `--topic NAME` required<br>`--vault NAME` the configured default vault<br>`--json` off (the text) | Read-only, no model, nothing billed: a topic's bearings and the one recommended work item, as `improve action=session session_action=begin` answers for the same topic, vault and declared principal (the recommendation is judged for a person or for an agent). The text is 80 columns of states spelled as words: the recommendation first, then the work in flight, the health, the goals, the gaps, the hot layer and the journal; a list line is cut at the column edge, never wrapped, and text a person or an agent wrote is printed with its control characters written out as escapes. With `--json` standard output is one JSON document, the tool's answer with no `next_stage` block (`begin` advances no stage), and nothing else. Exit `0` answered, a topic with nothing to recommend and failing checks included; `1` a topic the vault does not hold (no document); `2` no `--topic`, or a malformed principal declaration; `3` no vault configured or `--vault` naming none; `6` the declared principal is not granted the class `read`. |
| `improve session claim` | Yes on `--apply` (a branch and a copy of the vault of its own, no commit) | `--topic NAME` required<br>`--vault NAME` the configured default vault<br>`--work-item NAME` required: a goal's or gap's id, or a name of up to `64` letters, digits and `.` `_` `/` `-`<br>`--apply` off (a preview that writes nothing)<br>`--json` off (the text) | Takes a work item as the branch `work/claim/<topic>/<item>`, made at the default branch's tip (or at the newest commit of the item's refused work awaiting rework), with a copy of the vault of its own to write on; as `improve action=session session_action=claim` does for the same arguments. Without `--apply` it says what it would claim and writes nothing. The text names the branch (the `candidate` that `write_page` and `store_source` take), the copy, the commit it starts from and what the claim's next steps are; a published branch of the same item that still awaits the gate is a note on standard error. With `--json` standard output is one JSON document, the tool's answer with the lane's `next_stage` block, and nothing else. Exit `0` previewed or claimed; `1` a topic the vault does not hold, an item already held (the refusal names the held claim), a name no work item can carry, or a vault with a merge in progress; `2` no `--topic` or `--work-item`; `3` no vault configured or `--vault` naming none; `6` the declared principal is not granted the class `write`, in either mode. |
| `improve session end` | Yes on `--apply` (one journal commit on the default branch; the claim's branch is moved or removed) | `--topic NAME` required<br>`--vault NAME` the configured default vault<br>`--entry-title TEXT` required: one line naming what the session did<br>`--entry-body TEXT` required: the entry's body<br>`--work-item NAME` none: the item the session worked on; its open claim is ended too<br>`--claim-outcome {publish,keep_open}` none: required when `--work-item` has an open claim; `publish` hands its commits to the gate (a claim with none is removed), `keep_open` leaves it for a later session<br>`--apply` off (a preview that writes nothing)<br>`--json` off (the text) | Ends the session as `improve action=session session_action=end` does for the same arguments: refuses an unclean exit, appends one progress entry in one commit stamped with the command line's own clock, and publishes the claim to the gate or keeps it open. Without `--apply` it prints the entry it would append and lists the conditions that would refuse the end, writing nothing. With `--json` standard output is one JSON document, the tool's answer with the lane's `next_stage` block, and nothing else. A note (published work awaiting the gate, a file no merge may bring in) goes to standard error and never to the document's stream. Exit `0` previewed or ended (an unclean exit is listed by the preview, not refused); `1` a topic the vault does not hold, an unclean exit on `--apply`, a work item with an open claim and no `--claim-outcome`, or an outcome the claim does not allow; `2` no `--topic`, `--entry-title` or `--entry-body`, an outcome that is neither `publish` nor `keep_open`, or a malformed principal declaration; `3` no vault configured or `--vault` naming none; `6` the declared principal is not granted the class `write`, in either mode. |
| `improve floors` | No | `--topic NAME` required<br>`--vault NAME` the configured default vault<br>`--outcome VALUE` none = all<br>`--verdict ID` none<br>`--seed TEXT` none = no audit list<br>`--limit N` `20`<br>`--json` off (the text) | Read-only, no model, nothing billed: the floors' recorded verdicts of one topic, as [the floors' verdicts](#the-floors-verdicts-improve-floors). Without `--topic` it prints its usage to standard error and exits `2`. |
| `improve floors replay` | No | `--topic NAME` none = every topic of the tip's tree<br>`--vault NAME` the configured default vault<br>`--seed TEXT` none = no audit list<br>`--within MINUTES` `0` = each commit alone<br>`--json` off (the text) | Read-only, no model, nothing billed: judges each commit of the default branch's line, or each run of commits close in time, by the four floors, as [the floors](#the-floors-improve-floors-replay) describe. Writes nothing, takes no lock. |
| `improve floors switch` | Yes on `--apply` | `--topic NAME` required<br>`--state {on,off}` required<br>`--vault NAME` the configured default vault<br>`--apply` off = preview only<br>`--audited N` none = not stated<br>`--wrong N` none = not stated<br>`--json` off (the text) | A person's act, no model, nothing billed: turns whether a failed floor refuses the topic's candidates, as [the floors' switch](#the-floors-switch-improve-floors-switch) describes. Without `--apply` it writes nothing and shows the state now, the topic's recorded verdicts and each condition for turning the switch on. |
| `fill discover` | Yes (clean no-op without a search provider) | `--topic NAME` required<br>`--vault PATH` config's resolved vault<br>`--max-gaps N` none = all | Drains open `genuine_gap` records through the configured search provider + OpenAlex, stages ranked candidates in `suggestions.jsonl`. When no `KNOTICA_YOUCOM_API_KEY` resolves — process environment first, then `./.env`, then `~/.config/knotica/.env` — prints a no-op notice and exits `0`. |
| `tend doctor` | No | `--quick` off<br>`--json` off<br>`--fix` off (read-only guidance) | Deterministic mechanical checks — never invokes an LLM. Exit `1` on any FAIL row. |
| `tend doctor repair` | Yes | `--dry-run` / `--apply` mutually exclusive, required<br>`--paths PATH...` required with `--apply` unless `--all-tracked`<br>`--all-tracked` off<br>`--delete-untracked` off<br>`--json` off | Path-scoped restore to HEAD, vault-lock guarded. Never `git restore .`. |
| `tend doctor unattended` | Yes on `--apply` | `--vault NAME` the configured default vault<br>`--json` off<br>`--apply PLAN_ID` none = print the plan | Prints the plan that repairs unattended writes, and reads and writes nothing without `--apply`. With `--apply`, a person makes the plan with that id (class `instrument`). A refusal is one line on standard error. See [the repair](#unattended-writes-the-switch-the-writer-floor-and-the-repair). |
| `tend okf check` | No | `--strict` off<br>`--export-ready` off | OKF compatibility check; all output via stderr (payload-on-stderr, like `guillotine`). |
| `tend okf export` | Yes | `--output PATH` / `-o` required<br>`--pure` off<br>`--link-style {bundle-relative,relative}` `bundle-relative`<br>`--lossy-embeds` off<br>`--force` off<br>`--export-ready` off | Writes a portable OKF bundle to `--output`. |
| `tend okf repair` | Yes | `--dry-run` / `--apply` mutually exclusive, required<br>`--force` off | One git commit on `--apply`; relocates old reports, skips dirty/uncommitted files. |
| `tend migrate` | Yes | `--check` off (exit-code only, never writes)<br>`--dry-run` off<br>`--yes` off<br>`--json` off<br>`--topic NAME` none = whole vault | Three-way template-diff migration through one `VaultTransaction`; preserves files the vault has evolved past the template (warns, never overwrites). |
| `tend guillotine <claim>` | Dry-run by default | `claim` positional, required<br>`--topic NAME` required<br>`--dry-run` / `--no-dry-run` default `True`<br>`--apply` off, implies not-dry-run<br>`--verdict NAME` none = recommended (`keep`\|`qualify`\|`demote`\|`dispute`\|`retract`\|`quarantine_source`\|`delete_unsupported_synthesis`)<br>`--json` off<br>`--include-sources` / `--no-include-sources` default `True`<br>`--include-reports` off<br>`--max-results N` `50`<br>`--out PATH` reserved, not yet implemented | Claim-level memory audit + reversible retraction. `--apply` commits the verdict as applied and files a re-grounding gap — **no wiki page content is edited**. |
| `service install` | Yes (idempotent) | `--vault NAME` configured default<br>`--dry-run` off | Installs the OS-managed loop daemon (launchd macOS, systemd Linux — "code-complete but untested"). Rolls back the partial unit on failure. **Never runs automatically** — a live install is something you run yourself. |
| `service uninstall` | Yes | `--dry-run` off | Clean no-op if nothing installed. |
| `service status` | No | `--vault NAME` configured default<br>`--json` off | Read-only: install state + per-topic runner liveness via the heartbeat convention. |
| `vault` | Yes (`charter approve --apply`; `catalog --apply`; `catalog create --apply`, which also registers the catalog) | `charter --vault NAME` required<br>`charter approve --vault NAME` required, `--kind`, `--summary`, `--covers` (repeatable), `--leaves-out` (repeatable), `--owner-words` none, `--apply` off<br>`catalog` `--apply` off, `--yes` off<br>`catalog create --name NAME --path PATH` required, `--apply` off<br>`coverage QUESTION` positional, required<br>`--json` off on each | The `vault` tool's twin. Bare, it prints its five commands and writes nothing. `charter` reads a vault's charter (`vault action=charter_read`); `charter approve` drafts and, with `--apply`, commits it (a person's act); `catalog` builds the catalog, or offers to create it at a terminal; `catalog create` creates and registers it (a person's act); `coverage` asks the catalog which vaults and topics cover a question (a read: no model, nothing billed). Each prints with `--json` what its tool action answers. |

### Measuring the noise: `improve eval --repeats`

`improve eval --topic NAME --repeats K` measures how much the scalar moves between runs that should agree: it evaluates the topic **K times, each cold** (an empty cache of its own, so no answer, grade or token count is carried from another repeat or from disk), at one commit, and commits **one record** of what the repeats scored. It bills, so it takes two steps.

| Flag | Default | Meaning |
|---|---|---|
| `--repeats K` | none — one ordinary evaluation | The number of cold repeats. At least `2`: one repeat has no spread. |
| `--confirm-usd USD` | none — preview only | The most the run may spend. A positive amount. No repeat is started whose estimated cost would take the spend past it. Needs `--repeats`. |

The per-run ceilings `--max-usd` (packaged `$10.00`) and `--max-total-tokens` (packaged `5,000,000`) apply to **each repeat**, not to the run.

**The preview** (no `--confirm-usd`) calls no model and writes nothing. It states the topic, the commit measured (`corpus_ref`, `git:<sha>`), the number of questions, the repeats asked, the judge and the worker, the per-repeat ceilings (`max_usd`, `max_total_tokens`), the estimated cost (`estimated_usd`) and its basis (`estimate_basis`), and the amount to confirm — the estimate rounded up, so that typing it as printed is not refused. The basis is `last-evaluation` when the topic's last evaluation used the same two models (its recorded tokens repriced at the table below, times K), otherwise `ceiling` (the per-repeat USD ceiling times K, the dearest a run can be). With `--json` the preview is one object whose `schema_version` is `1`.

**The run** (`--confirm-usd` at or above the estimate) keeps each repeat's scores in memory, discards the clone each repeat made, and stops at the confirmed amount, at a per-run ceiling a repeat breached, or at a failed request. A repeat that breached a ceiling or failed is dropped and carries no cost figure, so the spend reported counts the kept repeats only. Two or more kept repeats become **one record** at `<topic>/.knotica/noise/<measurement_id>.json`, committed once with the operation `noise-record`; fewer than two record nothing. A record is written once and never rewritten. The run writes **neither** `metrics.jsonl`, nor an eval-run manifest, nor the loop's state, so no baseline, band or policy moves and no later pass reads a repeat as an evaluation. It is a `cli: improve eval --repeats` unit of class `operate`, and it has no MCP counterpart: no published tool takes a number of repeats or a confirmed amount.

| Exit | When |
|---|---|
| `0` | A preview, or a run that kept every repeat it was asked for and recorded the measurement. |
| `1` | The run stopped before its last repeat (the confirmed amount, a per-run ceiling or a failed request; what it kept is still recorded when two or more), a `--confirm-usd` below the estimate, or an operational failure. |
| `2` | Misuse: `--repeats` below `2`, `--repeats` with `--bootstrap`, `--confirm-usd` without `--repeats` or not a positive amount; or a pinned model the price table does not list. Nothing was billed and nothing was written. |

`3` and `5` keep their single-evaluation meaning (not configured; no golden set). A preview and a refusal make no request to a model.

**The price table** is packaged in `src/knotica/evals/harness/accounting.py`, in USD per million tokens, and a test fails when a pinned default model has no entry. A repeat run reads it strictly (an unpriced model is exit `2`); an ordinary evaluation reads it leniently (an override the table does not list contributes `$0`, and the token ceiling is the only live guard).

| Snapshot | Input $/Mtok | Output $/Mtok |
|---|---|---|
| `claude-sonnet-5` (judge) | 2.00 | 10.00 |
| `claude-haiku-4-5-20251001` (worker) | 1.00 | 5.00 |

### Putting the measurements into use: `improve loop --adopt-band`

A person puts one or more [noise measurements](#measuring-the-noise-improve-eval---repeats) into use as a topic's **band**: the run-to-run spread every comparison of that topic's scalar then reads its margins from. `knotica improve loop --topic NAME --adopt-band ID [ID ...]` does it from the command line and `improve action=loop loop_action=adopt_band measurements=ID,ID` over MCP; neither runs an evaluation or bills.

| Flag | Default | Meaning |
|---|---|---|
| `--adopt-band ID [ID ...]` | off | The measurement ids (the `measurement_id` of each record under `<topic>/.knotica/noise/`) to put into use. The single id `none` takes the band, with its multiples, out of use and leaves the baseline and its policy as stored; it takes none of the four flags below. |
| `--baseline-from {keep,mean}` | `keep` | `keep` leaves the stored baseline as it is (refused when there is none, or when it was set under another instrument than the measurements); `mean` sets the baseline to the mean of the pooled repeats. |
| `--better-multiple M` | `2` | The margin to be better, in standard errors of the comparison. |
| `--worse-multiple M` | `2` | The margin to be worse at a one-time gate, in standard errors. |
| `--alarm-multiple M` | `3` | The margin of the comparisons made on every pass, in standard errors. |

Each multiple is a number from `0` to `10`. A multiple not given keeps the topic's current one, else takes the default above. Over MCP the parameters are `measurements`, `baseline_from`, `better_multiple`, `worse_multiple` and `alarm_multiple`, with the same defaults.

The records are treated as one measurement: their repeats are pooled and the spread is recomputed from the kept scores, never read from the records' own summaries. At least `5` repeats in all are needed, and a spread of zero is refused. Every check runs before anything is written, and a refusal writes nothing and says why. The act is one commit with the operation `band-adopt` (`take the band out of use` for `none`), and it is refused to a principal that is not a person.

**Taking a second session.** Measurements are put into use together only when they were taken at one commit, with one instrument and under one golden set. A measurement's own record moves the vault's head, so a second session run at the head is at a different commit than the first. A later session therefore names the first's commit: `improve eval --repeats K --ref <commit>`, where `<commit>` is the `corpus_ref` the first run printed, without its `git:` prefix. Two sessions each taken at the head are refused as differing in corpus, and the refusal names that command.

**A reading that is not a number.** A reading or a baseline that is not a finite number (a NaN or an infinity of either sign) is always decided worse, whatever the other side, the band and the multiples: it never passes a gate, raises a baseline or clears a variant.

### The scalar with its band

Wherever knotica reports a scalar or the gate, it reports the topic's band beside it. **What "±" means:** in "x ± y", y is the topic's band in use, the standard deviation of one evaluation's scalar from run to run on the topic's golden set and an unchanged vault, measured by repeats and put into use by a person; it is neither a confidence interval nor a measure of how the scalar would differ on other questions.

**The `band` object.** Its `state` is `in_use`, `stale` or `none`. With `none` (no band was ever put into use, or the last act took it out) the object is `{"state": "none"}` and nothing else, so a topic that was never measured never shows a spread of zero. Otherwise it also holds:

| Field | Meaning |
|---|---|
| `spread` | The band: the standard deviation of one run's scalar, above zero. |
| `repeats` | The repeats pooled to compute it, at least `5`. |
| `questions` | The questions each repeat scored. |
| `measurements` | The ids of the pooled measurements, sorted. |
| `harness_version` | The instrument the repeats were measured under. |
| `golden_manifest_sha` | The golden set they were measured against. |
| `adopted_at` | When a person put them into use (UTC). |
| `multiples` | `{better, worse, alarm}`, each from `0` to `10`; defaults `2`, `2`, `3`. |
| `reason` | Only when `state` is `stale`: `golden set` when the golden set in force is no longer the band's (named first, whether or not the baseline was set again), else `instrument` when the stored baseline's instrument differs. |

A `stale` band is shown but **not applied**: every comparison is then decided as with no band. The band is stale at once when the topic's golden set changes or the baseline is re-frozen under another instrument; it never silently carries over to new questions or another judge.

**Where it appears.**

| Surface | Field | Value |
|---|---|---|
| `wiki_status` summary of one topic (and `knotica status --json`) | `gate.band`, `loop.band`, each `topics[].band` | The `band` object. |
| `wiki_status` summary of several topics | `gate.band`, `loop.band` | `null`; each row of `topics` carries its own `band`. |
| `metrics_read` | `band` at the top level, beside the window | The `band` object. |
| `improve eval --json` | `band` | The `band` object. |
| `vault action=overview` and `knotica overview --json` | each read topic's `band` | The `band` object, as `metrics_read` answers it for that topic. |
| `improve eval` (table) | the `scalar` line | `x ± y` with both to four decimals when a band is in use; `x (no band in use)` when none was put into use; `x (no band in use: the adopted band is stale)` when it is stale. |

The table of `knotica status` and the tool `home` report no scalar and are unchanged (the table names no canary). `knotica status --json` carries each topic's `canary` object (see [The reports](#the-reports)), `{"state": "none"}` for a topic with no canary.

**`verdict`.** `gate.verdict` is the answer the decision gave when it decided the gate's `state`: `better`, `worse` or `within_noise` of the baseline, `better` at the band's `better` multiple and `worse` at its `alarm` multiple. `gate.state` is `pass` on `better` or `within_noise` and `fail` on `worse`. It is `null` when the gate's `state` is `unknown` (no baseline, no evaluation, or an evaluation under another instrument), which compared nothing. With no band in use it is the sign of the difference.

**`baseline_runs`.** `gate.baseline_runs` and `loop.baseline_runs` are the number of runs the stored baseline averages: `1` for a baseline set or re-frozen by hand, set from a pass's reading, or stored before the band existed, and the number of pooled repeats for a baseline put into use with `--baseline-from mean`. It is `null` while no baseline is stored, and `null` in a summary of several topics.

**`recorded_measurements`.** `loop.recorded_measurements` lists the topic's [recorded measurements](#measuring-the-noise-improve-eval---repeats), newest first and at most `10`, so a caller with tools alone can find an id to put into use. Each entry holds `measurement_id`, `recorded_at`, `corpus_ref`, `harness_version`, `golden_manifest_sha`, `questions`, `repeats_asked`, `repeats`, `stopped_reason`, `spread`, `mean_scalar` and `cost_usd`; the per-question detail stays in the record. The list is empty when the topic has no measurement, and in a summary of several topics. A record that cannot be read is skipped with a warning.

### The canary: a second frozen exam

A topic's **canary** is a second set of questions, kept apart from its golden set. A model writes it from the topic's stored sources as they stood at a commit you name, a model reviewer screens each candidate as it is written, and you sign it from a summary and freeze it. Nothing that improves the wiki, its prompts or the other sets reads it, and the other sets refuse its questions. This section covers the acts on it, in the order you do them: **generate** (`improve eval --canary --bootstrap`), **freeze** (`improve freeze --canary`), **evaluate** it (`improve eval --canary`, one *look*) and **measure** its noise (`improve eval --canary --repeats K`). Each previews first, and a preview calls no model, bills nothing and writes nothing. Every look and every measurement is committed as an immutable record before anything of it is shown, and a look's numbers are numbers only: nothing per question. Then you **put its band into use** (`improve loop --adopt-band ... --canary`) and **read the alarm**, which says when the canary fell while the main set's answers held or rose; an alarm that reads *unarmed* is not an all-clear. The last parts of this section state what the canary does not protect against.

**Who may do it.** Every act on this page, and each one's preview, are of class `instrument`: a principal that is not a person (`agent`, `gate`, `policy`) is refused at the edge with exit `6`, before a vault is resolved or anything is billed. The sentence is `knotica: <unit> is of class instrument, which a principal of kind <kind> is not granted. Every act on the canary (generating, freezing, evaluating or measuring it) is a person's to do; ask the person to make this call.` The vault's writer refuses the freeze's commit to such a principal as well. A principal is self-declared, so this is not a security boundary (see [Capability classes](#capability-classes)).

**What each act costs, and what it never does.**

| Act | Costs | Never |
|---|---|---|
| Preview of any act | nothing | calls a model, writes a file or makes a commit |
| Confirmed generation | at most the amount you confirm | spends past it, commits, prints a question, an answer or a quote |
| Confirmed freeze | nothing (no model is called) | commits anything but the two frozen files and the log entry, or freezes a set whose digest you did not sign |
| Confirmed look | at least its estimate must be covered by the amount; no request starts once the look's recorded spend has reached the amount confirmed or `--max-usd` (`$10.00`), so the bill can pass either by what the requests then in flight cost (and the vendor client's own retries of them); the token ceiling (`5,000,000`) is checked once the look ends | writes a metrics line, a manifest, a cache or `eval.toml`, shows a score before its record is committed, prints anything per question, or touches the main scalar, baseline, band or policy |
| Confirmed measurement | up to K looks; no repeat starts that its estimate would take past the amount, and no request starts once a repeat's spend has reached the amount left or `--max-usd` (the same overshoot as a look) | the same as a look; and it never prints a score, a spread or an answer |

#### 1. Preview the generation

`knotica improve eval --canary --bootstrap --topic NAME` prints, with exit `0`: the vault it acts on (name, path and how it was chosen: `named by --vault`, or the configuration's default when `--vault` is not given), the commit drawn from, the size and the target, whether a seed was passed (never its value), the documents left out, how many records in how many documents are eligible, the two models, the output ceilings per call, the estimated cost and the amount to confirm. The estimate is a ceiling and errs high: the costliest `2 × target` eligible records (all of them when fewer), three calls each (the generator, the criteria review and the overlap review), each priced at its maximum output and an input as long as its prompt in bytes. It does not depend on the seed, so a preview and the run that follows it show the same figure; the amount to confirm is the estimate rounded up to six decimals, so typing it as printed is accepted. The generator and the reviewer are both the judge model of `[models].judge` (default `claude-sonnet-5`); a model the price table lacks is exit `2`.

| Flag | Default | Meaning |
|---|---|---|
| `--topic NAME` | required | The topic. |
| `--size N` | `42` | The questions the canary will hold, at least `1`. Generation stops once `N` plus a quarter of it, rounded up, are accepted (`53` for `42`), so that screening and your drops leave a set. |
| `--seed HEX` | drawn: 128 bits from the operating system's random source, as 32 hexadecimal digits, when generation runs | Orders the records asked about. Hexadecimal digits of any length, kept as typed (case counts). **A seed you pass chooses which records are examined**, so one that can be guessed or chosen in advance lets whoever picks it choose the canary's records. A preview never prints it. |
| `--ref COMMIT` | the vault's head | The commit whose stored sources are drawn from. It must be on the default branch's first-parent line, and the default branch must be checked out. |
| `--exclude-document KEY [KEY ...]` | none | Leaves every record of each named document out of the draw. A key that names no document of the topic at that commit is exit `2`. |
| `--confirm-usd USD` | none = preview only | The most generation may spend, a positive amount. Below the estimate it is refused before any call. |
| `--json` | off | One JSON object on stdout with `schema_version` `1`, instead of the table. |

`--n-judge-samples`, `--judge-snapshot` and `--worker-snapshot` with `--canary`, `--canary` with both `--repeats` and `--bootstrap`, `--seed`, `--size` or `--exclude-document` without `--canary --bootstrap`, and a `--size` below `1` are exit `2` naming the flag, before any configuration is read.

**Which records are asked about.** The records under `sources/<topic>/` as they stood at the commit, minus: a spine (a record whose key has no section segment while other keys begin with it and one), a record of fewer than `50` words once its frontmatter, headings and lines holding only links are set aside, every record of an excluded document, and every record a question of the canary in force was written from, so that a replacement asks about no record of the canary it replaces (when the canary in force cannot be read nothing is left out, and one line on stderr says so, in the preview and in the run). A record's document is its key up to its first section segment (`-sNN-`), or the whole key. Records are ranked inside each document, and documents against each other, by SHA-256 of the seed, a newline and the key, and asked about in rounds (the first-ranked record of each document, then the second, and so on), so every document is asked about before any is asked about twice. The order depends only on the seed, the commit and which records pass: it is the same on every machine.

#### 2. Confirm and run

Repeat the command with `--confirm-usd` at or above the amount the preview printed. Generation goes through the order one record at a time, three calls at most for each. The generator is shown the one record and writes a question, a reference answer and a supporting quote. Five deterministic checks run, and a question equal in normalised text (see [Other sets and the canary](#other-sets-and-the-canary)) to one a set holds, or to an earlier candidate's, is dropped as `equal-text` before any review. The criteria reviewer is shown the candidate and its record, and, when it passes, the overlap reviewer is shown the question and answer beside the golden and trainset questions, never the record and never the canary in force. A reply outside the two fixed formats drops the candidate as `unparseable`, and so does a reply cut short at its output ceiling: `1024` tokens for the generator, `2048` for the criteria review and `256` for the overlap review. The judge model thinks before it answers and its thinking counts against the ceiling, which is why the criteria review's is the widest. A reviewer's verdict stands, and you can only drop afterwards.

**It never spends past the amount.** Before each candidate it prices every token the calls so far reported plus that candidate's three calls at their ceilings, and a candidate that would take the total past the amount is not started. A credential is needed only by a confirmed run: `CLAUDE_CODE_OAUTH_TOKEN`, else `ANTHROPIC_API_KEY` (a `WARNING:` line on stderr says when the metered key was the one used); neither is read from the configuration or the vault.

**It says why it stopped, and keeps what it paid for.** Each run ends in one of five ways, printed as `stopped by` and, unless it was the target, as `Stopped: <reason>` on stderr:

| Stopped by | Meaning | Exit |
|---|---|---|
| `target` | The target number of candidates was accepted. | `0` |
| `confirmed-amount` | The next candidate could have passed the amount. | `1` |
| `records-exhausted` | Every eligible record was asked about. | `1` |
| `failed` | A call raised. No detail is shown, because it could hold a record's text. | `1` |
| `interrupted` | You interrupted it (the house has no status of its own for an interrupt). | `1` |

A run that stopped short with at least `size` accepted says `the freeze can still take N`; exit `1` there means "not what was asked", not "unusable". The two local files are kept whenever **at least one candidate was written**, whatever stopped the run. Every reply paid for is counted, including one that left no candidate (outside the format, or repeating an earlier candidate word for word): it is in `candidates`, `dropped` and `by_reason`, and in no document's coverage. With no candidate written, a failure is the refusal `failed`, an interrupt the refusal `interrupted`, and nothing is written. A set that the vault writer's secret scrub would still change after it is stored is the refusal `unstorable-set`: nothing is written, though the calls were made and billed.

**The two local files** are written into `<topic>/.knotica/canary/`: `canary.staging.jsonl` (a header, then one line per candidate in the selection order, each with its question, answer, quote and verdict) and `canary.review.md` (the sheet). They are never committed: git ignores them (the vault template's `.gitignore` says so, and a vault made before this part gets the two rules appended to the file `info/exclude` in its own git directory, with no commit, before the first request; if neither is possible it is the refusal `ignore-rule`). A generation replaces the two files of an earlier one, frozen or not.

#### 3. Read the summary and the sheet

The run prints the summary you will sign. It holds: who ran it (`principal`), the commit, the seed and whether it was drawn, the size, `candidates`, `accepted` and `dropped` with every one of the nine reasons (`by_reason`, a `0` where none applies), the `coverage` of each document (`eligible`, `candidates`, `accepted`, `in_set` and `stored_by`: for each principal and day that stored the document's records, how many), the documents left out and how many records of the canary in force were, the five flags with the candidate ids each flagged, the models, `stopped_by`, `spent_usd`, `scrubbed` (how many questions, answers and quotes the scrub changes) and the `digest`. `stored_by` is what the commit that added each record declared about its principal, `unknown` where the commit has no trailer block. **It never holds** a question, an answer, a quote, a record's text or a per-question result, and nothing a canary act prints, returns or logs does. The table shortens an id to `canary-` and its first four and last two hex digits and shows at most three per flag; the full ids are in `--json` and in the sheet, and `--drop` accepts only a full id. The seed and the coverage are printed by the generation's run and the freeze's preview, and by nothing else. With `--json` the run is that summary as one object (its keys are the names above, with `preview` `false`) plus `sheet_path` and `vault`; the generation preview's object holds `schema_version`, `preview`, `topic`, `corpus_ref`, `size`, `target`, `seed_drawn`, `excluded_documents`, `eligible_records`, `eligible_documents`, `models`, `max_output_tokens`, `candidates_priced`, `estimated_usd`, `estimate_basis` and `vault` (`name`, `path` and `chosen_by`, `flag` or `default`). A run that accepted fewer than `size` prints no `digest` row (the object still holds it) and, in place of the command to preview the freeze, `too few accepted to freeze (<accepted> of the size <size>): generate again, or with a smaller --size.` (`generate again with a larger --confirm-usd, or with a smaller --size` when the amount stopped it) and the sheet's path.

**The drop reasons** are the reviewer's six (`not-grounded`, `not-standalone`, `answer-in-question`, `living-count`, `trivial`, `overlap`), then `unparseable`, `equal-text` and `person` (your `--drop`). **The five flags** come from checks that flag and never drop; the summary lists them for the candidates still accepted: `quote-not-found` (the supporting quote is not in the record, whitespace aside), `refers-to-document` (the question names a document, a source, a passage, a text, a page, a section or an article), `answer-in-question` (an answer of three or more words appears in the question), `copied-wording` (eight consecutive words of the question are in the record) and `near-duplicate` (its words are at least three fifths the same as another candidate's, or a golden or trainset question's).

Of the accepted candidates, **the first `size` in the selection order are the set**; the rest are spares that take the place of a member you drop, in that order.

**The sheet** is `canary.review.md`, plain Markdown, written once by generation, whose path the run prints. It is the one place the candidates' text is laid out for you, in five sections in the order of what you should ask: what you would sign (its digest is the one for no drops); **where the questions come from** (read this before any candidate: a document you distrust is left out with `--exclude-document` and a new generation, because dropping its candidates one by one keeps the rest of it; a principal that is not a person is in bold); which candidates to open first (every flagged one, and every set member drawn from a document stored by a non-person); the candidates by document, with each one's full id, record path and the reviewer's verdict (a candidate the reviewer dropped keeps its text there, so you can audit the drop); and what was dropped before review (an `equal-text` drop shows no text). The source record is never inlined: its path is. The sheet holds the exam's questions and answers: keep it out of every agent session.

#### 4. Preview the freeze

`knotica improve freeze --canary --topic NAME` reads the staging file and prints, with exit `0`, the vault it acts on (a `vault` row that says whether `--vault` named it or it is the configuration's default), the same summary with your drops applied, the `would-be set` row, the whole digest and **the exact command that freezes it**. Nothing is billed or written. **A set the freeze would refuse has no digest and no command.** The preview prints `Preview only: nothing was written.` and then, for every reason the freeze would refuse it (fewer accepted than the size; a question equal to a golden, trainset, earlier-canary or another staged question), `The freeze would refuse this set: <what>` and `To fix: <action>`; a disjointness reason names the candidate ids to `--drop`. The exit is still `0`: it is a preview.

| Flag | Default | Meaning |
|---|---|---|
| `--topic NAME` | required | The topic. |
| `--canary` | off | Act on the topic's canary. Without it the command is the golden freeze, and `--confirm-digest` and `--drop` are exit `2`. |
| `--drop ID [ID ...]` | none | Full candidate ids you reject after the spot check; repeat the same ids when confirming. An id that is no candidate of the staged set is exit `2`; a repeated id counts once. |
| `--confirm-digest SHA256` | none = preview only | The `digest` the preview printed, with or without a `sha256:` prefix, 64 hexadecimal digits. |
| `--json` | off | One object: the summary with `preview` `true`, `confirm` (the command line that freezes it; `null` when the freeze would refuse the set), `would_refuse` (the reasons, named as in the exit table below; empty when it would not) and `vault` (`name` and `path`). |

The digest is the SHA-256 of the exact text the freeze will store, each question, answer and quote after the vault writer's secret scrub, so it **changes with every `--drop`**: a dropped member's place goes to the next accepted candidate, a dropped spare changes only the counts. Every id, digest and the seal are taken from the text as stored; a stored question's `id` is `canary-` and the first 16 hexadecimal digits of the SHA-256 of its question, a NUL and its answer. The command printed is `knotica improve freeze --canary --topic NAME --confirm-digest <digest> [--drop ID ...]`.

#### 5. Freeze

Paste that command. The freeze checks, in this order, and writes nothing until the last step: every `--drop` has the shape of a candidate id (else exit `2`); the checked-out branch is the default; the staging file, if there is one, parses; a rerun (below); a staging file exists; every `--drop` names a candidate; the set can be stored as signed; the digest is the staged set's; at least `size` candidates remain accepted; and no question equals another of the set, a golden or trainset question, or a question of the canary it replaces. Then it makes **one commit**, operation `canary-freeze`, writing `canary.jsonl` and `MANIFEST.json` (`sha256` of the set, `version` (the day), `source` `canary-generation`, `split` `canary`, `size`, the sorted `question_digests`, and `generated`, the summary you signed with each flag as a count) and the vault's log entry; the subject names the topic, the size and the digest, never a question. It makes no probe, writes no `metrics.jsonl` line and moves no loop state. Only after that commit does it remove the two local files. A freeze over a canary in force replaces it in the same commit and prints the old digest on the `replaced` row; the earlier canary stays in the vault's history.

**A stop between the commit and the removal** (a crash, a closed terminal) leaves a canary in force and the local files on disk. Run the same command again: when the canary in force has the digest you confirmed, it commits nothing, removes what is left and exits `0` (`frozen already: the canary in force is sha256 ...; nothing committed`). With `--json` the run is one object: `schema_version`, `preview` `false`, `topic`, `committed` (`false` on the rerun), `n_frozen`, `commit_sha` (`null` on the rerun), `manifest` (`sha256`, `version`, `source`, `split`, `size`), `replaced_sha256` and `removed`.

#### 6. Evaluate the canary: one look

`knotica improve eval --canary --topic NAME` is **one look**: it answers and grades every question of the frozen canary afresh, against the wiki as it stood at one commit, and commits one reading. It previews first, and it bills only with `--confirm-usd`. It uses the main evaluation's answerer, retrieval and judge, on the two models the configuration names (`[models]`; packaged: the judge `claude-sonnet-5`, the worker `claude-haiku-4-5-20251001`) and the packaged judge samples (`3`); nothing is reused from an earlier answer, grade or cache.

| Flag | Default | Meaning |
|---|---|---|
| `--topic NAME` | required | The topic. |
| `--ref COMMIT` | the commit of the topic's newest main reading on the current instrument, else the vault's head | The commit the wiki is read at. It must be on the default branch's first-parent line, and the default branch must be checked out. The preview says which of the three chose the commit: `--ref`, `the newest main reading's`, or `the vault's head: no main reading yet`. |
| `--confirm-usd USD` | none = preview only | A positive amount at or above the preview's estimate. Below it is exit `1`. It is also a stop inside the look: no request starts once the look's recorded spend has reached it. |
| `--max-usd USD` | `$10.00` | The most one look may spend. No request starts once the recorded spend has reached it (or the amount confirmed, whichever is less); it is checked again once the look ends. |
| `--max-total-tokens N` | `5,000,000` | The same ceiling in tokens. Checked **only once the look ends**, so it cannot stop a look midway. |
| `--num-threads N` | `4` | Threads the evaluation uses, from `1` to `8`. It never changes a score. |
| `--json` | off | One JSON object on stdout with `schema_version` `1`, instead of the table. |

`--judge-snapshot`, `--worker-snapshot` and `--n-judge-samples` are exit `2` with any canary act: a look runs on the instrument every other look ran on, so its numbers are comparable. `--ref` that names no single commit is exit `2` for every canary act.

**What the amounts bound, and by how much the spend can pass them.** `--confirm-usd` and `--max-usd` stop a look from inside: every model call passes a guard that refuses to start one once the spend the look has recorded has reached the smaller of the two, and the look then ends recorded `ceiling`. A call is recorded only when it returns, so the spend can pass the amount by what the calls already in flight cost, and by the vendor client's own retries of such a call (the guard counts a retried call as one). `--max-total-tokens` is not a stop inside the look: it is compared with the tokens the look used once the look has ended, so a look can pass it by all it spent. A measurement applies the same rule to each repeat, with the amount left (the amount confirmed less what the earlier repeats cost) in place of the amount confirmed.

**The preview** (no `--confirm-usd`) calls no model and writes nothing. It prints the vault it acts on (name and path, and whether `--vault` named it or it is the configuration's default), the canary's size and digest, the commit and why it was chosen, **`paired with`** (the main generation this look would be read beside, or `none`, in which case the look cannot fire or clear the alarm), the canary band (`± 0.0231 in use`, or `(no canary band in use)`, or the stale words), the looks taken so far at this canary set, the two models, the per-run ceilings, the estimated cost with its basis, and the amount to confirm, rounded up to six decimals so that typing it as printed is accepted. The amount is the estimate and a quarter when the basis is what a past run cost (`last-canary` or `last-evaluation-scaled`): the run stops at what you confirm, and an amount that only just covers what it expects to spend can end it short. With the basis `ceiling` the amount is the estimate. The basis is `last-canary` when a scored look of this canary set ran on the same two models (its recorded tokens priced at today's rates; a measurement stands for the mean of the repeats it kept, and one that kept none for nothing), else `last-evaluation-scaled` (the topic's newest main evaluation that wrote a manifest, on the same two models, repriced and scaled by the ratio of question counts), else `ceiling` (`--max-usd`, the dearest a look can be). With `--json` the preview holds `schema_version`, `preview`, `topic`, `corpus_ref`, `paired`, `questions`, `looks`, `band`, `judge_snapshot`, `worker_snapshot`, `max_usd`, `max_total_tokens`, `estimated_usd`, `estimate_basis`, `confirm_usd` (the amount to confirm) and `vault` (`name`, `path` and `chosen_by`, `flag` or `default`).

**Pairing.** A look is paired with the newest evaluation of the topic's `metrics.jsonl` (a baseline probe is not one) at the same commit on the same instrument, and records that evaluation's `generation` as `paired_generation`; with none it is unpaired and records `null`. The pairing is decided again when the look is scored, from the vault as it stands then, so a main evaluation recorded since the preview is the one the look is read beside. The main side is read over the topic's whole history of main evaluations, not the newest hundred lines the loop ranks on, so a one-run baseline that stays in force while the loop appends lines still finds the line it was taken from.

**What it commits and never does.** After the answers are graded, outside the vault's lock, the one writer takes the lock (waiting for it up to `60` seconds: a look is billed before it is committed, so it waits longer than the lock's ordinary `5`), numbers the look from the looks the head commit holds at this canary set (a record deleted from the working tree is still a look taken; the preview and the reports count what the working tree holds), and commits one reading at `<topic>/.knotica/canary/readings/<reading_id>.json` in one commit whose operation is `canary-record` and whose subject names the record's id and nothing else. **Only then is anything of the look shown**: if the commit fails, the refusal is `the canary reading could not be committed: <cause>. The look is not counted and nothing of its score is shown.` (causes: `the vault is locked by another process`, `only a person may record a look`, `git refused the commit`, `the vault's default branch is no longer checked out (it was switched while the look was scored), and a record kept on another branch would count nowhere` or `the vault refused the record`), exit `1`; the fix says `the requests of this look were made and are billed, and are not recorded, so a new look bills again`. **A record lands on the default branch or nowhere:** the writer reads the checked-out branch again inside the lock, as its last check, and a look scored while the vault stood on another branch is refused, billed and not recorded. A look writes no `metrics.jsonl` line, no per-generation manifest, no `eval.toml` and no response cache, in the vault, in its clone or in the temporary folder, writes nothing under `eval-runs` or `noise`, touches no `loop-state.json`, and moves no generation, baseline, policy, band or verdict of the main scalar. No loop pass, gate, arena race or promotion starts one.

**Every look counts, whatever its outcome.** A look that made at least one request is recorded with its `outcome`: `scored`, `ceiling` (the recorded spend reached the amount confirmed or `--max-usd`, which stops the look from inside, or the token ceiling was passed, which is found once the look ends), `failed` (a request failed or a question could not be graded) or `interrupted`. Only a `scored` look holds a score; the others hold the tokens and cost and nothing else. A reply the API billed and would not hand over (cut at its maximum or refused) is counted in the recorded tokens and cost. Looks are counted per canary set, the first being `1`; **a new freeze restarts the count**, and the readings of the older set stay in their folder and count for nothing. **Looks are ordered by their number**, which the writer assigns inside the lock, never by id or time (two looks recorded in one second would otherwise be ordered by a random suffix): the alarm on read and every report read them in that order.

**An interrupted look** (`Ctrl-C`, or `SIGTERM` or `SIGHUP`, which a look handles as the same interrupt; a signal the process was told to ignore stays ignored) starts no request after the signal. It then waits for the calls already in flight, for `15` seconds at most (a second interrupt ends the wait at once), so what they billed is in the record, and it is recorded `interrupted`. If calls were still in flight when the wait ended, standard error says `<n> request(s) were still in flight when the wait for them ended; their cost, if any, is not in the record.` The clone is removed, the result is written straight to the process's own descriptors and the process ends there, because the scoring library leaves worker threads running that the command cannot stop. **A look killed outright** (`SIGKILL`, a power cut) is billed for the requests it made and records nothing: it is not counted.

**What a confirmed look prints**, after the commit, on stdout (the example's numbers are invented):

```
knotica eval --canary    topic: memory-core

  canary scalar      0.7381 ± 0.0231
  this look          quiet -- the canary is within its noise of its baseline; the main set's answers held
  alarm now          quiet: the canary's look at main generation 12 did not fall beyond its noise.
  detectable loss    0.0912, about 3.8 questions (at the band's upper bound)
  look               4 at this canary set    outcome scored
  commit             git:9dc7c25a    paired with main generation 12
  cost               $0.4310
  reading            memory-core/.knotica/canary/readings/<reading_id>.json
```

- **`canary scalar`** is the mean answer quality of the questions (below), then `± <spread>` when the canary's band is in use, `(no canary band in use)` when none was put into use, or `(no canary band in use: the adopted band is stale)`. The `±` is the band, never a confidence interval.
- **`this look`** is the decision recorded **with this look** and never rewritten: `unarmed (<reason>)` with a sentence, `quiet`, or `fired`. **`alarm now`** is where the topic's alarm stands after the commit, read from the records as they then stand. They can differ: a `quiet` look at the same or a lower main generation than a firing does not clear the firing. For a fired alarm it reads `fired, resting on reading <id> at main generation <g>: a look at the same or a lower generation does not clear it`, and a `what to do` row follows with the fix: `Whether this means the main scalar is fitting its own questions is a person's decision. A person reads both lines in improve → observe; the alarm ends only with a person's canary look paired with a higher main generation, a new canary freeze, or the canary's band put into use again.`
- **`detectable loss`** is the conservative figure: the fall of the canary scalar the alarm would catch four times in five, computed at the band's **upper bound** (not its spread), in scalar and in questions (times the canary's size). It is printed only when the canary's band and baseline are in use; the central figure is recorded in the reading and never printed.
- A look that did not score prints `outcome: <why>` and its `look` number (counted), no score of any kind, an `alarm now` row only when the alarm is fired, and `Stopped: <outcome>` on stderr. A `ceiling` names the limit it reached (`--max-usd`, `--confirm-usd` or `--max-total-tokens`, with its value and what the look cost) and says `look again with a higher <limit>; this look stays counted.`
- **Nothing per question is printed**: no question, answer, quote, id or per-question score. `--json` carries `schema_version`, `preview`, `topic`, `reading_id`, `record_path`, `corpus_ref`, `paired_generation`, `look`, `outcome`, `scalar`, `detectable_loss_upper`, `detectable_loss_upper_questions`, `cost_usd`, `alarm` (the decision recorded at this look; `null` unless scored) and `canary` (the topic's canary object).

**The canary scalar** is the mean, over the questions, of each question's `quality` as the main evaluation computes it: `0.7 × qa_accuracy + 0.3 × citation_validity`, with the judge's grade (median of the samples) as `qa_accuracy` and the deterministic check of the cited records as `citation_validity`. It has **no lint term and no token-cost factor**, so a lint count or a longer answer cannot move it, and one question going from full marks to none moves a canary of 42 questions by 1 ÷ 42 (`0.0238`). **It is on its own scale**: questions written from stored sources, in the sources' terms, are not the golden set's, so the canary and the main scalar are expected to differ in level. A gap between the two levels is **not evidence** of anything; only movement against each set's own baseline is compared.

**A refusal makes no request and writes nothing**, and the previews pass every refusal but the amount. In the order they are met: no frozen canary (exit `7`); a canary that cannot be loaded (exit `1`, naming `manifest`, `seal` or `equal-text` and, for the last, the set and a count); a checked-out branch that is not the default (exit `1`); a commit off the default branch's line (exit `1`); a model the price table lacks (exit `2`); an amount below the estimate (exit `1`). A confirmed run needs `CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_API_KEY`, as generation does, else exit `3`. The set a confirmed run scores must be the one the preview priced: if a freeze replaced it in between, the run is refused before any request (exit `1`): `the canary in force is no longer the set the preview priced: a freeze replaced it after the preview. Nothing was called and nothing was recorded.`

#### 7. Measure the canary's noise

`knotica improve eval --canary --repeats K --topic NAME` looks at the canary **K times, each cold** (its own cache, clone and accounting), at one commit, and commits **one record** of what the repeats scored. It is what a band is made from. It previews first and bills only with `--confirm-usd`. Take it **twice, on different days, at the same commit** (the second at `--ref` the first's commit, so the two can be put into use together): a band needs at least `5` kept repeats in all, and two sessions keep it from resting on one afternoon.

| Flag | Default | Meaning |
|---|---|---|
| `--repeats K` | needed for this act | The looks asked, at least `2`. |
| `--ref COMMIT` | the commit the topic's stored main baseline records, else as for a look | On the default branch's first-parent line. The preview says which chose it: `the main baseline's commit`, `--ref`, `the newest main reading's: the main baseline records no commit`, or `the vault's head`. The first is the commit the alarm needs the canary measured at. |
| `--confirm-usd USD` | none = preview only | A positive amount. No repeat starts when what the run has spent plus one repeat's estimate would pass it. |
| `--max-usd`, `--max-total-tokens`, `--num-threads` | `$10.00`, `5,000,000`, `4` | As for a look; the ceilings bound **each repeat**, and a repeat starts no request once its own spend has reached `--max-usd` or the amount left of `--confirm-usd`. |
| `--json` | off | One JSON object with `schema_version` `1`. |

The estimate is one look's estimate (the same three bases) times K. The preview prints it with the amount to confirm and `repeats asked`. The amount leaves the same quarter of room above an estimate that is what a past run cost: a measurement starts no repeat that would take the spend past the amount, so one confirmed at exactly what the last session cost ends a repeat short about half the time.

**It refuses a commit that lacks records**, in the preview as in a confirmed run, before any request: `the canary cannot be measured at git:<sha8>: <n> of its <size> source records are not in the vault at that commit. No request was made.` The count is of the records the questions were written from (one listing of the commit's tree), never which ones; the fix is to measure at a commit that holds them (`--ref`). The test is that each record's file is there, not that its text is unchanged. A look is **not** refused at such a commit: a record missing at a later commit is the loss the canary exists to show.

**The stop rules.** The run ends at the confirmed amount (`confirmed-amount`: the next repeat could pass it), at a per-run ceiling a repeat passed (`ceiling`), at a failed request (`failed`) or at an interrupt (`interrupted`); the last three end the run because the next repeat would meet the same instrument. The repeats before the stop are kept. Every repeat that made a request is a **look** and is listed in the record, whatever its outcome; only `scored` repeats are kept, counted in `repeats` and pooled. A confirmed amount bounds the start of a repeat and, inside it, the start of each request (the amount left, as for a look, with the same overshoot by the calls in flight): a repeat that runs dearer than its estimate is still counted, and nothing caps the sum of many confirmed runs. An interrupt ends the run as it ends a look (no request after the signal, a wait of up to `15` seconds for the calls in flight, the same line on standard error), and the repeats before it are kept.

**What it commits.** One record at `<topic>/.knotica/canary/measurements/<measurement_id>.json`, in one commit with the operation `canary-noise-record`, whenever at least one request was made, whatever number of repeats was kept (the ordinary `--repeats` records nothing below two). It holds each kept repeat's scalar and each question's three scores with **the SHA-256 of each answer, never an answer**: the rates that need the answers (`answer_change_rate`, `regrade_flip_rate`) are decided by equal digests. With fewer than two kept repeats there is no spread and no mean, and the record and the run say so. It is committed before anything is shown, writes nothing else, never touches the canary's band or baseline or the main scalar, and a repeat is read as a reading by nothing: **a repeat never fires the alarm and never clears it**. The writer is the look's: it waits up to `60` seconds for the lock, numbers the runs from what the head commit holds, and refuses a vault whose default branch is not checked out (the repeats were billed and are not recorded).

**The spread** of the canary is the standard deviation of one look's scalar from look to look on an unchanged wiki. The record carries the same numbers as the ordinary measurement, at **weight 1** where the main scalar's is `0.85`, because the canary's scalar is the mean quality alone: `pooled_spread = √(Σ over questions of the sample variance of its quality across the kept repeats) ÷ n`, `spread_of_runs` the sample standard deviation of the kept scalars, and `spread` the pooled one unless the independence check (as for the main measurement) failed, then the spread of runs.

**What a confirmed measurement prints**, after the commit: the commit, `repeats` (`<kept> kept of <asked> asked` and which looks, `looks 4 to 8 at this canary set`), `runs` (`look 4 scored · look 5 scored …`, outcomes only, no score), `spent`, the `measurement id` and the `record path`, and, when it kept every repeat, the next steps: a second session at the same commit (`--ref <commit>`), then the adoption. No spread, mean or repeat scalar is printed, as with the ordinary measurement. A run that stopped short prints `Stopped: <reason>` on stderr. `--json`: `schema_version`, `preview`, `topic`, `corpus_ref`, `repeats_asked`, `repeats`, `stopped_reason`, `cost_usd`, `measurement_id`, `record_path`, `runs` (`[{look, outcome}]`) and `looks`.

#### 8. Put the band into use

`knotica improve loop --topic NAME --adopt-band ID [ID ...] --canary` pools the named canary measurements into the canary's **band** and, with `--baseline-from mean`, its **baseline**. It runs no evaluation, bills nothing and writes **one** commit (operation `band-adopt`) that changes only the canary's `<topic>/.knotica/canary/state.json`; it never reads or touches the main band, baseline, policy or loop state. It is a person's act (exit `6` for any other principal; the vault's writer refuses it too). Like the main adoption it **writes to standard error only and has no `--json`**. It acts on `--vault PATH` (default: the configuration's vault) and its first line names the vault.

| Flag | Default | Meaning |
|---|---|---|
| `--canary` | off | The ids are canary measurements and the act sets the canary's band. **Only with `--adopt-band`**: `--canary` alone is exit `2` (`knotica loop: --canary goes only with --adopt-band`). |
| `--adopt-band ID [ID ...]` | off | Canary measurement ids (their `measurement_id`, under `canary/measurements/`; a main measurement's id names none). The single id `none` takes the band out of use and keeps the baseline; it takes no other id, no `mean` and no multiple (exit `2`), and with no band to take out it is exit `1`. |
| `--baseline-from {keep,mean}` | `keep` | `mean` sets the canary's baseline to the mean of the pooled repeats' scalars (`baseline_runs` the number of repeats, at the commit they were taken at). **`keep` is refused until the canary has a baseline on its set and instrument**, so the first adoption, and the first after a new freeze, need `mean`. |
| `--better-multiple M`, `--worse-multiple M`, `--alarm-multiple M` | `2`, `2`, `3` | Each a number from `0` to `10`. A multiple not given keeps the stored canary band's, else takes the default, which is the main band's (`core/band.py::Multiples`). **Only `--alarm-multiple` is read by the alarm** (the canary fires on a fall beyond it); the other two are stored with the band and read by nothing yet. |

**What is pooled.** The kept repeats of every named measurement, as the repeats of one measurement; the spread is recomputed from them, never read from a record's summary: the **band** (`spread`) is the pooled spread of one look's scalar **at weight 1** (the scalar is mean quality alone), or the spread of runs when the independence check failed, as for the main band. `spread_upper`, its **upper bound**, is the 95th percentile (linear interpolation at position `0.95 × (n − 1)`) of 2,000 draws of a question-cluster bootstrap of the pooled spread, each draw resampling the questions with replacement and carrying every question's scores in every repeat; the generator is `random.Random` seeded with the SHA-256 of the measurement ids, sorted and joined by newlines, read as one hexadecimal integer, so **the same measurements always give the same bound** and adopting them again cannot draw another. When the check failed the bound is the spread of runs × `√((K − 1) ÷ q)`, `q` the 5th percentile of chi-square at `K − 1` degrees of freedom; it is never below `spread`. The bound is the decision's own: the reports never show it; this act's output does.

**Refusals** (exit `1`, nothing written, each printed as `knotica loop: <what was wrong>. To fix: <what to type>. Nothing was written.`, built from counts, field names, commits and the ids you typed): no measurement named; a topic name that is not valid, or a vault with no such topic; a state file that cannot be read; one id named twice; an id that names no canary measurement of the topic, or a record that cannot be read (the fix names the command that measures the canary); measurements that differ in `corpus_ref` (the sentence names the commits as `git:<sha8>`; when the main baseline records a commit, the fix is the command that measures the canary again there, `knotica improve eval --canary --repeats 5 --topic NAME --ref <commit>`, and says that only a canary baseline taken at that commit arms the alarm; when it records none, the fix says to set the main baseline first), `harness_version`, `judge_samples` or `canary_manifest_sha`; measurements on a canary set that is not the one in force; fewer than `5` kept repeats in all; measurements that do not cover the same questions; a pooled spread of zero; a multiple outside `0` to `10`; `keep` with no baseline, or one taken on another set or instrument (the fix is `--baseline-from mean`); `none` with no band in use. Misuse (exit `2`, before any vault is read): `--canary` without `--adopt-band` (`knotica loop: --canary goes only with --adopt-band`); `none` with another id (`'none' takes the band out of use and names no measurement besides it`) or with `mean` or a multiple (`'none' takes the band out of use, so it takes no 'mean' and no multiple`). A principal that is not a person is exit `6`.

**What it prints** (stderr; the numbers are invented):

```
knotica loop: canary band for topic=memory-core put into use  (vault /path/to/vault)
  band       ± 0.0231  over 10 kept repeats of 42 questions (upper bound 0.0274)
  baseline   0.7381, mean of 10 repeats, at git:9dc7c25a
  multiples  better 2 · worse 2 · alarm 3
  loss       0.1104, about 4.6 questions: the fall the alarm catches 4 times in 5 (alarm multiple 3, band upper bound 0.0274, one look against a baseline of 10 runs)
  alarm      unarmed (no-reading): no scored look has been taken under the canary band now in use. A person takes a canary look.
```

The `baseline` row appears only with `mean`; the `loss` row when the canary has a baseline. The **loss figure** is the conservative one: `(alarm multiple + 0.8416) × upper bound × √(1 + 1 ÷ baseline runs)`, the real fall of the canary scalar its alarm catches with probability 0.8 under a Gaussian band, at the band's **upper bound** and never the central spread; 0.8416 is the standard-normal quantile of that power. Its figure in questions is multiplied by the canary's size. The last row, `alarm`, is where the alarm stands after the act, with the reason when unarmed. **When the canary's baseline is not at the commit the main baseline records, the act is not refused**: the alarm row reads `unarmed (main-baseline-commit): ...` and says what to do. Taking the band out of use prints `canary band for topic=<topic> taken out of use; its baseline is kept`, an `ends` row (`the alarm for this band: it reads unarmed, a firing that stood ends with it, and the looks taken under the band no longer decide the alarm (they stay counted among this set's looks)`) and the alarm row. The `alarm` row reads `<state>: <sentence>` (`unarmed (<reason>): <sentence>`), or for a firing the standing line of a look's `alarm now`.

#### 9. Read the alarm

The alarm tells a person to look. **Nothing acts on it**: no loop pass, gate, arena race or promotion reads it, and nothing in this step can dismiss it. It is decided at each look and recorded with it (the `this look` row), and read for the topic on demand from those records, writing nothing.

**What "fired" compares.** At a look the canary's reading is one run; its baseline averages `baseline_runs`. The **standard error of the comparison** is `spread × √(1 + 1 ÷ baseline_runs)`. The look fires when the canary's scalar is below its baseline by more than `alarm multiple × that standard error` (default `3`) **and** the main side is not itself worse. The main side is the paired main reading's **answer quality** (`0.7 × qa_accuracy + 0.3 × citation_validity` as that generation's manifest records the weights, not the scalar, so lint and the token factor cannot fire the alarm or silence it) against the main baseline's answer quality, under the main band's spread divided by `0.85`, with the main band's multiples. Its `word` is `rose` (above the baseline by more than the main band's `better` multiple of standard errors), `held` (within that, up to the alarm multiple below) or `fell` (below by more than the main band's `alarm` multiple). A fall of both is `quiet`; **fired needs the main answers to rise or hold**, so `word` on a fired alarm is `rose` or `held`.

**The states.**

| State | Meaning | What to do |
|---|---|---|
| `none` | The topic has no frozen canary. | Nothing, or generate one. |
| `quiet` | The looks decided under the band in use, at the highest main generation they were paired with, found no fall beyond the canary's noise (or a fall that the main set's answers shared). | Nothing. A quiet alarm says only that **these** looks showed nothing; it is not a clean bill for the wiki. |
| `fired` | A decided look at the highest generation recorded `fired`: **the canary fell beyond its noise while the main set's answers rose or held.** The message gives the count of standard errors, the generation and the word; the `fix` says the rest. | Read both lines in `improve` → `observe`, and decide whether the main scalar is fitting its own questions. That is a person's decision. |
| `unarmed` | **The alarm cannot be decided, and so cannot fire.** Unarmed is not "all is well": while it reads unarmed, a real fall goes unannounced. Its `reason` says what is missing. | Do what the reason's sentence says. |

**A firing stands.** It is not ended by a quiet look at the same generation, an unscored, unarmed or unpaired look, a repeat of a measurement, or any later move of either baseline (a firing stays `fired` while later looks read `unarmed`). It ends only by **a person's** look decided `quiet` or `fired` and paired with a **higher** main generation, a **new freeze** of the canary, or the canary's **band taken out of use or put into use again**. A higher main generation is not a newer wiki: a forced observation mints one at an unchanged commit (class `operate`), and your look paired with it clears a firing on a wiki that has not changed.

**The unarmed reasons**, in the order they are met (a look takes the first that holds; a read first checks that the canary can be loaded, lets a standing firing stand, then walks the reasons that depend on no reading, then the newest look's own reason, then `no-reading`). Each report carries the sentence; the reasons marked yes are decided again on read from what is stored now, whatever the looks recorded:

| Reason | Depends on no look? | Sentence (the remedy is a person's act) |
|---|---|---|
| `canary-unloadable` | yes | `Unarmed: the canary cannot be loaded (<manifest, seal or equal-text>): <words>. A person restores the canary's files from the vault's history, or generates and freezes a replacement.` |
| `no-band` | yes | `Unarmed: no canary band is in use. A person measures the canary's noise and puts its band into use.` |
| `band-stale` | yes | `Unarmed: the canary's band was measured on another canary set, or its baseline on another instrument, so it is not applied. A person measures the canary's noise again and puts its band into use again to arm it.` |
| `no-reading` | no: no scored look under this band | `Unarmed: no scored look has been taken under the canary band now in use. A person takes a canary look.` |
| `reading-mismatch` | no: the newest look | `Unarmed: the newest look ran on another instrument or canary set than the canary's baseline. A person puts the canary's band into use again from measurements taken on the instrument and set now in use, then takes a new look.` |
| `unpaired` | no: the newest look | `Unarmed: the newest look's commit has no main reading on the same instrument to pair it with. A person evaluates the main set at that commit, then takes a new canary look.` |
| `main-no-baseline` | yes | `Unarmed: the topic has no main baseline. A person sets a main baseline.` |
| `main-baseline-mismatch` | yes (on read, only its instrument; its golden set is compared at a look) | `Unarmed: the main baseline was taken on another instrument or golden set than the paired main reading. A person takes the main baseline again on the instrument and golden set now in use.` |
| `main-baseline-commit` | yes | `Unarmed: the canary's baseline (git:<sha8>) and the main baseline (git:<sha8>) were taken at different commits. A person measures the canary at <the main baseline's commit> and puts its band into use again.` (If the main baseline records no commit: `Unarmed: the main baseline records no commit. A person takes it again.` A look recorded while the two baselines were at different commits, read after both were brought to one, says `Unarmed: the newest look was recorded while the canary's baseline and the main baseline were at different commits; both are at git:<sha8> now. A person takes a new canary look.`) |
| `main-no-baseline-quality` | yes | `Unarmed: the main baseline's answer quality cannot be derived from the stored records. A person takes the main baseline again.` |
| `main-no-band` | yes | `Unarmed: the main band is not in use. A person measures the main set's noise and puts its band into use.` |

**The one-commit rule and what it costs.** The alarm is armed only while the canary's baseline and the main baseline were taken **at one commit**, so that both sides read one wiki. Whenever the main baseline moves to another commit (you set it, re-freeze it from history or put main measurements into use with `mean`; or a pass takes its first baseline, re-freezes it after an instrument change or, under the baseline policy `best` only, raises it), the alarm reads `unarmed (main-baseline-commit)` until you measure the canary at the new commit (`improve eval --canary --repeats K`, billed) and put its band into use again. Under `best` a raise at another commit unarms the alarm with no act of yours. A firing is not ended by the move, and no look can clear it until then.

#### The reports

Every surface carries the same objects, built in one place from what is stored, with the sentences above and **nothing per question**:

| Surface | Key | Value |
|---|---|---|
| `wiki_status` summary of a topic row (and `knotica status --json`) | `topics[].canary` | `{"state": "none"}`, or `{state: "frozen" \| "unloadable", size, sha256, scalar, recorded_at, band, baseline, baseline_runs, looks, alarm}`. `scalar` and `recorded_at` are the newest scored look's (`null` with none), `baseline` and `baseline_runs` the canary baseline's (`null` with none), `looks` the looks at this canary set. An `unloadable` canary adds `reason` (`manifest`, `seal` or `equal-text`); with `manifest`, `size`, `sha256` and `looks` are `null`. A summary of **one** topic adds `recorded_measurements`: the canary's measurements, newest first, at most `10`, each with `measurement_id`, `recorded_at`, `corpus_ref`, `harness_version`, `canary_manifest_sha`, `questions`, `repeats_asked`, `repeats`, `stopped_reason`, `spread`, `mean_scalar`, `cost_usd` and `principal`, so a caller with tools alone can find an id to put into use. |
| the canary's `band` | `canary.band` | `{"state": "none"}`, or `{state: "in_use" \| "stale", reason?, spread, repeats, questions, measurements, harness_version, judge_samples, canary_manifest_sha, adopted_at, multiples}`; `reason` only when stale: `canary-set` (the band's set is not the one in force, named first) or `baseline` (no baseline, or one on another set or instrument). A stale band is shown, not applied. The upper bound is never shown. |
| the `alarm` | `canary.alarm` | `{"state": "none"}`; `{state: "unarmed", reason, message}`; `{state: "quiet", rests_on, generation, message}`; or `{state: "fired", rests_on, generation, word, message, fix}`. `rests_on` lists the readings the state rests on, `generation` the highest main generation they were paired with, `word` is `rose` or `held`. |
| `metrics_read` | `canary` (top level) | `{"state": "none"}`, or `{state, reason?, band, looks, alarm, readings}`: `readings` lists the readings on the set in force, oldest first, each `{reading_id, principal, recorded_at, corpus_ref, outcome, scalar, detectable_loss_upper, paired_generation, alarm}` where `alarm` is `{state, reason}` of the decision recorded at that look (`null` unless scored). |
| `improve eval` (table) | the `canary scalar` line | After the `scalar` line, for a topic with a canary: `<scalar 4dp> ± <spread 4dp>`, `(no canary band in use)` or `(no canary band in use: the adopted band is stale)`, then `newest canary look, <UTC day> (not this run)`; `no look yet`; or `unloadable (<reason>)`. It is the newest look's, never this run's. |
| `improve eval --json` | `canary` | The canary object above. |
| the attention view (`wiki_status` with `view="attention"`, `home`, `status --nudge`) | each row's `canary_alarm` | `null` unless the topic's alarm is `fired`; then the fired object, `fix` included. |
| the session nudge | one clause among `Needs attention:` | After the blocked signals and before the pending suggestions: `<n> canary alarm(s) fired -- main answers rose on <r>, held on <h>, a person's review needed` (both counts always printed, counted from `word`). |

The attention view stays cheap: it reads small files and starts no git process. Counted at the store's three read methods (`exists`, `read_text`, `list_dir`; the runner's heartbeat file and the one git read of the touch metric are not in these figures), a vault costs `3` reads and each topic costs `12` with no canary (`16` with a golden set, which adds its file and its manifest) or `29` with a canary whose band is in use and no look or measurement on record (`33` with a golden set), plus `2` for the first look or measurement on record and `1` for each one after it. The template vault's one topic therefore makes `15`. **For a topic with a canary the reads grow by one with every look recorded**, and with every measurement: the alarm is decided on read from the looks' records and nothing caches it, so the home view's latency grows linearly with the looks a canary has. It reads the **active** vault, so switching vaults shows another vault's rows until it is switched back.

**The record's script.** `python scripts/canary_holdout_numbers.py TOPIC_FOLDER_OR_RECORD ...` (with `--seed INT`, default the adoption's own; `--draws N`, default `40000`, worlds per false-alarm method; `--eligible-records N`, the records a question may rest on, for the share of damage a question reaches) prints every number of the canary's record from a vault's canary records: the records read and skipped, the repeats kept per session, the spread and its bounds by both estimators, the independence check, the difference of the sessions' means against its bound, the false-alarm rates by two methods and the size of a loss one question shows. It is read-only and offline, resolves no configuration or vault, writes nothing, calls no model and prints no question, answer, id, digest or per-question result. Exit `0`, or `2` when the records given cannot be analysed as two sessions of one measurement. A seed passed by hand changes the bootstrap and the false-alarm draws, never what the adoption stores. The false-alarm section counts a resampled world in which the adoption would put no band into use (too few repeats, a pooled spread of zero) as a world in which the alarm fires at no look, says how many there were, and names the interpreter the draws were made on: the draws use `gauss`, `gammavariate` and `choices`, which the standard library does not promise equal across versions, so a figure is reproducible on the interpreter named and not necessarily on another.

#### Exit statuses of the acts

Refusals and `Stopped:` go to stderr as `knotica: <what failed and why>`, then `To fix: <action>`, then `Vault: <name> (<path>), named by --vault.` or, without `--vault`, `Vault: <name> (<path>), the configuration's default; --vault names another.` (the adoption's own refusals are `knotica loop: ...` lines, above). A freeze refusal that leaves the vault and its two local files as they were says `Nothing was written.` after its first sentence. Tables and JSON go to stdout. A refusal names only ids, counts, positions, paths, commits, a status and a reason, never a question or an underlying error's message. Misuse messages are the flag's own sentence, without the `knotica:` prefix. No act exits `5`: none needs a golden set. Exit `7` is the evaluation's and the measurement's alone.

| Exit | Act | When | What you are shown | What to do next |
|---|---|---|---|---|
| `0` | generation | A preview, or a run that reached its target. | `Preview only: no model was called and nothing was written.`, or the summary. | Repeat with `--confirm-usd`; or open the sheet and preview the freeze. |
| `0` | freeze | A preview, a freeze, or a rerun that only removed the local files. | `Preview only: nothing was written.`, `frozen N questions commit <sha8> (canary-freeze)`, or `frozen already: ...`. | Paste the command; or nothing. |
| `1` | generation | The run stopped short (`confirmed-amount`, `records-exhausted`, `failed`, `interrupted`) with at least one candidate written. | The summary, and `Stopped: <reason>` on stderr. | The files are kept: spot-check and preview the freeze if enough are accepted; else generate again. |
| `1` | generation, evaluation, measurement | `below-estimate`. | `--confirm-usd 0.5 is below the estimated cost $4.812346; nothing was called.` | Run without `--confirm-usd`, then confirm at least the estimate. |
| `0` | evaluation | A preview, or a look whose outcome is `scored`. | `Preview only: no model was called and nothing was written.`, or the table above. | Repeat with `--confirm-usd`; or read the table. |
| `0` | measurement | A preview, or a run that kept every repeat it was asked. | `Preview only: ...`, or `repeats <kept> kept of <asked> asked` with the next steps. | Take a second session at the same commit; then put both into use. |
| `1` | evaluation | The look's outcome is `ceiling`, `failed` or `interrupted`. | `outcome: <why>; no score is recorded`, and `Stopped: <outcome>` on stderr. | The look is recorded and counted, and its cost is what its requests billed once the calls in flight returned (or the wait for them ended). Run it again if you still want a score; a preview shows first what it would cost. |
| `1` | measurement | The run stopped before its last repeat (`confirmed-amount`, `ceiling`, `failed`, `interrupted`). | The record's lines and `Stopped: <reason>` on stderr. | What was kept is recorded; run again for the rest, naming the same commit with `--ref`. |
| `1` | both | `branch-not-default`. | `the vault has branch <b> checked out, not its default branch <d>; a canary act runs on the default branch only.` | Check out `<d>` in the vault. |
| `1` | generation, evaluation, measurement | `commit-off-line`. | `commit <sha7> is not on the default branch's line (reached only through a merge's second parent, or not at all); a canary act evaluates only commits the default branch has stood at.` | Name a commit on `<d>`'s first-parent line with `--ref`. |
| `1` | generation | `ignore-rule`: git would still list the two local files. | `git would not ignore the canary's staging file and review sheet in this vault: the rule that would ignore them could not be written, or a rule elsewhere un-ignores them; nothing was called.` | Add the two lines it prints to the vault's `.gitignore`, or to `info/exclude` in its git directory; if git still lists them, `git check-ignore -v` shows the rule that wins (a `!` line in a `.gitignore` beats `info/exclude`). |
| `1` | both | `unstorable-set`. | Generation: `the generation's set cannot be stored as signed: the vault writer's secret scrub would change it once more after the text is stored. The requests were made and billed, and nothing was written.` Freeze: `the set cannot be stored as signed: the vault writer's secret scrub would change it once more after the text is stored, or two candidates would be stored as one. Nothing was written.` | Freeze: read the review sheet for a candidate that holds a token or a key, `--drop` it by id and preview again; if none shows, generate again. Generation: run it again with a different `--seed` (a generation has no `--drop`). |
| `1` | evaluation, measurement | `canary-unloadable`: the canary is present and cannot be loaded. | `the canary of topic <topic> cannot be loaded (<manifest, seal or equal-text>): <words>.` | Restore the canary's files from the vault's history, or generate and freeze a replacement. |
| `1` | measurement | `records-missing`. | `the canary cannot be measured at git:<sha8>: <n> of its <size> source records are not in the vault at that commit. No request was made.` | Measure at a commit that holds them (`--ref <commit>`); the alarm stays unarmed until the canary's baseline and the main baseline lie at one commit. |
| `1` | evaluation, measurement | `commit-failed`: the record could not be committed. | `the canary reading could not be committed: <cause>. The look is not counted and nothing of its score is shown.` | `check out the vault's default branch, then run the command again` when the branch was switched; otherwise `run the command again`. Either way `the requests of this look were made and are billed, and are not recorded, so a new look bills again.` |
| `1` | generation, evaluation, measurement | `failed`, or an interrupt before anything was recorded (`interrupted`). | `the canary act failed; no detail is shown, because it could hold a record's text. Whether it made requests before it failed is not known here, so some may have been billed; no record was committed.` or `the canary act was interrupted before it recorded anything. A request already sent may have been billed.` | `failed`: check what was billed before running the command again; if it fails again, report it. `interrupted`: run the command again; a preview shows first what it would cost. |
| `1` | generation | `failed-nothing-billed`: the generation failed before any request was reported as billed. | `the canary act failed before any request was reported as billed; nothing was written. No detail is shown, because it could hold a record's text.` | Run the command again; if it fails again, report it. |
| `1` | freeze | `failed`. | `the canary freeze failed; no detail is shown, because it could hold a record's text. It may have committed before it failed.` | Look for a `canary-freeze` commit in the vault's log; if there is one, run the same freeze command again (a rerun commits nothing and removes the two local files); if there is none, run it again. |
| `1` | evaluation, measurement | `canary-changed`: a freeze replaced the canary after the preview. | `the canary in force is no longer the set the preview priced: a freeze replaced it after the preview. Nothing was called and nothing was recorded.` | Run the command again without `--confirm-usd` to preview against the canary now in force, then confirm that estimate. |
| `1` | freeze | `no-staging-file`. | `no canary staging file for <topic>; generate candidates first. Nothing was written.` (with a canary in force: `no canary staging file for <topic>; the canary in force is sha256 <digest>. Nothing was written.`, and the fix says a freeze removes the staging file, so candidates are generated only to replace that canary) | A person generates candidates (preview first), then previews the freeze. |
| `1` | freeze | `staging-unparseable`. | `line <n> of the canary staging file of <topic> does not parse; it is not shown. Nothing was written.` | Generate again; a generation replaces the file. |
| `1` | freeze | `digest-differs`. | `the confirmed digest <given> is not the staged set's <current>; preview again with the same --drop ids. Nothing was written.` | Preview without `--confirm-digest`, then repeat with the digest and the `--drop` ids it prints. |
| `1` | freeze | `fewer-accepted-than-size`. | `<n> candidates are accepted, fewer than the size <s>. Nothing was written.` | Generate again, with a larger `--confirm-usd` if the generation stopped for its amount, or with a smaller `--size`; `--drop` can only lower the number accepted. |
| `1` | freeze | `disjointness`. | `<n> of the staged questions equal a golden question (or a trainset question, or a question of the canary in force (sha256 <digest>), or repeat one another) (normalised text); the freeze is refused. Nothing was written.` | Preview again with the `--drop` ids it prints (the staged candidates that are equal; a spare takes each one's place), or generate again, so that the screening runs against the sets as they stand now. |
| `2` | evaluation, measurement | Misuse: `--judge-snapshot`, `--worker-snapshot` or `--n-judge-samples` with `--canary`; `--repeats` below `2` or with `--bootstrap`; `--max-usd` or `--confirm-usd` not a positive amount; `--max-total-tokens` below `1`; `--num-threads` outside `1` to `8`; a `--ref` that names no single commit; a model the price table lacks. | The flag's own sentence, or `--ref names no single commit of the vault; nothing was called.`, `model <m> is not in the price table; nothing was called.` | Fix the flag; for a model, set one the price table lists. |
| `2` | generation | Misuse (above), including `--max-usd`, `--max-total-tokens` or `--num-threads` (`it bounds a look, and --confirm-usd is the amount that bounds a generation`); a `--ref` that names no single commit; a document key that names no document; a model the price table lacks. | The flag's own sentence, or `--ref names no single commit of the vault; nothing was called.`, `--exclude-document names no document of <topic> at git:<sha8>: <keys>.`, `model <m> is not in the price table; nothing was called.` | Fix the flag; for a model, set a judge the price table lists. |
| `2` | freeze | Misuse (`--confirm-digest` or `--drop` without `--canary`, a digest that is not 64 hexadecimal digits); a `--drop` that is no candidate id or names no candidate. | `--confirm-digest needs --canary: it belongs to the canary's freeze.`, `<n> of the values given with --drop are not a candidate id (canary- and 16 hexadecimal digits); nothing typed there is shown. Nothing was written.`, or `--drop names no candidate of the staged set: <ids>. Nothing was written.` | Copy each id in full from the review sheet or from `--json`; a shortened id, as the tables print it, is never accepted. |
| `0` | adoption | A band put into use, or taken out of use. | The lines above, on stderr. | Read the `alarm` row. |
| `1` | adoption | A refusal of the adoption's own (no measurement, an id that is no canary measurement, differing commits, instruments, judge samples or sets, a set not in force, fewer than `5` repeats, a zero spread, a multiple out of range, `keep` with no usable baseline, `none` with no band). | `knotica loop: <what was wrong>. To fix: <what to type>. Nothing was written.` | Do what the fix says; `mean` for the first adoption on a set. |
| `2` | adoption | `--canary` without `--adopt-band`; `none` with another id, `mean` or a multiple. | `knotica loop: --canary goes only with --adopt-band`, or the `none` sentence. | Fix the flags. |
| `3` | all | Not configured. | The unconfigured message ([above](#exit-codes)). | Run `knotica init`. |
| `3` | generation, evaluation, measurement | `no-credential`, on a confirmed run. | `no credential for the model: neither CLAUDE_CODE_OAUTH_TOKEN nor ANTHROPIC_API_KEY is set; nothing was called.` | Set one in the environment. |
| `6` | all | The principal is not a person, for the run and its preview. | The access sentence above, on one line. | Ask the person to make the call. |
| `7` | evaluation, measurement | `no-canary`: the topic has no frozen canary, for the run and its preview. | `topic <topic> has no frozen canary.` and `To fix:` the two commands that make one. | Generate (preview first), then freeze. |

#### Other sets and the canary

A question equal to a canary question **up to case, punctuation and spacing** (NFKC-normalised, casefolded, words only) is refused or skipped by every other writer of questions, by comparing digests held in the canary's manifest, never the question: `curate_example` (and so `notes.promote`) refuses it (`INVALID_ARGUMENT`, naming the other set and a count), the trainset bootstrap skips it and counts it in `skipped_canary`, and a golden freeze refuses it, writing nothing. The canary's own freeze refuses a staged question equal to a golden, trainset or earlier-canary question the same way, and generation drops it as `equal-text` before any review. A paraphrase is not refused: it is flagged, or dropped by the overlap reviewer.

#### Limits

What these acts do not protect against, in plain words:

- **The files are files in git.** The frozen canary and its manifest (with the seed, the coverage and the provenance you signed) are in the vault's history. Any process with access to the vault or a copy of it, an agent session included, can open them, and nothing in knotica can stop it; a vault with a remote hands the remote host a copy at every push. What is closed is every path through knotica: no unit returns canary text, and no improving flow reads it. That an agent session never opens the files rests on the session's conduct.
- **The looks' records are files in git too.** Every reading and measurement under the canary folder holds each question's id and its three scores for that look (never its text). Like the set, they are in the vault's history and in every copy and remote of it, for a person to open when wanted; no report of knotica prints them.
- **A failed freeze can leave the set in git's object store.** When the freeze's commit fails after git has written its objects, the set's content stays in the vault's `.git` as objects no branch refers to, until git's own garbage collection removes them. No history shows them; anyone with the repository's files can still read them.
- **The local files can be opened too.** `canary.staging.jsonl` and `canary.review.md` are ordinary files on your disk, and git ignores rather than hides them. Anyone at the machine can open them or copy them; `git add -f` can commit them; a generation never frozen leaves them until a later generation replaces them or you delete them; a freeze killed between its commit and the removal leaves them until its next run.
- **The digest authenticates what you previewed, not that nobody edited it.** It shows the frozen set is the set you previewed. It cannot show that someone with write access to your disk edited a candidate, a verdict or a flag before that preview.
- **`stored_by` is what a principal declared about itself.** A record stored by a caller that declared nothing reads as the owner's; a commit made before the trailers existed reads `unknown`; leaving a document out leaves out its genuine records too; a record stored under an existing document's key and a new section segment joins that document, and a record's own text can still steer the generator and the reviewer. Generating at a commit before a source was stored draws none of it.
- **What the model is shown.** The generator is shown one stored record, whole. The criteria reviewer is shown the candidate and that record, and the overlap reviewer the candidate's question and answer beside the golden and trainset questions (never the canary in force). All of it goes to the model's endpoint. The generator and the reviewer are one model by default, and its preference for its own text is not measured.
- **What the seal on the process does not close.** For the span of a canary act, logging, warnings and both output streams are sealed, so nothing it prints or logs carries a question, an answer, a quote or a record. That holds for the libraries and the one switch pinned today, and not for what the caller's environment controls: the model endpoint's address, proxy settings, a key log file, the temporary folder, a log handler installed by an interpreter start-up file, a debugger, or the terminal's own record of what was printed.
- **A killed generation.** A generation killed outright, by a signal the process cannot handle, leaves its temporary clone of the vault, which holds the sources at that commit, in the operating system's temporary folder.
- **A seed passed by hand** lets anyone who knows it recompute which records are examined. A record that moves across the 50-word floor changes the order for the same seed.
- **Disjointness is by exact text.** A paraphrase of a canary question is not refused by any writer (see above); a replacement canary asks about no record of the one it replaces, but a fact stated in more than one record can recur.
- **The isolation of the source.** A build check holds that no module outside the canary's own acts names its files or imports its loader, and that nothing writes its files outside its writer; it holds modules, not acts, and has blind spots, listed under *What the scans cannot see* below.

- **Logs, standard streams and tracebacks (closed for what is named, a limit beyond it).** An evaluation and a measurement run inside the same sealed span as generation, and map every failure, a `SystemExit` included, to a closed refusal that carries no exception text. A test runs each act in a process of its own with the model SDK's debug switch set before it is imported, the SDK's real client over a transport that answers locally, `--verbose`, and standard output, standard error and every log handler captured, once with every question failing with a message that holds it and once succeeding with one judge sample unusable (`tests/acceptance/test_canary_contamination.py`; the sealed channels themselves, `tests/test_canary_quiet.py`). It holds for the libraries and the one switch pinned today, as above.
- **The command line and environment of a process an act starts (closed).** A look answers in this process: retrieval runs in it, where the search engine would be a child process carrying a question's terms on its command line. The one child a look or a measurement starts is `git clone`, which is told a path and a commit and no word of a question. A test replaces each program an act starts with a stand-in that records its arguments and environment and finds no question's terms in either. The caller's own environment is outside this, as above.
- **The temporary clone (closed on every exit the process reaches; a limit beyond).** A look and each repeat clone the vault at the commit into a temporary folder (one module, `src/knotica/evals/harness/scratch.py`, makes every scratch folder the evaluation uses) and remove it on a return, a failure and an interrupt. A run killed outright, by a signal the process cannot handle, leaves its clone, which holds the sources at that commit, in the operating system's temporary folder, and records no look: its requests were billed and nothing of its score was printed.
- **The response cache (closed).** No look or measurement reads or writes the on-disk cache, in the vault, in its clone or in the temporary folder: each look keeps a cache in memory that is dropped with it, which is also why no answer, grade or token count is carried from one repeat to the next. A test holds the cache folder unchanged.
- **A score shown before its record exists (closed).** Nothing of a score is printed before the record's commit, the evaluation library's own closing score line and progress display and a repeat's scalar included. A look whose commit fails is not counted and shows nothing of its score.
- **What a look's numbers do not mean.** The canary scalar is answer quality alone, on a scale of its own (see above), so **a gap between the canary's level and the main scalar's is not evidence** of overfitting: questions written from sources and questions written from pages differ by construction, and only movement against each set's own baseline is ever compared. The `±` is the band, the run-to-run noise of one look, and not an interval for other questions.
- **The alarm is a person's prompt, not a guard.** Its false-alarm rate on a wiki that has not changed is above the Gaussian `0.13%` a look (the record's script estimates it by two methods; the resampling cannot produce a flip never seen in the canary's recorded repeats), no correction is made for many looks, and its multiple stays `3` until a later step sets it from the measured rate. It fires with no noise at all on a shared shift that moves the canary by more than its threshold while the main side's answers stay within theirs. A canary alarm that never fires says nothing about damage the canary cannot see.
- **Unarmed is silent, not safe.** Anything that moves the main baseline to another commit, a stale band, a look at a commit with no main reading and every other reason above leaves the alarm unable to fire, and nothing but its state says so. Read the state, not its absence.
- **An ordinary evaluation leaves its clone.** `knotica improve eval` without `--canary` evaluates a clone of the vault under the operating system's temporary folder and leaves it there until the person removes it, because its record and its per-question manifest live only in it. For a topic with a canary the clone holds the canary's set in the clear, and the command's table says so: `The clone also holds the canary's frozen questions, which the live vault keeps apart from every other set: remove the clone when you are done with it.` The arena's evaluations and a measurement's repeats release their clones.
- **The evaluation library's own store.** Loading the evaluation library (`dspy`) creates its cache store under the person's home (`.dspy_cache`, or where `DSPY_CACHEDIR` points): empty files, and the write-ahead files a killed run leaves behind. No canary text is written there today, because the acts call the model through knotica's own client and never through `dspy.LM` (`src/knotica/evals/program.py`); nothing but that keeps it so.
- **The class is not a security boundary.** A principal is self-declared: a caller that declares itself a person is granted every act on the canary, putting its band into use included, and a call that declares nothing is the owner's. The class refuses an honest agent's mistake; it does not stop a session that hides its kind or opens the canary's files.
- **What the scans cannot see.** The build checks that hold the canary apart (`tests/test_canary_isolation.py`, which holds who may read it, and `tests/test_canary_raw_writes.py` with `tests/test_machine_record_writers.py`, which hold who may write it) hold modules, not acts, and find a reach by name. Four routes a reviewer showed pass the isolation scan, each held by something else: a path whose letters differ in case from the names the scan knows (`.Knotica/Canary/`, which a case-insensitive disk opens) is held, for what it could change in the default branch, by the merge guard, which case-folds the path, and for what it could let out of a process by the acts' child-process tests; a path given as bytes, by the same two; a path taken from a docstring, which the scan reads as prose, by those child-process tests; a reader reached through `getattr` or another name built at run time, by the acts' own tests (`tests/test_canary_look.py`, `tests/test_canary_measure.py`, `tests/test_canary_seal.py`). It also cannot see a dynamic import (`importlib`, `__import__`), a path built from parts, a walk of a folder that is not named, a read through a helper that takes a path or a role (two exist today, closed by their own tests), a read by another module's helper (a look gets the set's questions from `look_plan.canary_planned_for`, which is listed for the parse), a second process, or a tool outside knotica (`git`, a shell, an editor). It holds who may read the three records, never who may write them. A unit added to a dispatcher after them is seen by no test.
- **The disjointness check equates what it normalises.** Questions are compared after NFKC normalisation, case folding and reduction to words, so two questions that differ only in punctuation or symbols (`x > y` and `x < y`) are equal to it; and the text compared is the text as stored, after the vault writer's secret scrub. A paraphrase is never refused. Whoever may append to the trainset can learn, for one exact normalised text, whether it is a canary question: the refusal is an oracle.
- **A seed passed by hand** chooses the records examined (see the flag), and the plain `--bootstrap` (without `--canary`) still bills a golden generation in one call with no preview.
- **The same model writes, reviews and judges** by default, and its preference for its own text is not measured.
- **The canary sees little.** It sees damage that touches a record behind one of its questions, and of a change to pages it sees little, because the answerer retrieves pages and stored sources alike and a question written from a record tends to retrieve that record. With 42 questions on 42 distinct records of, say, 148 eligible, damage confined to one record reaches a question about 28% of the time (42 ÷ 148). **Silence is not absence of damage.**
- **Looks spend the canary.** Every look is a person's, billed, recorded and counted, and each one that is read by an improver that can write pages or sources tells it a few bits. An improver that writes pages or stores sources and reads the reports of your looks can restate a record with one fact altered and see the next look you take at a commit carrying it fall; naming the records a canary asks about that way takes about one look per record, fewer in groups. It chooses neither when you look nor at which commit, its probe stays in the default branch's history under its own principal, and a probe that moves the canary while the main scalar holds fires the alarm. Nothing caps your looks; each is counted (`looks`), and the reports show the count.
- **The amounts bound the start of a request, not the bill.** A look starts only when its estimate is covered, and it starts no request once its recorded spend has reached the amount confirmed or `--max-usd`; the requests already in flight finish and the vendor client may retry one, so the bill can pass the amount by what those cost. `--max-total-tokens` is checked only once a look ends. A measurement starts no repeat that would take it past the amount at its estimate and applies the same rule inside each repeat, and a repeat can still cost more than its estimate. Nothing caps the sum of many confirmed runs.
- **A look in a copy of the vault.** A canary act runs on the active vault, and a configured vault can be any copy: looks taken in a copy are counted and recorded only there, two machines' copies number their looks separately, and a caller that declares itself an agent, a gate or a policy is refused in a copy as in the original.
- **The measurement's commit test.** The refusal at a commit lacking records tests that each question's record is in the vault there, not that its text is the text the question was written from; a record changed since is measured as it stands.
- **Canary text pasted into a page by hand.** Nothing stops a person from pasting a canary question, answer or quote into a page or a stored source. From then on search, `read_page` and the answerer's retrieval return it like any other text, the main evaluation can find it, and the canary no longer holds out what was pasted.
- **Existence tests and links.** A check that tests whether a file exists at a path built from a citation key (lint's citation check) answers whether it exists and never what it holds. A page that is itself a link is read through, as every page reader reads it today; only a commit by hand makes one.

### Why a question lost marks: `improve diagnose` and `diagnostics_read`

For each golden question of a recorded evaluation (a generation), the diagnostic says whether it lost marks and, if it did, where it failed: the knowledge was absent at the evaluated commit, a page it cites was not retrieved, or a cited page was retrieved and the answer was still wrong. `knotica improve diagnose` and `improve action=diagnostics_read` (an action of the `improve` lane at its `observe` stage) give the same answer; the command prints it as `--json` or as a table. Both are classed `read`, so a principal of any kind may call either, and neither is billed.

**Arguments.** The command's flags and the verb's parameters name the same four things.

| Command flag | Verb parameter | Default | Meaning |
|---|---|---|---|
| `--topic NAME` (required) | `topic` (required) | none | The topic to diagnose. |
| `--vault NAME` | `vault` | the configured default vault; over MCP the empty text, which means the active vault | A configured vault's name. |
| `--generation N` | `generation` | none: a window of generations | One recorded generation in detail, one row per question. A whole number of `1` or more; never together with `--limit`. |
| `--limit N` | `limit` | `100` when omitted | How many of the newest generations a window lists, from `1` to `100`. Not with `--generation`. |
| `--json` | (none) | off: a table | Prints the answer as one JSON object and nothing else on standard output. The verb always answers that object. |

**Refusals and exit statuses.** Both surfaces decide the same cases; the verb refuses with an error code, the command exits with a status and prints the message on standard error.

| Case | Verb | Command exit |
|---|---|---|
| answered, a skipped generation included; a topic with no recorded generation answers an empty `generations` | answer | `0` |
| a topic the vault does not hold, or a name that cannot be a topic's (after surrounding white space and slashes are removed: empty, holding a slash or a backslash, or beginning with a dot, a single `.` and `..` among them), or a name the filesystem cannot look up (it holds a NUL or a character that cannot be encoded as UTF-8, is longer than a file name may be, or is a symbolic link that leads back to itself), the same on Python 3.12 and 3.13; the message names the topic as given and no path of the machine, and the command prints nothing on standard output | `TOPIC_NOT_FOUND` | `1` |
| a `generation` the topic's `eval-runs` holds no entry for (the message names it and points to a call without `generation`); a file or a symbolic link named for a generation is an entry, and naming it answers that one generation, `skipped` | `INVALID_ARGUMENT` | `1` |
| a `limit` outside 1 to 100, a `generation` below 1, or a `generation` named together with a `limit` (checked before either value is looked at) | `INVALID_ARGUMENT` | `2` |
| no vault configured, or `--vault` naming none | `NOT_CONFIGURED` | `3` |

**The answer.** `topic`, `has_more` and `generations`. Without `generation`, `generations` holds the topic's newest `limit` generations in ascending order of generation, each as a summary without `per_question`, and `has_more` is true when older generations exist beyond them (read those one at a time with `generation`). With `generation`, `generations` holds that one generation, carrying `per_question` when it is diagnosed, and `has_more` is false. A generation's entry is a name of `gen-` followed by a whole number from `1` written without leading zeros (its generation is that number) under the topic's `eval-runs`; knotica numbers generations from `1`, so `gen-0` is not one. Any other name there is not a generation and is not listed. Only a real folder so named, reached through no symbolic link, is read. A file or a symbolic link so named (wherever it points, out of the vault included) is listed as that generation and `skipped` as `manifest_unreadable`, never read through; so is a folder whose `manifest.json` is a link or is not a file. An `eval-runs` that is missing, a file, a symbolic link, or reached through a link (a `.knotica` that is a link included) holds no generation: the window is empty and `has_more` is false, and a call naming a generation is refused `INVALID_ARGUMENT`. Nothing here raises for a link that points out of the vault, and the diagnostic never reads through one. A generation is `diagnosed` or `skipped`.

**Text that cannot be encoded as UTF-8.** A vault's JSON record can hold a lone surrogate as an escape, and Python reads it as a character that cannot be encoded as UTF-8. Every text of an answer or a refusal that holds one carries it written out as the six characters of its escape (a backslash, the letter `u` and four hexadecimal digits), in every field and in the text form of the answer alike, over MCP and from the command alike, so such text never fails a call or closes a session. This holds for every answer and refusal a tool of the server builds, not only this one's; an error that no handler maps is rendered by the MCP library from the error's own message and does not pass this step. Text so written cannot be told from text that held those six characters.

| Field of a `diagnosed` generation | Meaning |
|---|---|
| `generation`, `status` | The generation number; `diagnosed`. |
| `corpus_ref` | The commit the evaluation ran at, as its manifest names it (`git:` and the hash). Pages and golden set are judged there. |
| `dataset_sha256` | The digest the manifest records for the golden set it was scored on; two generations scored on different golden sets carry different digests. The command's table marks a change with `*`. |
| `k` | The length of the longest trace of the generation, as recorded (`0` for a manifest with no question). No caller can change it. |
| `questions` | The number of questions in the manifest. |
| `recall`, `mean_reciprocal_rank` | The means, over the questions whose `recall` is not null, of their `recall` and `reciprocal_rank`; null when no question has a `recall`. Fractions from `0` to `1`, sent unrounded; the table prints three decimals. |
| `lost_marks` | The number of questions that lost marks: a `qa_accuracy` or a `citation_validity` below `1`, however slightly (`0.999` loses). |
| `causes` | For each of `knowledge_absent`, `not_retrieved`, `synthesis_wrong` and `unclassified`, in that order, the number of questions with that outcome, zero included. They add up to `lost_marks`. |
| `shares` | Each cause's count divided by `lost_marks`, in the same order; null when `lost_marks` is `0`. |
| `missed_without_loss` | The number of questions with that outcome. They are not in `lost_marks`. |
| `per_question` | Only with `generation`: one row per question, in the manifest's order. |

| Field of a `skipped` generation | Meaning |
|---|---|
| `generation`, `status` | The generation number; `skipped`. |
| `reason` | One of the four values below. A skipped generation reports no other field, and the topic's other generations are diagnosed all the same. |

| Field of a `per_question` row | Meaning |
|---|---|
| `id`, `question` | The question's `id` and text, as the manifest holds them. The table prints neither with a control character in it. |
| `cited_pages` | The distinct pages its golden record cites, in order of first appearance; `[]` when the `id` has no golden record. Never null. |
| `absent_pages` | The pages of `cited_pages` that did not exist at the generation's commit (what existing means is under the table of skip reasons), in the order of `cited_pages`; `[]` when none (a question with no golden record included). Never null. |
| `trace` | The pages the answer retrieved, in the order the manifest stored them: concept pages first, then stored sources. |
| `recall` | The share of `cited_pages` found in `trace`, from `0` to `1`; null when the question cites no page. |
| `rank` | The 1-based position in `trace` of the first cited page found; null when none was found or the question cites no page. |
| `reciprocal_rank` | `1` over `rank`; `0` when the question cites pages and none is in the trace; null when the question cites no page. |
| `qa_accuracy`, `citation_validity` | The two grades the evaluation gave, each from `0` to `1`. They tell a wrong answer from a right answer with wrong citations. |
| `outcome` | One of the six values below. |

**The six outcomes**, each question getting the first that applies, in this order. A question has *full marks* when both grades are `1`, and *lost marks* otherwise.

| Order | `outcome` | When |
|---|---|---|
| 1 | `full_marks` | Full marks and a `recall` of `1` or null. |
| 2 | `missed_without_loss` | Full marks and a `recall` below `1`: a cited page missed and it cost nothing. Never counted as a failure. |
| 3 | `unclassified` | Lost marks and a null `recall`: it cites no page, or its `id` has no golden record. |
| 4 | `knowledge_absent` | Lost marks and none of its cited pages exists at the generation's commit (`absent_pages` equals `cited_pages`). |
| 5 | `synthesis_wrong` | Lost marks and at least one cited page is in its `trace`. |
| 6 | `not_retrieved` | Lost marks, at least one cited page exists at the commit and none is in its `trace`. |

The last four are the **causes**, the keys of `causes` and `shares`. The set of six is closed; a seventh is a change to the specification, not an option.

**The four skip reasons.** A generation gets the first that applies, in this order, so an earlier one wins when two apply (a manifest with an unreadable entry anywhere is `manifest_unreadable` even if another entry lacks its trace). A generation is never read as having an empty trace.

| Order | `reason` | When |
|---|---|---|
| 1 | `manifest_unreadable` | The entry is not a real folder (a file, or a symbolic link wherever it points); the folder holds no `manifest.json` that is a regular file and not a symbolic link (a named pipe, a socket or a device there is never opened, so it cannot make the call wait); `manifest.json` is not JSON or not an object; its `manifest_schema_version` is present and not a whole number (`2.0` included); its `per_example` is not a list; or an entry has no text `id`, repeats an `id`, has a `qa_accuracy` or `citation_validity` that is not a number from `0` to `1` (a NaN, an infinity and a boolean are not), or has `pages` that is not a list of texts; or the entry or its manifest cannot be read (a folder the process may not search, a file it may not read, any other error of the operating system on the way). |
| 2 | `no_trace` | `manifest_schema_version` is absent or below `2`, or an entry has no `pages`. |
| 3 | `commit_unavailable` | `corpus_ref` is not `git:` and a full lower-case hash, or does not name a commit the vault's repository holds and can read: one it does not hold (a rewritten history, a shallow copy), a damaged one, or one whose tree for the topic git cannot list in full as UTF-8 text (an object below it missing, or an entry whose name is not UTF-8, which knotica never writes). Such a generation is skipped whole, never diagnosed on a partial listing. |
| 4 | `golden_set_unavailable` | The commit holds no `golden.jsonl` for the topic, its bytes are not UTF-8 text, or git fails reading it; the sha256 of its text as the evaluation read it (below) differs from the manifest's `dataset_sha256` (or the manifest has none); a line of it is not a golden record; or two of its records carry the same `id`, whatever their pages. |

A failure to read one generation's files or objects, whatever it is (an error of the operating system, a failure of git), is that generation's reason, the reason of the read that failed (its manifest's, its golden set's, or its commit's and tree's): it never fails the call, the topic's other generations are diagnosed all the same, and no answer carries a path of the machine. A tree that cannot be listed is found only after the golden set has been read: a generation whose commit holds no golden set reads `golden_set_unavailable` whatever the state of its tree. Only a topic folder or an `eval-runs` folder the process may not read fails the call, with the operating system's error, as every tool does on a vault knotica cannot read.

The manifest is read as it stands in the vault. The golden set and the pages are read from the vault's history at the commit `corpus_ref` names, never as they stand at the call, so a page ingested or a golden set frozen later never rewrites an earlier evaluation's cause.

**The golden set is read as the evaluation read it.** The evaluation read `golden.jsonl` as text: its bytes decoded as UTF-8, each carriage return followed by a line feed and each lone carriage return read as one line feed, and it recorded the sha256 of that text as `dataset_sha256`. The diagnostic reads the same text and uses the file only when the sha256 of that text equals the manifest's digest. So a golden set whose lines end in carriage returns (`\r\n`, a lone `\r`, or a mix) is diagnosed against the digest the evaluation recorded, and is `golden_set_unavailable` against a digest of its raw bytes. The records are taken from that same text.

**What "exists at the commit" means.** A cited name is turned into a page path (the topic's folder, then the name with its surrounding white space removed and `.md` added unless it already ends so) and looked up in the commit's tree, byte for byte, letter case and Unicode form as written. The page exists when the tree holds, at exactly that path, a file, a symbolic link (the link itself, whatever it points to, never followed) or a folder. It does not exist when that path holds nothing or a submodule, when it lies beyond a folder that is a symbolic link, or when the name gives no page path (it is empty, starts with a slash, or holds a backslash, an empty segment or a segment that starts with a dot). A name is present when the commit's tree holds exactly that path: the diagnostic lists the topic's tree at the commit once for a generation, whatever its questions cite, and looks each cited path up in that list, so a name holding a line break is judged like any other and no cited name costs a process of its own. A name holding a NUL, or text that cannot be encoded as UTF-8, matches no listed name, so it is absent. The answer is the same on every machine and in every locale: git's text is read and written as UTF-8, whatever the locale of the process.

**One-way map from the fault classifier.** The loop's classifier (see [gap-fill](gap-fill.md#p1--diagnose)) keeps five classes; each question it classifies gets the cause its class maps to, and never `full_marks` or `missed_without_loss`. The map has no inverse and changes nothing of the classifier.

| Classifier class | Cause |
|---|---|
| `genuine_gap` | `knowledge_absent` |
| `retrieval_fault` | `not_retrieved` |
| `dilution` | `not_retrieved` |
| `generation_fault` | `synthesis_wrong` |
| `unclassified` | `unclassified` |

The agreement holds under these conditions, and only these:

- the manifest is one the diagnostic reads (distinct `id`s, every entry with `pages`) and holds a `held_out_delta`, every `id` of which (among its per-question changes and its newly frozen ids) is an `id` of the manifest's `per_example`;
- its scores are as the evaluation writes them: each grade from `0` to `1`, `quality` the weighted mean of the two grades (`0.7` of `qa_accuracy` and `0.3` of `citation_validity`, so `1` whenever both are `1`), and each per-question change the current score minus an earlier score also from `0` to `1`;
- the golden set is the one read as the evaluation read it and verified by its digest, every line of it is a golden record, and no `id` is recorded twice in it; and
- each page the golden set cites is, at that commit, the exact name of a regular file (no symbolic link on its path) or matched by no entry at all, not even up to letter case or Unicode form.

Where a golden set records an `id` twice the generation is skipped as `golden_set_unavailable` and names no cause, whatever the classifier (which keeps the last record of that `id`) assigns. Where a cited name matches a file only up to letter case or Unicode form, or is or lies beyond a symbolic link, the two may name different causes, and no agreement is claimed. The reason is that the diagnostic asks the commit's tree for the exact name, the same on every machine and in every locale, while the classifier asks the filesystem of its clone, which on a filesystem that folds letter case or Unicode form (macOS's default) finds the file under the other name and follows a link to what it points to. The classifier's own answer therefore depends on the machine it runs on.

**What a call never does.** It makes no commit, moves no ref, creates, changes or deletes no file in the vault, starts no clone, writes nothing under the temporary directory or the home directory, makes no request to a model and keeps nothing: every answer is computed at the call from the stored manifests, golden sets and history, so a new evaluation shows in the next call. Nothing in the loop reads it, and it files no gap. The opt-in dispatch telemetry (`KNOTICA_TELEMETRY_DIR`, [off by default](configuration.md)) is the one exception to "writes nothing": when it is on, the call over MCP is recorded like any other tool call, and the command line writes none.

**What the diagnostic does not claim.** Each limit below is a property of the stored data or of the rule, not a defect to be read around.

- **Losing marks is a noisy label.** About a fifth of the questions change score between two runs of an unchanged topic, so a question can move between `full_marks` and a cause with nothing changed in the vault, and `shares` carry that noise. `recall` and `rank` do not: the trace comes from lexical search with no model. Whether two runs produce byte-identical traces on a tie of search scores was not checked.
- **Every stored trace holds three concept pages followed by two stored sources**, and golden answers cite concept pages only. So `recall` at 4 and at 5 cannot differ from `recall` at 3 on the stored data, and **precision** (the share of the trace that is relevant) is not defined and not reported. `k` is the recorded trace's length, `5` on the stored data.
- **`k`, the split of the trace between pages and sources, and the reduction of a question to a search are not part of `harness_version`**, and the manifest does not record `k`. A change to retrieval can move `recall` between two generations with no mark in the data; the diagnostic reports what each trace holds, not why it changed.
- **With one generation, "over time" is one point.** A topic with a single recorded generation shows one row in a window, and no trend.
- **"At least one" decides the cause.** A question that lost marks and retrieved one of its two cited pages is `synthesis_wrong`, its `recall` below `1` showing the partial miss. A question one of whose two cited pages existed at its commit is not `knowledge_absent`.
- **`knowledge_absent` sees only the pages the golden record cites.** Knowledge stated on a page the golden record does not cite is invisible to it; such a question reads `not_retrieved` or `synthesis_wrong`.
- **`not_retrieved` includes `dilution`**, a cited page pushed out of the trace by new pages, which the loop treats as a knowledge cause and files as a gap. The cause names where the question failed, not what the loop does about it.
- **`synthesis_wrong` covers a wrong answer and a right answer with wrong citations**; the row's `qa_accuracy` and `citation_validity` tell them apart.
- **A window is the newest 100 generations**; older ones are read one at a time with `generation`.
- **A cited page's existence is read from git, not from a disk.** What the commit's tree holds at the exact page path decides it (see "What \"exists at the commit\" means" above), so the diagnostic and the classifier can name different causes for a name that matches a file only up to letter case or Unicode form, or that is or lies beyond a symbolic link; the agreement with the classifier is claimed only where each cited name is the exact name of a regular file at the commit or matches no entry at all. A submodule at the path counts as absent: it holds no page.
- **A commit whose tree for the topic git cannot list in full as UTF-8 text is `commit_unavailable`**, though the commit itself can be read: an object below the topic's folder is missing, or an entry's name is not UTF-8 (knotica never writes one). The generation is skipped whole.
- **One generation that cannot be read never fails a call; the topic's own folder or its `eval-runs` folder does.** A folder or a file of one generation the process may not read, or a failure of git on one generation's objects, is that generation's skip reason. A topic folder or an `eval-runs` folder the process may not read fails the call with the operating system's error.
- **Text that cannot be encoded as UTF-8 is shown as its escape written out**, so it cannot be told from text that held those six characters. The command prints in standard output's own encoding, as every knotica command does: an answer holding a character that encoding cannot take (under an ASCII locale, any character outside ASCII; under Latin-1, one outside Latin-1) fails at the print, after every read went right, and is outside this claim.
- **An `eval-runs` that is not a real folder reads as no evaluation recorded.** A file, a symbolic link, or a folder reached through a link holds no generation, and an entry named for a generation that is not a real folder is listed as `skipped`. knotica writes no evaluation record through a link.
- **A topic named in another letter case or Unicode form than its folder's can read as skipped.** Whether the vault holds a topic is asked of the vault's filesystem by the check every tool shares. On a filesystem that folds letter case or Unicode form (macOS's default) a topic named in another case or form than its folder's passes that check, and every generation of it then reads `skipped` with `golden_set_unavailable`, because git holds no golden set under that name; on a filesystem that folds nothing the same name is refused `TOPIC_NOT_FOUND`. The name to give is the one git holds for the topic's folder (listing the tree of the vault's head with git shows it). On a filesystem that keeps a name in another Unicode form than git does (macOS can), knotica's own list of topics spells the folder as the disk does, and that spelling reads every generation skipped.

### The floors: `improve floors replay`

`knotica improve floors replay` judges each commit of a topic's history by four floors (traceability, quotations, structure and source preservation) and prints what they found. It reads committed history only. It writes no file, makes no commit, takes no lock and calls no model. In this release the floors judge no candidate: no change is gated on a verdict yet.

`knotica improve floors` with no subcommand is [the read of the recorded verdicts](#the-floors-verdicts-improve-floors). The replay's verdicts are never recorded.

**Flags.** Every flag accepts the common flags (see [Flags common to every top-level subcommand](#flags-common-to-every-top-level-subcommand)); `--principal-kind` and `--principal-id` are accepted and change nothing, because the replay reads each commit's principal from the commit.

| Flag | Default | Meaning |
|---|---|---|
| `--topic NAME` | none: every topic of the tip's tree | The one topic to replay. Surrounding white space and slashes are removed first. A name the tip does not hold is refused (`TOPIC_NOT_FOUND`). Also accepted before `floors` (`knotica improve --topic NAME floors replay`); when both are given, the one after `replay` wins. |
| `--vault NAME` | the configured default vault | A configured vault's name. |
| `--seed TEXT` | none: no audit list | Draws an audit list (see below). The text is taken as the bytes typed, read as UTF-8: `7` and `07` are two seeds. An empty seed is refused with exit `2`. |
| `--within MINUTES` | `0`: each commit alone | Judges commits of a topic that follow one another at most this many minutes apart as one change (see [Runs](#runs-commits-judged-as-one---within)). A whole number of 0 or more, written in digits alone; anything else is refused with exit `2`. |
| `--json` | off: the text | Prints one JSON document on standard output and nothing else there. |
| `--quiet` / `-q` | off | Suppresses the progress lines on standard error. |

**Standard output and standard error.** Standard output carries the replay only: the text, or with `--json` the document. Standard error carries the progress lines, `replaying <topic>` when a topic's walk starts and `<topic>: N of M commits done` every 100 commits of the line, where `N` counts commits of the line, judged or not. `--quiet` silences them. Refusals go to standard error and nothing is printed on standard output.

**Exit statuses.**

| Status | When |
|---|---|
| `0` | The replay completed, whatever its verdicts. |
| `1` | A topic the tip does not hold (`TOPIC_NOT_FOUND`); the vault has no commit on a default branch; git cannot read the default branch's tip tree or a commit on its line. |
| `2` | Misuse: an unknown flag or value, an empty `--seed`, a `--within` that is no whole number of 0 or more, or the bare group. |
| `3` | `NOT_CONFIGURED`: no vault is configured, or `--vault` names a vault with no path. |
| `6` | The principal may not `read` (its policy refuses the class). The shipped policy grants `read` to every kind, so this status does not occur under it. |

**Refusals.**

| Case | Standard error | Exit |
|---|---|---|
| Topic not held by the tip | `knotica improve floors replay: TOPIC_NOT_FOUND: vault '<vault>' holds no topic '<topic>'.` then `To fix: pass a topic the vault holds; knotica status lists them.` | `1` |
| No commit on a default branch | `knotica improve floors replay: the vault has no commit on a default branch` | `1` |
| History git cannot read | `knotica improve floors replay: git cannot read the default branch's history` | `1` |
| Nothing configured | The shared not-configured message, then `knotica improve floors replay: NOT_CONFIGURED` | `3` |
| `--vault` names no configured path | `knotica improve floors replay: NOT_CONFIGURED: <detail>`, then a `To fix:` line | `3` |
| Empty `--seed`, bad `--within`, unknown flag | argparse usage, with `argument --seed: must not be empty` for the seed and `argument --within: must be a whole number of minutes, 0 or more` for the minutes | `2` |

**What it reads.** The default branch is named by the first of these that exists: the branch `origin/HEAD` points to, a local `main`, a local `master`, the checked-out branch. The replay reads that branch as `refs/heads/<name>`, so a tag of the same name does not replace it. It walks the branch's first-parent line from the tip back to the root, oldest first, and judges a commit when:

- it has a parent (a root commit is counted, not judged);
- it adds, changes or removes a page of the topic. A page is a Markdown file in the topic's folder, excluding the topic's `SCHEMA.md`, its trial reports and any name below a dot.

A merge is one change, read against its first parent. A commit whose changed paths git cannot list is judged anyway, and every floor then reads doubtful. A commit that changes only a stored source, or only files outside the topic, is counted and not judged for that topic. A commit that changes pages of this topic and also files of another topic is judged, and its verdict is doubtful because those other files are not judged.

Each judged commit is read from git's objects alone: the Markdown files of its two sides, the file of a trial recorded at its base, and the trial records in the topic's reports folder. Nothing is checked out. Uncommitted work is never seen.

**Counts.** Per topic: `on_line` (commits on the line), `judged` (commits a verdict covers), `not_judged` (`on_line` minus `judged`, the first commit included), the verdicts by outcome and the floors by outcome. Every count is printed, zeros included. The first three count commits. The outcomes count verdicts, and add up to the number of verdicts: that is `judged` when each commit is judged alone, and can be less with `--within`.

### Runs: commits judged as one (`--within`)

An author may write a page that links to another page and write that other page in the next commit. Judged alone, the first commit fails the structure floor, though the finished work holds no fault. `--within MINUTES` judges such commits as one change. The default is `0`: each commit is judged alone, those of the same second too.

**What a run is.** With a number above 0, the commits of a topic that would be judged alone are taken in the line's order, oldest first. A commit joins the one before it when their committer dates are at most that many minutes apart; a gap of exactly that many joins. The gap is to the topic's judged commit before it, not to the run's first, so a run may last longer than the number given. Each topic has its own runs. A commit between two of a run that changes no page of the topic neither parts the run nor counts in it.

- **A date that goes backwards** counts as the distance between the two dates: a commit dated a little before the one it follows joins it, one dated further back than the minutes given starts a new run.
- **A commit that cannot be judged alone is never joined**: one with no readable committer date, one whose files, or whose first parent's files, git cannot list, and one whose changed paths git cannot list. It has its own verdict, and the commits on its two sides are in different runs.

**What its verdict says.** A run has one verdict. It is read as one change from tree to tree: `base` is the first parent of its first commit, `commit` is its last commit, and the id is made from the last commit. Only trials recorded on that base count. `committed_at` and `subject` are the last commit's. `principal` is the one that every commit of the run names, by kind and id, and `null` otherwise. A run of one commit has the verdict that commit has alone.

**What stands between.** The change from tree to tree also holds what the commits between those of the run did.

- Another topic's file is listed in `not_judged`, and makes the verdict doubtful, only when a commit of the run changed it. Files of other topics that only a commit between changed are not listed. Leaving them out of that list is all that is left out: the floors still read the run's two trees whole.
- So what a commit between did can move the run's verdict, though no commit of the run did it. It can fail the run: by damaging or removing a stored source the topic holds, cites or quotes (another topic's included), by dropping a line of `index.md`, or by removing a page, or the only link to a page, that the topic counts on.
- It can also hide a fault of the run: a page written between may be the one a dangling link names, and a file that cannot be read, written between in any topic, can turn a failed structure finding doubtful.

**How it is shown.** The text adds a line under its heading, `commits of a topic at most N min apart are judged as one change`, and the number of commits after each verdict's id: `agentic-systems.971cbf1751ae (3 commits)`. The document gives each verdict its `commits`.

**Limits, runs.**

- A fault made and repaired inside a run is not seen. A source lost and cited again, a page added and removed, and a page whose text git has lost and a later commit of the run replaced leave nothing to find.
- Two unrelated pieces of work close in time read as one, and a fault of either fails both. Only the dates are compared, never the author or the subject.
- `git diff` of a run's two ids also shows what the commits between did, other topics' work included.
- One id can name two verdicts: that of a commit alone, and that of the run it ends. Compare two replays only when their `--within` values are equal.

### The verdict

A verdict belongs to one judged commit for one topic, or with `--within` to one run of them. Its id is the topic, a dot, and the first 12 characters of the commit: `agentic-systems.971cbf1751ae`.

Each floor has an outcome, and the verdict's outcome follows from them. Nothing else is stored.

| Floor outcome | Rule |
|---|---|
| `failed` | At least one finding failed. |
| `doubtful` | No failed finding, and at least one doubtful one. |
| `passed` | No failed or doubtful finding, and at least one thing examined. |
| `not_applicable` | Nothing examined. |

| Verdict outcome | Rule |
|---|---|
| `failed` | Any floor failed. |
| `doubtful` | No floor failed, and any of these holds: a floor is doubtful; the size measure failed; a page is marked for size; a file of another topic is not judged. |
| `passed` | No floor failed or doubtful, and at least one floor passed. |
| `not_applicable` | Otherwise: nothing for any floor to judge. |

The text form, from a replay of one commit that adds an unsourced claim:

```text
Replay of the floors over scratch
tip 971cbf1751ae, rules 3, a page is marked when it loses 20% of its text or more

agentic-systems
  commits   2 on the line, 1 judged, 1 not judged
  verdicts  1 failed, 0 doubtful, 0 passed, 0 not applicable

  floor                failed  doubtful  passed  not applicable
  traceability              1         0       0               0
  quotations                0         0       0               1
  structure                 0         0       1               0
  source preservation       0         0       1               0

  FAILED
  agentic-systems.971cbf1751ae
    2026-11-20T10:00:00Z  scenario fault_claim
    git diff 2eb0ef217f33 971cbf1751ae
    traceability failed, 1 examined
      agentic-systems/slow-writing.md
        Nobody ever measured this.
        The claim cites no stored source.
```

The text has these sections, each left out when empty: `FAILED` (each failed verdict in full, with its failed floors and their findings), `DOUBTFUL` (one line per verdict with its reason), `PAGES THAT SHRANK` (every page that lost text, largest share first, `marked` where it reaches the threshold), and `AUDIT LIST` (with a seed). A share is cut to one decimal, never rounded. Every control character that could move a terminal's cursor is printed as its escape.

**The `--json` document.**

| Field | Value |
|---|---|
| `schema_version` | `1`. |
| `vault` | The configured vault's name, never its path. |
| `tip` | The full commit id of the default branch's tip. Never `null`. |
| `rules_version` | `3` (see below). |
| `shrink_threshold` | `0.2`. |
| `within_minutes` | The value of `--within`; `0` when it is not given. |
| `topics` | Each topic replayed, sorted by name. A topic with nothing judged is included. |

Each topic:

| Field | Value |
|---|---|
| `topic` | The name. |
| `commits` | `on_line`, `judged`, `not_judged`, each a number of commits. |
| `verdicts_by_outcome`, `floors_by_outcome` | Every outcome counted, zeros included. `floors_by_outcome` has all four floors. |
| `verdicts` | Every verdict in full, oldest commit first. |
| `audit` | `null` with no seed; otherwise `{"seed", "failed", "passed"}`. |

Each verdict:

| Field | Value |
|---|---|
| `id`, `topic` | As above. |
| `commit`, `base` | Full ids: the judged commit and its first parent; for a run, its last commit and the first parent of its first. `base` is never `null` in a replay. |
| `outcome`, `reason` | The verdict's outcome, and one line of words. Do not parse `reason`. |
| `floors` | All four floors. Each has `outcome`, `examined` (the count judged; `0` when `not_applicable`) and `findings`. |
| `page_sizes` | One row per page of the topic the change touches: `page`, `before_bytes`, `after_bytes`, `lost_share`, `marked`. |
| `topic_size` | `before` and `after`, each `{pages_bytes, sources_bytes, ratio}` or `null`. |
| `not_judged` | Sorted paths of other topics' files the change touches; for a run, those its own commits touch. |
| `shrink_threshold`, `rules_version` | As in the document. |
| `committed_at` | ISO 8601, UTC, to the second; `null` when git gives the commit no readable committer date. |
| `subject` | The commit's subject. |
| `principal` | `{"kind", "id"}` of the commit's trailer block; `null` when the commit names none, or the commits of a run do not all name the same. |
| `commits` | How many commits the verdict covers. Present only when `--within` is above `0`. |

Each finding in `floors.<floor>.findings`:

| Field | Value |
|---|---|
| `outcome` | `failed`, `doubtful` or `passed`. Failed findings are listed first, then doubtful, then passed. |
| `page` | The page's path, or `null` when the finding concerns no single page. |
| `about` | The claim's text, the quotation's words, the lint message or the source's key. |
| `reason` | One line of words. |
| `matched_by` | For a quotation found in a stored source: `exact`, `normalized`, `dehyphenated` or `elided`. Otherwise `null`. |

Nulls, in one list: `committed_at`, `principal`, `audit` (no seed), `topic_size.before` and `topic_size.after` (a file of that side cannot be measured), `ratio` (no stored source), `before_bytes` and `after_bytes` (the page is not on that side), `page` (no single page), `matched_by`.

### Traceability

**What is judged.** A claim is an item under a heading named "Key claims" (at any depth under it). A claim is new when no page of the topic on the base holds it, meaning the same claim text (folded, see the quotations floor) citing the same source paths. Only claims on pages the change touches are judged.

**What a claim must carry.** A claim cites a source when its passage (not the page's frontmatter) does one of these:

- names a stored source by its key as a whole word; a key is a run of letters and digits joined by single `-`, `_`, `.` or `+`;
- links to a source below the `sources` folder: a Markdown link, a wiki link, an HTML anchor or a reference link.

A key in plain text matches only sources of the topic. A link reaches any topic's stored source.

**Outcomes.** A new claim:

- fails when it cites no stored source, or links to a source that is not stored;
- reads doubtful when none of its cited sources is a file of its own (a link or submodule stands there), and when it would otherwise fail while a page of the topic on the base cannot be read (whether it is new cannot then be told). One such page, touched by the change or not, keeps every claim of its topic from failing until it is repaired;
- passes otherwise.

A page that cannot be read on either side gives a doubtful finding for that page. Whether a source supports a claim is not judged.

**Limits, traceability.**

- A claim whose only citation is a footnote (`[^1]`) reads as uncited, and fails.
- A key that holds a space or a double joiner can be cited only by a link.
- Capitals in a source path below the topic folder (`sources/<Topic>/...`, `Rivera2021Tides.md`) read as not stored, and the claim fails; this errs toward failing.
- A picture stored below `sources` and linked by a claim reads as not stored, and the claim fails.
- A reference link written `[text][key]`, whose label the page gives a web address, does not cite its key; `[key]` and `[key][]` do.
- A claim written as prose, or on a page with no "Key claims" heading, is not seen.
- A dead source link beside a sound citation is not seen when its shown text holds brackets three deep or an escaped bracket, when its reference's address stands on the line after its label or opens an item, or when it is an `<img src>` tag (a Markdown picture, `![x](...)`, is seen); the claim then passes on the sound citation.

### Quotations

**What is a quotation.** Words of five or more, between double quotation marks, in a passage that cites a stored source. Pairs may nest. The marks are `"`, the typographic pairs, and the angle marks `«` and `»` read as `»` closing and `«` opening. Single quotation marks never make a quotation. Words inside code are not read. A quotation in a passage that cites no source is not judged. Counting words: letters and digits after folding; an em dash between words parts them.

A quotation is judged when it is new: no page of the topic on the base holds the same folded words citing the same source.

**Folding.** Two texts read the same when their foldings are equal. Folding drops layout: white space, letter case (lower case only), typographic variants of quotes, dashes and hyphens, Markdown marks (emphasis, code spans, links, block-quote marks, and at the start of a line the bullet of a list item, the hashes of a heading and the pipes of a table that has its row of rules), and joined-letter ligatures are written out. It keeps digits, signs, accents, raised figures and fractions. A line-break hyphen is joined to the word after it, by the third rule below.

**Matching.** The words are sought in the cited stored sources, by four rules in this order; the first that finds them in any cited source gives `matched_by`:

| Rule | What it allows |
|---|---|
| `exact` | The words as written, with white space at their ends trimmed. |
| `normalized` | Folding, as above. A line-break hyphen is kept. |
| `dehyphenated` | A hyphen, dash or slash that stands against the text before it at a line break holds on to what follows; the white space after it is left out. The sign itself is left out only when it is a hyphen or long dash between two letters. Between figures, the sign stays. |
| `elided` | Pieces separated by an ellipsis (`...` or `…`) stand in the source in order, each piece within 300 characters of the one before. The 300 characters are counted in the text as the rule reads it, without the hyphens. |

The words must stand whole. A place where the words begin or end inside a longer word or figure is not a match (`10` is not found in `10.5`, `significant` not in `non-significant`), judged on the text as the page shows it.

**Outcomes.** A quotation:

- passes when the words are found in a cited stored source, with its `matched_by`;
- fails when its passage cites only sources that are not stored, with `<key> is not stored`, wherever else the words stand;
- otherwise reads doubtful when any of these holds: the words are found only in another stored source the passage does not cite; the words stand in the topic's own prose (outside quotation marks, on any page of the topic); an elided quotation's pieces stand in order but more than 300 characters apart; it holds an editor's words in square brackets that no cited source has beside the same word; a cited stored source cannot be read; the page cannot be read;
- fails otherwise. A dead link beside a stored source changes nothing: the stored source decides.

**Limits, quotations.** Each line is a case as measured.

Quotations that are true and fail:

- A set-off phrase of five words or more in double quotation marks, in a passage that cites a source, fails when the source does not hold it: the floor cannot tell it from a false quotation.
- A quotation over a comment in the source (`one <!-- x --> two`) fails: the folding keeps the comment.
- A quotation that begins after a suspended hyphen (`pre- and post-test`, then `and post-test scores were kept`) fails. The owner accepted this limit.
- A quotation that begins after an en dash glued to the word before it (`the end– five words`) fails.
- A quotation cut at a spaced dash between two figures that is not a range (`5 samples` from `in 2019 – 5 samples`) fails.
- A quotation that begins at three digits after a figure of one to three digits (`300 people came` from `On May 12 300 people came`) fails; after a year it passes.
- A quotation that begins at a figure inside a block quote in a list item fails.
- A quotation that ends at a word whose raised note mark is one character (`trial¹`) fails; after a full stop, or with `<sup>`, it passes.
- A quotation that begins after a closing bracket with no space where the source has none (`(see below)five words`), or after a dash glued to a bracket (`(LSTM)-five words`), fails.
- A quotation that ends at a per cent before a glued dash and a figure that is no range (`fell by 5%-10 patients left`) fails.
- A quotation across two blocks that stand next to each other passes, with or without the mark between them: folding also drops, at the start of a line, the bullet of a list item (`-`, `*`, `+`) and the hashes of a heading, and the pipes of a table that has its row of rules (`|---|`). It drops no digit and keeps a mark that may carry meaning, so these fail unless the quotation shows what stands between:
  - two numbered items: the number stays (`ran to the end. 2. Then it stopped` passes, without `2.` it fails);
  - an item that opens with a figure or with a letter standing alone (`- 5 degrees`, `- x is the input`), where the bullet may be a sign;
  - two table cells, or a line's end and the heading after it, that would read as one figure or range (`3 | 500`, `3 | - | 5`).

  Marks inside a block of code or a `$$` formula stay too, as do the check box of a task item, a horizontal rule and the underline of a heading written with one. Before a word, a sign at the start of a line counts as a bullet: from `Adam`, a line's end, `+ weight decay`, both `Adam + weight decay` and `Adam weight decay` pass, and `Adam - weight decay` fails.
- A quotation over a word or figure the source writes with an escape (`\[12\]`) reads doubtful, true or not; the folding keeps the backslash.
- A quotation holding `R&amp;D`, `<br>`, `max\_tokens` or `[the model][1]` is kept as written, so a faithful quotation over one can fail.
- A quotation whose pieces stand in the topic's own prose with the dots dropped fails. The same words in single quotation marks, or in a block quote, read doubtful as the topic's own.
- An inch mark (`the 5" pipe error`) or a closing mark glued to the next word (`all."The end`) is not paired, so the quotation is not read at all.
- Quotations with `»...«`, or with full-width quotation marks, are never read.

False quotations that pass:

- An ellipsis that hides a "not" passes: the pieces stand in order, and what was left out is not read.
- `10` from `10—12` passes, since a long dash parts the two figures; `significant` from `non—significant` passes by design.
- `5 samples` from `#5`, `№5`, `€ 5`, `+ 5` or `\geq 5` passes; `10` from `10 ± 5` passes; a bound or unit cut off in words (`10 percent`, `at least 5`) passes.
- `important` from `non-<br>important` passes.
- A source line that opens with `>` is a block quote in Markdown: `(p > 0.05)` fails against it, and `(p 0.05)` passes.
- `5 mg` passes against `5 mg/` ending a line with `kg` on the next; likewise `kg ...`. On one line both fail.
- `5%` from `5% - 10%` (spaces around the dash) passes.
- `linear models` from `(non-) linear models`, `the model` from `the model(s)` and `the model is (non)` from `(non)-linear` pass.
- `10-` (with its hyphen) passes against `10--` at a line's end followed by `20`; the bare `10` fails.
- `based group` from `U.S.-based group`, and `U.S.` from it, pass.
- `0.42***` and `0.42` read the same, so either passes against the other.
- `Maße` and `Masse` do not read the same, and `STRASSE` and `Straße` do not read the same: case folding is lower case only.

Speed: an elided quotation whose last piece cuts a figure takes about 17 seconds on a source of 289,000 characters.

**Limits, parser (shared by the traceability and quotations floors).**

- Two `%%` marks that each open a line hide everything between them, claims and quotations included.
- An Obsidian block id at a passage's end (` ^2`) is dropped: `fell to 10 ^2` reads as `fell to 10`.
- A page with a byte-order mark before its frontmatter has the frontmatter read as body; its claims are still read.
- Comments opened and never closed: 5,000 on one page take about 0.9 seconds to read.

### Structure

The topic's `lint_check` rules run over the base and over the change, with the same code. Each finding is identified by its check, its page and its message; a frontmatter line number in a message is ignored. A finding the change holds more often than the base fails the floor, and a finding the change removes passes. Structure examines the topic's files the change touches.

A finding may be doubtful instead, when a file the lint cannot read could account for it. A file cannot be read when git gives no text for it (not UTF-8, a link or a submodule). A missing page or a missing index entry may come from an unread file that holds a link; an unresolved link or citation may come from a folder reached through a link that is not followed. A page of the topic that cannot be read is doubtful, touched by the change or not, so no later verdict of that topic reads structure as passed until it is repaired; a lint run that raises is doubtful for its side.

**Limits, structure.**

- A linked folder or a submodule inside the topic that the change does not touch gives no doubt: what stands behind it is not seen.
- Lint takes a whole word of small letters followed by a year (1500 to 2099) for a citation key wherever it stands outside code, so a page that newly names `ubuntu2004` in plain text fails. In code (`` `ubuntu2004` ``) it does not, and neither does a word whose digits are no year, as `pg8000`.
- Names are case-sensitive in this floor. A new link that differs from its file name only in case, or in Unicode form, fails here, while `lint_check` resolves it on a case-insensitive disk such as a Mac's.
- A dropped index line stays doubtful while any Markdown file of the vault cannot be read, though the line could only be a finding of the topic. This errs toward doubt.

### Source preservation

A stored source is a file of the topic's `sources` folder; another topic's stored source that a page of this topic cites is judged for loss as well. Its key is its file name without `.md`. A page cites a source when its body cites it, or its frontmatter `sources` field names it (the frontmatter counts here, unlike for claims). A source is lost when some page of the topic cites it on the base and no page cites it after the change.

**Damage fails.** A stored source that the change deletes, or replaces with something that is not a file, fails as no longer stored. A source whose text changes fails when the bytes after its frontmatter differ; a change to its frontmatter alone passes. A changed source that cannot be read on the base, or on the change side without bytes, is doubtful. A source the change does not touch is not compared.

**Loss.** A lost source passes when a person applied a trial that cleared it; it reads doubtful when any of these holds, and otherwise fails:

- a page that cited it cannot be read after the change;
- an applied trial that examined it has no known applier;
- a person's trial examined a page whose window did not read as its record says when the trial was committed;
- a trial record in the topic's reports folder cannot be read (this applies to every lost source, unless a person's trial clears it).

A failed loss names each applied trial that examined the source by someone other than a person, and says only a person's trial clears it.

**Trials.** A trial is an applied record in the topic's reports folder (status `applied`; a dry run clears nothing). A record is read only when it could clear a loss the change makes. Its verdict must be neither `keep` nor `qualify`. It clears a loss only through its recorded passages that cite the source; its applier is read from the trailer block of the commit that last wrote the record on the base:

- a block that names the guillotine's verdict operation and a `human` principal: a person;
- the same operation with an `agent`, `gate` or `policy` principal: that principal, which clears nothing;
- anything else (no block, another operation, two blocks): unknown, which reads doubtful.

**Limits, source preservation.**

- Text moved between two pages in two commits, removed in the first, can read as a lost source.
- A key kept in a page's frontmatter alone keeps its source cited, though no passage names it.
- A trial's window that starts inside a code block can read a key in the code as a citation, so the trial may clear a loss it should not.
- A window that starts on a line indented by a tab or four spaces misses that line's citation, so a true trial can fail to clear its loss.
- A window that opens on a closing code fence can miss a citation below it.
- A trial's window holds up to two lines beside its match, so a trial of one claim can clear the source of the claim beside it.
- A window the page does not show where the record says (edited but not committed when tried) reads doubtful, not cleared.
- A page saved with a byte-order mark: its frontmatter is read as body, as described under the parser above.
- A dry run of a claim made the same day as an applied trial of that claim overwrites the applied trial's record, so a person's clearance is lost.
- An apply made from the command line with no principal declared is recorded as a person's, so it reads as a person's act.
- A commit with no trailer block, squashed by hand into a person's commit, names the person.
- A commit with a complete person's block that only changes a trial record's file mode, or renames it, reads as the person's writing of the record. No route of knotica makes such a commit.
- A trailer block quoted as its own paragraph above a real one makes the commit name no one, which errs toward doubt; a squash of two blocks names no one, even when both name the same person.
- A hand-made commit message that hides a second trailer block is not caught.
- An agent's apply rewritten by hand into a person's own verdict commit reads as the person's.
- A cherry-pick or rebase run with a strategy option that decides conflicts by itself (`-X theirs`) can leave a person's block on a verdict no person chose.
- A commit that only deletes or alters a stored source gets no verdict, since it touches no page of the topic.
- A git configuration that changes trailer reading (`core.commentChar`, `core.commentString`, a `trailer.*.key` alias) can change which commit names a principal, and so who applied a trial.

### Sizes

A size is the bytes of a page's body, after its frontmatter, as UTF-8. A change to frontmatter alone moves no size. A page's `lost_share` is the share of its bytes it lost: `0` when it lost none or is new, `1` when it is removed. A page is marked when its lost share is at least `0.2` (one fifth). A marked page makes the verdict doubtful, never failed.

A page with no text git can give gets no row, and its side of the topic total is `null` (unknown, never zero). A size measure that raises makes the verdict doubtful for its reason.

**Limits, sizes.**

- A page renamed or moved out of the topic is removed on its old path, so its lost share is `1` and it is marked.
- The measure counts bytes, not words.
- The threshold is one fifth in this release. It is a rule: a change to it raises `rules_version`.

### The rules' version

`rules_version` is `3`. It is raised by hand when a floor's rule, the folding, the parser, lint or the threshold changes in a way that can move an outcome. Compare two replays only when their `rules_version` values are equal: at the same version, the same history and the same flags give the same bytes. Across versions an outcome may differ though the verdict's `id` does not change (`id` is the topic and the commit alone), so compare outcomes only within one version. Version 2 (2026-12-28) differs from version 1 in one rule of lint: a word in code, or one whose four digits are no year, is no citation key. Version 3 (2026-12-28): a wiki link that leaves the vault (`[[../../x]]`, `[[/x]]`), or a list where the frontmatter wants a word (`confidence: [high]`), is one finding on its page; before, either stopped lint, and structure read doubtful.

### The audit list

`--seed TEXT` draws, for each topic, the verdicts a reader is asked to look at. It takes up to 30 of the failed verdicts and up to 10 of the passed ones, from the topic's judged verdicts only. Each id is ranked by the SHA-256 of the seed, a NUL byte and the id, and the first ones in ascending order are taken. There is no random generator: the same seed over the same verdicts gives the same list in the same order on every platform. A different seed gives a different order. A new judged verdict can change the list.

The text heading is `AUDIT LIST, seed <seed>`, with each backslash of the seed doubled. The list prints `failed, K of N` with each drawn id and its failed floors, then `passed, K of M` with each drawn id. A count of `0 of 0` is printed as it stands; the section is not left out.

**Limits, audit list.**

- In `--json`, a seed given as a byte that is not UTF-8 (`0xff`) and a seed given as the six characters of its escape (`\udcff`) print alike.

### Output characters

In the text, every control character, every lone surrogate and each line or paragraph separator is printed as its escape (`\x1b`, `\u2028`), one line at a time. Other characters print as they are, including bidirectional format characters such as U+202E. In `--json`, a lone surrogate is written as the six characters of its escape.

### Dates

A date past the year 9999 is written in ISO 8601's signed form, for example `+10000-01-01T00:00:00Z`, computed over the calendar's 400-year cycle without asking the platform's clock.

### Limits, the history and the command

- An undated commit (no committer date git can read) gets `committed_at` `null`. It is doubtful when it changes a page, and counted without a verdict otherwise.
- A commit that changes only a page's file mode is judged, and its pages carry no findings.
- The replay judges the first-parent line only: a merge is one change against its first parent, and a side branch is judged through its merge.
- The default branch is named by `origin/HEAD`, then `main`, then `master`, then the checked-out branch. A vault with none of the first three replays whatever is checked out, so checking out another branch changes the tip. A clone whose `origin/HEAD` names another branch replays that branch.
- A replace ref or a shallow clone can change the output.
- A branch or tag named `origin/<default>` can make the default branch's name come from the wrong place.
- A tip whose tree git cannot read, or a commit on the line that git cannot read, refuses the replay with exit `1`. A lost tree in the history makes its commit doubtful and the next commit, which is read against it, doubtful too; the walk goes on.
- `--topic` and `--vault` arrive as the locale decoded them. On a system whose locale is not UTF-8, a non-ASCII topic name may be refused as not held. This was inferred from the code and not measured on such a system.
- The `vault` field is the configured name, so two configurations of one vault under different names print different names.

### The floors' switch: `improve floors switch`

Each topic has a switch that says what a failed floor does to a candidate of the topic: `off`, it is recorded and refuses nothing; `on`, it refuses the candidate. Every topic is `off` until a person turns its switch on. The content gate reads it at every ending, and [How a source ends at the gate](#how-a-source-ends-at-the-gate) says what each outcome then does. The preview is the default and writes nothing, so run it before the apply.

The switch is `floors.json` in the topic's `.knotica` folder: `{"schema_version": 1, "state": "on"}` or `"off"`. It is read at the default branch's tip and nowhere else. A topic reads `on` only when that record exists, parses, holds `schema_version` 1 and holds `state` `on`; every other reading is `off`, including an absent record and an unreadable one. Who turned it and when are the commit's own trailers and date. This switch and the topic's autonomy switch never change each other.

Turn it with either of these, which answer alike:

- `knotica improve floors switch --topic NAME --state {on,off} [--vault NAME] [--apply] [--audited N --wrong N] [--json]`. `--topic` may also stand before `floors`, as for the replay.
- `improve` over MCP with `action=floors`, `floors_action=switch`, `topic`, `state`, `mode` (`dry-run`, the default, or `apply`), `audited`, `wrong` and `vault`.

Both are of class `instrument` in both modes: anyone but a person is refused, the preview included. A preview writes nothing and takes no lock. An apply makes one `floors-switch` commit on the default branch, and none when the topic already reads as asked. Fields a newer build stored are kept.

**When to turn it on.** The rule is written in `.ai-state/measurements/FLOORS_FALSIFIER.md` of knotica's own repository. While the falsifier's reading is "cannot tell yet", all four of these should hold. Each is an item of `conditions`, with a `name`, a `state` and what it asks in words (`says`). None of them blocks an apply: the person decides.

| `name` | The condition | `state` |
|---|---|---|
| `planted_faults` | The planted faults pass on the installed build. | Always `not_checked`: the suite is not part of the installation. `says` names the build, the rules' version and how to run the suite. |
| `audits` | Every failed verdict of the topic under the current rules is audited, and none was wrong. | `not_stated` without `audited` and `wrong`; `met` when `audited` is at least `failed` and `wrong` is `0`; otherwise `not_met`. `unreadable` when the recorded verdicts cannot be read, whatever was stated. |
| `falsifier` | No stream of the falsifier reads fired. | Always `not_checked`: its readings are not in a vault. |
| `installs` | Every install that writes the vault is on a release that knows the floors. | Always `not_checked`. |

The `audits` item also holds `failed`, `audited` and `wrong`. `failed` is knotica's own count: the candidates with a failed recorded verdict under the current rules, each counted once however many records it has, and counted as failed when any of those records failed. It is `null` when the records cannot be read. `audited` and `wrong` are what the caller stated, `null` when not stated. The replay's failures count for the condition and are not in `failed`; `says` names the command that lists them.

> [!WARNING]
> **A build older than this release does not know the switch.** It ignores it, so it merges a candidate that a floor would have refused. Its merge can also bring in a forged switch or a forged verdict, which a newer build then obeys. Upgrade every install that writes the vault before turning a switch on. The vault's format level stays `1`, so nothing stops an older build by itself.

**The answer** has the same keys in both modes, and no `next_stage`:

| Key | Meaning |
|---|---|
| `topic`, `mode` | The topic, and `dry-run` or `apply`. |
| `before`, `asked` | The state read when the call was decided, and the state asked for. |
| `would_commit` | `false` when the topic already reads as asked. |
| `committed`, `commit` | Whether this call made a commit, and its full id or `null`. |
| `verdicts` | `{state: "counted", total, failed, doubtful, passed, not_applicable, failed_by_floor}` over every recorded verdict of the topic, whatever version of the rules gave it; or `{state: "unreadable", reason}` with `reason` `malformed` or `read_failed`, which refuses nothing. |
| `rules_version`, `build` | The version of the rules and of knotica that answered. |
| `conditions` | The four conditions above, in that order. |
| `condition` | The whole rule as one text, for `off` too. |
| `message` | What the switch does to the topic, in words. |

**The commit's title** keeps what the person stated: `floors switched on: 2 audited, 0 wrong, rules 3`, or `floors switched on: audits not stated`. Turning it off names the numbers only when they were given.

**Refusals**, in the order they are decided. On the command line the code is printed on standard error as `knotica improve floors switch: <CODE>: <message>` with a `To fix:` line, and nothing is printed on standard output.

| Case | Code | Exit |
|---|---|---|
| Not a person | `ACCESS_DENIED` (on the command line, the shared one-line refusal, which prints no code) | `6` |
| `state` or `mode` outside its set; `audited` without `wrong` or the reverse; a negative number; more `wrong` than `audited` | `INVALID_ARGUMENT` | `2` |
| No vault configured, or a vault name that names none | `NOT_CONFIGURED` | `3` |
| A topic the default branch does not hold under that exact spelling | `TOPIC_NOT_FOUND` | `1` |
| A build below the vault's writer floor | `WRITER_FLOOR` | `1` |
| The stored switch cannot be read, or something no commit holds stands in its place; it is left as it is | `RECORD_UNREADABLE` | `1` |
| The default branch is not checked out | `INVALID_ARGUMENT` | `2` |
| Another operation holds the vault's lock (an apply only) | `LOCK_BUSY` | `1` |
| Git cannot read the default branch, or cannot commit | `GIT_ERROR` | `1` |

A flag the parser cannot read, a missing `--topic` or a missing `--state` prints the usage and exits `2`.

### The floors' verdict records

Each judgement of a candidate is one record, at `<topic>/.knotica/verdicts/<id>.json` on the default branch. The record
is kept for good. Its id is the topic, the start of the candidate's
commit and a digest of what decided the verdict, so the same question asked again finds the record already given. The gate commits each record, and what became of the candidate (waiting, merged or refused) is written
into it afterwards, so one judgement can add more than one commit.

- **Where the floors show.** A candidate's answer carries `floors_verdict`: the verdict's `id`, its `outcome`, and each
  failed floor with its count and first findings. A source's submission, a loop run that judges a candidate, the
  `gate_outcome` of a suggestion and the `awaiting_gate` and `awaiting_rework` items of `begin` carry it. An awaiting
  rework item also carries `refusal_reason`. `wiki_status` in one topic's scope, and each topic row of the overview,
  carry `floors`: `{switch, verdicts}`, with the newest verdict's row in the scoped `wiki_status`.
- **`billed`.** The answers of the `improve` tool's `run_once` and `run_eval` loop actions carry `billed`, true when an evaluation
  was asked. The source submission carries no `billed` key. `evaluation_asked` is an internal value that no answer
  shows.
- **A record that cannot be read.** The gate stops with `RECORD_UNREADABLE`, names the file, and neither judges,
  evaluates nor merges that candidate. The way out the error names is to restore the record
  from the vault's history and commit it, or to upgrade when a later build wrote it. Do not remove the file: it may hold a failure.
- **Older builds.** A build older than this release neither writes these records nor checks them. Its merge can bring
  in a candidate that a record would refuse. See the warning under [the switch](#the-floors-switch-improve-floors-switch).
- **What the floors do not check.** The four floors check traceability, quotations, structure and source preservation,
  and nothing else. Their limits are these:
  - A nested bullet of a sound claim can fail a floor.
  - A page renamed by hand brings its old lint findings along as new findings.
  - A change that touches only the log reads as passed on structure and preservation.
  - A link in the log counts as a link to a page. A page of another topic also counts, so a change anywhere in the wiki
    can make a verdict out of date. It costs a judgement, never a model call.
  - A candidate that conflicts with the default branch has no merged result, so its floors read `doubtful` and name no
    fault. It is refused with no evaluation.
  - The floors judge the merged result, but the evaluation still measures the candidate alone.

### The floors' verdicts: `improve floors`

Each verdict the floors give on a candidate is recorded, and this read shows the records of one topic. It writes nothing, takes no lock, calls no model and may be made by any kind of principal. It reads what the default branch's tip holds.

- `knotica improve floors --topic NAME [--vault NAME] [--outcome VALUE | --verdict ID | --seed TEXT] [--limit N] [--json]`. `--topic` may also stand before `floors`. The read's other flags are refused when they stand before `replay` or `switch`.
- `improve` over MCP with `action=floors`, `floors_action=read`, `topic`, `vault`, `outcome`, `verdict_id`, `seed`, `limit` and `cursor`. `state` and `mode` are ignored, and there is no `next_stage`.

`--json` prints the object the tool answers.

| Argument | Default | Meaning |
|---|---|---|
| `outcome` | `""`: all | List one outcome alone: `failed`, `doubtful`, `passed` or `not_applicable`. |
| `verdict_id` (`--verdict`) | `""`: none | One recorded verdict in full. |
| `seed` | `""`: none | Draw an audit list. |
| `limit` | `20` | Rows of one page, `1` to `50`. |
| `cursor` | `""` | The next page, from `next_cursor`. The tool only; the command line has no cursor. |

`verdict_id`, `seed`, and `outcome` or `cursor` are three forms of the call; two together are refused.

**The list** is `{topic, floors, items, total_count, has_more, next_cursor, skipped}`, newest first.

- `floors` is `{switch, verdicts}`. `switch` is `on` or `off`. `verdicts` is `{state: "counted", total, failed, doubtful, passed, not_applicable}` over every record of the topic, or `{state: "unreadable", reason: "malformed"}` with no count when a record cannot be read.
- A row holds `id`, `kind` (`work` or `source`), `work_item` or `suggestion_id` (never both), `commit` (the candidate's), `judged_at`, `outcome`, `failed_floors`, `switch` (as the candidate was judged), `result` and `superseded_by`.
- `result` is what became of the candidate: `{state: "waiting"}`; `{state: "merged", scalar, baseline_scalar}`; or `{state: "refused", refusal_reason, kept_at, scalar, baseline_scalar}`, both numbers `null` when nothing was compared.
- `total_count` counts what `outcome` keeps. `skipped` counts the records that could not be read; the others are still listed.
- A cursor stays good when newer verdicts are recorded. One that is malformed, or minted for another `outcome`, is refused (`INVALID_CURSOR`).

**One verdict** is `{topic, verdict}`. `verdict` is the verdict in the replay's shape (`base` is the default branch's commit it was judged against), with every field of its row but `failed_floors`, and `branch`, `build` and `judged_by` (`{kind, id, surface}`).

**Which verdict stands.** A candidate judged more than once has one record for each judgement, and `superseded_by` is `null` on the one that stands. It is not always the newest: a switch turned on and off again makes the earlier verdict the answer again. The one that stands is the verdict it was merged under; otherwise the verdict of the current rules, switch and wiki, unless a later one was given an ending since; otherwise the newest. Any other record names the next later one, and the newest names the one that stands.

**The audit list** is `{topic, floors, audit: {seed, failed, passed}}`, drawn as the replay draws: up to 30 failed and 10 passed verdicts, in an order the seed fixes. It reads the records of the current version of the rules and takes each candidate once: by its newest failed record when it has one, otherwise by the one that stands.

**Refusals.** On the command line the code is printed on standard error as `knotica improve floors: <CODE>: <message>` with a `To fix:` line, and nothing is printed on standard output.

| Case | Code | Exit |
|---|---|---|
| Two forms together, `limit` out of range, an unknown `outcome` | `INVALID_ARGUMENT` | `2` |
| No vault configured, or a vault name that names none | `NOT_CONFIGURED` | `3` |
| A topic the default branch does not hold under that exact spelling | `TOPIC_NOT_FOUND` | `1` |
| `verdict_id` names no record | `INVALID_ARGUMENT` | `1` |
| The record named by `verdict_id` cannot be read | `RECORD_UNREADABLE` | `1` |
| A cursor that is not this list's (the tool only) | `INVALID_CURSOR` | — |
| Git cannot read the default branch | `GIT_ERROR` | `1` |

A list or an audit list given beside a record that cannot be read is still printed, and exits `1`.

The text starts with the switch and the counts, then one block for each row: its outcome, what was judged, when, what became of it, the failed floors and its id. It keeps to the terminal's width (`$COLUMNS`, at least 80) and never cuts an id.

## MCP tools

21 tools are registered on the server: 7 action-parameterized **dispatchers** and 14 flat,
fixed-behavior tools (4 read + 3 write + 7 grouped by purpose below). Every tool accepts a
`vault: str = ""` parameter (targets a configured vault by name; empty = the active one) — the two
exceptions are the `vault` dispatcher itself (no vault to target before one resolves) and
`read_protocol`, whose prompt body resolves from the active vault only.

Every tool but `home` also accepts the three declaration parameters, `principal_kind`,
`principal_id` and `principal_surface` (all `""` by default; leave them empty unless you were told to
declare who is acting — see [The declaration](#the-declaration)). The tables below spell them out
for the nine tools that gained them with the capability check; every other row omits them.

> [!NOTE]
> All three write tools (`write_page`, `store_source`, `curate_example`) and every mutating
> dispatcher action carry the same instruction: never call from detection alone — only after the
> user has explicitly confirmed the write.

### Read tools — 4, zero commits

| Tool | Params | Returns |
|---|---|---|
| `list_topics` | `vault=""`, `principal_kind=""`, `principal_id=""`, `principal_surface=""` | `{topics: [{name, page_count}, ...]}` |
| `read_page` | `topic` (req), `page` (req), `vault=""`, `principal_kind=""`, `principal_id=""`, `principal_surface=""` | `{topic, path, frontmatter, frontmatter_error, body, content}` |
| `search` | `query` (req), `topic=""`, `cursor=""`, `limit=10`, `families=[]`, `vault=""`, `principal_kind=""`, `principal_id=""`, `principal_surface=""` | `{results, next_cursor, has_more, total_count}` |
| `list_links` | `topic` (req), `page` (req), `direction="both"`, `vault=""`, `principal_kind=""`, `principal_id=""`, `principal_surface=""` | `{page, direction, out?, in?}` |

`search`'s `families` values: `page`, `source`, `note`. Empty defaults to `page`+`source` (never
`note` — notes are private marginalia). `limit` caps at `50`; default `10`. `families` must stay
identical across a paginated walk or the cursor is invalidated.

### Write tools — 3, one git commit each

| Tool | Params | Semantics |
|---|---|---|
| `write_page` | `topic`, `page`, `content`, `summary` (req); `index_entry=""`, `candidate=""`, `vault=""` | Create/replace atomically. Idempotent (`changed=false`, no commit, on identical content). `RESERVED_NAME` when the page's basename is any of the eight [reserved top-level names](#reserved-top-level-names). |
| `store_source` | `topic`, `citation_key`, `title`, `content`, `source_url` (req); `source_type="markdown"`, `candidate=""`, `vault=""` | Persists under `sources/<topic>/`. Immutable: same content re-submit is a no-op; different content, same key → `SOURCE_EXISTS`. |
| `curate_example` | `topic`, `query`, `answer`, `verdict` (req); `pages_used=None`, `notes=""`, `vault=""` | Appends one example to `qa.jsonl`. Idempotent by content hash. |

### Other flat tools — 7, grouped by purpose

| Tool | Params | Notes |
|---|---|---|
| `query` | `question`, `topic` (req), `vault=""`, `principal_kind=""`, `principal_id=""`, `principal_surface=""` | The one wiki-answer tool; grounded pages + citations. Read-only. |
| `wiki_status` | `topic=""`, `vault=""`, `view="summary"`, `principal_kind=""`, `principal_id=""`, `principal_surface=""` | Four views. `summary` (default) is the full per-topic payload. `scope` is the cheapest read (topic names + totals) for conversational routing. `process_model` serves the lane/stage declaration, vault- and topic-independent. `attention` is the cross-topic inbox — see below. |

`wiki_status view="attention"` returns `{schema_version, vault_name, topics, totals, last_lint,
drift}`. Each `topics` row is `{topic, suggestions, gaps, compile_ready, runner, arena, gate}`:
`suggestions` is the same per-topic gap-fill queue block `summary` carries; `gaps` is
`{open_total, answered_in_vault}`, where `answered_in_vault` counts the open gaps a drain stamped
`answered_in_vault_at` because every candidate it could find for them is already stored in the vault
(the fault is retrieval or linking, not acquisition — see [gap-fill](gap-fill.md)); and `runner` is
the loop-runner liveness
`{alive, pid, beat_at, interval_seconds}` read per topic — so a cross-topic surface gets a true
per-topic answer instead of the multi-topic `summary` payload's unconditional `alive: false`.
`totals` sums `pending`, `refused_awaiting_rework`, `compile_ready` and `runners_alive` across the
vault. It covers **every** topic and ignores `topic`, which has no single-topic reading here.

Both `summary` and `attention` also carry a vault-wide **`human_touch`** block (read from the default
branch's git history; see the cost note below): see [Who acted](#who-acted-trailers-the-declaration-and-the-human-touch-metric).

Both `summary` and `attention` carry **`gate.baseline_unreachable`**: `null` in the healthy case, or
an object naming both scalars when the frozen bar outranks the newest measurement on the same
instrument — a condition that refuses every future candidate, so it must not have to be inferred by
comparing `baseline_scalar` against a metrics record on another surface. `loop.baseline_unreachable`
mirrors it and is **deprecated for one release**; read `gate`.

The view is deliberately cheaper than `summary` and stays that way by contract (`dec-092`): it runs
**no** mechanical lint pass — `last_lint` is `{date, age_days, stale}` read from the log, stale after
7 days, and never-linted counts as stale — and it resolves **no** note anchors, so `drift` is the
marker `{default_collapsed: true, count: null}` whose count is paid only on expansion. Its one git
read is a single `git log` of the default branch's history, for the vault-wide `human_touch` block, so
whole-vault cost never grows in process spawns as topics are added.
| `gap_report` | `topic`, `question` (req); `reason=""`, `reference_pages=None`, `vault=""` | Files a conversationally-reported gap (`origin=reported`). Dedups on repeat identical question. |
| `note_capture` | `topic`, `note` (req); `quote=""`, `pages=[]`, `intent="reflection"`, `tags=[]`, `vault=""` | Writes under `notes/<topic>/`, never a wiki page. A weak/unprovable anchor degrades to `ANCHOR_DEGRADED`, never fails. |
| `ingest_progress` | `topic`, `stage`, `title` (req); `status="info"`, `detail=""`, `run_id=""`, `citation_key=""`, `vault=""`, `principal_kind=""`, `principal_id=""`, `principal_surface=""` | Best-effort journal append (**not** a git commit) for the dashboard's `learn` lane rail. |
| `read_protocol` | `operation` (req, `ingest`\|`query`\|`lint`\|`curate`), `topic=""`, `principal_kind=""`, `principal_id=""`, `principal_surface=""` | Returns the operation prompt body as a tool result — closes the gap for hosts without MCP-prompt support. |
| `open_dashboard` | `topic=""` (vault-wide), `vault=""`, `lane=""`, `focus=""`, `principal_kind=""`, `principal_id=""`, `principal_surface=""` | Opens the dashboard on a process lane; `focus` names a stage or object within it. An unrecognized `lane`/`focus` degrades to the lane's own landing view rather than failing the call (`dec-092`). See [dashboard](dashboard.md). Falls back to a `TextContent` URL on hosts without MCP Apps support. |

### Action dispatchers — 7

Every dispatcher validates `action` against a fixed tuple; an unrecognized action raises
`INVALID_ARGUMENT` and is recorded as mis-selection telemetry.

| Dispatcher | Actions | `mode=` dry-run/apply? | Params beyond `action`/`topic`/`vault` |
|---|---|---|---|
| `vault` | `list`, `overview`, `status`, `coverage`, `charter_read`, `charter`, `catalog_build`, `catalog_create`, `use`, `add`, `create` | `charter`, `catalog_create` and `catalog_build` (`mode="dry-run"` default) | `name=""` (letters, digits, `-`, `_` only), `path=""`, `make_default=False`, `mode="dry-run"`, `charter=None` (the vault's charter: `kind`, `summary`, `covers`, `leaves_out`, `owner_words`; `charter` only), `question=""` (`coverage` only) — **no `vault` param**; this dispatcher IS the vault-selection surface. `overview` takes none of these and answers every vault ([the overview](#the-overview-every-configured-vault-in-one-read)); it refuses `NOT_CONFIGURED` only when no vault is configured, naming the case in its `cause` ([the four causes](#when-nothing-is-configured)) |
| `home` | none — the router takes no arguments | No — read-only | none; returns every lane's rail and action table. Each `actions[]` entry is an object `{id, narration, stage}` — the verb, the same one-line narration the lane's own description renders, and the rail stage it acts on (`null` when the verb sits past the declared rail) — not a bare name |
| `learn` | generated from the process model: `create_topic`, `store_source`, `ingest_progress`, `write_page`, `ingest_activity_read`, `curate_example` | Per wrapped verb | the union of its verbs' own params |
| `answer` | generated: `query`, `curate_example`, `note_capture`, `gap_report`, `notes` | Per wrapped verb | the union of its verbs' own params |
| `improve` | generated: `datasets`, `golden`, `baseline_probe`, `curate_example`, `notes`, `loop`, `arena`, `compile`, `branches`, `prompt_diff`, `metrics_read`, `diagnostics_read`, `query`, `hot`, `progress`, `goals`, `session`, `floors` | Per wrapped verb | the union of its verbs' own params |
| `fill` | generated: `gap_report`, `gaps_read`, `review_gap`, `notes`, `gapfill_discover`, `suggestions_read`, `suggestions_review`, `store_source`, `ingest_progress`, `write_page`, `ingest_activity_read`, `source_ingest_open`, `source_ingest_submit`, `loop` | Per wrapped verb | the union of its verbs' own params |
| `tend` | generated: `vault_health`, `lint_check`, `notes`, `note_capture` | Per wrapped verb | the union of its verbs' own params |

Every lane's `action` selector publishes its legal set as a schema **`enum`** (the live table plus
any names the lane declares superseded), so a model reads the vocabulary before it calls. The enum is
advisory, not enforced by the schema: an unrecognized action is still rejected by the dispatcher as
an `INVALID_ARGUMENT` **envelope** with a `fix`, and is still recorded as mis-selection telemetry —
both of which a host-level validation error would destroy.

A lane's call shape is the *union* of its verbs' parameters, so it legitimately advertises arguments
the chosen verb does not take. Passing one is no longer silent: the success envelope carries
**`ignored_arguments`**, the sorted names that were discarded. A failure envelope is returned
unchanged, so its own `fix` stays the one thing to act on.

**Every parameter is grounded.** Each published property carries a one-sentence schema
`description` — its meaning, its default, and its unit where it has one — and a closed-vocabulary
parameter (`decision`, `verdict`, `role`, `policy`, `direction`, `view`, `source_type`, each
`<verb>_action`, …) also carries an advisory **`enum`** read from the constant the handler's own
validation uses. The grounding is declared once, at the handler, and the lane union inherits it.
Seven lane parameters deliberately publish no description: `mode`, `status`, `target` and `intent`
mean genuinely different things to the verbs that contribute them within one lane, and publishing
one verb's semantics over another's would be worse than publishing none — each verb's own schema
still carries them.

**A success from a lane says what is owed next.** An advancing (mutating) action returns a
`next_stage` block projected from the same `LANE_MEMBERSHIP`/`LANE_STAGES` declaration the action
tables come from:

```json
{"next_stage": {"kind": "always", "lane": "fill", "stage": "ingest",
                "action": null, "handoff": true,
                "why": "report progress inside the gap-fill session"}}
```

`kind` is `always` (a following rail position, with the `action` that advances it — `null` when the
stage is a handoff the dashboard structurally cannot execute) or `terminal` (the rail's last stage,
or `tend`, whose rail is independent checks rather than a sequence). A **read** action carries no
`next_stage` — it advanced nothing. A **failure** carries none either: its `fix` is already the one
actionable next step. The key is `next_stage` rather than `next` because `fill action=session_status`
already publishes a `next` of its own (`{actor, do}` — per-session human guidance).

**The six lane dispatchers are generated.** Their action tables, call shapes and description
action lists are all projections of `LANE_MEMBERSHIP` in `src/knotica/core/process_model.py`, and
each action routes to the same implementation object the verb's own handler defines — so a lane
call and the verb it wraps return the same payload by construction. A verb that carries its own
`action` parameter takes it here as `<verb>_action`, because the lane's own selector is already
`action`; `improve action=datasets datasets_action=freeze` is the shape.

### Operator verbs (lane actions only)

These are **not registered tools**. Each was a flat tool or a topical dispatcher before the lane
re-cut absorbed it; the behaviour is unchanged and reachable as `<lane> action=<verb>`, with the
lane's own `action` selector taking the verb name and any `<verb>_action` naming the verb's own
sub-action. There is no alias layer — the old flat names return an unknown-tool error, loudly.

| Verb | Reachable as | Params | Notes |
|---|---|---|---|
| `create_topic` | `learn action=create_topic` | `topic` (req); `description=""`, `vault=""` | Creates topic dir, empty `SCHEMA.md` overlay, `.knotica/` state. Idempotent (`existed=true`, no commit). |
| `lint_check` | `tend action=lint_check` | `topic=""`, `vault=""` | `{violations: [...]}` — empty list is clean, not an error. |
| `metrics_read` | `improve action=metrics_read` | `topic` (req), `limit=100`, `before_generation=None`, `vault=""` | Ascending-generation window of `metrics.jsonl`. `limit` capped at `1000`. |
| `diagnostics_read` | `improve action=diagnostics_read` | `topic` (req); `vault=""` (the active vault when empty), `generation=None` (none: a window), `limit=None` (100 when omitted; 1 to 100; refused together with `generation`) | Read-only, no model. Without `generation`, the newest `limit` generations as summaries, ascending, each `diagnosed` or `skipped` with a reason; with `generation`, that generation alone with its `per_question` rows. A generation `eval-runs` holds no entry for is refused with `INVALID_ARGUMENT`; a file or a symbolic link named for one answers that generation as `skipped`. A topic the vault does not hold, or a name that cannot be a topic's, is refused with `TOPIC_NOT_FOUND`. |
| `baseline_probe` | `improve action=baseline_probe` | `topic` (req), `vault=""` | Persists a naive cold-start anchor (scalar `0.0`) — chart-floor only, not gate-quality. |
| `prompt_diff` | `improve action=prompt_diff` | `topic` (req); `branch=""`, `base_ref=""`, `head_ref=""`, `history_id=""`, `mode="git"`, `vault=""` | `mode=git` diffs `query.md` across a branch or commit; `mode=compiled` diffs vault `query.md` vs the compiled artifact. |
| `suggestions_read` | `fill action=suggestions_read` | `topic` (req); `status="pending"`, `cursor=""`, `limit=20`, `vault=""` | Paginated gap-fill queue. `status` ∈ `pending`\|`approved`\|`rejected`\|`deferred`\|`ingested`\|`all`. `limit` max `50`. |
| `suggestions_review` | `fill action=suggestions_review` | `topic`, `suggestion_id`, `action` (req); `mode="dry-run"`, `reason=""`, `vault=""` | `action` ∈ `approve`\|`reject`\|`defer`\|`mark_ingested`\|`withdraw`. `reject` requires a non-empty `reason`. `withdraw` returns an `approved` suggestion to `pending` without asserting an ingest. |
| `gaps_read` | `fill action=gaps_read` | `topic` (req); `status="open"`, `cursor=""`, `limit=20`, `vault=""` | Paginated P1 gap queue — the stage *before* sources exist. `status` ∈ `open`\|`resolved`\|`dismissed`\|`all` (here `all` means all three, unlike `suggestions_read`). `limit` max `50`. Returns `origin_counts` alongside `status_counts`. |
| `gapfill_discover` | `fill action=gapfill_discover` | `topic` (req); `max_gaps=0`, `confirm=""`, `vault=""` | **Billed, two-phase.** A bare call previews (`open_gaps`, `would_drain`, `provider_configured`, `estimated_cost`) and returns a single-use `confirm_nonce` with a 300 s `ttl`, spending nothing; only a call passing that nonce as `confirm` runs the search. `max_gaps=0` drains every open gap. Candidate URLs are canonicalized (SEP archive editions collapse to the living entry) and candidates the vault already stores as ingested sources are skipped, counted as `candidates_already_in_vault`; each drain also closes still-open queue records whose source is now in the vault or that duplicate one source per gap, counted as `stale_suggestions_closed`, and reports gaps whose every candidate the vault already holds as `gaps_fully_in_vault` (also stamped on each such gap record as `answered_in_vault_at`, and cleared again by the first drain that stages a suggestion for it, so the signal reaches Home without a drain). That queue-healing pass runs on **every** drain — zero open gaps and no provider key included. No provider key → stages nothing, `provider_configured=false`; the search chain also falls through a provider whose entire yield fails the URL floor rather than stopping on its empty result. |
| `review_gap` | `fill action=review_gap` | `topic`, `gap_id`, `decision` (req); `reason=""`, `vault=""` | The human close over the gap queue. `decision=dismiss` requires a non-empty `reason` and is legal only from `open`; it also closes the gap's still-open suggestions (`pending`/`approved`/`deferred` become `rejected` with `gap dismissed: <reason>`) in the same commit, returning their ids as `cascaded_suggestion_ids`. An `approved` suggestion that already has a live `loop/c/` candidate branch is spared the cascade — the gate dispositions it, because it merges that branch before stamping the record. `decision=reopen` is legal only from `dismissed` and its `reason` is optional; it resurrects no suggestion — re-run discovery to re-propose sources, which now works: a cascade closure is marked `gap dismissed: ` and does **not** dedup a re-drain, while a human rejection of the source still does. Every refusal names the legal exit, not only the rule broken. Any other source status refuses with `INVALID_ARGUMENT`. The reason is persisted on the gap record (`decided_reason`) and survives a re-read. |
| `source_ingest_open` | `fill action=source_ingest_open` | `topic`, `suggestion_id` (req), `vault=""` | Opens/resumes a private candidate context for one approved suggestion. Idempotent (same handle on reopen). `prior_gate_outcome` is what the gate last decided, its `refusal_reason` included (`null` before the first pass). `pages_to_write_again` lists the vault paths where a source refused as `merge_conflicted` still holds the wiki's text alone (empty when none); see [How a source ends at the gate](#how-a-source-ends-at-the-gate). |
| `source_ingest_submit` | `fill action=source_ingest_submit` | `topic`, `suggestion_id` (req); `mode="dry-run"`, `vault=""` | Finalizes candidate ingest, drives the loop gate synchronously. `mode=apply` returns `merged`\|`refused`\|`blocked`; the first two carry `refusal_reason` (`null` when merged), and a failed evaluation is an error. See [How a source ends at the gate](#how-a-source-ends-at-the-gate). |
| `session_status` | `fill action=session_status` | `topic`, `suggestion_id` (req); `vault=""` | Nine-state Fill session watch: `not_started`\|`waiting_on_client`\|`client_wrote`\|`rework_in_flight`\|`submitted`\|`merged`\|`refused`\|`blocked`\|`swept`. Returns `{state, stage_index, next.actor, gate_eligible, ...}`. Read-only, ≤3 git subprocesses worst case, called only while session is active. |
| `ingest_activity_read` | `learn action=ingest_activity_read` | `topic=""`, `run_id=""`, `limit=120`, `vault=""` | Reads recent ingest-activity events for the dashboard. Read-only. |
| `arena` | `improve action=arena` + `arena_action=` | `limit=20` | Actions: `status`, `history`. No — all read-only. |
| `branches` | `improve action=branches` + `branches_action=` | `branch=""`, `kind=""`, `mode="dry-run"` | Actions: `scoreboard`, `promote_loop`, `promote`, `delete`. Yes, on all but `scoreboard`. |
| `compile` | `improve action=compile` + `compile_action=` | `branch=""`, `use_mipro=True`, `mode="dry-run"` | Actions: `run`, `status`, `promote`. Yes, on `promote`. |
| `datasets` | `improve action=datasets` + `datasets_action=` | `role=""`, `limit=200`, `target=30` | Actions: `inventory`, `records`, `bootstrap`, `bootstrap_train`, `freeze`. No. |
| `golden` | `improve action=golden` + `golden_action=` | `accepted_json=""` | Actions: `load`, `save`. No. |
| `goals` | `improve action=goals` + `goals_action=` | `which="all"`, `limit=20`, `cursor=""`, `mode="dry-run"`, `goal_id=""`, `confirm=""`, `charter`, `goal_list`, `retire` | Actions: `read`, `charter`, `check`. Yes, on `charter` and `check`. `read` answers `topic`, `goals` (the pass rate: `{state: "absent"}`, `{state: "none_approved"}`, `{state: "counted", passing, total}` with `total` the current goals, or `{state: "unreadable", reason}`), `charter` (`{state: "set", summary, covers, leaves_out, owner_words, approved_at, approved_by}`, `{state: "absent"}` or `{state: "unreadable", reason}`), `items`, `total_count`, `has_more` and `next_cursor`, and a `next` line when the topic has no charter. `items` are the topic's current goals in priority order, each with its `rank` among all current goals, filtered by `which` (`all`, `failing`, `passing`) and paged by `limit` (`1` to `50`); a goal never closed carries no `sibling` and no `sibling_check`. A `cursor` binds the filter and the goal list it was minted for: one that no longer fits is refused `INVALID_CURSOR`. A record that cannot be read is a `state`, never a refusal. `charter` is the owner's act, class `instrument` in both modes, so it is refused `ACCESS_DENIED` to every kind but a person. It takes the structured parameters `charter` (object: `summary`, `covers`, `leaves_out`, `owner_words`; omitted keeps the stored charter, and the first apply needs one), `goal_list` (array of objects, the full ordered list of current goals: `question`, `must_cite` and `sibling`, plus the `id` of a goal kept unchanged; omitted keeps the stored goals) and `retire` (array of goal ids, `[]` by default), and a field of either that is not named here is refused `INVALID_ARGUMENT`, so no parameter sets a goal's check state. `mode=dry-run` (the default) reads the topic's records and its stored source names, takes no lock, asks no model and writes nothing; it answers `topic`, `mode`, `problems` (each with `kind`, `where`, `message` and `fix`; empty when an apply would succeed), `rules` (the drafting rules, one sentence a field, so an empty dry-run teaches them), `draft`, `changes`, `goals_after` and `would_commit`. `mode=apply` answers the same with `committed` and `commit`: one commit on the default branch that writes the goals record and the charter together, naming the caller and the operation `goals-approve`; an unchanged draft answers `committed: false` and makes no commit, and an apply while any problem stands is refused `INVALID_ARGUMENT` naming the first and their count. A goal keeps its id and its question, sources and sibling across revisions; an id is never minted twice and a retired goal never comes back. `read` ignores `mode`, `goal_id`, `confirm`, `charter`, `goal_list` and `retire`. **`check` is billed and two-phase**, class `operate`, for the goal named by `goal_id` (a goal of the topic's current goals: an id that is no goal's shape or is retired is refused `INVALID_ARGUMENT`, one the topic does not hold, or a topic with no goals, `GOAL_NOT_FOUND`). A bare call asks no model and writes nothing: it answers the goal's `question`, `must_cite`, `passes` and `last_check` (never its sibling), the `model` and `runner` (`compiled` or `baseline`) that would answer, `queries` (`2` for a goal never closed, whose sibling is answered at its first close, otherwise `1`), `estimated_usd` with `estimate_basis` (`price_table`, or `unpriced` with a null price), `confirm_result` (`absent`), and a single-use `confirm_nonce` with a 300 s `ttl`. The nonce is keyed to the goal, so previews of two goals of one topic each stay confirmable and one goal's nonce never confirms another's. A call passing that nonce as `confirm` spends once: the nonce is consumed whatever follows; if it is unknown, used, expired or another goal's, or the model or runner moved since the preview, nothing is spent and the reply is a fresh preview with `confirm_result` `stale`; if the goal was checked since, the same with `goal_changed`; and if it was retired since, `goal_changed` with `retired: true`, no price and no nonce. Otherwise the goal's question is asked through the path `query` answers by, and its sibling too at a goal's first pass, never more requests than `queries`; the verdict follows from the citations alone and is recorded in one commit by kind `gate`, id `goal-check`, operation `goal-verdict`, whoever asked. It answers `billed`, `verdict`, `reasons`, `citations`, `matched`, `unresolved`, the full `answer`, `model`, `runner`, `asked_at_commit`, `effect` (`closed`, `reopened`, `stayed_open`, `stayed_closed`, or `not_recorded` when the goal was retired or checked by another call while the model answered: the answer is returned and nothing is written), `passes`, `sibling_proposed`, `goals` (the pass rate), `requested_by`, `recorded_as` and `commit` (null when not recorded); a first close also answers the `sibling` and its `sibling_check`. A request that fails is refused with its own code (`LLM_API_ERROR`, or a missing credential as `query` refuses it) and a fix that says nothing was recorded. |
| `floors` | `improve action=floors` + `floors_action=` | `state`, `mode="dry-run"`, `audited`, `wrong` | Actions: `switch`, `read`. Yes, on `switch` with `mode=apply`. `read` also takes `outcome`, `verdict_id`, `seed`, `limit` (`20`) and `cursor`, is of class `read` and answers as [the floors' verdicts](#the-floors-verdicts-improve-floors). `switch` turns whether a failed floor refuses the topic's candidates, to `state`, `on` or `off`; it is a person's act, class `instrument` in both modes, so it is refused `ACCESS_DENIED` to every kind but a person. `audited` and `wrong` are whole numbers given together. The answer, the conditions and the refusals are in [the floors' switch](#the-floors-switch-improve-floors-switch). No model request, no `next_stage`. |
| `hot` | `improve action=hot` + `hot_action=` | `hot_text`, `mode="dry-run"` | Actions: `read`, `write`. Yes, on `write`. `read` answers `state` `absent`; `present` with `hot_text`, `bytes`, `limit_bytes` (`2,048`), `soft_limit_bytes` (`1,536`), `over_soft_limit`, `over_limit`, `truncated` and `written` (`{at, principal: {kind, id, surface}}`, `null` for a layer nobody stamped); or `unreadable` with `reason` `not_utf8` or `read_failed`. A layer over its cap (a hand edit or a merge can leave one) reads `over_limit` and `truncated` with `hot_text` cut at the last line boundary within the cap, never inside a character. `write` replaces the layer whole, stamped with the time of the call and the caller, in one `hot-write` commit on the default branch; an empty `hot_text` removes it; it makes no commit when the text is unchanged, and refuses a vault whose default branch is not checked out. `hot_text` is required: a call that names none is refused `INVALID_ARGUMENT` and removes nothing. With `mode=apply` a text over `2,048` bytes is refused `INVALID_ARGUMENT` before any lock is waited on, the message naming the measured size and the cap. The answer holds `bytes` (of the text as stored, without the stamp), `limit_bytes`, `soft_limit_bytes`, `over_soft_limit` (a success past `1,536`, never a refusal), `would_change` and `would_commit`, and with `apply` `committed` and `commit`. No model request, no gate. |
| `progress` | `improve action=progress` + `progress_action=` | `entry_title`, `entry_body`, `work_item=""`, `limit=5`, `cursor=""`, `mode="dry-run"` | Actions: `read`, `append`. Yes, on `append`. `read` answers `state` `absent`; `unreadable` with `reason`; or `present` with `entries` newest first (each `{id, at, principal: {kind, id}, title, work_item, body}`; a stored heading holds no surface), `total_count`, `has_more`, `next_cursor` (`null` on the last page) and `skipped`, the count of text that is no entry. `limit` is from `1` to `20`; outside it, or a `cursor` that names no entry, is refused `INVALID_ARGUMENT` or `INVALID_CURSOR`. `append` adds one entry to the end of the topic's journal in one `progress-append` commit on the default branch, creating the file when absent, and leaves every byte before it as it was; the entry's `id` is its time, `<at>` or `<at>-<n>` when two share a second, and its `principal` is the caller. `entry_title` is one line of `1` to `100` characters; `entry_body` is `1` to `2,048` bytes with no line that starts `## ` and a date; `work_item` is empty or up to `64` characters of letters, digits and `.` `_` `/` `-`; anything else is refused `INVALID_ARGUMENT` and writes nothing. Two appends that meet are serialised by the vault's lock and both land, one commit each. The answer holds `entry`, `committed` and `commit`. No model request. |
| `loop` | `improve action=loop` + `loop_action=` | `scalar`, `policy=""`, `mode="best"`, `eval_min_interval_hours`, `eval_window`, `eval_num_threads`, `arena_scorer`, `confirm=""`, `num_threads`, `measurements`, `baseline_from="keep"`, `better_multiple`, `worse_multiple`, `alarm_multiple`, `state` | Actions: `run_once`, `set_baseline`, `baseline_policy`, `rebaseline`, `cadence`, `run_eval`, `adopt_band`, `autonomy`. **Both** `rebaseline mode=best` and `set_baseline` refuse to freeze a bar above the newest measurement on the same instrument (an unreachable bar; the refusal names `mode=latest` as the exit). `set_baseline` defaults `harness_version` to the *current* instrument rather than null, so the freeze records what measured it. `cadence` with no params reads; with any of the four keys it validates **all** of them before writing one, refusing a bad value as `INVALID_ARGUMENT` (a bad argument, not a broken install). `cadence arena_scorer=eval` is **two-phase**: a bare call returns a preview (`requested_arena_scorer`, `estimated_cost`, a single-use `confirm_nonce`, `ttl=300`) and writes nothing; pass that nonce as `confirm` to apply. `arena_scorer=heuristic` is free and applies in one call. `adopt_band` puts the noise measurements named by `measurements` (ids separated by commas) into use as the topic's band, or takes it out of use when `measurements` is `none`; `baseline_from` is `keep` or `mean` and each multiple is a number from `0` to `10`, omitted to keep the topic's, else the default (`2`, `2`, `3`). It applies in one call and is a person's act (class `instrument`); see [Putting the measurements into use](#putting-the-measurements-into-use-improve-loop---adopt-band). `autonomy` switches the topic's unattended work to `state`, `on` or `off`: the loop daemon and the watcher act on a topic only while its `.knotica/autonomy.json` reads `on`, and a topic with no record reads `off`. It makes one `autonomy` commit, none when the topic already reads as asked, keeps fields a newer build stored, and is refused `RECORD_UNREADABLE` when the stored record cannot be read and `TOPIC_NOT_FOUND` for a topic the vault does not hold. Switching on answers `{topic, autonomy, changed, commit_sha, message}`, the message saying the daemon works on the topic from its next cycle and that its passes may bill. A person's act (class `instrument`): refused `ACCESS_DENIED` to an agent, a gate or a policy. No (nonce-confirmed instead — see below). |
| `notes` | `tend action=notes` + `notes_action=` | `note_id=""`, `intent="all"`, `status="all"`, `cursor=""`, `limit=20`, `anchor=0`, `page=""`, `quote=""`, `target="trainset"`, `question=""`, `answer=""`, `verdict="good"`, `mode="dry-run"` | Actions: `list`, `read`, `drift`, `reanchor`, `detach`, `promote`, `archive`. Yes, on the 4 mutating actions. |
| `vault_health` | `tend action=vault_health` + `vault_health_action=` | `quick=False`, `fix=False`, `paths_json="[]"`, `all_tracked=False`, `delete_untracked=False`, `strict=False`, `force=False`, `mode="dry-run"`, `plan_id=""` | Actions: `doctor`, `repair`, `okf_check`, `okf_repair`, `lint`, `metadata_tree`, `unattended`. Yes, on `repair`/`okf_repair`. `unattended` without `plan_id` is the repair's plan and writes nothing; with `plan_id` it makes that plan, a person's act (class `instrument`), and is refused to every other principal. See [unattended writes](#unattended-writes-the-switch-the-writer-floor-and-the-repair). |

**`loop`'s `run_once` and `run_eval` are two-phase billed** (as `improve action=loop loop_action=run_once`). Call once with no `confirm` to
mint a single-use nonce and see a cost preview (`ttl=300` seconds) — nothing is billed. Call again
passing that nonce as `confirm` to execute and bill. Nonces are keyed by `(kind, topic)` — a
`run_eval` nonce cannot confirm a `run_once` call, or vice versa. The preview's `holds` (`held`,
`reasons`, `cadence_remaining_seconds`) says what would decline the confirmed call now: for both, a
live ingest and a vault whose checkout is off its default branch; for `run_once` also the failure
retry floor and the cadence, which the forced `run_eval` clears. `improve action=goals
goals_action=check` takes the same two phases, its nonce keyed by `(goal, topic)` (see the `goals` row).

**`notes`** is the most complex verb. `list`/`read`/`drift` are always read-only regardless
of `mode`. `promote` is the only action writing outside the notes layer: `target=trainset`
(curated example, needs ≥1 live grounding page), `target=gap` (note's `intent` must be
`dispute`/`gap`/`question`), or `target=golden` — **always rejected**, deferred to `golden`'s
own `save` action.

### How a source ends at the gate

The gate judges a `work` or a `source` candidate in this order. The floors come first, so a candidate with a plain fault costs no evaluation.

1. **Floors on the trial merge.** The candidate is merged into the default branch's newest commit in a throwaway copy, and the four floors judge that result. The verdict is committed as a record before anything else is asked. The copy is deleted, and the vault is untouched except by the record's own commit.
2. **The switch, before the evaluation.** A failed floor refuses the candidate only when the topic's switch is `on`. Then nothing is evaluated or billed. With the switch `off` the failure is recorded and the evaluation goes ahead. A look (`doubtful`), a pass and a not applicable verdict never refuse.
3. **The evaluation.** It runs once, and its reading is compared with the frozen baseline.
4. **Floors again, just before the merge.** When the wiki or the switch changed during the evaluation, the candidate is judged again as things stand. With the switch `on`, a failed verdict refuses it here too, and the refusal keeps the reading and the baseline. Its reason says the wiki or the switch changed.
5. **The ending.** The candidate is merged, or refused with its reason. Either way the pass ends it in the same run.

Two cases skip the evaluation:

- **No frozen baseline.** A pass judges the next waiting candidate and records the verdict. With the switch `on`, a failed floor refuses it; otherwise it waits. A source's submission still stops before it is published, as it did before.
- **Known not to merge.** A candidate that conflicts with the default branch, that the merge guard refuses or that shares no history with it ends refused at once, with or without a baseline. It has no merged result, so every floor reads `doubtful` and none refuses it.

A refusal is an answer, not an error. It is recorded once, by the gate. A refusal whose record was written before the candidate left its name is finished by the next pass, with the same reason, reading and baseline, and no evaluation. A refusal by a floor is finished only while a floor still refuses: once the wiki is mended or the switch is `off`, the candidate is judged and evaluated as any other. Mending a refused candidate and publishing it again makes a new commit, which is judged afresh. A `work` refusal is kept under `work/refused/<topic>/` and a `source` refusal under `loop/x/`, with every commit. Nothing prunes the first; the second keeps five for each topic (see [branch namespaces](self-improvement.md#branch-namespaces)).

A source that the gate takes up is merged or refused in the same pass, unless the vault cannot be written then. So
it does not hold up the candidates behind it, and is not paid for again on each pass. A refusal names one reason in `refusal_reason`:

| `refusal_reason` | What happened | `scalar` and `baseline_scalar` |
|---|---|---|
| `worse` | The reading is worse than the baseline. | the two numbers |
| `merge_guarded` | The merge guard refuses a file the source changes (see [Merges knotica refuses](#merges-knotica-refuses)). | `null` when known before the evaluation, which then does not run; the two numbers when found after it |
| `merge_conflicted` | The source conflicts with the default branch, or shares no history with it. | `null` when known before the evaluation, which then does not run; the two numbers when found after it |
| `evaluation_failed` | The evaluation ended with an error. | `null` |
| `floors_failed` | The switch is `on` and a floor failed. The refusal names every floor that failed, with its count. | `null` when refused before the evaluation; the two numbers when refused after it |
| `suggestion_not_approved` | No approved suggestion stands behind the source any more. This is looked up before the evaluation, which then does not run, and again before the merge. | `null`, or the two numbers when it was found before the merge |

The list is closed. A refusal stored before reasons were written has none, and reads `null`.

- **A refused source is kept whole** under `loop/x/<topic>/source-<id8>`, and can be re-opened with `fill
  action=source_ingest_open` while its suggestion is approved. A refusal by the floors is kept the same way. Five of
  a topic's refused sources are kept, and the one just refused is always one of them. A source refused only because
  its evaluation failed is kept without counting towards the five, and is never pruned while that is its reason. When the source was refused before and the new version does not contain the old one,
  the older one is first set aside as `source-<id8>.<sha12>`, and a name set aside always counts.
- **What a submission answers.** `source_ingest_submit` with `mode=apply` answers from its own pass, never from what
  an earlier one stored. A refusal is a result. A failed evaluation is a `GIT_ERROR` that says to re-open the source.
  The same reason stands in the `gate_outcome` that `suggestions_read` answers.
- **A pass ends only what it took up.** When another pass merged or refused the source during this one's evaluation,
  this one moves nothing, and a submission is a `GIT_ERROR` that says so. A version published again under the same
  name meanwhile waits for the next pass.
- **What a second submission does.** A stored refusal is answered again, flagged `cached`, without an evaluation, and only
  while nothing its verdict was decided from has changed. For a refusal by the floors those are the candidate, the wiki,
  the floors' rules and the switch. For a refusal as `worse` they are the source, the golden set, the baseline and the
  instrument. Reopening without a change does not alter this. After any other refusal, or once one of these changed, the
  gate judges the source afresh.
- **The evaluation's own files are no conflict.** When the metrics file and the evaluations' folder are among what
  collides, the source is merged without the evaluation's commit. If a page conflicts as well, the source is refused
  and the page is the one named.
- **After a conflict.** `source_ingest_open` brings the wiki's newer state into a source refused as
  `merge_conflicted`: the session's copy becomes the default branch's newest commit with the source merged into it, in
  one `source-refresh` commit. Where the two conflict in a page, the wiki's version of that page stands and the
  answer lists it in `pages_to_write_again`. Write those pages again before you submit: the source would otherwise land
  without what it said there. Opening again lists the ones still to write, those owed since an earlier conflict
  included. The refused version stays under `loop/x/`.
  - A listed path under `sources/` is a stored source the wiki already holds under that key. A stored source is never
    replaced, so store yours under another key; the path stays listed.
  - Nothing is brought in once something was committed in the copy since the refusal, when the source shares no history
    with the wiki, or after any other refusal: the source then starts from where it was.
  - If the merge fails, the answer is a `GIT_ERROR`, the copy stands as it was refused, and opening again retries. The
    same is answered when git would have to move one of the wiki's own files aside for the source's.
  - A merge in progress or an uncommitted change of yours in the copy is a `GIT_ERROR` too, and is left as it is. So is
    another folder where the copy belongs: move it away and open again.
  - A `source_ingest_submit` without an opening first submits the source as it was refused, so it conflicts again.
- **When a source waits instead.** It stays at `loop/c/`, unchanged, only while the vault cannot be written: the
  topic was switched off for an unattended pass, another writer holds the lock, the build is below the vault's writer
  floor, the checkout is off the default branch, or git failed for a cause knotica does not know. The next pass takes
  it up again.

**Changed answer.** A source that conflicts, or that the merge guard refuses, used to answer a `GIT_ERROR` and stay
pending. It now answers `refused` with its reason. A client that treated that error as "submit again" should read
`refusal_reason` instead.

**Upgrade the dashboard with the server.** A refusal can now hold no reading: `scalar` and `baseline_scalar` are
`null`. A dashboard page of an earlier release expects two numbers there and fails to show such a source.

## MCP resources and prompts

### Resources — 4 + 1

All resolve config fresh on every read (no restart needed after `/knotica:setup`); none mutate.

| URI | Mime type | Content |
|---|---|---|
| `knotica://schema/root` | `text/markdown` | Root constitution (vault `SCHEMA.md`). |
| `knotica://schema/topic/{topic}` | `text/markdown` | One topic's overlay; a placeholder note when there is none yet. |
| `knotica://schema/resolved/{topic}` | `text/markdown` | Effective merged schema (root ⊕ overlay) — what the operation prompts reference. |
| `knotica://index` | `text/markdown` | Global catalog (vault `index.md`). |
| `ui://knotica/dashboard` | `text/html;profile=mcp-app` | The MCP App dashboard — the same artifact `knotica mcp --http` serves at `GET /`. |

`log.md` is deliberately **not** exposed as a resource (append-only, unbounded).

### Prompts — 4

Static names (`prompts/list` needs zero vault access); bodies resolve lazily per `prompts/get`,
the same resolver `knotica prompt` and `read_protocol` use.

| Name | Args (all optional strings) | Purpose |
|---|---|---|
| `ingest` | `source`, `topic` | Fetch a source, place it by topic, write pages, offer to curate. |
| `query` | `question`, `topic` | Answer from the wiki with citations, offer to curate. |
| `lint` | `topic` | Mechanical checks + semantic schema review, reported by severity. |
| `curate` | `topic`, `verdict` | Save the last interaction as a curated example. |

## Plugin aliases

Every `/knotica:*` slash command in `commands/`, including `guillotine` — the one the previous
README omitted despite it being a full, shipped alias. They run the plugin's own build and need no `knotica` in the terminal. Arguments go by position, so quote one that holds spaces; `query`, `guillotine` and `note` take your words as you type them.

| Alias | Argument | Does |
|---|---|---|
| `/knotica:setup` | — | Interactive first-run wizard: scaffold a vault, wire the MCP server, pre-warm. |
| `/knotica:create` | `[name]` | Create + initialize a new knowledge base; switches to it. |
| `/knotica:use` | `[vault-name]` | Switch or inspect the active knowledge base; no arg reports status + lists configured vaults. |
| `/knotica:headless` | `[on\|off\|status]` | Enable, disable, or check server-side LLM mode (`query`, `compile`, the loop's evals — not the arena, which makes no model call). |
| `/knotica:ingest` | `<source-url> [topic] [vault]` | Fetch a source, place it by topic, write pages, log. `[vault]` is a configured vault's name; its default is none, and then every tool call serves the configured default vault ([what a vault given changes](#handing-off-to-a-vault)). |
| `/knotica:fill` | `<suggestion-id> [topic] [vault]` | Continue writing into an open candidate session — the Fill lane's ingest handoff dispatch target. `[vault]` as for `/knotica:ingest`: none by default, the configured default vault. |
| `/knotica:query` | `<question> [topic]` | Answer a question grounded in curated topic pages. |
| `/knotica:lint` | `[topic]` | Lint pages against the schema. |
| `/knotica:curate` | `[topic] [verdict]` | Curate the last interaction into compile-ready training signal. |
| `/knotica:note` | `<your note>` | Save a personal note, anchored to the passage that provoked it. Never scored. |
| `/knotica:status` | `[topic]` | Pages per topic, compile-ready count, lint state, unpushed commits. |
| `/knotica:doctor` | — | Run deterministic health checks; offer the real repair path on a dirty git row. |
| `/knotica:migrate` | `[topic]` | Preview a schema migration, then apply on confirmation. |
| `/knotica:loop` | `<topic>` | Run one self-improvement loop tick (observe → gate → heal). |
| `/knotica:begin` | `[topic] [vault]` | Begin a working session: the topic's bearings and the one recommended work item, with an offer to claim it. Reads first; claims only when the person chooses. `[vault]` as for `/knotica:ingest`. |
| `/knotica:end` | `[topic] [work-item] [vault]` | End a working session: a dry run first, then one journal entry in one commit, and the claim published to the gate or kept open as the person chooses. `[vault]` as for `/knotica:ingest`. |
| `/knotica:guillotine` | `<claim>` | Put a wiki claim on trial: find mentions, audit evidence, generate a dry-run retraction patch. |
| `/knotica:charter` | `[topic] [vault]` | Write a topic's charter and goal list with its owner: the client drafts, shows the dry-run, and applies only after the owner approves. Every principal field stays empty (the owner acts). `[vault]` as for `/knotica:ingest`: none by default, the configured default vault. |

## Who acted: trailers, the declaration and the human-touch metric

Every git commit knotica makes in a vault — a transaction's commit, a merge it makes, the vault's
first commit, on the live vault, on a clone of it and on a branch of it — ends with a block of
four git trailers naming who acted and the exact operation. The commit subject, the `log.md`
entry and the git author and committer are unchanged. History is the audit trail: `log.md` keeps
only the latest entry per page.

### The four trailers

The block is the last paragraph of the message, in this order, each key once:

| Key | Allowed values |
|---|---|
| `Knotica-Principal-Kind` | `human`, `agent`, `gate`, `policy` |
| `Knotica-Principal-Id` | 1-64 characters from letters, digits, `.`, `_`, `@`, `-`. `owner` for the default owner; `loop` for a scheduled loop pass |
| `Knotica-Surface` | `cli`, `mcp`, `dashboard`, `loop` |
| `Knotica-Operation` | one value from the closed, additive-only set below |

`Knotica-Operation` is each commit's exact operation. A value, once written into history, is never
renamed or removed. Each is either a person's **decision** or a **record** of what a run produced
or of vault upkeep:

- **Decisions**: `store-source`, `write-page`, `create-topic`, `curate-example`, `golden-freeze`,
  `golden-review`, `rebaseline`, `baseline-policy`, `band-adopt`, `canary-freeze`, `arena-promote`, `guillotine-verdict`,
  `note-capture`, `note-reanchor`, `note-detach`, `note-archive`, `gap-review`,
  `suggestion-review`, `autonomy`, `unattended-revert`, `goals-approve`, `hot-write`, `vault-charter-approve`, `floors-switch`, and the merges `compile-promote` and `loop-promote`.
- **Records**: `loop-state`, `quarantine-record`, `gate-outcome`, `merge-attribute`,
  `arena-state`, `compile-state`, `eval-record`, `metrics-record`, `baseline-probe`,
  `noise-record`, `canary-record`, `canary-noise-record`, `gap-record`, `suggestion-propose`, `seed-train`, `migrate`, `repair`, `goal-verdict`, `progress-append`, `catalog-build`, `floors-verdict`, the merges `gate-merge`,
  `observe-merge` and `source-refresh`, and the vault's first commit, `vault-init`.

A commit without a complete, valid block (every pre-existing commit, or one made by hand) reads as
`unknown`: it counts as unattributed and is never rewritten. An existing vault needs no migration.

### The declaration

Who acted is declared per call and lives only as long as that call; the server keeps nothing between
calls.

| Entry point | Parameters / flags | Default |
|---|---|---|
| Every published MCP tool but `home` | `principal_kind`, `principal_id`, `principal_surface` | `""` for each |
| Every CLI command | `--principal-kind KIND`, `--principal-id ID` | empty for each |
| The dashboard | none: it sets `principal_surface="dashboard"` on every call it makes | the owner, `human` / `owner` |
| A loop pass on its schedule | none: it is `policy` / `loop` on surface `loop`, never declared | — |

`home` takes no arguments and so declares nothing; it is `read`, and it is the owner's.

**Leave the declaration empty unless you were explicitly told to declare who is acting.** An empty
declaration records the owner, a person: `human`, id `owner`, and the surface the call came
through (`cli` for the CLI, `mcp` for an MCP call, `dashboard` for the dashboard). A client that
fills it in unprompted would record an owner-steered session as an agent's. A worker or script
acting on its own sets the kind to `agent` with an id.

Rules, checked once at the edge before any lock or git command:

- A kind needs an id, except `human`, whose id defaults to `owner`. An id without a kind is refused.
- `principal_surface` is `""` or `mcp` (both mean `mcp`), or `dashboard`; the dashboard sets it
  itself on every call. `cli` and `loop` are not declarable over MCP. The CLI's surface is always
  `cli`.
- A scheduled loop pass records `policy` / `loop` on surface `loop`, and a gate's verdict records
  kind `gate`; neither is declared by a caller.
- A refused declaration makes no commit. Over MCP it is an `INVALID_ARGUMENT` envelope naming the
  offending value; on the CLI it prints `knotica: <message>` to stderr and exits `2`. The same holds
  on every command and tool, including those that ignored the flags before the check existed, and a
  malformed declaration is never answered as `ACCESS_DENIED`.

> [!WARNING]
> **A local principal is self-declared, not authenticated.** Anyone who can run the CLI or call the
> MCP server can declare any principal, the dashboard's surface included. The trailers record what
> was declared, not who it was proven to be. A caller that declares `human` is granted every
> [capability class](#capability-classes), so the check guards against an honest agent's mistakes
> and is not a security boundary until principals are authenticated.

### The `human_touch` metric

`knotica status` (table and `--json`), `knotica status --nudge`, `knotica home`, and
`wiki_status` in its `summary` and `attention` views report **human touches per merged change** for
the whole vault. It is computed from the default branch's own git history in one read.

- A **change** is one commit on the default branch's first-parent line; a merge holds the commits it
  brought in, and each commit counts once.
- A change is **attributed** when its first-parent commit carries a complete, valid block, and
  **unattributed** otherwise.
- A **touch** is a commit in an attributed change whose recorded kind is `human` and whose recorded
  operation is a decision. The reader uses the recorded operation, never a commit title or a branch
  name.
- A floors verdict record is committed by the gate, so it is a change and never a touch. The ratio falls when verdicts
  land, though nobody did more or less. A switch change is a person's decision, so it is a touch.

The block, in `--json` and in both `wiki_status` views:

```json
"human_touch": {"state": "measured", "touches": 12, "attributed_changes": 9,
                "unattributed_changes": 40, "touches_per_change": 1.33}
```

`touches_per_change` is `touches / attributed_changes`, and `null` when no change is attributed
yet. When the history cannot be read, the block is `{"state": "unavailable", "reason": "..."}`: the
rest of the status and the inbox are still returned and `knotica home` still exits `0`.

The table, `--nudge` and `home` print one line from it:

```
Human touches per merged change: 1.33 (12 touches over 9 attributed changes; 40 unattributed)
Human touches per merged change: no change is attributed yet (40 unattributed)
Human touches per merged change: unavailable (history could not be read)
```

> [!NOTE]
> **The metric counts committed decisions, not conversation messages.** A long chat that ends in
> one stored source is one touch, and a chat that commits nothing is none. It also measures
> declarations, not people: an agent that declares itself `human` is counted as one (see the
> warning above).

## Unattended writes: the switch, the writer floor and the repair

An unattended write is a commit whose trailer block names the surface `loop`, or a commit with no complete trailer block: a commit made by hand, or by a build older than the trailers. Three mechanisms bound them: a switch per topic that only a person sets, a writer floor per vault below which no build writes, and two attention kinds with a repair for what got through. Nothing switches a topic off by itself. A signal never changes a topic's switch, and only a person's act does.

### The switch

Each topic's switch is `.knotica/autonomy.json` inside the topic's folder: `{"schema_version": 1, "state": "on"}` or `"off"`. A topic reads `on` only when that record exists, parses, holds `schema_version` 1 and holds `state` `on`. Every other reading is `off`, including an absent record, an unreadable one and a `state` this build does not know. The switch is read at the default branch's tip. Who switched a topic and when are the commit's own trailers and date; the record repeats neither.

Set it with either of these:

- `knotica improve loop --topic NAME --vault PATH --autonomy {on,off}`. `--vault` defaults to the configured default vault. The flag has no default state: without it no switch is made. It makes one `autonomy` commit recorded `human`, makes none when the topic already reads as asked, prints the topic's state in words and exits `0`.
- `loop` over MCP with `action=autonomy`, `topic`, `state` (`on` or `off`) and `vault`. It answers `{topic, autonomy, changed, commit_sha, message}`.

Both are of class `instrument`: a principal that is not a person (`agent`, `gate` or `policy`) is refused with `ACCESS_DENIED`, which is exit `6` on the command line. A stored record this build cannot read is refused with `RECORD_UNREADABLE`, a topic the vault does not hold with `TOPIC_NOT_FOUND`, and a vault whose writer floor is above this build with `WRITER_FLOOR`. A switch keeps the fields a newer build stored.

The switch governs three things:

- The loop daemon works, on each cycle, on every topic that reads `on` in every configured vault. The configured default vault chooses nothing, and a topic that reads `off` gets no tick.
- The watcher (`knotica improve loop --topic NAME` with no mode flag) ends at once with exit `1` when its topic reads `off`, before any heartbeat, clone or commit. It ends the same way at the top of any tick that finds the topic switched off.
- An unattended commit to a topic that reads `off` is refused where it is made, under the vault's lock, with `ACCESS_DENIED`. The refusal names the command that switches the topic on.

The one-call modes (`--once`, `--set-baseline`, `--rebaseline`, `--baseline-policy`, `--mark-observed` and `--adopt-band`) and a person's own writes are not held to the switch.

### The writer floor and the format level

Each vault records its writer floor in `.knotica/format.json` at its root: `{"writer_floor": n}`, committed. A build's format level is `FORMAT_LEVEL` in `src/knotica/core/format_level.py`, which is `1` in this release. A build below the floor refuses every write with `WRITER_FLOOR`, before it takes the lock or changes a byte, and still reads the vault and reports on it. A build at or above the floor is admitted, and a newer build's first write raises the floor to its own level in the same commit. A build that cannot read the format record refuses every write with `WRITER_FLOOR`.

The floor only rises, and no act of knotica lowers it. To run an older build on a vault, a person edits the record by hand, which leaves an unattributed commit.

A whole-file rewrite of a machine record keeps each field its writer does not know. A record that cannot be read is refused with `RECORD_UNREADABLE` and kept as it is.

### The two attention kinds

`instrument_changed` and `unattended_commits` join the attention rule of [signals](#signals) and show wherever attention does: the overview, Home and the command line's nudge. Both read only the vault's history. A vault whose history cannot be read raises neither.

- **`instrument_changed`** (`blocked`, lane `improve`) counts the parts of a topic's instrument that moved without a person's act. Its loop state's baseline, band or policy is compared with the reference loop state: the topic's `loop-state.json` at the newer of its newest person's instrument act and the oldest attributed commit of the default branch. A topic with no reference state raises no loop-state part. Its golden set and its canary folder each count when their newest change is not a person's instrument act on them.
- **`unattended_commits`** (`waiting`, lane `tend`) counts a topic's flagged commits. A flagged commit is an unpushed commit of the topic that either has no trailer block while an older commit of the default branch carries a valid one, or names the surface `loop` while the topic read `off` at that commit. A person's `unattended-revert` newer than the commit clears it for the whole vault.

### Restart on a code change

The loop daemon and the watcher take a fingerprint of the installed package when they start: the path, size and modification time of each source file, never its contents. Between cycles, never inside a pass, they read it again. When the same changed fingerprint is read at two cycles in a row, the process ends with status `75` (`CODE_CHANGED_EXIT_STATUS`), so that no pass runs on code the vault may no longer accept. The service manager starts a daemon again; a person starts a watcher again.

### Which build a server holds

A running server keeps the code it loaded when its process started. A release, an upgrade in place or a checkout that moves on changes what is installed and leaves a running server as it was, until it is restarted (in Claude Code, reconnect it through `/mcp`). Every server says which build it holds, in three places. All three give the version the installation named when the process started and never read it again, so a server that was not restarted since an upgrade still names the old version.

- **The handshake.** `serverInfo.version` in the answer to `initialize` is knotica's version.
- **`vault action=status`.** Its answer holds `server`: `version` (text; `unknown` when the package runs from a bare source tree with no installed metadata) and `started_at` (when the process started: ISO 8601, UTC, to the second).
- **Every tool result.** The result's protocol metadata (`_meta`) holds the same two fields under the key `knotica/server`, on a success and on a refusal alike. It is beside the payload, never in it: no answer's shape changes, and a client that shows its model only a result's content shows it none of this. The dashboard reads the version it shows from here.

The version alone does not tell two builds of one checkout apart: a development checkout keeps its version between releases. There, compare `started_at` with the time of the merge you expect.

### The repair

`knotica tend doctor unattended` prints the repair's plan for a vault. Its flags are `--vault NAME` (default: the configured default vault), `--json` (default off, a table) and `--apply PLAN_ID` (default none: the plan is printed). Over MCP, `vault_health` with `action=unattended` answers the plan when `plan_id` is absent (its default, `""`). The preview reads the vault, writes nothing, takes no lock, and any caller may read it.

The apply is a person's act (class `instrument`) and is refused to every other principal. It takes the vault's lock, computes the plan again, and refuses with nothing done when the plan's id differs from the one shown. Its actions run in the plan's order, each recorded as the person's and each all or nothing. The first action that fails stops the apply, and the actions already made stay made.

The plan's answer holds `scenario`, `plan_id`, `commits` (each with `sha`, `author`, `topics` and `flagged`), `actions` (each with its `kind` and arguments), `left` (each with `topic`, `kind` and `fix`), `bundle` when an undo would write one (its path relative to the vault's root) and `done` on an apply (the actions completed). The `plan_id` is a digest of the plan's head, its upstream, its scenario and its actions.

The first scenario whose condition holds is the plan:

| `scenario` | Holds when | Actions |
|---|---|---|
| `blocked_dirty` | the work tree is not clean: uncommitted changes to tracked files, a merge in progress, an untracked file where the repair would write, or a checkout off the default branch | none: nothing is done |
| `blocked_runner` | a loop runner reads alive on a topic that reads `off` | none: nothing is done |
| `undo` | every flagged commit lies in the tip run | `bundle`, `move_branch`, `switch_off`, `restore_band`, `restore_policy` |
| `revert` | a flagged commit lies outside the tip run | `switch_off`, `revert`, `restore_band`, `restore_policy` |
| `restore` | a topic's loop state at the head differs from its reference in a field the repair restores | `switch_off`, `restore_band`, `restore_policy` |
| `nothing` | none of the above | none |

The tip run is the unattended, unpushed commits at the tip of the default branch, read along first parents down to the newest attended commit or the upstream's commit.

The actions:

- `switch_off`: a person's `autonomy` commit that switches the topic off.
- `bundle`: writes a git bundle of the tip run into the vault's git directory, reads it back with git, and stops with nothing moved when it does not verify.
- `move_branch`: moves the default branch back to the base of the tip run. It makes no commit and pushes nothing, and it runs only when every commit of the range is unattended and unpushed. It is the one write that makes no commit; fetching the bundle restores the old head.
- `revert`: makes one `unattended-revert` commit. Each path the flagged commits changed goes back to its content at the parent of the oldest flagged commit that changed that path (each path has its own base), and is removed when it did not exist there. A path that an attended commit, or a commit another machine pushed, also changed, and that the restored content's history does not hold (a later commit, or one a merge brought in), is kept as it stands and listed in `left` under `paths`. A path whose text cannot be written back byte for byte (it is not UTF-8 text, it has CRLF line endings, or a secret scrub would change it) stays as the flagged commit left it, under `unrestorable_paths`. The log and eight kinds of record are never restored: the loop state, the golden set, the golden review, the canary, the autonomy record, the floors' switch, the format record and the records of candidates' verdicts. A revert never touches an attended commit.
- `restore_band`: puts the topic's band back from its own records, as the person's `band-adopt` does.
- `restore_policy`: puts back the baseline policy the reference state records, as the person's `baseline-policy` does.

The `left` kinds say what the plan does not do: `golden_set` and `canary` (only a person's freeze sets them again, and `fix` names the command), `band` (it cannot be restored from its own records), `paths` (an attended commit, or a commit another machine pushed, changed the path and a revert would undo that change, so the path is kept as it stands), `unrestorable_paths` (a revert cannot write the path back as text without changing its bytes), and `work_tree` and `runner` (the two blocked scenarios).

### Limits

- The switch has two states. Only a person's act moves a topic between them.
- Detection reads unpushed commits only. A commit a person pushes, or a watcher pushes with `--push`, is no longer counted. `instrument_changed` reads the head and has no such limit.
- A commit made by hand has no trailer block. It is flagged while unpushed, and an undo lists it among the commits it removes. Push it first to keep it.
- A commit that touches only files at the vault's root is counted on no topic.
- A baseline that an unattended commit changes together with its run count, on a topic with no band in use, raises no row. The record cannot tell that change from a legitimate one, such as a first observation, a raise under `best` or a re-freeze.
- The repair never undoes or reverts an attended commit, never undoes a pushed commit, and never restores a golden set or a canary from history. A merge whose second parent reaches a commit outside the unpushed set is not undone; the plan reverts instead.
- A revert never restores the autonomy record, the floors' switch, the format record or the golden review. The band and the baseline come back only through the person's acts that set them.
- Builds older than this release read neither the switch, the floor nor the fingerprint, so a process running one is not stopped by any of this. Against it the remedies are the detection, the repair, and a person's reload of the daemon.
- The MCP server's and the dashboard server's own processes keep the code they started with.
- A fingerprint change that leaves the package unable to import makes the service manager restart the daemon at its own pace (about every 10 seconds under launchd). Each restart makes no commit, and its runners read as not alive. Touching a source file without changing it restarts the daemon once.
- A principal is self-declared, as for every act on this page.

## The overview: every configured vault in one read

`vault` with `action="overview"` (MCP) and `knotica overview` (command line) give one answer: every
vault this machine's `config.toml` names, each with its topics' scores, bands and trends, when it was
last touched and by what kind of author, and what needs attention. It is one call with nothing to
page through, and it reads this machine's configuration only: a vault on another machine, a hosted
vault and a vault not configured here are not listed. Both units are class `read`, so every kind of
principal may call them under the [shipped policy](#shipped-policy); their census rows are
`vault.overview` and `cli: overview`.

**What a call never does.** It makes no commit, moves no ref, creates, changes or deletes no file in
any vault, leaves `config.toml` byte for byte as it was (the configured default included: moving it
is `vault action=use`, class `admin`, never the overview), starts no clone, loop, evaluation or
daemon, writes nothing under the temporary directory or the home directory, makes no request to a
model, takes no vault's lock and waits on none, bills nothing and keeps nothing: every answer is
computed at the call from `config.toml` and the vaults, so a new commit or evaluation shows at the
next call. Nothing in the loop reads it. The opt-in dispatch telemetry (`KNOTICA_TELEMETRY_DIR`,
[off by default](configuration.md)) records a call over MCP as it does every tool call.

### Calling it

| Surface | Call | Arguments (default) |
|---|---|---|
| MCP | `vault` with `action="overview"` | `action` is the only argument it reads. `name` (`""`), `path` (`""`), `make_default` (`False`) and `topic` (`""`) are ignored, and there is no `vault` argument: the call names every vault itself. The principal's declaration, `principal_kind`, `principal_id` and `principal_surface` (each `""`), applies as on every tool. |
| Command line | `knotica overview [--json]` | `--json` off, which prints a table. The six flags common to every command keep their [defaults](#flags-common-to-every-top-level-subcommand): `--quiet` off, `--verbose` off, `--no-color` off, `--no-input` off, `--principal-kind` and `--principal-id` empty. The command takes no `--vault`. |

`--json` prints the object the MCP call answers (the success envelope carries no `warnings`),
`indent=2`, as the only bytes on standard output; parsed, the two are equal. The table is read off
that same object, so the two surfaces cannot disagree.

### The answer

`{"vaults": [...]}`: one entry for each vault `vault action=list` lists, in its order (sorted by
name). Nothing in the answer totals, averages or ranks the scores, signals or activity of two vaults
or of two topics.

**A vault entry.**

| Field | Value |
|---|---|
| `name` | The vault's name in `config.toml`. |
| `default` | `true` for the one vault `default_vault` names, `false` for every other; `false` for all when `default_vault` names no configured vault. |
| `managed` | How the vault relates to the catalog: `connected`, `stale` or `standalone` for a knowledge vault, and `catalog` for the catalog's own row; derived at each call and never stored or configured. `managed_reason` is present only when `standalone`, one of five values listed in [the catalog's section](#overview-how-each-vault-stands-with-the-catalog). The set is closed and a later release adds a value; a reader shows a value it does not know as it is. |
| `status` | `read` or `unavailable`. |
| `reason` | Only when `unavailable`: one of the five values below. |
| `last_activity` | Only when `read`: [when the vault was last touched](#last-activity). |
| `attention` | Only when `read`: `{blocked, waiting, running}`, the number of its topics' signal rows of each urgency (see [signals](#signals)). |
| `topics` | Only when `read`: one row for each topic, `[]` for a vault with none. |

An `unavailable` vault holds exactly `name`, `default`, `managed`, `status` and `reason`, and the
other vaults are read all the same. Its `reason` is the first of these that applies:

| `reason` | The vault |
|---|---|
| `no_path` | Its table under `[vaults]` names no path. |
| `missing` | Its path does not exist or is not a folder. |
| `not_git` | Its folder holds no `.git`. |
| `not_vault` | Its folder holds no `SCHEMA.md` at its root that is a file. |
| `unreadable` | The operating system failed while making those checks or while listing the vault's root. |

The answer holds no path of the machine and no text of an error: every reason is a value of a closed
set, and the failure itself goes to the server's log.

**A topic row.** Topics are listed as every status view lists them (a folder at the vault's root
that is not hidden and not a [reserved name](#reserved-top-level-names)), in that list's order and
spelled as the vault's filesystem returns them. A row that was read holds `name`, `status` `read`,
`autonomy`, `score`, `band`, `trend`, `last_activity`, `signals`, `goals` and `work_in_flight`, and nothing of the topic's canary but its
`canary_alarm` row among `signals`. A topic that could not be read holds `name`, `status`
`unavailable` and `reason` `unreadable`, and no other field.

| Field | Value |
|---|---|
| `autonomy` | `on` or `off`: the topic's switch as its `autonomy.json` reads at the default branch's tip. Every reading that is not `on` is `off`: an absent record, an unreadable one, and a `state` this build does not know. See [unattended writes](#unattended-writes-the-switch-the-writer-floor-and-the-repair). |
| `score` | `{scalar, generation, timestamp, harness_version}` of the newest evaluation record, or `null` when the topic has none. `null` is never `0`. |
| `band` | The [`band` object](#the-scalar-with-its-band) `improve action=metrics_read` answers for the same topic, field for field; its `state` is `in_use` exactly when a band is in use. |
| `trend` | `{direction}` with `rising`, `falling` or `level`; or `{direction: "unknown", reason}` with one of four reasons. |
| `floors` | `{switch, verdicts}`, read as [the floors' verdicts](#the-floors-verdicts-improve-floors) show it: the switch's state, and the counts of the recorded verdicts or `{state: "unreadable", reason}`. |
| `last_activity` | [When the topic was last touched](#last-activity). |
| `signals` | The [rows](#signals) that hold of the topic, `[]` for none. |
| `goals` | The topic's pass rate, as the read of a topic's goals answers it, and as every row of a `wiki_status` summary answers it: `{state: "absent"}` (no charter and no goals record), `{state: "none_approved"}` (a charter is set and no goal is current), `{state: "counted", passing, total}` (`total` the current goals, `passing` those whose last check passes, `0 of N` after an approval and before any check) or `{state: "unreadable", reason}` with `reason` `malformed` or `read_failed`. A record that cannot be read is this field's state and never makes the topic a hole: every other field of the row is read as if the record were absent. It is not a signal, and nothing in the answer totals, averages or ranks pass rates of two topics or two vaults. |
| `work_in_flight` | The topic's session work in flight, counted from the vault's branches: `{open_claims, awaiting_gate, awaiting_rework}`, three integers, each `0` when there is none: its open claims, its published work awaiting the gate and its refused work awaiting rework, equal to the totals `begin` answers for the topic (see [Working sessions](#working-sessions-begin-claim-and-end)). The branches are read once for all of a vault's topics, so the read costs the same for two topics as for twenty. `null` when the vault's branches could not be read: the three numbers are then not known, never zero, and every other field of the row is read as it would be. It is not a signal. |

#### How each value is decided

**Score.** The newest evaluation record is the record of the topic's `metrics.jsonl` with the
highest `generation` among those that are evaluations: a `harness_version` that is none of
`naive-cold-start`, `lexical-cold-start`, `lexical-cold-start-train` and `retrieval-cold-start` (a
baseline probe's fixed `0.0` is never a score), an `n_examples` above zero and a finite scalar. A
malformed line of the history is skipped, as `metrics_read` skips it, and makes no hole. The score is
never a reading of the topic's canary. Each score is on its topic's own golden set: two scores are
never comparable, and the answer never ranks them.

**Trend.** The newest evaluation record against the one before it by `generation`. The `direction` is
`unknown`, with the first of these reasons that applies:

| `reason` | The topic |
|---|---|
| `no_record` | Has no evaluation record. |
| `one_record` | Has exactly one. |
| `not_comparable` | Has two that are not two readings of one thing: they carry different `harness_version`s, or the `manifest.json` under `<topic>/.knotica/eval-runs/gen-<generation>/` of either generation is missing, unreadable, malformed, reached through a link or names no `dataset_sha256`, or the two digests differ. |
| `no_band` | Has no band in use (none, or a `stale` band, which is not applied), or the band in use was measured under another `harness_version` than the two records'. |

Otherwise there is no `reason` and the `direction` is `rising` when the newest scalar minus the
previous one is above the margin, `falling` when it is below the margin's negative, and `level`
otherwise, a difference exactly on the margin being `level`. The margin is the band's `alarm`
multiple times its `spread` times the square root of two (one run on each side), the rule every
comparison of a scalar with its reference uses: a band of spread `0.003` and `alarm` multiple `3`
gives a margin of `0.0127`. A change inside the noise is therefore never a trend, a real change
smaller than the margin reads `level`, and a topic with no band in use reads `unknown` (`no_band`)
until a person [puts one into use](#putting-the-measurements-into-use-improve-loop---adopt-band). The
band is applied to two records scored on one golden set, which may be an older set than the one the
band was measured on.

#### Last activity

A vault's `last_activity`, and each topic's, is `{status: "read", human, agent, gate, policy,
unattributed}`, or `{status: "unavailable"}` and no time.

- Each of `human`, `agent`, `gate` and `policy` is the time of the newest commit reachable from the
  vault's default branch whose trailer block names that [principal kind](#the-four-trailers);
  `unattributed` is the newest commit with no complete trailer block (all history written before
  commits carried one, and any commit made by hand without one, so who made it is not known). A kind
  with no such commit is `null`.
- A time is the commit's committer date in UTC, `YYYY-MM-DDTHH:MM:SSZ`, and "newest" is the greatest
  date, not the last commit on the branch. A commit made on a machine with a wrong clock shows that
  clock's time.
- A topic counts only the commits whose change touches a path below its folder; a merge's change is
  taken against its first parent, and the merged branch's own commits count too.
- Only the default branch's history counts. Candidate branches, the loop's clones, uncommitted edits
  and branches not merged are not activity.
- It is `unavailable` when the vault's history cannot be read (its default branch cannot be found,
  or git fails or times out), for the vault and for every topic of it; the rest of the entry is read
  all the same.
- A person's or an agent's commit is activity; a gate's or the loop's is the system keeping itself in
  order, so a vault nobody touched does not look active.

#### Signals

A row of `signals` is `{kind, urgency, lane, count}`. The kinds are a closed set, each with one
urgency and one lane, and the rows a topic raises come in this order:

| `kind` | `urgency` | `lane` | Holds when | `count` |
|---|---|---|---|---|
| `refused_rework` | `blocked` | `fill` | the topic's suggestions hold `refused_awaiting_rework` above zero | that number |
| `pending_suggestions` | `waiting` | `fill` | they hold `pending` above zero | that number |
| `gaps_awaiting_discovery` | `waiting` | `fill` | its gaps hold `open_total` above zero and its suggestions a `total` of zero | the open gaps |
| `gaps_answered_in_vault` | `waiting` | `fill` | its gaps hold `answered_in_vault` above zero | that number |
| `arena_aborted` | `blocked` | `improve` | the last stage of its arena is `aborted` | `1` |
| `baseline_unreachable` | `blocked` | `improve` | its gate's `baseline_unreachable` finding is present | `1` |
| `canary_alarm` | `waiting` | `improve` | the `alarm` of its `canary` object is `fired` | `1` |
| `compile_ready` | `waiting` | `improve` | it is compile-ready | `1` |
| `runner_active` | `running` | `improve` | its runner is `alive`, read from the runner's heartbeat | `1` |
| `instrument_changed` | `blocked` | `improve` | a baseline, band or policy field of the topic's loop state differs from its reference state, or its golden set or canary folder changed in a commit that is not a person's instrument act on it | the number of drifted parts |
| `unattended_commits` | `waiting` | `tend` | the topic has a flagged commit: an unpushed commit with no trailer block after an attributed history, or an unpushed `loop` commit made while the topic read `off` at that commit | the flagged commits |

This is the rule the Home lane applies, moved unchanged, so `home`, `knotica home` and the overview
cannot disagree, with its known false negative: open gaps beside one old suggestion raise no
`gaps_awaiting_discovery` row. The canary's alarm is a signal exactly as the `canary` object says: it
fires and stays fired as that object says, and the overview neither decides it again nor reads the
canary's files. A vault's `attention` counts rows, not their `count`. A vault or a topic needs
attention exactly when it holds a `blocked` or a `waiting` row; `running` alone is not a need. The age
of the last lint, drift and the human-touch metric are not signals.

#### Holes

- **A vault** that cannot be read is an `unavailable` entry (above) and hides no other.
- **A topic** is a hole, `unreadable`, when the operating system or git fails reading one of its
  records (a git process past its timeout included), a record's text does not decode, a record's
  reader refuses it, or its folder cannot be listed; its sibling topics and its vault are read all the
  same. One reader's failure on a record makes the whole topic a hole. Any other exception is a
  defect and fails the call.

### The command's table

`knotica overview` prints a title, a header, then for each vault one line and one line for each of
its topics, as its [row](#subcommands) describes. Every state is a word and colour carries none;
no line passes 80 columns. A vault that could not be read is `unavailable (<reason>)` and so is a
topic; a read vault with no topic shows `(no topics)`. A vault's newest activity is the newer of its
`human` and `agent` times, as `person 3d ago` or `agent 2h ago` (minutes, hours or days, its date
once past 30 days, `none yet` when it has neither, `unreadable` when its history is `unavailable`);
`gate`, `policy` and `unattributed` times are in `--json`. A topic's score is to four decimals, with
`±` and the band's `spread` where its band is `in_use` and `-` with no score; its trend is the
`direction`, with the `reason` in parentheses when it is `unknown`. Under a topic with signals one
`needs:` line names their kinds, continued on further lines at the same indent, between two kinds and
never inside one. A topic's goals follow its trend (`goals k of N passing`, `no goals`, `no approved goals`, `goals unreadable`; a state this build does not know is printed as itself, spaced), on a line of their own at the `needs:` indent when the topic's line would pass 80 columns. A topic with session work in flight has one more line at that indent, before `needs:`: `in flight: N claimed, N at the gate, N refused`, all three counts named. The line is not printed when all three are zero, nor when the vault's branches could not be read. The footer repeats that each score is on its topic's own golden set.

### When nothing is configured

The overview refuses only when no vault is configured, and the refusal names which case it is. Over
MCP it is the `NOT_CONFIGURED` error with its `cause` ([the error envelope](#error-envelope) holds the
field's shape); the command exits `3` with nothing on standard output and, on standard error:

| `cause` | The configuration | `knotica overview` prints on standard error |
|---|---|---|
| `no_file` | has no file at `$KNOTICA_CONFIG` or the default location | the [shared unconfigured message](#exit-codes), alone |
| `unreadable_file` | has a file the process cannot read | `Config file <path> could not be read (<error>).`, then `To fix:` and the fix every `NOT_CONFIGURED` carries |
| `invalid_file` | has a file that is not valid TOML | `Config file <path> is not valid TOML (<error>).`, then the same `To fix:` line |
| `no_vault` | has a file that names no vault | `Config file <path> names no vault.`, then the same `To fix:` line |

A surface chooses its words from the `cause`, never from the message. A vault that is configured but
cannot be read is never this refusal: it is an entry of the answer, and the command exits `0`.
The other exit statuses are the shared ones: `0` once it answered, holes included, and `2` for a bad
flag. `6` cannot occur under the shipped policy, which grants `read` to every kind of principal.

### Handing off to a vault

`knotica prompt <operation> --vault NAME` renders the named configured vault's operation prompt; its
default is the configured default vault, and a name that does not resolve is named on standard error
with exit `3` (see its [row](#subcommands)). The handoff commands `/knotica:ingest <source-url>
[topic] [vault]` and `/knotica:fill <suggestion-id> [topic] [vault]` take the same name as `[vault]`:
with none (the default) they pass no vault, and every tool call serves the configured default vault.
With one, they pass `vault=<name>` on every knotica tool call that takes a `vault` (all but
`read_protocol`, which serves the default vault's protocol only) and read that vault's protocol with
`knotica prompt ingest --vault <name>`.

### Limits

- **Not one snapshot.** Vaults are read one after another, never as of one moment. A commit made while
  a call reads (by the loop, an agent or a person) can leave one entry's fields from before it and
  others from after; the next read shows the later state.
- **Same-named topics are two rows.** Two vaults holding a topic of the same name answer two rows,
  each under its own vault, never merged.
- **A topic's name is the filesystem's.** On a filesystem that keeps a name in another Unicode form
  than git holds (macOS can), the topic's `last_activity`, asked of git under that spelling, can read
  `null` though commits exist.
- **A score is one evaluation on its own golden set.** Scores of two topics are never comparable, and
  the trend compares two single evaluations: it reads `level` for a real change smaller than the
  margin and `unknown` on a topic with no band in use.
- **The cost of attention grows with a topic's canary.** Reading what needs attention takes 12 store
  reads for a topic with no canary, 29 for one with a band in use, and one more for each look after
  the first, for every topic of every vault at every call. The answer is not paginated and grows with
  the vaults and topics. knotica states no time bound that holds at every size; what was measured is
  in `.ai-state/measurements/CONTROL_CENTER.md`: on three vaults holding four topics, a call takes
  about half a second in a server that has read them, and the first call of a session took up to
  two seconds; on a fixture of 20 vaults of 20 topics, about six seconds.
- **Text that cannot be encoded as UTF-8** (a folder name holding bytes that are not UTF-8, on Linux)
  is shown as its escape written out, as every tool's answer is. The command prints in standard
  output's own encoding and fails at the print on an output that cannot take a character, as every
  knotica command does.
- **A call that names an unreadable vault itself still fails.** `vault action=overview`, `list` and
  `status` survive a vault that cannot be read; any other call that names it fails with the operating
  system's error. A vault holding a topic folder the process may not list is answered by the overview,
  that topic a hole, while `wiki_status` on that vault still fails.
- **The dashboard's view can be 10 seconds old.** The dashboard reads the overview again 10 seconds
  after each read settles, and marks the configured default as of its last read; the command and the
  tool read at the call. Its make-default control calls `vault action=use` (see [dashboard](dashboard.md)).

## Working sessions: `begin`, `claim` and `end`

A working session has three acts. `begin` reads a topic's bearings and recommends one work item, and writes nothing. `claim` takes a work item as a branch that the session writes on, with a copy of the vault of its own. `end` appends the session's one journal entry and publishes the claim to the gate, or keeps it open for a later session.

This section is the reference: every argument, answer, list and refusal. For how a session uses the three acts from start to finish, read [Working sessions](session-protocol.md).

Each act has two forms, and both call the same function in `knotica.core.session`:

- the `session` tool of the `improve` lane, called as `improve action=session session_action=begin`, `claim` or `end`;
- the command line: `knotica improve session` for `begin`, and `knotica improve session claim` and `knotica improve session end` for the other two.

The plugin commands `/knotica:begin` and `/knotica:end` wrap these forms (see [Plugin aliases](#plugin-aliases)).

### The six units

| Unit | Tool form and command line | Class | What it writes |
|---|---|---|---|
| `begin` | `improve action=session session_action=begin`; `knotica improve session` | `read` | nothing |
| `claim` | `improve action=session session_action=claim`; `knotica improve session claim` | `write` | with `mode=apply` or `--apply`: a branch and a copy of the vault, no commit. A dry run writes nothing. |
| `end` | `improve action=session session_action=end`; `knotica improve session end` | `write` | with `mode=apply` or `--apply`: one journal commit on the default branch, and the claim's branch moved or removed. A dry run writes nothing. |

### Arguments of the tool form

The tool is one `session` call. Its arguments and their defaults:

| Argument | Default | Meaning |
|---|---|---|
| `action` | required | `begin`, `claim` or `end`. Case and surrounding spaces are ignored. Any other value is `INVALID_ARGUMENT`. |
| `topic` | required | The topic's directory name under the vault root. |
| `work_item` | `""` (names none) | The item. `claim` requires it. `end` uses it to find the item's open claim. A name is 1 to 64 letters, digits, `.`, `_`, `/` or `-`, and a name a branch cannot carry is refused. A goal's or gap's id names that goal or gap. |
| `entry_title` | `""` | `end` only. One line of 1 to 100 characters, required by `end`. |
| `entry_body` | `""` | `end` only. 1 to 2,048 bytes of UTF-8 with no line that starts like an entry's heading (`## ` and a date), required by `end`. |
| `claim_outcome` | `""` (none) | `end` only. `publish` hands the claim's commits to the gate, or removes the claim when it holds none. `keep_open` leaves the claim as it is for a later session. Required when `work_item` has an open claim, and refused when it has none. No outcome is ever chosen for you. Any other value is `INVALID_ARGUMENT`. |
| `mode` | `dry-run` | `claim` and `end`. `dry-run` answers what would happen and writes nothing. `apply` does it. `begin` ignores it. |
| `vault` | `""` (the configured default vault) | A configured vault's name. |
| `principal_kind` | `""` (the owner) | `human`, `agent`, `gate` or `policy`. `agent`, `gate` and `policy` need `principal_id`. An empty value records the owner, a person. `claim` makes no commit and reads no principal. |
| `principal_id` | `""` | The principal's id. `human` defaults to `owner`. |
| `principal_surface` | `""` (`mcp`) | `mcp` or `dashboard`. Any other value is `INVALID_ARGUMENT`. |

### Flags of the command line

| Flag | Default | Used by | Meaning |
|---|---|---|---|
| `--topic NAME` | required | all three | The topic. |
| `--vault NAME` | the configured default vault | all three | A configured vault's name. |
| `--json` | off (the text) | all three | Print the one JSON document of the tool's answer on standard output. |
| `--principal-kind KIND` | empty (the owner) | all three | `human`, `agent`, `gate` or `policy`. |
| `--principal-id ID` | empty | all three | Needed with `agent`, `gate` or `policy`. |
| `--work-item NAME` | required for `claim`; none for `end` | `claim`, `end` | The same name rules as the tool form. |
| `--apply` | off (a preview that writes nothing) | `claim`, `end` | Make the claim, or append the entry and end the claim. |
| `--entry-title TEXT` | required | `end` | One line. |
| `--entry-body TEXT` | required | `end` | The entry's body. |
| `--claim-outcome {publish,keep_open}` | none | `end` | The same meaning as the tool's `claim_outcome`. Any other spelling is a usage error (exit `2`). |

The shared flags of every subcommand (`--quiet`, `--verbose`, `--no-color`, `--no-input`) apply as they do elsewhere (see [Flags common to every top-level subcommand](#flags-common-to-every-top-level-subcommand)). A declared principal on the command line records the surface `cli`; on the tool it records `mcp`, or `dashboard` when declared so. An undeclared call records the owner, `human` with id `owner`.

### Answer of `begin`

`begin` answers one object, with no `next_stage` block, and it is the same object on the tool and under `--json`:

- `topic`, the topic's name as the vault holds it.
- `recommendation`: `kind`, `judged_for` (the caller's principal kind) and `why` (one line). The kinds and their further fields:
  - `open_claim`: `work_item` and `candidate`, the claim's branch.
  - `check`: `check`, the id of a failing health check the caller may clear.
  - `goal`: `work_item`, `question` and `must_cite`.
  - `gap`: `work_item`, `origin` and `question`.
  - `nothing`: no further field.
- `bearings`, with eight entries:
  - `work_in_flight`: `state` is `present` or `unreadable` (with `reason`). When present it holds `open_claims`, `awaiting_gate` and `awaiting_rework`, each `{total_count, has_more, items}` with at most 20 items. An open claim's item has `work_item`, `candidate`, `commits`, `holder` (`{kind, id}`, or `null` when git shows none) and `last_commit_at` (`null` when it holds no commit). An awaiting-gate item has `work_item`, `branch` and `last_commit_at`. An awaiting-rework item has the same fields and `reason`, which is `refused` or `evaluation_failed`. Either awaiting item carries `floors_verdict` when the floors have a verdict on its candidate; an awaiting-rework item also says its `refusal_reason`, and the [verdict records](#the-floors-verdict-records) say what the floors found.
  - `health`: `state` is `checked` (with `failing` and `checks`, the twelve results in order) or `unreadable` (with `reason`). A check is `{check, state: "ok"}`, or `{check, state: "failing", cleared_by, message, fix}` with `count` and `paths` where the check counts or names files. `cleared_by` is `anyone` or `human`.
  - `goals`: `state` is `absent` (with `note`), `none_approved` (with `note`), `unreadable` (with `reason`), or `counted` with `passing`, `total`, `failing`, `items` (the first ten failing goals: `id`, `rank`, `question`, `checks_run`, `last_check` as `{verdict, at}` or `null`) and `has_more`.
  - `gaps`: `state` is `absent` (every count `0`, no items), `unreadable` (with `reason`, `malformed` or `read_failed`), or `present` with `measured`, `reported`, `retracted`, `open_total`, `answered_in_vault`, `items` (the first ten open gaps: `gap_id`, `origin`, `question`, `detected_at`) and `has_more`.
  - `hot`: the topic's hot layer, as the `hot` read answers it.
  - `progress`: the topic's last five journal entries, as the `progress` read answers them.
  - `commits`: `state` is `present` (with `has_more` and `items`, the ten newest commits that change a page, source or record of the topic: `commit`, `at`, `subject`, `principal`) or `unreadable` (with `reason`). It carries no total.
  - `budget`: `state` `not_tracked`, a `note`, and `ceilings` holding one `evaluation_run` entry with `max_tokens` (5,000,000) and `max_usd` (10.0). No session or daily budget is tracked.

`begin` writes nothing and reads no clock.

### Answer of `claim`

`claim` answers `topic`, `mode`, `work_item`, `candidate`, `base_commit`, `restored_from` and `notes`:

- `candidate` is the claim's branch, `work/claim/<topic>/<item>`. It is the handle that `write_page`, `store_source` and `read_page` take.
- `base_commit` is the commit the claim starts from. It is the default branch's tip, or the tip of the item's newest refused or failed work when that work awaits rework.
- `restored_from` is the branch of that refused or failed work, or `null` when the claim starts from the default tip.
- `notes` holds one `{note: "awaiting_gate", branch, message}` for each published branch of the item that still awaits the gate. Such a claim starts from the default tip, not from published work.
- `copy` is the absolute path of the claim's own copy of the vault. It appears only with `apply`. The copy lies at `.knotica/worktrees/<topic>/claim-<16 hex digits>`, where the digits are the first sixteen of the SHA-256 of the item's name, case folded.

With `--json`, `claim` adds the lane's `next_stage` block, as the tool does.

### Answer of `end`

`end` answers `topic`, `mode`, `unclean`, `entry`, `committed`, `commit`, `claim` and `notes`:

- `unclean` lists each condition that holds, in the order of the [unclean exit](#the-unclean-exit) list. Each entry has `condition`, `message` and `fix`, and `count` and `paths` where the condition names files. `count` is the whole number of files and `paths` lists the first ten.
- `entry` has `id`, `at`, `principal` (`{kind, id, surface}`), `title`, `work_item` and `body`. The dry run shows the entry it would append.
- `committed` is `false` and `commit` is `null` for a dry run. With `apply`, `commit` is the entry's one commit.
- `claim` is `{result: "none"}` when the named item has no open claim. Otherwise `result` is `kept_open` or `published` or `removed`, with `work_item`, `candidate` and `commits`. A `published` claim also names `published_branch`, `loop/c/<topic>/work-<item>.<sha12>`, where `sha12` is the first twelve characters of the claim's tip. A `removed` claim, one holding no commit that `publish` ends, reads `commits: 0`.
- `notes` lists the notes of the kept-open case, each `{note, message, fix, count, paths}`. It is empty for a publish.
- `warnings` appears only when the entry's text had a secret redacted, as the `SECRET_SCRUBBED` warning. It is absent otherwise.

With `--json`, `end` adds the lane's `next_stage` block, as the tool does. The text form prints a note on standard error, never on the document's stream.

### Handles on a claim

`write_page`, `store_source` and `read_page` take a claim's `candidate` as the handle. A write commits on the claim's branch, from its copy, with one commit per write, and leaves the default branch where it was. `read_page` reads the page as it stands on the claim. A handle is an open claim's branch or an open ingest session's branch. Once `end` publishes or removes a claim, its handle is refused with `SUGGESTION_NOT_FOUND`. A claim's handle is refused as a write of another topic, with `INVALID_ARGUMENT`.

### The health check

`begin` answers the topic's health as twelve checks, always in this order. Each check is `ok` or failing. A failing check names whose act clears it: `anyone` (any principal) or `human` (a person only, the principal kind `human`). A caller that is not a person is never recommended a `human` check.

| # | Check | Fails when | Cleared by |
|---|---|---|---|
| 1 | `off_default_branch` | The vault's own checkout is not on its default branch (detached counts). | `anyone` |
| 2 | `merge_in_progress` | A merge is in progress in the vault's own checkout, or a file is left unmerged. | `anyone` |
| 3 | `uncommitted_changes` | A file of the topic holds a change that is not committed. Counts and names the files. | `anyone` |
| 4 | `below_writer_floor` | The vault's writer floor is above this build's format level, or its format record cannot be read. | `human` |
| 5 | `journal_unreadable` | The topic's progress journal cannot be read. | `anyone` |
| 6 | `work_awaiting_rework` | Kept work of the topic awaits rework: refused or failed work with no open claim and no published work, whose tip the default branch does not hold. Counts it. | `anyone` |
| 7 | `refused_rework` | Source candidates of the topic were refused at the gate and await rework. Counts them. | `anyone` |
| 8 | `arena_aborted` | The topic's last arena race aborted. | `anyone` |
| 9 | `baseline_unreachable` | The topic's frozen baseline is out of reach of the default branch. | `human` |
| 10 | `instrument_changed` | Parts of the topic's instrument changed without a person's act. Counts them. | `human` |
| 11 | `canary_alarm` | The topic's canary alarm has fired. | `human` |
| 12 | `unattended_commits` | Unpushed commits of the topic are flagged, with no one's act on record for them. Counts them. | `human` |

Checks 1 to 3 are the same conditions as the first three of the [unclean exit](#the-unclean-exit). Checks 7 to 12 are the attention rule's signals, read without a lint pass and without a page's body. A failing check states its fix in words. A person-only check's fix opens with "This is a person's act: ask the person to".

A source that cannot be read makes the whole health `unreadable`, with no partial list. Its `reason` names the first check the source feeds and the error: the checkout feeds `off_default_branch`, the work in flight feeds `work_awaiting_rework`, the attention signals feed `refused_rework`, and the vault's history feeds `instrument_changed`. A damaged gap record therefore reads as `refused_rework`, because the attention signals read it.

### The recommendation's order

`begin` recommends exactly one work item, the first of these five answers that applies to the caller:

1. An open claim. The first of the open claims in the order the flight lists them: a claim holding no commit first, then the claim whose newest commit is oldest, then by item name.
2. A failing check the caller may clear, in the health's order. A person may clear any check; any other caller only the `anyone` checks.
3. The first failing goal, in the goal list's order, that no open claim holds. Goals are read up to 50 failing goals, and the first ten are listed.
4. The first open gap that no open claim holds. Measured gaps come first, the largest change in quality first. Then the gaps without a measured change, the most recently detected first. Ties go by id.
5. Nothing. The `nothing` kind gives the reason.

An item is held when an open claim holds it, compared case-folded. When the flight cannot be read, no item is known to be held, so the recommendation passes over none, and it may name an item an open claim holds.

### The unclean exit

`end` finds the conditions of an unclean exit in this order. Each is decided from the vault alone:

1. `off_default_branch`: the vault's own checkout is not on its default branch.
2. `merge_in_progress`: a merge is in progress in that checkout, or a file is left unmerged.
3. `uncommitted_changes`: a file of the topic holds a change that is not committed in that checkout.
4. `claim_uncommitted`: the named item has an open claim, and the claim's own copy holds a changed, deleted or new file that git does not ignore.
5. `merge_guarded_files`: the named item has an open claim, the outcome is `publish`, and the claim's commits change a file that no merge may bring into the default branch. For `keep_open` the same files are a note, not a condition.

Conditions 1 to 4 apply under both outcomes, and when no outcome is given. Nothing outside this list refuses an exit: another topic's uncommitted change, commits not pushed, lint violations, ignored files and failing goals do not.

A dry run lists every condition that holds, each with its fix. An `apply` that finds one refuses, writes nothing, and names every condition with its fix.

### Refusals

Each act refuses in both modes, and before anything is written, unless the row says otherwise. Refusals are answered with their code, a message and a fix. On the command line the message and `To fix:` go to standard error, exit status `1`, with no document, `--json` included.

`claim`, in the order it checks:

| Cause | Code | Fix |
|---|---|---|
| The mode is neither `dry-run` nor `apply`. | `INVALID_ARGUMENT` | Pass the mode as one of the two. |
| The work item is empty, too long, outside the alphabet, or a name git cannot hold as a branch. | `INVALID_ARGUMENT` | Names the rule broken. |
| The topic is not in the vault. | `TOPIC_NOT_FOUND` | Use a topic the vault holds. |
| The vault's own checkout has a merge in progress. | `GIT_ERROR` | Finish the merge or abort it with `git merge --abort`. |
| The writer floor is above this build. | `WRITER_FLOOR` | Run a build at or above the floor. |
| An open claim holds the item, or its name cannot sit beside the item's: the same name case-folded, or one name inside the other's path. | `CLAIM_HELD` | Names the open claim, its holder as far as git shows, and either continues it or chooses another item. |
| With `apply`: the lock is held past its wait. | `LOCK_BUSY` | Retry. |
| With `apply`: git cannot make the copy. The claim's branch is taken back. | `GIT_ERROR` | Check the copy folder and claim again. |
| With `apply`: the copy's path is taken by a claim that held the branch first. | `CLAIM_HELD` | As above. |

`end`, in the order it checks:

| Cause | Code | Fix |
|---|---|---|
| The entry's title, body or work item breaks the journal's rules. | `INVALID_ARGUMENT` | Names the rule. |
| The topic is not in the vault. | `TOPIC_NOT_FOUND` | Use a topic the vault holds. |
| The topic's journal cannot be read. | `RECORD_UNREADABLE` | Restore the record, then call again. |
| The writer floor is above this build. | `WRITER_FLOOR` | Run a build at or above the floor. |
| The named item has an open claim and no outcome is given. | `INVALID_ARGUMENT` | Names both outcomes and what each does. Neither is chosen for you. |
| An outcome is given with no work item, or with an item that has no open claim. | `INVALID_ARGUMENT` | Call without `claim_outcome`. |
| With `apply`: a merge is in progress in the vault's checkout. The merge is reported, not aborted. | `UNCLEAN_EXIT` | Finish or abort the merge. |
| With `apply`: a condition of the unclean exit holds. | `UNCLEAN_EXIT` | Fix each condition named, then call `end` again. |
| With `apply`: the lock is held past its wait. | `LOCK_BUSY` | Retry. |
| With `apply`: the entry is committed but the claim could not be published. The entry stands and the claim stays open. | `GIT_ERROR` | Fix what git names, then call `end` again with the same work item and `claim_outcome=publish`. |

Handles on a claim, in `write_page`, `store_source` and `read_page`:

| Cause | Code | Fix |
|---|---|---|
| The `candidate` is no open claim's or ingest session's branch, including a claim `end` has ended or whose copy a person removed. | `SUGGESTION_NOT_FOUND` | Make a claim, or open an ingest session, and pass its handle. |
| A write names a claim of another topic than its own. | `INVALID_ARGUMENT` | Write that topic's pages on its own claim, or write with no `candidate`. |

### Branch names and the gate's records

A session's work moves through four names:

- A claim: `work/claim/<topic>/<item>`.
- Published work, handed to the gate by `end`: `loop/c/<topic>/work-<item>.<sha12>`.
- Refused work: `work/refused/<topic>/<item>.<sha12>`.
- Work whose evaluation failed: `work/failed/<topic>/<item>.<sha12>`.

`sha12` is the first twelve characters of the tip. Refused and failed work leave the candidate names, so no prune or loop scan under the loop's own prefixes reaches them. Refused and failed work awaits rework: `begin` lists it, and a new claim of the item starts from its newest commit.

The gate judges published work only on the topic's own runner, and only when the vault's checkout is on its default branch. A pass records, in order:

1. The floors' verdict on the work, before anything is evaluated (see [the order](#how-a-source-ends-at-the-gate)).
2. An `evaluating` record, a loop-state commit, before the evaluation. Work refused before the evaluation has none.
3. A pass: one `--no-ff` merge commit of the published tip, which holds every commit of the work, then one verdict record. When the loop has a push remote, the pass pushes the default branch.
4. A refusal: the work is renamed to its refused or failed name with every commit kept, then one verdict record. No merge is made.

A verdict record removes the work's cursor entry. A republication of an unchanged tip therefore gets judged again. A refusal's reason is one of these:

- `floors_failed`: the topic's floors' switch is `on` and a floor failed, before the evaluation or again just before the merge.
- `worse`: the reading is worse than the baseline.
- `merge_guarded`: the merge guard refuses a file the work changes.
- `merge_conflicted`: the merge conflicts on content with the default branch, and is aborted, or the work shares no history with it.
- `evaluation_failed`: the evaluation raised. The work is kept under the failed name.

A session reads all but the last alike, as `refused`, and `evaluation_failed` as a failed evaluation.

### Limits

These limits hold for the protocol as built. Each is a property of the design, not a defect.

- **Advisory.** Nothing forces a session to call `begin`, the claim or `end`. Edits made without a claim commit to the default branch as they do today. A session that never ends leaves only what git shows: an open claim, or files not committed.
- **A claim excludes claims, not writers.** A second claim of an item is refused. Anyone who knows an open claim's handle can still write on it or end it. Principals are declared by the caller, not proven.
- **A live session and an abandoned one look the same.** An open claim is recommended first to the next session, whoever made it, and whether it was kept open on purpose or left by a session that never ended. Its holder is known only from the principal block of its own commits, so a claim with no commits names no holder. When two sessions run on one topic at the same time, the second session's `begin` recommends the first session's open claim.
- **One machine.** Claims are branches of the vault's local repository and are never pushed. Until pushing and fetching a vault is built, a shared vault has one writing machine at a time.
- **The gate judges only when it runs.** It runs on a topic switched on for the loop, or in a person's loop run. With no frozen baseline it evaluates and merges nothing: a pass judges the floors of the next waiting candidate and records the verdict, and refuses it when the floors' switch is `on` and a floor failed, or when it cannot be merged. Other published work waits for a baseline.
- **"Judged once".** An item that spans several sessions, each ending with `keep_open`, is judged once, when one of them publishes it. Published work is judged once because no knotica unit adds a commit to it. A commit made on it by hand makes the gate judge it again.
- **`end` judges no content.** It does not judge whether the work item is done or whether the entry is true. Only a goal's check closes a goal, and only the gate merges published work. `end` also does not predict a conflict between published work and the default branch. The gate refuses a merge that conflicts, and keeps the work.
- **An interrupted end.** If an `end` with the outcome `publish` fails between the entry's commit and the claim's move (a crash, or a killed process), the entry stays committed and the claim stays open, and the next `begin` recommends that claim first. Every refusal comes before anything is written or moved.
- **Keep open and the merge guard.** `keep_open` never refuses a claim whose commits change a file that no merge may bring in. It reports that as a note, and the refusal comes only when the claim is published.
- **Bounded bearings.** The bearings carry five journal entries, ten commits, ten failing goals, ten open gaps and twenty of each kind of work in flight, each with its total, except the commits, which carry no total. A session that needs more reads more through the existing reads. Goals beyond the fiftieth failing goal are not read, so a free goal past that point cannot be recommended.
- **A quick check.** The health check runs no lint pass, reads no page's content and contacts no remote. It cannot see lint violations, broken links or another machine's work.
- **The recommendation follows the owner's order and nothing else.** It does not weigh cost, size or value.
- **The guard's prediction can stand aside.** `end` predicts whether the merge guard would refuse the claim's files only when the claim and the default branch share one merge base. When each has merged the other, the prediction says nothing: `end` reports no condition and no note, and a publish goes through. The gate still judges the merge itself and keeps such work as refused, with the reason that the guard refused it.
- **Only one read sees a claim.** Only `read_page`, given a claim's handle, and `begin`'s work in flight read a claim. Every other read sees only the default branch: search, `query`, the status reads, and every other bearing of `begin`.
- **A copy changed by hand.** What happens to a claim whose copy a person removed or moved by hand is not specified. Where git still holds the copy's registration, `end` with `publish` removes the registration before it moves the branch. A claim whose copy's folder is gone is refused as a handle, and a claim of the same item stays held until it is ended.
- **A commit by hand inside the copy.** A commit a person makes by hand inside a claim's copy is not stopped by a write refusal, and the gate has no check for it yet.
- **"Never".** Every "never" and "no unit" in this document covers only the routes knotica offers. It never covers a person editing files or git by hand.

## Capability classes

Every unit of work knotica offers has exactly one capability class, that of its strongest effect, and a call is allowed only when its principal's kind is granted that class. A unit is each published MCP tool that takes no action, each action of a tool or of a lane-routed verb, each command, each mode of `improve loop` and the loop pass on its schedule. A lane tool is not a unit: a call through it is the unit it routes to, so a unit's class never depends on the surface or the lane it came through. A dry run shares its apply's class, and both phases of a two-phase call share the second's.

The five classes, from the weakest effect to the strongest:

- `read` changes nothing and spends nothing.
- `write` is any other change to a vault.
- `operate` spends money or runs a loop pass.
- `admin` decides which vaults knotica knows and how it is set up on the machine.
- `instrument` sets what knowledge is measured against, and whether the loop may act on a topic unattended: a baseline set by hand, a reading the caller supplies in place of a measured one, the golden set, a topic's canary, a topic's charter and the goals its bar is held to, or a topic's autonomy switch. A topic's floors' switch is of this class too, because it decides whether a failed floor refuses a candidate. Every act on which (generating, freezing, evaluating and measuring it, putting its band into use, and switching the loop or the floors on it) is a person's.

**Classing a new unit.** Pick the class of its strongest effect and add it to the tables of `src/knotica/core/capabilities.py`, the one place a class is declared. A unit the server or the parser offers with no class is refused to every principal at each entry point (the tool call, the command line), and the verification chain fails naming it until it has one, in both directions: a class kept for a unit that is gone fails the same way. The two tables below are then checked against that declaration; the drift test prints the expected tables on a mismatch, so updating this document is a paste.

**A refusal.** A call whose principal's kind is not granted the unit's class is refused before anything happens: no vault is resolved, no lock is taken, nothing is billed, no commit is made, and a refusal is answered the same whether or not a vault is configured. The refusal names the unit, its class and the kind of principal, and it does not retry: over MCP it is an `ACCESS_DENIED` error envelope that also names the tool called (recorded in dispatch telemetry as `denied`); on the command line it is one line on stderr, nothing on stdout (`--json` included), and exit status `6`. The fix says what the call needs and whose act it is, never to declare a different principal.

`instrument` is refused to every kind but `human` whatever the policy holds. `improve loop` with `--fake-scalar` is an `instrument` unit of its own, whichever mode flag it travels with: the flag replaces the pass's evaluation with a reading the caller supplies, so a baseline that pass freezes is a value the caller chose, not one measured.

Two rules sit behind the entry points, in the code every route to the vault passes through, and one limit remains:

- The vault's one writer of history refuses the thirteen hand-set instrument operations (`rebaseline`, `baseline-policy`, `golden-freeze`, `golden-review`, `band-adopt`, `canary-freeze`, `canary-record`, `canary-noise-record`, `autonomy`, `unattended-revert`, `goals-approve`, `vault-charter-approve`, `floors-switch`) to a principal that is not a person, whoever called it. A route that reaches the writer by another path is refused the same way.
- The writer of the loop's own state changes a baseline only when its record carries the reading the baseline was taken from. A record with no reading keeps the stored baseline and writes the rest; a reading that does not match the baseline being written is refused. Its policy (`latest` or `best`) is a person's alone: a record of the loop's own state keeps the stored policy, with or without a reading, and a topic with none stored gets `latest`, so a pass that read its state before a person changed the policy cannot put the old one back. A pass's own measured first baseline, re-freeze or raise is the one record that carries a reading. A pass that finds, once it has evaluated, that the baseline moved since it read it takes no baseline of its own: a baseline set by hand while a pass was evaluating stays.
- **Not stopped:** code running inside knotica's process that fabricates an evaluation, and so hands the writer a reading it made up, passes both rules; nothing inside the process can stop it.

> [!WARNING]
> **This is not a security boundary.** A local principal is self-declared: a caller that declares `human` is granted every class, `instrument` included. The check guards against an honest agent's mistakes: an agent that declares what it is cannot set a baseline by hand, supply the reading a pass takes, or freeze the golden set or act on a canary by accident. A pass an agent starts still freezes a first baseline from what it measures. It becomes a boundary only when principals are authenticated. A call that declares nothing is the owner's, a person, and is granted every class.

### Census

| Unit | Class |
|---|---|
| `arena.history` | read |
| `arena.status` | read |
| `branches.scoreboard` | read |
| `cli: answer` | read |
| `cli: desktop` | read |
| `cli: desktop status` | read |
| `cli: fill` | read |
| `cli: home` | read |
| `cli: improve` | read |
| `cli: improve diagnose` | read |
| `cli: improve floors` | read |
| `cli: improve floors replay` | read |
| `cli: improve goals` | read |
| `cli: improve hot` | read |
| `cli: improve progress` | read |
| `cli: improve session` | read |
| `cli: learn` | read |
| `cli: mcp` | read |
| `cli: overview` | read |
| `cli: prompt` | read |
| `cli: service` | read |
| `cli: service status` | read |
| `cli: status` | read |
| `cli: tend` | read |
| `cli: tend doctor` | read |
| `cli: tend doctor unattended` | read |
| `cli: tend okf` | read |
| `cli: tend okf check` | read |
| `cli: vault` | read |
| `cli: vault charter` | read |
| `cli: vault coverage` | read |
| `compile.status` | read |
| `datasets.inventory` | read |
| `datasets.records` | read |
| `diagnostics_read` | read |
| `floors.read` | read |
| `gaps_read` | read |
| `goals.read` | read |
| `golden.load` | read |
| `home` | read |
| `hot.read` | read |
| `ingest_activity_read` | read |
| `lint_check` | read |
| `list_links` | read |
| `list_topics` | read |
| `loop.cadence (read)` | read |
| `metrics_read` | read |
| `notes.drift` | read |
| `notes.list` | read |
| `notes.read` | read |
| `open_dashboard` | read |
| `progress.read` | read |
| `prompt_diff` | read |
| `read_page` | read |
| `read_protocol` | read |
| `search` | read |
| `session.begin` | read |
| `session_status` | read |
| `suggestions_read` | read |
| `vault.charter_read` | read |
| `vault.coverage` | read |
| `vault.list` | read |
| `vault.overview` | read |
| `vault.status` | read |
| `vault_health.doctor` | read |
| `vault_health.lint` | read |
| `vault_health.metadata_tree` | read |
| `vault_health.okf_check` | read |
| `vault_health.unattended (plan)` | read |
| `wiki_status` | read |
| `baseline_probe` | write |
| `branches.delete` | write |
| `branches.promote` | write |
| `branches.promote_loop` | write |
| `cli: improve hot write` | write |
| `cli: improve loop --mark-observed` | write |
| `cli: improve promote` | write |
| `cli: improve session claim` | write |
| `cli: improve session end` | write |
| `cli: tend doctor repair` | write |
| `cli: tend guillotine` | write |
| `cli: tend migrate` | write |
| `cli: tend okf export` | write |
| `cli: tend okf repair` | write |
| `cli: vault catalog` | write |
| `compile.promote` | write |
| `create_topic` | write |
| `curate_example` | write |
| `gap_report` | write |
| `hot.write` | write |
| `ingest_progress` | write |
| `note_capture` | write |
| `notes.archive` | write |
| `notes.detach` | write |
| `notes.promote` | write |
| `notes.reanchor` | write |
| `progress.append` | write |
| `review_gap` | write |
| `session.claim` | write |
| `session.end` | write |
| `source_ingest_open` | write |
| `store_source` | write |
| `suggestions_review.approve` | write |
| `suggestions_review.defer` | write |
| `suggestions_review.mark_ingested` | write |
| `suggestions_review.reject` | write |
| `suggestions_review.withdraw` | write |
| `vault.catalog_build` | write |
| `vault_health.okf_repair` | write |
| `vault_health.repair` | write |
| `write_page` | write |
| `cli: fill discover` | operate |
| `cli: improve bootstrap-train` | operate |
| `cli: improve compile` | operate |
| `cli: improve eval` | operate |
| `cli: improve eval --repeats` | operate |
| `cli: improve goals check` | operate |
| `cli: improve loop (watch)` | operate |
| `cli: improve loop --once` | operate |
| `compile.run` | operate |
| `datasets.bootstrap` | operate |
| `datasets.bootstrap_train` | operate |
| `gapfill_discover` | operate |
| `goals.check` | operate |
| `loop pass on its schedule` | operate |
| `loop.run_eval` | operate |
| `loop.run_once` | operate |
| `query` | operate |
| `source_ingest_submit` | operate |
| `cli: desktop install` | admin |
| `cli: init` | admin |
| `cli: service install` | admin |
| `cli: service uninstall` | admin |
| `loop.cadence (change)` | admin |
| `vault.add` | admin |
| `vault.create` | admin |
| `vault.use` | admin |
| `cli: improve eval --canary` | instrument |
| `cli: improve eval --canary --bootstrap` | instrument |
| `cli: improve eval --canary --repeats` | instrument |
| `cli: improve floors switch` | instrument |
| `cli: improve freeze` | instrument |
| `cli: improve freeze --canary` | instrument |
| `cli: improve loop --adopt-band` | instrument |
| `cli: improve loop --autonomy` | instrument |
| `cli: improve loop --baseline-policy` | instrument |
| `cli: improve loop --fake-scalar` | instrument |
| `cli: improve loop --rebaseline` | instrument |
| `cli: improve loop --set-baseline` | instrument |
| `cli: tend doctor unattended --apply` | instrument |
| `cli: vault catalog create` | instrument |
| `cli: vault charter approve` | instrument |
| `datasets.freeze` | instrument |
| `floors.switch` | instrument |
| `goals.charter` | instrument |
| `golden.save` | instrument |
| `loop.adopt_band` | instrument |
| `loop.autonomy` | instrument |
| `loop.baseline_policy` | instrument |
| `loop.rebaseline` | instrument |
| `loop.set_baseline` | instrument |
| `vault.catalog_create` | instrument |
| `vault.charter` | instrument |
| `vault_health.unattended (apply)` | instrument |

### Shipped policy

A person holds every class; no other kind of principal holds `instrument`.

| Kind | Classes |
|---|---|
| `human` | read, write, operate, admin, instrument |
| `agent` | read, write, operate, admin |
| `gate` | read, write, operate, admin |
| `policy` | read, write, operate, admin |

## Vault layout

A freshly scaffolded vault — everything `knotica init` / `vault action=create` leaves on disk:

```
vault-name/
├── .gitattributes              log.md merge=union
├── .gitignore                  see below
├── .knotica/
│   └── prompts/                root-default operation prompts: ingest, query, lint, curate
├── SCHEMA.md                   root constitution — every topic inherits this
├── START_HERE.md               in-vault orientation
├── index.md                    global catalog (no frontmatter — OKF-reserved)
├── log.md                      append-only operation log (OKF-reserved)
├── sources/<topic>/            immutable raw material, one file per citation key
└── <topic>/                    optional seeded topic — empty SCHEMA.md overlay only
```

A scaffolded vault is always **bare**: root constitution plus, optionally, one empty seeded topic
overlay — never demo content. The packaged template itself carries more than this: an
`agentic-systems` demo topic, its `sources/agentic-systems/` tree, and matching `index.md` / `log.md`
entries, all of which exist only as the test suite's fixture data and are stripped at scaffold time.
`.knotica/` itself is committed (it carries `datasets/qa.jsonl`,
`prompts/`, `compiled/`); only `.knotica/locks/`, `.knotica/ingest-activity.jsonl`,
`.knotica/worktrees/`, the golden staging scratch file and a topic's two local canary files are gitignored.

### Folder families

| Family | Path shape | Scored (feeds eval scalar)? |
|---|---|---|
| `page` | `<topic>/*.md` | **Yes** |
| `source` | `sources/<topic>/<citation_key>.md` | **Yes** |
| `note` | `notes/<topic>/<file>.md` | **No — never.** Not shipped in the template; created lazily on first capture. Excluded from `search`, lint's page counts, and the loop's change detection. |

### Reserved top-level names

These 8 names may never be a topic name — the topic-discovery walk excludes them by omission
(membership check, not a maintained filter list):

```
sources, notes, index.md, log.md, SCHEMA.md, START_HERE.md, .knotica, .git
```

### What accumulates under `.knotica/` after first use

Not shipped in the template — populated by tool usage:

| Path (topic-relative) | Producer | Purpose |
|---|---|---|
| `datasets/qa.jsonl` | `curate_example` | Curated flywheel examples. |
| `datasets/golden.jsonl` + `MANIFEST.json` | `datasets freeze` | Frozen held-out golden set, tamper-evident seal. |
| `datasets/golden.staging.jsonl` | golden bootstrap | Gitignored, uncommitted LLM-synthesized candidates. |
| `gaps/gaps.jsonl` | gap classifier | Diagnosed knowledge gaps. |
| `suggestions/suggestions.jsonl` | gap-fill discovery | Candidate sources gated through approval. |
| `metrics.jsonl` | eval harness | Per-generation eval history — absent means "not yet evaluated." |
| `noise/<measurement_id>.json` | `improve eval --repeats` | One immutable record of K cold repeats: every question's grades and answers in every repeat. Written once, never rewritten. |
| `compiled/query_v1.json` + `MANIFEST.json` | `compile promote` | Compiled DSPy artifact, live only after a merge. |
| `canary/canary.jsonl` + `MANIFEST.json` | `improve freeze --canary` | The frozen canary and its seal (`split: canary`, the normalised `question_digests`, `generated`: the summary that was signed). One commit, operation `canary-freeze`. |
| `canary/readings/<reading_id>.json` | `improve eval --canary` | One immutable record per look that made a request: who took it (`principal`), the commit, the instrument, the models, the tokens and cost, the canary set it was taken at, its `look` number and `outcome`; and, when scored, the scalar, each question's id and three scores (no question, answer or quote), the main generation it was paired with, the alarm's decision with every input it used, and the loss figures. Written once, never rewritten, by `record_canary` alone, in one commit with the operation `canary-record`. |
| `canary/measurements/<measurement_id>.json` | `improve eval --canary --repeats` | One immutable record per measurement that made a request, kept repeats or not: the runs (`look`, `outcome`, cost, and the scalar of a scored one), each question's scores in each kept repeat with the SHA-256 of its answer, and the pooled numbers from two kept repeats on. Written once, by `record_canary` alone, in one commit with the operation `canary-noise-record`. |
| `goals.json` | the goals writer | The topic's goals and where each one stands: its approval by the owner and each recorded check. Written only on the default branch, one commit per change, by that writer; no merge may add, change or delete it (see [Merges knotica refuses](#merges-knotica-refuses)). |
| `charter.json` | the goals writer | What the topic covers and leaves out, in the owner's words, written in the same commit as the goals it frames. Written and protected as `goals.json` is. |
| `floors.json` | the floors' switch | Whether a failed floor refuses the topic's candidates: `{"schema_version": 1, "state": "on"}` or `"off"`. A topic without one reads `off`. Written only on the default branch, by a person's `floors-switch` commit; no merge may add, change or delete it (see [the floors' switch](#the-floors-switch-improve-floors-switch)). |
| `verdicts/<id>.json` | the content gate | One record for each verdict of the floors on a candidate, committed with the operation `floors-verdict`. Only what became of the candidate changes after it is written, and nothing prunes it. No merge may add, change or delete one. **Reserved in this release: nothing writes one yet.** |
| `canary/canary.staging.jsonl`, `canary/canary.review.md` | `improve eval --canary --bootstrap` | Local files: the candidates and the review sheet. Git ignores them, knotica never commits them, and the freeze removes them. |

### Symbolic links inside a vault

knotica refuses to write or delete a file when the file itself, or a folder on the way to it below
the vault's root, is a symbolic link. Through a link, a page's name could stand for any other file
of the vault, a topic's loop state included, so no write or deletion ever follows one. The rule
holds for every caller and every vault, and nothing is written: a transaction that holds such a
write commits none of its writes. Three things are unchanged:

- **The vault's root may itself be reached through a link.** A vault kept behind a link, or under a
  linked system folder such as macOS's `/var`, is written as before.
- **Reading is unchanged.** A read follows a link as before, as long as it leads to a file inside
  the vault.
- **A merge may still bring in a link among a topic's pages.** It cannot then be written through.

So a vault whose subfolder is a symbolic link cannot be written there. The remedy is to keep real
folders and files inside the vault. A refused call answers `INVALID_ARGUMENT` over MCP, with this
message:

```text
Refusing to write <path>: <link> is a symbolic link inside the vault, and knotica never writes or deletes through a link. Replace the link with a real file or folder.
```

`<path>` is the vault-relative path asked for, `<link>` is the link found on the way to it (the
same path when the file itself is the link), and `delete` replaces `write` for a deletion.

A write or a deletion is also refused, with the same error, when its path has a `..` segment
(`topic/missing/../page.md`), wherever it leads: through a folder that does not exist, `..` could
reach a link the check cannot see. knotica's tools take a page or source name rather than a path
and refuse a name holding `..` themselves, so you are unlikely to meet this refusal; it guards code
that calls knotica's library with a path of its own.

### Paths something else names: dot locations

Some paths are not built by knotica. A caller passes a page name, a page links to a file, a note's anchor names a page, a golden review's staging row names the pages it cites. Eight units read such a path: `note_capture`, the `notes` actions `list`, `read`, `drift` and `reanchor`, the `golden` action `load`, `tend okf export` and the `vault_health` action `metadata_tree`. They read it only when it is not in a dot location.

A **location** is where a path leads, relative to the vault's root, once each `.` segment is dropped, each `..` segment is folded into the one before it and every symbolic link on the way, the last one included, is followed. A **dot location** is a location with a segment that begins with a dot: `.knotica`, `.git`, `.hidden`. The vault's root has no segment and is not one.

A path is tested twice, as written and where it leads:

- `topic/.knotica/canary/x.md` is a dot location as written.
- `topic/link/x.md` is one when `link` is a symbolic link to `.knotica/canary` in the same topic.
- `./figure.png` and `topic/pages/../page.md` are not: they fold to `figure.png` and `topic/page.md`.

A unit answers for a page in a dot location exactly as it answers for a name that never existed. It shows nothing of the file and nothing that tells the two apart. Two units differ on purpose and say so in their rows: `tend okf export` and `vault_health` `metadata_tree`. A page that is not in a dot location behaves as before.

A link that loops, or that leaves the vault, leads nowhere in it, so a path through one is absent. A path that leaves the vault as written (`../x`, or an absolute path) is refused as before.

A note's anchor is also read as the page stood at the commit the anchor was pinned at. Git follows no link in a tree, so there the path is folded as written. A fold that is a dot location, or that leaves the vault, reads as absent, and no commit is listed as having touched it. Any other path is read as written, so a path with a `.` or `..` segment inside it finds no file there. A name that git would take as a range (`topic/page.md..HEAD`), or that names a folder, reads as absent too.

| Unit | A page in a dot location | Any other page |
|---|---|---|
| `note_capture` | Not a candidate for the `pages` list, as a missing page is not. When no listed page can be read, the note is saved anchored to the topic (`fidelity: topic`) and the reply carries an `ANCHOR_DEGRADED` warning: `None of the claimed pages could be read as a page in this vault ('<page>') -- each one is missing, is not a file, or lies outside the vault -- so the note is anchored to the topic only.` The quote is kept. | Anchored to the page as before. |
| `notes` `list`, `read` | An anchor on the page has the status `anchor-invalid`, with no live text, no span and no fidelity, as an anchor on a name that never existed. | Resolved as before. |
| `notes` `drift` | An anchor whose page is in a dot location as the anchor names it is queued as `anchor-invalid` with no live quote. The notification after a commit reports it as it reports an anchor on a name that never existed: `anchor-invalid` before and after, with no time and no subject. An anchor on a page that had an ordinary history, where a link made by hand now stands in place of the page or of its folder and leads into a dot location, is queued as `orphaned`. The notification reports for it the transition a deleted page gets, to `orphaned`, with that commit's time and subject. Nothing of the file the link leads to is read or compared. | Queued and reported as before. |
| `notes` `reanchor` | Onto the page (`page` and `quote` given): refused with `PAGE_NOT_FOUND` and the message `reanchor failed because page '<page>' does not exist.`, and nothing is written. Accepting the projection (`page` and `quote` empty) on an anchor on the page appends a `reanchored` record with the same page and quote. | Re-pinned as before. |
| `golden` `load` | The page's entry has `exists: false`, and a `support` quote that names it carries no `current` offsets. | `exists: true`, and `current` offsets when the quote is found, as before. |
| `tend okf export` | An attachment (a linked file that is not a `.md` page) whose target is a dot location is never copied, whether or not a file is there, and the report lists it under Warnings: `attachment <target> is in a dot location: the export does not copy it`. `<target>` is the name as the page wrote it, followed by ` (resolved as <path>)` when the path tested is spelled differently. The report is `okf-export-report.md` in the bundle, and `--verbose` (before the subcommand) prints the warnings. A missing target that is not a dot location gets no such warning. | Copied when it exists, as before. A link written `./figure.png` is exported as before. |
| `vault_health` `metadata_tree` | knotica reserves a folder named `canary` under a topic's `.knotica`. The tree lists it by name as a `dir` node with `children: []` and no `size` or `mtime`, and never opens it. A link under the topic's `.knotica` that leads into it is listed the same way (a `file` node with no `size` or `mtime` when it leads to a file). | Walked as before. |

The limits of the rule:

- **A hard link made by hand** in an ordinary folder to a file in a dot folder is read as the ordinary file it appears to be, since a location cannot tell the two apart. knotica makes no hard link and git stores none.
- **A link committed by hand** as the last segment of a named path is read at a commit as the link's own text, which is its target's name, never as its target's content. A note that quotes that text reads `orphaned` at topic fidelity, because at the head the link leads into a dot location and is absent. A later change of the link shows as a drift transition with that commit's time and subject. The target's content is never read.
- **A page that is itself a link** into a dot location is refused by these eight units, because a location follows the last link. The page readers read it through.
- **The page walkers follow a link made by hand**, to a page or to a folder, as they did before. The export's walk is one: a `.md` file in a canary folder, reached through a link to that folder, is listed as a page and exported as one.
- **`search`, `read_page` and the page walkers were not changed.** `read_page`, `list_links`, `write_page` and the page names `gap_report` takes in `reference_pages` refuse a name with a dot-prefixed segment, and `search` and the walkers skip a dot-prefixed folder or file, each by name, as before. None of them tests where a name leads: through a link made by hand each still follows it, so `gap_report` reports such a page as existing.
- **An existence test at a path built from a citation key** (lint's citation check) answers whether a file exists there, and never what it holds.
- **A unit that reads a path out of a page's text**, and a new action added to a dispatcher a test already holds, are seen by no test. Review holds them.
- **A link that leaves the vault below a topic's `.knotica`**, outside the canary folder, still stops the metadata tree's walk with a path-outside-vault error, as before.

### Merges knotica refuses

A merge into the default branch that knotica makes (`improve promote`, the branches promote, `compile promote`,
the loop's own gate and the loop's merge of an observation's result) is refused when it would do any of these:

- **Add, change or delete a topic's loop state, its autonomy record, its floors' switch, a measurement record, its frozen golden set, its canary folder, the golden review's reviewed file or the vault's writer floor**:
  `<topic>/.knotica/loop-state.json`, `<topic>/.knotica/autonomy.json`, `<topic>/.knotica/floors.json`, `.knotica/format.json` at the vault's root, anything under `<topic>/.knotica/noise/`, anything at or under
  `<topic>/.knotica/canary/`, and `golden.jsonl`, `MANIFEST.json` and `golden.staging.reviewed.jsonl` in
  `<topic>/.knotica/datasets/`. Each has its own writer on the default branch (the golden set and the canary's
  frozen files, a person's freeze; the reviewed file, the golden review's own save; the autonomy record, a person's `autonomy` commit; the floors' switch, a person's `floors-switch` commit; the floor, the write that raises it). The review's other
  staging file and the training set are not protected.
- **Add, change or delete a topic's goals or its charter**: `<topic>/.knotica/goals.json` and
  `<topic>/.knotica/charter.json`, whatever the branch's history (one that merged the default branch and
  put the file back as it was before an approval is refused too). The two files reach the default branch
  only by their own writer. The refusal names each path and its kind (`a topic's goals record`,
  `a topic's charter`), and so refuses a link standing in for either, as it does every link under a topic's
  `.knotica` folder.
- **Add, change or delete the record of a candidate's verdict**: anything under `<topic>/.knotica/verdicts/`, so no
  candidate can write a verdict on itself. Only the gate writes there, on the default branch.
- **Add, change or delete the vault's charter**: `.knotica/charter.json` at the vault's root, whatever the branch's history.
  Only the charter act writes it, on the default branch. The refusal names it as `a vault's charter`, and refuses a link standing in for it.
- **Leave a link** (a symbolic link or a git submodule) at the vault's top level, or at or under a topic's
  `.knotica` folder, or at or under the vault's own `.knotica` folder.
- **Leave a file where one of the guarded folders belongs**: at `<topic>/.knotica`, `<topic>/.knotica/noise`,
  `<topic>/.knotica/verdicts`, `<topic>/.knotica/datasets` or `<topic>/.knotica/canary`.
- **Add, change or delete `.gitattributes`, `.gitignore` or `.gitmodules`**, at any depth. A merged attribute
  could re-encode a loop state and leave it unreadable.

A merge that only removes such a link or such a file is not refused, unless it stands at the path of one of the records named first, of a topic's goals or charter or of a candidate's verdict: any change there is refused, a removal included.

Names compare without regard to case. The refusal names each path and what it is, for example
`refusing to merge 'compile/<topic>/<sha>': it brings in <topic>/.knotica/loop-state.json (a topic's loop state)`,
merges nothing and leaves the branch untouched; a promote answers `GIT_ERROR` with that message, and the
loop's gate records the cycle as failed with it. To get out, rebuild the branch from the default branch
without the change; a person who means to make such a change makes it on the default branch directly.

This is a list of what knotica's merges refuse, not a check of everything a branch built with raw git can
do to a vault. Such a branch can still disturb a vault in ways the list does not name, as a commit made by
hand can.

## The vault charter and the catalog

A vault's charter says what the vault covers and which kind it is, in its owner's words. The catalog is one generated vault that lists every configured vault with its charter; the coverage check asks the catalog which vault covers a question. Five units and their five command-line forms make the surface, plus the bare `knotica vault` group. Nothing here asks a model, and nothing is billed.

### The units

| Unit | `vault` action | Command line | Class | Arguments and defaults | Writes |
|---|---|---|---|---|---|
| Read a charter | `charter_read` | `knotica vault charter --vault NAME` | read | `name` required. `--json` off. | nothing |
| Draft or approve a charter | `charter` | `knotica vault charter approve --vault NAME` | instrument (a person's act) | `name` required. `mode="dry-run"`. `charter` (an object with `kind`, `summary`, `covers`, `leaves_out`, `owner_words`); omitted, nothing is drafted and the dry run answers the rules. CLI: `--kind`, `--summary`, `--owner-words` (text), `--covers` and `--leaves-out` (repeatable, none by default), `--apply` off, `--json` off. | one `vault-charter-approve` commit, and only with `mode="apply"` |
| Answer a question | `coverage` | `knotica vault coverage QUESTION` | read | `question` required, 1 to 1,000 characters. CLI `--json` off. | nothing |
| Build the catalog | `catalog_build` | `knotica vault catalog` | write | `mode="dry-run"`. CLI: `--apply` off, `--yes` off. `name` and `path` are ignored over MCP. The CLI refuses `--name` and `--path` on the bare command. | one `catalog-build` commit, and only when something the build writes changed |
| Create the catalog | `catalog_create` | `knotica vault catalog create --name NAME --path PATH` | instrument (a person's act) | `name` and `path` required; `mode="dry-run"`. CLI: `--apply` off, `--json` off. The folder must not exist yet, or be empty. | one commit holding the new folder's first build, and the configuration gains the catalog's entry |

The bare `knotica vault` prints its five commands and writes nothing. The `vault` tool's `list` answer gains `catalog_vault`: the registered catalog's name, or `""` when none is registered.

`--json` on a command prints the tool's answer as one JSON document.

### Charter answers

- `charter_read` answers `{vault, state: "set", kind, summary, covers, leaves_out, owner_words, approved_at, approved_by: {kind, id}}`. It adds `newer: true` when a newer knotica wrote the charter. With no charter, `state` is `absent` and `note` says a person approves one. With a charter this build cannot read, `state` is `unreadable`, with `reason` and `note`.
- `charter` answers `{vault, mode, problems, rules, draft, changes, would_commit}`. Each problem is `{kind, where, message, fix}`; `kind` is one of the seven draft problems below or `checkout_off_default`. `rules` holds the five field rules below. `draft` is the drafted charter's fields, or `null` when there are problems. `changes.state` is `new`, `replaced` or `unchanged`, and `changes.fields` names the fields that differ. An apply adds `committed` and `commit`.
- A dry run writes nothing and exits `0` even when it lists problems. An apply writes only when the dry run has none.

The charter's rules, as `rules` states them:

| Field | Rule |
|---|---|
| `kind` | Exactly one of `subject` (a field of knowledge), `project` (one piece of work) or `personal` (one person's own), in lower case. |
| `summary` | One paragraph, at most 1,024 characters: what the vault is for and when to ask it. |
| `covers` | 1 to 12 short phrases, each one line of at most 120 characters, none repeated. |
| `leaves_out` | 0 to 12 short phrases, with the same limits as `covers`. |
| `owner_words` | The owner's own sentences, verbatim, at most 2,000 characters. |

The draft problem kinds are `field_empty`, `field_too_long`, `too_many_items`, `kind_unknown`, `item_has_line_break`, `item_repeated` and `field_unknown`.

A charter is stored at `.knotica/charter.json` at the vault's root, and only the charter act writes it. The default branch is the only one an approval writes to: a vault with another branch checked out, or a detached head, has the problem `checkout_off_default`.

### Coverage answers

`coverage` answers `{state, ...}`:

- `state: "no_catalog"` with `reason` `not_built` (no catalog is registered on this machine) or `unreadable` (the registered catalog cannot be read, with its name in `catalog`). Each has a `message`, a `next` that routes to one vault, and `not_built` adds `offer` when a folder can be proposed.
- `state: "answered"` with `verdict` `covered`, `no_topic` or `uncovered`, a `message`, and `covered_by`, `home` and `nearest` (at most one is set, the others `null`; none is set when the verdict is `uncovered` and no vault is near). It holds `entries` (each `{vault, topic, level, score, share, configured, unread_reason}`, where `unread_reason` is `null` for a vault the build read and otherwise the build's reason for that vault, one of `no_path`, `missing`, `not_git`, `not_vault` and `unreadable`: the entries that cover or are close, the first twenty listed, ordered by score highest first, then vault, then topic), `further_entries` (the entries with a level that are not listed), `thresholds` (`{cover_share, close}`), and `catalog` (the catalog's `name`, `state`, `built_at`, `commit`, `changed_by_hand`, the three lists of vaults the stamp no longer matches, and a bounded `message`), and `next` (`{act, message}`), which every answer holds. A verdict other than `covered` adds `gap_report` (`{vault, topic, question, reason}`) and `wanted`. The report's `topic` is the first listed topic of the report's vault, one that is close since none covers, or `null` when no topic of it is listed.

| Verdict | Meaning | `wanted` |
|---|---|---|
| `covered` | A topic's entry covers the question. `covered_by` names it. | not present |
| `no_topic` | A vault covers it and no topic of that vault does. The vault is `home`. | `none` when the report names a topic of `home`, `new_topic` otherwise |
| `uncovered` | No entry covers it. `nearest` names the nearest vault, or `null`. | `new_topic_or_vault` when `nearest` is `null`; `none` when the report names a topic of `nearest`, `new_topic` otherwise |

`next.act` has three values. `open` is given for `covered`: `next.message` names the vault and topic to pass as `vault` and `topic` to `search` or `query`. `search_first` is given for `no_topic`, and for `uncovered` with a `nearest`: `next.message` names the vault to search (`home` or `nearest`), says to pass `vault=<name>` to `search` or `query` and to answer only from what that vault's pages hold, and says to offer the ready gap report if they do not answer. `offer_new_vault` is given for `uncovered` with `nearest` `null`: `next.message` says the question is not answered here and that a new topic or vault is wanted.

`knotica vault coverage` prints the answer as text, every line within 80 columns: the verdict and its sentence (for `uncovered`, the sentence's first letter lowered); one line per listed entry, `  <level> <score>  share <share>  <vault> / <topic>`, the name cut to fit, with `(not configured)` after a vault this machine does not configure and `(not read: <reason>)` after a vault the build could not read; `and N more, covering or close` when entries are not listed; `thresholds: covers from a share of 0.6000, close from a score of 1.4467`; the catalog's line; then, for `covered`, `next: open <vault>: vault=<vault> topic=<topic>`, or, for `search_first`, `next: search first: vault=<vault>`. A `next:` line or the catalog's line that would pass 80 columns continues on an indented line, broken between words and never at a name's hyphen. Every verdict other than `covered` then prints the ready gap report's title and its four fields, a vault or topic that is absent as `(none)`. `--json` prints the answer instead. Its line forms are not a contract beyond the 80 columns.

A question is refused, not answered, when it is empty, holds only spaces, or is longer than 1,000 characters. The check writes nothing and files nothing: filing a ready gap report is a separate write through `gap_report`, on a person's go-ahead.

The rule, as the check applies it:

- **Content words.** The words `question_to_search_query` keeps from the question (`knotica.search.retrieval`, the headless query's builder), lower-cased, each once, in order. The search runs with them joined by spaces. A question whose words the builder drops entirely finds no entry. Like that builder, the check handles English only.
- **Weight.** A content word weighs `ln(1 + (N - n + 0.5) / (n + 0.5))`, where `N` is the number of Markdown pages in the catalog's scored folder (hidden ones not counted) and `n` is the number of hit pages whose lower-cased text holds the word as a substring. A page that is not a hit holds no word.
- **Share.** An entry's share is the weight of the content words its coverage text holds, as substrings of its lower-cased text, over the weight of all the question's content words, rounded to four decimals. When the content words weigh nothing in total, every share is `0`.
- **Cover share, `0.6`.** An entry covers when its share is at or above `0.6`. `COVER_SHARE` in `src/knotica/core/catalog/thresholds.py` declares it once and cites `.ai-state/measurements/CATALOG_COVER_SHARE.md`, which fixes it.
- **Floor, ten content words.** An entry also covers when ten distinct content words of the question occur in its coverage text and in no other entry's coverage text among the hits, whatever its share. A question with fewer than ten content words cannot meet the floor.
- **Close threshold, `1.4467`.** An entry that does not cover is close when its score, the search's score of its coverage text, is at or above `1.4467`. `THRESHOLDS` derives it as `COVER * CLOSE_FRACTION`, with `CLOSE_FRACTION = 0.5`, from `COVER` (`2.8935`), the first reading of `.ai-state/measurements/CATALOG_FALSIFIER.md` at 100 pages on its calibration half. The check does not apply `COVER` as a threshold; it survives only as the source of the close threshold.
- **Level.** An entry covers by share or by floor. Otherwise it is close by score. Otherwise it has no level and is not listed. An entry whose vault the build could not read is close at most, and only by score.

Every answered check states `cover_share` and `close` in `thresholds`.

A vault the build could not read keeps its entry in the list, close at most. It is never named as a question's home or nearest vault, and its entry never covers. When its entry is the first listed, the verdict's sentence says that a nearer vault could not be read. Each of its entries states why, as `unread_reason`: the reason the build gave for that vault, the same word as that vault's `reason` in the build's answer.

### Catalog answers

The build answers `{catalog, mode, catalog_state, uncommitted, changes, would_commit, vaults}`. `catalog_state` is the catalog's state before the call, or `null` when the call creates it. `changes` holds `added`, `changed` and `removed` (vault names). Each vault in `vaults` is `{name, status: "read", charter, kind, repository, commit, topics}`, where `charter` is `set`, `absent` or `unreadable`, or `{name, status: "unavailable", reason}`. An apply adds `committed` and `commit` (`null` when nothing changed).

| Build answer | Shape |
|---|---|
| No catalog registered | `{state: "no_catalog", reason: "not_built", message, offer}`; `offer` holds `question`, `proposed` (`name`, `path`) and `note`. |
| Dry run | the fields above, `committed` absent. |
| Apply | the fields above, with `committed` and `commit`. |

The creation answers `{mode, name, path}` and then either `would_create: true` with a `message` (dry run), or `created: true`, `commit` and `build`. `build` is the first build, its `catalog_state` `null`, every listed vault in `added`.

The catalog's `catalog_state` is one of:

| Value | Meaning |
|---|---|
| `current` | The newest build holds what the vaults now say, and no tracked file outside the generated set changed by hand. |
| `stale` | A knowledge vault has a newer tip than its listing, is not listed, or is no longer configured. A build rebuilds it. |
| `changed_by_hand` | No build is in the history, or the newest commit is not a build's and a tracked file other than the log and the format record differs from the newest build's commit. The next build restores it. |

The catalog's own row in `overview` is `{name, default, managed: "catalog", status: "catalog", catalog_state, built_at, built_commit, vaults_listed}`. A registered catalog that cannot be read is `{name, default, managed: "catalog", status: "unavailable", reason}`.

### Overview: how each vault stands with the catalog

Each knowledge vault in `overview` carries `managed`, which is one of four values, derived at each call and never stored:

| `managed` | Meaning |
|---|---|
| `connected` | The catalog lists the vault at its newest commit. |
| `stale` | The catalog lists the vault, at an older commit. |
| `standalone` | Not connected. `managed_reason` says why, in this order: `no_charter`, `charter_unreadable`, `no_catalog`, `catalog_unreadable`, `not_listed`. |
| `catalog` | The catalog's own row. |

A vault with no charter is still listed by the catalog, and reads `standalone` with `no_charter`. The set is closed; a reader shows a value it does not know as it is.

### Exit statuses

| Status | When |
|---|---|
| `0` | Success; a charter's dry run, with or without problems; a build's or a creation's dry run that is not refused; any `coverage` verdict; a charter read that is absent or unreadable. |
| `1` | A refusal with a code other than the ones below (for example `INVALID_ARGUMENT`, `INVALID_FRONTMATTER`, `GIT_ERROR`). |
| `2` | Misuse: no `--vault` on a charter command; `--name` or `--path` on the bare `catalog`; no catalog and neither `--yes` nor a terminal, which prints the offer. |
| `3` | `NOT_CONFIGURED`: the configuration cannot be used, or no knowledge vault is configured for a build. |
| `6` | `ACCESS_DENIED`: a caller that is not a person asked for a charter approval (`--apply`) or a catalog creation. |

### Refusals of the charter, the catalog and the check

A refusal names what failed and the fix. The three acts differ in what a dry run does. The charter's dry run refuses nothing about the draft or the checkout: it lists, as `problems`, what its apply would refuse. The build's and the creation's dry runs are refused for the same conditions as their applies, with one exception: a generated file's uncommitted changes are listed by the build's dry run and refused by its apply. A refused call writes nothing: the vault, the catalog, the configuration and the folders stay as they were.

**The charter (`charter` with `mode="apply"`, `knotica vault charter approve --apply`)**

| Code | Refused when | Fix |
|---|---|---|
| `INVALID_ARGUMENT` | The dry run lists a problem. | The problem's own fix when there is one; otherwise fix each problem the dry run lists, then apply. |
| `INVALID_ARGUMENT` | The checkout is not the default branch (another branch, or a detached head). | Check out the default branch in the vault and call again. |
| `INVALID_FRONTMATTER` | The stored charter cannot be read. | A person restores `.knotica/charter.json` from the vault's history or removes it, then approves again. |
| `INVALID_FRONTMATTER` | The stored charter was written by a newer knotica. | Approve it with that newer knotica. |
| `GIT_ERROR` | A merge is in progress in the vault. | Finish or abort the merge, then apply again. |
| `ACCESS_DENIED` | The caller is not a person. | Ask the person to approve it with `/knotica:charter --vault NAME`. |
| `LOCK_BUSY` | The vault's lock is held past the wait. | Run it again when the other writer has finished. |
| `WRITER_FLOOR` | The vault's writer floor is above this build. | Run a build at or above the floor. |

**The catalog's build (`catalog_build`, `knotica vault catalog`), in dry run and in apply**

| Code | Refused when | Fix |
|---|---|---|
| `NOT_CONFIGURED` | The configuration cannot be used, or names no knowledge vault. | The configuration's own fix. |
| `INVALID_ARGUMENT` | The registered folder holds no catalog stamp (`.knotica/catalog.json`) in its newest commit. | A person removes `catalog_vault` from the configuration, or restores the stamp from the folder's history. |
| `INVALID_FRONTMATTER` | The stamp was written by a newer knotica. | Build it with that newer knotica. |
| `INVALID_ARGUMENT` | The registered folder cannot be read. | A person removes `catalog_vault` from the configuration, or restores the folder. |
| `GIT_ERROR` | The catalog has no commit. | A person removes the folder and its registration, then creates the catalog again. |
| `GIT_ERROR` | A merge is in progress in the catalog. | A person finishes or aborts the merge, then builds again. |
| `GIT_ERROR` | A file of the catalog holds changes not committed (apply only; a dry run lists the files). | A person discards those changes by hand, then builds again. |
| `INVALID_ARGUMENT` | The catalog's default branch is not checked out. | A person checks out the default branch in the catalog, then builds again. |
| `INVALID_ARGUMENT` | Two configured vault names differ only in letter case. | Rename one in the configuration. |
| `INVALID_ARGUMENT` | Two topics of one vault differ only in letter case, so their pages would share a file. | A person renames one of the two topics. |
| `INVALID_ARGUMENT` | A page's file name would exceed 255 bytes. | A person renames the vault or topic to a shorter name. Each character other than an ASCII letter, a digit, `-` or `_` takes three to twelve bytes. |
| `INVALID_ARGUMENT` | The catalog tracks a link at a path the build would write or delete. | A person removes the link from the catalog and commits that. |
| `LOCK_BUSY` | The catalog's lock is held past the wait (apply only). | Run it again when the other writer has finished. |
| `WRITER_FLOOR` | The catalog's writer floor is above this build (apply only). | Run a build at or above the floor. |

**The catalog's creation (`catalog_create`, `knotica vault catalog create`), in dry run and in apply**

| Code | Refused when | Fix |
|---|---|---|
| `ACCESS_DENIED` | The caller is not a person. | Ask the person to run `knotica vault catalog create --name NAME --path PATH`. |
| `INVALID_ARGUMENT` | The name is empty, or holds a character other than letters, digits, `-` and `_`. | Pass a new vault name. |
| `INVALID_ARGUMENT` | The name is a configured vault, or differs only in letter case from one. | Choose another name. |
| `INVALID_ARGUMENT` | The folder is missing, is not absolute (or under `~`), or holds a NUL byte. | Pass an absolute path, or one under `~`. |
| `INVALID_ARGUMENT` | The folder is not a folder, holds files, or cannot be read. | Choose a folder that does not exist yet, or an empty one. |
| `INVALID_ARGUMENT` | The folder belongs to a configured vault. | Choose another folder: a folder belongs to one configured vault. |
| `INVALID_ARGUMENT` | This machine already has a catalog. | There is one catalog per machine; build the registered one. |
| `NOT_CONFIGURED` | The configuration cannot be used, or names no knowledge vault. | The configuration's own fix. |
| `INVALID_ARGUMENT` | The first listing cannot be built: two configured vault names, or two topics of one vault, differ only in letter case, or a page's file name would exceed 255 bytes. | The build's fix for the same condition, above. |

**Naming the catalog elsewhere**

| Code | Refused when | Fix |
|---|---|---|
| `INVALID_ARGUMENT` | A unit names the catalog by its name, or names an entry whose folder is the catalog's, and the unit is not one of the three reads that may (`search`, `read_page`, `vault` `status`). | Pass a knowledge vault (`vault action=list` names them); refresh the catalog with `vault action=catalog_build mode="apply"`. |
| `INVALID_ARGUMENT` | `vault add`, `vault create` or `knotica init` would register a name that is the catalog's, or a folder that is the catalog's. | Choose another name, or a knowledge vault's folder. |
| `INVALID_ARGUMENT` | The catalog is made the default vault. | Choose a knowledge vault: `vault action=list` names them. |

**The check (`coverage`, `knotica vault coverage`)**

| Code | Refused when | Fix |
|---|---|---|
| `INVALID_ARGUMENT` | The question is empty, holds only spaces, or is longer than 1,000 characters. | Pass the user's question in their own words, 1 to 1,000 characters. |
| `NOT_CONFIGURED` | No knowledge vault is configured. | The configuration's own fix. |

A missing catalog and an unreadable catalog are answers, not refusals: see [coverage answers](#coverage-answers).

### The check's rule and its thresholds

The check asks the catalog alone, with the existing search's ranking and no model. An entry covers a question when the share of the question's content words its coverage text holds, by weight, is at or above `0.6`, or when ten distinct content words of the question occur in its coverage text and in no other entry's. An entry that does not cover is close when its score is at or above `1.4467`, and never covers. A vault the build could not read is never a home or a nearest vault. The rule's numbers and their sources are listed under [coverage answers](#coverage-answers).

### Limits of the catalog and the check

Each limit below is stated here only.

- **`index.md` merges by union.** The vault's `.gitattributes` declares `merge=union` for `index.md` and `log.md`, so when two
  branches each add a line to the same place, git keeps both lines instead of stopping at a conflict. Two pages of one
  topic written on forked branches therefore both keep their catalog lines. The loop writes that rule into a vault before
  its first merge, and the vault template declares it too.

- **One machine's catalog.** A catalog lists the vaults its own machine's configuration names. Another machine builds its own, which may differ.
- **Coverage is only as good as its text.** A topic without an approved charter is described by its index line, written once when the topic was created, and by the index entries of its pages, which a writer may leave out. A page's entry is listed for the topic its link names, whether it stands in that topic's section of `index.md`, in another topic's section or above the first section, so an entry written under another topic's heading, or above every section, is still listed for its own topic. An entry whose link names no topic of the vault stays with the topic whose section holds it, and an entry in a section that names no topic is not listed. The index line is the paragraph of the topic's own section: a topic with no section has none. A topic created with no description has only its name until a page or a charter describes it.
- **Lexical routing.** The check matches words, not meaning. A question worded differently from a coverage text is not covered by it. It comes back with the nearest vault to search first only when an entry's score reaches the close threshold: a question that shares a word with a coverage text and scores below that threshold is answered with no vault near. A word weighs little when most pages of the listing hold it, so a common word counts for little in a share. A score and a share are relative to the catalog's whole content, so adding a vault changes every score and every share. The check handles English only.
- **The evidence behind the numbers.** The cover share, `0.6`, was chosen on 29 questions asked of the owner's catalog, as `CATALOG_COVER_SHARE.md` records. The close threshold was set on synthetic text.
- **An area a charter names in other words.** The check reads only the coverage text. An area a charter names in words the question does not use is not found by the check.
- **The topic within a vault.** The check names the topic rightly less often than the vault. On the seen questions and in the sealed reading that `CATALOG_COVER_SHARE.md` records, the expected vault was named for all 31 questions a page holds, and two of the six answers that named a topic of the one vault with two topics as covering named the other topic. A topic is `covered_by` only when its own coverage text covers the question. When only the vault's own text covers it, the vault is `home`; a topic of it that is close is listed among the entries and named in the ready report, which says where a report would be filed, not that the topic holds the answer.
- **Short words and question words are dropped.** The builder drops every word of fewer than three characters and its list of common question words. A question left with no content word, such as "What is AI?", lists no entry and is answered with no vault near, whatever the vaults hold.
- **Covered is not answered.** "Covers" means a coverage text holds enough of the question's words, by weight or by the floor, not that its pages hold the answer. The check routes; it never answers.
- **Stale follows every commit.** A vault reads stale after any commit on its default branch, even one that changes nothing the catalog shows, until the next build. Stale is a state to rebuild, never an alarm.
- **Committed state only.** The build reads each vault's default branch at its newest commit. Claims, refused work, other branches and uncommitted files are not read.
- **The repository is what `origin` says.** The catalog contacts no remote; an address may be private, wrong or unreachable. A remote under another name is not read. In an http or https address the whole user part is removed. In an address of another scheme the password is removed and the user name kept; the query and the fragment are removed from every address with a scheme. A credential carried in any other form or place is not detected. An address handed to a remote helper (`hg::https://...`) is read by the same rule after the helper's name. An address with a scheme whose host and port cannot be read (a port that is not a number, or a port with an `@` further on in the address) is listed with no repository: git cannot use it as meant, and what stands where the host belongs may be part of a password. White space around an address is not part of it.
- **Hand edits.** knotica's own units refuse to write the catalog. A person editing its files or its git by hand is not stopped. A change to a file the build generates is shown as changed by hand and undone by the next build; a hand commit that changes only `log.md` or the format record, or changes nothing, is not reported.
- **A moved catalog.** A catalog folder moved or removed by hand leaves its registration in the configuration; the check and the overview then say the catalog cannot be read.
- **Principals are declared, not proven.** The class of the charter's act stops an honest agent's mistake, not forgery. A commit made by hand on the default branch can change the charter, its stamp included.
- **An older build.** A knotica build from before this change does not know the vault's charter: its merges do not protect it, and it may write over a vault where this build would refuse.
- **The person-only rule covers the catalog alone.** Creating and registering the catalog is refused to every caller that is not a person. `vault add` and `vault create`, which also put a vault in a machine's configuration, keep their class.
- **Reading heads is not opening.** The check reads each configured vault's newest commit to say whether the catalog is current; it reads no vault's content.
- **A default set by hand to the catalog.** The commands that work through the default vault (`improve compile`, `improve promote`, `improve loop`, `fill discover`, `tend okf`, `tend migrate`, `tend doctor repair`) print only the setup hint when the default names the catalog. They write and bill nothing.
- **Git's own cherry-pick, rebase or revert.** A cherry-pick, rebase or revert stopped on a conflict is neither refused nor protected by the transaction.
- **A machine with no git identity.** The catalog's repository keeps a committer of its own (`knotica`) when the machine has no git identity at its creation, so its builds can commit; who acted is in each commit's trailers, as everywhere. Where the machine has an identity, that identity is the committer.
- **An approval moves a search score in its last digit.** Approving a vault's charter adds an entry to the vault's `log.md`, as every operation does, and an unscoped search counts that file's length. After an approval and a build, `search` answers the same pages in the same order, with scores within 0.001 of what they were.

## Error envelope

`ErrorCode` — 21 codes. 19 can appear as a hard `error` (`isError=True`); two ride on a
success envelope as warnings only.

A failure is `{"error": {code, message, fix, retryable}}`: `code` is one of the codes below,
`message` says what failed and why, `fix` is the next action, and `retryable` says whether the same
call can succeed later. One refusal adds a fifth field: `vault` with `action="overview"` answers
`NOT_CONFIGURED` with `cause`, one of `no_file`, `unreadable_file`, `invalid_file` or `no_vault`,
so a surface chooses its words from the cause, never from the message. No other refusal carries
`cause`, and a reader treats a value it does not know as a refusal that names none.

| Code | Meaning | Fix |
|---|---|---|
| `NOT_CONFIGURED` | No vault resolved. | `/knotica:setup` or `knotica init`. |
| `TOPIC_NOT_FOUND` | Topic doesn't exist. | Call `list_topics`, or `learn action=create_topic`. |
| `PAGE_NOT_FOUND` | Page doesn't exist (message lists nearest matches). | Call `search` in this topic. |
| `RESERVED_NAME` | Wrote to a reserved top-level name. | Choose a different name; use `index_entry` on `write_page` for the catalog. |
| `SOURCE_EXISTS` | `store_source` citation key exists with different content. | Use a different citation key — sources are immutable. |
| `INVALID_FRONTMATTER` | Frontmatter or JSON payload malformed. | Add/fix the named fields. |
| `LOCK_BUSY` | Vault mutation lock held by another operation. | Retryable — retry in a moment. |
| `GIT_ERROR` | Git operation failed. | Run `knotica tend doctor`. |
| `INVALID_CURSOR` | Stale/malformed/wrong-filter pagination cursor. | Restart the search without a cursor. |
| `INVALID_ARGUMENT` | Generic bad argument (empty required field, out-of-range, bad enum). | Correct the named argument and call again. |
| `LLM_API_ERROR` | Headless LLM call failed. | Retryable for transient statuses; not for auth rejections. |
| `SEARCH_API_ERROR` | Search-provider call failed. | Retryable for transient statuses. |
| `SUGGESTION_NOT_FOUND` | `suggestion_id` not in queue. | Call `fill action=suggestions_read`. |
| `SUGGESTION_NOT_APPROVED` | Action requires `approved` status. | Approve first: `fill action=suggestions_review suggestions_review_action=approve mode=apply`. |
| `NOTE_NOT_FOUND` | `note_id` not in topic. | Call `tend action=notes notes_action=list`. |
| `GOAL_NOT_FOUND` | `goal_id` is no goal of the topic, or the topic has no goals. | Call `improve action=goals goals_action=read` for this topic to see current goal ids. |
| `CLAIM_HELD` | A claim named a work item that already has an open claim, or whose name cannot sit beside an open claim's. Nothing was claimed. | Choose another work item, or continue the open claim on its candidate. |
| `UNCLEAN_EXIT` | `end` met one or more conditions of an unclean exit, each named in the message. Nothing was written. | Fix each condition the message names, then call end again; a dry run lists them. |
| `ACCESS_DENIED` | The call's principal has not been granted the capability class the operation needs; nothing ran. | The call needs a principal that has been granted this capability class; ask a principal that holds it to make the call. |
| `WRITER_FLOOR` | The vault's writer floor, in its `.knotica/format.json`, is above this build's format level, or this build cannot read that record. Nothing was written. | Run a build at or above the vault's writer floor; this build may read the vault and may not change it. |
| `RECORD_UNREADABLE` | A stored record a write would replace cannot be read, so it is kept as it is. Nothing was written. | Restore the record from the vault's history, or remove it by hand, then call again. |
| `SECRET_SCRUBBED` | **Warning only** — write succeeded, a secret was redacted. | Review the redacted spans. |
| `ANCHOR_DEGRADED` | **Warning only** — note saved, anchor pin weak/unprovable. | Call `tend action=notes notes_action=read`; re-capture naming a more specific page. |

`LOCK_BUSY`, `LLM_API_ERROR`, and `SEARCH_API_ERROR` are the retryable codes (the latter two
default `retryable=True` but can be raised `retryable=False` for non-transient failures like auth
rejections).
