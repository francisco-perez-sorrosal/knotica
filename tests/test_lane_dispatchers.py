"""RED-first equivalence suite for the six lane dispatchers.

The lane-dispatcher modules -- `mcp_server/tools_dispatch_home.py` ...
`_tend.py`, registered additively in `server.py` -- had not landed when this
file was written (the paired implementation ran concurrently). Every
dispatcher-owned symbol is imported lazily inside a helper or test body so
collection stays green and the first run fails with an
`ImportError`/`ModuleNotFoundError`, not a collection error -- the RED half
of the concurrent BDD/TDD handshake.

The equivalence table below is **derived from `LANE_MEMBERSHIP`**
(`knotica.core.process_model`), never hand-listed: a verb added to a lane
without a matching `_REPRESENTATIVE` entry fails loudly (`KeyError`) rather
than silently passing with no coverage.

Two API-shape assumptions are load bearing here because the dispatcher
modules did not exist to consult when this suite was authored -- both were
recorded in the pipeline's learnings log, and the plan wins on conflict:

1. Each lane module exports `register_dispatch_<lane>_tools`, mirroring
   every existing topical dispatcher's naming (`register_dispatch_loop_tools`
   and its eight siblings).
2. The lane dispatcher's own tool call takes `action=<verb>` as its
   selector. A verb that already owns a parameter literally named `action`
   (the eight verbs in `_VERBS_WITH_OWN_ACTION_PARAM` -- the prior wave's
   topical dispatchers, plus `suggestions_review`) forwards its own action
   value renamed to `<verb>_action` so the two concepts never collide in one
   flat kwargs dict.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from knotica.core.process_model import LANE_MEMBERSHIP
from support.dispatch import (
    TOPIC,
    build_dispatch_server,
    build_full_server,
    build_verb_server,
    call_tool,
    configure_default_vault,
    fresh_vault,
    list_tool_names,
    list_tools,
    payload_of,
    rendered_error_text,
    tool_schema,
)
from support.vault import run_git

# ---------------------------------------------------------------------------
# Derivation from the declaration -- never hand-listed.
# ---------------------------------------------------------------------------

#: Verbs the tiered-surface design keeps flat and unrenamed even though they
#: carry a `LANE_MEMBERSHIP` entry -- Tier 1's
#: `write_page`/`store_source`/`query`, plus the architect's amendment (the
#: four high-density verbs the client-as-brain calls mid-turn). These are
#: not dispatcher-absorbed, so the flat-tool removal never touches their
#: registration and they are excluded from the equivalence table.
_STAYS_FLAT_VERBS = frozenset(
    {
        "write_page",
        "store_source",
        "query",
        "curate_example",
        "gap_report",
        "note_capture",
        "ingest_progress",
    }
)

#: Verbs whose own call signature already has a parameter literally named
#: `action` -- the eight already-consolidated topical dispatchers from the
#: prior wave, plus `suggestions_review` (whose `action` picks
#: approve/reject/defer/mark_ingested). A lane dispatcher wrapping one of
#: these needs to keep its own `action` selector distinct from the verb's.
_VERBS_WITH_OWN_ACTION_PARAM = frozenset(
    {
        "datasets",
        "golden",
        "arena",
        "compile",
        "branches",
        "notes",
        "loop",
        "vault_health",
        "suggestions_review",
        "hot",
        "progress",
        "goals",
        "session",
        "floors",
    }
)


def _dispatcher_absorbed_lane_pairs() -> list[tuple[str, str | None, str]]:
    """Every (verb, discriminator, lane) reachable through a lane dispatcher.

    Mechanically derived from `LANE_MEMBERSHIP` -- a verb added to a lane
    without a case here means this derivation missed it, which is a bug in
    this function, never a reason to hand-patch the result.
    """
    pairs: set[tuple[str, str | None, str]] = set()
    for (verb, discriminator), memberships in LANE_MEMBERSHIP.items():
        if verb in _STAYS_FLAT_VERBS:
            continue
        for lane, _stage_id, _narration in memberships:
            pairs.add((verb, discriminator, lane))
    return sorted(pairs, key=lambda triple: (triple[2], triple[0], triple[1] or ""))


_ABSORBED_LANE_PAIRS = _dispatcher_absorbed_lane_pairs()
_ABSORBED_LANE_PAIR_IDS = [
    f"{lane}-{verb}" + (f"[{discriminator}]" if discriminator else "")
    for verb, discriminator, lane in _ABSORBED_LANE_PAIRS
]


# ---------------------------------------------------------------------------
# Lane-dispatcher call shape (authoring-time assumptions -- see module docstring).
# ---------------------------------------------------------------------------


def _lane_register_fn(lane: str) -> Callable[[Any], None]:
    module = importlib.import_module(f"knotica.mcp_server.tools_dispatch_{lane}")
    return getattr(module, f"register_dispatch_{lane}_tools")  # type: ignore[no-any-return]


def _lane_dispatch_server(lane: str) -> Any:
    return build_dispatch_server(_lane_register_fn(lane))


def _lane_call_kwargs(verb: str, verb_kwargs: dict[str, Any]) -> dict[str, Any]:
    kwargs = dict(verb_kwargs)
    if verb in _VERBS_WITH_OWN_ACTION_PARAM and "action" in kwargs:
        kwargs[f"{verb}_action"] = kwargs.pop("action")
    kwargs["action"] = verb
    return kwargs


# ---------------------------------------------------------------------------
# Representative calls -- one per absorbed verb, reused across every lane it
# is a member of (routing equivalence does not depend on which lane's
# narration motivated the membership, only on the verb + its own arguments).
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RepresentativeCall:
    """One black-box call proving lane-dispatcher/flat-tool routing equivalence."""

    kwargs: dict[str, Any]
    mutating: bool = False
    seed: Callable[[Path], None] | None = None
    #: Top-level payload keys whose value is minted fresh on every call (a
    #: two-phase nonce, a write timestamp). They are dropped from both sides
    #: before comparison because the *flat* tool does not reproduce them
    #: either -- calling it twice differs here too, so an equality assertion
    #: over them tests the clock, not the routing.
    volatile: tuple[str, ...] = ()


_SUGGESTION_ID = "dispatch-equiv-suggestion"
_NOTE_ID = "dispatch-equiv-note"
_SEEDED_PAGE = "agent-memory"
_GAP_ID = "dispatch-equiv-gap"


def _seed_suggestion(vault: Path, *, suggestion_id: str, status: str) -> None:
    """Commit one suggestion record directly -- house pattern, see
    `test_mcp_suggestions.py::_seed_suggestions`."""
    from knotica.core.gapfill import suggestions_path
    from knotica.core.records import SuggestionRecord
    from knotica.store import LocalFSStore
    from support.bound import VaultTransaction

    record = SuggestionRecord(
        suggestion_id=suggestion_id,
        topic=TOPIC,
        gap_id=f"gap-{suggestion_id}",
        qa_id=f"golden-{suggestion_id}",
        fault_class="genuine_gap",
        question="How does speculative decoding interact with draft-model verification?",
        reference_pages=("speculative-decoding",),
        rank=1,
        query_text="speculative decoding draft model verification",
        candidate={
            "url": f"https://arxiv.org/abs/{suggestion_id}",
            "title": "Accelerating LLM Inference with Speculative Decoding",
            "snippet": "We propose...",
            "source_provider": "fake",
            "doi": None,
            "citation_count": 412,
            "schema_version": 1,
        },
        status=status,
        proposed_at="2026-07-19T07:30:00Z",
        decided_at=None,
        decided_reason=None,
        ingested_at=None,
        detected_generation=42,
    )
    store = LocalFSStore(vault)
    path = suggestions_path(TOPIC)
    with VaultTransaction(store, vault, "test_seed", TOPIC, "seed suggestion for test") as txn:
        txn.write(path, record.to_json_line() + "\n")


def _seed_gap(vault: Path, *, gap_id: str, status: str) -> None:
    """Commit one gap record directly -- house pattern, see `_seed_suggestion`."""
    from knotica.core.gap_classifier import gaps_path
    from knotica.core.records import GapEvidence, GapRecord
    from knotica.store import LocalFSStore
    from support.bound import VaultTransaction

    record = GapRecord(
        gap_id=gap_id,
        topic=TOPIC,
        qa_id=f"golden-{gap_id}",
        fault_class="genuine_gap",
        status=status,
        classifier_version=1,
        detected_generation=5,
        detected_at="2026-07-18T23:01:00Z",
        scalar_at_detection=0.9493,
        baseline_scalar=0.96,
        question="What does the seeded gap leave unanswered?",
        reference_pages=("speculative-decoding",),
        reference_pages_exist=False,
        evidence=GapEvidence(
            quality_delta=-0.12,
            qa_accuracy_delta=-0.12,
            citation_validity_delta=0.0,
            retrieval_trace=(),
            pages_added=(),
            pages_removed=(),
            prior_generation=4,
        ),
        manifest_ref=f"{TOPIC}/.knotica/eval-runs/gen-5/manifest.json",
    )
    store = LocalFSStore(vault)
    path = gaps_path(TOPIC)
    with VaultTransaction(store, vault, "test_seed", TOPIC, "seed gap for test") as txn:
        txn.write(path, record.to_json_line() + "\n")


def _seed_note(vault: Path, *, note_id: str, page: str) -> None:
    """Hand-place a `question`-intent note anchored on `page` -- house
    pattern, see `tests/core/notes/test_promote_note.py::_seed_note`. The
    `question` intent is required: `promote_note`'s `target=gap` path only
    accepts `GAP_ELIGIBLE_INTENTS`."""
    from knotica.core.notes.anchor import AnchorRecord, NoteDocument, serialize_note

    document = NoteDocument(
        id=note_id,
        topic=TOPIC,
        intent="question",
        created="2026-07-30T08:00:00Z",
        updated="2026-07-30T08:00:00Z",
        status="active",
        tags=(),
        body="a hand-authored note seeded for the lane-dispatcher equivalence proof",
        anchors=(
            AnchorRecord(
                page=page,
                heading="",
                fidelity="span",
                pinned_at="9f1a3c0",
                quote="a passage worth promoting.",
            ),
        ),
    )
    path = vault / "notes" / TOPIC / f"{note_id}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(serialize_note(document), encoding="utf-8")
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-m", f"test: seed note {note_id}")


_REPRESENTATIVE: dict[tuple[str, str | None], RepresentativeCall] = {
    # `commit_sha` and the metrics `timestamp` below are both second-resolution
    # and both derived from wall-clock time, so the two calls this test makes --
    # one per surface, against two independently seeded vaults -- reproduce them
    # only when they happen to land inside the same second. Calling the *flat*
    # tool twice differs here too, which is what makes them volatile rather than
    # a routing difference.
    ("create_topic", None): RepresentativeCall(
        {"topic": "dispatch-equivalence-topic", "description": ""},
        mutating=True,
        volatile=("commit_sha",),
    ),
    ("ingest_activity_read", None): RepresentativeCall({"topic": TOPIC}),
    ("datasets", None): RepresentativeCall({"action": "inventory", "topic": TOPIC}),
    ("golden", None): RepresentativeCall({"action": "load", "topic": TOPIC}),
    ("hot", None): RepresentativeCall({"action": "read", "topic": TOPIC}),
    ("progress", None): RepresentativeCall({"action": "read", "topic": TOPIC}),
    ("goals", None): RepresentativeCall({"action": "read", "topic": TOPIC}),
    ("session", None): RepresentativeCall({"action": "begin", "topic": TOPIC}),
    ("floors", None): RepresentativeCall({"action": "switch", "topic": TOPIC, "state": "on"}),
    ("baseline_probe", None): RepresentativeCall(
        {"topic": TOPIC}, mutating=True, volatile=("timestamp",)
    ),
    ("metrics_read", None): RepresentativeCall({"topic": TOPIC}),
    ("diagnostics_read", None): RepresentativeCall({"topic": TOPIC}),
    ("loop", None): RepresentativeCall(
        {"action": "set_baseline", "topic": TOPIC, "scalar": 0.5707}, mutating=True
    ),
    ("arena", None): RepresentativeCall(
        {"action": "status", "topic": TOPIC}, volatile=("updated_at",)
    ),
    # `action=run`, not `action=status`, for the reason
    # `test_server_tool_surface.py` already records: `status` crashes on an idle
    # topic (a pre-existing `compile_status_payload` bug, characterized in
    # `test_dispatch_compile.py`), and an *uncaught* handler exception is the one
    # outcome the two surfaces cannot render identically -- FastMCP prefixes it
    # with the name of the tool that was called, so the flat text says "compile"
    # and the lane text says "improve". `run` on a fresh vault hits the
    # deterministic, side-effect-free "no trainset" NOT_CONFIGURED floor, which
    # is a clean routing proof rather than a bug reproduction.
    ("compile", None): RepresentativeCall({"action": "run", "topic": TOPIC}),
    ("branches", None): RepresentativeCall({"action": "scoreboard", "topic": TOPIC}),
    ("prompt_diff", None): RepresentativeCall({"topic": TOPIC}),
    ("gaps_read", None): RepresentativeCall({"topic": TOPIC}),
    ("gapfill_discover", None): RepresentativeCall({"topic": TOPIC}, volatile=("confirm_nonce",)),
    ("review_gap", None): RepresentativeCall(
        {"topic": TOPIC, "gap_id": _GAP_ID, "decision": "dismiss", "reason": "not worth sourcing"},
        mutating=True,
        seed=lambda vault: _seed_gap(vault, gap_id=_GAP_ID, status="open"),
        volatile=("commit_sha", "decided_at"),
    ),
    ("suggestions_read", None): RepresentativeCall({"topic": TOPIC}),
    ("suggestions_review", None): RepresentativeCall(
        {"topic": TOPIC, "suggestion_id": _SUGGESTION_ID, "action": "defer", "mode": "dry-run"},
        seed=lambda vault: _seed_suggestion(vault, suggestion_id=_SUGGESTION_ID, status="pending"),
    ),
    ("source_ingest_open", None): RepresentativeCall(
        {"topic": TOPIC, "suggestion_id": _SUGGESTION_ID},
        mutating=True,
        seed=lambda vault: _seed_suggestion(vault, suggestion_id=_SUGGESTION_ID, status="approved"),
    ),
    # No baseline is frozen on the seeded vault, so both surfaces deterministically
    # resolve `blocked` -- read-only, no `mutating`/`volatile` needed.
    ("session_status", None): RepresentativeCall(
        {"topic": TOPIC, "suggestion_id": _SUGGESTION_ID},
        seed=lambda vault: _seed_suggestion(vault, suggestion_id=_SUGGESTION_ID, status="approved"),
    ),
    ("source_ingest_submit", None): RepresentativeCall(
        # No open session exists for this id: both surfaces must reject it
        # identically. A not-found error is just as valid a routing-
        # equivalence proof as a success payload -- same input, same output.
        {"topic": TOPIC, "suggestion_id": "no-such-suggestion", "mode": "dry-run"}
    ),
    ("vault_health", None): RepresentativeCall({"action": "doctor", "topic": TOPIC}),
    ("lint_check", None): RepresentativeCall({"topic": TOPIC}),
    ("notes", None): RepresentativeCall({"action": "drift", "topic": TOPIC}),
    ("notes", "promote"): RepresentativeCall(
        {
            "action": "promote",
            "topic": TOPIC,
            "note_id": _NOTE_ID,
            "target": "gap",
            "question": "Does the seeded note's grounding page actually explain this?",
            "mode": "apply",
        },
        mutating=True,
        seed=lambda vault: _seed_note(vault, note_id=_NOTE_ID, page=_SEEDED_PAGE),
    ),
}

_missing = {(verb, disc) for verb, disc, _lane in _ABSORBED_LANE_PAIRS} - set(_REPRESENTATIVE)
assert not _missing, (
    f"LANE_MEMBERSHIP grew a dispatcher-absorbed verb with no representative "
    f"call registered: {sorted(_missing)}"
)


# ---------------------------------------------------------------------------
# The equivalence proof itself.
# ---------------------------------------------------------------------------


#: Top-level keys a lane call adds that the flat verb structurally cannot.
#: `next_stage` names the rail position that follows, which is a fact about the
#: *lane* -- the flat tool has no lane to project one from, so its absence
#: there is correct rather than a divergence. Equivalence is asserted over the
#: verb's own payload; `test_lane_next.py` owns the block itself.
_LANE_ONLY_KEYS: tuple[str, ...] = ("next_stage",)


def _verb_payload(payload: Any, volatile: tuple[str, ...]) -> Any:
    """The comparable payload with the lane-only keys dropped from the top level.

    Top level only: `session_status` publishes a `next` of its own one level
    down, and every such key belongs to the verb's own data.
    """
    stripped = (
        {key: value for key, value in payload.items() if key not in _LANE_ONLY_KEYS}
        if isinstance(payload, dict)
        else payload
    )
    return _comparable(stripped, volatile)


def _comparable(payload: Any, volatile: tuple[str, ...]) -> Any:
    """The payload minus the keys minted fresh on every call (see `volatile`).

    Recursive, because the values that cannot repeat are not always top level:
    a probe's persisted record carries its own `timestamp` one level down.
    """
    if not volatile:
        return payload
    if isinstance(payload, dict):
        return {
            key: _comparable(value, volatile)
            for key, value in payload.items()
            if key not in volatile
        }
    if isinstance(payload, list):
        return [_comparable(item, volatile) for item in payload]
    return payload


@pytest.mark.parametrize(
    ("verb", "discriminator", "lane"), _ABSORBED_LANE_PAIRS, ids=_ABSORBED_LANE_PAIR_IDS
)
def test_lane_dispatcher_action_matches_the_flat_tool_it_will_replace(
    verb: str,
    discriminator: str | None,
    lane: str,
    vault_config: Path,
    template_vault: Path,
    vault_seed: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del vault_config
    spec = _REPRESENTATIVE[(verb, discriminator)]

    if not spec.mutating:
        if spec.seed is not None:
            spec.seed(template_vault)
        old = payload_of(call_tool(build_verb_server(), verb, dict(spec.kwargs)))
        new = payload_of(
            call_tool(_lane_dispatch_server(lane), lane, _lane_call_kwargs(verb, spec.kwargs))
        )
        assert _verb_payload(new, spec.volatile) == _comparable(old, spec.volatile), (
            f"{lane}(action={verb!r}) must reproduce {verb}()'s payload exactly"
        )
        return

    vault_a = fresh_vault(vault_seed, tmp_path, f"{lane}-{verb}-a")
    vault_b = fresh_vault(vault_seed, tmp_path, f"{lane}-{verb}-b")
    if spec.seed is not None:
        spec.seed(vault_a)
        spec.seed(vault_b)

    configure_default_vault(monkeypatch, tmp_path, f"{lane}-{verb}-a", vault_a)
    old = payload_of(call_tool(build_verb_server(), verb, dict(spec.kwargs)))

    configure_default_vault(monkeypatch, tmp_path, f"{lane}-{verb}-b", vault_b)
    new = payload_of(
        call_tool(_lane_dispatch_server(lane), lane, _lane_call_kwargs(verb, spec.kwargs))
    )

    assert _verb_payload(new, spec.volatile) == _comparable(old, spec.volatile), (
        f"{lane}(action={verb!r}) must reproduce {verb}()'s payload exactly"
    )


# ---------------------------------------------------------------------------
# `home` is the router, not a process lane -- the declaration gives it no
# stage rail and no `LANE_MEMBERSHIP` entries, so its action table cannot be
# generated the way the other five are.
# ---------------------------------------------------------------------------


def test_home_lane_declares_no_lane_stage_memberships() -> None:
    """Declaration-only invariant -- holds independent of the dispatchers.

    Documents *why* the registration must special-case `home`: if this ever
    stops being true, a `LANE_MEMBERSHIP`-driven table would silently become
    generatable for `home` too, and the special case would need removing
    rather than papering over.
    """
    lanes_with_memberships = {
        lane for memberships in LANE_MEMBERSHIP.values() for lane, _stage, _narration in memberships
    }
    assert "home" not in lanes_with_memberships


def test_home_dispatcher_registers_a_tool_without_claiming_a_lane_stage() -> None:
    server = _lane_dispatch_server("home")
    names = {tool.name for tool in list_tools(server)}
    assert "home" in names


# ---------------------------------------------------------------------------
# Action tables are generated from the declaration, never hand-maintained
# (REQ-09c): mutating `LANE_MEMBERSHIP` must change the rendered table.
# ---------------------------------------------------------------------------


def test_tend_action_table_is_derived_from_lane_membership_not_hand_maintained(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import MappingProxyType

    from knotica.core import process_model

    probe_key = ("_equivalence_probe_verb", None)
    probe_membership = frozenset({("tend", "doctor", "a probe verb injected only for this test")})
    mutated = dict(process_model.LANE_MEMBERSHIP)
    mutated[probe_key] = probe_membership
    monkeypatch.setattr(process_model, "LANE_MEMBERSHIP", MappingProxyType(mutated))

    tend_module = importlib.import_module("knotica.mcp_server.tools_dispatch_tend")
    try:
        importlib.reload(tend_module)
        server = build_dispatch_server(tend_module.register_dispatch_tend_tools)
        tools = {tool.name: tool for tool in list_tools(server)}
        rendered = f"{tools['tend'].description or ''} {tools['tend'].inputSchema}"
        assert "_equivalence_probe_verb" in rendered
    finally:
        # Restore the real table under the real declaration -- module reload
        # is process-global state and must not leak into later tests.
        importlib.reload(tend_module)


# ---------------------------------------------------------------------------
# Registration shape: six lanes, and nothing they absorbed.
# ---------------------------------------------------------------------------


def test_server_registers_all_six_lane_dispatchers_and_none_of_the_verbs_they_absorbed() -> None:
    """The lanes are registered, and the verbs they wrap are not.

    The additive phase (lanes alongside the flat surface, 41 registrations) is
    over: the operator-tier verbs are reachable only as lane actions now, so
    the same assertion that pinned the additive count pins the removal instead.
    `test_server_tool_surface.py` carries the ceiling; this one carries the
    membership half — every absorbed verb gone, every lane present.
    """
    names = set(list_tool_names(build_full_server()))
    for lane in ("home", "learn", "answer", "improve", "fill", "tend"):
        assert lane in names, f"lane dispatcher {lane!r} not registered"
    absorbed = {verb for verb, _discriminator, _lane in _ABSORBED_LANE_PAIRS}
    assert not (names & absorbed), (
        f"verb(s) a lane absorbed are still registered flat: {sorted(names & absorbed)}"
    )
    assert len(names) == 21, (
        "the published surface is the 13 Tier-1 conversational tools, the two "
        f"unlaned Tier-2 tools and the six lanes; got {len(names)}: {sorted(names)}"
    )


# ---------------------------------------------------------------------------
# A `str` parameter must not be widened. FastMCP pre-parses a string argument
# as JSON whenever the field's annotation `is not str`
# (`func_metadata.pre_parse_json`), so widening a `str` parameter to
# `str | None` silently arms that pre-parse: a string whose text happens to be
# valid JSON arrives at the verb as a list, dict, bool or None and fails
# validation, while the flat tool accepts it. The equivalence suite above
# missed this for two years' worth of reasons in one: every representative
# call passes plain prose, and the trigger is a property of the *value*, not
# of the routing. So both halves are pinned here -- the structural rule, and
# one value that actually round-trips through it.
# ---------------------------------------------------------------------------


def _all_str_parameters(lane: str) -> dict[str, Any]:
    """``{parameter: annotation}`` for the lane params every verb types ``str``.

    Compared on the *base* type, not the whole annotation: a handler parameter
    carrying schema grounding is ``Annotated[str, Field(...)]``, and pydantic
    still resolves that to ``FieldInfo.annotation is str`` -- so the pre-parse
    rule below is about what the ``Annotated`` wraps, never the wrapper.
    """
    from knotica.mcp_server import tools_dispatch_lane_common as common

    actions = common.lane_actions(lane)
    contributed: dict[str, list[Any]] = {}
    for verb in actions:
        for parameter in common._handler_parameters(verb).values():
            name = common._lane_parameter_name(verb, parameter.name)
            base, _metadata = common._split_annotation(parameter.annotation)
            contributed.setdefault(name, []).append(base)
    signature = common._lane_signature(lane, actions)
    return {
        name: signature.parameters[name].annotation
        for name, bases in contributed.items()
        if name in signature.parameters and set(bases) == {str}
    }


@pytest.mark.parametrize("lane", ["learn", "answer", "improve", "fill", "tend"])
def test_lane_parameters_every_verb_types_str_are_not_widened(lane: str) -> None:
    from knotica.mcp_server import tools_dispatch_lane_common as common

    widened = {
        name: annotation
        for name, annotation in _all_str_parameters(lane).items()
        if common._split_annotation(annotation)[0] is not str
    }
    assert not widened, (
        f"{lane} widened {sorted(widened)} past bare `str`; FastMCP will JSON "
        "pre-parse any of their values that happens to be valid JSON, and the "
        "flat tool -- whose parameter is a plain `str` -- will not"
    )


def test_a_json_shaped_string_argument_survives_the_lane_it_is_passed_through(
    vault_config: Path,
) -> None:
    """`paths_json='["..."]'` must reach `vault_health` intact through `tend`.

    The value is what makes this falsifiable: prose would pass either way.
    `mode="dry-run"` keeps it non-mutating, so no vault state is compared.
    """
    del vault_config
    kwargs = {
        "action": "repair",
        "mode": "dry-run",
        "paths_json": '["notes/one.md", "notes/two.md"]',
    }

    old = payload_of(call_tool(build_verb_server(), "vault_health", dict(kwargs)))
    new = payload_of(
        call_tool(_lane_dispatch_server("tend"), "tend", _lane_call_kwargs("vault_health", kwargs))
    )

    assert _verb_payload(new, ()) == old, (
        "tend(action=vault_health) mangled a JSON-shaped string argument"
    )


def test_a_missing_required_verb_argument_is_a_structured_error_not_a_type_error(
    vault_config: Path,
) -> None:
    """`improve action=loop` without `loop_action` once escaped as a raw Python
    TypeError ("missing 1 required positional argument: 'action'") -- the one
    path on the lane surface that broke the structured-envelope contract. The
    refusal must name the *lane-side* parameter (`loop_action`), because that
    is the name the caller can actually pass."""
    del vault_config

    result = call_tool(
        _lane_dispatch_server("improve"), "improve", {"action": "loop", "topic": "agentic-systems"}
    )

    text = rendered_error_text(result)
    assert "INVALID_ARGUMENT" in text
    assert "loop_action" in text, "the fix must name the lane-side parameter"
    assert "TypeError" not in text and "positional argument" not in text


# ---------------------------------------------------------------------------
# `home` routes with narrations, and a lane says what it discarded
# ---------------------------------------------------------------------------


def test_home_returns_each_action_with_the_narration_and_stage_it_already_knows() -> None:
    """The router's payload must carry what disambiguates two verbs in one lane.

    `home` is the entry point `server.py` points skill-less clients at, and a
    list of bare verb names routes no better than the tool list already did --
    the disambiguating prose, including the **billed** markers, was computed
    for the description and dropped one line before serialization.
    """
    payload = payload_of(call_tool(_lane_dispatch_server("home"), "home", {}))

    lanes = {lane["id"]: lane for lane in payload["lanes"]}
    fill_actions = {action["id"]: action for action in lanes["fill"]["actions"]}
    stages = {stage["id"] for stage in lanes["fill"]["stages"]}

    assert "gapfill_discover" in fill_actions
    discover = fill_actions["gapfill_discover"]
    assert discover["narration"], "every action must carry its narration"
    assert "billed" in discover["narration"], "the billed marker must survive"
    assert discover["stage"] in stages, "an action's stage must name a stage on the lane's rail"


def test_a_lane_argument_the_chosen_action_does_not_take_is_reported_not_dropped(
    vault_config: Path,
) -> None:
    """A lane's call shape is the union of its verbs', so a caller can pass an
    argument the chosen action never sees. Dropping it in silence lets a call
    succeed having ignored an argument the caller believed it passed."""
    del vault_config
    kwargs = {"action": "doctor", "mode": "dry-run"}
    lane_kwargs = _lane_call_kwargs("vault_health", kwargs) | {"quote": "a note-capture argument"}

    payload = payload_of(call_tool(_lane_dispatch_server("tend"), "tend", lane_kwargs))

    assert payload.get("ignored_arguments") == ["quote"]


def test_a_lane_call_that_passes_only_relevant_arguments_carries_no_ignored_note(
    vault_config: Path,
) -> None:
    """The note is absent, not empty -- structural payload equality with the
    flat verb has to hold for every call that passes nothing extra."""
    del vault_config
    kwargs = {"action": "doctor", "mode": "dry-run"}

    payload = payload_of(
        call_tool(_lane_dispatch_server("tend"), "tend", _lane_call_kwargs("vault_health", kwargs))
    )

    assert "ignored_arguments" not in payload


def test_each_lane_publishes_its_action_table_as_a_schema_enum() -> None:
    """The enum is what a model reads *before* it calls.

    Advertised, not enforced: pydantic enforcement would answer an unknown
    action with a raw validation string, losing the structured envelope and the
    `record_rejected_action` signal -- both of which
    `test_lane_action_deprecation.py` pins. So the schema carries the set and
    `_reject` still decides.
    """
    from knotica.mcp_server.tools_dispatch_lane_common import lane_actions

    for lane in ("learn", "answer", "improve", "fill", "tend"):
        schema = tool_schema(_lane_dispatch_server(lane), lane)
        published = schema["properties"]["action"].get("enum")
        assert published is not None, f"{lane} publishes no action enum"
        assert list(lane_actions(lane)) == [
            action for action in published if action in lane_actions(lane)
        ]
        assert set(lane_actions(lane)) <= set(published)


# ---------------------------------------------------------------------------
# The union-merge's schema grounding. A lane parameter is the union of several
# verbs' own parameters, so its published description is only honest when
# those verbs mean the same thing by the name. `_optional` therefore preserves
# the metadata when they agree and drops it when they do not -- both halves
# pinned here, because a silent flip either way is invisible in a schema dump.
# ---------------------------------------------------------------------------


def test_optional_preserves_schema_metadata_when_every_verb_agrees() -> None:
    from typing import Annotated, get_args, get_origin

    from pydantic import Field

    from knotica.mcp_server import tools_dispatch_lane_common as common

    grounded = Annotated[str, Field(description="one meaning")]

    merged = common._optional([grounded, grounded])

    assert get_origin(merged) is Annotated
    base, *metadata = get_args(merged)
    assert base is str, "the bare-`str` pre-parse exception must survive the merge"
    assert [repr(item) for item in metadata] == [repr(get_args(grounded)[1])]


def test_optional_drops_schema_metadata_when_two_verbs_disagree() -> None:
    from typing import Annotated

    from pydantic import Field

    from knotica.mcp_server import tools_dispatch_lane_common as common

    merged = common._optional(
        [
            Annotated[str, Field(description="dry-run|apply")],
            Annotated[str, Field(description="best|latest")],
        ]
    )

    assert merged is str, (
        "disagreeing verbs must degrade to the plain type; publishing one "
        "verb's semantics over another's is worse than publishing none"
    )


def test_optional_keeps_widening_two_differently_typed_parameters() -> None:
    from typing import Annotated

    from pydantic import Field

    from knotica.mcp_server import tools_dispatch_lane_common as common

    merged = common._optional(
        [Annotated[int, Field(description="a count")], Annotated[str, Field(description="a name")]]
    )

    assert merged == (int | str | None)
