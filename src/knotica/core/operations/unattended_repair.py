"""The repair of unattended writes: a preview for anyone, an apply for a person.

:func:`preview` reads one vault into :class:`~knotica.core.repair_plan.RepairFacts`, takes the
plan :func:`~knotica.core.repair_plan.plan_of` gives them and answers it rendered. It writes
nothing and takes no lock, so it answers a caller of any principal kind.

:func:`apply` is a person's. It refuses anyone else before reading anything, then takes the
vault's mutation span, reads the facts again and computes the plan again: the plan's id binds
the confirm to the plan that was shown, so a vault that moved since is refused with nothing
done. The actions are made in the plan's order, each its own act recorded as the person's and
each all or nothing; the first that fails stops the apply, leaving those made as made.

The module opens no transaction of its own: every write is one of the existing person-only
operations (the switch, the band's adoption, the baseline policy), so the band, the baseline
and the policy come back only by the acts that set them.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path, PurePath
from typing import Any, cast

from knotica.core.autonomy import Acting, On, read_switches
from knotica.core.band import Band
from knotica.core.errors import ErrorCode, KnoticaError, ok
from knotica.core.loop_heartbeat import read_runner_liveness
from knotica.core.loop_state import (
    LoopState,
    empty_loop_state,
    loop_state_path,
    write_baseline_policy,
)
from knotica.core.operations.adopt_band import adopt_band
from knotica.core.operations.switch_autonomy import switch_autonomy
from knotica.core.principal import Principal
from knotica.core.records import NoiseMeasurement
from knotica.core.repair_plan import (
    Action,
    Bundle,
    Plan,
    ReferenceBand,
    ReferenceInstrument,
    RepairFacts,
    RestoreBand,
    RestorePolicy,
    Scenario,
    Standing,
    SwitchOff,
    TopicRepair,
    WorkTree,
    plan_of,
    render_plan,
)
from knotica.core.topics import topic_directories
from knotica.core.transaction import vault_mutation_span
from knotica.core.unattended_facts import (
    Reference,
    VaultHistoryFacts,
    instrument_drift,
    tip_run,
)
from knotica.core.unattended_read import HistoryUnavailable, read_vault_history
from knotica.core.vault_layout import NOISE_RECORDS_FOLDER
from knotica.core.vcs import GitError, VaultVcs
from knotica.evals.golden import golden_manifest_path
from knotica.store import VaultStore

__all__ = ["apply", "preview"]

#: What a git read turns into a refusal to plan: a record git or the system could not give.
_READ_FAILURES: tuple[type[BaseException], ...] = (
    OSError,
    GitError,
    UnicodeError,
    ValueError,
    subprocess.TimeoutExpired,
)

#: Where a bundle goes, under the vault's git directory (never its work tree).
_BUNDLES_FOLDER = "knotica/bundles"
#: Stands in for the bundle's time in a preview: the name is made when the apply makes it.
_TIME_PENDING = "<UTC time>"


# --- the preview ------------------------------------------------------------------------------


def preview(store: VaultStore, vault_root: str | PurePath) -> dict[str, Any]:
    """The plan for ``vault_root`` as it stands, rendered; writes nothing, takes no lock.

    Returns:
        ``{scenario, plan_id, commits, actions, left}`` and, when an action writes a bundle,
        ``bundle``: where it would be written (its name carries the time it is made at).

    Raises:
        KnoticaError: ``GIT_ERROR`` when the vault's history or records cannot be read,
            ``RECORD_UNREADABLE`` when a topic's loop state cannot be.
    """
    root = Path(vault_root)
    plan = plan_of(_read_facts(store, root))
    answer = render_plan(plan)
    bundle = next((action for action in plan.actions if isinstance(action, Bundle)), None)
    if bundle is not None:
        answer["bundle"] = str(_bundle_place(VaultVcs(root).git_dir(), bundle, _TIME_PENDING))
    return ok(answer)


def _bundle_place(git_dir: Path, bundle: Bundle, stamp: str) -> Path:
    return git_dir / _BUNDLES_FOLDER / f"{stamp}-{bundle.head}-{bundle.base}.bundle"


# --- the apply ----------------------------------------------------------------------------------


def apply(
    store: VaultStore,
    vault_root: str | PurePath,
    *,
    plan_id: str,
    principal: Principal,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Make the actions of the plan ``plan_id`` names, as ``principal``, a person.

    Args:
        store: The vault storage backend.
        vault_root: The already-resolved vault root.
        plan_id: The id of the plan a person was shown.
        principal: Who confirms; refused unless of kind ``human``, before anything is read.
        now: When a restored band is put into use (the wall clock when not given).

    Returns:
        ``{scenario, plan_id, done}``: ``done`` the actions made, in order. When an action fails
        the answer is that error's envelope with the same three fields beside it.

    Raises:
        KnoticaError: ``ACCESS_DENIED`` for a principal that is not a person;
            ``INVALID_ARGUMENT`` when the vault no longer gives ``plan_id`` (nothing was done)
            or the plan's actions are not applied by this build.
    """
    _require_a_person(principal)
    root = Path(vault_root)
    stamp = now if now is not None else datetime.now(UTC)
    with vault_mutation_span(root, acting=Acting(principal, "")):
        plan = plan_of(_read_facts(store, root))
        if plan.plan_id != plan_id:
            raise _vault_moved(plan_id)
        if plan.scenario in _NOT_APPLIED:
            raise _not_applied(plan.scenario)
        return _make_in_order(plan, store, root, principal, stamp)


