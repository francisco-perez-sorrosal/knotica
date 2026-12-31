# Architecture Guide

<!-- Developer navigation guide. Every component name and file path here is verified against the
     codebase; only what exists on disk is listed. Design rationale, invariants, planned components,
     and the data-flow narratives live in .ai-state/DESIGN.md, which is the design canon.
     Created by systems-architect; updated by implementer; verified by doc-engineer at checkpoints. -->

## 1. Overview

| Attribute | Value |
|-----------|-------|
| **System** | Knotica — an AI-maintained, compounding knowledge wiki |
| **Type** | Stateless MCP server + CLI over a versioned Obsidian vault; Claude plugin |
| **Language / Framework** | Python 3.12+ (uv) / official `mcp` SDK (`FastMCP`) |
| **Architecture pattern** | Hexagonal, single-mutation-core |
| **Last verified against code** | 2026-12-28 |

Verification is not a promise about a manual pass. `scripts/check_architecture_coverage.py` runs on
every `make verify` and fails when a package's module count drifts from `.ai-state/DESIGN.md` § 3a's
inventory, or when any `src/knotica/...` path cited in either architecture document stops resolving on
disk. Paths outside `src/knotica/` — `dashboard/`, `commands/`, `.claude-plugin/` — are ungated and
remain a matter for review.

Knotica is an AI-maintained markdown wiki in an Obsidian vault. The **Claude client's LLM is the brain**
for interactive work; the server exposes deterministic tools and holds no session state. Every vault
mutation flows through a single `VaultTransaction` — flock, buffered secret-scrubbed writes, atomic
apply, log append, and exactly one git commit.

## 2. System Context

![System context — the user works the vault through a Claude client and through Obsidian; Knotica reaches the vault git repo, the Anthropic Messages API, and the source-discovery APIs](diagrams/architecture/rendered/context.svg)

*Source: [`diagrams/architecture/src/architecture.c4`](diagrams/architecture/src/architecture.c4). Four
views are rendered — `context`, `components`, `adapters`, `selfImprovement`. Regenerate with
`scripts/diagram_regen.sh`, which pre-commit runs on any `.c4` change.*

A user works the wiki through a Claude client (Code or Desktop) and reads or edits it directly in
Obsidian. The client reaches the knotica MCP server; the user also runs the `knotica` CLI. Both write
the vault — a separate git repo — only through `core.transaction`. Headless paths reach the Anthropic
Messages API; gap-fill discovery reaches you.com and OpenAlex. Deployment is out of scope (local-only).

## 3. Components

<!-- aac:generated source=docs/diagrams/architecture/src/architecture.c4 view=components last-regen=2026-08-05 -->

### 3a. Structural components

![Components — adapters (mcp_server, cli, dashboard, service, plugin layer) above the core, which dispatches to operations, notes, evals, programs, discovery and search, with store at the innermost layer](diagrams/architecture/rendered/components.svg)

Two scoped views project narrower slices of the same model:
[adapters and the single mutation path](diagrams/architecture/rendered/adapters.svg), and the
[self-improvement loop](diagrams/architecture/rendered/selfImprovement.svg).

