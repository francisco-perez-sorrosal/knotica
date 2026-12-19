"""Operator dispatcher ``loop`` — action-parameterized routing over the four
``loop_*`` tools in :mod:`knotica.mcp_server.tools_vault`.

Pure routing: every action calls the same payload builder the replaced thin
tool called, with the same arguments and the same semantics. No new
behavior, no dry-run preview invented where the wrapped tool has none.
Registered on ``server.py``;
the governing two-tier tool-surface ADRs live in ``.ai-state/decisions/``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, cast

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult

from knotica.core.band import MultipleName
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.operations.adopt_band import BaselineFrom as BaselineFromType
from knotica.core.operations.adopt_band import adopt_band
from knotica.core.operations.switch_autonomy import STATES as AUTONOMY_STATES
from knotica.core.operations.switch_autonomy import switch_autonomy
from knotica.core.principal import Principal
from knotica.mcp_server.dispatch_telemetry import record_rejected_action
from knotica.mcp_server.envelope import raise_if_error
from knotica.mcp_server.tools_vault import (
    _loop_cadence_payload,
    _loop_once_payload,
    _loop_policy_payload,
    _loop_rebaseline_payload,
    _loop_run_eval_payload,
    _loop_set_baseline_payload,
)
from knotica.core.loop_cadence_config import ARENA_SCORERS
from knotica.mcp_server import tool_params
from knotica.mcp_server.vault_ctx import resolve_principal, with_resolved_vault
from knotica.store import VaultStore

__all__ = ["register_dispatch_loop_tools"]

ToolResult = CallToolResult

#: `loop_action=baseline_policy`'s vocabulary and `rebaseline`'s -- the same
#: two words, read by `_require_policy`'s fix text and by both enums.
_DISPATCHER = "loop"
_ACTIONS = (
    "run_once",
    "set_baseline",
    "baseline_policy",
    "rebaseline",
    "cadence",
    "run_eval",
    "adopt_band",
    "autonomy",
)

_BASELINE_POLICIES: tuple[str, ...] = ("latest", "best")
_DEFAULT_REBASELINE_MODE = "best"
_DEFAULT_BASELINE_FROM = "keep"

_LoopAction = Annotated[
    str,
    tool_params.grounded(
        "Which loop operation to run; see this tool's description for each.",
        _ACTIONS,
    ),
]

_Scalar = Annotated[
    float | None,
    tool_params.grounded(
        "The metric value to freeze the gate baseline at, on the metric's own scale. "
        "Required by loop_action=set_baseline.",
    ),
]

_Policy = Annotated[
    str,
    tool_params.grounded(
        "Which run loop_action=baseline_policy pins the gate to: 'latest' or 'best'.",
        _BASELINE_POLICIES,
    ),
]

_AutonomyState = Annotated[
    str,
    tool_params.grounded(
        "Whether the loop daemon may work on the topic unattended: 'on' or 'off'. "
        "Required by loop_action=autonomy.",
        AUTONOMY_STATES,
    ),
]

_RebaselineMode = Annotated[
    str,
    tool_params.grounded(
        "Which historical run loop_action=rebaseline re-freezes from; "
        f"'{_DEFAULT_REBASELINE_MODE}' is the default.",
        _BASELINE_POLICIES,
    ),
]

_EvalMinIntervalHours = Annotated[
    float | None,
    tool_params.grounded(
        "Minimum hours between two automatic eval cycles. Written by "
        "loop_action=cadence; omit to leave the configured value alone.",
    ),
]

_EvalWindow = Annotated[
    str | None,
    tool_params.grounded(
        "Local-time window automatic eval cycles may run in, as 'HH:MM-HH:MM'. "
        "Written by loop_action=cadence; omit to leave it alone.",
    ),
]

_EvalNumThreads = Annotated[
    int | None,
    tool_params.grounded(
        "Worker threads an automatic eval cycle uses. Written by "
        "loop_action=cadence; omit to leave it alone.",
    ),
]

_ArenaScorer = Annotated[
    str | None,
    tool_params.grounded(
        "What the prompt arena races variants with: 'heuristic' is free and not "
        "gate-comparable, 'eval' is gate-comparable and billed. Written by "
        "loop_action=cadence; omit to leave it alone.",
        sorted(ARENA_SCORERS),
    ),
]

_NumThreads = Annotated[
    int | None,
    tool_params.grounded(
        "Worker threads for this one billed run; omit to use the configured eval_num_threads.",
    ),
]

_LOOP_DISPATCH_DESCRIPTION = (
    "Run and steer the self-improvement gate: evaluate a topic, freeze the bar "
    "it is judged against, and set the cadence it runs at. Operator-tier and "
    "rarely conversational; on the published surface this is reached as "
    "`improve action=loop` (or `fill action=loop` for the gap-fill cycle) with "
    "`loop_action` selecting the operation. `loop_action=run_once` drives one "
    "gate cycle. `loop_action=run_eval` runs one eval cycle. "
    "`loop_action=set_baseline` freezes the gate baseline at `scalar`. "
    "`loop_action=baseline_policy` switches the gate policy to `policy` "
    "('latest'|'best'). `loop_action=rebaseline` re-freezes from metrics "
    "history using `mode` ('best'|'latest', default 'best'). "
    "`loop_action=cadence` reads (no params) or additively writes (any of "
    "`eval_min_interval_hours`, `eval_window`, `eval_num_threads`, "
    "`arena_scorer`) the `[loop]` config. `arena_scorer` ('heuristic'|'eval') "
    "picks what the prompt arena races with; 'eval' is gate-comparable and "
    "bills one golden-set eval per variant on every future race, so switching "
    "TO 'eval' is two-phase like the billed actions below (switching back to "
    "'heuristic' is free and applies in one call). "
    "`loop_action=adopt_band` puts the noise measurements named by `measurements` "
    "(ids separated by commas) into use as the topic's band, or takes the band out of "
    "use when `measurements` is `none`; `baseline_from` ('keep'|'mean', default "
    "'keep') says which baseline stays, and `better_multiple`, `worse_multiple` and "
    "`alarm_multiple` set the band's multiples. It is a person's act: it is refused "
    "to a declared agent, gate or policy. "
    "`loop_action=autonomy` switches the topic's unattended work `state` ('on'|'off'): "
    "the loop daemon and the watcher act on a topic only while it reads 'on', and a topic "
    "reads 'off' until a person switches it on. Switching on bills nothing itself, but the "
    "daemon's passes on the topic may. It is a person's act: it is refused to a declared "
    "agent, gate or policy, and asking for the state a topic already reads as changes nothing. "
    "Does NOT: compile a new prompt when the gate refuses (`improve "
    "action=compile` does), and does NOT touch the live vault — the cycle works "
    "on a clone and returns branches for review. "
    "Requires: an explicit topic and a frozen held-out golden set. "
    "`loop_action=run_once` and `loop_action=run_eval` SPEND MONEY and are "
    "two-phase: call once with no `confirm` for a preview envelope "
    "(worker/judge/thread count/estimated cost plus a short-lived "
    "`confirm_nonce`), then call again passing that nonce as `confirm` to "
    "actually bill and run. A single call never bills. Pass vault to select a "
    "configured vault. Every action here mutates: never called from detection "
    "alone -- only the dashboard/CLI operator invokes it, or the user has "
    "explicitly confirmed the change; an unconfirmed detection routes to "
    "`wiki_status` instead. "
    "Returns: the preview and nonce on a bare billed call; otherwise the "
    "cycle's result, with any candidate branch named for review."
)


def register_dispatch_loop_tools(mcp: FastMCP) -> None:
    """Register the ``loop`` operator dispatcher on ``mcp``."""

    @mcp.tool(name="loop", description=_LOOP_DISPATCH_DESCRIPTION)
    def loop(
        action: _LoopAction,
        topic: tool_params.Topic,
        scalar: _Scalar = None,
        policy: _Policy = "",
        mode: _RebaselineMode = _DEFAULT_REBASELINE_MODE,
        measurements: tool_params.Measurements = "",
        baseline_from: tool_params.BaselineFrom = _DEFAULT_BASELINE_FROM,
        better_multiple: tool_params.BetterMultiple = None,
        worse_multiple: tool_params.WorseMultiple = None,
        alarm_multiple: tool_params.AlarmMultiple = None,
        eval_min_interval_hours: _EvalMinIntervalHours = None,
        eval_window: _EvalWindow = None,
        eval_num_threads: _EvalNumThreads = None,
        arena_scorer: _ArenaScorer = None,
        state: _AutonomyState = "",
        confirm: tool_params.Confirm = "",
        num_threads: _NumThreads = None,
        vault: tool_params.Vault = "",
        principal_kind: tool_params.PrincipalKind = "",
        principal_id: tool_params.PrincipalId = "",
        principal_surface: tool_params.PrincipalSurface = "",
    ) -> ToolResult:
        return with_resolved_vault(
            vault,
            lambda store, resolved: _dispatch_payload(
                store,
                resolved.path,
                action=action,
                topic=topic,
                scalar=scalar,
                policy=policy,
                mode=mode,
                adoption=_Adoption(
                    measurements,
                    baseline_from,
                    {
                        "better": better_multiple,
                        "worse": worse_multiple,
                        "alarm": alarm_multiple,
                    },
                ),
                eval_min_interval_hours=eval_min_interval_hours,
                eval_window=eval_window,
                eval_num_threads=eval_num_threads,
                arena_scorer=arena_scorer,
                state=state,
                confirm=confirm,
                num_threads=num_threads,
                principal=resolve_principal(principal_kind, principal_id, principal_surface),
            ),
        )


def _dispatch_payload(
    store: VaultStore,
    vault_path: Path,
    *,
    action: str,
    topic: str,
    scalar: float | None,
    policy: str,
    mode: str,
    adoption: _Adoption,
    eval_min_interval_hours: float | None,
    eval_window: str | None,
    eval_num_threads: int | None,
    arena_scorer: str | None,
    state: str,
    confirm: str,
    num_threads: int | None,
    principal: Principal,
) -> dict[str, Any]:
    cleaned_action = _validate_action(action)
    if cleaned_action == "run_once":
        return _loop_once_payload(store, vault_path, topic, confirm=confirm, principal=principal)
    if cleaned_action == "set_baseline":
        return _loop_set_baseline_payload(
            store, vault_path, topic, _require_scalar(scalar), principal=principal
        )
    if cleaned_action == "baseline_policy":
        return _loop_policy_payload(
            store, vault_path, topic, _require_policy(policy), principal=principal
        )
    if cleaned_action == "rebaseline":
        return _loop_rebaseline_payload(store, vault_path, topic, mode, principal=principal)
    if cleaned_action == "cadence":
        return _loop_cadence_payload(
            vault_path,
            topic,
            eval_min_interval_hours=eval_min_interval_hours,
            eval_window=eval_window,
            eval_num_threads=eval_num_threads,
            arena_scorer=arena_scorer,
            confirm=confirm,
        )
    if cleaned_action == "adopt_band":
        return _adopt_band_payload(store, vault_path, topic, adoption, principal=principal)
    if cleaned_action == "autonomy":
        return switch_autonomy(store, vault_path, topic=topic, state=state, principal=principal)
    return _loop_run_eval_payload(
        store, vault_path, topic, confirm=confirm, num_threads=num_threads, principal=principal
    )


def _validate_action(action: str) -> str:
    cleaned = action.strip().lower()
    if cleaned not in _ACTIONS:
        record_rejected_action(_DISPATCHER, action, _ACTIONS)
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            f"loop action must be one of {'|'.join(_ACTIONS)}, got {action!r}",
            fix=f"Pass action as one of: {', '.join(_ACTIONS)}.",
        )
    return cleaned


def _require_scalar(scalar: float | None) -> float:
    if scalar is None:
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            "loop action=set_baseline requires `scalar`",
            fix="Pass scalar=<float> (the baseline value to freeze).",
        )
    return scalar


def _require_policy(policy: str) -> str:
    if not policy.strip():
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            "loop action=baseline_policy requires `policy`",
            fix=f"Pass policy as one of: {', '.join(_BASELINE_POLICIES)}.",
        )
    return policy


@dataclass(frozen=True)
class _Adoption:
    """What ``loop_action=adopt_band`` was given, as the caller wrote it."""

    measurements: str
    baseline_from: str
    multiples: Mapping[MultipleName, float | None]


def _adopt_band_payload(
    store: VaultStore,
    vault_path: Path,
    topic: str,
    adoption: _Adoption,
    *,
    principal: Principal,
) -> dict[str, Any]:
    ids = _require_measurements(adoption.measurements)
    baseline_from = _require_baseline_from(adoption.baseline_from)
    result = adopt_band(
        store,
        vault_path,
        topic=topic,
        ids=ids,
        baseline_from=baseline_from,
        multiples={name: value for name, value in adoption.multiples.items() if value is not None},
        principal=principal,
        now=datetime.now(UTC),
    )
    raise_if_error(result)
    return result


def _require_measurements(measurements: str) -> tuple[str, ...]:
    ids = tuple(part.strip() for part in measurements.split(",") if part.strip())
    if not ids:
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            "loop action=adopt_band requires `measurements`",
            fix="Pass measurements as measurement ids separated by commas, or 'none'.",
        )
    return ids


def _require_baseline_from(baseline_from: str) -> BaselineFromType:
    cleaned = baseline_from.strip()
    if cleaned not in tool_params.BASELINE_FROM_VALUES:
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            f"loop action=adopt_band baseline_from must be one of "
            f"{'|'.join(tool_params.BASELINE_FROM_VALUES)}, got {baseline_from!r}",
            fix=f"Pass baseline_from as one of: {', '.join(tool_params.BASELINE_FROM_VALUES)}.",
        )
    return cast(BaselineFromType, cleaned)
