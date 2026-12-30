# Architecture

<!-- Design-target architecture document. Abstracts above concrete code to define the space of valid
     implementations; carries rationale, Status markers, and Planned components. The code-verified
     developer navigation guide is docs/architecture.md. This document is the design canon; the
     superseded original pre-plan is archived at .ai-state/design-history/PRE_PLAN.md.
     Created by systems-architect, updated by implementer, validated by verifier/sentinel.
     Section ownership: skills/software-planning/references/architecture-documentation.md. -->

## 1. Overview

| Attribute | Value |
|-----------|-------|
| **System** | Knotica — an AI-maintained, compounding knowledge wiki |
| **Type** | Stateless MCP server + CLI over a versioned Obsidian vault; Claude plugin |
| **Language / Framework** | Python 3.12+ (uv) / official `mcp` SDK 1.28.1 (`FastMCP`) |
| **Architecture pattern** | Hexagonal, single-mutation-core (one writer through a `VaultTransaction`) |
| **Source stage** | Pipeline `arch-doc-cleanup` — full reconciliation against the codebase |
| **Last verified** | 2026-08-05 by systems-architect |

Knotica implements Karpathy's llm-wiki pattern: an AI-maintained compounding markdown knowledge base
in an Obsidian vault, with per-topic self-improving loops (DSPy inner, SIA outer). The **client's LLM
is the brain** for interactive work; the server exposes deterministic tools and is **stateless** — the
vault (a git repo) and `~/.config/knotica/config.toml` are the only durable state, resolved per call.
(The loop daemon's gitignored `.knotica/locks/` runtime markers are neither session nor durable state —
scoped once in [§ 7 Constraints](#7-constraints), `dec-074`.)

The load-bearing structural property is that **every vault mutation flows through one code path** — a
`VaultTransaction` in `core` that flock-guards the operation, buffers and secret-scrubs writes, applies
them atomically, appends the log, and makes exactly one git commit — so MCP tools, the CLI, and the
headless loops cannot drift into inconsistent discipline.

## 2. System Context

<!-- L0: system boundary + external actors. Source: docs/diagrams/architecture/src/architecture.c4 -->

![System context — the user works the vault through a Claude client and through Obsidian; Knotica reaches the vault git repo, the Anthropic Messages API, and the source-discovery APIs](../docs/diagrams/architecture/rendered/context.svg)

*Source: [`docs/diagrams/architecture/src/architecture.c4`](../docs/diagrams/architecture/src/architecture.c4),
the source of truth for § 3a — one `component` element there is one § 3a row here. `scripts/diagram_regen.sh`
re-renders every view from it and is wired into pre-commit on any `.c4` change.*

External actors and dependencies:

- **User** — operates a Claude client and reads/edits the vault directly in Obsidian.
- **Claude client (Code / Desktop)** — client-as-brain; performs ingest/query/lint guided by vault schemas.
- **Obsidian** — frontend over plain markdown + wikilinks + frontmatter (no plugin).
- **Vault (git repo)** — the wiki itself, a separate private repo at a user-configured path. Several
  named vaults may be configured; one is active at a time and switchable at runtime.
- **Anthropic Messages API** — headless-only LLM access (eval, compile, `query`), never resolved on the
  lean MCP launch path (`dec-014`).
- **Source-discovery APIs** — you.com search + OpenAlex enrichment, reached only from `discovery/`.
- **`uv`/`uvx`** — hard prerequisite; launches the server from the plugin checkout.

Deployment is out of scope (Phases 0–4 are local-only; no `SYSTEM_DEPLOYMENT.md`).

## 3. Components

<!-- aac:generated source=docs/diagrams/architecture/src/architecture.c4 view=components last-regen=2026-08-05 -->

### 3a. Structural components

![Components — adapters (mcp_server, cli, dashboard, service, plugin layer) above the core, which dispatches to operations, notes, evals, programs, discovery and search, with store at the innermost layer](../docs/diagrams/architecture/rendered/components.svg)


One row per `component` element in the LikeC4 model, sixteen in all. Thirteen are packages under
`src/knotica/`. The dashboard is one component spanning the repo-root Preact client and the
`src/knotica/dashboard/` package that loads it (`dec-070`). The plugin layer is a repo-root surface with
no Python package, and `agent/` is Planned with no code on disk — so those two, and the dashboard's
repo-root half, have no row in the inventory below. Rows are deliberately terse: the
cross-cutting behaviour they compose is § 3b, and the invariants they must uphold are § 7. Module counts
are **not** repeated here — they live once in the inventory table below (`dec-073`). The two-tier split,
and the `TEST_TOPOLOGY.md` rule change it forced, are `dec-075`.

| Component | Responsibility | Status |
|---|---|---|
| `src/knotica/store/` | `VaultStore` protocol + `LocalFSStore`: atomic temp+rename primitives, a read-only symbolic-link query (`is_linked`, the check a write makes before it refuses to go through a link), a read-only `location` query (where a path resolves, relative to the vault's root, every link followed; a link that loops raises `ELOOP`), a read that refuses anything but a regular file (a named pipe would wait for a writer) and the path-escape boundary (`PathOutsideVaultError`). No git, log, or schema knowledge | Built |
| `src/knotica/search/` | `SearchBackend` protocol + `RipgrepBackend` (live Okapi BM25, no index — `dec-052`), `cursor.py` (the opaque pagination token), `retrieval.py` (headless key-term retrieval shared by both answer paths) | Built |
| `src/knotica/core/` | Vault semantics and the sole mutation path. **Read this row as a subtraction:** `core/operations/`, `core/notes/`, `core/goals/` and `core/records/` carve packages out of it, and four § 3b capabilities — the write path, the loop lifecycle, query compile, and the gap-fill spine — carve clusters out of it; what remains is `transaction`/`lock`/`vcs` (with `vcs_history`, its read-only history queries, and `vcs_refs`, the bundle, its check and the guarded branch move, and `vcs_branches`, the branch, ref and worktree methods, all three mixins `VaultVcs` inherits)/`scrub`, the vault vocabulary (`config`, `config_write`, `schema`, `page`, `links`, `lint`, `records/` (the per-family record package), `errors`, `template`, `vault_layout`, `topics`, `jsonl`), and the shared read/aggregate substrate every surface renders from (`status`, `status_lanes`, `status_counts`, `status_attention`, `attention_signals`, `topic_trend`, `last_activity` — when a vault and each topic were last touched, the newest commit time of each kind of author (the four principal kinds and a commit with no complete trailer block) folded from one history read of the default branch, `ActivityUnavailable` and never an exception when that read fails, importing only the standard library, `principal`, `operation_classes`, `vcs` and `vcs_history`, `overview` — the cross-vault answer as a pure value and its one renderer: a vault and a topic are each a read entry or a hole (a topic hole holds a name and a reason and cannot carry a score), a vault's `attention` is computed from its topics' signals and never stored, a `Score` is built only from an evaluation record (no baseline probe's, with examples, a finite scalar), and `render_overview` is the one place the answer becomes plain values; it reads no file and no clock, importing only the standard library, `config`, `attention_signals`, `topic_trend`, `last_activity`, `metrics` and `records`, `overview_read` — the overview's reader, which gathers and guards and computes nothing of its own: `read_topic` reads one topic's loop state and golden set in force once each, its metrics window (paged back only while the newest window holds fewer than two evaluation records), the dataset digest of its two newest evaluations' manifests (a missing, unreadable, malformed or linked manifest is no digest, so the trend is `not_comparable` and the topic is never a hole for it) and its attention row (the canary's report paid once, inside that row), then builds the score, band, trend and activity in the pure `overview` and `topic_trend`; one guard wraps the gathering alone, and `READ_FAILURES` (`OSError`, `GitError`, `UnicodeError`, `ValueError`, a git timeout), declared once, is what it turns into a topic hole and logs at warning level with the vault, the topic and the exception, while any other exception, and any raised by the pure half, fails the call; it writes nothing, takes no lock and keeps nothing between calls, `status_noise`, `doctor`, `metrics`, `prompts`, `datasets_inventory`, `golden_review`, `index_catalog`, `vault_metadata_tree`, `vault_scaffold`, `ingest_activity`, `text_reflow`, `baseline_probe`, `source_inventory` — the stored-source URL-identity set the gap-fill drain dedups discovery against), `hot_layer` — a topic's hot layer (`<topic>/.knotica/HOT.md`): its 2,048-byte cap and 1,536-byte soft level on the body, the writer's stamp, and the read that cuts a layer over its cap at a line boundary; `hot_print` — the session-start section the nudge prints after its own lines, within 4,096 bytes for the whole output, every content line quoted; `progress_journal` — the grammar of a topic's append-only `progress.md`, pure; and the `core/goals/` package (§ 3b, Goals), `principal` — the closed value that names who acted (kind, id, surface) and the one parser that builds it from a raw declaration, stdlib-only, `capabilities` — the capability class of every unit of work (published tool, action, form, command, mode of `improve loop`, the scheduled pass) as immutable data, with the one census spelling of a unit and the set of hand-set instrument commits, importing only the standard library and `operation_classes`, `access` — the pure decision of whether a principal may act on a unit (a refusal naming unit, class and kind, with its fix, or none), which refuses an unclassified unit first, an `instrument` unit to every kind but a person before any policy is read, and otherwise decides by the policy's grants for the kind, importing only the standard library, `capabilities` and `principal`, `operation_classes` — the closed types of every operation that makes a commit (each member carrying its trailer value and its class, a person's decision or a record), the trailer block renderer and its total reader, importing only the standard library and `principal`, `touch_metric` — human touches per merged change, computed by one pure walk over one read of the default branch's history, returning a measured result or an unavailable one and importing only the standard library and knotica's own core, and `process_model` — the single declaration of the six process lanes and their stage rails, which every lane surface (the MCP lane dispatchers, the served `wiki_status` payload, the generated TypeScript mirror, `knotica lane`) projects rather than restates, in the same one-declaration spirit as `branch_namespaces`, and `retrieval_diagnostics` — the closed sets of the retrieval diagnostic (six outcomes, four causes, four skip reasons) with the one-way mapping from the fault classifier's classes to a cause as data, and the two boundary parsers that turn a manifest and a golden set into typed values once; pure, importing only the standard library and the record parser, and nothing from `gap_classifier`, and `retrieval_diagnostics_read` — its reader, which lists a topic's `gen-<N>` folders, reads each manifest through the store and judges it against the golden set and the pages at the commit the manifest names, read through `vcs_history` (at most two git processes per generation: the golden read, then the batched object check or, on a failed golden read, the commit check), keeping nothing between calls, and `named_paths` — the one seam that reads a path something else names (a caller, a page's link, a note's anchor, a golden review's staging row): `named_exists`, `read_named`, `read_named_at`, `named_commits`, `is_dot_location` and `is_canary_location`, which answer a path whose location, links followed, has a segment beginning with a dot as a path that is not there, over `vault_layout.is_dot_location` and `vault_layout.is_canary_location` (the pure predicates, with the canary folder's name `CANARY_DIR`) and `VaultStore.location`; it imports `vault_layout`, `vcs` and `store`. The unattended-writers modules: `writer_floor` (the lowest format level a vault's `.knotica/format.json` lets a build write at, read before each write), `format_level` (this build's level, declared once), `kept_whole` (the overlay every whole-file rewrite of a machine record goes through: it keeps the fields this build does not know and refuses a record it cannot read), `autonomy` (a topic's `.knotica/autonomy.json` switch, read at the default branch's tip and nowhere else), `code_freshness` (a fingerprint of the code on disk and the monitor a long-running process checks each cycle), `unattended_facts` (the attention rule's terms as pure functions of one vault's history) and `unattended_read` (the reader that builds those facts in a fixed number of git processes), and `repair_plan` (the repair's scenario table as data, and the plan taken from it). | Built |
| `src/knotica/core/operations/` | Mostly one module per mutating operation, though `guillotine.py` exports two and `reanchor_note.py` three. Twenty modules open a `VaultTransaction`, each once per call (`record_noise.py` writes one immutable noise measurement record, refusing a path that exists; `vault_charter_approve`, the only writer of a vault's charter at `.knotica/charter.json`, is a person's act, `vault-charter-approve`); `adopt_band.py` writes through `loop_state.write_loop_state` as `band-adopt` instead, pooling the named measurements into the topic's band (or, naming `none`, taking it out of use) after refusing, with nothing written, every request a band may not rest on; `doctor_repair.py` and `promote_note.py` open none — the latter delegates to `curate_example` or `gapfill.report_gap`, which carry their own. `__init__.py` re-exports a subset (`write_page`, `store_source`, `create_topic`, `curate_example`, `migrate`, `doctor_repair`, `apply_guillotine`, `persist_guillotine_artifacts`) while the notes operations and `reflow_sources` are imported by path. `candidate_scope.py` is a routing helper, not an operation. `switch_autonomy.py` (the `autonomy` operation, a person's act: the one writer of a topic's `autonomy.json`). `switch_floors.py` (`floors-switch`, a person's act: the one writer of a topic's `floors.json`). `record_floor_verdict.py` (`floors-verdict`: the one writer of the records under a topic's `.knotica/verdicts/`). `unattended_repair.py` (the repair's preview, which writes nothing and takes no lock, and its apply, a person's act: under the vault's mutation span it reads the facts again and makes the plan's actions, one `unattended-revert` transaction for the restore, `adopt_band` for a band, `loop_state.write_baseline_policy` for a policy and `vcs_refs` for the bundle and the branch move); `unattended_repair_read.py` holds the reads it makes. `goals_record.py` is the one writer of a topic's `goals.json` and `charter.json`: the owner's approval (`goals-approve`, a person's act) and a check's verdict (`goal-verdict`, principal `gate`, id `goal-check`), each reading the stored record inside the lock; `hot_write.py` and `progress_append.py` open one transaction each. | Built |
| `src/knotica/core/notes/` | Personal-notes overlay model: `anchor` (document + append-only anchor history), `resolve` (the read-time resolution ladder, rungs 0–10), `candidates` + `scoring` (fuzzy candidate generation and the Hypothesis-weighted scorer), `supersession` (page-replaced vs passage-reworded), `reconcile` (post-merge drift-queue notification), `store` (read-only enumeration). `dec-058`, `dec-061` | Built |
| `src/knotica/mcp_server/` | FastMCP adapter: **21 registered tools** — 13 Tier-1 flat conversational tools, `open_dashboard`, the unlaned `vault` dispatcher, and the 6 process-lane dispatchers (`tools_dispatch_<lane>.py`, generated from `core/process_model.py` by `tools_dispatch_lane_common.py`) — plus 4 resources + 1 UI resource, 4 prompts. The operator-tier verbs — the eight absorbed topical dispatchers (`arena`, `branches`, `compile`, `datasets`, `golden`, `loop`, `notes`, `vault_health`) and the flat verbs the lanes took over (`create_topic`, `lint_check`, `metrics_read`, `baseline_probe`, `prompt_diff`, `suggestions_read`, `suggestions_review`, `gaps_read`, `gapfill_discover`, `review_gap`, `source_ingest_open`, `source_ingest_submit`, `session_status`, `ingest_activity_read`) — publish **no tool name of their own**: their `register_*_lane_tools` functions run only against `tools_dispatch_lane_common.py`'s `_HandlerCapture`, which keeps the function object and discards the schema. That capture is the handler seam, not an alias layer; the old flat names return an unknown-tool error (`dec-050`). `vault_ctx.with_resolved_vault` is the per-call config-resolution and error-mapping seam every tool routes through — the concrete form of the stateless-server invariant. Two further single-declaration seams sit beside it: `tool_params.py` holds one grounded `Annotated` alias per parameter *meaning*, so a lane's union call shape inherits each parameter's schema description and advisory enum with no second declaration to drift; `lane_next.py` projects the success envelope's `next_stage` block from `core/process_model.py`, the server-side twin of the dashboard's `dec-106` Phase 6. `tools_dispatch_vault.py` serves the `vault` dispatcher's `overview` action (read-only, no vault argument): `core.overview_read.read_overview` gathers and `core.overview.render_overview` renders, so the CLI's `overview --json` and the dashboard's overview show one answer. Three lane-only verbs of `improve` — `goals` (`read`, `charter`, `check`), `hot` (`read`, `write`) and `progress` (`read`, `append`) — are routed by `tools_dispatch_goals.py` and `tools_dispatch_session.py`; the goal check is two-phase through `confirm_nonce`, keyed per goal (`tools_goal_check.py`). A server names the build it holds: `core/running_build.py` takes the installed version and the time once, when the process loads it, and never reads them again; the handshake names the version, `vault action=status` both, and every tool result carries both in its protocol metadata (`_meta`, key `knotica/server`), which is where the dashboard reads them. Named `mcp_server` to avoid shadowing the `mcp` SDK (`dec-009`) | Built |
| `src/knotica/cli/` | `knotica` console entry point. `cli/__init__.py::COMMAND_NAMES` is the single declaration of the top-level subcommand set — the six process lanes (read from `core/process_model.py`, never restated) plus the seven unlaned commands; one module per command, six lane modules that re-parent their members one level deeper, `diagnose.py` (the `improve diagnose` command, with its parser, `run` and exit statuses, and the retrieval diagnostic's two plain-text tables, pure functions over the rendered answer), `overview.py` (the `overview` command: `--json` prints the `vault` tool's overview answer as it is, and the table is a pure function of that answer and a clock), plus `common.py` (Console, exit codes, `LaneCommand`, stdout=data / stderr=messages) | Built |
| `src/knotica/evals/` | Frozen-corpus evaluator: clones the vault at a pinned SHA, scores a held-out golden set through `dspy.Evaluate` over a baseline runner and a cached LLM-as-judge, composes one stable scalar, and appends a `MetricsRecord` **on the clone**. `anthropic`/`dspy` are isolated in the `evals` extra and imported lazily | Built |
| `src/knotica/evals/canary/` (roadmap step 1.4: built) | The canary holdout's own acts and nothing else. **Built, the write side:** `seal` (the canary folder's names, the closed sets, the manifest, and the check of whether a canary is in force, which hashes the set and parses no question: the one canary module a report may import), `load` (the loader, imported only by the canary's acts), `select` and `checks` (pure selection order and flags), `prompts` (the packaged generator and reviewer instructions and their reply parsers), `quiet` (the seal of a canary act's process channels), `summary` (the summary's types), `output` (the act's closed output values and the one renderer), `tables` and `refusals` (its layouts, and the closed refusal reasons with their sentences), `generate`, `spend` and `walk` (the plan of a generation, the money of its walk, and the run to its end), `staging` (the two uncommitted local files, their only raw writes), `sheet` (the review sheet), `signing` (the summary a person signs and the one text its digest is taken over) and `freeze` (one `canary-freeze` transaction). **Built, the looks:** `look_plan` (the commit, the pairing, the estimate and every refusal, with no request), `look_estimate`, `look_inputs`, `scored` (answers and grades once, in this process, over an accounting client that counts a reply the API billed and would not hand over, and whose guard starts no call once the act is stopped or the spend has reached the amount), `look` and `measure` (the evaluation and the repeat measurement, through the harness's scoring core `evals/harness/score.py` and its one scratch-folder module `evals/harness/scratch.py`), and `look_output` with `look_tables`. The commands are `cli/eval_canary` (the flags, generation and the interrupt) and `cli/eval_canary_looks` (the two look modes, with SIGINT, SIGTERM and SIGHUP handled as one interrupt) and, for the freeze, `cli/datasets`. Beside it in `core/`, built: `records/canary` and `records/canary_measurement`, `canary_looks`, `canary_comparisons` (the comparison's two new members), `canary_alarm` (the decision at a look) and the operation `record_canary` (the one writer of a look). **Built, the alarm and the band:** the alarm on read in `canary_alarm`, `status_canary` (the report objects), `canary_band_stats`, `canary_words`, `evals/canary/alarm_tables` and the operation `adopt_canary_band` (the only writer of the canary's `state.json`), with the record's two scripts under `scripts/`. `dec-139`, `dec-138`, `dec-141`, `dec-140` | Built |
| `src/knotica/programs/` | The DSPy query program: MIPROv2 with a bootstrap fallback, recording `optimizer`/`fallback_reason` on the artifact, plus `CompiledRunner` | Built |
| `src/knotica/discovery/` | Outbound source discovery for gap-fill. Pure network boundary: no vault access, no LLM, no state. `normalize.py` is the identity leaf — the single declaration of when two candidates are the same source. `dec-026`, `dec-027` | Built |
| `src/knotica/okf/` | Native OKF conformance — one shared format model with three verbs over it: `check` (read-only findings), `export` (a bundle written outside the vault), `repair` (the only mutator, through `VaultTransaction`) | Built |
| `src/knotica/guillotine/` | Memory Guillotine — claim-level retraction, demotion, and evidence audit. A read-only pipeline: find mentions, classify passage roles, score a verdict, localize the contested passage, render a diff. It never rewrites page prose. `dec-033` | Built |
| `src/knotica/service/` | OS-service lifecycle for the loop watcher (+ 2 unit templates). One interface over launchd (live-verified) and systemd `--user` (code-complete, untested — `status().verified` reports which), plus the supervised daemon, one process that works on every topic a person switched on, in every configured vault, reading the switches each cycle; it ends with status 75 when the code on disk changed, and the unit restarts it. `dec-044` | Built |
| Dashboard (`dashboard/` + `src/knotica/dashboard/`) | Single-file Preact MCP client built to one self-contained HTML artifact; all dynamic data arrives over MCP. Two levels: the **overview** (`dashboard/src/overview/`), one card per configured vault, and below it one **vault**'s six process lanes — `Home`, `Learn`, `Answer`, `Fill`, `Improve`, `Tend` (`VaultLevel.tsx`). The level is declared in `paneRouting.ts` (`Level`, `resolveLevel`, `levelAddress`), not in `core/process_model.py`: the lanes are the server's process model, the level above them is only a place to be, and the bare address is the overview. The overview is a pure rendering of one `vault action=overview` answer — `core/overview_read.py` reads and guards (a topic it cannot read is a hole, never a failed call), `core/attention_signals.py` is the one rule for what needs a person's attention and the card and Home both show its signals — and selecting a vault there is view only. The make-default control (`overview/MakeDefaultControl.tsx`, armed before it fires) is the only act of the dashboard that moves the configured default, through `vault action=use`; the dashboard never follows a default changed elsewhere, and nothing in the loop reads the overview. Each lane stages its workflow as an ordered rail with state derivation and armed-confirm affordances for two-phase actions. `src/knotica/dashboard/` is its packaging seam — a small loader resolving the wheel-packaged `app.html`, falling back to `dashboard/dist/index.html` in a checkout, so an installed user needs no Node toolchain. Modelled as one component rather than two: the loader's whole purpose is to serve the client to both mounts (`dec-070`). The overview's goals column and, in Improve's Observe stage, a goals stat and the read-only GOALS card (`dashboard/src/lanes/improve/GoalsCard.tsx`). `dec-020` | Built |
| Plugin layer (repo root) | `.claude-plugin/plugin.json`, `.mcp.json`, one `/knotica:*` alias per file under `commands/`, `hooks/` (non-blocking SessionStart pre-warm + nudges), `skills/wiki-maintenance/`. Distribution runs through the external `bit-agora` marketplace. Goals and the session layer add `/knotica:charter`; the SessionStart nudge prints the default vault's hot layers. | Built |
| `src/knotica/agent/` | SIA outer-loop runners: generations mutate overlays/prompts/structure, keep/discard on eval score, winning diffs land as vault-repo PRs (Phase 3b) | Planned |

### 3b. Capabilities

Cross-cutting features composed from the components above. Each owns no single directory, which is why
none of them is a § 3a row.

| Capability | Responsibility | Composed from | Status |
|---|---|---|---|
| **Single-mutation vault write path** | flock → buffer + secret-scrub at declaration → atomic per-path write → append `log.md` → one path-scoped git commit. A no-op transaction makes **zero** commits. `work_dir=` redirects commit/rollback to a git worktree while still taking the flock against the canonical root — the mechanism behind source-ingest candidates. `dec-008`, `dec-046` | `store/`, `core/`, `core/operations/` | Built |
| **Autonomous loop lifecycle** | observe → gate → heal, per topic, on a clone, and only on topics a person switched on; a write below the vault's writer floor or, unattended, on a topic switched off is refused under the lock (the switch and the floor: `dec-158`, `dec-163`, `dec-164`). Baseline policy, instrument re-freeze, four observation guards, candidate gating, arena prompt-healing. A race carries its scorer's provenance and **aborts** rather than reverts when that scorer cannot be ranked against the gate baseline; `[loop] arena_scorer` chooses between the free keyword heuristic (default, never gate-comparable) and the billed eval-backed scorer. `dec-043`, `dec-048`, `dec-068`, `dec-072` | `core/`, `evals/`, `cli/`, `service/` | Built |
| **Unattended writes: detection and repair** | Names what still gets through prevention in the one attention rule (`instrument_changed`, `unattended_commits`, and the `tend` lane), read per vault in at most eight git processes (`dec-152`). A repair plan is prepared per scenario from a closed table as data; one person's confirm applies it: an unattended tip run is undone by a verified bundle and a branch move, anything else is reverted forward, and the instrument comes back only by its own person's acts (`dec-162`). | `core/`, `cli/`, `mcp_server/`, Dashboard | Built |
| **MCP tool surface** | Two-tier topology: 13 Tier-1 flat conversational tools carry the high-density verbs the client calls mid-turn; the 6 process lanes route the operator long tail, their action tables and call shapes generated from `core/process_model.py` so a verb's lane, rail position and call shape cannot disagree with the declaration. `vault` and `open_dashboard` stay flat and unlaned. 21 registrations; the absorbed verbs keep their `@mcp.tool` registration solely as the lane dispatchers' handler seam, with no alias layer. `dec-041`, `dec-045`, `dec-050` | `mcp_server/` | Built |
| **Query compile & promote** | Curated trainset → MIPROv2 compile on a clone → `compile/*` branch → human review → promote. `query_engine` is the one answer path shared by the MCP `query` tool, the dashboard Ask pane, and the arena. `dec-021`, `dec-022`, `dec-049` | `programs/`, `core/`, `mcp_server/`, Dashboard | Built |
| **Gap-fill spine** | P1 diagnose (fault classifier) → P2 discover (ranked candidates) → P3 approve (suggestion queue) → P4 gated ingest (candidate branch, merge or quarantine). A refusal is re-workable in both directions: re-opening the ingest resumes from the quarantine ref, and the stamped verdict is replayed only while the inputs it was computed from (candidate tree, golden manifest, baseline, harness) are unchanged. `dec-024`, `dec-025`, `dec-029`, `dec-030`, `dec-036`, `dec-037`, `dec-038` | `core/`, `discovery/`, `mcp_server/`, `cli/`, `evals/` | Built |
| **Capability classes and the access decision** | Every unit (tool, action, command, mode, scheduled pass) has one class; one pure decision over a request, called once at each entry point's edge, refuses what the shipped policy does not grant and refuses `instrument` to every non-person; the vault-transaction writer backs the instrument rule up for every path. See § 7, "Every unit is classified". `dec-127`, `dec-129` | `core/`, `mcp_server/`, `cli/`, `service/` | Built |
| **Noise band and the one comparison decision** | A repeat measurement (`improve eval --repeats`, `operate`) evaluates a topic K times cold and commits one immutable record (`noise-record`) under `<topic>/.knotica/noise/`; only a person's `band-adopt` act (`instrument`) puts measurements into use as the topic's band or, naming `none`, takes it out of use; a band reads stale at once when the topic's golden set in force differs from its own; stored in `loop-state.json` beside the baseline with its multiples, `baseline_runs` and `baseline_measurements`. One pure decision (`core/comparison.py`) answers better, worse or within noise in standard errors of the comparison for exactly fifteen members, the closed set (loop verdict and high-water raise, status gate, unreachable finding and refusal, source and prompt candidate gates, compile acceptance, arena clearance, three scoreboard flags, and the canary alarm's two: `canary_alarm_canary`, the canary's fall beyond its noise, and `canary_alarm_main`, the main set's answers not worse, and the topic's trend, `topic_trend`); with no band it is today's sign rule. Modules: `core/comparison.py`, `core/band.py`, `core/noise_stats.py`, `core/topic_trend.py`, `core/status_noise.py`, `core/records/noise.py`, `core/operations/record_noise.py`, `core/operations/adopt_band.py`, `evals/harness/repeat.py`, `cli/eval_repeats.py`. `dec-131`, `dec-130`, `dec-132` | `core/`, `evals/`, `cli/`, `mcp_server/` | Built |
| **Canary holdout** | A second frozen set per topic (`<topic>/.knotica/canary/`, manifest `split: canary`), written by a model from the topic's stored sources as of a commit a person names, screened inside the act that writes it, frozen by a person from a signed digest; evaluated and measured only by a person, at commits on the default branch's first-parent line, every look committed (`canary-record`, `canary-noise-record`) before anything of its score is shown; its own answer-quality scalar, band (with a one-sided 95% upper bound) and baseline, put into use by a person; an alarm decided at each look through two members of the closed set (M13 the canary, M14 the paired main reading's answer quality), armed only when both baselines were taken at one commit, each decided look recording how many standard errors each side moved, read on demand from the recorded looks, every reason that depends on no reading re-decided on read and a firing kept through it; a band's upper bound is never below its spread; the dashboard draws the canary in a second panel of the trend card, on its own scale against its own baseline; reports carry the scalar, band, looks and alarm and nothing per question. Every canary act is `instrument`, on the command line only; no unit returns canary text. `dec-139`, `dec-138`, `dec-141`, `dec-140` | `evals/`, `core/`, `cli/`, `mcp_server/`, Dashboard | Built |
| **Notes overlay** | capture → resolve → recall → correct → promote. Personal marginalia outside the scored corpus, anchored to KB prose by quote + commit, re-resolved on every read. `dec-056`, `dec-057`, `dec-058`, `dec-060`, `dec-061`, `dec-066` | `core/notes/`, `core/operations/`, `mcp_server/`, Dashboard, Plugin layer | Built |
| **Goals and the session layer** | A topic's charter and its goals approved together by a person (`instrument`); a goal closes only by its check, which answers through `query`'s own path and decides by exact citation keys, at a first close also answering the goal's sealed sibling, offered then to the golden review; the pass rate on every status surface; a capped hot layer printed at session start; an append-only progress journal. None of the four files is read by the answer path, search, evaluation, compile, lint or the loop. The eight drafts of step 2.1 (`dec-157`, `dec-155`, `dec-156`, `dec-161`, `dec-154`, `dec-151`, `dec-159`, `dec-150`) | `core/`, `core/goals/`, `core/operations/`, `mcp_server/`, `cli/`, Dashboard, Plugin layer | Built |

### Session protocol (built)

Each component below is built. The gate-checked inventory that follows counts these modules, and the gate compares it with the tree.

| Component | Responsibility | Status |
|---|---|---|
| `core/session/` (new package: `work_item`, `layer_answers`, `checkout`, `flight`, `health`, `recommend`, `bearings_parts`, `bearings`, `claim`, `end`; `__init__.py` holds no re-exports) | The session protocol: `begin`'s eight bearings and one recommendation, the claim, `end`'s unclean exit and its one commit. Pure types first; git only through `VaultVcs` (`dec-167`). `checkout` holds the three checkout facts (on the default branch, no merge in progress, no topic file changed) that `health`'s checks 1 to 3 and `end`'s conditions 1 to 3 both decide from, so the two never copy them. `bearings_parts` holds the sum types of the bearings and the readers of the commits, goals, gaps and budget; `bearings` assembles the one answer and spells it on the wire | Built |
| `core/work_gate.py` | What published work does its own way under the content gate's one order: merges with `--no-ff` on a pass, keeps refused work under `work/refused/` and work whose evaluation failed under `work/failed/`, never prunes, never the arena (`dec-169`) | Built |
| `core/vcs_branches.py` | `VaultVcs`'s branch, ref and worktree methods, moved unchanged from `vcs.py` into a mixin, plus the protocol's two reads (`dec-168`). The name `core/vcs_refs.py` the draft first gave is taken: that module already holds the bundle and the guarded branch move of step 2.4 and stays as it is | Built |
| `core/run_ceilings.py` | The per-run token and dollar ceilings, readable on the lean installation; `evals/config.py` re-exports them | Built |
| `mcp_server/tools_dispatch_work_session.py`, `cli/work_session.py` | The `session` verb's adapters on the `improve` lane and its command group | Built |
| `commands/begin.md`, `commands/end.md` | The two plugin commands of the session protocol, `/knotica:begin` and `/knotica:end` | Built |


### Built in step 2.3 (charters and the vault catalog)

This section records what step 2.3 built. The gate-checked counts below changed in the commits that added each module, because the gate compares them with the tree.

| Component | Responsibility | Status |
|---|---|---|
| `core/vault_charter.py`, `core/operations/vault_charter_approve.py` | A vault's charter at `.knotica/charter.json`: the record (kind, the topic charter's four fields, the stamp), its read as set, absent or unreadable, and its one person-only writer; a new merge-guard kind and a format shape kept at level 1 (`dec-178`) | Built |
| `core/catalog/` (new package: `listing`, `index_sections`, `address`, `gather`, `stamp`, `render`, `build`, `create`, `offer`, `state`, `coverage`, `thresholds`, `guard`) | The catalog: a generated git vault named by the configuration's `catalog_vault`, read from every knowledge vault's default branch, rendered byte-deterministically (scored pages alone under `vaults/`, the rest under `about/`), stamped in `.knotica/catalog.json`, created by one commit that also holds `.gitignore` and the floor's record, written only by its build; read as a vault by `search` and `read_page` alone, every other unit declining its name at resolution; the person-only creation and the build's offer of it on a machine with none (`dec-173`); each vault's connection state; the answerability check over the listing (`dec-172`, `dec-175`, `dec-179`) | Built |
| `core/vcs_content.py` | A `VaultVcs` mixin holding only what `VaultVcs` lacks: whether a path is a link at a commit, a file's text at a commit read link first and never raising on bytes that are not UTF-8, `origin`'s address, the default branch's tip or none | Built |
| `core/config.py`, `service/manager.py` (changed) | The configured listing answers which configured vaults are knowledge vaults and which is the catalog; every consumer that acts on vaults walks the knowledge vaults, the loop's daemon among them; resolution declines the catalog's name to every unit but `search`, `read_page` and `vault` `status` (`dec-172`) | Built |
| `mcp_server/tools_dispatch_vault_catalog.py`, `cli/vault.py` | The five acts on the `vault` tool and the `knotica vault` command group (`dec-177`) | Built |

Package counts step 2.3 added, counted as the `*.py` files directly in each package before and after the step: `core/` +2 (`vault_charter`, `vcs_content`; the `catalog` package is its own row), `core/catalog/` 14 (the thirteen modules and `__init__.py`), `core/operations/` +1, `mcp_server/` +1, `cli/` +1.

### Step 3.1 (deterministic floors)

Both parts are built. The step lands in two parts, and the gate does not change in the first, but for one landed reading: every read of the default branch now goes through `VaultVcs.default_ref()`, so a tag of the branch's name no longer stands in for it. Part one's rows moved to `Built`, and the counts below moved, in one commit after its modules; a row of part two does the same when its modules exist.

| Component | Responsibility | Status |
|---|---|---|
| `core/floors/` (new package: `change`, `verdict`, `folding`, `passages`, `traceability`, `quotations`, `structure`, `preservation`, `sizes`, `judge`, `read`, `replay`, `audit`) | Four checks that call no model, as pure functions over two snapshots of the vault, and the size measure beside them. One judge serves the replay of a history and, in part two, the gate. Only `read` and `replay` touch git (`dec-draft-4066cbd2`, `dec-draft-b1098839`) | Built |
| `store/tree.py` | A read-only store over a snapshot of a commit, so lint and every other reader of the protocol works on a commit as on a folder (`dec-draft-4066cbd2`) | Built |
| `core/vcs_trees.py` | A `VaultVcs` mixin: a commit's whole tree with object ids, the bytes of many objects by id, the default branch's own line with what each commit changed, and the commit that last wrote a path | Built |
| `core/content_gate.py` | The one order in which a `work` or a `source` candidate is judged: the floors and their record, the evaluation, the floors once more just before the merge, the ending. A failed floor refuses only while the topic's floors' switch is on; a candidate known not to merge, or that waits for a baseline, asks for no evaluation. `core/work_gate.py` and `core/source_gate.py` keep how each kind lands and is kept (`dec-draft-6448be23`) | Built |
| `core/floors/recorded.py`, `core/operations/record_floor_verdict.py` | One record for each verdict, named by what decided it and never pruned (`dec-draft-465ac657`). The content gate writes them | Built |
| `core/content_verdict.py`, `core/verdict_shown.py` | Which verdict stands for a candidate, judged on the result of a trial merge (`dec-draft-bd7ec431`), its record, and the refusal a stopped pass left unfinished; and the one shape in which a verdict is shown | Built |
| `core/leftover_verdicts.py` | The verdict record that a writer killed between `git add` and `git commit` left staged, which would block every merge: found where the vault's lock is taken, and put back as `HEAD` holds it | Built |
| `core/floors/switch.py`, `core/operations/switch_floors.py` | Whether a failed floor refuses, for each topic: off unless a person turned it on (`dec-draft-b80f3a23`). The content gate reads it at the default branch's tip | Built |

### Package inventory (gate-checked)

Every package under `src/knotica/` with its module count, `__init__.py` included. This is the **single
site** for those counts — a count published twice is a count that drifts once, so no row above restates
one (`dec-073`). `scripts/check_architecture_coverage.py` runs on every `make verify` and fails when a
package's count drifts from the tree, when a package has no row here, when a row names a package that
does not exist, or when any `src/knotica/...` path cited in either architecture document stops
resolving on disk.

The table is a superset of § 3a: `src/knotica/` itself is a package (one `__init__.py`) and needs a row
for the gate, but it is not a component and owns no responsibility. The gate proves every module is
*accounted for*, never that it is *described* — that remains a matter for review.

<!-- aac-override: step 2.1's package counts -->
| Package | Modules |
|---|---|
| `src/knotica/` | 1 |
| `src/knotica/cli/` | 34 |
| `src/knotica/core/` | 117 |
| `src/knotica/core/catalog/` | 14 |
| `src/knotica/core/floors/` | 16 |
| `src/knotica/core/gapfill/` | 7 |
| `src/knotica/core/goals/` | 10 |
| `src/knotica/core/notes/` | 8 |
| `src/knotica/core/operations/` | 26 |
| `src/knotica/core/records/` | 11 |
| `src/knotica/core/session/` | 11 |
| `src/knotica/dashboard/` | 1 |
| `src/knotica/discovery/` | 10 |
| `src/knotica/evals/` | 15 |
| `src/knotica/evals/canary/` | 27 |
| `src/knotica/evals/golden/` | 8 |
| `src/knotica/evals/harness/` | 11 |
| `src/knotica/guillotine/` | 9 |
| `src/knotica/mcp_server/` | 55 |
| `src/knotica/okf/` | 11 |
| `src/knotica/programs/` | 2 |
| `src/knotica/search/` | 4 |
| `src/knotica/service/` | 3 |
| `src/knotica/store/` | 3 |

<!-- aac:end -->

### 3c. Two `core/` leaves worth the words

Kept outside the generated fence above deliberately: this is authored narrative, and a `likec4 gen` over
that region would erase it. Both leaves exist because a consolidated declaration beats a correct copy,
and both have already been re-derived by hand once:

- **`topics.py`** — topic *identity* against the store: `is_topic`, `require_topic`, and the one vault-root
  walk every "which topics are there?" caller shares. A wrapper around a consolidated predicate is still a
  copy of the policy, which is how three modules ended up holding their own topic walk and one of them
  drifted onto an inline re-implementation (td-040). Its pure, store-free counterpart for *path*
  classification is `vault_layout.py`.
- **`jsonl.py`** — lenient JSONL reading for the append-only logs whose value is the rows that *do* parse,
  so a truncated final line from a crashed append cannot take down a whole-file read. Callers needing
  strict parsing raise their own typed error and deliberately abstain.

### 3d. Layer positions and the dependency rule

**Dependency rule (fitness-checked):** arrows point inward toward `store/`. The *only* writer of the
vault is `core.transaction`. `tests/test_architecture_boundaries.py` enforces this across three distinct
scopes — see § 7, which states each invariant next to the check that holds it.

| Layer | Position | Vault mutation |
|---|---|---|
| `okf/` | Domain layer over `core`; adapters are `cli/okf.py` + the `vault_health` dispatcher | **Yes**, only through `core.transaction` (`repair.py`). The one non-adapter member of `RAW_WRITE_PACKAGES` |
| `guillotine/` | Pure read-only analysis; its transaction-bearing adapter is `core/operations/guillotine.py` | **No** |
| `service/` | OS-lifecycle layer *beside* the spine; imports the loop lazily | **No**. Writes an OS unit file and a log directory; shells out to `launchctl`/`systemctl`, never git |
| `discovery/` | Pure outbound-network boundary; inward edges are `core.errors` and, in `config.py` alone, `core.config` | **No** |
| `dashboard/` | Leaf artifact + loader; the `mcp_server` mounts depend on it, never the reverse | **No** |

The one cross-domain edge among them is `guillotine.report → okf.frontmatter`, one-directional and
acyclic. Two `mcp_server` modules carry an `mcp_server → evals` edge at import time: `tools_dispatch_vault.py`
(`evals.llm` credential-name constants) and `tools_datasets.py` (`evals.config.WORKER_SNAPSHOT` and two
`evals.golden` error types). Both stay off the heavy tree: importing the server loads most of `evals/`, but no `anthropic`, `dspy`,
or `litellm` — every one of those is behind a lazy import, which is what keeps the extra off the launch
path.

The lane-rail redesign has replaced the standalone pane surface with a `dashboard/src/lanes/` tree
under the `dashboard/` leaf above. Shared at the tree root: `laneRailState.ts`, a pure,
framework-free derivation module (no Preact, no DOM, no fetch) turning a lane's process position
into the four-state rail vocabulary (`pending`/`active`/`complete`/`blocked`) every rendered rail
reads from (each railed lane renders that vocabulary itself — there is no shared rail component,
because every lane needs a different rule for which stage swaps in a real body); `ArmedButton.tsx`,
the armed-confirm affordance every billed control arms through;
`hostCapabilities.ts`, which decides what the embedding host can dispatch; `HandoffStage.tsx`,
the stage that makes client-as-brain visible by handing a billed cognitive step back to the client's
own LLM as a slash command rather than calling one server-side; and `visibilityPausedPoll.ts`, a
framework-free polling primitive that skips ticks while the tab is hidden, for a lane that owns a
read the app-wide 2 s poll does not make. Three registries sit beside them, each a typed record over
a closed union carrying presentation copy the server payload does not carry, census-bound to the
generated `processModel.ts`: `laneMeta.ts` (per-lane icon, one-line card description, and rail
*shape* — `cycle`/`line`/`checks`), `stageMeta.ts` (per-stage copy, keyed lane-then-stage because two
lanes both declare a `gate` stage), and the process registry — `processContract.ts` types the
six-phase lifecycle (**Surface → Justify → Preview → Progress → Outcome → Next**) and declares the
`ProcessId` inventory, `processRows/<lane>.ts` holds the rows one id-namespace per file, and
`processMeta.ts` is the assembly that spreads them. Rendering that contract: `ProcessBrief.tsx`
(phases 2–3, the *why* and the *what will it cost* beside the trigger), `ProcessOutcome.tsx`
(phases 5–6, the result and the `NEXT STEP` block), and `LoopStrip.tsx`, the strip above a lane's
rail that carries position and whether the lane closes back on itself. `stageFocus.ts` holds the
client-owned **focus** axis strictly orthogonal to the server-declared **state** — focus is never
stolen, and `aria-current="step"` stays bound to state alone. Below it, one directory per lane — `home/`, `learn/`,
`answer/`, `fill/`, `improve/`, `tend/` — each holding that lane's rail component and its
stage components, except `home/`, which has neither: Home is a flat cross-topic attention inbox
(`HomeLane.tsx` over the pure `attentionRows.ts`), reading `wiki_status(view="attention")` on its
own 10 s visibility-paused cadence, so it has no rail and no stage state to derive. Six lanes are
the whole navigable surface: no standalone `*Pane.tsx` module remains, and every legacy `?pane=` key
degrades to the lane that absorbed its work (`paneRouting.ts`). Within a vault Home is the default landing — an omitted
`?pane=`, an MCP-App mount that names a vault or topic but no `lane` argument, and any unrecognised value all
resolve there; a bare address opens the overview, the level above the lanes (`paneRouting.ts::resolveLevel`). **Cross-lane navigation is one owner and one seam.** `App.tsx` remains the sole
router — it alone sets the pane, writes the URL and publishes an arrival — and the whole mechanism
lives in `src/anchorNavigation.ts` (at `src/`, not under `lanes/`: it reads the routing allowlist,
and the cross-lane census forbids a lane resolving panes for itself). Any lane may *publish* a
destination: `lanes/laneNavigation.ts` holds exactly one callback, registered by `App` on mount and a
no-op until it is, so a `ProcessOutcome` twenty stage bodies deep reaches it through
`publishOpenAnchor` rather than a cross-lane prop threaded through every intermediate component.
Every caller passes an `onOpenAnchor` `(lane, stage)` pair that came out of a registry — `PROCESS_META`'s
`next` anchors or `ATTENTION_KIND_META`'s row anchors — both census-validated against `LANE_STAGES`,
so the router cannot be handed a destination the process model does not declare. Publishing is open;
routing is not. Presentation
shared by two lanes lives beside the tree rather than inside either one (`answerPresentation.tsx`,
`notePresentation.tsx`).

## 4. Interfaces

### MCP tool surface

**21 tools**: 13 Tier-1 flat conversational tools, `open_dashboard`, the unlaned `vault` dispatcher,
and the 6 process-lane dispatchers. Every tool resolves config per call through
`mcp_server/vault_ctx.py` and returns a structured envelope, never a transport exception (`dec-001`).
Mutating dispatcher actions accept `mode=dry-run|apply`. The per-tool parameter and return tables are
published once, in [`docs/reference.md`](../docs/reference.md) — gated against the live registry by
`scripts/check_surface_consistency.py`, so this section names the surface and never restates its
shape (`dec-073`).

The 14 flat registrations, by module: `tools_read.py` — `list_topics`, `read_page`, `search`,
`list_links`; `tools_write.py` — `write_page`, `store_source`, `curate_example`; `tools_query.py` —
`query`; `tools_status.py` — `wiki_status`; `tools_gaps.py` — `gap_report`; `tools_ingest.py` —
`ingest_progress`; `tools_notes.py` — `note_capture`; `tools_guide.py` — `read_protocol`;
`app_ui.py` — `open_dashboard`.

| Dispatcher | Actions |
|---|---|
| `vault` | `list` \| `status` \| `use` \| `add` \| `create` |
| `home` | none — the router takes no arguments |
| `learn` | `create_topic` \| `store_source` \| `ingest_progress` \| `write_page` \| `ingest_activity_read` \| `curate_example` |
| `answer` | `query` \| `curate_example` \| `note_capture` \| `gap_report` \| `notes` |
| `improve` | `datasets` \| `golden` \| `baseline_probe` \| `curate_example` \| `notes` \| `loop` \| `arena` \| `compile` \| `branches` \| `prompt_diff` \| `metrics_read` \| `query` \| `goals` \| `hot` \| `progress` |
| `fill` | `gap_report` \| `gaps_read` \| `review_gap` \| `notes` \| `gapfill_discover` \| `suggestions_read` \| `suggestions_review` \| `store_source` \| `ingest_progress` \| `write_page` \| `ingest_activity_read` \| `source_ingest_open` \| `source_ingest_submit` \| `loop` |
| `tend` | `vault_health` \| `lint_check` \| `notes` \| `note_capture` |

The six lane action tables above are **projections of `LANE_MEMBERSHIP`**, not a second declaration —
`tools_dispatch_lane_common.py` generates each lane's actions, call shape and description from
`core/process_model.py`. The eight topical dispatchers the lanes absorbed (`loop`, `branches`,
`compile`, `datasets`, `arena`, `golden`, `notes`, `vault_health`) and the operator flat verbs
(`create_topic`, `lint_check`, `metrics_read`, `baseline_probe`, `prompt_diff`, `suggestions_read`,
`suggestions_review`, `gaps_read`, `gapfill_discover`, `review_gap`, `source_ingest_open`,
`source_ingest_submit`, `session_status`, `ingest_activity_read`) survive **only as the lane
dispatchers' handler seam** — captured function objects, no registration, no alias. A verb that owns
its own `action` parameter takes it here as `<verb>_action`; `improve action=datasets
datasets_action=freeze` is the shape. Calling a removed name flat is an unknown-tool error
(`dec-050`).

Also registered: 4 resources (`knotica://schema/root`, `knotica://schema/topic/{topic}`,
`knotica://schema/resolved/{topic}`, `knotica://index`) plus the `ui://knotica/dashboard` MCP-App
resource, and 4 prompts (`ingest`, `query`, `lint`, `curate`) with static names and lazily-resolved
bodies (`dec-010`).

**Error grammar.** `core/errors.py` holds the shared `ErrorCode` enum, `RETRYABLE_CODES`, and the
envelope constructors every surface returns through. `INVALID_ARGUMENT` signals argument-validation
failure (bad `action`, `mode`, enum, or range) and is distinct from `INVALID_CURSOR` (`dec-040`).
Every dispatcher validates its action against its own `_ACTIONS` tuple before doing any work.
`mcp_server/envelope.py` builds every tool result made from an envelope, in two functions (`success_result`, `_error_result`),
and both pass the envelope through `core/errors.py::transport_safe` before the structured and the text
content are made: a text that cannot be encoded as UTF-8 (a lone surrogate parsed from a vault's JSON
record) travels as its escape written out, so it never fails a call or closes a stdio session, and the
two forms agree. `knotica improve diagnose` applies the same function before it prints.

**Dispatch telemetry.** `mcp_server/dispatch_telemetry.py` is the sink; `mcp_server/recording_server.py`
is the single thing that feeds its `dispatch` signal. `RecordingServer` subclasses `FastMCP` and
overrides `call_tool` — the one method every tool call passes through, flat and dispatcher alike — so
**coverage is a property of the server, not a convention each tool module has to follow**: a newly
registered tool cannot be added without being measured. It records *after* the handler returns, so the
`outcome` is the terminal result rather than an optimistic default; the nine dispatcher call sites this
replaced recorded above their handler, where the result is not yet knowable, and so reported `ok`
whatever happened next. It must be a subclass and not a post-construction patch: `FastMCP.__init__`
binds `self.call_tool` into the low-level handler, so a later attribute assignment is never reached —
measured, and silent when wrong. `record_rejected_action` stays with the handlers that refuse an
unknown action, because it carries the valid set this layer cannot see; a refusal is a distinct
`rejected` event, so the dispatch count stays exactly one per invocation. Their
per-domain counts are the evidence `dec-045`'s falsifier depends on: if the model mis-selects within a
domain, the consolidation hurt and that dispatcher should revert to flat tools. Every signal also
appends a timestamped JSONL record carrying a six-value routing `outcome`, to an **opt-in** sink
named by `KNOTICA_TELEMETRY_DIR`. That sink is deliberately **outside every vault**: tool routing is a
property of the server's tool surface, not of any one wiki, so it must neither fragment across
configured vaults nor vanish while the server is unconfigured. The module stays a stdlib-only leaf by
resolving its own destination at write time rather than taking a root, and writes best-effort — a sink
failure is logged and swallowed, never raised.

**Billing gate.** `improve action=loop loop_action=run_eval` and `loop_action=run_once` are both
two-phase: a bare call
returns a preview and a nonce; only a confirmed second call bills. `run_eval` additionally passes
`force=True`, bypassing the cadence hold; `run_once` does not (`dec-048`). `improve action=goals goals_action=check` is two-phase too: a bare call returns a preview and a single-use nonce for that one goal, and only a second call that passes the nonce as `confirm` bills; the model client is built only then.

### Python seams

- `VaultVcs.clone_to(dest_root, ref=None) -> VaultVcs` — the frozen-corpus mechanism. A read/checkout
  method, never a mutation, so `evals/` may call it directly (`dec-017`).
- `vault_mutation_span(..., acting=)` — its outermost entry admits the write before any byte: the vault's writer floor, and, when `acting` names an unattended principal, that topic's switch. Without `acting` it checks the floor only. `VaultTransaction(..., clone=)` — `clone=True` marks a transaction made on a loop clone, which never raises the writer floor (`dec-163`, `dec-164`).
- `LLMClient.complete(*, snapshot, system, messages, temperature=0.0, max_tokens, json_schema=None) -> Completion`
  — the one network seam (a Protocol). `AnthropicClient` resolves credentials OAuth-first
  (`CLAUDE_CODE_OAUTH_TOKEN` preferred; the metered `ANTHROPIC_API_KEY` is a noisy fallback) and records
  `auth_mode`; `FakeLLMClient` is the zero-network double (`dec-014`).
- `build_metric(...)` → `score(gold, prediction, trace=None) -> float | bool` — the triple-consumer
  seam: a bounded per-example quality float when `trace is None`, the bool `quality >= threshold` when
  set (`dspy.Evaluate`'s convention) (`dec-012`).
- `run_eval(topic, *, source_root=None, ref=None, llm_client=None, config=DEFAULT_CONFIG, cache=None, work_root=None, on_example=None, on_substage=None, on_outcome=None, **overrides) -> EvalRunResult`
  — clone → load golden → `dspy.Evaluate` → compose scalar → one `VaultTransaction` on the clone. The
  three callbacks are the progress seams the watcher wires to `core.loop_progress`; `on_outcome` fires
  once per example with `(id, status, error_class, detail)` (`dec-053`).
- `harness_version(judge_prompt_hash, config=DEFAULT_CONFIG) -> str` — the instrument fingerprint, so
  two scalars from different instruments are never silently compared. Folds the judge prompt hash, judge
  and worker snapshots, judge sample count, runner config hash, and scalar formula version. `num_threads` is deliberately
  **excluded**: parallelism changes wall-time, not the measurement.
- `LoopRunner.observe_default(*, auto_baseline=True, force=False) -> LoopCycleResult` — the observe leg;
  `poll_once() -> LoopCycleResult` — the gate leg, at most one pending candidate per call.
  `set_baseline_policy`, `rebaseline(mode)`, and `mark_observed()` change gate state without an eval.
- `write_heartbeat` / `read_runner_liveness` and `write_progress` / `read_progress` — plain filesystem
  pairs under `.knotica/locks/`. No `VaultStore`, no git, no commit.

### Diagnostic manifest (schema v2)

The per-run manifest at `<topic>/.knotica/eval-runs/gen-<N>/manifest.json` is the diagnostic substrate
the fault classifier reads. It self-versions via `manifest_schema_version` (today's value is 2; an
unversioned manifest is implicit v1, which the classifier refuses). Per golden example it carries a
stable `id` (the edit-stable `QARecord.id` join key) and `pages` (the ordered top-K retrieval trace),
and it populates `held_out_delta` with a scalar delta plus per-`id` score and trace diffs against the
prior generation, `null`-never-`0` when no comparable prior exists. Retrieval *scores* are excluded —
rank order only, so the contract survives a future vector-backend swap. The change touches no eval
scalar and no `harness_version` input, so it triggers no baseline re-freeze (`dec-023`).

## 5. Data Flow

**Mutating op.** `client → MCP tool / CLI → core.operations.<op> → resolve config (per call) →
VaultTransaction: flock → admission (the writer floor; for an unattended principal, the topic's switch) → write() buffers and secret-scrubs at declaration → (block exit) diff against
disk, dropping unchanged writes → store.write_text_atomic per path → append log.md → vcs.commit_paths
(one path-scoped commit, subject `knotica(<op>): <topic> — <title>`) → release flock → Result`. A
transaction whose writes all match disk short-circuits: `changed=False`, **zero commits**. On any
exception the rollback restores exactly the touched paths. `core.transaction.vault_mutation_span` holds
the flock across a *sequence* of transactions when a caller needs several commits to be atomic against
other writers.

**Read op.** `client → tool → core read fn / search backend → Result`. No lock, no commit.

**Prompt.** `client slash-command → prompts/get → lazy body: resolve config → unconfigured?
setup-guidance : read `.knotica/prompts/<op>.md` (topic override else root default) → body`.

**Note capture.** `note_capture → capture_note → validate → plan the anchor (substring-match the quote
against the claimed pages, degrading to page or topic fidelity rather than guessing) → one
VaultTransaction → read the note back with anchors resolved → Result (a pre-composed `placement`
sentence + any `ANCHOR_DEGRADED` warning)`. Anchoring never fails the call.

**Note resolution** (every `notes` read and every capture readback). `for each anchor:
vcs.read_file_at(pinned_at, page) + store.read_text(page) → resolve_anchor → Projection {status,
fidelity, span, score}`. A pure function of two text blobs, recomputed on every read rather than
cached, so a resolver improvement applies retroactively to every existing note without touching a file.

**Retrieval diagnostic read** (`improve action=diagnostics_read`, `knotica improve diagnose`). `read_diagnostics →
store.is_linked + store.list_dir of eval-runs, then store.is_linked + store.read_text of each generation's
manifest.json (nothing is read through a link) → one VaultHistoryQueries.read_file_at (corpus_ref, golden set)
at the evaluated commit → one VaultHistoryQueries.entry_names_under (a git ls-tree of the topic's folder at that
commit, names quoted by git and unquoted here, so a name holding a line break arrives whole) → the golden set
accepted only when body_sha256 of the text, as the evaluation read it (carriage returns read as line feeds),
equals the manifest's dataset_sha256 → pure diagnose_question per question → Answer`. A cited page exists when
its page path is one of the listed names, exactly as written: a file, a symbolic link (never followed) or a
folder; a cited name holding a NUL or text that cannot be encoded as UTF-8 equals no listed name, so no check on
the cited side is needed. Each generation costs at most three git processes, whatever its questions cite: the
golden read, the listing, and a commit check only when the golden read finds nothing. Each of the three reads
(the manifest, the golden set, the listing) turns a failure of the operating system or of git into that
generation's own skip reason, so one unreadable generation never fails the call and no answer carries a path of
the machine; the pure steps between them are not guarded. git's text is read and written as UTF-8 whatever the
locale (`VaultVcs._run`). No clone and no cache: nothing is stored, so a later freeze or ingest never rewrites an
earlier evaluation.

**Eval op** (headless, no client-brain). `resolve config → VaultVcs.clone_to(tmp) at HEAD
(corpus_ref = git:<sha>) → load golden.jsonl → per example: baseline runner drives the clone's query.md
with in-process retrieval → cached N-median LLM-as-judge + deterministic citation integrity → hinged
budget-relative scalar → MetricsRecord → VaultTransaction(clone, "eval") → source vault untouched`.
Runs on a knotica-owned credential, env-only, never on the server launch path (`dec-014`).

**Unconfigured boot.** The server registers every tool, prompt, and resource with zero vault access;
the first call resolves config and returns `unconfigured` until `knotica init`, `knotica desktop`, or
`vault action=add|create` writes `config.toml`. Picked up per call — no restart (`dec-004`).

**Daemon cycle** (`service`). Each cycle reads every configured vault's topic switches at the default branch's tip, one batched blob read per vault, and ticks only the topics reading `on`. A topic reading `off` gets no heartbeat, clone, request or commit, and the configured default is read nowhere in the cycle. When the code on disk has changed since the process started, the same change seen at two cycle tops in a row ends the daemon at that boundary with status 75, and the supervisor starts it again (`dec-158`, `dec-165`).

**Watch tick** (headless). `poll → observe_default: cursor moved? → content changed (ignores log.md,
non-prompts .knotica/ paths, and every family outside SCORED_FAMILIES)? → _observation_hold (active
ingest, quiet window) → retry_hold (attempt identity + failure backoff) → _cadence_hold (skipped when
force=True) → _ensure_union_log_merge → note_attempt → write LoopState (suppressed when the attempt
records nothing new) → pin eval_ref → clone → run_eval → fetch the metrics commit into loop/r/<sha> →
merge → prune merged result branches → baseline unset? auto-freeze : instrument changed? re-freeze :
policy=best and scalar>baseline? ratchet : compare → regressed? classify faults, then heal prompts via
the arena unless every regressed question is knowledge-cause → gate: poll_once → one pending loop/c/*
tip → evaluate on a clone → keep or discard`.

**Judging a content candidate** (step 3.1). `the default branch's tip, and the candidate merged into it in a
throwaway clone (no lock) → two snapshots by object id → the four floors and the sizes → the verdict record on the
default branch → cannot be merged? refuse and keep : failed and the topic's floors' switch on? refuse and keep, both
with no evaluation : no frozen baseline? wait : evaluate on a clone, compare → the wiki or the switch changed since?
judge again → land or keep → what became of it, in the same record`. A commit of a vault's history is judged by the same function against its first parent, and
nothing is written (part one).

### Baseline transitions

`LoopState.baseline_policy` (`"latest"` default, or `"best"`) governs what an observation does to the
frozen baseline. Evaluated in `observe_default`:

| Condition | Action |
|---|---|
| No baseline yet, `auto_baseline=True` | Freeze the observed scalar (a fresh topic self-gates with zero setup) |
| Observation's `harness_version` differs from the baseline's | **Instrument re-freeze** — never a regression |
| Reading `better` than the baseline, policy `best` | Ratchet the baseline up (high-water mark) to the one-run reading |
| Reading `better` or `within_noise`, either policy | Hold; the decision passes |
| Reading `worse` | Regression — classify, then heal |
| The stored baseline moved while the pass evaluated | Decide against the stored one; write no baseline this pass |

Verdicts come from the one comparison decision (§ 3b, "Noise band and the one comparison decision", planned at step 1.3): `better` (for the raise) and `worse` both beyond the alarm multiple, the comparisons every pass makes, in standard errors of the comparison, the band's σ times √(1 ÷ 1 + 1 ÷ `baseline_runs`). With no band in use the standard error is zero and the rows read as before: `>`, `>=` and `<`. The pass re-reads the stored baseline inside the vault's lock after its evaluation (closing `td-086`).

`latest` never ratchets on a win: only auto-freeze and instrument re-freeze move the baseline. A
baseline is only meaningful under the harness fingerprint that produced it, which is why a judge-prompt
edit, model rotation, or dspy upgrade re-freezes rather than comparing across instruments; the
loop-state commit message records both scalars for audit. `rebaseline(mode)` freezes from
`metrics.jsonl` with no eval, restricted to records matching the newest `harness_version`;
`mark_observed()` adopts HEAD as observed after a human reconciles an interrupted run.

### Branch topology

| Prefix | Meaning | Lifetime |
|---|---|---|
| `loop/c/*` | Pending candidates awaiting the gate — prompt candidates `loop/c/<sha>`, source candidates `loop/c/<topic>/source-<id8>` | Deleted on keep (fast-forward) or discard; a refused source is renamed to `loop/x/*` |
| `work/claim/<topic>/<item>` | An open session claim, with its own copy of the vault under `.knotica/worktrees/` | Removed by `end`: published to `loop/c/*`, or deleted when it holds no commit |
| `work/refused/<topic>/<item>.<sha12>` | Published work the gate refused (worse, merge guarded, or merge conflicted), every commit kept | Kept; `begin` lists it as awaiting rework |
| `work/failed/<topic>/<item>.<sha12>` | Published work whose evaluation raised, every commit kept | Kept; `begin` lists it as awaiting rework |
| `loop/wip/*` | In-flight source ingest on a server-managed worktree, invisible to the gate until published | Published to `loop/c/*` or abandoned |
| `loop/x/*` | Quarantined refused source candidates carrying a bounded per-question dilution diff | Kept, pruned to newest 5 per topic |
| `loop/r/*` | Merged observation-eval audit pointers | Already ancestors of the default branch; pruned beyond the newest 5 |
| `compile/*` | Pending compile proposals awaiting promotion | Deleted on promote or discard |

`core/branch_namespaces.py` is the single declaration of the prefixes in this table and the classify/parse
helpers. A source candidate is distinguished from a prompt candidate by branch name alone — no
persisted `candidate_kind` (`dec-036`). A source candidate that regresses is **quarantined, never raced
through the arena**: the arena heals prompt regressions, and racing a prompt against content dilution
risks a prompt that masks it (`dec-038`). Pruning is best-effort and never fails the operation that
triggered it; unmerged pointers are left as evidence of an interrupted run.

`log.md` is append-only, so concurrent branches legitimately append at the same location.
`_ensure_union_log_merge` self-heals a `log.md merge=union` rule into the vault's `.gitattributes`
before every merge; the eval clone is pinned *after* the loop's own state commit, so the live side only
reconciles concurrent human activity, which the union attribute absorbs.

## 6. Dependencies

| Slot | Declaration | Contents |
|---|---|---|
| Runtime | `[project] dependencies` | `mcp>=1.28` (resolves 1.28.1), `pydantic>=2.13.4` |
| Headless extra | `[project.optional-dependencies] evals` | `anthropic>=0.116`, `dspy>=3.2`, `litellm<1.92` |
| Dev | `[dependency-groups] dev` | `pytest`, `ruff`, `mypy`, `pyyaml` |

The eval dependencies are declared **only** in the extra, so the wheel `uvx --from … knotica mcp`
resolves never pulls dspy's heavy tree onto the launch path. The extra is the single declaration —
`[dependency-groups]` deliberately carries no `evals` entry, and `tests/test_packaging_evals_extra.py`
holds that shape (`dec-013` → `dec-055` → `dec-067`). The `litellm<1.92` bound is load-bearing on
macOS: litellm ships no macOS wheel from 1.92.0 and the sdist needs a Rust toolchain.

Build backend `hatchling` (src layout; repo-root `vault-template/` force-included into the wheel, with
an editable-install fallback to the repo copy). `git` and `uv`/`uvx` are user-machine prerequisites.
`ripgrep` is a **performance** dependency, not a prerequisite: `RipgrepBackend` falls back to a pure-Python
markdown walk when `rg` is absent, and both engines only choose which files might match — counting,
snippet extraction, and BM25 scoring run in one shared Python pass, so results are identical either way.

## 7. Constraints

Locked invariants. Each is stated with the mechanism that holds it — an invariant with no enforcement
is a wish. Do not violate without updating this section first.

**The process lifecycle contract.** Every user-triggered process — one that spends, mutates the vault,
or hands work to another agent — surfaces itself, justifies itself, previews its effect and its cost,
shows its progress, reports its outcome, and names its follow-up as a reachable destination. The six
answers are declared once per process in `dashboard/src/lanes/processRows/<lane>.ts`, assembled by
`dashboard/src/lanes/processMeta.ts` and typed by `dashboard/src/lanes/processContract.ts`, and are
consumed by shared compositions; no surface authors them inline. The registry is **closed over the `ToolClient` method
surface** — the dashboard's only route to the server — so a process cannot exist without a row, and its
`next` anchors are validated against the lane/stage census in `core/process_model.py`, so a follow-up
cannot point at a destination the process model does not declare. `dec-091`'s anti-dead-end guarantee —
*every state names who acts next* — is the server-side half of this contract; the registry is the
client-side half, and the two are the same rule applied at two layers. Held by
`lanes/__tests__/processMeta.test.ts` (seven groups: completeness against the client surface, trigger
routing, raw-trigger interdiction, phase completeness and its cross-field invariants, anchor validity,
Home-acts-on-nothing, copy uniqueness). `dec-106`.

**The `handoff` stage — an amendment that strengthens client-as-brain, not an exception to it.**
*(Design target; `Status: Planned` until the process-model declaration lands.)* Client-as-brain has
always meant that some steps of a user-facing process can only be performed by the client's LLM — most
sharply Repair's ingest, where the server opens a candidate session and the *client* writes into it via
the additive `candidate=` argument. Until now that showed up in the dashboard as instructional prose in
five places: an instruction card that cannot advance, cannot report and cannot terminate. The process
model declares such a step as a `handoff` stage carrying the matching `/knotica:*` invocation, and the
lane resumes on observation — the server already journals every successful mutating tool without the
client reporting in, and a candidate session's state is fully derivable from branch existence.

Two properties make this a strengthening rather than a loophole. First, `handoff` is **mechanically
held**: a fitness test asserts that a `handoff=True` stage has no dashboard-executable advancing action
and that a `handoff=False` stage has one, so the boundary between what the server does and what the
client's brain does becomes a checked property of every rail instead of a convention. Second, the stage
is built on **observation, not dispatch**: dispatch into the conversation is capability-gated
(`ui/message` on the MCP-App bridge) and structurally absent on the HTTP mount, so it is progressive
enhancement down to copyable command text, and no lane's function depends on it. `core/process_model.py`
is the single declaration; the invariant row above points here rather than restating this paragraph.

**Scope of "the only state" — the one place this is spelled out.** The stateless-server invariant is
about the *server* and about *durable* state. The loop **daemon** is a separate process, and it keeps
gitignored runtime markers under `<topic>/.knotica/locks/`: runner heartbeat liveness, in-flight
per-question eval progress, and the failed-attempt retry clock (`dec-068`, td-031). These are neither
session state nor durable state. Nothing reads them to decide what is *true* — each is a liveness or
pacing signal that a fresh process recomputes or safely ignores, so deleting the directory costs at
most a re-derived interval, and none of them is committed. The invariant is therefore unchanged rather
than widened. `CLAUDE.md` and `docs/architecture.md` state the invariant in their own words and point
here rather than restating this paragraph.

| Invariant | Enforcement |
|---|---|
| **Client-as-brain for interactive work.** The MCP surface is deterministic tools; the client's LLM does the cognitive work. The one server-side-LLM tool on the surface is `query`, which runs under the `dec-014` trust boundary — a knotica-owned, env-only credential, resolved lazily so it never touches the lean launch path. **A step the dashboard structurally cannot execute is a declared `handoff` stage, never a hole** (see the paragraph below) | `dec-014`; `evals/llm.py` credential resolution; the `handoff` fitness test over `core/process_model.py` |
| **Stateless server.** No session state. Vault + `config.toml` are the only durable state, resolved per call; topic and vault are always explicit arguments. Gitignored `.knotica/locks/` runtime markers are outside this scope, not an exception to it | `mcp_server/vault_ctx.py`; `dec-004`, `dec-074` |
| **Vault/code separation.** The wiki is a separate git repo at a user-configured path; several named vaults may be configured and the active one is switchable at runtime. All vault access goes through `VaultStore` — never hardcode a vault path | `core/config.py`; `PathOutsideVaultError` |
| **One git commit per mutating op, flock-guarded.** Load-bearing: stdio servers may be long-lived and shared across sessions. A no-op transaction is a sanctioned exception — it makes zero commits rather than an empty one — and the repair's undo is the second: it moves the default branch and makes no commit, after a bundle of the commits it removes verifies, and only on a person's confirm (`dec-162`). A ref move (creating, publishing or removing a work item's claim) is not a commit. It is made inside the vault's mutation span, and `end` is one operation that makes one commit (its journal entry) and at most one ref move. A failure between the two leaves the entry committed and the claim open (`dec-169`) | `core/lock.py`; `dec-008`, `dec-046` |
| **`core.transaction` is the only writer, and it never writes through a link.** `LocalFSStore` refuses a write or a delete (`PathOutsideVaultError`) when the path, or a folder on the way to it below the vault's root, is a symbolic link, or when the path has a `..` segment (through a missing folder, `missing/..` would hide a link from the check); the root may itself be reached through one, and reads follow links (`tests/test_store.py`, `tests/test_store_links.py`). `write_text_atomic` and `delete` are callable from nowhere else — checked **codebase-wide**, with `store/` excluded because it implements the primitive, and a structural carve-out for receivers bound by `with VaultTransaction(...) as name`. `commit_paths`/`rollback_paths` are likewise sole-caller checked codebase-wide | `tests/test_architecture_boundaries.py` |
| **Adapters never mutate the vault directly.** `cli/`, `mcp_server/`, and `evals/` may not import `core.lock`, may not shell out to git, and may not raw-write. `okf/` joins them in the raw-write scan as its one non-adapter member — because `okf/repair.py` once wrote pages and its own report raw and shelled out to git outside the transaction (td-020). Named exemptions exist for `cli/init.py` and `cli/service.py` (subprocess) and `cli/init.py::patch_desktop` (the Claude Desktop config) | `tests/test_architecture_boundaries.py`; five of its twelve tests are explicit non-vacuity guards |
| **`search/` depends on exactly one `core` module** — the zero-dependency `core.vault_layout` leaf — so a search result can never disagree with the rest of the codebase about what a path holds, and the edge stays acyclic | `tests/test_architecture_boundaries.py` |
| **Loops always work on a git clone**, never the live vault; results return as branches for human review. A work item's claim and its copy of the vault are on the live vault, as an ingest session's are. They are not a loop. The gate judges published work on a clone, as it judges every candidate (`dec-169`) | `LoopRunner.observe_default`; `dec-017` |
| **Single source of truth for prompts.** Operation prompts live in the vault (`.knotica/prompts/`, root defaults + earned topic overrides) and are simultaneously the MCP-prompt UX surface and the DSPy/SIA-evolvable substrate | `core/prompts.py`, one resolver behind both surfaces |
| **Graceful unconfigured boot; never `alwaysLoad`** on the knotica MCP server | `.mcp.json`; `dec-005` |
| **Obsidian hard-ignores dot-paths** — no user-facing content in or linking into `.knotica/` | `search/ripgrep.py` skips dot-folders in both engines |
| **The `notes` family never reaches a scored surface.** Two distinct mechanisms, and conflating them has caused defects: *by omission*, `note ∉ SCORED_FAMILIES` and `notes ∈ RESERVED_TOP_LEVEL_NAMES`, so topic enumeration never sees it and the loop never wakes on a note edit. *By filter at the point of use*, the whole-vault page walk and the lint link map deliberately span every family — a whole-vault lint reports violations inside a note too — and the scored view is taken through `links.iter_scored_page_paths`, lint's `_is_scored_*` predicates, and search's `families` allowlist (bound into the pagination cursor so a walk cannot change its family selection mid-page) | `core/vault_layout.py`, `core/links.py`, `core/lint.py`, `search/cursor.py` |
| **The eval bridge is the one sanctioned crossing.** `core/operations/promote_note.py` is human-invoked, derives `pages_used` from live anchors' KB pages so a note path can never enter `qa.jsonl`, and **always refuses** `target="golden"` — a one-way door belongs behind human review | `dec-059`, `dec-066` |
| **Note anchors are append-only.** `reanchor` appends a `reanchored` record, `detach` appends a terminal one; nothing already written is edited or removed, and index 0 stays byte-stable so capture's idempotency fingerprint holds. Transaction titles derive from the note id alone, never the quote — an anchor's quote is verbatim KB prose and `log.md` is a scored family. The loop never writes into `notes/` | `core/operations/reanchor_note.py`; `dec-061` |
| **The band is a person's act, and every comparison of a scalar goes through one decision.** `band-adopt` is an `instrument` operation; the loop-state writer keeps the band, the baseline's run count and its measurements on any record with no reading and reads the stored state inside the lock; a merge into the default branch is refused when what it would commit changes a topic's `loop-state.json`, `autonomy.json`, `goals.json` or `charter.json`, a noise record, its frozen golden set or the root's `.knotica/format.json`, or leaves a link at the vault's top level, at or under a topic's `.knotica` or under the vault root's own `.knotica/`, or a file where `.knotica`, its `noise` or its `datasets` folder belongs, or adds, changes or deletes one of git's own control files (`.gitattributes`, `.gitignore`, `.gitmodules`, at any depth), whatever the branch's history (`vault_layout.merge_refusal`); the store never writes or deletes through a link, so a link the guard lets in among a topic's pages cannot alias a record; `core/comparison.py::decide` is the one comparison, over fifteen declared members | `core/transaction.py`, `core/loop_state.py`, `core/vcs.py`, `core/vault_layout.py`, `store/local.py`; `tests/test_band_adopt_writer.py`, `tests/test_loop_state_locked_read.py`, `tests/test_merge_guard.py`, `tests/test_merge_guard_golden_set.py`, `tests/test_merge_guard_history_shapes.py`, `tests/test_merge_guard_control_files.py`, `tests/test_store_links.py`, `tests/test_comparison_fitness.py` |
| **Machine-record schemas are frozen** with a per-record `schema_version`; new fields are additive; a whole-file rewrite keeps every field its writer does not know, a record its writer cannot read is refused and never rebuilt, and each vault's `.knotica/format.json` holds a writer floor that refuses a build below it (`dec-160`, `dec-163`) | `dec-006`, documented in the vault's root `SCHEMA.md` |
| **No path that something else names reaches a dot location.** Every reader of a path a caller, a page's link, a note's anchor or a golden review's staging row names reads it through one seam, `core/named_paths.py`, which answers a path whose location, links followed, has a segment beginning with a dot (a single dot dropped, a double dot folded) exactly as it answers a name that never existed: at the head, and at a commit, where git follows no link and the lexical fold is the whole test. A link that loops or leaves the vault leads nowhere in it, so a path through one is absent; a path that leaves the vault as written is refused. The canary folder's name, `CANARY_DIR`, exists, and the metadata tree lists the folder by name and opens nothing in it; the canary's own acts are planned, below. Limits: a hard link made by hand, a link committed by hand as the last segment of a named path (read at a commit as the link's own text), a page that is itself a link into a dot location (refused by the units that follow the seam, read through by page readers), and the page walkers, which follow a link made by hand as before | the probe tuple `NAMED_PATH_READERS` (`tests/test_named_path_readers.py`) and the census of path-naming parameters (`tests/test_named_path_census.py`); a reader of a link inside a page's text, and a new action of a dispatcher the tuple already holds, are held by review alone |
| **The canary is read by nothing that improves.** *(Roadmap step 1.4: built.)* **Built:** the canary is frozen in one `canary-freeze` commit sealed by the digest a person signed; its questions are parsed only by its own acts, and a report checks a canary by hashing its file and its manifest, never parsing a question; the other sets stay disjoint from it through its manifest's normalised question digests alone (`curate_example`, the trainset bootstrap, a golden freeze, and the canary's own generation and freeze compare digests, never questions); a canary act's process channels are sealed for its whole span and everything it lets out of the process leaves through one renderer; a merge may not change anything at or under a topic's canary folder, nor a topic's `golden.staging.reviewed.jsonl`; and a canary operation is refused as a write of loop state. **Built:** every look is committed by one operation before anything of its score is rendered, and the closed set of comparisons has fifteen members, each row naming what it reads (`main-scalar`, `main-answers`, `canary`) | the isolation scan (`tests/test_canary_isolation.py`), the raw-write scan (`tests/test_canary_raw_writes.py`), the merge guard (`vault_layout.merge_refusal`); the comparison fitness scan (`tests/test_comparison_fitness.py`); `dec-138`, `dec-141` |
| **A goal closes only by its check.** No unit takes a value for `passes`, `closed_at`, the counters or the evidence; the verdict is committed as one `goal-verdict` record by a `gate` principal named `goal-check`, by `operations/goals_record.py`, the one writer of the record, which reads it inside the lock; a sibling is answered by no unit before its goal first closes | `operations/goals_record.py` (the one writer, reads inside the lock); `vault_layout.merge_refusal` (the merge guard); `tests/acceptance/test_goals_check.py` |

### Approved for step 2.3 (2026-12-19), built

*(`Status: Built`.)*

- **A generated vault has one writer.** The catalog is a vault knotica generates: only its build writes it, and `VaultTransaction` refuses every other operation on a vault holding the catalog's stamp, where the commit is made (`dec-172`). It is data, like every vault; its content is derived from the knowledge vaults' committed state and rebuilt, never edited.
- **The configuration names the catalog.** `config.toml` gains a top-level `catalog_vault` beside `default_vault`, written only by the person-only act that creates the catalog; it never names the default vault, which every route that sets `default_vault` refuses. It is configuration, not new local state (rule D1): the catalog's content and history live in its git vault.

### A candidate's floors are judged before it is evaluated

*(`Status: Built`, step 3.1. No invariant above is moved; one is added.)*

- **A candidate that carries content is judged by the floors before any billed evaluation.** A floor calls no model, reads no clock and writes nothing: it is a function of two states of the vault, the default branch and what the merge would land. Its verdict is recorded on the default branch whatever it says. A failed floor refuses only on a topic whose floors' switch a person turned on, and what a floor cannot decide asks for a look and never refuses. Held by a fitness test over the package's imports, by the acceptance scenarios of the gate and by the write path's refusal of the switch's operation to anyone but a person (`dec-draft-4066cbd2`, `dec-draft-6448be23`, `dec-draft-b80f3a23`).
- **The merge guard's list holds two more:** a topic's floors' switch and any verdict record. The repair never restores either (`dec-draft-465ac657`, `dec-draft-b80f3a23`).

### Every commit names its principal; human touches are read from history

*(`Status: Built`. Decisions `dec-126`, `dec-125`, `dec-124`. User-facing reference: [`docs/reference.md`](../docs/reference.md#who-acted-trailers-the-declaration-and-the-human-touch-metric).)*

- **Every commit knotica makes names its principal.** This covers a transaction's commit, a merge knotica makes and the vault-initialization commit. Each ends with four git trailers, in this order: `Knotica-Principal-Kind` (`human`, `agent`, `gate`, `policy`), `Knotica-Principal-Id`, `Knotica-Surface` (`cli`, `mcp`, `dashboard`, `loop`), and `Knotica-Operation`, the exact operation from a closed, additive-only set. The block is written directly into the message as its last paragraph; a merge appends it to git's own merge message. The commit subject, the `log.md` entry, and the git author and committer are unchanged. Git history is the audit trail; `log.md` keeps only the latest entry per page, so it cannot be one.
- **The principal is a value parsed once at the adapter edge.** The MCP handler, the CLI command and the loop factory each produce it, and it is passed as a required argument down to the commit writer. It is never read ambiently and never stored between calls, which keeps the stateless-server invariant: a declaration lives exactly as long as its call.
- **Undeclared calls default to the owner.** On `cli`, `mcp` and `dashboard`, an undeclared call records `human`/`owner`. A scheduled loop pass records `policy`/`loop`, and a gate's verdict records `gate` (the gap-fill gate and the goal check, whose principal id is `goal-check`). Locally the principal is self-declared, the dashboard's surface included. It becomes authenticated only when authentication lands. The principal's kind is also what the access decision below grants or refuses a unit by.

### Every unit is classified, and access is decided once at each entry point's edge

*(`Status: Built`, roadmap steps 1.2 and 1.3. Decisions `dec-127`, `dec-129`, `dec-128`, `dec-131`, `dec-130`, `dec-132`.)*

- **Every unit of work has exactly one capability class** — `read`, `write`, `operate`, `admin` or `instrument` (what knowledge is measured against, and whether the loop may act on it unattended), the strongest effect winning — declared once in `core/capabilities.py` as immutable data. A unit is a published tool without actions, an action of a tool or lane-routed verb, a form of one (the read and the change of `loop cadence`), a command, a mode of `improve loop`, or the loop pass on its schedule; a lane tool has no class of its own. A suite test compares the classification with the live server and the live command-line parser both ways, so an unclassified unit or a class for a vanished one fails `make verify` and CI. `docs/reference.md` lists every unit with its class, held to the code by the same suite.
- **One pure decision, `core/access.py::decide`, is called once at each entry point's edge, before anything else**: in the MCP server's `call_tool` (stdio, HTTP and the dashboard alike; after an unknown tool or action is delegated unchanged and the declaration is parsed), in the command line's `main` (after parsing), and at the top of each scheduled tick of the service and the watch. A pass started by a call is decided as that call. A scheduled tick of the daemon or the watcher reads the topic's switch and ticks only a topic switched on, and the edge decision is unchanged; the stateless-server invariant holds, since the switch and the floor are commits in the vault and the code-freshness state lives in process memory only (`dec-158`, `dec-165`). The decision takes one request (the unit, the whole principal, and the vault and topic as the call names them), so a richer policy later changes no call site; the shipped policy reads only the class and the kind. No core operation takes a class or a policy, so a core function called directly is not checked for any class but `instrument`.
- **Four checks inside `core`'s write path, and two limits they do not close.** (1) `VaultTransaction` refuses, before any lock or write, an instrument operation (`rebaseline`, `baseline-policy`, `band-adopt`, `golden-freeze`, `golden-review`, `canary-freeze`, `canary-record`, `canary-noise-record`, `autonomy`, `unattended-revert`, `goals-approve`) recorded for a principal whose kind is not `human`, whoever called it: a script, a worker, an entry point added later. (2) The loop-state writer reads the stored state inside the vault's re-entrant lock, so what it keeps is what is stored when the commit is made, never a copy read before the lock. It changes a baseline only when its record carries the reading the baseline was taken from (a hand-set operation needs none), and that reading justifies a one-run baseline only (`baseline_runs` 1, no measurements), never a mean: a record with no reading keeps the stored baseline whole, with its run count and measurements, the policy and the band, and writes the rest, and a reading that does not match the baseline written is refused. The baseline's policy is held the same way: a record of the loop's own state never changes it, with or without a reading. The band and its multiples change only by `band-adopt`, the fifth hand-set instrument operation, which takes the band and the baseline from its caller and every other field from what is stored. A pass's own baseline bookkeeping is recorded as `loop-state` and carries its reading, so it goes through. Two further checks sit at the same two lock entries every write takes, after the lock and before any byte: the vault's writer floor, and, for an unattended principal, the topic's switch. Both read the canonical vault under the lock and refuse by releasing it (`dec-164`, `dec-163`, `dec-158`). (3) A merge into the default branch, a promote included, is refused when what it would commit changes a topic's `loop-state.json`, `autonomy.json`, `goals.json` or `charter.json`, a noise measurement record, its frozen golden set (`golden.jsonl` or `MANIFEST.json` in `<topic>/.knotica/datasets/`), the golden review's reviewed file (`golden.staging.reviewed.jsonl`, in the same folder) or anything at or under its canary folder (`<topic>/.knotica/canary/`), or the vault's `.knotica/format.json`, or leaves a link (symbolic or a gitlink) at the vault's top level, at or under a topic's `.knotica`, or anywhere under the vault root's own `.knotica/` (the ingest journal, the loop's markers and the nonces are written there directly, not through the store, following a link), or a file where `<topic>/.knotica`, its `noise`, `datasets` or `canary` folder belongs, or that adds, changes or deletes one of git's own control files anywhere in the vault (`.gitattributes`, `.gitignore`, `.gitmodules`: an attribute could re-encode the loop state at its next write and leave it unreadable, so no merge brings one in; they are written on the default branch directly, by a person's commit, by the scaffold and the migration that install the template's, and by the loop's own repair of the log's `merge=union` rule in `.gitattributes`) (`MachineRecordMergeError`, naming each path; the rule is `vault_layout.merge_refusal`; the store reads through a link). The guard judges the merge's own result, whatever the branch's history: `merge_branch` compares what is staged for the merge commit, conflicted entries read as their incoming side, with the default branch's head, aborts the merge on a refusal, and judges again before `continue_merge` commits a merge a caller resolved; a cheap check before git touches the working tree refuses the common case, and is exact (and for a fast-forward the whole check) when the branch shares one merge base with the head, while with several (each side merged the other) it stands aside, since git diffs against one base and merges from all of them. So those records reach the default branch only by their own writers, the golden set only by a person's `golden-freeze`, and no merge makes a band stale; what the default branch wrote after the fork never counts against a branch, nor does a protected file a branch changed and changed back. A link elsewhere among a topic's pages still merges: the store refuses to write or delete through a link (the path, or a folder on the way to it below the vault's root; the root itself may be reached through one) or at a path with a `..` segment, so writing such a page cannot reach the record it points at. The other files of the `datasets` folder (the review's staging file, the training set) are outside the refusal. **Not stopped:** (a) code running inside knotica's process that fabricates an evaluation hands the writer a reading it made up, and nothing inside the process can stop it; the hidden `--fake-scalar` form of `improve loop` is the one such route the command line offers, and the classification answers it by naming it an `instrument` unit (the caller supplies the reading), not by closing the route. **Closed by step 1.3** (`dec-130`, `dec-132`): the former limit (b), a pass that measured a new baseline replacing one a person set by hand while the pass was evaluating (`td-086`). Every deciding site (the loop's observation and its high-water raise, the source candidate's gate, the prompt candidate's gate) re-reads the baseline inside the lock after its evaluation and decides there; a pass that finds the baseline moved writes no baseline of its own.
- **The band and the comparison decision.** A comparison of a scalar with a baseline is made in one place: `core/comparison.py::decide` answers better, worse or within noise, in standard errors of the comparison, for exactly fifteen members declared there as data (`Member`, `MEMBER_RULES`). `tests/test_comparison_fitness.py` fails the build when any other module compares a scalar with a baseline or reaches the decision, so a further comparison is a change to the specification and not a convenience. A topic with no band in use decides by the sign of the difference, as before. The band is data in `loop-state.json` (the spread, the repeats and questions it rests on, the measurement ids, the harness version and golden manifest it was measured on, and its multiples: 2, 2 and 3 by default) and reads stale at once when the golden set in force differs. `td-087` (per-question comparisons) and `td-088` (a shift shared by a whole session) stay open: the decision gives the scalar a rule and a single question none, and the band's reach over days awaits the step's own measurement.
- **Deny by default, and the instrument belongs to a person at the edges.** A unit with no class, or a kind a policy names nowhere, is refused at each entry point: the MCP edge refuses an offered tool or action no one classed, as the command line refuses an unclassed command. `instrument` is refused to every kind but `human` before any policy is read, so no policy value can grant it. The shipped policy, the only one production code names, grants `human` every class and `agent`, `gate`, `policy` the other four. The stateless-server invariant is unchanged: the policy is code, not state, and nothing is stored between calls.
- **Process and OS coupling, and the lean path, are checked.** A suite ratchet holds the modules that start a program, take a file lock, resolve the home directory, reach the OS temp directory or name the runtime lock directory to sets frozen at this step's base; a CI job imports and launches the server on Python 3.12 and 3.13 in an installation without the `evals` extra.
- **Human touches per merged change come from the default branch's own history.** Each first-parent commit is one change, and a merge holds the commits it brought in. A touch is a `human` commit whose recorded operation is declared a human decision. Each writer names its exact operation with a member of a closed type, from which the subject's op name is derived. The classifier reads that recorded value, never a title or a branch name, and the class of each value is one declaration. Commits without valid trailers read as `unknown` and are never rewritten. An unreadable history makes the metric unavailable, never the status or inbox around it.

## 8. Decisions

<!-- aac:authored owner=systems-architect last-reviewed=2026-12-10 -->

Architectural decisions are recorded as ADRs in [`.ai-state/decisions/`](decisions/). The canonical,
auto-generated cross-reference is [`DECISIONS_INDEX.md`](decisions/DECISIONS_INDEX.md) — regenerate it
with `python scripts/regenerate_adr_index.py`, never by hand.

Decisions are cited inline as `dec-NNN` on the § 3, § 4, and § 7 rows they materially shaped. This
section is a pointer by design: a summary table drifts against the records it summarizes, and an
auto-generated index does not.

The retrieval diagnostic's five decisions are proposed drafts. The merge renumbers each one as a `dec-NNN`
record:

- `dec-134`: the diagnostic is computed on read, by a pure core and a reader with its own parser.
- `dec-133`: a generation's golden set and page existence are read at its commit through `VaultVcs`, as one text read and one listing of the topic's tree, in UTF-8 whatever the locale.
- `dec-135`: the four cause colours are fill-only tokens, held to 3:1 on both themes.
- `dec-136`: the lost-marks view is a table with inline bars, not a canvas chart.
- `dec-137`: every tool answer is made safe for the transport at the two places a result is built.

The canary holdout's four decisions (roadmap step 1.4, built) are proposed drafts:

- `dec-139`: the canary is a package beside the golden set, sharing its manifest reader and the harness's scoring core.
- `dec-138`: the canary alarm compares answer quality on both sides, from baselines taken at one commit, records two loss figures, and its false-alarm rate is stated by two methods.
- `dec-141`: one operation commits every canary look, and one module builds everything a canary act lets out of its process.
- `dec-140`: every reader of a path a caller, a link, an anchor or a staging row names reads through one seam that refuses a dot location.

The unattended writers' eight decisions (roadmap step 2.4, built) are proposed drafts, numbered at stage 2's
merge. Each becomes a `dec-NNN` record when it is finalized:

- `dec-158`: the loop works only on topics a person switched on, read from a per-topic record in the vault.
- `dec-153`: switching a topic's autonomy is a person's act, of class `instrument`.
- `dec-160`: records rewritten whole keep the fields their writer does not know; an unreadable record is refused.
- `dec-163`: a vault's writer floor, admitted under the lock and raised by a newer build's first transaction.
- `dec-164`: the checks inside core's write path grow from two to four.
- `dec-165`: the daemon and the watcher end at a cycle boundary when their code changed on disk.
- `dec-162`: the unattended repair, a plan from a closed scenario table, applied by one person's confirm.
- `dec-152`: two attention kinds and the `tend` lane join the one attention rule.

The goals harness's eight decisions (roadmap step 2.1, built) are proposed drafts, numbered at stage 2's merge. Each becomes a `dec-NNN` record when it is finalized:

- `dec-157`: the goals record family and its one writer.
- `dec-155`: a goal closes only by its check.
- `dec-156`: a verdict moves a goal's state both ways.
- `dec-161`: a goal's sibling stays sealed until the goal first closes.
- `dec-154`: the goal check runs on the real query path.
- `dec-151`: approving goals is an instrument act.
- `dec-159`: the progress journal is kept per topic.
- `dec-150`: the goals and session-layer surface.

The deterministic floors' decisions (roadmap step 3.1, built) are proposed drafts:

- `dec-draft-4066cbd2`: the floors are pure functions over two git trees, and lint reads a commit through a read-only store.
- `dec-draft-6448be23`: one content gate judges work and source candidates, the floors first.
- `dec-draft-465ac657`: a verdict is one record for each thing judged, named by what decided it, and kept for good.
- `dec-draft-b80f3a23`: whether a failed floor refuses is a switch of its own for each topic, turned by a person.
- `dec-draft-b1098839`: what each floor decides, the version of its rules, and that only a trial a person applied clears a lost source.
- `dec-draft-bd7ec431`: the floors judge what would land, the candidate merged into the default branch's newest commit.
- `dec-draft-9f9a9635`: an evaluation that ended gives its candidate an ending in the same pass.
- `dec-draft-3f15bce1`: the floors are one `improve` verb and one replay command.

<!-- aac:end -->
