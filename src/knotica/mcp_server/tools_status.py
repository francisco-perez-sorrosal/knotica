"""Dashboard status tools — ``wiki_status`` and ``metrics_read``.

Read-only, stateless, topic-explicit. Both resolve ``config.toml`` per call and
honor the ``NOT_CONFIGURED`` contract. Business logic lives in
:mod:`knotica.core.status` / :mod:`knotica.core.metrics`; this module is the
thin MCP adapter (dec-003).

Result shapes (the observable contract; feed TS type generation in M3):

* ``wiki_status``  -> ``{schema_version, vault, vault_name, vault_path,
  default_vault, available_vaults, compile_ready_threshold, topics,
  totals, last_lint, unpushed, gate, loop}`` where ``loop`` includes
  ``baseline_frozen``, ``baseline_scalar``, ``pending_candidates``, and
  ``metrics_hint`` for the Heal dashboard stepper. This is the ``view=
  "summary"`` (default) shape. ``view="scope"`` returns the cheapest
  progressive view instead: ``{schema_version, vault_name, topics, totals}``
  -- topic enumeration only, for the conversational routing scope-check.
  ``view="process_model"`` returns the served process-model declaration:
  ``{schema_version, lanes, lane_stages}`` where ``lane_stages`` maps each
  lane to its ordered ``{id, title, handoff}`` stages -- structure only, no
  predicates, vault- and topic-independent. ``view="attention"`` returns the
  cross-topic inbox: ``{schema_version, vault_name, topics, totals,
  last_lint, drift}`` where each ``topics`` row is ``{topic, suggestions,
  compile_ready, runner}`` -- every topic in the vault, no lint walk, no
  note-anchor resolution.
* ``metrics_read`` -> ``{topic, records, has_more, next_before_generation,
  skipped_malformed, band}`` where ``band`` is the topic's band in use
  (``{"state": "none"}`` alone when it has none)
* ``baseline_probe`` -> ``{topic, scalar, harness_version, runner_mode, …}``
  after appending one naive zero cold-start line to ``metrics.jsonl``.
* ``diagnostics_read`` -> ``{topic, has_more, generations}``, computed on read.
"""

from pathlib import Path
from typing import Annotated, Any, assert_never

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult

from knotica.core.baseline_probe import run_baseline_probe
from knotica.core.config import ConfigProblem, configured_vaults, listing_of
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.gate_inputs import read_golden_manifest_sha
from knotica.core.loop_state import read_loop_state
from knotica.core.metrics import (
    DEFAULT_METRICS_LIMIT,
    MAX_METRICS_LIMIT,
    render_metrics_window,
)
from knotica.core.page import TopicNotFoundError
from knotica.core.retrieval_diagnostics import render as render_diagnostics
from knotica.core.retrieval_diagnostics_read import (
    DEFAULT_DIAGNOSTICS_LIMIT,
    MAX_DIAGNOSTICS_LIMIT,
    RefusedArgument,
    read_diagnostics,
    refused_argument,
)
from knotica.core.status import VALID_STATUS_VIEWS, gather_wiki_status
from knotica.core.status_canary import metrics_canary
from knotica.core.status_noise import band_of
from knotica.core.vcs import VaultVcs
from knotica.mcp_server import envelope, tool_params
from knotica.mcp_server.vault_ctx import resolve_principal, with_resolved_vault
from knotica.store import VaultStore

_WIKI_STATUS_DESCRIPTION = (
    "Report deterministic vault status for the dashboard: active vault name and "
    "path, configured vaults (for switching), per-topic page/curated/lint counts, "
    "compile-ready progress, last eval scalar (if any), and gate/loop stage. "
    "Pass topic to scope to one topic; omit or pass empty for the whole vault. "
    "Pass vault to select a configured vault name (default: config default_vault). "
    'Pass view="scope" for the cheapest read (topic names only, no stats) -- use '
    "it to check which topics this vault covers before routing a conversation "
    'turn. Pass view="process_model" to read the six process lanes and their '
    "ordered stages (id, title, handoff) directly from the server -- vault- and "
    'topic-independent. Pass view="attention" for the cross-topic inbox: every '
    "topic's pending suggestions, refused-awaiting-rework backlog, "
    "compile-readiness and loop-runner liveness, plus the last-lint date and "
    "its staleness -- deliberately cheaper than summary (it runs no lint pass "
    "and resolves no note anchors, so its drift row is a marker carrying no "
    "count) and it covers every topic, ignoring topic. "
    'Omit view or pass "summary" for the full payload above. '
    "Read-only — no commits, no lock."
)

_METRICS_READ_DESCRIPTION = (
    "Read a window of metrics.jsonl eval-history records for one topic, for "
    "scalar-over-generations charting. Returns records in ascending generation "
    "order. Pass before_generation to page into older history; has_more / "
    "next_before_generation support cursor-style windows. Pass vault to select "
    "a configured vault name. Malformed lines are skipped and counted in "
    "skipped_malformed. Read-only."
)

