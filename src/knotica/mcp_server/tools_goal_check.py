"""The billed check of one goal, as the ``goals`` action ``check`` publishes it: two phases.

A bare call previews: it prices the check (``core.goals.check.quote_check``), issues no request
and mints a single-use nonce for this one goal, so one goal's nonce cannot confirm another's and
previews of two goals of a topic never collide. Each preview has a nonce file of its own, so a
second preview of a goal does not spoil the first, and a nonce is told apart from a spent one by
being found or not. A call passing that nonce as ``confirm``
checks the goal: the nonce is consumed (it is spent whatever follows), and the goal must still be
the one quoted and the model and runner what they were, or nothing is spent and the reply is a
fresh preview saying why. Only then is a model client built and ``ask_and_record`` asked, so the
requests made are the ones the preview named, at most.

This module owns the confirmation and the client; deciding and recording the verdict is
``core.goals.check`` and the verdict writer behind it. A goal is rendered for a client only by
``core.goals.project``.
"""

from __future__ import annotations

import re
import secrets
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.goals.check import (
    Asked,
    CheckQuote,
    Failed,
    QuotedState,
    ask_and_record,
    quote_check,
)
from knotica.core.goals.project import evidence_dict, goal_item, summary_dict
from knotica.core.goals.read import goals_summary, read_goals_files
from knotica.core.goals.record import Goal, GoalsRecord, Malformed, Retired, parse_goal_id
from knotica.core.models_config import resolve_models_config
from knotica.core.operations.goals_record import GATE_ID, Clock, Recorded
from knotica.core.principal import Principal
from knotica.core.topics import require_topic
from knotica.core.vcs import VaultVcs
from knotica.evals.llm import AnthropicClient, LLMClient
from knotica.mcp_server import confirm_nonce, dispatch_telemetry
from knotica.store import VaultStore

__all__ = ["build_client", "check_goal"]

_NONCE_KIND = "goal-check-"
# What a caller passes back as ``confirm``: the preview's slot, which names its nonce file, then
# the nonce. Both are url-safe base64, so neither holds the separator or a path character.
_TOKEN_SEPARATOR = "."
_SLOT_BYTES = 6
_SLOT_SHAPE = re.compile(r"[A-Za-z0-9_-]{1,32}")
_DISPATCHER = "goals"
_ACTION = "check"

_ABSENT = "absent"
_STALE = "stale"
_GOAL_CHANGED = "goal_changed"
_NOT_RECORDED = "not_recorded"


def build_client() -> LLMClient:
    """The model client of one confirmed check; built only once its nonce is honoured.

    The one place this module reaches the model, so a test replaces it and nothing else.
    """
    return AnthropicClient()


def check_goal(  # noqa: PLR0913 -- the check's whole input: where, which, how confirmed, who, when
    store: VaultStore,
    vault_root: Path,
    topic: str,
    goal_id: str,
    *,
    confirm: str,
    principal: Principal,
    clock: Clock,
) -> dict[str, Any]:
    """Preview the check of ``goal_id``, or with an honoured ``confirm`` make it.

    Raises:
        TopicNotFoundError: The vault holds no such topic.
        KnoticaError: ``INVALID_ARGUMENT`` (an id of no goal's shape, a retired goal at a preview,
            or a vault off its default branch), ``GOAL_NOT_FOUND``, ``INVALID_FRONTMATTER`` (an
            unreadable or newer goals record), and after the nonce was honoured the request's own
            error (``LLM_API_ERROR``, a missing credential) with nothing recorded.
    """
    name = require_topic(store, topic)
    wanted = _goal_id(goal_id)
    promised = _promised(vault_root, name, wanted, confirm)
    if promised is not None and _retired(store, name, wanted):
        return _retired_since_preview(name, wanted)
    quote = quote_check(store, VaultVcs(vault_root), name, wanted, models=resolve_models_config())
    if promised is None:
        # A confirm that was passed and not honoured reads as stale; none passed is a first call.
        result = _STALE if confirm.strip() else _ABSENT
        return _preview_of(vault_root, name, quote, result=result)
    if promised.checks_run != quote.checks_run:
        return _preview_of(vault_root, name, quote, result=_GOAL_CHANGED)
    if promised != quote.state:
        return _preview_of(vault_root, name, quote, result=_STALE)
    return _check(store, vault_root, name, quote, principal=principal, clock=clock)


