<!--
  Section ownership (per skills/testing-strategy/references/test-topology.md):
  - "## Subsystems" (this file's cross-reference table + its notes) : systems-architect
  - "## Test Groups" (per-group YAML blocks)                        : test-engineer
  - `integration_boundaries` inside each group block                : implementation-planner

  Do not edit a section you do not own. Refresh via /refresh-topology (drift) or
  /refresh-topology --init (rebuild). This file is never auto-regenerated at a
  pipeline boundary.
-->

# Test Topology — Knotica

Maps the Built structural components of [`.ai-state/DESIGN.md`](DESIGN.md) §3 onto logical test
groups so that a pipeline step can run a scoped subset instead of the full suite (2700 tests /
179 test files / ~383 s wall-clock, sampled 2026-08-06).

The groups are runnable by hand, not only by pipeline agents: `make test-groups` lists them and
`make test-group GROUP=<id>` runs one, both derived from the blocks in this file. See
[Running a group](#running-a-group).

The suite is **not** flat: 156 files sit directly in `tests/`, and 23 more are nested under
`tests/core/` (1), `tests/core/notes/` (13), and `tests/discovery/` (9). Three groups therefore
select a directory rather than a file list, and any count taken with a `tests/test_*.py` glob
alone will under-report by 23.

Schema, tier vocabulary, selector registries, and closure semantics:
`skills/testing-strategy/references/test-topology.md`.

## Subsystems

Every row is a `Status: Built` entry from `.ai-state/DESIGN.md` — a §3a structural component or a
§3b capability — mapped 1:1 onto the group that owns its tests. Group ids are kebab-case and collision-free against the trunk reserved set
(`unit` / `integration` / `contract` / `e2e`). Names are reproduced verbatim from the §3a and §3b
tables so sentinel TT01 can resolve them.

| Component (`.ai-state/DESIGN.md` §3a) or capability (§3b) | Group | Why it sits here |
|---|---|---|
| `src/knotica/store/` | `vault-substrate` | Atomic byte-level storage primitives; stdlib-only, the innermost point of the inward-arrow rule. |
| `src/knotica/search/` | `vault-substrate` | Read-only text search; depends only on store paths + the `vault_layout` leaf, so it closes the sub-DAG rather than reaching into vault semantics. |
| `src/knotica/core/vault_layout.py` (carve-out from §3a `core/`) | `vault-substrate` | Pure path→family classifier with zero `knotica` imports. Grouped by *concern* (paths and bytes, no vault semantics) rather than by its `core/` directory: `search.ripgrep._classify` delegates to it, and the notes-overlay Phase 0 swap showed the two change together. |
| `src/knotica/core/` | `vault-semantics` | The vault-semantics + single-mutation core: config, schema, page/links, lint, vcs, lock, scrub, records, template, `VaultTransaction`, `operations.*`. **Residual definition — see note 2.** |
| `src/knotica/core/notes/` | `notes-overlay` | The note document model, anchor history, and the resolution ladder. |
| `src/knotica/core/notes_config.py` (carve-out from §3a `core/`) | `notes-overlay` | The `[notes]` thresholds the ladder consumes; validated as a cross-key pair, so it is untestable apart from the ladder it parameterizes. |
| `src/knotica/core/operations/capture_note.py` (carve-out from §3a `core/operations/`) | `notes-overlay` | The one-shot note write and its fidelity-degradation ladder. Constraints §7 keeps `notes/` out of every scoring surface and forbids the loop from writing into it — so the overlay is structurally isolated from the eval/loop spine and makes a clean group. |
| `src/knotica/mcp_server/` | `mcp-surface` | FastMCP tool/dispatcher/resource/prompt surface incl. §3b's nine action dispatchers and the dashboard app-UI mount. Thin and stateless by contract, so its tests are surface tests, not semantics tests. |
| Dashboard: `dashboard/` (repo root) + `src/knotica/dashboard/` | `mcp-surface` | **Mapped onto the surface group rather than given one of its own.** The Python half is a 22-line `importlib.resources` loader; the repo-root Preact tree has no pytest coverage at all, so a `dashboard/src/**` edit is not a Python test trigger under any grouping. Every Python test that exercises the loader also drives an `mcp_server` mount: `test_mcp_app_ui.py` (already `mcp-surface`) via `app_ui`, and `test_http_dashboard.py` via `http_app.create_http_app` — where two of its three tests are pure mount assertions (CORS preflight; the lost-lifespan streamable-HTTP regression). A separate group would therefore either co-claim a file `mcp-surface` owns or take a mount test away from its mount. §3 makes the same call one level up: the loader is a packaging seam, not a component, and both mounts stay with `mcp_server/`. |
| `src/knotica/cli/` | `cli-surface` | The `knotica` entry point registry. A sibling delivery surface to `mcp-surface` over the same `core.operations`; both are thin, and neither may write the vault directly. |
| `src/knotica/evals/` | `eval-harness` | Frozen-corpus evaluator: runner, judge, cache, scorer, scalar, golden set, config fingerprint. Carries the `evals` extra (`anthropic`, `dspy`) that is deliberately off the MCP launch path. |
| `src/knotica/evals/error_capture.py` (carve-out from §3a `evals/`) | `eval-harness` | The shared leaf both `harness.py` and `scorer.py` import; it exists only to serve the harness's per-example outcome seam. |
| `src/knotica/programs/` | `query-compile` | DSPy query compile (MIPROv2 + bootstrap fallback) → compiled artifact + `CompiledRunner`. Optimization is a distinct concern from measurement: a compile-artifact change should not force a re-run of the LLM-judge suite. |
| §3b **Query compile & promote** (the `core/` half: `compile_run.py`, `compile_state.py`, `compile_promote.py`, `compiled.py`, `query_engine.py`, `trainset.py`, `models_config.py`, `prompt_diff.py`) | `query-compile` | The `core/` half of the same chain: the run pipeline, its pollable state file, promote, the artifact reader, the unified `query_engine` facade, the trainset counts the gate reads, the `[models]` overrides, and the deterministic `query.md` diff. It ships and breaks with `programs/` — an artifact-format change touches the DSPy program and its lifecycle in one edit. Note 2 already subtracted these eight modules from the `vault-semantics` residual on concern grounds; **this row is the §3 anchor that subtraction previously lacked.** |
| §3b **Autonomous loop lifecycle** (`loop.py` + `loop_observe`, `loop_gap_redirect`, `loop_state`, `loop_heartbeat`, `loop_progress`, `loop_factory`, `loop_promote`, `loop_retry_backoff`, `loop_attempt`, `loop_cadence_config`, `arena`, `arena_resolve`, `candidate_gate`, `branch_namespaces`, `branch_scoreboard`, `branch_delete`, `best_effort`) | `loop-runtime` | The autonomous watcher: observe → gate → heal, together with the arena, branch and pacing siblings the §3 cell now names outright instead of leaving to prose (note 2). The most expensive group by construction — real git clones, worktrees, arena races, flock contention. |
| `src/knotica/discovery/` | `discovery-network` | Pure outbound-network boundary: no vault read/write, no state, single inward edge to `core.errors`, enforced by the `mcp_server ⊬ discovery` import-boundary test. The most cleanly dependency-closed group in the project. |
| §3b **Gap-fill spine**, P1 (`core/gap_classifier.py` + `records.GapRecord`) | `gapfill-spine` | P1 — regression → fault-class diagnosis, producing the `GapRecord` queue. |
| §3b **Gap-fill spine**, P3 (`core/gapfill/` + `records.SuggestionRecord` + `mcp_server/tools_suggestions.py` + `cli/gapfill.py`) | `gapfill-spine` | P3 — gap × ranked-candidate join, suggestion queue, approval surface. |
| §3b **Gap-fill spine**, P4 (`core/source_gate.py` + `source_ingest.py` + `records.SuggestionRecord.gate_outcome` + `mcp_server/tools_source_ingest.py` + `core/operations/candidate_scope.py` + the page-subset filter on `evals/train_bootstrap.py`/`evals/golden.py`) | `gapfill-spine` | P4 — worktree-scoped candidate ingest and the merge-or-quarantine gate. P1/P3/P4 are three phases of one §3b capability and one hand-forward contract over shared `records.*` schemas and the `.knotica/{gaps,suggestions}` JSONL files; they change together and are meaningless apart. |
| `src/knotica/okf/` | `okf-conformance` | One format vocabulary with three verbs over it — `check` (read-only findings), `export` (bundle outside the vault), `repair` (the one module here that mutates, and only through `VaultTransaction`). Both `export` and `repair` import `check`, so an OKF field-set change touches all three in a single edit. Its adapters are thin and stay with their surface groups: `cli/okf.py` with `cli-surface`, the `vault_health` dispatcher's `okf_check`/`okf_repair` actions with `mcp-surface`. Enumerate this tree's tests **by import** — one of them carries no `okf` marker in its filename (note 1). |
| `src/knotica/guillotine/` | `guillotine-audit` | A read-only claim-trial pipeline — search → classify → score → patch → report, composed by `runner`. Deliberately **not** folded into `okf-conformance` despite the single `guillotine.report → okf.frontmatter` edge: the two answer different questions (format conformance vs. claim retraction) and change for different reasons, so sharing a group would fire an okf edit into the guillotine suite for nothing. The group also claims `core/operations/guillotine.py` — the transaction-bearing adapter §3 keeps *outside* the package precisely to hold the analysis layer inward-arrow-clean, and the module whose tests live here rather than in `vault-semantics` (note 2). |
| `src/knotica/service/` | `service-lifecycle` | Install / uninstall / status / supervise for the headless loop: two platform generators (launchd verified, systemd untested and self-reporting so) behind one interface, plus the daemon entry, with an injectable `Runner` seam that makes the `launchctl`/`systemctl` calls testable without touching the machine. Deliberately **not** folded into `loop-runtime`: §3's contract is that installing or querying the service never drags the loop runtime in (those imports are lazy, inside the supervision cycle), and `loop-runtime` is the slowest group in the project — a three-module OS-lifecycle edit has no business paying for an e2e clone-and-race suite. |
| Plugin layer (repo root) | `plugin-layer` | `.claude-plugin/`, `commands/`, `hooks/`, `skills/`, and wheel packaging. The only group whose file dependencies live outside `src/` — a `commands/*.md` edit has no business running 2583 tests. |

**Coverage:** 14 §3a Built components + 3 §3b capabilities (the gap-fill spine across three phase rows)
+ 4 module-level carve-outs → 14 groups. The map is **single-valued** — no entry has two owning groups.
It is *not* quite total: `src/knotica/core/operations/` has no row of its own, because the `core/` row's
prose already claims `operations.*` and every operation's tests exercise the transaction the `core/` row
owns; splitting it out would take those tests away from the module they test. DESIGN's other three §3b
capabilities — the single-mutation write path, the MCP tool surface, and the notes overlay — likewise
need no row: each is covered by the §3a row of the component that hosts it (`core/`, `mcp_server/`,
`core/notes/`). The map is not injective either: `vault-substrate`, `notes-overlay`,
`gapfill-spine`, `eval-harness`, `query-compile`, and `mcp-surface` each own more than one row.
`src/knotica/agent/` is `Planned` and is deliberately absent — it gets a row when it is Built.

### Note 1 — group granularity is bounded by `DESIGN.md` §3 granularity

A group's `subsystems` entries must resolve to a `Status: Built` **§3a structural component** or a
**§3b capability** (sentinel TT01), so this table *inherits* its granularity rather than choosing it.
That binding is the standing rule (`dec-069`); admitting §3b alongside §3a is `dec-075`, which realizes
the same reversal trigger `dec-070` did — §3 split into two tiers, and a rule that resolved only against
the flat table would have orphaned six entries the moment it did. What follows is where it leaves us.

**The four un-modelled trees are closed.** `src/knotica/okf/`, `src/knotica/guillotine/`,
`src/knotica/service/`, and the dashboard pair each had **no §3 row at all**, so no group could
name them and their tests fell through to pipeline-tier execution. The §3 refinement pass
(`dec-070`, realizing reversal trigger (a) of `dec-069`) gave three of them a
row apiece and modelled the dashboard as one row spanning the repo-root client and its packaging
loader. All four are mapped in the table above — the first three to new groups, the dashboard onto
`mcp-surface` for the reason its row states. `td-032` stays `in-flight` until the group blocks
under `## Test Groups` exist and are measured; that is the test-engineer's half, not this table's.

**`vault-semantics` is still the largest group, and still not fixable from inside this file.**
`src/knotica/core/` remains one §3a row — narrower than it was, since the compile chain and the loop
runtime are now §3b capabilities with their own anchors rather than clusters claimed by note 2 on
concern grounds. What is left is a residual over a coarse row (note 2), and splitting the group further
still requires splitting the row first.

**Enumerate a tree's tests by import, never by filename glob.** `test_log_fmt.py` is the standing
proof: it covers `okf/` — it imports `knotica.okf.log_fmt` at line 5 — and its filename carries no
`okf` marker, so a `test_okf_*.py` sweep silently under-reports that tree by one file. The lesson
outlives the gap that surfaced it and applies to every group's selector list.

Do **not** invent synthetic subsystem names for anything §3a or §3b does not model — dev tooling outside
`src/knotica/` (e.g. `scripts/test_group.py`) is the live example. An unresolvable `subsystems`
entry is a TT01 FAIL, and quietly folding an unmodelled tree into another group's
`file_dependencies` makes this table lie about what it covers. The unblock is always a §3
refinement pass first, a topology edit second.

### Note 2 — `vault-semantics` is a *residual*, not a directory

Read `vault-semantics` as `src/knotica/core/` **minus** the modules other groups claim. Writing
`src/knotica/core/**` as its `file_dependencies` would swallow every other group that owns modules
under it. The claimed subtractions, by group:

| Group | Modules under `core/` it claims |
|---|---|
| `vault-substrate` | `vault_layout.py` |
| `notes-overlay` | `notes/`, `notes_config.py`, `operations/capture_note.py`, `operations/promote_note.py`, `operations/reanchor_note.py` |
| `loop-runtime` | `loop.py`, `loop_observe.py`, `loop_gap_redirect.py`, `loop_state.py`, `loop_heartbeat.py`, `loop_progress.py`, `loop_factory.py`, `loop_promote.py`, `loop_retry_backoff.py`, `loop_attempt.py`, `loop_cadence_config.py`, `arena.py`, `arena_resolve.py`, `candidate_gate.py`, `branch_namespaces.py`, `branch_scoreboard.py`, `branch_delete.py`, `best_effort.py` |
| `query-compile` | `compile_run.py`, `compile_promote.py`, `compile_state.py`, `compiled.py`, `query_engine.py`, `models_config.py`, `prompt_diff.py`, `trainset.py` |
| `gapfill-spine` | `gap_classifier.py`, `gapfill/`, `gapfill_config.py`, `source_gate.py`, `source_ingest.py`, `operations/candidate_scope.py` |
| `guillotine-audit` | `operations/guillotine.py` |

The `loop-runtime` and `query-compile` subtractions were originally made on concern grounds while
§3 still filed both clusters under the coarse `core/` row. §3 now carries them outright — a
compile-chain row, and a loop row widened to name all sixteen siblings — so those two rows are
**anchored, not asserted**. Grouping by concern rather than by table row is what kept
`vault-semantics` a coherent mutation-core group in the interim, and §3 has since agreed with it.

**`operations/guillotine.py` moves to `guillotine-audit`, and this is the note-2 slip pattern
again.** The module is the transaction-bearing adapter for the guillotine pipeline: §3 keeps it
outside `guillotine/` on purpose, so that the package stays a pure read-only analysis layer. Its
tests are `test_guillotine.py`, which imports `apply_guillotine` and `persist_guillotine_artifacts`
from it directly — while `vault-semantics` currently lists the module in `file_dependencies` and
runs none of those tests. Editing it therefore fires a group that cannot see it break, exactly as
`promote_note.py` / `reanchor_note.py` did before they were re-homed. **That reconciliation has
since been made**, in the same edit that created the group: `guillotine-audit`'s
`file_dependencies` are `src/knotica/guillotine/**` plus `src/knotica/core/operations/guillotine.py`,
and `vault-semantics`' no longer name the module at all. The Open-divergence section below records
it among the absorbed divergences; this paragraph states the claim, not a pending action.

`okf/` and `service/` claim nothing under `core/`: `okf.repair` owns its own `VaultTransaction`
inside the package, and `service/` only *consumes* `core.config` / `errors` / `lint` /
`loop_heartbeat`, all of which are owned elsewhere.

**All three note operations are claimed, not just `capture_note.py`.** The `notes-overlay` row
originally listed `operations/capture_note.py` alone, which left `promote_note.py` and
`reanchor_note.py` in the residual while their tests (`tests/core/notes/test_promote_note.py`,
`test_reanchor_note.py`) sat in `notes-overlay` — so editing either module fired a group that does
not run its own tests. `capture_note` / `promote_note` / `reanchor_note` are the write, lifecycle,
and re-resolution ends of one overlay contract; the §3 row names only the first because it is the
one the ladder prose describes, not because the other two are semantics-core. Splitting them was an
enumeration slip, not a judgment.

#### Deliberately unclaimed: `baseline_probe.py` and `core/metrics.py` stay in the residual

Both fall to `vault-semantics` under the residual rule, and that is the intended home — recorded
here so it is not re-opened as an oversight. Neither is loop- or eval-owned:

- **`core/metrics.py`** is the shared read path for `<topic>/.knotica/metrics.jsonl`, consumed by
  the MCP dashboard tools, the CLI, and (later) the loop runner — always through `VaultStore`.
  Three consumer groups, so no single consumer owns it. Re-homing it to any one of them would fire
  that group's tests on edit while leaving the other two consumers' tests unrun, which is strictly
  worse than the current placement: `vault-semantics` at least runs `test_core_metrics.py`, the
  tests that actually cover the module. Multi-consumer read helpers over a vault-persisted artifact
  are exactly what the mutation-core group is for.
- **`core/baseline_probe.py`** is a cold-start placeholder, not gate machinery: it persists a fixed
  `0.0` scalar so the dashboard chart has a floor before any real measurement exists. It takes no
  part in the gate decision (that is `loop_state.py` / `candidate_gate.py`), and its surface
  consumer is MCP — `test_mcp_baseline_probe.py` lives in `mcp-surface`. "Baseline" names the value
  it writes, not the loop concern it serves.

This tightens the residual's definition rather than merely tolerating it: `vault-semantics` is not
"whatever is left over" but **the shared core substrate other groups build on** — modules whose
consumers span groups, and which therefore belong to none of them. A module leaves the residual
only when one concern owns both its changes and its tests. Since module and test already agree for
both of these, the placement needs no `file_dependencies` or selector change in the test-engineer's
section.

### Note 3 — cross-cutting fitness tests belong to no group

`test_architecture_boundaries.py`, `test_file_size_ratchet.py`, `test_spine.py`,
`test_server_tool_surface.py`, `test_tool_description_guards.py`, `test_template.py`, and
`test_vault_targeting.py` assert invariants *across* subsystem boundaries (import direction, file
ceilings, spine coherence, tool-surface shape, packaging). By construction they have no single
owning subsystem, and the trunk is explicit that cross-cutting capabilities make no sound
test-group boundary — so none of them **owns** a group, and none is given one.

They are also cheap (import-graph walks, `stat` calls, markdown scans) and they are precisely the
tests a scoped run is blind to. Whether to pin them into scoped invocations or leave them to
pipeline tier was a selector decision, and it has since been taken — per file rather than in bulk,
in [Cross-cutting fitness tests](#cross-cutting-fitness-tests--the-selector-decision-note-3-defers-here)
below. **Six of the seven are now pinned** into the groups whose `file_dependencies` can actually
break them: `test_file_size_ratchet.py` into all fourteen, `test_architecture_boundaries.py` into
five, and `test_server_tool_surface.py` / `test_tool_description_guards.py` / `test_vault_targeting.py`
/ `test_template.py` into one each. Only `test_spine.py` is still un-grouped, because its trigger is
`tests/conftest.py` + `tests/support/` — test infrastructure no group's `file_dependencies` covers.
This note records why none of them owns a subsystem; it no longer claims they are all un-grouped.

## Test Groups

Fourteen groups, one per row-owner in the table above. Every block was authored against the live
suite and every `selectors` entry was executed before it was written down — see
`.ai-work/test-topology-init/TEST_RESULTS.md` for the original eleven and
`.ai-work/sentinel-remediation/TEST_RESULTS.md` for the three added when §3 first modelled `okf/`,
`guillotine/`, and `service/`.

### Running a group

`scripts/test_group.py` *derives* the pytest invocation from the blocks below rather than restating
them:

| Command | Effect |
|---|---|
| `make test-groups` | List every group with its tier and test-file count |
| `make test-group GROUP=<id> [ARGS="-x -q"]` | Run one group; `ARGS` is forwarded to pytest |
| `make verify` | Runs `scripts/test_group.py --check` first, ahead of mypy / pytest / ruff |

Both targets go through `uv run --extra evals`, matching `verify` — `eval-harness` imports
`anthropic`/`dspy` for real, and the script itself needs an environment with `pyyaml` to parse this
file. Exit codes: `0` success, `1` a failed check or failed pytest (pytest's own code is propagated
unchanged), `2` usage — an unknown group prints the valid ids. `--help` covers flag detail.

`--check` validates this file against the filesystem: every selector arg exists on disk and holds no
wildcard, every required trunk field is present, every `file_dependencies` glob matches at least one
real path, and no group id repeats. It also cross-checks completeness — the ids it parsed from the
YAML blocks must match the ids the `## Subsystems` table declares as an independent declaration, in
both directions (a table row with no block, a block with no table row) — which lifts the guarantee
from "the blocks I found are valid" to "…and they are all of them", so a parser regression matching
4 of 14 blocks now fails instead of printing `topology check OK — 4 groups` and reading as a pass.
The same cross-check is what caught this section lagging §3's refinement pass: the architect's table
gained `okf-conformance` / `guillotine-audit` / `service-lifecycle` rows and `make verify` went red
until the matching blocks below existed.
It refuses any selector `strategy` other than `pytest-globs` rather than guessing an invocation.

Copying group membership into `pyproject.toml` was the alternative, and was rejected: this file is
what sentinel audits (TT01–TT06) and what `/refresh-topology` regenerates, so a second copy would
leave the audited file no longer authoritative.

### Why `pytest-globs` with explicit paths

`pytest-markers` is unavailable without a change no topology file is allowed to make: this project
has no `[tool.pytest.ini_options]` block at all (markers are registered from `tests/conftest.py`
via `pytest_configure`, and only `slow` is registered), so every group marker would have to be
added to ~150 existing test files plus a new pyproject section. `pytest-keywords` matches
substrings of node ids and would silently over-select. `pytest-globs` needs neither.

The `arg` lists hold **literal paths, never wildcards**. Verified: pytest does not expand globs
itself — `pytest "tests/test_evals_ca*.py"` exits 4 with `file or directory not found`. A wildcard
in this file would therefore only work when the runner happens to go through a shell. Literal
paths work under `subprocess.run(..., shell=False)` too, and they make group membership auditable:
the un-grouped set below is provably the complement of the fourteen `arg` lists, not an accident.

The cost is drift, and it is caught at two speeds. The fast path is `make verify`, which runs
`scripts/test_group.py --check` before mypy / pytest / ruff: a selector pointing at a renamed or
deleted file fails at the developer's own gate, immediately. What `--check` cannot see is a
genuinely *new* test file that no group claims — every selector still resolves, so the check passes
while the file sits outside the topology. That residual case is what the `/refresh-topology` drift
path and sentinel TT03 exist for: the slower, broader backstop.

### Fixtures, parallelism, and shared state

`tests/conftest.py` builds one **session-scoped** `vault_seed` (template + `git init` + initial
commit) that `template_vault` / `vault_config` copy per test. Every group except
`discovery-network` reaches that fixture, hence `shared_fixture_scope: per-suite` almost
everywhere. It needs **no** filelock under xdist: the seed is created through
`tmp_path_factory.mktemp`, which is worker-local, so workers build independent seeds rather than
racing for one path.

`parallel_safe: true` on all fourteen groups is measured, not assumed — each group was re-run under
`-n 4 --dist loadfile` and passed with an identical test count (`pytest-xdist` is not a project
dependency; verification used an ephemeral `uv run --with pytest-xdist` environment, which is
itself occasionally flaky at worker start-up — that flakiness is the harness, not the tests).
`--dist loadfile` is the required distribution mode: several files share module-scoped state.

`shared_state: tmp_path` holds for every group — no test touches a shared filesystem location, a
real network, or an external service; the only repo-root reads (`test_file_size_ratchet.py`,
`plugin-layer`) are read-only.

### `vault-substrate`

```yaml
id: vault-substrate
title: Vault substrate — bytes, paths, and read-only search
subsystems:
  - "src/knotica/store/"
  - "src/knotica/search/"
  - "src/knotica/core/vault_layout.py"
tier: integration
selectors:
  - strategy: pytest-globs
    arg:
      - tests/test_file_size_ratchet.py
      - tests/test_format_level.py
      - tests/test_kept_whole.py
      - tests/test_query_retrieval.py
      - tests/test_search.py
      - tests/test_search_in_process.py
      - tests/test_store.py
      - tests/test_store_links.py
      - tests/test_store_read_as_stored.py
      - tests/test_store_tree.py
      - tests/test_vault_layout.py
      - tests/test_vcs_refs.py
      - tests/test_writer_floor.py
      - tests/test_writer_floor_census.py
file_dependencies:
  - "src/knotica/store/**"
  - "src/knotica/search/**"
  - "src/knotica/core/vault_layout.py"
integration_boundaries: []   # planner-owned; populates lazily in later pipelines
parallel_safe: true
shared_fixture_scope: per-suite
shared_state: tmp_path
notes: >-
  Fastest group in the project (161 tests / 1.6 s); real filesystem I/O and a ripgrep
  subprocess keep it off the `unit` tier despite the speed.
```

### `vault-semantics`

```yaml
id: vault-semantics
title: Vault semantics — config, schema, lint, and the single mutation path
subsystems:
  - "src/knotica/core/"
tier: integration
selectors:
  - strategy: pytest-globs
    arg:
      - tests/core/catalog/
      - tests/core/charter/
      - tests/core/floors/
      - tests/core/session/
      - tests/test_access_decision.py
      - tests/test_access_refusal_fix.py
      - tests/test_architecture_boundaries.py
      - tests/test_band.py
      - tests/test_canary_band.py
      - tests/test_canary_records.py
      - tests/test_canary_measurement_record.py
      - tests/test_canary_looks.py
      - tests/test_canary_look_order.py
      - tests/test_baseline_probe.py
      - tests/test_bound_helpers.py
      - tests/test_capability_classification.py
      - tests/test_config.py
      - tests/test_config_write.py
      - tests/test_config_vaults.py
      - tests/test_core_jsonl.py
      - tests/test_core_metrics.py
      - tests/test_commit_argv_boundary.py
      - tests/test_comparison_decision.py
      - tests/test_canary_comparisons.py
      - tests/test_canary_alarm.py
      - tests/test_canary_alarm_on_read.py
      - tests/test_core_topics.py
      - tests/test_topics_listing.py
      - tests/test_datasets_inventory.py
      - tests/test_default_branch_tip.py
      - tests/test_errors.py
      - tests/test_eval_characterization.py
      - tests/test_file_size_ratchet.py
      - tests/test_ingest_activity.py
      - tests/test_last_activity.py
      - tests/test_overview_value.py
      - tests/test_overview_read.py
      - tests/test_overview_read_holes.py
      - tests/test_overview_read_flight.py
      - tests/test_links.py
      - tests/test_lint.py
      - tests/test_lint_stops_for_no_page.py
      - tests/test_lint_citation_keys.py
      - tests/test_lint_citation_wikilinks.py
      - tests/test_lock.py
      - tests/test_named_path_census.py
      - tests/test_named_path_readers.py
      - tests/test_named_paths.py
      - tests/test_noise_record_schema.py
      - tests/test_noise_stats.py
      - tests/test_canary_band_stats.py
      - tests/test_attention_signals.py
      - tests/test_topic_trend.py
      - tests/test_canary_words.py
      - tests/test_op_create_topic.py
      - tests/test_op_curate_example.py
      - tests/test_op_store_source.py
      - tests/test_op_write_page.py
      - tests/test_operation_classes.py
      - tests/test_page.py
      - tests/test_principal.py
      - tests/test_process_model.py
      - tests/test_process_model_predicates.py
      - tests/test_prompts.py
      - tests/test_question_digest.py
      - tests/test_record_noise.py
      - tests/test_record_canary.py
      - tests/test_records.py
      - tests/test_retrieval_diagnostics.py
      - tests/test_retrieval_diagnostics_parse.py
      - tests/test_retrieval_diagnostics_entries.py
      - tests/test_retrieval_diagnostics_read.py
      - tests/test_schema.py
      - tests/test_scrub.py
      - tests/test_status_attention_budget.py
      - tests/test_status_attention_signals.py
      - tests/test_status_attention_view.py
      - tests/test_status_human_touch.py
      - tests/test_status_lanes_block.py
      - tests/test_text_reflow.py
      - tests/test_touch_metric.py
      - tests/test_transaction.py
      - tests/test_transaction_merge_refusal.py
      - tests/test_vault_metadata_tree.py
      - tests/test_vault_scaffold.py
      - tests/test_vcs.py
      - tests/test_vcs_content.py
      - tests/test_vcs_merge_trailers.py
      - tests/test_vcs_activity_rows.py
      - tests/test_vcs_history.py
      - tests/test_vcs_history_canary.py
      - tests/test_vcs_trailers.py
      - tests/test_vcs_trees.py
      - tests/test_goals_approval.py
      - tests/test_goals_check_core.py
      - tests/test_goals_check_run.py
      - tests/test_goals_pre_canary_rows.py
      - tests/test_goals_project.py
      - tests/test_goals_read.py
      - tests/test_goals_record_operation.py
      - tests/test_goals_record_refusals.py
      - tests/test_goals_record_types.py
      - tests/test_goals_source_names.py
      - tests/test_goals_status_field.py
      - tests/test_goals_verdict.py
      - tests/test_golden_review_revealed.py
      - tests/test_hot_layer.py
      - tests/test_hot_print.py
      - tests/test_hot_write.py
      - tests/test_progress_append.py
      - tests/test_progress_journal.py
file_dependencies:
  - "src/knotica/core/__init__.py"
  - "src/knotica/core/baseline_probe.py"
  - "src/knotica/core/capabilities.py"
  - "src/knotica/core/config.py"
  - "src/knotica/core/config_write.py"
  - "src/knotica/core/datasets_inventory.py"
  - "src/knotica/core/doctor.py"
  - "src/knotica/core/errors.py"
  - "src/knotica/core/golden_review.py"
  - "src/knotica/core/index_catalog.py"
  - "src/knotica/core/ingest_activity.py"
  - "src/knotica/core/jsonl.py"
  - "src/knotica/core/links.py"
  - "src/knotica/core/lint.py"
  - "src/knotica/core/lock.py"
  - "src/knotica/core/metrics.py"
  - "src/knotica/core/noise_stats.py"
  - "src/knotica/core/operation_classes.py"
  - "src/knotica/core/page.py"
  - "src/knotica/core/principal.py"
  - "src/knotica/core/process_model.py"
  - "src/knotica/core/prompts.py"
  - "src/knotica/core/catalog/"
  - "src/knotica/core/floors/"
  - "src/knotica/core/records/"
  - "src/knotica/core/session/"
  - "src/knotica/core/retrieval_diagnostics.py"
  - "src/knotica/core/retrieval_diagnostics_read.py"
  - "src/knotica/core/run_ceilings.py"
  - "src/knotica/core/schema.py"
  - "src/knotica/core/scrub.py"
  - "src/knotica/core/status.py"
  - "src/knotica/core/status_lanes.py"
  - "src/knotica/core/template.py"
  - "src/knotica/core/text_reflow.py"
  - "src/knotica/core/topics.py"
  - "src/knotica/core/touch_metric.py"
  - "src/knotica/core/transaction.py"
  - "src/knotica/core/vault_charter.py"
  - "src/knotica/core/vault_metadata_tree.py"
  - "src/knotica/core/vault_scaffold.py"
  - "src/knotica/core/vcs.py"
  - "src/knotica/core/vcs_branches.py"
  - "src/knotica/core/vcs_content.py"
  - "src/knotica/core/vcs_history.py"
  - "src/knotica/core/vcs_trees.py"
  - "src/knotica/core/operations/__init__.py"
  - "src/knotica/core/operations/create_topic.py"
  - "src/knotica/core/operations/curate_example.py"
  - "src/knotica/core/operations/doctor_repair.py"
  - "src/knotica/core/operations/migrate.py"
  - "src/knotica/core/operations/reflow_sources.py"
  - "src/knotica/core/operations/store_source.py"
  - "src/knotica/core/operations/vault_charter_approve.py"
  - "src/knotica/core/operations/write_page.py"
integration_boundaries: ["mcp-surface", "cli-surface", "service-lifecycle", "loop-runtime"]   # planner-owned; core/process_model.py is projected by the lane dispatchers (mcp-surface) and by `knotica lane` (cli-surface) — process-swimlanes M1/M2; wiki_status view="attention" reads service.manager.status() (service-lifecycle) and read_runner_liveness (loop-runtime) for cross-topic runner liveness — process-swimlanes M2/2.1
parallel_safe: true
shared_fixture_scope: per-suite
shared_state: tmp_path
notes: >-
  Enumerated module-by-module on purpose: this group is the `core/` residual of Note 2, so a
  `src/knotica/core/**` glob here would swallow five other groups whole.
  `operations/guillotine.py` was dropped from this list when `guillotine-audit` landed: Note 2
  reassigns it there, and the tests that cover it (`test_guillotine.py`) never ran here.
```

### `notes-overlay`

```yaml
id: notes-overlay
title: Notes overlay — note model, anchor history, resolution ladder
subsystems:
  - "src/knotica/core/notes/"
  - "src/knotica/core/notes_config.py"
  - "src/knotica/core/operations/capture_note.py"
tier: integration
selectors:
  - strategy: pytest-globs
    arg:
      - tests/core/notes/
      - tests/core/test_status_notes.py
      - tests/test_file_size_ratchet.py
      - tests/test_notes_config.py
      - tests/test_score_isolation_characterization.py
      - tests/test_status_attention_view.py
file_dependencies:
  - "src/knotica/core/notes/**"
  - "src/knotica/core/notes_config.py"
  - "src/knotica/core/operations/capture_note.py"
  - "src/knotica/core/operations/promote_note.py"
  - "src/knotica/core/operations/reanchor_note.py"
integration_boundaries: []   # planner-owned; populates lazily in later pipelines
parallel_safe: true
shared_fixture_scope: per-suite
shared_state: tmp_path
notes: >-
  Also homes the two notes-isolation standing guards
  (`test_score_isolation_characterization.py`, `tests/core/notes/test_contamination.py`) even
  though they execute `core/lint.py` and `evals/harness.py` — the invariant they defend is the
  overlay's, so a `notes/` change is what must re-run them. `test_status_attention_view.py`
  cross-lists here too (process-swimlanes M2/2.1t) — its `view="attention"` fitness tests
  seed a real anchored note via `capture_note` to prove the anchor-resolution ban is
  non-vacuous, so a `notes/` change that alters resolution cost must re-run it.
```

### `mcp-surface`

```yaml
id: mcp-surface
title: MCP surface — FastMCP tools, dispatchers, resources, prompts
subsystems:
  - "src/knotica/mcp_server/"
  - "Dashboard: dashboard/ (repo root) + src/knotica/dashboard/"
tier: integration
selectors:
  - strategy: pytest-globs
    arg:
      - tests/test_access_edges.py
      - tests/test_access_unclassed_units.py
      - tests/test_architecture_boundaries.py
      - tests/test_decision_envelope.py
      - tests/test_dispatch_arena.py
      - tests/test_dispatch_branches.py
      - tests/test_dispatch_compile.py
      - tests/test_dispatch_datasets.py
      - tests/test_dispatch_golden.py
      - tests/test_dispatch_loop.py
      - tests/test_dispatch_loop_adopt_band.py
      - tests/test_dispatch_telemetry_census.py
      - tests/test_dispatch_telemetry_sink.py
      - tests/test_dispatch_vault.py
      - tests/test_dispatch_vault_health.py
      - tests/test_file_size_ratchet.py
      - tests/test_fill_review_gap.py
      - tests/test_fix_text_call_forms.py
      - tests/test_http_dashboard.py
      - tests/test_lane_action_deprecation.py
      - tests/test_lane_dispatchers.py
      - tests/test_lane_next.py
      - tests/test_lane_rename_invariants.py
      - tests/test_loop_dispatch_cadence_run_eval.py
      - tests/test_loop_dispatch_run_once.py
      - tests/test_mcp_app_ui.py
      - tests/test_mcp_arena.py
      - tests/test_mcp_baseline_probe.py
      - tests/test_mcp_compile.py
      - tests/test_mcp_datasets.py
      - tests/test_mcp_diagnostics_read.py
      - tests/test_mcp_envelope.py
      - tests/test_mcp_golden.py
      - tests/test_mcp_guide.py
      - tests/test_mcp_notes.py
      - tests/test_mcp_notes_drift_cause.py
      - tests/test_mcp_principal_params.py
      - tests/test_principal_pages.py
      - tests/test_principal_notes.py
      - tests/test_principal_vault_health.py
      - tests/test_principal_evals.py
      - tests/test_principal_compile.py
      - tests/test_principal_arena.py
      - tests/test_principal_loop_runner.py
      - tests/test_principal_loop_callers.py
      - tests/test_principal_gates.py
      - tests/test_mcp_prompt_diff.py
      - tests/test_mcp_prompts.py
      - tests/test_mcp_query.py
      - tests/test_mcp_read.py
      - tests/test_mcp_resources.py
      - tests/test_mcp_schema_grounding.py
      - tests/test_mcp_status.py
      - tests/test_mcp_vault.py
      - tests/test_mcp_floors.py
      - tests/test_mcp_vault_overview.py
      - tests/test_mcp_write.py
      - tests/test_running_build.py
      - tests/test_process_model.py
      - tests/test_referential_integrity_gate.py
      - tests/test_server_instructions.py
      - tests/test_server_tool_surface.py
      - tests/test_surface_consistency_gate.py
      - tests/test_telemetry_summary.py
      - tests/test_tool_description_guards.py
      - tests/test_two_phase_characterization.py
      - tests/test_vault_targeting.py
      - tests/test_wiki_status_gaps.py
      - tests/test_wiki_status_scope_view.py
      - tests/test_wiki_status_suggestions.py
      - tests/test_mcp_goals_charter.py
      - tests/test_mcp_goals_check.py
      - tests/test_mcp_goals_read.py
      - tests/test_mcp_session_layer.py
      - tests/test_mcp_work_session.py
file_dependencies:
  - "src/knotica/mcp_server/**"
  - "src/knotica/dashboard/**"
integration_boundaries: ["vault-semantics", "cli-surface", "plugin-layer"]   # planner-owned; lane dispatchers read core/process_model.py, and the surface-consistency gate spans docs/reference.md + COMMAND_NAMES + commands/ — process-swimlanes M0/P5,P8 and M1
parallel_safe: true
shared_fixture_scope: per-suite
shared_state: tmp_path
notes: >-
  The glob deliberately overlaps `gapfill-spine` on `tools_suggestions.py` and
  `tools_source_ingest.py`: a change there should fire both the surface tests and the spine
  tests. The Dashboard subsystem contributes only its *Python* half to
  `file_dependencies` — `src/knotica/dashboard/**`, the `importlib.resources` loader. The
  repo-root `dashboard/` Preact tree is named in the §3 row and so in `subsystems`, but is
  deliberately **not** a file dependency: the table's own reasoning is that it has no pytest
  coverage at all, so listing it would claim a `dashboard/src/**` edit triggers a 366-test
  Python run that could not observe the change. `test_http_dashboard.py` joins this group
  because two of its three tests are pure `create_http_app` mount assertions (CORS preflight;
  the lost-lifespan streamable-HTTP regression).
```

### `cli-surface`

```yaml
id: cli-surface
title: CLI surface — the `knotica` entry-point registry
subsystems:
  - "src/knotica/cli/"
tier: integration
selectors:
  - strategy: pytest-globs
    arg:
      - tests/test_access_edges_cli.py
      - tests/test_architecture_boundaries.py
      - tests/test_cli_desktop.py
      - tests/test_cli_diagnose.py
      - tests/test_cli_doctor.py
      - tests/test_cli_eval.py
      - tests/test_cli_eval_band.py
      - tests/test_cli_eval_repeats.py
      - tests/test_cli_canary_units.py
      - tests/test_cli_eval_canary.py
      - tests/test_cli_eval_canary_run.py
      - tests/test_cli_freeze_canary.py
      - tests/test_cli_canary_looks.py
      - tests/test_cli_canary_vault_flag.py
      - tests/test_cli_eval_canary_line.py
      - tests/test_cli_floors.py
      - tests/test_cli_floors_bytes.py
      - tests/test_floors_read_surfaces.py
      - tests/test_mode_selection.py
      - tests/test_cli_help_grouping.py
      - tests/test_cli_init.py
      - tests/test_cli_lane_rail.py
      - tests/test_cli_lanes.py
      - tests/test_cli_loop.py
      - tests/test_cli_loop_adopt_band.py
      - tests/test_cli_loop_adopt_canary.py
      - tests/test_cli_mcp.py
      - tests/test_cli_migrate.py
      - tests/test_cli_overview.py
      - tests/test_cli_principal_flags.py
      - tests/test_cli_prompt.py
      - tests/test_cli_status.py
      - tests/test_file_size_ratchet.py
      - tests/test_status_nudge.py
      - tests/test_status_nudge_canary.py
      - tests/test_cli_goals.py
      - tests/test_cli_session_layer.py
      - tests/test_cli_work_session.py
      - tests/test_cli_work_session_acts.py
      - tests/test_cli_work_session_wiring.py
      - tests/test_status_hot_section.py
file_dependencies:
  - "src/knotica/cli/**"
integration_boundaries: ["mcp-surface", "plugin-layer"]   # planner-owned; COMMAND_NAMES is gated against docs/reference.md and hooks/session_start.sh — process-swimlanes M0/P5,P8
parallel_safe: true
shared_fixture_scope: per-suite
shared_state: tmp_path
notes: >-
  The glob covers `cli/gapfill.py` (also claimed by `gapfill-spine`) and `cli/service.py` /
  `cli/okf.py` / `cli/guillotine.py`, whose tests are un-grouped — see the un-grouped
  subsection below.
```

### `eval-harness`

```yaml
id: eval-harness
title: Eval harness — frozen-corpus runner, judge, cache, scorer, scalar
subsystems:
  - "src/knotica/evals/"
  - "src/knotica/evals/error_capture.py"
tier: integration
selectors:
  - strategy: pytest-globs
    arg:
      - tests/test_architecture_boundaries.py
      - tests/test_canary_state_kept_whole.py
      - tests/test_evals_cache.py
      - tests/test_evals_citations.py
      - tests/test_evals_config.py
      - tests/test_evals_error_capture.py
      - tests/test_harness_fingerprint_pinned.py
      - tests/test_evals_golden.py
      - tests/test_set_manifest.py
      - tests/test_canary_seal.py
      - tests/test_canary_in_force.py
      - tests/test_canary_load.py
      - tests/test_canary_select.py
      - tests/test_canary_checks.py
      - tests/test_canary_prompts.py
      - tests/test_canary_output.py
      - tests/test_canary_output_generation.py
      - tests/test_canary_output_looks.py
      - tests/test_canary_vault_choice.py
      - tests/test_canary_vault_commands.py
      - tests/test_canary_output_adoption.py
      - tests/test_canary_output_alarm.py
      - tests/test_canary_alarm_now.py
      - tests/test_canary_time_format.py
      - tests/test_canary_quiet.py
      - tests/test_canary_summary.py
      - tests/test_canary_refusals.py
      - tests/test_canary_output_freeze.py
      - tests/test_canary_staging.py
      - tests/test_canary_raw_writes.py
      - tests/test_canary_isolation.py
      - tests/test_canary_text_in_dataset_units.py
      - tests/test_canary_text_in_read_units.py
      - tests/test_canary_look_records_hold_no_text.py
      - tests/test_canary_generate_plan.py
      - tests/test_canary_generate_estimate.py
      - tests/test_canary_generate_walk.py
      - tests/test_canary_generate_walk_stops.py
      - tests/test_canary_spend_record.py
      - tests/test_canary_freeze.py
      - tests/test_canary_cannot_freeze.py
      - tests/test_canary_replacement_coverage.py
      - tests/test_canary_signing_stored.py
      - tests/test_canary_look_plan.py
      - tests/test_canary_scored.py
      - tests/test_canary_look.py
      - tests/test_canary_look_why.py
      - tests/test_canary_look_plan_records.py
      - tests/test_canary_measure.py
      - tests/test_canary_shared_accounting.py
      - tests/test_canary_interrupt.py
      - tests/test_canary_look_estimate.py
      - tests/test_canary_trainset_disjoint.py
      - tests/test_canary_golden_freeze.py
      - tests/test_canary_sheet.py
      - tests/test_evals_harness.py
      - tests/test_harness_score_set.py
      - tests/test_harness_scratch.py
      - tests/test_evals_run_answers.py
      - tests/test_repeat_plan.py
      - tests/test_repeat_run.py
      - tests/test_evals_pricing.py
      - tests/test_evals_judge.py
      - tests/test_judge_truncation_resilience.py
      - tests/test_evals_llm.py
      - tests/test_evals_llm_completeness.py
      - tests/test_evals_program.py
      - tests/test_evals_runner.py
      - tests/test_evals_scalar.py
      - tests/test_evals_scorer.py
      - tests/test_file_size_ratchet.py
      - tests/test_llm_temperature_conditionalization.py
      - tests/test_models_harness_fingerprint.py
      - tests/test_train_bootstrap.py
file_dependencies:
  - "src/knotica/evals/**"
integration_boundaries: []   # planner-owned; populates lazily in later pipelines
parallel_safe: true
shared_fixture_scope: per-suite
shared_state: tmp_path
notes: >-
  Owns `evals/train_bootstrap.py` and `evals/golden.py` outright; `gapfill-spine` holds only a
  partial (page-subset filter) interest in them per the DESIGN.md P4 row.
```

### `query-compile`

```yaml
id: query-compile
title: Query compile — DSPy optimization and the compiled artifact chain
subsystems:
  - "src/knotica/programs/"
  - "src/knotica/core/compile_run.py + compile_state.py + compile_promote.py + compiled.py + query_engine.py + trainset.py + models_config.py + prompt_diff.py"
tier: integration
selectors:
  - strategy: pytest-globs
    arg:
      - tests/test_equality_compile_acceptance.py
      - tests/test_file_size_ratchet.py
      - tests/test_models_config.py
      - tests/test_phase3a_compile.py
      - tests/test_prompt_diff.py
      - tests/test_query_engine.py
      - tests/test_query_model_config.py
file_dependencies:
  - "src/knotica/programs/**"
  - "src/knotica/core/compile_run.py"
  - "src/knotica/core/compile_promote.py"
  - "src/knotica/core/compile_state.py"
  - "src/knotica/core/compiled.py"
  - "src/knotica/core/query_engine.py"
  - "src/knotica/core/models_config.py"
  - "src/knotica/core/prompt_diff.py"
  - "src/knotica/core/trainset.py"
integration_boundaries: []   # planner-owned; populates lazily in later pipelines
parallel_safe: true
shared_fixture_scope: per-suite
shared_state: tmp_path
notes: >-
  `evals/compiled_runner.py` and `evals/program.py` stay with `eval-harness` (directory
  ownership) even though the DESIGN.md prose for this row names CompiledRunner. The eight
  `core/` modules in `file_dependencies` predate their `subsystems` entry: they were claimed on
  concern grounds under Note 2 while §3 still filed them under the coarse `core/` row, and the
  second `subsystems` entry is the §3 anchor arriving after the fact — not a widening.
```

### `loop-runtime`

```yaml
id: loop-runtime
title: Loop runtime — the autonomous observe / gate / heal watcher
subsystems:
  - "src/knotica/core/loop.py + loop_observe.py + loop_gap_redirect.py + loop_state.py + loop_heartbeat.py + loop_progress.py + loop_factory.py + loop_promote.py + loop_retry_backoff.py + loop_attempt.py + loop_cadence_config.py + arena.py + arena_resolve.py + candidate_gate.py + branch_namespaces.py + branch_scoreboard.py + branch_delete.py + best_effort.py"
tier: e2e
selectors:
  - strategy: pytest-globs
    arg:
      - tests/test_arena.py
      - tests/test_arena_compile_kept_whole.py
      - tests/test_arena_eval_scorer.py
      - tests/test_arena_race_characterization.py
      - tests/test_arena_leaves_no_clone.py
      - tests/test_arena_scorer_provenance.py
      - tests/test_autonomy.py
      - tests/test_best_effort_characterization.py
      - tests/test_branch_namespaces_characterization.py
      - tests/test_branch_scoreboard.py
      - tests/test_candidate_gate_baseline_moved.py
      - tests/test_candidate_gate_characterization.py
      - tests/test_comparison_fitness.py
      - tests/test_equality_arena_clearance.py
      - tests/test_equality_candidate_gate.py
      - tests/test_file_size_ratchet.py
      - tests/test_loop_attempt.py
      - tests/test_loop_billed_reporting.py
      - tests/test_loop_blocked_failure_backoff.py
      - tests/test_loop_cadence.py
      - tests/test_loop_cadence_characterization.py
      - tests/test_loop_cadence_config.py
      - tests/test_loop_content_classification.py
      - tests/test_loop_merge_conflict_recovery.py
      - tests/test_merge_incoming_paths_characterization.py
      - tests/test_merge_guard.py
      - tests/test_union_rules.py
      - tests/test_merge_guard_control_files.py
      - tests/test_merge_guard_golden_set.py
      - tests/test_merge_guard_canary.py
      - tests/test_merge_guard_history_shapes.py
      - tests/test_merge_guard_root_machine_folder.py
      - tests/test_machine_record_writers.py
      - tests/test_loop_eval_error_visibility.py
      - tests/test_loop_factory_cadence_wiring.py
      - tests/test_loop_flock_contention.py
      - tests/test_loop_heartbeat_clock.py
      - tests/test_loop_noop_attempt_characterization.py
      - tests/test_loop_observe_baseline_moved.py
      - tests/test_loop_observe_characterization.py
      - tests/test_loop_progress.py
      - tests/test_loop_rebaseline.py
      - tests/test_equality_high_water_raise.py
      - tests/test_equality_loop_verdict.py
      - tests/test_equality_scoreboard_beats.py
      - tests/test_equality_scoreboard_compile_row.py
      - tests/test_equality_status_gate.py
      - tests/test_equality_unreachable_finding.py
      - tests/test_equality_unreachable_refusal.py
      - tests/test_loop_runner.py
      - tests/test_loop_runner_factory_characterization.py
      - tests/test_baseline_write_guard.py
      - tests/test_band_adopt_writer.py
      - tests/test_adopt_band.py
      - tests/test_adopt_band_rules.py
      - tests/test_adopt_canary_band.py
      - tests/test_adopt_canary_refusals.py
      - tests/test_canary_holdout_numbers.py
      - tests/test_canary_holdout_rates.py
      - tests/test_canary_holdout_looks.py
      - tests/test_gapfill_session_status.py
      - tests/test_loop_state.py
      - tests/test_loop_state_additive_fields.py
      - tests/test_loop_state_band_fields.py
      - tests/test_loop_state_locked_read.py
      - tests/test_repair_plan.py
      - tests/test_work_gate.py
      - tests/test_work_gate_guards.py
      - tests/test_work_second_pass.py
      - tests/test_content_gate.py
      - tests/test_content_gate_floors.py
      - tests/test_content_gate_merged_again.py
      - tests/test_content_gate_never_stuck.py
      - tests/test_content_gate_second_judgement.py
      - tests/test_floors_refusal.py
      - tests/test_floors_without_baseline.py
      - tests/test_leftover_verdicts.py
      - tests/test_begin_shows_the_last_refusal.py
      - tests/test_refusals_finished_and_pruned.py
      - tests/test_unfinished_endings.py
      - tests/test_verdict_shown.py
      - tests/test_gate_behaviour_before_the_fold.py
      - tests/test_loop_tick_guards.py
      - tests/test_status_baseline_unreachable.py
      - tests/test_status_band_report.py
      - tests/test_status_canary.py
      - tests/test_status_canary_wiring.py
      - tests/test_floors_status.py
      - tests/test_canary_main_history.py
      - tests/test_canary_report_contract.py
      - tests/test_metrics_read_band.py
      - tests/test_switch_autonomy.py
      - tests/test_switch_floors.py
      - tests/test_td011_eval_rearm.py
      - tests/test_unattended_facts.py
      - tests/test_unattended_read.py
      - tests/test_unattended_repair.py
      - tests/test_unattended_repair_read.py
file_dependencies:
  - "src/knotica/core/loop.py"
  - "src/knotica/core/loop_observe.py"
  - "src/knotica/core/loop_gap_redirect.py"
  - "src/knotica/core/loop_state.py"
  - "src/knotica/core/loop_heartbeat.py"
  - "src/knotica/core/loop_progress.py"
  - "src/knotica/core/loop_factory.py"
  - "src/knotica/core/arena_eval.py"
  - "src/knotica/core/loop_promote.py"
  - "src/knotica/core/loop_retry_backoff.py"
  - "src/knotica/core/loop_cadence_config.py"
  - "src/knotica/core/loop_attempt.py"
  - "src/knotica/core/arena.py"
  - "src/knotica/core/arena_resolve.py"
  - "src/knotica/core/candidate_gate.py"
  - "src/knotica/core/work_gate.py"
  - "src/knotica/core/content_gate.py"
  - "src/knotica/core/content_verdict.py"
  - "src/knotica/core/leftover_verdicts.py"
  - "src/knotica/core/verdict_shown.py"
  - "src/knotica/core/branch_namespaces.py"
  - "src/knotica/core/branch_scoreboard.py"
  - "src/knotica/core/branch_delete.py"
  - "src/knotica/core/best_effort.py"
integration_boundaries: ["gapfill-spine", "vault-semantics"]   # planner-owned; the candidate gate path drives gap closure — process-swimlanes M0/P3; wiki_status view="attention" reads read_runner_liveness for cross-topic liveness — process-swimlanes M2/2.1
parallel_safe: true
shared_fixture_scope: per-suite
shared_state: tmp_path
notes: >-
  `e2e` rather than `integration`: these tests drive the deployed daemon's full stack — real
  git clones, worktrees, arena races, flock contention — and are the slowest group by a factor
  of two (96.6 s sequential).
```

### `discovery-network`

```yaml
id: discovery-network
title: Discovery network — the outbound source-search boundary
subsystems:
  - "src/knotica/discovery/"
tier: unit
selectors:
  - strategy: pytest-globs
    arg:
      - tests/discovery/
      - tests/test_discovery_import_boundary.py
      - tests/test_file_size_ratchet.py
file_dependencies:
  - "src/knotica/discovery/**"
integration_boundaries: []   # planner-owned; populates lazily in later pipelines
parallel_safe: true
shared_fixture_scope: per-test
shared_state: tmp_path
notes: >-
  The only `unit`-tier group: no vault fixture, no real network (HTTP is stubbed), single
  inward edge to `core.errors`. 130 tests in 1.3 s.
```

### `gapfill-spine`

```yaml
id: gapfill-spine
title: Gap-fill spine — diagnose, discover, queue, gate
subsystems:
  - "src/knotica/core/gap_classifier.py + records.GapRecord"
  - "src/knotica/core/gapfill/ + records.SuggestionRecord + mcp_server/tools_suggestions.py + cli/gapfill.py"
  - "src/knotica/core/source_gate.py + source_ingest.py + records.SuggestionRecord.gate_outcome + mcp_server/tools_source_ingest.py + core/operations/candidate_scope.py + page-subset filter on evals/train_bootstrap.py+evals/golden.py"
tier: integration
selectors:
  - strategy: pytest-globs
    arg:
      - tests/test_cli_gapfill.py
      - tests/test_file_size_ratchet.py
      - tests/test_fill_review_gap.py
      - tests/test_gap_classifier.py
      - tests/test_gap_dismiss_cascade.py
      - tests/test_gap_lifecycle.py
      - tests/test_gapfill.py
      - tests/test_gapfill_topic_guard.py
      - tests/test_gapfill_discovery_default.py
      - tests/test_equality_source_gate.py
      - tests/test_gapfill_integration.py
      - tests/test_gapfill_session_status.py
      - tests/test_loop_gapfill_hook.py
      - tests/test_mcp_gaps_read.py
      - tests/test_mcp_source_ingest.py
      - tests/test_mcp_suggestions.py
      - tests/test_principal_gapfill.py
      - tests/test_records_gap.py
      - tests/test_retrieval_diagnostics_agreement.py
      - tests/test_records_suggestion.py
      - tests/test_source_gate.py
      - tests/test_source_endings.py
      - tests/test_source_gate_baseline_moved.py
      - tests/test_source_ingest_refresh.py
      - tests/test_source_quarantine.py
      - tests/test_source_replay_fingerprints.py
      - tests/test_source_submission_preview.py
      - tests/test_source_second_pass.py
      - tests/test_source_submission_endings.py
      - tests/test_trial_merge.py
      - tests/test_record_floor_verdict.py
      - tests/test_gate_behaviour_before_the_fold.py
      - tests/test_source_ingest.py
      - tests/test_source_ingest_rework.py
      - tests/test_source_inventory.py
      - tests/test_suggestion_withdraw.py
file_dependencies:
  - "src/knotica/core/gap_classifier.py"
  - "src/knotica/core/gapfill/"
  - "src/knotica/core/gapfill_config.py"
  - "src/knotica/core/source_inventory.py"
  - "src/knotica/core/gapfill_session.py"
  - "src/knotica/core/gate_inputs.py"
  - "src/knotica/core/source_gate.py"
  - "src/knotica/core/source_ingest.py"
  - "src/knotica/core/source_quarantine.py"
  - "src/knotica/core/trial_merge.py"
  - "src/knotica/core/operations/candidate_scope.py"
  - "src/knotica/mcp_server/tools_suggestions.py"
  - "src/knotica/mcp_server/tools_source_ingest.py"
  - "src/knotica/cli/gapfill.py"
integration_boundaries: ["loop-runtime", "mcp-surface"]   # planner-owned; apply_gate_outcome now closes the originating gap on the gate path (loop-runtime), and the human transition surfaces on the Fill lane dispatcher (mcp-surface) — process-swimlanes M0/P3 and M1
parallel_safe: true
shared_fixture_scope: per-suite
shared_state: tmp_path
notes: >-
  Homes `test_loop_gapfill_hook.py` and `test_gapfill_discovery_default.py` despite their
  `loop`-flavoured names: both pin `[gapfill] discover_on_regression` behaviour read out of
  `core/gapfill_config.py`.
```

### `okf-conformance`

```yaml
id: okf-conformance
title: OKF conformance — check, export, repair over one format vocabulary
subsystems:
  - "src/knotica/okf/"
tier: integration
selectors:
  - strategy: pytest-globs
    arg:
      - tests/test_architecture_boundaries.py
      - tests/test_file_size_ratchet.py
      - tests/test_log_fmt.py
      - tests/test_okf_cli.py
      - tests/test_okf_frontmatter.py
      - tests/test_okf_links.py
      - tests/test_okf_notes_isolation.py
      - tests/test_okf_repair_characterization.py
file_dependencies:
  - "src/knotica/okf/**"
integration_boundaries: []   # planner-owned; populates lazily in later pipelines
parallel_safe: true
shared_fixture_scope: per-suite
shared_state: tmp_path
notes: >-
  Membership was enumerated **by import**, not by filename: `test_log_fmt.py` imports
  `knotica.okf.log_fmt` and carries no `okf` marker in its name, so a `test_okf_*.py` glob
  under-reports this tree by one file (Note 1's standing proof). `test_okf_cli.py` is the
  mirror-image trap — it is named for a CLI it never drives, importing `okf.check` /
  `okf.export` / `okf.repair` directly, so it belongs here rather than to `cli-surface`.
  `test_architecture_boundaries.py` is pinned in because `okf/` is a named member of that
  file's `RAW_WRITE_PACKAGES` scan (td-020: `repair.py` mutates the live vault and must stay on
  the `core.transaction` path) — this is the fifth group to pin it, and the pin is a scan
  membership, not a courtesy. `test_okf_notes_isolation.py` stays here rather than in
  `notes-overlay` for the same by-import rule: the invariant is the overlay's, but the
  regression it pins was an `okf/` bug and an `okf/` edit is what must re-run it — the overlay
  side already has `tests/core/notes/test_contamination.py`.
```

### `guillotine-audit`

```yaml
id: guillotine-audit
title: Guillotine audit — claim trial, verdict, risk report, gap filing
subsystems:
  - "src/knotica/guillotine/"
tier: integration
selectors:
  - strategy: pytest-globs
    arg:
      - tests/test_file_size_ratchet.py
      - tests/test_guillotine.py
file_dependencies:
  - "src/knotica/guillotine/**"
  - "src/knotica/core/operations/guillotine.py"
integration_boundaries: []   # planner-owned; populates lazily in later pipelines
parallel_safe: true
shared_fixture_scope: per-suite
shared_state: tmp_path
notes: >-
  Claims `core/operations/guillotine.py`, which §3 keeps *outside* the package so the analysis
  layer stays read-only and inward-arrow-clean; Note 2 records the reassignment and
  `vault-semantics` dropped it in the same edit. The single test file is dense (39 tests) and
  drives real git commits plus a ripgrep search, hence `integration`. `test_gapfill_integration.py`
  also imports `run_guillotine` and `apply_guillotine` but stays sole-owned by `gapfill-spine`:
  it is one cross-spine flywheel test (2.9 s) in which the guillotine is a *step*, and this
  group already covers the guillotine's own contract 39 ways. That is the same shape
  `mcp-surface` accepts on `tools_suggestions.py` — a file dependency whose extra coverage lives
  in a sibling group — not the Note 2 slip pattern, which is a module with *no* tests in its
  owning group.
```

### `service-lifecycle`

```yaml
id: service-lifecycle
title: Service lifecycle — install / uninstall / status / supervise the loop daemon
subsystems:
  - "src/knotica/service/"
tier: integration
selectors:
  - strategy: pytest-globs
    arg:
      - tests/test_access_edges_scheduled.py
      - tests/test_cli_service.py
      - tests/test_code_freshness.py
      - tests/test_file_size_ratchet.py
      - tests/test_service_daemon_env.py
      - tests/test_service_manager.py
file_dependencies:
  - "src/knotica/service/**"
integration_boundaries: ["vault-semantics"]   # planner-owned; wiki_status view="attention" (core/status.py) calls service.manager.status() for cross-topic runner liveness — process-swimlanes M2/2.1
parallel_safe: true
shared_fixture_scope: per-suite
shared_state: tmp_path
notes: >-
  Cheapest non-`unit` group in the project (55 tests / 2.2 s) and the clearest case for §3's
  refusal to fold `service/` into `loop-runtime`: the same edit would otherwise pay
  `loop-runtime`'s 96.6 s of clones and arena races. `integration` rather than `unit` despite the
  speed — an autouse fixture forbids a *real* `subprocess.run` (so no `launchctl`/`systemctl`
  ever fires), but the tests still write real plists and `.env` files under `tmp_path` and
  `test_cli_service.py` reaches the session `vault_config` fixture, which is what sets
  `shared_fixture_scope: per-suite`. `test_cli_service.py` sits here rather than in
  `cli-surface` by the by-import rule: it drives `knotica.cli.main` only to reach
  `knotica.service.manager`, and a `service/` edit is what breaks it. That leaves `cli/service.py`
  covered by `cli-surface`'s glob without its own test — see the divergence subsection below.
```

### `plugin-layer`

```yaml
id: plugin-layer
title: Plugin layer — shipped manifest, hooks, commands, packaging
subsystems:
  - "Plugin layer (repo root)"
tier: contract
selectors:
  - strategy: pytest-globs
    arg:
      - tests/test_file_size_ratchet.py
      - tests/test_hooks_session_start.py
      - tests/test_lane_rename_invariants.py
      - tests/test_packaging_evals_extra.py
      - tests/test_plugin_commands.py
      - tests/test_plugin_manifest.py
      - tests/test_referential_integrity_gate.py
      - tests/test_id_citation_gate_paths.py
      - tests/test_surface_consistency_gate.py
      - tests/test_template.py
file_dependencies:
  - ".claude-plugin/**"
  - "commands/**"
  - "hooks/**"
  - "skills/**"
  - "pyproject.toml"
  - "uv.lock"
  - "vault-template/**"
integration_boundaries: ["mcp-surface", "cli-surface"]   # planner-owned; the referential-integrity gate resolves commands/ + skills/ + hooks/ references against live registrations and COMMAND_NAMES — process-swimlanes M0/P8
parallel_safe: true
shared_fixture_scope: per-suite
shared_state: tmp_path
notes: >-
  `contract` tier because its tests pin agreements between shipped declarations and the launch
  paths that consume them (the `evals` extra vs the Desktop argv; the template inventory vs
  the instantiated vault; the one release version carried by `pyproject.toml`, `uv.lock` and
  the plugin manifest at once — which is why `uv.lock` is a file dependency here and nowhere
  else).
```

### Verified runtimes (single sample each)

Baseline for comparison: full suite 2583 passed; the ~296 s wall-clock is the last full-suite
sample, taken at 2520 tests on 2026-08-05 and not re-sampled for the +14 below.

Rows marked ‡ were re-measured after the duplicate-consolidation and `td-031` passes, which gave
`vault-semantics` and `loop-runtime` two new test files each. Rows marked † are the 2026-08-05
fourteen-group sample; the rest are the 2026-08-04 originals.

Four unmarked rows moved anyway, by exactly +2 tests each — `mcp-surface`, `cli-surface`,
`eval-harness`, `okf-conformance`. None of their `arg` lists changed; the pinned
`test_architecture_boundaries.py` did, growing 10 → 12 (one clause renamed, two added) when the
sole-writer scan widened from store adapters to `core.transaction`. A pinned fitness file is shared
by construction, so its growth propagates to every group that pins it — the fifth such group,
`vault-semantics`, absorbs the same +2 inside its ‡ re-measurement. Their Tests column is corrected
here; their runtimes are not re-sampled, a two-test fitness addition sitting inside single-sample
noise.

| Group | Files | Tests | Sequential | `-n 4 --dist loadfile` |
|---|---:|---:|---:|---:|
| `vault-substrate` | 5 | 161 | 1.6 s | 2.7 s |
| `vault-semantics` ‡ | 29 | 575 | 26.6 s | 13.3 s |
| `notes-overlay` ‡ | 17 | 317 | 23.5 s | 9.7 s |
| `mcp-surface` †‡ | 38 | 383 | 44.1 s | 19.4 s |
| `cli-surface` ‡ | 12 | 111 | 19.6 s | 10.0 s |
| `eval-harness` | 18 | 332 | 20.4 s | 17.0 s |
| `query-compile` | 6 | 48 | 9.8 s | 8.7 s |
| `loop-runtime` ‡ | 23 | 198 | 96.6 s | 32.0 s |
| `discovery-network` ‡ | 11 | 147 | 1.3 s | 2.6 s |
| `gapfill-spine` ◇ | 14 | 209 | 49.1 s | 17.3 s |
| `okf-conformance` † | 8 | 55 | 6.0 s | 3.9 s |
| `guillotine-audit` † | 2 | 45 | 6.2 s | 7.2 s |
| `service-lifecycle` † | 4 | 55 | 2.2 s | 0.9 s |
| `plugin-layer` ‡ | 5 | 35 | 4.8 s | 2.1 s |

Row marked ◇ was re-measured when `gaps_read` arrived and `test_mcp_gaps_read.py` was split out of
`test_mcp_suggestions.py` (which had crossed the 800-line ceiling). Its Files, Tests, and Sequential
columns are a fresh sample; its `-n 4` figure is **not** re-sampled and remains the prior one —
`pytest-xdist` is not in this project's dev dependencies, so that column cannot be reproduced here
without adding one. Stated rather than silently carried forward.

The column sums to 2671 against 2545 unique, and the 126-test excess is exactly the pinned overlap:
`test_file_size_ratchet.py` counted in all 14 groups (13 × 6 = 78) and `test_architecture_boundaries.py`
in 5 (4 × 12 = 48). That identity is the table's own arithmetic check — it is what forced the four
unmarked corrections above, since leaving them at their pre-widening values would have made the
column contradict the partition check below.

The three groups added when §3 first modelled `okf/`, `guillotine/`, and `service/` are cheap — 155
tests for 14.4 s sequential between them, against the ~296 s
they cost at pipeline tier before they had blocks. `guillotine-audit` is the one group that is
*slower* under `-n 4` (7.2 s vs 6.2 s): 45 of its tests sit in a single file, so `--dist loadfile`
puts them all on one worker and the run pays worker start-up for nothing. It is still
`parallel_safe: true` — the count is identical and the mode is correct, it just buys nothing here.

`expected_runtime_envelope` is deliberately omitted: one sample per group is a measurement, not a
p50/p95 distribution, and the trunk makes the field optional until M3 precisely so nobody invents
one.

### Cross-cutting fitness tests — the selector decision Note 3 defers here

Note 3 leaves the disposition of the seven cross-cutting fitness tests to this section. Blanket-pinning
all seven into all fourteen groups was rejected on measurement: `test_spine.py` alone costs ~16 s,
more than ten of the fourteen groups cost in total. Each file is instead pinned to the groups whose
`file_dependencies` can actually break it:

| Fitness test | Cost | Pinned into | Why |
|---|---:|---|---|
| `test_file_size_ratchet.py` | 0.1 s | all 14 groups | Its trigger is literally "a file under `src/` grew"; no group can be exempt and the cost is noise. |
| `test_architecture_boundaries.py` | 0.8 s | `vault-semantics`, `mcp-surface`, `cli-surface`, `eval-harness`, `okf-conformance` | It AST-scans exactly those five trees: `ADAPTER_PACKAGES` (`cli`, `mcp_server`, `evals`) for the adapter-boundary clauses, plus `okf` — `RAW_WRITE_PACKAGES` is `ADAPTER_PACKAGES + ("okf",)` because `okf/repair.py` mutates the live vault (td-020). |
| `test_server_tool_surface.py` | — | `mcp-surface` | Asserts the shape of the MCP tool surface. |
| `test_tool_description_guards.py` | — | `mcp-surface` | Asserts MCP tool description content. |
| `test_vault_targeting.py` | — | `mcp-surface` | Asserts the per-call `vault` selector reaches `config.resolve` through the tools. |
| `test_template.py` | 0.6 s | `plugin-layer` | Validates the shipped `vault-template/` inventory, which is a `plugin-layer` file dependency. |
| `test_spine.py` | 16.6 s | **none** | Its trigger is `tests/conftest.py` + `tests/support/` — test infrastructure, which no group's `file_dependencies` covers. Runs at pipeline tier. |

Pinned files are counted once in the runtime table above and are the only deliberate overlap
between group `arg` lists.

One clause inside `test_architecture_boundaries.py` — `test_core_transaction_is_the_only_caller_of_mutating_vcs_methods` — walks `SRC_ROOT.rglob("*.py")`, i.e. the whole tree, so *any* group could in
principle break it. Pinning it into all fourteen on that basis was rejected: the pin list above
tracks the **named** package scans, which is the signal a reader can act on, and the codebase-wide
clause is already carried unpinned by the eight other `src/`-owning groups. It is caught at pipeline
tier like any other whole-tree invariant.

### Un-grouped tests — now test infrastructure and record gates only

**The §3 gap is closed: 0 files.** The previous revision of this section carried 11 files / 128
tests un-grouped because four module trees — `okf/`, `guillotine/`, `service/`, and the dashboard
pair — had no §3 row, and `subsystems` entries must resolve to a §3 Built component (sentinel
TT01). §3's refinement pass gave all four a row, so the three new groups above plus the Dashboard
row's assignment to `mcp-surface` absorb every one of those files. Nothing is un-grouped for lack
of a §3 row any more.

What remains is **test infrastructure and record gates — 4 files** (51 tests as of the 2026-08-06
sample), un-grouped for a
different reason that closing the §3 gap never addressed: each covers code outside `src/knotica/`, which §3 does not
model *by design*, so Note 1's prohibition on synthetic subsystem names applies permanently rather
than pending a refinement pass.

This table is machine-read: `scripts/test_group.py::cmd_check` parses it as the orphan-walk
allowlist, so a test file may stay un-grouped exactly as long as it holds a row here — and a new
file in neither a group's selectors nor this table fails `make verify`.

| Un-grouped file | Tests | Covers | Why no group |
|---|---:|---|---|
| `test_spine.py` | 21 | `tests/conftest.py` + `tests/support/` | Test infrastructure; no group's `file_dependencies` covers it (Note 3). Also the most expensive single un-grouped file at ~16.6 s. |
| `test_topology_runner.py` | 10 | `scripts/test_group.py` | Dev tooling outside `src/knotica/` — the very runner documented above. |
| `test_adr_health.py` | 21 | `scripts/check_adr_health.py` | Dev tooling outside `src/knotica/`, same constraint. |
| `test_regenerate_adr_index.py` | 7 | `scripts/regenerate_adr_index.py` | Dev tooling outside `src/knotica/`, same constraint. Each test builds a plugin registry and a stand-in generator under a scratch home, so none reads the machine's registry or writes the committed index. |
| `test_architecture_coverage.py` | 11 | `scripts/check_architecture_coverage.py` | Dev tooling outside `src/knotica/`, same constraint. Its subject is the architecture record itself (td-038), which §3 does not model as a component. |
| `test_noise_floor_analysis.py` | 22 | `scripts/noise_floor_analysis.py` | Dev tooling outside `src/knotica/`, same constraint. It also pins the one declaration of the records' folder in `core/vault_layout.py`, which three readers share. |
| `test_principal_trailers.py` | 38 | `tests/acceptance/` — principal trailers on vault commits | Outer-loop acceptance tests: black-box across the MCP server, the CLI, the dashboard and the loop, so no single subsystem group owns them. |
| `test_human_touch_metric.py` | 22 | `tests/acceptance/` — the human-touch metric on status and the inbox | Outer-loop acceptance tests, same reason: they span `core`, the CLI and the MCP status surfaces. |
| `test_instrument_refusals.py` | 54 | `tests/acceptance/` — an instrument act refused to a principal that is not a person | Outer-loop acceptance tests, same reason: they cross the MCP server and the CLI, and read a vault's history and files from outside. |
| `test_access_grants.py` | 35 | `tests/acceptance/` — what the access check lets through, and how a caller declares itself | Outer-loop acceptance tests, same reason: they span every published MCP tool, the CLI and a loop pass. |
| `test_capability_census.py` | 105 | `tests/acceptance/` — the census of capability classes in `docs/reference.md` | Outer-loop acceptance tests: their subject is the reference documentation and the published surface, which no subsystem group owns. |
| `test_portability_ratchet.py` | 55 | `tests/acceptance/` — the portability ratchet and the server's lean import | Outer-loop acceptance tests: the ratchet reads the whole package tree, so no single group's `file_dependencies` covers it. |
| `test_noise_measurement.py` | 14 | `tests/acceptance/` — a repeat measurement of a topic's scalar and the record it leaves | Outer-loop acceptance tests, same reason: they drive the eval command against a scripted model and read the vault's history and files from outside. |
| `test_noise_measurement_isolation.py` | 6 | `tests/acceptance/` — what a repeat measurement never touches | Outer-loop acceptance tests, same reason: they compare a vault's metrics history, loop state and manifests before and after a run of the command. |
| `test_noise_repeat_spend.py` | 25 | `tests/acceptance/` — the repeat mode's cost preview, confirmation and ceilings | Outer-loop acceptance tests, same reason: they cross the CLI, the reference documentation and the published MCP surface. |
| `test_band_adoption.py` | 38 | `tests/acceptance/` — putting measurements into use as a topic's band | Outer-loop acceptance tests, same reason: they cross the MCP server and the CLI and read the commit each leaves. |
| `test_band_access.py` | 32 | `tests/acceptance/` — who may measure and who may put a band into use | Outer-loop acceptance tests, same reason: they cross every entry point, the census in `docs/reference.md` and the vault's history. |
| `test_band_gate.py` | 16 | `tests/acceptance/` — a loop pass and the status gate with and without a band | Outer-loop acceptance tests, same reason: they span the loop, the status summary and the vault's loop state. |
| `test_band_reports.py` | 19 | `tests/acceptance/` — the scalar reported with its band | Outer-loop acceptance tests, same reason: they span the status summary, the metrics reader and the eval command's output. |
| `test_retrieval_diagnostics_measures.py` | 21 | `tests/acceptance/` — recall at k and the reciprocal rank of each question, and a generation's means | Outer-loop acceptance tests, same reason: they record evaluations in a scratch vault's history and read the diagnostic through the MCP server. |
| `test_retrieval_diagnostics_outcomes.py` | 86 | `tests/acceptance/` — the outcome of each question and the cause of each lost mark | Outer-loop acceptance tests, same reason: they cross the MCP server and the fault classifier's public functions over one vault. |
| `test_retrieval_diagnostics_skipped.py` | 56 | `tests/acceptance/` — a generation the diagnostic cannot read, and what a call never does | Outer-loop acceptance tests, same reason: they compare a vault's history and files before and after a call. |
| `test_retrieval_diagnostics_surfaces.py` | 58 | `tests/acceptance/` — the diagnostic's read unit over MCP and its command | Outer-loop acceptance tests, same reason: they cross the MCP server, the CLI and the reference documentation. |
| `test_retrieval_diagnostics_access.py` | 39 | `tests/acceptance/` — the diagnostic's class, its census rows and who may call it | Outer-loop acceptance tests, same reason: they cross every entry point, the census in `docs/reference.md` and the published tool list. |
| `test_retrieval_diagnostics_hostile.py` | 18 | `tests/acceptance/` — records and repositories the diagnostic must survive: text no transport can carry, a generation that cannot be read, names with line breaks, a locale that is not UTF-8 | Outer-loop acceptance tests, same reason: they start the MCP server and the command as child processes and damage a scratch vault's files and objects. |
| `test_control_center_vaults.py` | 42 | `tests/acceptance/` — the overview of every configured vault, a vault or a topic that cannot be read, and the listing that survives one | Outer-loop acceptance tests, same reason: they build scratch vaults and a scratch configuration and read the overview through the MCP server, the command and a real stdio session. |
| `test_control_center_scores.py` | 32 | `tests/acceptance/` — a topic's score, its band and its trend at their edges | Outer-loop acceptance tests, same reason: they build scratch vaults and a scratch configuration and read the overview through the MCP server, the command and a real stdio session. |
| `test_control_center_activity_and_attention.py` | 30 | `tests/acceptance/` — last activity by kind of author, and one reading of what needs attention on every surface | Outer-loop acceptance tests, same reason: they build scratch vaults and a scratch configuration and read the overview through the MCP server, the command and a real stdio session. |
| `test_control_center_surfaces.py` | 56 | `tests/acceptance/` — the overview over MCP and its command, the census, what a call never does, and the default vault | Outer-loop acceptance tests, same reason: they build scratch vaults and a scratch configuration and read the overview through the MCP server, the command and a real stdio session. |
| `test_canary_generation_selection.py` | 15 | `tests/acceptance/` — which source records the canary's generation draws, how far it runs and what it spends | Outer-loop acceptance tests, same reason: they drive the command against scripted models and read the files it leaves. |
| `test_canary_screening_and_freeze.py` | 24 | `tests/acceptance/` — the screening of candidate questions, the summary a person signs and the freeze | Outer-loop acceptance tests, same reason: they cross the command, the scripted models and the vault's history. |
| `test_canary_evaluation.py` | 18 | `tests/acceptance/` — a canary evaluation, the record of each look and the canary's repeat measurement | Outer-loop acceptance tests, same reason: they drive the eval command against scripted models and read the vault's history and files. |
| `test_canary_evaluation_defaults.py` | 10 | `tests/acceptance/` — which commit a canary evaluation or measurement takes, and what its preview estimates from | Outer-loop acceptance tests, same reason: they compare a vault's history and files before and after a run of the command. |
| `test_canary_band_and_alarm.py` | 20 | `tests/acceptance/` — the canary's band and baseline, and the alarm at a look and for a topic | Outer-loop acceptance tests, same reason: they span the eval command, the adoption, the status summary and the attention view. |
| `test_canary_alarm_main_side.py` | 10 | `tests/acceptance/` — the alarm's main side compared on answer quality, unmoved by lint or token cost | Outer-loop acceptance tests, same reason: they record evaluations in a scratch vault's history and read the decision each look records. |
| `test_canary_baseline_commit.py` | 14 | `tests/acceptance/` — the alarm armed only while both baselines lie at one commit, and a measurement refused where a record is missing | Outer-loop acceptance tests, same reason: they move a scratch vault's baselines and read the alarm from every report. |
| `test_canary_adoption_refusals.py` | 14 | `tests/acceptance/` — what putting a canary band into use refuses | Outer-loop acceptance tests, same reason: they cross the command and read the commit each act leaves or does not leave. |
| `test_canary_loss_and_reports.py` | 10 | `tests/acceptance/` — the two loss figures of a look and the texts of the reports | Outer-loop acceptance tests, same reason: they span the metrics reader, the status summary and the eval command's output. |
| `test_canary_states.py` | 22 | `tests/acceptance/` — a stale band and a canary that cannot be loaded, as each report shows them | Outer-loop acceptance tests, same reason: they damage a scratch vault's canary by hand and read every report. |
| `test_canary_surfaces.py` | 46 | `tests/acceptance/` — the canary's units in the census and the reference, its refusals at the edge, the merge guard and its disjointness from the other sets | Outer-loop acceptance tests, same reason: they cross every entry point, the census in `docs/reference.md` and the vault's history. |
| `test_canary_named_paths.py` | 10 | `tests/acceptance/` — existing readers of a named path reading no dot folder | Outer-loop acceptance tests, same reason: they start the MCP server as a child process and compare its answers over stdio. |
| `test_canary_contamination.py` | 5 | `tests/acceptance/` — what a canary act lets out of its process: its output, its logs and the processes it starts | Outer-loop acceptance tests, same reason: they run the command as a child process with the model SDK's real client against a loopback server. |
| `test_no_ambient_credentials.py` | 4 | `tests/conftest.py` — no test starts with a model credential, and importing the evaluation libraries loads no `.env` of a folder above | Test infrastructure; no group's `file_dependencies` covers `tests/conftest.py` (Note 3). |
| `test_suite_shards.py` | 3 | `scripts/test_shard.py` and `.github/workflows/ci.yml` — the parts CI runs the suite in are every test file, each once | Test infrastructure; no group's `file_dependencies` covers `scripts/` or `.github/`. |
| `test_portability_scan.py` | 124 | `tests/support/portability.py` — the scan that finds process and OS coupling in a package's own source | Test infrastructure; no group's `file_dependencies` covers `tests/support/` (Note 3). Runs on sample packages in `tmp_path`, so it is cheap (about 1 s). |
| `test_unattended_autonomy_switch.py` | 35 | `tests/acceptance/` — a topic's autonomy, read on every surface, and the person's switch | Outer-loop acceptance tests: they cross the MCP server (in process and over stdio), the CLI, the daemon and the vault's history, so no single subsystem group owns them. |
| `test_unattended_scheduled_writers.py` | 22 | `tests/acceptance/` — the daemon and the watcher held to the switch, the refusal where commits are made, the restart on new code | Outer-loop acceptance tests, same reason: they drive the supervised loop and the watcher over scratch configurations. |
| `test_unattended_signals.py` | 35 | `tests/acceptance/` — the two attention kinds for unattended writes, their census and operations | Outer-loop acceptance tests, same reason: they build histories with a bare upstream and read every attention surface. |
| `test_unattended_records_and_floor.py` | 29 | `tests/acceptance/` — unknown fields kept on rewrite, unreadable records, the writer floor | Outer-loop acceptance tests, same reason: they cross every write entry point and read the vault's history. |
| `test_unattended_incident_replay.py` | 27 | `tests/acceptance/` — the incident of 2026-12-16 replayed on a scratch vault and repaired with one confirm | Outer-loop acceptance tests, same reason: they replay the incident against a bare upstream and apply the plan. |
| `test_goals_charter.py` | 44 | `tests/acceptance/` — drafting and approving a topic's charter and goal list | Outer-loop acceptance tests: they cross the MCP server, the CLI and the vault's history, so no single subsystem group owns them. |
| `test_goals_check.py` | 41 | `tests/acceptance/` — a goal check from its preview to the recorded verdict and the sibling | Outer-loop acceptance tests, same reason: they drive the check against a scripted model and read the commit it leaves. |
| `test_goals_records_and_guard.py` | 40 | `tests/acceptance/` — reading goals, the sealed sibling, records from a later build or by hand, the merge guard | Outer-loop acceptance tests, same reason: they cross every surface that answers a goal and every merge entry point. |
| `test_goals_surfaces.py` | 31 | `tests/acceptance/` — the goals on every surface, their classes and census, and what the answer path never reads | Outer-loop acceptance tests, same reason: they span the status views, the overview, the census in `docs/reference.md` and the answer path. |
| `test_hot_layer_and_progress.py` | 35 | `tests/acceptance/` — the hot layer and the progress journal | Outer-loop acceptance tests, same reason: they cross the MCP server, the CLI and the vault's history. |
| `test_session_start_hot_layers.py` | 12 | `tests/acceptance/` — the hot layers printed at session start | Outer-loop acceptance tests, same reason: they run the nudge the session-start hook calls, over scratch configurations. |
| `test_pre_canary_membership.py` | 4 | `tests/acceptance/` — the pre-canary goal set, read from the sources' history | Outer-loop acceptance tests, same reason: they read a vault's history from outside and name no canary path. |
| `test_session_bearings.py` | 42 | `tests/acceptance/` — the bearings a session's start answers | Outer-loop acceptance tests, same reason: they cross the MCP server and the CLI and read the vault's refs and files from outside. |
| `test_session_health_and_recommendation.py` | 86 | `tests/acceptance/` — the quick health check and the one recommended work item | Outer-loop acceptance tests, same reason: they build each vault state from outside and read the answer on the published surface. |
| `test_session_claim.py` | 41 | `tests/acceptance/` — claiming a work item and writing on the claim | Outer-loop acceptance tests, same reason: they cross the MCP server, the CLI and two processes, and read the vault's branches from outside. |
| `test_session_claim_work.py` | 16 | `tests/acceptance/` — reading, storing and reworking on a claim | Outer-loop acceptance tests, same reason: they cross the published write and read tools and the gate. |
| `test_session_end.py` | 64 | `tests/acceptance/` — ending a session: the unclean exit, the entry, the claim's outcome | Outer-loop acceptance tests, same reason: they read the journal's bytes, the commit and the branches each end leaves. |
| `test_session_gate_and_surfaces.py` | 19 | `tests/acceptance/` — the gate's judgement of published work, the overview's numbers, the census and the plugin commands | Outer-loop acceptance tests, same reason: they span a loop pass, the overview, `docs/reference.md` and `commands/`. |
| `test_vault_catalog_charter.py` | 83 | `tests/acceptance/` — a vault's charter: drafting, approving, reading, the merge guard and the plugin's conversation | Outer-loop acceptance tests, same reason: they cross the MCP server, the CLI and the gate, and read the vault's refs and files from outside. |
| `test_vault_catalog_build.py` | 39 | `tests/acceptance/` — the catalog: what its build reads and writes, and its being written by its build alone | Outer-loop acceptance tests, same reason: they build scratch configurations of several vaults and read the catalog through `search` and `read_page`. |
| `test_vault_catalog_check.py` | 47 | `tests/acceptance/` — the answerability check and filing what nothing covers | Outer-loop acceptance tests, same reason: they read the check's answer on both surfaces and file through `gap_report`. |
| `test_vault_catalog_control_center.py` | 40 | `tests/acceptance/` — each vault's state and the catalog's row in the overview, the dashboard's words and the server's instructions | Outer-loop acceptance tests, same reason: they read the overview on both surfaces and the dashboard's source. |
| `test_vault_catalog_surfaces.py` | 24 | `tests/acceptance/` — the census, the published surface, the bounds on 20 vaults of 20 topics and the falsifier's script | Outer-loop acceptance tests, same reason: they span `docs/reference.md`, a lean child process and a session-built large configuration. |
| `test_vault_catalog_creating.py` | 65 | `tests/acceptance/` — creating the catalog, the build's offer on a machine with none (on the tool and at a terminal), and the catalog never being the default vault | Outer-loop acceptance tests, same reason: they drive the command line in a child and at a terminal, and read the configuration and the catalog's refs from outside. |
| `test_vault_catalog_charter_branch.py` | 8 | `tests/acceptance/` — a vault's charter approved on the default branch only: the dry run and the refused apply off it, and the apply once it is checked out | Outer-loop acceptance tests, same reason: they cross the MCP server and the CLI, and read the vault's refs and checkout from outside. |
| `test_vault_catalog_never_worked_in.py` | 14 | `tests/acceptance/` — the catalog read, never worked in: each unit named with it refused, and the walks over the machine's vaults leaving it out | Outer-loop acceptance tests, same reason: they cross the MCP server, the command line in process and the service's status, and read every vault's files from outside. |
| `test_vault_catalog_entries_by_link.py` | 6 | `tests/acceptance/` — an index entry listed for the topic its link names: in that topic's section, in another topic's or above the first, and the check routing by it | Outer-loop acceptance tests, same reason: they rewrite a scratch vault's index by hand, build the catalog and read its pages through `read_page` and the check. |
| `test_floors_verdict.py` | 14 | `tests/acceptance/` — a floors verdict: four floors judged whatever each answers, four outcomes, what makes the whole failed or look, and the same change giving the same verdict | Outer-loop acceptance tests, same reason: they read the replay's verdicts over a throwaway vault's history, from a child process. |
| `test_floors_traceability.py` | 18 | `tests/acceptance/` — the traceability floor: what a claim is, when it is new or changed, and the citation it must carry | Outer-loop acceptance tests, same reason: they build a vault's history commit by commit and read each verdict through the replay. |
| `test_floors_quotations.py` | 40 | `tests/acceptance/` — the quotations floor: what counts as a quotation, the rules it is matched by, and when it passes, fails or asks for a look | Outer-loop acceptance tests, same reason: they build a vault's history commit by commit and read each verdict through the replay. |
| `test_floors_structure_and_sources.py` | 28 | `tests/acceptance/` — the structure floor (no lint finding the base did not have) and source preservation (a lost or damaged source, and the trial a person applied that clears a loss) | Outer-loop acceptance tests, same reason: they drive `lint_check` and `tend guillotine` on a throwaway vault and read the replay's verdicts. |
| `test_floors_size.py` | 9 | `tests/acceptance/` — the size measure: each changed page's bytes before and after, the topic's pages over sources, and the mark on a page that shrinks sharply | Outer-loop acceptance tests, same reason: they read sizes from the replay's verdicts over a throwaway vault. |
| `test_floors_replay.py` | 28 | `tests/acceptance/` — the replay: which commits it judges, what it prints, its audit list drawn from a seed, and that it writes nothing | Outer-loop acceptance tests, same reason: they run the command line in a child process and compare the vault's refs and files before and after. |
| `test_floors_planted_faults.py` | 18 | `tests/acceptance/` — the planted faults: each change that must fail a floor and each that must fail none | Outer-loop acceptance tests, same reason: they plant one change at a time on a sound throwaway vault and read its verdict through the replay. |
| `test_floors_gate.py` | 62 | `tests/acceptance/` — the gate and the floors: a verdict recorded before any evaluation, a failed floor that only reports with the switch off and refuses with it on, and where a refused candidate is kept | Outer-loop acceptance tests, same reason: they span a session's published work, a source's submission, a loop pass with a model stand-in, and the vault's refs. |
| `test_floors_switch.py` | 47 | `tests/acceptance/` — the floors' switch: a person's act with a preview and an apply, every other principal refused, and a topic reading off unless its record says on | Outer-loop acceptance tests, same reason: they cross the MCP server and the CLI under each principal kind and read the vault's commits from outside. |
| `test_floors_records.py` | 14 | `tests/acceptance/` — the verdict record: what it holds, that it is never pruned, and that no merge may add, change or remove one or a switch | Outer-loop acceptance tests, same reason: they read the record's file and the merge guard's refusal on a throwaway vault. |
| `test_floors_shown.py` | 37 | `tests/acceptance/` — what is shown of the floors: `begin` to a candidate's author, the source units, the verdicts' read, `wiki_status`, the overview and the census | Outer-loop acceptance tests, same reason: they read the same facts on the tool surface and on the command line. |
| `test_floors_second_judgement.py` | 9 | `tests/acceptance/` — the floors judged again just before the merge: what changed during the evaluation adds a record and can refuse, what the loop itself wrote does not | Outer-loop acceptance tests, same reason: they change the wiki or the switch from inside a stand-in evaluation and read the records and refs left. |
| `test_candidate_endings.py` | 25 | `tests/acceptance/` — how a candidate ends once its evaluation did: merged, or refused with a reason and kept whole, sources open at the same time, a second refusal, a withdrawn approval, and re-opening after a conflict | Outer-loop acceptance tests, same reason: they span the source units, the loop pass with a stand-in evaluation, the catalog and the vault's refs. |
| `test_repair_bar.py` | 10 | `tests/acceptance/` — when a prompt clears the bar of a repair, and the fresh reading that confirms it | Outer-loop acceptance tests, same reason: they build a scratch vault, run a repair over stand-in models and read what was asked and what came back. |
| `test_repair_checks.py` | 19 | `tests/acceptance/` — the checks in code that stop a new prompt before it is scored | Outer-loop acceptance tests, same reason: they build a scratch vault, run a repair over stand-in models and read what was asked and what came back. |
| `test_repair_falsifier.py` | 6 | `tests/acceptance/` — the rule that decides whether prompts written by a model beat the fixed tweak, and its cap | Outer-loop acceptance tests, same reason: they run the falsifier's script over planted regressions on a scratch vault. |
| `test_repair_money.py` | 7 | `tests/acceptance/` — the cap of a repair, kept before each request | Outer-loop acceptance tests, same reason: they build a scratch vault, run a repair over stand-in models and read what was asked and what came back. |
| `test_repair_readings.py` | 9 | `tests/acceptance/` — what a repair's readings read: one commit, no cache, the baseline's instrument, and which questions got worse | Outer-loop acceptance tests, same reason: they build a scratch vault, run a repair over stand-in models and read what was asked and what came back. |
| `test_repair_writing.py` | 12 | `tests/acceptance/` — what the writer of new prompts is sent, and its attempts in order | Outer-loop acceptance tests, same reason: they build a scratch vault, run a repair over stand-in models and read what was asked and what came back. |
| `test_instrument_unmoved.py` | 31 | `tests/acceptance/` — the fingerprint and the score of an ordinary evaluation, unchanged by the repair's step, and what the judge's reply reads as when its grade is not a finite number | Outer-loop acceptance test, same reason: it drives the eval command against stand-in models on a scratch vault. |

All four files fall through to **pipeline tier (full suite)** — never skipped, only absent from the
scoped inner loop. The three `scripts/`-covering files are the live illustration of Note 1's closing
paragraph: inventing an `scripts/` subsystem would be a TT01 FAIL, and folding either into a
group's `file_dependencies` would make that group claim coverage of a tree §3 does not describe.
Un-grouped is the correct state for both, not a debt.

**The by-import rule survives the gap it surfaced.** `test_log_fmt.py` is an `okf/` test by import
(`knotica.okf.log_fmt`) and by nothing else — its filename carries no `okf` marker, and a
`test_okf_*.py` glob would have left it here. Its mirror image, `test_okf_cli.py`, is named for a
CLI it never drives. Both are now in `okf-conformance`; both were placed by reading imports, and
either filename would have misled a glob in the opposite direction.

### Partition check

> [!IMPORTANT]
> **The two counts below are a dated sample, not a live assertion.** They were re-proved against
> the tree of **2026-08-06** — after the duplicate-consolidation and `td-031` passes, and again when
> `test_mcp_gaps_read.py` was split out of `test_mcp_suggestions.py` — and the suite has grown since.
> Read them as "the partition held exactly when it was measured", never as today's totals; only
> `make verify`'s topology check is live. Since 2026-08-30 that check **is** the partition gate:
> `scripts/test_group.py::cmd_check` walks `tests/` and fails on any file that no group's
> selectors claim and the un-grouped table below does not document (the F-CO-06 fix from the
> pre-release coherence review). The file counts here stay a dated sample; the partition itself
> no longer depends on prose.

**Re-measured 2026-08-30** (files only, no test-count re-run): 213 test files, of which the four
below are un-grouped for the reasons this section gives. `test_gapfill_topic_guard.py` and
`test_fix_text_call_forms.py` were added to `gapfill-spine` and `mcp-surface` respectively in that
pass; before it they were orphans the closure claim did not cover.

**Files — 179 total, as of 2026-08-06.** 169 in group `arg` lists as own membership + 6 pinned fitness files + 4
un-grouped = 179. Exactly two files appear in more than one group's `arg` list
(`test_file_size_ratchet.py` in all 14, `test_architecture_boundaries.py` in 5); both are pinned
fitness tests, counted once in the runtime table. No file is assigned to two groups' own
membership.

**Tests — 2583 total, as of 2026-08-06.** Running the fourteen groups yielded 2532 unique tests;
2532 + 51 un-grouped = **2583**, exactly the full-suite collection at that sample. The topology
covered the suite with no silent drop and no stray. The collection has grown since; this equality
is a record of the partition holding on that date, not a current total.

**Five movements, in that order.** The §3 gap closed first; this revision then grew the suite
without reopening it. Both are recorded because the second is only legible against the first:

1. **§3 refinement — the gap closed.** The 128 tests that were the §3 gap did not disappear, they
   moved into groups: `okf-conformance` claimed 37 of them, `guillotine-audit` 39,
   `service-lifecycle` 49, and `mcp-surface` the dashboard's 3. Grouped-unique rose 2294 → 2422
   (+128) while the full suite rose 2453 → 2461 (+8, the then-new `test_adr_health.py`), and the
   un-grouped set fell 159 → 39. That transition is history; the gap it closed has stayed closed.
2. **Duplicate consolidation + `td-031` — files added, no gap reopened.** Four new test files
   landed *inside existing groups*, so the partition widened rather than fraying:
   `tests/test_core_topics.py` (11) and `tests/test_core_jsonl.py` (6) into `vault-semantics`,
   `tests/test_loop_attempt.py` (33) and `tests/test_loop_noop_attempt_characterization.py` (6)
   into `loop-runtime` — 56 tests across 4 files. Adding the pinned
   `test_architecture_boundaries.py`'s +2 (counted once, though it fires in five groups),
   grouped-unique rose 2422 → 2480 (+58); the full suite rose 2461 → 2520 (+59), the extra one
   being a ninth `test_adr_health.py` test — a regression guard for a finalized record pointing at
   a draft id — which lands un-grouped and takes that set 39 → 40. Files rose 171 → 175, every one
   of them into a group. No group was created, none dissolved, and no file fell outside the
   fourteen `arg` lists.
3. **The architecture-doc gate — one file added to each side.** `td-040`'s consolidation added 3
   tests to `tests/test_core_topics.py`, inside `vault-semantics`, taking grouped-unique
   2480 → 2483. The new `scripts/check_architecture_coverage.py` brought `tests/test_architecture_coverage.py`
   (11), which lands **un-grouped** for the same reason its two `scripts/`-covering siblings do —
   its subject is dev tooling outside `src/knotica/`, so no `subsystems` entry can name it without
   a synthetic name Note 1 forbids. Un-grouped rose 40 → 51, files 175 → 176, the full suite
   2520 → 2534. This is the first movement to add to the un-grouped side since the §3 gap closed,
   and it is worth being precise about why that is not a regression: the un-grouped set is now
   *entirely* code that §3 does not model by design, so it grows whenever a repo-record gate is
   added and shrinks never. A third `scripts/`-covering file is evidence the gates are multiplying,
   which is the intent.
4. **The discovery identity leaf — the partition absorbed it with no selector change.**
   Extracting `discovery/normalize.py` brought `tests/discovery/test_normalize.py` (16), plus one
   leaf-property assertion in the group's existing `test_discovery_import_boundary.py`, and
   because `discovery-network` selects the **directory** `tests/discovery/` rather than a file
   list, the new file joined its group automatically. Own-membership 166 -> 167, files 176 -> 177,
   grouped-unique 2483 -> 2500, suite 2534 -> 2551; the un-grouped set did not move. This is the
   case the literal-paths rule is usually accused of making expensive, and it cost nothing —
   the three directory-selecting groups pay no maintenance for a new file in their own tree.
   `discovery-network`'s row is marked ‡ for the test-count correction; its runtime is not
   re-sampled, since a 17-test addition to a group measured at 1.3 s sits inside single-sample noise.
5. **The td-037 coverage pass — the first movement to add a *file* to a literal-path group.**
   Closing eight unasserted REQ clauses added 23 tests across five groups: `mcp-surface` +8
   (mutating-tool empty-topic guard), `plugin-layer` +6, `cli-surface` +5, `vault-semantics` +3,
   `notes-overlay` +1 (the td-025 regression). Only one needed a **selector edit**:
   `tests/test_plugin_manifest.py` is new, and `plugin-layer` selects a literal path list rather
   than a directory, so the file had to be named. That is the cost the literal-paths rule was
   accepted for — one line, once, and in exchange group membership stays auditable rather than
   depending on what a glob happens to match. Files 177 -> 178, grouped-unique 2500 -> 2523,
   suite 2551 -> 2574; the un-grouped set did not move.

One count still answers what two used to: **4 files / 51 tests** is both the §3-gap size (zero of
it) and the size of what a scoped run leaves to pipeline tier. The revision before last needed
11/128 and 13/159 as separate figures precisely because the gap and the infrastructure remainder
were different sets; with the gap closed they collapsed into one, and movement 2 did not separate
them again — it added to the grouped side and to the infrastructure side without creating a third.

### Open divergence — one, and §3 did not close it the way this section predicted

`src/knotica/cli/**` (`cli-surface`) covers three thin adapters whose tests are not `cli-surface`
tests. The previous revision predicted this would close itself once §3 gained rows for `okf/`,
`guillotine/`, and `service/`. §3 gained them; it did not close, and the reason is worth recording
because it was a wrong prediction rather than a delayed one — the divergence was never about §3
rows at all:

| Adapter | Its tests | Where they live now | Why `cli-surface` still misses them |
|---|---|---|---|
| `cli/service.py` | `test_cli_service.py` (9) | `service-lifecycle` | It drives `knotica.cli.main` only to reach `knotica.service.manager`; a `service/` edit is what breaks it, so the by-import rule homes it there. `cli-surface` covers the adapter without running its test. |
| `cli/okf.py` | none | — | `test_okf_cli.py` is named for this adapter but imports `okf.check`/`export`/`repair` directly and never invokes the CLI. The adapter has **no** test anywhere. |
| `cli/guillotine.py` | none | — | Nothing in the suite drives `knotica.cli` with `guillotine` argv. The adapter has **no** test anywhere. |

So the residue is one genuine group-placement divergence (`cli/service.py`) and two genuine
coverage holes (`cli/okf.py`, `cli/guillotine.py`) that no grouping can fix — an ungrouped test
cannot be re-homed if it does not exist. The placement divergence is a selector call and *is*
fixable here: pinning `test_cli_service.py` into `cli-surface` as a third overlap would cost ~1 s.
It was not taken in this pass, which was scoped to the three missing blocks; the choice is between
accepting the divergence and admitting a non-fitness file to a second group's `arg` list, and it
deserves its own decision rather than a side effect of this one.

*Resolved, recorded so they are not re-opened:* three earlier divergences are absorbed.
`promote_note.py` / `reanchor_note.py` appear under `notes-overlay` in Note 2's subtraction table;
`baseline_probe.py` / `core/metrics.py` are recorded there as deliberate residual placement
(multi-consumer core substrate) — neither needed a selector change. `operations/guillotine.py` did
need one and got it: it left `vault-semantics`' `file_dependencies` for `guillotine-audit`'s in the
same edit that created that group, so the module and the 39 tests that cover it are finally in the
same place.
