# Knotica

AI-maintained, compounding knowledge wiki (Karpathy's llm-wiki pattern) living in an Obsidian vault, with per-topic self-improving agents: DSPy optimizes operation prompts (inner loop), SIA evolves schemas/structure (outer loop). No model weights are ever modified — the system's "weights" are its schemas and prompts.

> Process — tiers, delegation, the behavioral contract, ADR and git conventions, `.ai-work/` vs `.ai-state/` — comes from Praxion's always-loaded rules and is deliberately **not** restated here. This file carries only what is true of *this* repo.

## Canonical design

**[`.ai-state/DESIGN.md`](.ai-state/DESIGN.md) is the design canon** (invariants, rationale, design target). **[`docs/architecture.md`](docs/architecture.md) is the code-verified developer guide** (what exists now). Read the guide for current state, DESIGN for intent; update both when a structural change lands — `make verify` gates their package inventory and every `src/knotica/...` path they cite. The original pre-plan is archived at `.ai-state/design-history/PRE_PLAN.md`: historical only, never cite it as current.

**[`ROADMAP.md`](ROADMAP.md) is the plan of record** for the self-improving memory core: the step order, the quality bar every step meets, the deployment-readiness rules, and the progress tracker. Read a step's block before starting it; update its tracker row in the commits that land it.

Invariants — do not violate without updating `DESIGN.md` first:

- **Client-as-brain**: the MCP server exposes deterministic tools; the client's LLM does the cognitive work (ingest/query/lint) guided by vault schemas. `query` is the one *flat* tool that calls a server-side LLM; the dispatchers `compile action=run`, `datasets action=bootstrap|bootstrap_train`, `goals action=check`, and `loop action=run_eval|run_once` also call one **in the server process**, each behind a gate or two-phase confirm. The arena is not one of them — its only wired scorer is a keyword heuristic.
- **Stateless server**: no session state — the vault (git) and `~/.config/knotica/config.toml` are the only durable state, resolved per tool call. Topic is always an explicit argument, and every vault-touching tool takes an explicit `vault` (the one exception, `read_protocol`, resolves the default vault per call). The loop *daemon*'s gitignored markers under `.knotica/locks/` are outside this scope, not an exception to it — scoped once in [`DESIGN.md` § 7](.ai-state/DESIGN.md).
- **The vault is data, this repo is code**: the wiki is a separate git repo at a user-configured path. Several named vaults may be configured; the active one is switchable at runtime. Never hardcode a vault path — all access goes through `VaultStore`.
- **One git commit per mutating vault operation**, flock-guarded. A no-op transaction makes zero commits rather than an empty one.
- **Loops always work on a git clone, never the live vault**; results return as branches for human review.
- **Single source of truth for prompts**: operation prompts live in the vault (`.knotica/prompts/`, root defaults + earned topic overrides) and are simultaneously the MCP-prompt UX surface and the DSPy/SIA-evolvable substrate.

## Lane vocabulary

The six process lanes — `home`, `learn`, `answer`, `improve`, `fill`, `tend` — are declared once in `src/knotica/core/process_model.py`; every surface (MCP dispatchers, CLI groups, dashboard rails, slash-command descriptions) is a projection of that declaration.

- **Marker convention** — the identifier sense of a lane name is always written in a backtick span (`fill`, `tend`); the ordinary English word never is. All six are common words, so without this rule no reader or gate can tell a lane reference from a sentence.
- **Home / Tend / Improve discriminator** — *Home is cross-topic and actionable; Tend is mechanical and per-vault; Improve is measured and per-topic.* All three answer the same question shape; point here rather than restating the boundary.

## Project conventions

- Python 3.12+, **uv-managed** (`uv sync --extra evals`, `uv run`); src layout under `src/knotica/`.
- Dual-role repo: Python package + a Claude plugin (`.claude-plugin/`, `commands/`, `hooks/`, `skills/`). The plugin's MCP server is declared in `.claude-plugin/plugin.json`; never add a root `.mcp.json`, which Claude Code would also read as this project's own server. The repo is **not** a marketplace — it ships *through* the external `francisco-perez-sorrosal/bit-agora` marketplace.
- Every unit of work (tool, action, command, mode, the scheduled pass) has one capability class, declared in `core/capabilities.py`; `core/access.py::decide` is called once at each entry point's edge and refuses what the principal's kind is not granted — a unit added without a class is refused and fails `make verify` ([`DESIGN.md` § 7](.ai-state/DESIGN.md)).
- MCP server on FastMCP; CLI entry point `knotica`. The subcommand set is declared once, in `src/knotica/cli/__init__.py::COMMAND_NAMES` — read it there rather than trusting a copy.
- Build/tooling output to `/dev/null` or `tmp/` — never commit artifacts.

Phases 0–4 ship locally (vault template, core/MCP/plugin, eval harness, DSPy compile, dashboard, the autonomous loop, gap-fill, the notes overlay, the Memory Guillotine). Phase 5 (remote/Railway) is gated on local smoothness.

## Where to look

Each directory below carries its own `CLAUDE.md` with the conventions that apply inside it — they load when you work there, so this index stays short.

| Working on | Directory guide | User-facing doc |
|---|---|---|
| Vault semantics, the single mutation path, the loop | [`src/knotica/core/`](src/knotica/core/CLAUDE.md) | [self-improvement](docs/self-improvement.md) |
| MCP tools, dispatchers, resources, prompts | [`src/knotica/mcp_server/`](src/knotica/mcp_server/CLAUDE.md) | [reference](docs/reference.md) |
| CLI subcommands and flags | [`src/knotica/cli/`](src/knotica/cli/CLAUDE.md) | [reference](docs/reference.md) |
| The web UI | [`dashboard/`](dashboard/CLAUDE.md) | [dashboard](docs/dashboard.md) |
| Plugin slash commands | [`commands/`](commands/CLAUDE.md) | [install](docs/install.md) |
| Tests | [`tests/`](tests/CLAUDE.md) | — |

Feature docs not tied to one directory: [gap-fill](docs/gap-fill.md) · [notes](docs/notes.md) · [guillotine](docs/guillotine.md) · [configuration](docs/configuration.md) · [tutorial](docs/tutorial.md) · [new knowledge base](docs/new-knowledge-base.md) · [OKF](docs/okf.md) · [goals](docs/goals.md) · [working sessions](docs/session-protocol.md) · [vault catalog](docs/vault-catalog.md) · [who acted: trailers and the human-touch metric](docs/reference.md#who-acted-trailers-the-declaration-and-the-human-touch-metric) · [Claude Desktop](docs/CLAUDE_DESKTOP.md).

## Verification

`make verify` is the canonical chain, in order: topology check → ADR health → architecture coverage → mypy → the full suite → `ruff check` → `ruff format --check`. Run it before every commit and fix at each step — the three leading checks are cheap, and a failure there makes everything below it untrustworthy.

For the inner loop, `make test-groups` lists the groups and `make test-group GROUP=<id>` runs one in seconds. Membership derives from [`.ai-state/TEST_TOPOLOGY.md`](.ai-state/TEST_TOPOLOGY.md), never restated elsewhere.

## Traps that have bitten

- **Adding or removing a module fails `make verify`** until `DESIGN.md` § 3a's package inventory matches. That is the gate working, not a spurious failure.
- **Never point a finalized ADR at a `dec-draft-<hash>` id** — the ADR health check rejects it. Drafts are *not* gated on numbering, so a hand-numbered draft passes and collides at finalize.
- **`uv sync --group evals` is a hard error.** Use `--extra evals`. A test fails the build on any surviving instruction; a deliberate migration note must carry an `allow-stale-invocation` HTML comment.
- **Quote shell extras** — `'.[evals]'`, not `.[evals]`. Unquoted brackets are a zsh glob.
- **Never bump a version by hand.** `cz bump`, dispatched through `.github/workflows/release.yml`, is the only mechanism that changes one — see [CONTRIBUTING.md](CONTRIBUTING.md#releases). A bump must move `uv.lock` with `pyproject.toml`, because CI runs `uv sync --locked`; Commitizen's `uv` version provider is what does that, and swapping it for the obvious-looking `pep621` turns `main` red on the release commit itself.
- **The dashboard's built artifact is committed.** CI rebuilds and `git diff --exit-code`s it, so a source change without a rebuild fails.
- **Docs are ground-truthed against code, not against other docs.** State defaults explicitly; a flag documented without its default is half-documented.

## Agent Pipeline

This project follows Praxion's tier-driven agent pipeline (Direct → Lightweight → Standard → Full, plus exploratory Spike) under the **Understand, Plan, Verify** methodology. Ephemeral pipeline artifacts live in `.ai-work/<task-slug>/` (deleted after use); permanent decisions and design docs live in `.ai-state/` (committed to git).

When Praxion's assistant tooling is active, its agent coordination protocol rule and `software-planning` skill carry the full agent roster, delegation checklists, and pipeline-branch handling. Always include expected deliverables when delegating to an agent.

Human-readable process overview: [Praxion documentation](https://github.com/francisco-perez-sorrosal/praxion#readme).

## Behavioral Contract

Four non-negotiable behaviors for any agent (including Claude itself) writing, planning, or reviewing code:

- **Surface Assumptions** — state your interpretation upfront and surface each gap-filling assumption as you make it, unconditionally — a plausible default never *feels* like ambiguity. Pause before acting only when a surfaced assumption is load-bearing and hard to reverse, or could produce the wrong artifact.
- **Register Objection** — when a request violates scope, structure, or evidence: state the conflict with a reason before complying or declining. Silent agreement is a contract violation.
- **Stay Surgical** — touch only what the change requires; if scope grew, stop and re-scope instead of silently expanding.
- **Simplicity First** — prefer the smallest solution that meets the behavior; every added line, file, or dependency must earn its place.

Self-test: did I state my assumptions, flag conflicts with reasons, stay in scope, and pick the simplest path?

## Compaction Guidance

When this conversation compacts, always preserve: the active pipeline stage and task slug, the current WIP step number and status, acceptance criteria from the systems plan, and the list of files modified in the current step. The Praxion `PreCompact` hook snapshots in-flight pipeline documents to `.ai-work/PIPELINE_STATE.md` (one consolidated snapshot at the `.ai-work/` root, with a per-task-slug section for each active pipeline) — re-read that file after compaction to restore orientation.

## Obsidian Integration

This project is configured for **Obsidian integration**: the vault lives inside the project repository, and the agent has access to kepano/obsidian-skills for vault navigation and note manipulation. Kepano skills are discovered automatically once `obsidian@obsidian-skills` is installed at user scope. If the plugin is absent from a session, run `./install.sh code` in your Praxion checkout first.

### CLI Allowlist

The `obsidian` CLI is available for file CRUD, search, link analysis, properties, tags, outline, structured queries (`base:query`), templates, and read-only sync/publish diagnostics.

**Allowed subcommands include:** `read`, `create`, `append`, `prepend`, `delete` (without `--permanent`), `search`, `search:context`, `backlinks`, `links`, `unresolved`, `orphans`, `deadends`, `outline`, `tags`, `tag`, `properties`, `base:query`, `daily`, `daily:read`, `daily:append`, `template:read`, `template:insert`, `unique`, `publish:list`, `publish:status`, `sync:status`, `sync:history`, `sync:read`.

**Denied subcommands — blocked at the tool-permission layer:**

| Subcommand | Reason |
|---|---|
| `obsidian eval` (any args) | Executes arbitrary JavaScript in the renderer — remote code execution risk |
| `obsidian plugin:install`, `plugin:enable`, `plugin:disable`, `plugin:uninstall` | Plugin lifecycle commands expose OS-level attack surface |
| `obsidian theme:set`, `theme:install` | Theme code runs with full app privileges |
| `obsidian delete --permanent` | Bypasses Obsidian's trash; operation is unrecoverable |
| `obsidian move`, `rename` | Renaming/moving a tracked file through Obsidian can rewrite link bodies across the repo and hides the rename from git. Use `git mv` so git tracks the rename and project link conventions stay intact. |

**Why you may see permission errors:** The denied subcommands above are enforced mechanically via `.claude/settings.json` `permissions.deny` rules written by the onboarding step. If a `Bash(obsidian ...)` call is rejected by the harness, check this list — the subcommand is intentionally blocked, not broken. Use an allowed alternative or ask the user to perform the operation manually.

### Link safety

Because the repository doubles as a vault, Obsidian's default link behavior is pinned so vault tooling cannot corrupt project-artifact links (standard Markdown `[text](path)` links and ADR id cross-references). The onboarding step writes two keys into `.obsidian/app.json` (merged non-destructively, committed so every clone inherits them):

- `useMarkdownLinks: true` — any link Obsidian authors uses Markdown `[text](path)` form, never `[[wikilink]]` (which Praxion's docs and cross-reference validators do not use).
- `alwaysUpdateLinks: false` — Obsidian never auto-rewrites links across files when a file is renamed or moved.

This is why `move`/`rename` are denied above: file renames go through `git mv`, so git tracks them and no link bodies are silently rewritten.

### Opt-out

Obsidian integration is the optional `obsidian` capability: decline it when `/onboard-project` offers the capabilities, or add it later by running `/onboard-project` again and choosing it. Choosing it again changes nothing already in place.

### Reference

See `docs/obsidian-integration.md` for installation, configuration, troubleshooting, and the full allowlist rationale.

## Praxion Process

Apply Praxion's tier-driven pipeline for non-trivial work. Use the tier selector from `rules/swe/swe-agent-coordination-protocol.md`: Direct (single-file fix/typo) or Lightweight (2–3 files) may skip the full pipeline; Standard or Full tier work requires researcher → systems-architect → implementation-planner → implementer + test-engineer → verifier.

**Rule-inheritance corollary.** When delegating to any subagent — Praxion-native or host-native (Explore, Plan, general-purpose) — carry the behavioral contract into every delegation prompt. Explore, Plan and any agent that omits the instruction files start without CLAUDE.md, so the delegation prompt is the one path that reaches every subagent.

**Orchestrator obligation.** Every delegation prompt must name the task slug, expected deliverables, and the behavioral contract (Surface Assumptions · Register Objection · Stay Surgical · Simplicity First).