# --- phase 1: what the check would cost ---------------------------------------------------------


def _preview_of(vault_root: Path, name: str, quote: CheckQuote, *, result: str) -> dict[str, Any]:
    """Phase 1: the goal as it stands and the price of checking it; it never holds the sibling."""
    leg = (
        dispatch_telemetry.OUTCOME_PREVIEW
        if result == _ABSENT
        else dispatch_telemetry.OUTCOME_STALE_CONFIRM
    )
    dispatch_telemetry.record_two_phase(_DISPATCHER, _ACTION, name, outcome=leg)
    return {
        "action": _ACTION,
        "topic": name,
        "goal_id": quote.goal_id,
        "question": quote.question,
        "must_cite": list(quote.must_cite),
        "passes": quote.passes,
        "last_check": None if quote.last_check is None else evidence_dict(quote.last_check),
        "model": quote.model,
        "runner": quote.runner,
        "queries": quote.queries,
        "estimated_usd": quote.estimated_usd,
        "estimate_basis": quote.estimate_basis,
        "confirm_result": result,
        "confirm_nonce": _mint(vault_root, name, quote),
        "ttl": confirm_nonce.NONCE_TTL_SECONDS,
    }


def _retired_since_preview(name: str, goal_id: str) -> dict[str, Any]:
    """A goal retired after its preview has no price to show: nothing was spent, no nonce is minted."""
    dispatch_telemetry.record_two_phase(
        _DISPATCHER, _ACTION, name, outcome=dispatch_telemetry.OUTCOME_STALE_CONFIRM
    )
    return {
        "action": _ACTION,
        "topic": name,
        "goal_id": goal_id,
        "retired": True,
        "confirm_result": _GOAL_CHANGED,
        "next": (
            f"{goal_id} was retired since its preview and nothing was spent. Pick a current goal: "
            "improve action=goals goals_action=read."
        ),
    }


# --- phase 2: the billing boundary --------------------------------------------------------------


def _check(
    store: VaultStore,
    vault_root: Path,
    name: str,
    quote: CheckQuote,
    *,
    principal: Principal,
    clock: Clock,
) -> dict[str, Any]:
    """Phase 2: everything above this line is free; the client is built here and nowhere before."""
    dispatch_telemetry.record_two_phase(
        _DISPATCHER, _ACTION, name, outcome=dispatch_telemetry.OUTCOME_CONFIRMED
    )
    outcome = ask_and_record(
        store,
        vault_root,
        name,
        quote.goal_id,
        expected=quote.state,
        llm_client=build_client(),
        clock=clock,
        principal=principal,
    )
    if isinstance(outcome, Failed):
        raise KnoticaError(
            outcome.error.code,
            outcome.error.message,
            fix=outcome.fix,
            retryable=outcome.error.retryable,
        ) from outcome.error
    return _checked(store, name, quote, outcome)


def _checked(store: VaultStore, name: str, quote: CheckQuote, asked: Asked) -> dict[str, Any]:
    """What the check came to; the record is read once more so every field is the stored one."""
    recorded = asked.result
    evidence = recorded.evidence
    files = read_goals_files(store, name)
    goal = _held(files.goals, quote.goal_id)
    answer: dict[str, Any] = {
        "action": _ACTION,
        "topic": name,
        "goal_id": quote.goal_id,
        "billed": True,
        "verdict": evidence.verdict,
        "reasons": list(evidence.reasons),
        "citations": list(evidence.cited),
        "matched": list(evidence.matched),
        "unresolved": list(evidence.unresolved),
        "answer": asked.answer,
        "model": evidence.model,
        "runner": evidence.runner,
        "asked_at_commit": evidence.asked_at_commit,
        "effect": recorded.effect if isinstance(recorded, Recorded) else _NOT_RECORDED,
        "passes": goal is not None and goal.check.passes,
        "sibling_proposed": isinstance(recorded, Recorded) and recorded.sibling_proposed,
        "goals": summary_dict(goals_summary(files)),
        "requested_by": evidence_dict(evidence)["requested_by"],
        "recorded_as": {"kind": "gate", "id": GATE_ID},
        "commit": recorded.commit if isinstance(recorded, Recorded) else None,
    }
    if goal is not None and isinstance(recorded, Recorded) and recorded.effect == "closed":
        answer.update(_revealed_at_first_close(goal, quote))
    return answer


