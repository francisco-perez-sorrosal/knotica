# `mcp_server/` — the FastMCP adapter

The package is named `mcp_server`, not `mcp`, to avoid shadowing the `mcp` SDK (`dec-009`). Keep it that way.

## The surface

13 Tier-1 conversational tools, the two unlaned Tier-2 tools (`vault`, `open_dashboard`), and the 6 process-lane dispatchers — 21 registrations. Full action lists: [`docs/reference.md`](../../../docs/reference.md).

The `vault` dispatcher's charter and catalog actions (`charter_read`, `charter`, `catalog_build`, `catalog_create`, `coverage`) are answered by `tools_dispatch_vault_catalog.py`. That module registers no tool: it holds one payload function per action, built from core, and `tools_dispatch_vault.py` routes to it. `charter` and `catalog_create` are instrument units, a person's acts; `coverage` takes no principal and writes nothing.

**The lane dispatchers are generated.** `home`, `learn`, `answer`, `improve`, `fill`, `tend` are projections of `core/process_model.py`: `tools_dispatch_lane_common.py` builds each one's action table, call shape and description action list from `LANE_MEMBERSHIP`, and routes every action to the same function object the verb's own `@mcp.tool` defines — so a lane call and a direct call on the verb are equal by construction, not by convention. Nothing about a lane dispatcher is hand-maintained; to change a lane's actions, change the declaration.

**A `tools_*.py` module `server.py` does not import is not on the surface — and that is deliberate.** The ~20 operator-tier verbs the lanes absorbed keep their `@mcp.tool` registration, because that registration *is* the seam `tools_dispatch_lane_common.register_verb_handlers` collects handlers through; it simply runs against a capture stand-in rather than the real server. Five modules whose verbs split across the two tiers carry a second registrar for the lane-only half (`register_read_lane_tools`, `register_write_lane_tools`, `register_status_lane_tools`, `register_gaps_lane_tools`, `register_ingest_lane_tools`). **There is no alias layer**: a removed flat name returns an unknown-tool error, loudly (`dec-050`).

## Rules for every tool

- **Resolve config per call** through `vault_ctx.with_resolved_vault`. That seam *is* the concrete form of the stateless-server invariant — there is no session state to read.
- **Return an envelope, never raise.** `envelope.py` holds the read/write mapper split; house errors map to structured codes (`NOT_CONFIGURED`, `INVALID_ARGUMENT`, `INVALID_CURSOR`, …).
- **Delegate every mutation to `core.operations.*`.** This layer is an adapter; it owns no write logic.
- **Publish the principal declaration through `tool_params`** (`PrincipalKind`, `PrincipalId`, `PrincipalSurface`) on every tool but `home`; the access decision runs once in `RecordingServer.call_tool`, so a handler never decides access itself.
- **Take `topic` and `vault` explicitly.** The one sanctioned exception is `read_protocol`, which resolves the default vault per call.
- **A read names the catalog only with `reads_catalog=True`.** `_read` in `tools_read.py` passes the name to `resolve`, which declines the catalog unless the call says so; only `search` and `read_page` do.
- **Build every result through `envelope.py`.** Its two constructors are the only places a `CallToolResult` is made, and they put the running build (`core/running_build.py`) in the result's `_meta`; a result built elsewhere would name no build and the dashboard would lose its version.
- The server must boot cleanly **unconfigured** — tools return "not configured", they do not crash.

## Adding a dispatcher action

1. Extend that dispatcher's `_ACTIONS` tuple — it is the single declaration, and the dispatcher validates `action` against it, returning `INVALID_ARGUMENT` for anything else.
2. Classify it in `core/capabilities.py`; an action with no class is refused to every principal, and `tests/test_capability_classification.py` fails until it has one.
3. Mutating actions take `mode=dry-run|apply`. Dry-run must be genuinely side-effect-free. The one exception is `vault_health unattended`: its apply takes the `plan_id` its preview returned and refuses a plan the vault no longer matches.
4. Telemetry needs nothing from you. `recording_server.py` overrides `call_tool`, so every tool and every action is recorded automatically, *after* the handler, with the real outcome — do **not** add a `record_dispatch` call, it would double-count and `tests/test_dispatch_telemetry_census.py` will fail. The one thing still wired by hand is `record_rejected_action`, because only your validator knows the valid set.
5. If the action spends money, it is **two-phase**: a bare call mints a single-use nonce and returns a preview; only a second call passing that nonce as `confirm` executes. Nonces are per-action and the nonce file is deleted unconditionally on read, so one action's nonce can never confirm another's. Do not add a billed action without this.

## Billed actions

The rule above is not dispatcher-specific — `gapfill_discover` is a **flat** tool that spends, and takes the same two phases. Use `confirm_nonce.py` (mint / consume / TTL) rather than rolling a scheme per tool; it is the shared seam `loop action=run_eval`, `loop action=run_once`, and `gapfill_discover` all mint from, each under its own `kind`.

Phase 1 must be genuinely free. It may *construct* whatever it needs to quote an honest preview — `gapfill_discover` builds the discovery service to report `provider_configured` — but it must issue no request.

**A test that passes a valid `confirm` reaches the billing boundary.** `resolve_api_key` falls back to `./.env` after the process environment, so a search key does resolve under pytest on a maintainer's machine. Stub the service in any test that confirms; do not assume the absence of a key.

## Which tools call a model

`query` (flat), plus the dispatcher actions `compile action=run`, `datasets action=bootstrap|bootstrap_train`, `goals action=check`, and `loop action=run_eval|run_once`. All of them run **in the server process** — there is no subprocess boundary. Everything else on the surface is deterministic. The arena is not a model-calling path.

When you add a model-calling path, construct the client lazily so the lean launch (`uvx --from <root> knotica mcp`, no `evals` extra) still imports cleanly and fails with a typed `NOT_CONFIGURED` rather than an `ImportError`.

## Resources and prompts

Resources: `knotica://schema/root`, `knotica://schema/topic/{topic}`, `knotica://schema/resolved/{topic}`, `knotica://index`, plus the `ui://knotica/dashboard` MCP-App resource. Prompts (`ingest`, `query`, `lint`, `curate`) register **static names with lazily-resolved bodies** — the body comes from the vault's `.knotica/prompts/` at invocation time, which is what lets an unconfigured server still advertise them.