_BASELINE_PROBE_DESCRIPTION = (
    "Persist a naive cold-start anchor (scalar 0.0) for one topic on the live "
    "vault when no eval/compile score exists yet. No LLM, no retrieval scoring, "
    "never uses golden.jsonl or qa.jsonl. Appends one metrics.jsonl record with "
    "harness_version naive-cold-start. Chart/UX floor only — not gate-quality; "
    "run knotica eval or compile before freezing the loop gate. Pass vault to "
    "select a configured vault."
)

_DIAGNOSTICS_READ_DESCRIPTION = (
    "Report, for each golden question of a topic's recorded evaluations, whether the pages its "
    "reference answer cites were retrieved (recall, reciprocal rank) and why it lost marks: "
    "knowledge_absent, not_retrieved, synthesis_wrong or unclassified; a question that kept full "
    "marks is full_marks or missed_without_loss. Does NOT: call a model, commit, write a file, or "
    "change the scalar, the baseline or the fault classifier; a cause is a diagnosis of one stored "
    "run, and about 1 question in 5 changes score between runs of an unchanged topic. Requires: an "
    "explicit topic. Returns: {topic, generations, has_more}; without generation, the newest limit "
    "generations (default 100, at most 100) as summaries in ascending order, each diagnosed or "
    "skipped with a reason; with generation, that one generation with its per_question rows."
)

ToolResult = CallToolResult

_View = Annotated[
    str,
    tool_params.grounded(
        "Which status projection to return; 'summary' (the default) is the full "
        "payload, 'scope' the cheap topic enumeration, 'process_model' the served "
        "lane declaration, 'attention' the cross-topic inbox.",
        VALID_STATUS_VIEWS,
    ),
]

_BeforeGeneration = Annotated[
    int | None,
    tool_params.grounded(
        "Return only metrics generations strictly older than this generation "
        "number; omit (the default) to start from the newest.",
    ),
]

_Generation = Annotated[
    int | None,
    tool_params.grounded(
        "diagnostics_read only: one recorded generation to read in detail, one row per "
        "question in its manifest's order; omit (the default) for a window of the newest "
        "generations. Never together with limit."
    ),
]


def register_status_tools(mcp: FastMCP) -> None:
    """Register ``wiki_status`` on ``mcp``."""

    @mcp.tool(name="wiki_status", description=_WIKI_STATUS_DESCRIPTION)
    def wiki_status(
        topic: tool_params.Topic = "",
        vault: tool_params.Vault = "",
        view: _View = "summary",
        # The server's edge reads the three principal_* declarations before this handler
        # runs; the handler discards them, so they are not dead parameters.
        principal_kind: tool_params.PrincipalKind = "",
        principal_id: tool_params.PrincipalId = "",
        principal_surface: tool_params.PrincipalSurface = "",
    ) -> ToolResult:
        return with_resolved_vault(
            vault,
            lambda store, resolved: envelope.read_ok(
                _wiki_payload(store, resolved.path, resolved.name, topic=topic, view=view)
            ),
        )


def register_status_lane_tools(mcp: FastMCP) -> None:
    """Register ``metrics_read``, ``diagnostics_read`` and ``baseline_probe``, lane-only.

    Split from :func:`register_status_tools` because the published surface no
    longer carries them: ``improve action=metrics_read`` and
    ``improve action=baseline_probe`` are the ways in. The registrations still
    exist because that is the seam the lane dispatchers collect their handlers
    through -- a lane routes to *these* function objects, not to copies of
    them. See ``tools_dispatch_lane_common.py``.
    """

    @mcp.tool(name="metrics_read", description=_METRICS_READ_DESCRIPTION)
    def metrics_read(
        topic: tool_params.Topic,
        limit: tool_params.Limit = DEFAULT_METRICS_LIMIT,
        before_generation: _BeforeGeneration = None,
        vault: tool_params.Vault = "",
    ) -> ToolResult:
        return with_resolved_vault(
            vault,
            lambda store, _resolved: envelope.read_ok(
                _metrics_payload(store, topic, limit=limit, before_generation=before_generation)
            ),
        )

    @mcp.tool(name="diagnostics_read", description=_DIAGNOSTICS_READ_DESCRIPTION)
    def diagnostics_read(
        topic: tool_params.Topic,
        generation: _Generation = None,
        limit: tool_params.OptionalLimit = None,
        vault: tool_params.Vault = "",
    ) -> ToolResult:
        return with_resolved_vault(
            vault,
            lambda store, resolved: envelope.read_ok(
                _diagnostics_payload(store, resolved.path, topic, generation, limit)
            ),
        )

    @mcp.tool(name="baseline_probe", description=_BASELINE_PROBE_DESCRIPTION)
    def baseline_probe(
        topic: tool_params.Topic,
        vault: tool_params.Vault = "",
        principal_kind: tool_params.PrincipalKind = "",
        principal_id: tool_params.PrincipalId = "",
        principal_surface: tool_params.PrincipalSurface = "",
    ) -> ToolResult:
        return with_resolved_vault(
            vault,
            lambda store, resolved: run_baseline_probe(
                store,
                resolved.path,
                topic,
                principal=resolve_principal(principal_kind, principal_id, principal_surface),
            ).render(),
        )