def _make_in_order(
    plan: Plan, store: VaultStore, root: Path, principal: Principal, now: datetime
) -> dict[str, Any]:
    made: list[Action] = []
    for action in plan.actions:
        try:
            _make(action, store, root, principal, now)
        except KnoticaError as failure:
            return {**failure.envelope(), **_answer(plan, made)}
        made.append(action)
    return ok(_answer(plan, made))


def _answer(plan: Plan, made: Sequence[Action]) -> dict[str, Any]:
    """The plan's id and the first ``len(made)`` of its actions, rendered: those made."""
    actions: list[Any] = render_plan(plan)["actions"]  # type: ignore[assignment]
    return {"scenario": plan.scenario.value, "plan_id": plan.plan_id, "done": actions[: len(made)]}


def _make(
    action: Action, store: VaultStore, root: Path, principal: Principal, now: datetime
) -> None:
    match action:
        case SwitchOff(topic=topic):
            switch_autonomy(store, root, topic=topic, state="off", principal=principal)
        case RestoreBand():
            _restore_band(action, store, root, principal, now)
        case RestorePolicy(topic=topic, policy=policy):
            write_baseline_policy(store, root, topic, policy, principal)
        case _:
            raise AssertionError(f"{action.kind.value} has no handler in this build")


def _restore_band(
    action: RestoreBand, store: VaultStore, root: Path, principal: Principal, now: datetime
) -> None:
    """Put the reference's band back through the band's own operation, whose refusal is raised."""
    band = action.band
    answer = adopt_band(
        store,
        root,
        topic=action.topic,
        ids=band.measurement_ids,
        baseline_from=action.baseline_from,
        multiples={"better": band.better, "worse": band.worse, "alarm": band.alarm},
        principal=principal,
        now=now,
    )
    if "error" in answer:
        body = cast("Mapping[str, Any]", answer["error"])
        raise KnoticaError(ErrorCode(body["code"]), body["message"], fix=body.get("fix"))


def _require_a_person(principal: Principal) -> None:
    if principal.kind != "human":
        raise KnoticaError(
            ErrorCode.ACCESS_DENIED,
            f"Applying the repair was refused because a principal of kind {principal.kind} may"
            " not make it; nothing was read or written.",
            fix="Applying the repair is a person's act: ask the person who owns this vault.",
        )


#: The scenarios whose actions this build does not make yet; the one line that lists them.
_NOT_APPLIED = frozenset({Scenario.UNDO, Scenario.REVERT})


def _not_applied(scenario: Scenario) -> KnoticaError:
    return KnoticaError(
        ErrorCode.INVALID_ARGUMENT,
        f"Applying the repair was refused because a plan of scenario {scenario.value} is applied"
        " from the next step of the repair's build; nothing was done.",
        fix="Preview the plan and keep it: this build applies the other scenarios.",
    )


def _vault_moved(plan_id: str) -> KnoticaError:
    return KnoticaError(
        ErrorCode.INVALID_ARGUMENT,
        f"Applying the repair was refused because the vault no longer gives the plan {plan_id[:12]}"
        " (it moved since the preview); nothing was done.",
        fix="Preview the plan again, read it, and apply the plan it now gives.",
    )


# --- the facts ------------------------------------------------------------------------------------