| Component | Responsibility | Path |
|---|---|---|
| `store/` | `VaultStore` protocol + `LocalFSStore` — atomic temp+rename primitives, a read-only symbolic-link query (`is_linked`), a read-only `location` query (where a path resolves, relative to the vault's root, every link followed), a read that refuses anything but a regular file and the path-escape boundary (`PathOutsideVaultError`). No git, log, or schema knowledge | `src/knotica/store/` |
| `search/` | `SearchBackend` protocol + `RipgrepBackend`, ranking with live Okapi BM25 (k1=1.2, b=0.75, no index, byte-size length proxy). Falls back to a pure-Python markdown walk when `rg` is absent — both engines only choose candidate files; counting, snippets, and scoring run in one shared pass, so results match either way. `cursor.py` is the opaque pagination token (query + sort + offset + families, fail-closed); `retrieval.py` is the headless key-term retrieval both answer paths share | `src/knotica/search/` |
| `core/` | Vault semantics and the sole mutation path: `transaction`, `lock`, `vcs` (with `vcs_history`, its read-only history queries, and `vcs_refs`, the bundle and the guarded branch move, `vcs_content`, the content reads: a path's link state, a file's text at a commit, `origin`'s address and the default branch's tip, all mixins `VaultVcs` inherits), `scrub`, the vault vocabulary (`config`, `config_write`, `schema`, `page`, `links`, `lint`, `records/` (the per-family record package; `records/noise.py` holds a noise measurement, one immutable JSON file under `<topic>/.knotica/noise/`), `errors`, `template`, `vault_layout`, `topics`, `jsonl`, `vault_charter` (a vault's charter at `.knotica/charter.json`: its types, `validate_draft`, `parse` and `render`; its one writer is `core/operations/vault_charter_approve.py`)), and the shared read/aggregate substrate both CLI and MCP render from (`status`, `status_lanes`, `status_counts`, `status_attention`, `attention_signals`, `topic_trend`, `last_activity`, `status_noise`, `doctor`, `metrics`, `prompts`, `datasets_inventory`, `golden_review`, `index_catalog`, `vault_metadata_tree`, `vault_scaffold`, `ingest_activity`, `text_reflow`, `baseline_probe`, `source_inventory` — the stored-source URL-identity set the gap-fill drain dedups discovery against). `principal.py` holds the `Principal` value (kind, id, surface), its boundary parser `parse_declaration` and the constants for the owner default and the scheduled loop; it imports only the standard library. `operation_classes.py` holds the closed types of every operation that makes a commit (each member carries its trailer value and whether it is a person's decision or a record), the renderer of the four-line trailer block and the total reader that returns `None` for any block that is not complete and valid; it imports only the standard library and `principal`. `touch_metric.py` computes human touches per merged change: `read_touch_metric` makes one `git log` read of the default branch through `vcs_history.VaultHistoryQueries.commit_rows` and hands the rows to the pure `compute_touch_metric`, returning `Measured` or `Unavailable` (any history failure) and never raising; it imports only the standard library and the core. `capabilities.py` declares the capability class of every unit of work (published tool, action, form, command, mode of `improve loop`, the scheduled pass) as immutable data; it imports only the standard library and `operation_classes`. `access.py` holds `decide`, the pure decision of whether a principal may act on a unit, returning a `Refusal` or `None`; it imports only the standard library, `capabilities` and `principal`. `comparison.py` holds `decide`, the one pure decision of whether a reading is better, worse or within noise of its reference, in standard errors of the comparison, and the fifteen members (`Member`, `MEMBER_RULES`) that are the only places a scalar is compared with a baseline; it imports only the standard library. `band.py` holds the topic's `Band` (the spread a person put into use and its multiples), whether it applies now (`band_status`), the one assembly of a member's comparison (`comparison_for`) and the one rendering of a band for a report. `noise_stats.py` is the statistics of a repeat measurement, in the standard library alone. `status_attention.py` is the `wiki_status` attention view: `attention_status` reads every topic's row (`attention_row`, small file reads only, the loop state and the golden set in force read once by its caller) beside the vault's last lint and the one history read of the touch metric, and imports no canary file, taking the alarm from `status_canary`. `attention_signals.py` is what needs a person's attention as data, in the standard library alone: the nine signal kinds in the order their rows are given, each kind's urgency and lane in one table checked total at import, `signals_of` (the rule, over the facts an attention row read) and the counts of rows by urgency. `topic_trend.py` is a topic's trend, the comparison's fifteenth member: the newest evaluation record against the one before it, unknown with one closed reason (`no_record`, `one_record`, `not_comparable`, `no_band`, checked in that order) before any comparison, and otherwise `rising`, `falling` or `level` decided through `band.comparison_for` and `comparison.decide`; it reads nothing, taking the two records, each generation's dataset digest and the band status from its caller, and renders a known direction with no `reason` key. `last_activity.py` is when a vault and each of its topics were last touched, by kind of author: `read_last_activity` makes one read of the default branch through `vcs_history.VaultHistoryQueries.activity_rows` and the pure `fold_activity` keeps, for the vault and for each topic named (matched on the bytes git stored, a topic counting only the commits whose change touches its folder), the greatest committer time of each of the four principal kinds and of `unattributed` (a commit whose trailer block is not complete, read as the human-touch metric reads it), `None` for a kind with no commit; a history that cannot be read gives `ActivityUnavailable` and never an exception; it imports only the standard library, `principal`, `operation_classes`, `vcs` and `vcs_history`. `overview.py` is the cross-vault answer as a value and its one renderer: a vault and a topic are each read or a hole (a topic hole holds a name and a reason and cannot carry a score), a vault's `attention` is its topics' signal rows counted by urgency, computed and never stored, `score_of` builds a `Score` only from a record `is_evaluation` accepts (not a baseline probe's, with examples, a finite scalar), and `render_overview` is the one place the answer becomes plain values; it reads no file and no clock, and imports only the standard library, `config`, `attention_signals`, `topic_trend`, `last_activity`, `metrics` and `records`. `overview_read.py` is its reader, which gathers and guards and computes nothing of its own: `read_topic` reads one topic's loop state and golden set in force once each, its metrics window (paged back only while the newest window holds fewer than two evaluation records), the dataset digest of its two newest evaluations' `manifest.json` under `<topic>/.knotica/eval-runs/gen-<N>/` (a missing, unreadable, malformed or linked manifest is no digest, so the trend is `not_comparable`, never a hole) and its attention row through `status_attention.attention_row`, which pays the canary's report once; the score, band, trend and activity are then built by `overview` and `topic_trend`. One guard wraps the gathering alone: `READ_FAILURES` (`OSError`, `GitError`, `UnicodeError`, `ValueError`, a git timeout), declared once, is what it turns into a `TopicHole`, logged at warning level with the vault, the topic and the exception; any other exception, and any raised by the pure half, fails the call. It writes nothing, takes no lock and keeps nothing between calls. `status_noise.py` is what `wiki_status` reads beside the gate: the band in use, the gate's verdict, the baseline's run count and the recorded measurements. `process_model.py` declares the six process lanes (`home`, `learn`, `answer`, `improve`, `fill`, `tend`), each non-Home lane's ordered stage rail, which verb acts at which stage, and how every lane-less verb is classified — the one declaration each lane surface projects from. `retrieval_diagnostics.py` holds the closed sets of the retrieval diagnostic (six outcomes, four causes, four skip reasons), `CAUSE_FOR_FAULT_CLASS` (the one-way mapping from the fault classifier's classes to a cause, as data) and the two boundary parsers: `parse_manifest` turns a decoded `manifest.json` into a `ParsedManifest` or names the one reason it cannot be read, and `parse_golden` turns a golden set into each question's distinct cited pages; it imports only the standard library and the record parser, never `gap_classifier`. `retrieval_diagnostics_read.py` is its reader: `read_diagnostics` lists a topic's `gen-<N>` entries under `<topic>/.knotica/eval-runs/` (the newest 100 by default, at most 100; only a real folder reached through no symbolic link is read, which the store's `is_linked` decides, and a file or link so named is listed skipped), reads each `manifest.json` through the store, and reads the golden set and the cited pages at the commit the manifest's `corpus_ref` names through `vcs_history` (at most two git processes per generation: the golden read, then the batched object check or, when the golden read fails, the commit check, plus one for each cited name holding a line break, which cannot travel on a line of git's input), so a later freeze or ingest never rewrites an earlier evaluation; `refused_argument` is the one rule for a call's `generation` and `limit`, which each surface phrases in its own words. It starts no process of its own, writes nothing and keeps nothing between calls. `named_paths.py` is the one seam that reads a path something else names (a caller, a page's link, a note's anchor, a review row), described in § 3d; `vault_layout` holds the pure predicates it uses, `is_dot_location` and `is_canary_location`, and the canary folder's name `CANARY_DIR`. Also holds the loop, compile, and gap-fill clusters — see § 3b. The unattended-writers modules: `writer_floor` (the floor a vault's `format.json` sets, checked before each write), `format_level` (this build's level), `kept_whole` (the overlay that keeps the fields of a machine record this build does not know), `autonomy` (a topic's `autonomy.json` switch), `code_freshness` (the fingerprint of the code on disk, checked by the daemon each cycle), `unattended_facts` and `unattended_read` (the attention rule's terms over one vault's history, and the reader that builds them), and `repair_plan` (the repair's scenario table and the plan taken from it). Goals and the session layer add three modules: `hot_layer` (a topic's hot layer, `<topic>/.knotica/HOT.md`: a 2,048-byte cap, a 1,536-byte soft level, the writer's stamp, and the read that cuts an over-cap layer at a line boundary), `hot_print` (the session-start section, every content line quoted, within 4,096 bytes for the whole output) and `progress_journal` (the grammar of `<topic>/.knotica/progress.md`, pure); `core/goals/` holds a topic's goals: `record` (the two records' types, parser and renderer), `verdict` (the citation rule and the moves of a goal's check state), `approval` (the charter step's validation and drafting rules), `project` (the one projection from the goals records to every shape that answers a caller), `read`, `source_names`, `check` and `check_run` (one check, and the command line's capped run), and `pre_canary` | `src/knotica/core/` |
| `core/catalog/` | The vault catalog: a generated git vault that lists every configured knowledge vault. Thirteen modules and `__init__.py`: `listing` (the listing's types), `index_sections` (a vault's `index.md` read into sections), `address` (the origin address rule, with no credential), `gather` (reads each knowledge vault at its default branch), `stamp` (`.knotica/catalog.json`, what each build listed), `render` (the catalog's pages, byte for byte), `build` (look first, then one transaction), `create` (the person-only creation), `offer` (what a build or check answers when no catalog is registered), `state` (each vault's standing with the catalog), `coverage` (the answerability check), `thresholds` (the cover share, and the close threshold as the falsifier's cover threshold times the close fraction), `guard` (the one-writer guard). Paths: `src/knotica/core/catalog/listing.py`, `index_sections.py`, `address.py`, `gather.py`, `stamp.py`, `render.py`, `build.py`, `create.py`, `offer.py`, `state.py`, `coverage.py`, `thresholds.py`, `guard.py` | `src/knotica/core/catalog/` |
| `core/operations/` | The mutating operations. Twenty open a `VaultTransaction`, once per call: `write_page`, `goals_record` (the one writer of a topic's `goals.json` and `charter.json`), `hot_write`, `progress_append`, `store_source`, `create_topic`, `curate_example`, `migrate`, `guillotine`, `capture_note`, `reanchor_note` (`reanchor`/`detach`/`archive`), `reflow_sources`, and `record_noise`, which writes one immutable noise measurement record and refuses a path that exists. `vault_charter_approve` is the one writer of a vault's charter (`.knotica/charter.json`) and a person's act. `adopt_canary_band` is the one writer of the canary's `state.json`, and `record_canary` is the one writer of a canary look, a reading or a measurement: it numbers the look inside the vault's lock with a builder the caller hands it (`canary-record` and `canary-noise-record`, both a person's), refuses a record that names another principal than the one committing, and refuses a path that exists. Three carry none of their own — `doctor_repair`; `promote_note`, which delegates to `curate_example` or `gapfill.report_gap`; and `adopt_band`, which writes through `loop_state.write_loop_state` as `band-adopt`, pooling the named measurements into the topic's band (or, naming `none`, taking it out of use) after refusing every request a band may not rest on. `candidate_scope.py` is a routing helper that sends a write onto a candidate worktree. `switch_autonomy` is the one writer of a topic's `autonomy.json` (the `autonomy` operation, a person's act), and `switch_floors` of its `floors.json` (`floors-switch`, a person's act). `record_floor_verdict` is the one writer of the records of candidates' verdicts (`floors-verdict`). `unattended_repair` previews and applies the repair of unattended writes; its apply, a person's act, opens one `unattended-revert` transaction for the restore under the vault's mutation span, and `unattended_repair_read` holds its reads, which write nothing. | `src/knotica/core/operations/` |
| `core/floors/` | The deterministic floors: four checks that call no model (`traceability`, `quotations`, `structure`, `preservation`), each a function of a `Change` (two snapshots of the vault and the trials on its base), with the size measure (`sizes`) beside them. `change` holds the input types, `verdict` the answer types and the published shape, `folding` when two texts read the same, `passages` the one parser of a page, and `judge` puts one verdict together (a floor that raises reads doubtful for itself alone). `read` builds a `Change` from commits by object id and `replay` judges each commit of the default branch's own line that changes a page against its first parent; of the package only these two touch git. `audit` draws the seeded list of verdicts a person reads. Nothing here writes; the command below is its one caller | `src/knotica/core/floors/` <!-- aac-override: rows for built modules; the component diagram shows nothing of this size --> |
| `core/vcs_trees.py` | `VaultTreeReads`, a mixin `VaultVcs` inherits: `tree_entries` (a commit's whole tree with object ids), `read_objects` (the exact bytes of many objects by id, in one git process), `line_commits` (the first-parent line with what each commit changed and its trailer block) and `last_writer` (the newest commit that wrote a path as it stands). It writes nothing, takes no lock and reads nothing that is checked out | `src/knotica/core/vcs_trees.py` |
| `store/tree.py` | `TreeStore`, a read-only `VaultStore` over a tree held in memory, so lint reads a commit as it reads a folder; the structure floor is its caller. No link is followed, an entry with no text is no file, names compare as written, and a write or a delete is refused | `src/knotica/store/tree.py` |
| `core/notes/` | Notes overlay model: `anchor` (document + append-only anchor history), `resolve` (the read-time resolution ladder), `candidates` + `scoring` (fuzzy candidate generation and scoring), `supersession` (page-replaced vs passage-reworded), `reconcile` (post-merge drift-queue notification), `store` (read-only enumeration); `store` and `reconcile` read an anchor's page, at the head and at a commit, through `core/named_paths.py` | `src/knotica/core/notes/` |
| `mcp_server/` | FastMCP adapter: 21 registrations — 13 Tier-1 flat tools, `vault`, `open_dashboard`, and 6 process-lane dispatchers (`tools_dispatch_<lane>.py`, generated from `core/process_model.py` by `tools_dispatch_lane_common.py`) — plus resources and prompts. The operator verbs the lanes absorbed keep their `@mcp.tool` registration as the lane handler seam but are not registered on the server. `vault_ctx.py` resolves config per call and maps house errors to envelopes; `envelope.py` holds the read/write mapper split. `tool_params.py` declares one grounded `Annotated` alias per parameter meaning (schema description + advisory enum), which the lane call shapes inherit; `lane_next.py` projects the success envelope's `next_stage` block from `core/process_model.py`. `tools_dispatch_vault.py` serves the `vault` dispatcher's `overview` action (read-only, no vault argument): `core.overview_read.read_overview` gathers and `core.overview.render_overview` renders, so the CLI's `overview --json` and the dashboard's overview show one answer. `tools_dispatch_vault_catalog.py` serves the five charter and catalog acts of the `vault` tool (`charter_read`, `charter`, `catalog_build`, `catalog_create`, `coverage`) through `charter_read_payload`, `charter_payload`, `catalog_build_payload`, `catalog_create_payload` and `coverage_payload`. Delegates every mutation to `core.operations.*`. Named `mcp_server` to avoid shadowing the `mcp` SDK (`dec-009`) | `src/knotica/mcp_server/` |
| `cli/` | `knotica` console entry point — a self-registering registry whose `COMMAND_NAMES` tuple is the single declaration of the **top-level** subcommand set: `init`, `desktop`, `mcp`, `status`, `overview`, `prompt`, then the six process lanes `home`, `learn`, `answer`, `improve`, `fill`, `tend` (spliced in from `core/process_model.py::LANES`, not restated), then `service`. Ten command modules are re-parented one level deeper by a lane's `LaneCommand`, unchanged — `configure(subparsers)` is depth-agnostic. `DEPRECATED_TOP_LEVEL` maps every old top-level invocation to its new one; `main` rewrites a matching argv prefix and warns on stderr. `eval_repeats.py` is the command-line flow of `improve eval --repeats` (validation, preview, table, JSON, exit statuses). `diagnose.py` holds the `improve diagnose` command (its parser, its `run` and its exit statuses) and the two plain-text tables of the retrieval diagnostic, a window of generations and one generation in detail, as pure functions over the rendered answer. `overview.py` holds the `overview` command: `--json` prints the `vault` tool's overview answer as it is, and the table is a pure function of that answer and a clock. `vault.py` holds the `knotica vault` group: `charter` (with its `approve` subcommand), `catalog` (with its `create` subcommand) and `coverage`. `common.py` holds the Console, exit codes, `LaneCommand`, and the stdout=data / stderr=messages split; exit codes 0 to 6, where 6 is access denied | `src/knotica/cli/` |
| `evals/` | Frozen-corpus evaluator: clones at a pinned SHA, scores a held-out golden set through `dspy.Evaluate` over a baseline runner and a cached LLM-as-judge, composes one scalar, appends a `MetricsRecord` to the *clone*. `error_capture.py` classifies a per-example exception; `train_bootstrap.py` cold-starts a topic's `qa.jsonl`; `lexical.py` scores the compile post-eval comparison. `harness/repeat.py` plans and runs a repeat measurement: K cold evaluations at one commit, with the cost previewed and capped by a confirmed amount. `harness/score.py` is the core of an evaluation that persists nothing: `score_set` clones the vault at a commit into a scratch folder, scores a set of examples there and removes the folder on every exit the process reaches, and `run_eval` and a canary look both go through it; `harness/scratch.py` is the one module that makes the evaluation's scratch folders. `anthropic`/`dspy` live in the `evals` extra and import lazily | `src/knotica/evals/` |
| `evals/canary/` | The canary holdout's package, built from its seal outward: a second frozen set per topic in `<topic>/.knotica/canary/`, apart from the golden set. `seal.py` holds the canary folder's and files' names, the closed sets (why a canary cannot be loaded, a candidate's verdict and drop reasons, the five flags, what stopped a generation), the newtypes and the question line, whose `id` is a hash of its own text and which `parse_canary_line` refuses when it disagrees, naming the line and none of its text and which cannot be built with an id that disagrees or a field left empty. `seal.py` also holds the check that a canary is in force: it reads the manifest and the set once each, hashes the set's decoded text (a rewrite of line endings alone is not seen, as for the golden set) and opens no line of it as a question, so a report may call it. `load.py` is the one place a canary's questions are parsed, for the canary's own acts: it parses the text the check hashed, and refuses a canary that is present and cannot be used with its reason, never any text of it. `__init__.py` re-exports only the seal's names, so importing the package loads nothing of the `evals` extra. The normalisation behind every disjointness check, `question_digest`, and the words it hashes, `normalised_words`, are in `src/knotica/core/records/qa.py`; a mark that combines with a letter or a digit stays in its word. `select.py` is the order generation asks about the records in, from values alone (SHA-256 over the seed and the keys, so it is the same on every machine), and `checks.py` the five flags and the one equal-text drop, both pure. `prompts.py` holds the packaged instructions of the generator and the two reviewers, the builders that give each call only what it may be shown, and the parsers that turn a reply into a closed value (a reply outside the format carries nothing of itself). `generate.py` plans a generation: the commit, the sources read from a clone removed on every exit, the order, the estimate and every refusal before a request, with no request made. `spend.py` is the walk's money: the one client, the tokens every response reported (a reply the API billed and the client would not hand over included) and the rule that starts no call whose ceiling would pass the confirmed amount. `walk.py` runs a confirmed plan one candidate at a time and stops at the target, the confirmed amount, the end of the records, a failed call or an interrupt, keeping what it wrote; it reads who stored each record from `VaultHistoryQueries.first_parent_line` and `records_added` in `src/knotica/core/vcs_history.py`. `staging.py` writes and removes the two local files, the canary's only raw writes (`ensure_ignored` appends to the vault's own `info/exclude` when git would not already ignore them). `sheet.py` lays out the review sheet, a pure function of the staging file and the summary. `signing.py` computes the summary a person signs and the one text its digest is taken over, which is the text the freeze stores. `freeze.py` is the freeze: one `canary-freeze` transaction, then the local files go, and a rerun after a stop between the two commits nothing. `summary.py` holds the summary's types; `output.py` the act's closed output values and the one `render` every canary act prints through, with `tables.py` its layouts and `refusals.py` the closed refusal reasons with their sentences; `quiet.py` seals the process's channels (logging, warnings, both output streams and the two descriptors) for the span of an act and imports nothing of knotica. The commands are `src/knotica/cli/eval_canary.py` (the flags, the misuse list, the generation's plan and run, the handling of the interrupt, and the end of the process inside the sealed span when an act leaves a worker thread running), `src/knotica/cli/eval_canary_looks.py` (the two look modes: planning, preview, refusal and the real client, with SIGINT, SIGTERM and SIGHUP handled as one interrupt) and `src/knotica/cli/datasets.py` (the freeze); all print through `render` alone, inside the one sealed span. A merge may not change a file of a canary folder or the golden review's reviewed file (`merge_refusal` in `src/knotica/core/vault_layout.py`). A look is built from `look_plan.py` (the commit, the pairing, the estimate and every refusal before a request, with no request made; `look_estimate.py` the estimate's three bases and `look_inputs.py` what the decision reads from the vault), `scored.py` (answers and grades the questions once, in this process, behind an accounting client that also counts a reply the API billed and would not hand over, and whose guard starts no call once the act is stopped or the spend has reached the amount, and waits up to fifteen seconds for the calls in flight after a stop; it returns scores and answer digests only), `look.py` and `measure.py` (the two acts: score outside the lock, decide, commit through `record_canary`, and return only what the committed record holds) and `look_output.py` with `look_tables.py` (their closed output values and layouts, printed through `render` like every canary act). The canary's records are `core/records/canary.py` (a reading, a sum of a scored and an unscored look with the alarm's decision inside it) and `core/records/canary_measurement.py`; `core/canary_looks.py` reads them, from the working tree for a preview and a report and from a commit for the writer, counts looks per canary set and orders them by their number; `core/canary_comparisons.py` assembles the alarm's two comparisons through the one decision; `core/canary_alarm.py` decides the alarm at a look, from one ordered tuple of reasons. `core/canary_alarm.py` also answers the topic's alarm on read, from the recorded looks and the reasons that depend on no look, decided again on what is stored now; `core/canary_words.py` holds every sentence an alarm is reported in, built from closed values only; `core/status_canary.py` builds the one `canary` report object every surface carries (`wiki_status`, `knotica status --json`, `metrics_read`, the evaluation's table and JSON, the attention view) and reads the main side over the whole history of `metrics.jsonl`; `core/canary_band_stats.py` is the band's seeded upper bound; `evals/canary/alarm_tables.py` is the adoption's and the alarm's closed output; and `core/operations/adopt_canary_band.py` is the only writer of the canary's `state.json`, through one `band-adopt` commit. `scripts/canary_holdout_numbers.py`, with `scripts/canary_holdout_rates.py` and `scripts/canary_holdout_looks.py` beside it, computes the record's numbers and lists every look offline from a vault's canary records | `src/knotica/evals/canary/` |
| `programs/` | The DSPy query program — MIPROv2 with a bootstrap fallback, recording `optimizer`/`fallback_reason` on the artifact — plus `CompiledRunner`, selected by `query_engine` behind the single `query` tool | `src/knotica/programs/` |
| `discovery/` | Pluggable source discovery: a `SearchProvider` protocol with an httpx-REST adapter (`YouComProvider`, the sole adapter), a provider-agnostic OpenAlex enrichment pass (batched by DOI, ≤50/call), and a deterministic metadata-only reputability scorer. `normalize.py` is the identity leaf — DOI when present, URL otherwise. No vault access, no LLM, off the MCP cold-start path | `src/knotica/discovery/` |
| `okf/` | Native OKF conformance. One format model (`constants`, `slug`, `datetime_fmt`, `frontmatter`, `links`, `index`, `log_fmt`) with three verbs over it: `check` validates read-only, `export` writes a bundle **outside** the vault and tests each attachment's location through `core/named_paths.py`, `repair` normalizes the live vault through `core.transaction` — the package's only mutator. Reached from `knotica tend okf` and the `vault_health` dispatcher | `src/knotica/okf/` |
| `guillotine/` | Memory Guillotine — claim-level retraction, demotion, and evidence audit. A read-only pipeline: `search` finds mentions (excluding its own reports by default; `--include-reports` opts back in), `classify` assigns a `PassageRole`, `score` recommends a verdict against published thresholds, `patch` renders a unified diff, `report` renders the artifacts, `runner` composes them. It never rewrites page prose — the diff is evidence for human review. Persistence lives outside the package in `core/operations/guillotine.py` | `src/knotica/guillotine/` |
| `service/` | Loop-watcher OS-service lifecycle. `manager.py` puts launchd (macOS, live-verified) and systemd `--user` (Linux, code-complete but untested — `status().verified` reports which) behind one interface with an injectable runner. `__main__.py` is the daemon the unit runs: it loads `~/.config/knotica/.env` for keys not already set, then supervises, in one process, **every topic a person switched on** in every configured vault, reading the switches each cycle so a topic switched on after install needs no reinstall; it ends with status 75 when the code on disk changed, and the unit restarts it | `src/knotica/service/`, `src/knotica/service/templates/` |
| Dashboard | Single-file Preact MCP client mounted two ways: as an MCP App (`ui://knotica/dashboard` + `open_dashboard`) and over HTTP (`knotica mcp --http`). Two levels. The **overview** (`dashboard/src/overview/`) is one card per configured vault, drawn from one `vault action=overview` answer and kept fresh on its own visibility-paused read; selecting a vault there is view only. The level is declared in `dashboard/src/paneRouting.ts` (`Level`, `resolveLevel`, `levelAddress`), not in `core/process_model.py`, and the bare address is the overview. The make-default control (`dashboard/src/overview/MakeDefaultControl.tsx`, armed before it fires) is the only act of the dashboard that moves the configured default, through `vault action=use`; the dashboard never follows a default changed elsewhere. Below the overview, `dashboard/src/VaultLevel.tsx` shows one vault through six navigation surfaces, all process lanes: `Home`, `Learn`, `Answer`, `Fill`, `Improve` and `Tend`, over shared rail infrastructure. No standalone panes remain — each lane stages its workflow as an ordered rail of stages with state derivation and armed-confirm affordances for two-phase actions, and every legacy `?pane=` key degrades to the lane that absorbed its work. Within a vault `Home` is the default landing (omitted `?pane=`, MCP-App mount naming a vault or topic with no `lane` argument, and any unrecognised value; a bare address opens the overview instead) and the one rail-less lane: a flat cross-topic attention inbox that routes into the other five. The Preact source is the repo-root `dashboard/` tree; `src/knotica/dashboard/__init__.py` resolves the built artifact (wheel-packaged `app.html`, falling back to `dashboard/dist/index.html` in a checkout) so an installed user needs no Node toolchain. Both mounts import that loader — never the reverse. The `Improve` lane's Observe stage stacks four cards; the last, `Lost marks by cause` (`LostMarksByCause.tsx` over `LostMarksTable.tsx`), reads `diagnostics_read` at two moments only: when it opens on a topic or the topic or vault changes, and when the topic's newest generation rises from a known value | `dashboard/src/App.tsx`, `dashboard/src/paneRouting.ts`, `dashboard/src/VaultLevel.tsx`, `dashboard/src/overview/`, `dashboard/src/lanes/home/`, `dashboard/src/lanes/learn/`, `dashboard/src/lanes/answer/`, `dashboard/src/lanes/fill/`, `dashboard/src/lanes/improve/`, `dashboard/src/lanes/tend/`, `dashboard/src/lanes/laneRailState.ts`, `dashboard/src/lanes/ArmedButton.tsx`, `dashboard/src/lanes/HandoffStage.tsx`, `dashboard/src/lanes/hostCapabilities.ts`, `dashboard/src/lanes/visibilityPausedPoll.ts`, `src/knotica/dashboard/`, `src/knotica/mcp_server/app_ui.py`, `src/knotica/mcp_server/http_app.py` |
| Plugin layer | `.claude-plugin/plugin.json` (the manifest, and the MCP server's launch line: `uvx --from ${CLAUDE_PLUGIN_ROOT}${KNOTICA_EXTRAS:-} knotica mcp`), one `/knotica:*` alias per file under `commands/`, `hooks/` (non-blocking SessionStart pre-warm + nudges), and `skills/wiki-maintenance/`. Distribution runs through the external `bit-agora` marketplace | `.claude-plugin/`, `commands/`, `hooks/`, `skills/wiki-maintenance/` |

### 3b. Capabilities

Cross-cutting features composed from the components above; none owns a single directory.

| Capability | Where it lives |
|---|---|
| **Single-mutation vault write path** — flock → buffered secret-scrubbed writes → atomic apply → log append → one path-scoped commit | `src/knotica/core/transaction.py`, `lock.py`, `vcs.py`, `scrub.py`, `src/knotica/core/operations/` |
| **Autonomous loop lifecycle** — observe → gate → heal, per topic, on a clone | `src/knotica/core/loop.py` + `loop_observe.py`, `loop_gap_redirect.py`, `loop_state.py`, `loop_heartbeat.py`, `loop_progress.py`, `loop_factory.py`, `loop_promote.py`, `loop_retry_backoff.py`, `loop_attempt.py`, `loop_cadence_config.py`, `arena.py`, `arena_resolve.py`, `candidate_gate.py`, `branch_namespaces.py`, `branch_scoreboard.py`, `branch_delete.py`, `best_effort.py`; CLI `src/knotica/cli/loop.py` |
| **MCP tool surface** — 13 Tier-1 flat tools + `vault` + `open_dashboard` + 6 process-lane dispatchers (21 registrations) | `src/knotica/mcp_server/tools_dispatch_*.py`, `src/knotica/mcp_server/tools_dispatch_lane_common.py`, `src/knotica/mcp_server/dispatch_telemetry.py`, `src/knotica/mcp_server/tool_params.py`, `src/knotica/mcp_server/lane_next.py` |
| **Query compile & promote** — trainset → MIPROv2 on a clone → `compile/*` branch → review → promote | `src/knotica/core/compile_run.py`, `compile_state.py`, `compile_promote.py`, `compiled.py`, `query_engine.py`, `trainset.py`, `models_config.py`, `prompt_diff.py`; `src/knotica/programs/` |
| **Gap-fill spine** — diagnose → discover → approve → gated ingest | `src/knotica/core/gap_classifier.py`, `gapfill/` (the six-module drain/review/gate package), `gapfill_config.py`, `gapfill_session.py` (the read-only nine-state session projection), `source_gate.py`, `source_quarantine.py` (how a refused source is kept and pruned), `source_ingest.py`, `trial_merge.py` (a candidate's merge tried in a throwaway clone; nothing calls it yet); `src/knotica/discovery/`; `src/knotica/mcp_server/tools_suggestions.py`, `tools_source_ingest.py`; `src/knotica/cli/gapfill.py` |
| **Notes overlay** — capture → resolve → recall → correct → promote | `src/knotica/core/notes/`, `src/knotica/core/notes_config.py`, `src/knotica/core/operations/capture_note.py`, `reanchor_note.py`, `promote_note.py`; `src/knotica/mcp_server/tools_notes.py`, `tools_dispatch_notes.py`, `tools_dispatch_notes_read.py`, `tools_dispatch_notes_mutations.py`, `tools_dispatch_notes_common.py`; `dashboard/src/lanes/tend/DriftStage.tsx` |
| **Goals and the session layer** — a topic's charter and goals, approved by a person; a goal closes only by its check, which answers through `query`'s own path; the pass rate; a capped hot layer printed at session start; an append-only progress journal | `src/knotica/core/goals/`, `src/knotica/core/hot_layer.py`, `hot_print.py`, `progress_journal.py`; `src/knotica/core/operations/goals_record.py`, `hot_write.py`, `progress_append.py`; `src/knotica/mcp_server/tools_dispatch_goals.py`, `tools_goal_check.py`, `tools_dispatch_session.py`; `src/knotica/cli/goals.py`, `session_layer.py`; `dashboard/src/lanes/improve/GoalsCard.tsx`; `commands/charter.md` |
| **Deterministic floors replay** — `knotica improve floors replay` judges a vault's history by the four floors and prints each topic's verdicts and sizes. Flags, with defaults: `--topic` (every topic), `--vault` (the configured default), `--within` (`0` minutes: each commit alone; above 0, commits to one topic that close together are one verdict), `--seed` (no audit list), `--json` (off, text). Read-only: no commit, no file, no lock, no model | `src/knotica/cli/floors.py`; `src/knotica/core/floors/`, `core/vcs_trees.py`, `store/tree.py` <!-- aac-override: a capability row; the component diagram does not change --> |

<!-- aac:end -->

### 3c. Navigation

- Vault mutation → `src/knotica/core/transaction.py` (the single writer) and `src/knotica/core/operations/`.
- Storage → `src/knotica/store/`. Full-text search and BM25 ranking → `src/knotica/search/ripgrep.py`;
  pagination → `src/knotica/search/cursor.py`; headless retrieval → `src/knotica/search/retrieval.py`.
- Topic identity ("is this a topic?", "which topics exist?") → `src/knotica/core/topics.py`; its pure,
  store-free counterpart for *path* classification is `src/knotica/core/vault_layout.py`.
- MCP tools, resources, prompts → `src/knotica/mcp_server/`; per-call config resolution and error
  mapping → `src/knotica/mcp_server/vault_ctx.py` and `envelope.py`.
- CLI → `src/knotica/cli/`; the subcommand registry is `src/knotica/cli/__init__.py`.
- Eval harness → `src/knotica/evals/`; the instrument fingerprint → `src/knotica/evals/config.py`.
- Loop → `src/knotica/core/loop.py` and its siblings; CLI entry `src/knotica/cli/loop.py`.
- Query compile → `src/knotica/core/compile_run.py` and siblings; the DSPy program → `src/knotica/programs/`.
- OKF conformance → `src/knotica/okf/`; CLI entry `src/knotica/cli/okf.py`.
- A path something else names (a caller, a link, an anchor, a review row) → `src/knotica/core/named_paths.py` (§ 3d).
- Claim audit → `src/knotica/guillotine/`; its transaction-bearing wrapper is
  `src/knotica/core/operations/guillotine.py`; CLI entry `src/knotica/cli/guillotine.py`.
- Running the loop as an OS service → `src/knotica/service/`; CLI entry `src/knotica/cli/service.py`.
- A topic's goals, charter and check → `src/knotica/core/goals/`; their one writer → `src/knotica/core/operations/goals_record.py`. The hot layer and the session-start print → `src/knotica/core/hot_layer.py` and `hot_print.py`, printed by `src/knotica/cli/status.py`.
- Unattended writes: detection → `src/knotica/core/unattended_read.py`; repair → `src/knotica/core/operations/unattended_repair.py` (its reads: `unattended_repair_read.py`).
- Dashboard → `dashboard/` (Preact source), `src/knotica/dashboard/` (artifact loader),
  `src/knotica/mcp_server/app_ui.py` + `http_app.py` (the two mounts).
- Overview (the level above the lanes) → `dashboard/src/overview/` (`OverviewView.tsx` owns the reads, `VaultCard.tsx`,
  `TopicTable.tsx` and `ActivityHint.tsx` show the data, `MakeDefaultControl.tsx` is the one act); the server side is
  `src/knotica/core/overview_read.py` (reads, guards a topic it cannot read into a hole), `core/overview.py` (the answer
  as a value) and `core/attention_signals.py` (the one rule for what needs attention); the CLI is
  `src/knotica/cli/overview.py`.
- Lane rail state (pure, framework-free derivation — no Preact, no DOM, no fetch) →
  `dashboard/src/lanes/laneRailState.ts`, the shared state machine each railed lane renders from
  with its own markup; `dashboard/src/lanes/ArmedButton.tsx` is the shared armed-confirm control, `hostCapabilities.ts` decides
  what the embedding host can dispatch, and `HandoffStage.tsx` hands a billed cognitive step back to
  the client's own LLM as a slash command. `dashboard/src/lanes/visibilityPausedPoll.ts` polls at a
  fixed cadence and skips ticks while the tab is hidden, for a lane that owns a read the app-wide
  2 s poll does not make.
- Lane components → one directory per lane under `dashboard/src/lanes/`: `home/`, `learn/`,
  `answer/`, `fill/`, `improve/`, `tend/`. `home/` is the exception to the rail pattern — a flat
  cross-topic attention inbox (`dashboard/src/lanes/home/HomeLane.tsx` over the pure
  `attentionRows.ts`) reading `wiki_status(view="attention")` on its own 10 s visibility-paused
  cadence, with no rail and no stage components. Presentation two lanes share sits beside the tree
  (`dashboard/src/answerPresentation.tsx`, `dashboard/src/notePresentation.tsx`).

- Working sessions (`begin`, `claim`, `end`) → `src/knotica/core/session/`: `bearings` assembles the one answer and spells it on the wire, `bearings_parts` holds its parts, `recommend` chooses the one work item, `health` holds the twelve checks, `checkout` reads the checkout facts that checks 1 to 3 and the end's first three conditions share, `flight` reads the work in flight, `claim` and `end` make the two acts, `work_item` holds the names and closed sets, and `layer_answers` holds the hot layer and journal reads.
- Judgement of a session's work and of a source → `src/knotica/core/content_gate.py`, the one order both follow, dispatched from `candidate_gate.py`, which owns the merge (`merge_or_refuse`). The floors judge first, on the result of a trial merge, and once more just before the merge: `content_verdict.py` says which verdict stands and keeps its record, `verdict_shown.py` is the one shape in which it is shown, and `leftover_verdicts.py` finds a record that a killed writer left staged. `work_gate.py` and `source_gate.py` hold how each lands and is kept.
- `VaultVcs`'s branch, ref and worktree methods, and the session's reads of the repository's branches → `src/knotica/core/vcs_branches.py`, a mixin `VaultVcs` inherits.
- Per-run spend ceilings, readable without the evaluation package → `src/knotica/core/run_ceilings.py`; `knotica.evals.config` imports them from it.
- The `session` verb on the `improve` lane → `src/knotica/mcp_server/tools_dispatch_work_session.py`; the `knotica improve session` command group → `src/knotica/cli/work_session.py`.
- Plugin commands → `commands/begin.md` and `commands/end.md`.

### 3d. Paths something else names

`src/knotica/core/named_paths.py` is the one seam through which a path that a caller, a page's link, a note's anchor or a golden review's staging row names is read. A path in a dot location (a location, links followed, with a segment that begins with a dot) answers as a path that is not there. The rule, with its limits, is stated once in [`docs/reference.md`](reference.md#paths-something-else-names-dot-locations).

The seam, six functions:

| Function | What it is for |
|---|---|
| `named_exists(store, path)` | Whether the path exists and is not in a dot location. |
| `read_named(store, path)` | Its text, or `None`. |
| `read_named_at(vcs, ref, path)` | Its text at a commit, or `None`. |
| `named_commits(vcs, path, limit)` | The newest commits that touched it, `[]` for a dot location. |
| `is_dot_location(store, path)` | Whether a name is one, asked of the name and never of a file behind it. |
| `is_canary_location(store, path)` | Whether a name is at or under a topic's canary folder. |

A path is tested as written first: folded lexically, and when that is a dot location the answer is given with no link resolved. Otherwise `VaultStore.location(path)` says where the path resolves, every link followed. A link that loops or leaves the vault leads nowhere in it, so such a path answers as absent. A path that leaves the vault as written raises `PathOutsideVaultError` from `named_exists` and `read_named`, as the store does; the two location predicates answer `False` for it. At a commit git follows no link in a tree, so the lexical fold is the whole test, and `VaultVcs.read_file_at` reads the blob as written: it runs `cat-file blob`, so a name git would take as a range, or that names a folder, reads as absent. The two pure predicates are `vault_layout.is_dot_location` and `vault_layout.is_canary_location`, over a location with no `.` or `..` segment.

The units that go through it:

- `core/operations/capture_note.py` (claimed pages) and `core/operations/reanchor_note.py` (a target page, and the projection a reanchor accepts).
- `core/notes/store.py` (an anchor's page at the head and at its pinned commit), `core/notes/reconcile.py` (the drift transition, its commits and its reads) and `mcp_server/tools_dispatch_notes_common.py` (the drift review's live quote).
- `core/golden_review.py` (the page names of a staging row and their offsets).
- `core/vault_metadata_tree.py` (lists a topic's canary folder by name and never opens it) and `okf/export.py` (an attachment is copied only when the seam says it exists, and is warned of when it is in a dot location).

knotica's own records (the loop state, the golden set, a page's own path in a transaction) are built from its layout and are read through the store directly.

A new reader is held to the seam by two tests and by review:

- `NAMED_PATH_READERS` in `tests/test_named_path_readers.py` is the tuple of units that read such a path. One probe holds each row to the same oracle: the reply for a name in a dot location is the reply for a name that never existed. The metadata tree and the export are not rows, because each answers a dot location differently on purpose. Each has tests of its own, named in `TESTS_OF_THEIR_OWN` of `tests/test_named_path_census.py`.
- `tests/test_named_path_census.py` lists every verb the server registers. It fails, naming `unit(parameter)`, when a verb takes a parameter that names a path and its unit is neither a row, nor one that refuses a dot segment by name (`read_page`, `list_links`, `write_page`, and `gap_report` for the pages it is given), nor declared to mean something else.
- Neither test sees a unit that reads a path out of a page's text, as the export does for its attachments, nor a new action of a dispatcher the tuple already holds. Review holds those.

## 4. Interfaces

**21 MCP tools** — 13 Tier-1 flat tools, the `vault` dispatcher, `open_dashboard`, and 6 process-lane
dispatchers. Every tool resolves config per call and returns a structured envelope rather than raising.
`src/knotica/mcp_server/envelope.py` builds every tool result made from an envelope (`success_result`, `_error_result`) and passes
the envelope through `transport_safe` (`src/knotica/core/errors.py`) first, so a text that cannot be encoded
as UTF-8 travels as its escape written out and never fails a call or closes a stdio session.
Mutating dispatcher actions take `mode=dry-run|apply`.

| Dispatcher | Actions |
|---|---|
| `loop` | `run_once` \| `run_eval` \| `set_baseline` \| `baseline_policy` \| `rebaseline` \| `cadence` |
| `branches` | `scoreboard` \| `promote_loop` \| `promote` \| `delete` |
| `compile` | `run` \| `status` \| `promote` |
| `datasets` | `inventory` \| `records` \| `bootstrap` \| `bootstrap_train` \| `freeze` |
| `arena` | `status` \| `history` |
| `golden` | `load` \| `save` |
| `notes` | `list` \| `read` \| `drift` \| `reanchor` \| `detach` \| `promote` \| `archive` |
| `vault` | `list` \| `status` \| `use` \| `add` \| `create` |
| `vault_health` | `doctor` \| `repair` \| `okf_check` \| `okf_repair` \| `lint` \| `metadata_tree` |

The flat tools, by module: `tools_read.py` — `list_topics`, `read_page`, `search`, `list_links`,
`lint_check`; `tools_write.py` — `write_page`, `store_source`, `create_topic`, `curate_example`;
`tools_status.py` — `wiki_status`, `metrics_read`, `baseline_probe`; `tools_suggestions.py` —
`suggestions_read`, `suggestions_review`; `tools_gaps.py` — `gap_report`, `gaps_read`,
`gapfill_discover`; `tools_source_ingest.py` —
`source_ingest_open`, `source_ingest_submit`, `session_status`; `tools_ingest.py` — `ingest_progress`,
`ingest_activity_read`; `tools_query.py` — `query`; `tools_notes.py` — `note_capture`;
`tools_prompt_diff.py` — `prompt_diff`; `tools_guide.py` — `read_protocol`.

Resources: `knotica://schema/root`, `knotica://schema/topic/{topic}`, `knotica://schema/resolved/{topic}`,
`knotica://index`, plus the `ui://knotica/dashboard` MCP-App resource. Prompts: `ingest`, `query`,
`lint`, `curate` — static names, lazily resolved bodies.

Each dispatcher validates `action` against its own `_ACTIONS` tuple and returns `INVALID_ARGUMENT` for
anything else; `INVALID_CURSOR` remains distinct. Two `wiki_status` views serve routing and monitoring:
`view="scope"` is the cheapest routing check — `{schema_version, vault_name, topics[], totals}`,
deterministic and read-only; `view="attention"` is the cross-topic inbox projection, proven
structurally cheaper than summary (no lint walk, no note-anchor resolution, and one constant
history read for `human_touch` however many topics there are) and
safe to poll on every Human-facing screen refresh.
`dispatch_telemetry.py` logs one line per invocation and one per rejected action. Set
`KNOTICA_TELEMETRY_DIR` to also append each as a timestamped JSONL record carrying a routing
`outcome` (`ok` / `INVALID_ARGUMENT` / `NOT_FOUND` / `TOPIC_NOT_FOUND` / `denied` / `error`), one file per UTC
day. The sink is off by default and lives outside every vault — tool routing belongs to the server's
surface, not to a wiki — and its writes are best-effort: a failure is logged, never raised.

Every registered tool is covered, and not because each one remembers to call the recorder:
`recording_server.py`'s `RecordingServer` subclasses `FastMCP` and overrides `call_tool`, the single
method every tool call passes through, so a tool cannot be registered without being measured. The
record is taken *after* the handler returns, which is what makes `outcome` the real result instead of
an optimistic `ok`. `tests/test_dispatch_telemetry_census.py` enumerates the surface from
`list_tools()` — never a hand-written list — and asserts exactly one `dispatch` record per tool.

A server also names the build it holds. `core/running_build.py` takes the installed version and the
time once, when the process first imports it, because a server keeps the code it started with
whatever is installed afterwards. `server.py` puts the version in the handshake (the SDK would
name its own), `vault action=status` answers both in its `server` block, and `envelope.py`, where
every tool result is built, puts both in the result's protocol metadata (`_meta`, key
`knotica/server`), beside the payload and never in it. The dashboard reads them there.

`improve action=loop loop_action=run_eval` and `improve action=loop loop_action=run_once` are two-phase: a bare call returns a preview and a
nonce, and only a confirmed second call bills. `run_eval` passes `force=True` and so bypasses the
cadence hold; `run_once` honours it. `improve action=goals goals_action=check` is two-phase too: a bare call returns a preview and a single-use nonce for one goal, and the model client is built only when a second call passes that nonce.

Python-level seams (`clone_to`, `LLMClient.complete`, `build_metric`, `run_eval`, `harness_version`,
the `LoopRunner` methods, the heartbeat/progress pairs) are specified in
[`.ai-state/DESIGN.md` § 4](../.ai-state/DESIGN.md#4-interfaces).

## 5. Data Flow

Data flows — the mutating and read paths, prompt resolution, note capture and resolution, the eval run,
unconfigured boot, and the watch tick, plus the baseline-transition table and the branch topology — are
described in [`.ai-state/DESIGN.md` § 5](../.ai-state/DESIGN.md#5-data-flow).

To start tracing: a mutation enters at an `@mcp.tool` in `src/knotica/mcp_server/` or a subcommand in
`src/knotica/cli/`, and every one of them converges on `src/knotica/core/transaction.py`. A loop tick
enters at `LoopRunner.observe_default` in `src/knotica/core/loop.py`.

## 6. Dependencies

Runtime, headless-extra, and dev dependencies with their versions and rationale are listed in
[`.ai-state/DESIGN.md` § 6](../.ai-state/DESIGN.md#6-dependencies), verified against `pyproject.toml`
and `uv.lock`.

## 7. Constraints

System invariants — and the fitness test or mechanism enforcing each — are listed in
[`.ai-state/DESIGN.md` § 7](../.ai-state/DESIGN.md#7-constraints). The two that most often surprise a
newcomer: `core.transaction` is the only caller of `store.write_text_atomic`/`delete` codebase-wide,
and the `notes` family is kept off scored surfaces by two different mechanisms (omission from
`SCORED_FAMILIES`, and explicit filters at each point of use) that must not be conflated. Four checks sit inside `core/` and no more: the instrument backstop and the loop-state writer, plus the writer floor and, for an unattended principal, the topic's switch, each at a transaction's entry and at a span's outermost entry. The rules are stated once, in [`.ai-state/DESIGN.md` § 7](../.ai-state/DESIGN.md#7-constraints).

## 8. Decisions

<!-- aac:authored owner=systems-architect last-reviewed=2026-08-05 -->

Architectural decisions are recorded as ADRs in [`.ai-state/decisions/`](../.ai-state/decisions/). The
canonical, auto-generated cross-reference is
[`DECISIONS_INDEX.md`](../.ai-state/decisions/DECISIONS_INDEX.md). For design-target rationale, see
[`.ai-state/DESIGN.md`](../.ai-state/DESIGN.md) — this guide intentionally does not summarize decisions
inline.

<!-- aac:end -->

## Getting started

Install, first run, and the command surface are in the [README](../README.md); the Desktop path is in
[`docs/CLAUDE_DESKTOP.md`](./CLAUDE_DESKTOP.md). For development:

```
uv sync --extra evals       # deps + the project (editable); the extra adds eval/compile
uv run pytest               # full suite
make verify                 # topology, ADR health, architecture coverage, mypy, tests, ruff
make test-groups            # list scoped test groups; make test-group GROUP=<id> runs one
uv run knotica tend doctor  # deterministic health checks
uv run knotica mcp          # serve over stdio
uv run knotica mcp --http   # + dashboard at http://127.0.0.1:8765/
```

The vault is a separate git repo at a user-configured path; never hardcode vault paths — all access
goes through `VaultStore`. Design canon: [`.ai-state/DESIGN.md`](../.ai-state/DESIGN.md); the
stateless-server invariant's exact scope is stated once, in its
[§ 7 Constraints](../.ai-state/DESIGN.md#7-constraints).