#: Views that never read the configured list -- ``scope`` is config + topic
#: enumeration only, ``process_model`` reads no vault state at all, and
#: ``attention`` reports on the active vault alone (its budget rules out the
#: extra ``list_vaults`` config read on every poll).
_LISTING_FREE_VIEWS = frozenset({"scope", "process_model", "attention"})


def _wiki_payload(
    store: VaultStore, vault_path: Path, vault_name: str, *, topic: str, view: str = "summary"
) -> dict[str, Any]:
    if view in _LISTING_FREE_VIEWS:
        return gather_wiki_status(store, vault_path, topic=topic, vault_name=vault_name, view=view)
    vaults = configured_vaults()
    listing = listing_of(vaults)
    # The switcher offers the knowledge vaults: the catalog, under any name, is read, never
    # switched to.
    knowledge = set() if isinstance(vaults, ConfigProblem) else {v.name for v in vaults.knowledge}
    return gather_wiki_status(
        store,
        vault_path,
        topic=topic,
        vault_name=vault_name,
        default_vault=str(listing.get("default_vault") or vault_name),
        available_vaults=[entry for entry in listing["vaults"] if entry["name"] in knowledge],
        view=view,
    )


def _metrics_payload(
    store: VaultStore,
    topic: str,
    *,
    limit: int,
    before_generation: int | None,
) -> dict[str, Any]:
    """Validate window args, then render the metrics window."""
    cleaned = topic.strip().strip("/")
    if not cleaned or "/" in cleaned:
        raise TopicNotFoundError(topic or "(empty)")
    if limit < 1 or limit > MAX_METRICS_LIMIT:
        raise KnoticaError(
            code=ErrorCode.INVALID_ARGUMENT,
            message=(
                f"metrics_read failed because limit must be in 1..{MAX_METRICS_LIMIT}, got {limit}"
            ),
            fix=f"Pass limit between 1 and {MAX_METRICS_LIMIT}.",
        )
    if before_generation is not None and before_generation < 0:
        raise KnoticaError(
            code=ErrorCode.INVALID_ARGUMENT,
            message=(
                "metrics_read failed because before_generation must be >= 0, "
                f"got {before_generation}"
            ),
            fix="Pass a non-negative before_generation, or omit it to read the newest window.",
        )
    window = render_metrics_window(store, cleaned, limit=limit, before_generation=before_generation)
    loop_state = read_loop_state(store, cleaned)
    band = band_of(loop_state, read_golden_manifest_sha(store, cleaned))
    return {**window, "band": band, "canary": metrics_canary(store, cleaned, loop_state)}


def _diagnostics_payload(
    store: VaultStore, vault_path: Path, topic: str, generation: int | None, limit: int | None
) -> dict[str, Any]:
    """Refuse a call made with the wrong arguments, then diagnose at each generation's commit."""
    refused = refused_argument(generation, limit)
    if refused is not None:
        raise _diagnostics_refusal(refused, generation, limit)
    window = DEFAULT_DIAGNOSTICS_LIMIT if limit is None else limit
    return render_diagnostics(
        read_diagnostics(store, VaultVcs(vault_path), topic, generation=generation, limit=window)
    )


def _diagnostics_refusal(
    refused: RefusedArgument, generation: int | None, limit: int | None
) -> KnoticaError:
    """The ``INVALID_ARGUMENT`` for ``refused``; its message and its fix name the argument."""
    match refused:
        case "limit":
            reason = f"limit must be a whole number from 1 to {MAX_DIAGNOSTICS_LIMIT}, got {limit}"
            fix = (
                f"Pass limit between 1 and {MAX_DIAGNOSTICS_LIMIT}, or omit it for the newest "
                f"{DEFAULT_DIAGNOSTICS_LIMIT} generations."
            )
        case "generation":
            reason = f"generation must be 1 or more, got {generation}"
            fix = "Pass a recorded generation number, or omit generation to list the recorded ones."
        case "generation_and_limit":
            reason = (
                "generation and limit were both given: generation reads one generation, "
                "limit sizes a window"
            )
            fix = "Pass generation alone for one generation, or limit alone for a window."
        case _:
            assert_never(refused)
    message = f"diagnostics_read failed because {reason}"
    return KnoticaError(code=ErrorCode.INVALID_ARGUMENT, message=message, fix=fix)
