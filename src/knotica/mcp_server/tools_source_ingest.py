"""MCP tools ``source_ingest_open`` / ``source_ingest_submit`` -- the
client-driven session surface for ingesting one approved gap-fill suggestion.

Thin adapters over :mod:`knotica.core.source_ingest` (session lifecycle) and
:mod:`knotica.core.loop` (the gate). ``source_ingest_open`` opens or resumes a
private ingest session; the client then writes to it via the additive
``candidate`` argument on ``store_source``/``write_page``. ``source_ingest_submit``
finalizes the session: ``mode="dry-run"`` previews readiness with zero side
effects; ``mode="apply"`` publishes the candidate and synchronously drives the
loop's gate for it (rather than waiting on the async watcher), returning the
verdict -- merged, refused with its reason, or blocked on a missing gate baseline.
A failed evaluation has no verdict to return, so it is an error.

Idempotent, but only over the question it actually answered. A stamped
``gate_outcome`` is replayed when the inputs it was computed from (see
:mod:`knotica.core.gate_inputs`) are all unchanged, and it says so with
``cached: true``. For a reading those are the candidate tree, golden manifest,
baseline and harness; for a refusal by the floors, the candidate tree, the wiki,
the rules and the floors' switch. Move any one of them and the next submit runs
the gate afresh.
Keying the replay on the suggestion id alone, as this once did, meant a rebuilt
candidate measured against a replaced golden set and a corrected baseline still
returned the original verdict quoting the original bar.

``mode=dry-run`` runs its preflight either way: the checks are free, and they
are the caller's only readout of candidate health.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult

from knotica.core import gate_inputs, source_ingest
from knotica.core.arena import heuristic_arena_score
from knotica.core.best_effort import best_effort
from knotica.core.branch_namespaces import quarantine_branch_name
from knotica.core.content_verdict import refused_by_a_floor
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.floors.recorded import VerdictRecord
from knotica.core.gapfill import GATE_VERDICT_MERGED, GATE_VERDICT_REFUSED, suggestions_path
from knotica.core.gapfill_session import SessionStatus, session_status
from knotica.core.lint import lint_vault
from knotica.core.loop import (
    LoopCycleResult,
    LoopRunner,
    build_loop_runner,
    harness_evaluate,
)
from knotica.core.loop_observe import declined_off_default
from knotica.core.loop_state import LoopDecision, read_loop_state
from knotica.core.page import TopicNotFoundError
from knotica.core.principal import Principal
from knotica.core.records import SuggestionRecord, parse_suggestions_jsonl
from knotica.core.vcs import VaultVcs
from knotica.core.verdict_shown import (
    FLOORS_VERDICT_KEY,
    outcome_shown,
    shown,
    verdict_behind,
    verdicts_of,
)
from knotica.evals.harness.scratch import scratch_directory
from knotica.mcp_server import tool_params
from knotica.mcp_server.vault_ctx import resolve_principal, with_resolved_vault
from knotica.store import LocalFSStore, VaultStore

__all__ = ["register_source_ingest_tools"]

ToolResult = CallToolResult

_APPROVED_STATUS = "approved"
_MODES: frozenset[str] = frozenset({"dry-run", "apply"})

_SubmitMode = Annotated[
    str,
    tool_params.grounded(
        "'dry-run' (the default) validates the finished session and writes "
        "nothing; 'apply' submits it.",
        sorted(_MODES),
    ),
]

#: Bounded drain for the synchronous apply-time gate cycle: `poll_once`
#: processes the *oldest unhandled* ``loop/c/*`` tip across every topic, not
#: necessarily the one this call just published, so a handful of unrelated
#: pending candidates may need to clear first. Bounded rather than unbounded
#: so a stuck loop fails loud instead of hanging the tool call.
_MAX_GATE_CYCLES = 20

_OPEN_DESCRIPTION = (
    "Open (or resume) an ingest of ONE approved gap-fill suggestion onto its own "
    "candidate context, so the loop can gate the result before it touches the wiki. "
    "Pass the suggestion_id of an APPROVED suggestion (from `fill "
    "action=suggestions_read` with status=approved). Returns an opaque `candidate` "
    "handle to pass to every `store_source`/`write_page` for this ingest, the "
    "provenance to weave into the "
    "pages, and a resume block listing what is already written (re-open to resume "
    "a partial ingest -- never restart). A source refused as `merge_conflicted` re-opens "
    "on the wiki's newer state: each page in `pages_to_write_again` holds the wiki's text "
    "alone, so write it again with what the source adds before you submit; a path under "
    "`sources/` there is a stored source, never replaced: store yours under another key. Idempotent: "
    "opening twice returns the same handle and the current state. Does NOT ingest -- you then follow the ingest "
    "protocol writing to `candidate`. Read-adjacent: creates the candidate context "
    "only; no wiki page changes on the default branch. Never call this from "
    "detection alone -- only after the user has explicitly confirmed the "
    "suggestion is approved for ingest; an unconfirmed detection routes to "
    "`fill action=suggestions_read` or an offer instead."
)

_SUBMIT_DESCRIPTION = (
    "Finalize an approved-suggestion ingest and hand its candidate to the loop's "
    "gate, which evaluates the wiki WITH the new source and MERGES it only if it "
    "closes the gap without regressing other answers -- otherwise it REFUSES it "
    "(quarantined with a per-question diff, never silently kept). mode=dry-run "
    "checks the candidate is lint-clean, has the source and ≥1 page, and reports "
    "whether the topic has a gate baseline. mode=apply seals the ingest, runs the "
    "gate, and returns the verdict (merged, or refused with its `refusal_reason` and "
    "the top regressed questions). A failed evaluation is an error: the source is kept, "
    "so re-open it and submit again. Idempotent: re-submitting an UNCHANGED gated "
    "candidate replays the prior verdict, flagged `cached: true`; if the candidate, the golden set, "
    "the baseline or the harness moved since, it evaluates afresh. A `floors_failed` refusal is "
    "replayed only while the candidate, the wiki, the floors' rules and the topic's switch "
    "are unchanged. "
    "Requires the vault lock. mode=apply never fires from "
    "detection alone -- only after the user has explicitly confirmed the "
    "ingest; an unconfirmed detection routes to a dry-run preview or an offer "
    "instead."
)

_SESSION_STATUS_DESCRIPTION = (
    "Read ONE approved suggestion's ingest session, classified into exactly one of nine "
    "named states (not_started, waiting_on_client, client_wrote, rework_in_flight, "
    "submitted, merged, refused, blocked, swept) plus who acts next (`next.actor`: you, "
    "claude, system, or none). Read-only and free -- no side effects, no billing, no wiki "
    "commit. Does NOT ingest, submit, or gate anything -- call `source_ingest_open`/ "
    "`source_ingest_submit` to act. Poll this only for the item you are actively watching, "
    "not the whole queue -- `fill action=suggestions_read` already carries the free fields "
    "a queue view needs."
)


def register_source_ingest_tools(mcp: FastMCP) -> None:
    """Register ``source_ingest_open``, ``source_ingest_submit`` and
    ``session_status`` on ``mcp``."""

    @mcp.tool(name="source_ingest_open", description=_OPEN_DESCRIPTION)
    def source_ingest_open(
        topic: tool_params.Topic,
        suggestion_id: tool_params.SuggestionId,
        vault: tool_params.Vault = "",
    ) -> ToolResult:
        return with_resolved_vault(
            vault,
            lambda store, resolved: _open_payload(store, resolved.path, topic, suggestion_id),
        )

    @mcp.tool(name="source_ingest_submit", description=_SUBMIT_DESCRIPTION)
    def source_ingest_submit(
        topic: tool_params.Topic,
        suggestion_id: tool_params.SuggestionId,
        mode: _SubmitMode = "dry-run",
        vault: tool_params.Vault = "",
        principal_kind: tool_params.PrincipalKind = "",
        principal_id: tool_params.PrincipalId = "",
        principal_surface: tool_params.PrincipalSurface = "",
    ) -> ToolResult:
        return with_resolved_vault(
            vault,
            lambda store, resolved: _submit_payload(
                store,
                resolved.path,
                topic,
                suggestion_id,
                mode=mode,
                principal=resolve_principal(principal_kind, principal_id, principal_surface),
            ),
        )

    @mcp.tool(name="session_status", description=_SESSION_STATUS_DESCRIPTION)
    def session_status_tool(
        topic: tool_params.Topic,
        suggestion_id: tool_params.SuggestionId,
        vault: tool_params.Vault = "",
    ) -> ToolResult:
        return with_resolved_vault(
            vault,
            lambda store, resolved: _session_status_payload(
                store, resolved.path, topic, suggestion_id
            ),
        )


# ---------------------------------------------------------------------------
# source_ingest_open
# ---------------------------------------------------------------------------


def _open_payload(
    store: VaultStore, vault_path: Path, topic: str, suggestion_id: str
) -> dict[str, Any]:
    cleaned_topic = _validate_topic(topic)
    handle = source_ingest.open_ingest(
        store,
        vault_path,
        cleaned_topic,
        suggestion_id,
        refresh_as=resolve_principal("", "", ""),  # the tool takes no declaration
    )
    record = _find_suggestion(store, cleaned_topic, suggestion_id)
    prior = record.gate_outcome if record is not None else None
    judged = () if prior is None else verdicts_of(vault_path, cleaned_topic)
    return {
        "topic": cleaned_topic,
        "suggestion_id": suggestion_id,
        "candidate": handle.candidate,
        "state": handle.state,
        "resume": {
            "source_present": handle.resume.source_present,
            "pages_present": list(handle.resume.pages_present),
            "index_synced": handle.resume.index_synced,
            # Non-null only when this open rebuilt the session from a refused
            # candidate's quarantine ref -- the one case where `state:
            # "resumed"` does not mean the branch was simply still there.
            "restored_from": handle.resume.restored_from,
        },
        # Where a source refused for a conflict met the wiki's own change: the wiki's
        # version stands in the copy, and the source's is still to be written over it.
        "pages_to_write_again": list(handle.pages_to_write_again),
        "provenance": dict(handle.provenance),
        # Visible so a client re-opening a REFUSED (still-approved, re-workable)
        # suggestion sees its history instead of treating it as freshly queued
        # (the reward-hacking-adjacent risk of re-ingesting a proven-dilutive
        # source in a loop) -- null before the first gate cycle.
        "prior_gate_outcome": outcome_shown(prior, suggestion_id, judged),
    }


# ---------------------------------------------------------------------------
# source_ingest_submit -- dry-run / apply
# ---------------------------------------------------------------------------


def _submit_payload(
    store: VaultStore,
    vault_path: Path,
    topic: str,
    suggestion_id: str,
    *,
    mode: str,
    principal: Principal,
) -> dict[str, Any]:
    cleaned_topic = _validate_topic(topic)
    cleaned_mode = _validate_mode(mode)
    record = _require_suggestion(store, cleaned_topic, suggestion_id)
    replay = _replayable_verdict(store, vault_path, cleaned_topic, suggestion_id, record)
    if replay is not None and cleaned_mode == "apply":
        return replay
    if cleaned_mode == "dry-run":
        # The preflight runs even when a verdict is replayable. It is free, it is
        # the caller's only readout of candidate health, and short-circuiting it
        # made a stale replay indistinguishable from a fresh dry-run -- the
        # missing `lint_clean`/`source_present`/`would_evaluate` block was the
        # only visible symptom of the cache bug at the time it was reported.
        preflight = _dry_run_payload(store, vault_path, cleaned_topic, suggestion_id, record)
        return preflight if replay is None else {**replay, **preflight, "cached": True}
    return _apply_payload(store, vault_path, cleaned_topic, suggestion_id, principal=principal)


def _replayable_verdict(
    store: VaultStore,
    vault_path: Path,
    topic: str,
    suggestion_id: str,
    record: SuggestionRecord,
) -> dict[str, Any] | None:
    """The stamped verdict, but only while it still answers the same question.

    A ``gate_outcome`` used to be replayed on the strength of the suggestion id
    alone, which is not one of the things a verdict depends on. This compares
    the fingerprint the gate stamped (:mod:`knotica.core.gate_inputs`) against
    the inputs as they stand now, and returns ``None`` -- meaning *evaluate* --
    the moment any of them moved, or whenever the record predates the
    fingerprint and so cannot be shown to still apply.

    **Only a refusal is re-openable.** A ``merged`` verdict is terminal: the
    work is already on the default branch, the suggestion has advanced to
    ``ingested``, and no candidate ref survives to compare against or to
    re-gate. Expiring one would not produce a fresh measurement -- it would
    reach ``open_ingest`` and fail ``SUGGESTION_NOT_APPROVED`` on a suggestion
    whose ingest genuinely finished. A refusal is the opposite in every
    respect: it deliberately leaves the suggestion ``approved``, keeps the work
    on a quarantine ref, and exists precisely to be reworked.
    """
    if record.gate_outcome is None:
        return None
    cache_key = _key_it_still_answers(store, vault_path, topic, suggestion_id, record.gate_outcome)
    if cache_key is None:
        return None
    judged = verdict_behind(record.gate_outcome, suggestion_id, verdicts_of(vault_path, topic))
    payload = _verdict_envelope("apply", topic, suggestion_id, record, judged)
    # Named, not merely implied by identical numbers: a replay and a fresh
    # evaluation were previously the same bytes on the wire.
    payload["cached"] = True
    payload["cache_key"] = cache_key
    return payload


def _key_it_still_answers(
    store: VaultStore,
    vault_path: Path,
    topic: str,
    suggestion_id: str,
    stamped: dict[str, object],
) -> dict[str, Any] | None:
    """The inputs as they stand now, if ``stamped`` still answers them; ``None`` to evaluate.

    A refusal by the floors is a function of other inputs than one by reading.
    """
    vcs = VaultVcs(vault_path)
    ref = _ref_that_holds_the_work(vcs, topic, suggestion_id)
    if stamped.get(gate_inputs.REFUSAL_REASON_KEY) == "floors_failed":
        floors = None if ref is None else gate_inputs.capture_floor_inputs(vcs, topic, ref)
        recorded_floors = gate_inputs.floor_inputs_from_record(stamped)
        if floors is None or recorded_floors != floors:
            return None
        return floors.to_dict()
    current = _current_gate_inputs(store, vcs, topic, ref)
    if stamped.get("verdict") == GATE_VERDICT_REFUSED:
        recorded = gate_inputs.from_record(stamped)
        if recorded is None or recorded.diff(current):
            return None
    return current.to_dict()


def _ref_that_holds_the_work(vcs: VaultVcs, topic: str, suggestion_id: str) -> str | None:
    """The branch that holds this suggestion's work now, ``None`` when none does.

    The private WIP branch while an ingest is open, else the quarantine ref a
    refusal left behind. Resolving the quarantine ref is what lets an untouched
    refused candidate compare equal and replay, while the first rework of it
    does not.
    """
    refs = (
        source_ingest.wip_branch_name(topic, suggestion_id),
        quarantine_branch_name(topic, suggestion_id),
    )
    return next((ref for ref in refs if vcs.branch_exists(ref)), None)


def _current_gate_inputs(
    store: VaultStore, vcs: VaultVcs, topic: str, ref: str | None
) -> gate_inputs.GateInputs:
    """Fingerprint the gate inputs as a submit right now would find them.

    ``ref`` is the branch that holds the candidate's work.
    """
    tree: str | None = None
    if ref is not None:
        with best_effort():
            tree = vcs.ref_sha(f"{ref}^{{tree}}")
    state = read_loop_state(store, topic)
    return gate_inputs.capture(
        store,
        topic,
        candidate_tree_sha=tree,
        baseline_scalar=state.baseline_scalar if state is not None else None,
    )


def _dry_run_payload(
    store: VaultStore,
    vault_path: Path,
    topic: str,
    suggestion_id: str,
    record: SuggestionRecord,
) -> dict[str, Any]:
    _require_approved(suggestion_id, record)
    wip_branch = source_ingest.wip_branch_name(topic, suggestion_id)
    vcs = VaultVcs(vault_path)
    if vcs.branch_exists(wip_branch):
        # Resuming an already-open session is side-effect-free (open_ingest
        # only creates a worktree on the *first* call, when the branch does
        # not yet exist) -- safe to call here despite the "no side effects"
        # contract.
        handle = source_ingest.open_ingest(store, vault_path, topic, suggestion_id)
        worktree = source_ingest.worktree_path_for(vault_path, topic, suggestion_id)
        lint_clean = not lint_vault(LocalFSStore(worktree), topic)
        candidate = handle.candidate
        held_at: str | None = wip_branch
        source_present = handle.resume.source_present
        pages_present = list(handle.resume.pages_present)
    else:
        candidate = wip_branch
        # A refused candidate has no WIP branch but is not empty -- its work sits
        # on the quarantine ref that a re-open would resume from. Read it without
        # creating the worktree, so this stays genuinely side-effect-free.
        preview = source_ingest.preview_resume(vault_path, topic, suggestion_id)
        source_present = preview.source_present if preview is not None else False
        pages_present = list(preview.pages_present) if preview is not None else []
        held_at = preview.restored_from if preview is not None else None
        lint_clean = (
            not lint_vault(store, topic)
            if held_at is None
            else _lints_clean_at(vcs, held_at, topic)
        )
    gate_eligible, gate_eligible_reason = _gate_eligibility(store, topic)
    ready = source_present and bool(pages_present) and gate_eligible
    return {
        "mode": "dry-run",
        "topic": topic,
        "suggestion_id": suggestion_id,
        "candidate": candidate,
        # `lint_vault` -- the same checker `lint_check` and `vault_health
        # action=lint` run. This used to call `okf.check.check_vault`, an
        # entirely different rule set (OKF export compatibility), so a candidate
        # could report `lint_clean: true` while carrying violations the vault's
        # own linter would flag, and the two surfaces disagreed by construction.
        "lint_clean": lint_clean,
        "source_present": source_present,
        "pages_present": pages_present,
        "gate_eligible": gate_eligible,
        "gate_eligible_reason": gate_eligible_reason,
        "would_evaluate": ready
        and held_at is not None
        and not _stopped_by_its_verdict(vcs, topic, held_at),
    }


def _lints_clean_at(vcs: VaultVcs, ref: str, topic: str) -> bool:
    """Whether the topic lints clean as ``ref`` holds it, read in a clone that is thrown away."""
    with scratch_directory("knotica-preview-") as scratch:
        clone = vcs.clone_to(scratch / "vault", vcs.ref_sha(ref))
        return not lint_vault(LocalFSStore(clone.root), topic)


def _stopped_by_its_verdict(vcs: VaultVcs, topic: str, ref: str) -> bool:
    """Whether the verdict on record for ``ref`` stops it at the gate before any evaluation."""
    try:
        return refused_by_a_floor(vcs, topic, vcs.ref_sha(ref))
    except KnoticaError as error:
        if error.code is not ErrorCode.RECORD_UNREADABLE:
            raise
        # The gate goes no further either, and says there which record to restore.
        return True


def _apply_payload(
    store: VaultStore,
    vault_path: Path,
    topic: str,
    suggestion_id: str,
    *,
    principal: Principal,
) -> dict[str, Any]:
    handle = source_ingest.open_ingest(store, vault_path, topic, suggestion_id)
    if not (handle.resume.source_present and handle.resume.pages_present):
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            f"source_ingest_submit failed because no source/pages exist on the "
            f"candidate for suggestion {suggestion_id!r}.",
            fix="Run `fill action=source_ingest_open`, then `store_source` and "
            "`write_page` with candidate=<handle> first.",
        )
    gate_eligible, gate_eligible_reason = _gate_eligibility(store, topic)
    if not gate_eligible:
        return {
            "mode": "apply",
            "verdict": "blocked",
            "topic": topic,
            "suggestion_id": suggestion_id,
            "candidate": handle.candidate,
            "reason": gate_eligible_reason,
        }
    published = source_ingest.publish_ingest(handle)
    ended = _run_gate(store, vault_path, topic, published, principal=principal)
    # A source's pass decides nothing when the baseline was cleared since it was asked for, and it
    # then answers the floors' verdict it recorded; or when another pass had ended the source.
    if ended.decision is LoopDecision.none and ended.floors_verdict is not None:
        raise KnoticaError(
            ErrorCode.GIT_ERROR,
            f"source_ingest_submit published {published!r}, but nothing was evaluated: "
            f"{ended.message}.",
            fix="Freeze a baseline (`improve action=loop loop_action=set_baseline`). The source "
            "stays published, and the next loop tick evaluates it.",
        )
    if ended.decision is LoopDecision.none:
        raise KnoticaError(
            ErrorCode.GIT_ERROR,
            f"source_ingest_submit failed because {ended.message}.",
            fix="Read what that pass decided with `fill action=suggestions_read`. A source "
            "published again since then waits for the next loop tick.",
        )
    record = _require_suggestion(store, topic, suggestion_id)
    if not _is_the_verdict_of(ended, record.gate_outcome):
        raise KnoticaError(
            ErrorCode.GIT_ERROR,
            f"source_ingest_submit failed because the gate processed {published!r} "
            f"without producing a verdict: {ended.message}.",
            fix="The source is kept with every commit. Clear the cause (`knotica tend doctor` "
            "shows the loop state), re-open the source with `fill action=source_ingest_open`, "
            "and submit it again: it is evaluated afresh.",
        )
    return _verdict_envelope("apply", topic, suggestion_id, record, ended.floors_verdict)


def _is_the_verdict_of(ended: LoopCycleResult, stamped: dict[str, object] | None) -> bool:
    """Whether ``stamped`` is the verdict the pass ``ended`` reached on its source.

    A failed evaluation reached none, though its ending is stamped. An outcome that disagrees
    with the pass is an earlier submission's: the pass stamped nothing.
    """
    if stamped is None or stamped.get(gate_inputs.REFUSAL_REASON_KEY) == "evaluation_failed":
        return False
    merged = ended.decision is LoopDecision.pass_
    verdict = GATE_VERDICT_MERGED if merged else GATE_VERDICT_REFUSED
    return stamped.get("verdict") == verdict and stamped.get("scalar") == ended.scalar


def _run_gate(
    store: VaultStore,
    vault_path: Path,
    topic: str,
    target_branch: str,
    *,
    principal: Principal,
) -> LoopCycleResult:
    """Drive the loop's gate synchronously until ``target_branch`` is processed; that pass's result.

    ``principal`` is who submitted the ingest: the runner holds it, and the eval
    commit the pass fetches home carries it.
    """
    runner = build_loop_runner(
        vault_path,
        topic,
        evaluate=harness_evaluate,
        store=store,
        arena_enabled=True,
        arena_score=heuristic_arena_score,
        # Pass this module's own ``LoopRunner`` binding so a test that substitutes it
        # still intercepts construction routed through the shared factory.
        runner_cls=LoopRunner,
        principal=principal,
    )
    for _ in range(_MAX_GATE_CYCLES):
        result = runner.poll_once()
        if result.branch == target_branch:
            return result
        # A pass that took a candidate up and found it ended by another names it: the queue
        # goes on. Only a pass with nothing to take up names none.
        if result.branch is None:
            break
    # A pass off the default branch declines at its entry; its own reason is the cause.
    off_default = declined_off_default(runner)
    if off_default is not None:
        raise KnoticaError(
            ErrorCode.GIT_ERROR,
            f"source_ingest_submit published {target_branch!r}, but the gate did not run: "
            f"{off_default.message}.",
            fix="Check out the vault's default branch. The candidate stays published, and the "
            "next loop tick there judges it.",
        )
    raise KnoticaError(
        ErrorCode.GIT_ERROR,
        f"source_ingest_submit failed because the gate never picked up "
        f"{target_branch!r} within {_MAX_GATE_CYCLES} cycles.",
        fix="Run `knotica tend doctor` to inspect the loop state, or re-run "
        "`fill action=source_ingest_submit` with mode=apply.",
    )


def _verdict_envelope(
    mode: str,
    topic: str,
    suggestion_id: str,
    record: SuggestionRecord,
    judged: VerdictRecord | None,
) -> dict[str, Any]:
    """Translate a stamped ``gate_outcome`` into the D2 wire verdict envelope.

    ``judged`` is the floors' verdict behind it, ``None`` when no floor judged.
    """
    outcome = record.gate_outcome or {}
    verdict = outcome.get("verdict")
    payload: dict[str, Any] = {
        "mode": mode,
        "verdict": verdict,
        "topic": topic,
        "suggestion_id": suggestion_id,
        "scalar": outcome.get("scalar"),
        "baseline_scalar": outcome.get("baseline_scalar"),
        # ``None`` when merged, and for a refusal stamped before reasons were.
        gate_inputs.REFUSAL_REASON_KEY: outcome.get(gate_inputs.REFUSAL_REASON_KEY),
        FLOORS_VERDICT_KEY: shown(judged),
        "suggestion_status": record.status,
    }
    if verdict == GATE_VERDICT_MERGED:
        payload["merged_ref"] = outcome.get("ref")
        payload["ingested_at"] = record.ingested_at
        payload["committed"] = True
    elif verdict == GATE_VERDICT_REFUSED:
        diff_summary = outcome.get("reason")
        regressed_questions = outcome.get("regressed_questions") or []
        payload["refused_ref"] = outcome.get("ref")
        payload["diff_summary"] = diff_summary
        payload["regressed_questions"] = regressed_questions
        # Decision-envelope (additive): the same data, nested under the
        # uniform ``diff`` shape shared with the other gates' previews.
        payload["diff"] = {
            "diff_summary": diff_summary,
            "regressed_questions": regressed_questions,
        }
    return payload


# ---------------------------------------------------------------------------
# session_status
# ---------------------------------------------------------------------------


def _session_status_payload(
    store: VaultStore, vault_path: Path, topic: str, suggestion_id: str
) -> dict[str, Any]:
    cleaned_topic = _validate_topic(topic)
    status = session_status(store, vault_path, cleaned_topic, suggestion_id)
    return _session_status_envelope(status, cleaned_topic)


def _session_status_envelope(status: SessionStatus, topic: str) -> dict[str, Any]:
    """Translate :class:`~knotica.core.gapfill_session.SessionStatus` to the
    wire shape."""
    return {
        "topic": topic,
        "suggestion_id": status.suggestion_id,
        "stage": status.stage,
        "stage_index": status.stage_index,
        "state": status.state,
        "source_present": status.source_present,
        "pages_present": list(status.pages_present),
        "index_synced": status.index_synced,
        "gate_eligible": status.gate_eligible,
        "gate_eligible_reason": status.gate_eligible_reason,
        "restored_from": status.restored_from,
        "gate_outcome": status.gate_outcome,
        "next": {"actor": status.next.actor, "do": status.next.do},
    }


# ---------------------------------------------------------------------------
# Shared reading + validation helpers
# ---------------------------------------------------------------------------


def _gate_eligibility(store: VaultStore, topic: str) -> tuple[bool, str]:
    """Whether ``topic`` has a frozen gate baseline -- no evaluation run."""
    state = read_loop_state(store, topic)
    if state is None or state.baseline_scalar is None:
        return False, f"no baseline frozen for topic {topic!r}; call loop_set_baseline first."
    return True, ""


def _find_suggestion(store: VaultStore, topic: str, suggestion_id: str) -> SuggestionRecord | None:
    """Look up one suggestion by id, any status (``None`` when absent)."""
    path = suggestions_path(topic)
    if not store.exists(path):
        return None
    records = parse_suggestions_jsonl(store.read_text(path))
    return next((r for r in records if r.suggestion_id == suggestion_id), None)


def _require_suggestion(store: VaultStore, topic: str, suggestion_id: str) -> SuggestionRecord:
    record = _find_suggestion(store, topic, suggestion_id)
    if record is None:
        raise KnoticaError(
            ErrorCode.SUGGESTION_NOT_FOUND,
            f"source_ingest_submit failed because no suggestion {suggestion_id!r} "
            f"exists in topic {topic!r}.",
        )
    return record


def _require_approved(suggestion_id: str, record: SuggestionRecord) -> None:
    if record.status != _APPROVED_STATUS:
        raise KnoticaError(
            ErrorCode.SUGGESTION_NOT_APPROVED,
            f"source_ingest_submit failed because suggestion {suggestion_id!r} is "
            f"{record.status!r}, not {_APPROVED_STATUS!r}.",
        )


def _validate_topic(topic: str) -> str:
    cleaned = topic.strip().strip("/")
    if not cleaned or "/" in cleaned:
        raise TopicNotFoundError(topic or "(empty)")
    return cleaned


def _validate_mode(mode: str) -> str:
    cleaned = mode.strip().lower().replace("_", "-")
    if cleaned not in _MODES:
        raise KnoticaError(
            ErrorCode.INVALID_ARGUMENT,
            f"mode must be 'dry-run' or 'apply', got {mode!r}",
            fix="Pass mode='dry-run' to preview or mode='apply' to submit.",
        )
    return cleaned