def _revealed_at_first_close(goal: Goal, quote: CheckQuote) -> dict[str, object]:
    """The sibling and how it fared, shown when this check closed the goal for the first time."""
    if quote.queries != 2:
        return {}
    item = goal_item(goal, rank=0)
    return {key: item[key] for key in ("sibling", "sibling_check") if key in item}


# --- the goal, as the record holds it ------------------------------------------------------------


def _goal_id(raw: str) -> str:
    """The id's shape, parsed before it names a file: a nonce's path is built from it."""
    try:
        return parse_goal_id(raw)
    except Malformed as bad:
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            f"goal_id must be the id of a goal, got {raw!r}.",
            fix="Pass the id of a goal, such as g-001: improve action=goals goals_action=read.",
        ) from bad


def _kind(goal_id: str, slot: str) -> str:
    return f"{_NONCE_KIND}{goal_id}-{slot}"


def _mint(vault_root: Path, name: str, quote: CheckQuote) -> str:
    """A single-use token that confirms this preview alone, whatever other previews are live."""
    _sweep_expired(vault_root, name, quote.goal_id)
    slot = secrets.token_urlsafe(_SLOT_BYTES)
    nonce = confirm_nonce.mint(vault_root, _kind(quote.goal_id, slot), name, asdict(quote.state))
    return f"{slot}{_TOKEN_SEPARATOR}{nonce}"


def _sweep_expired(vault_root: Path, name: str, goal_id: str) -> None:
    """Spend this goal's nonces that outlived their TTL, so abandoned previews do not pile up.

    ``consume`` deletes a nonce file whatever it is passed, which is how a nonce is spent here:
    this module never removes a file itself.
    """
    pattern = confirm_nonce.nonce_path(vault_root, _kind(goal_id, "*"), name)
    prefix = _kind(goal_id, "")
    suffix = confirm_nonce.nonce_path(vault_root, "", name).name
    for path in pattern.parent.glob(pattern.name):
        try:
            expired = time.time() - path.stat().st_mtime > confirm_nonce.NONCE_TTL_SECONDS
        except FileNotFoundError:
            continue  # consumed by a confirm while this sweep ran
        if expired:
            slot = path.name.removeprefix(prefix).removesuffix(suffix)
            confirm_nonce.consume(vault_root, _kind(goal_id, slot), name, "")


def _promised(vault_root: Path, name: str, goal_id: str, confirm: str) -> QuotedState | None:
    """What an honoured nonce promised; ``None`` when none was passed or it was not honoured.

    The nonce is consumed here, so it is spent whatever the check then does. The slot is parsed
    before it names a file.
    """
    slot, separator, nonce = confirm.strip().partition(_TOKEN_SEPARATOR)
    if not separator or _SLOT_SHAPE.fullmatch(slot) is None:
        return None
    payload = confirm_nonce.consume(vault_root, _kind(goal_id, slot), name, nonce)
    if payload is None:
        return None
    return QuotedState(payload["model"], payload["runner"], payload["checks_run"])


def _retired(store: VaultStore, name: str, goal_id: str) -> bool:
    goal = _held(read_goals_files(store, name).goals, goal_id)
    return goal is not None and isinstance(goal.life, Retired)


def _held(record: object, goal_id: str) -> Goal | None:
    if not isinstance(record, GoalsRecord):
        return None
    return next((goal for goal in record.goals if goal.id == goal_id), None)