def _read_facts(store: VaultStore, root: Path) -> RepairFacts:
    """Everything the plan reads, from the default branch and the work tree; nothing is written.

    The instrument is read from the branch's blobs (the tip and the tip run's base), not from the
    work tree, so a checked-out work branch cannot change what the plan sees.
    """
    vcs = VaultVcs(root)
    names = topic_directories(store)
    try:
        default = vcs.default_branch()
        head = vcs.ref_sha(default)
        history = read_vault_history(vcs, names)
        if isinstance(history, HistoryUnavailable):
            raise _unreadable(history.reason)
        run = tip_run(history)
        switches = read_switches(vcs, default, names)
        at_head = _standings(vcs, default, history, names)
        at_base = _standings(vcs, run.base, history, names) if run else {}
        work_tree = _work_tree(vcs)
    except _READ_FAILURES as failure:
        raise _unreadable(f"{type(failure).__name__}: {failure}") from failure
    topics = {
        name: TopicRepair(
            switched_on=isinstance(switches[name], On),
            runner_alive=bool(read_runner_liveness(root, name)["alive"]),
            at_head=at_head[name],
            at_base=at_base.get(name),
            reference=_reference(history, name),
        )
        for name in names
    }
    return RepairFacts(head, history, work_tree, topics)


def _unreadable(reason: str) -> KnoticaError:
    return KnoticaError(
        ErrorCode.GIT_ERROR,
        f"Preparing the repair failed because the vault's history could not be read ({reason});"
        " nothing was written.",
    )


def _work_tree(vcs: VaultVcs) -> WorkTree:
    if vcs.is_merge_in_progress():
        return WorkTree.MERGING
    if any(entry["tracked"] for entry in vcs.list_dirty_entries()):
        return WorkTree.DIRTY_TRACKED
    return WorkTree.CLEAN


def _reference(history: VaultHistoryFacts, topic: str) -> ReferenceInstrument | None:
    """What the topic's reference loop state holds of the instrument; none without a reference."""
    reading = history.topic(topic).reference
    if not isinstance(reading, Reference):
        return None
    state = reading.state or empty_loop_state(topic)
    band = state.band
    return ReferenceInstrument(
        None
        if band is None
        else ReferenceBand(
            band.measurement_ids, band.multiples.better, band.multiples.worse, band.multiples.alarm
        ),
        state.baseline_runs,
        state.baseline_policy,
    )


def _reference_band(history: VaultHistoryFacts, topic: str) -> Band | None:
    reading = history.topic(topic).reference
    return reading.state.band if isinstance(reading, Reference) and reading.state else None


def _standings(
    vcs: VaultVcs, ref: str, history: VaultHistoryFacts, topics: Sequence[str]
) -> dict[str, Standing]:
    """Each topic's instrument at ``ref``, from one batched read of the blobs it needs."""
    bands = {topic: _reference_band(history, topic) for topic in topics}
    wanted = {topic: _paths_read(topic, bands[topic]) for topic in topics}
    answers = iter(vcs.read_blobs_at([(ref, path) for paths in wanted.values() for path in paths]))
    return {
        topic: _standing(history, topic, bands[topic], [next(answers) for _ in wanted[topic]])
        for topic in topics
    }


def _paths_read(topic: str, band: Band | None) -> list[str]:
    """The loop state, and for a topic whose reference holds a band the golden set's manifest
    and each measurement record the band names."""
    paths = [loop_state_path(topic)]
    if band is not None:
        paths += [golden_manifest_path(topic)]
        paths += [f"{topic}/{NOISE_RECORDS_FOLDER}/{each}.json" for each in band.measurement_ids]
    return paths


def _standing(
    history: VaultHistoryFacts, topic: str, band: Band | None, texts: Sequence[str | None]
) -> Standing:
    drift = instrument_drift(history, topic, _loop_state(topic, texts[0]))
    if band is None:
        return Standing(drift)
    manifest, *records = texts[1:]
    return Standing(
        drift,
        records_present=all(
            _is_record(topic, each, text)
            for each, text in zip(band.measurement_ids, records, strict=True)
        ),
        golden_matches=_manifest_sha(manifest) == band.golden_manifest_sha,
    )


def _loop_state(topic: str, text: str | None) -> LoopState | None:
    if text is None:
        return None
    try:
        return LoopState.model_validate_json(text)
    except ValueError as invalid:
        path = loop_state_path(topic)
        raise KnoticaError(
            ErrorCode.RECORD_UNREADABLE,
            f"Preparing the repair failed because {path} cannot be read ({invalid}); nothing was"
            " written.",
            fix=f"Restore {path} from the vault's history, or remove it by hand, then preview again.",
        ) from invalid


def _is_record(topic: str, measurement_id: str, text: str | None) -> bool:
    """Whether ``text`` is the measurement ``measurement_id`` of ``topic``, as the band's adoption reads it."""
    if text is None:
        return False
    try:
        record = NoiseMeasurement.from_json(text)
    except ValueError:
        return False
    return (record.measurement_id, record.topic) == (measurement_id, topic)


def _manifest_sha(text: str | None) -> str | None:
    """The golden set's digest a manifest's text gives; none for an absent or malformed one."""
    if text is None:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        return None
    sha = data.get("sha256") if isinstance(data, dict) else None
    return sha if isinstance(sha, str) else None
