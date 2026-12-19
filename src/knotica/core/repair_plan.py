"""The repair plan: what to do about unattended writes, chosen by a table that is data.

Everything here is pure. A reader (a later module) turns a vault into :class:`RepairFacts`;
:func:`plan_of` takes the first scenario of :data:`SCENARIO_RULES` whose condition holds and
expands the actions :data:`ACTIONS_BY_SCENARIO` lists for it into a :class:`Plan`, an immutable
value. The plan is never stored: its ``plan_id`` is the SHA-256 of the canonical rendering of the
head, the upstream, the scenario and the actions, so an apply that computes the plan again under
the lock and gets another id knows the vault moved since the preview.

The table is checked when this module is imported: every scenario once, ``nothing`` last, the
actions table keyed by exactly the scenarios and naming only known kinds, an expansion for each
kind. A table that leaves a scenario out, or names an action that does not exist, does not import.

What the plan never plans is as much its content as what it does: a golden set or a canary folder
that changed is only ever :class:`Left` (with the person's own act that remedies it), and so is a
band that cannot be restored from its own records.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from enum import StrEnum
from functools import cached_property
from types import MappingProxyType
from typing import Any, ClassVar, Literal

from knotica.core.unattended_facts import (
    Attended,
    CanaryDrift,
    GoldenSetDrift,
    InstrumentDrift,
    LoopStateDrift,
    TipRun,
    Unattended,
    UnpushedCommit,
    Unattributed,
    Upstream,
    UpstreamReading,
    VaultHistoryFacts,
    flagged_by_topic,
    tip_run,
)

__all__ = [
    "ACTIONS_BY_SCENARIO",
    "SCENARIO_RULES",
    "Action",
    "ActionKind",
    "Bundle",
    "Left",
    "LeftKind",
    "MoveBranch",
    "Plan",
    "PlannedCommit",
    "ReferenceBand",
    "ReferenceInstrument",
    "RepairFacts",
    "RestoreBand",
    "RestorePolicy",
    "Revert",
    "Scenario",
    "Standing",
    "SwitchOff",
    "TopicRepair",
    "WorkTree",
    "plan_id",
    "plan_of",
    "render_plan",
]

type Policy = Literal["latest", "best"]
type BaselineFrom = Literal["keep", "mean"]

_REPAIR_COMMAND = "knotica tend doctor repair"
_FREEZE_COMMAND = "knotica improve freeze"
_LOOP_COMMAND = "knotica improve loop"
_MEAN_RUNS_ABOVE = 1


class Scenario(StrEnum):
    """What the vault's history asks for; closed, and chosen first-match by the rules table."""

    BLOCKED_DIRTY = "blocked_dirty"
    BLOCKED_RUNNER = "blocked_runner"
    UNDO = "undo"
    REVERT = "revert"
    RESTORE = "restore"
    NOTHING = "nothing"


class ActionKind(StrEnum):
    """The acts a plan can make, each a person's."""

    SWITCH_OFF = "switch_off"
    BUNDLE = "bundle"
    MOVE_BRANCH = "move_branch"
    REVERT = "revert"
    RESTORE_BAND = "restore_band"
    RESTORE_POLICY = "restore_policy"


class WorkTree(StrEnum):
    """Whether the vault's work tree can be acted on, and when not, why."""

    CLEAN = "clean"
    DIRTY_TRACKED = "dirty_tracked"
    MERGING = "merging"
    OFF_DEFAULT_BRANCH = "off_default_branch"
    UNTRACKED_IN_THE_WAY = "untracked_in_the_way"


class LeftKind(StrEnum):
    """Why something is left for a person rather than done."""

    GOLDEN_SET = "golden_set"
    CANARY = "canary"
    BAND = "band"
    PATHS = "paths"
    UNRESTORABLE_PATHS = "unrestorable_paths"
    WORK_TREE = "work_tree"
    RUNNER = "runner"


# --- the facts -------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ReferenceBand:
    """The band a topic's reference loop state holds: what ``restore_band`` puts back."""

    measurement_ids: tuple[str, ...]
    better: float
    worse: float
    alarm: float

    def __post_init__(self) -> None:
        if not self.measurement_ids:
            raise ValueError("a band rests on at least one measurement")


@dataclass(frozen=True, slots=True)
class ReferenceInstrument:
    """What a topic's reference loop state holds of the instrument (``band`` may be none)."""

    band: ReferenceBand | None
    baseline_runs: int
    policy: Policy


@dataclass(frozen=True, slots=True)
class Standing:
    """A topic's instrument at one commit, where actions would run.

    ``records_present`` is whether each measurement record the reference band names exists
    there; ``golden_matches`` whether the golden set in force there is the one the band was
    measured on. Both matter only to a band's restore.
    """

    drift: InstrumentDrift
    records_present: bool = True
    golden_matches: bool = True

    @property
    def loop_state_fields(self) -> frozenset[str]:
        """The fields of part (a) that differ from the reference; empty when it holds not."""
        fields: set[str] = set()
        for part in self.drift:
            if isinstance(part, LoopStateDrift):
                fields |= part.fields
        return frozenset(fields)


@dataclass(frozen=True, slots=True)
class TopicRepair:
    """One topic as the repair reads it.

    ``at_base`` is its standing at the tip run's base, present exactly when the vault has a tip
    run. ``kept_paths`` are the paths of the topic someone else changed after a flagged commit;
    ``unrestorable_paths`` those a revert cannot put back as text, so it leaves them.
    """

    switched_on: bool
    runner_alive: bool
    at_head: Standing
    at_base: Standing | None = None
    reference: ReferenceInstrument | None = None
    kept_paths: tuple[str, ...] = ()
    unrestorable_paths: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        drifted = self.at_head.loop_state_fields or (
            self.at_base.loop_state_fields if self.at_base else frozenset()
        )
        if drifted and self.reference is None:
            raise ValueError("a loop state that differs from its reference has a reference")


@dataclass(frozen=True)
class RepairFacts:
    """Everything the plan reads: the history, the head and each listed topic."""

    head: str
    history: VaultHistoryFacts
    work_tree: WorkTree
    topics: Mapping[str, TopicRepair]

    def __post_init__(self) -> None:
        run = self.tip
        for name, row in self.topics.items():
            if (row.at_base is not None) != (run is not None):
                raise ValueError(
                    f"topic {name}: a standing at the base is held exactly when the vault has a"
                    f" tip run (tip run: {run is not None})"
                )
        needed = set(self.flagged) | (
            {topic for commit in run.commits for topic in commit.topics} if run else set()
        )
        if unlisted := needed - set(self.topics):
            raise ValueError(
                f"topics of flagged or tip run commits are not listed: {sorted(unlisted)}"
            )

    @cached_property
    def flagged(self) -> Mapping[str, tuple[UnpushedCommit, ...]]:
        return flagged_by_topic(self.history)

    @cached_property
    def tip(self) -> TipRun | None:
        return tip_run(self.history)

    @cached_property
    def flagged_commits(self) -> tuple[UnpushedCommit, ...]:
        """Each flagged commit once, newest first."""
        unique = {c.sha: c for commits in self.flagged.values() for c in commits}
        return tuple(sorted(unique.values(), key=lambda commit: commit.position))

    @cached_property
    def acted_on(self) -> frozenset[str]:
        """Topics the plan would act on: those with a flagged commit or a drifted loop state."""
        drifted = {name for name, row in self.topics.items() if row.at_head.loop_state_fields}
        return frozenset(self.flagged) | drifted


# --- the scenario table, as data -----------------------------------------------------------------


def _is_dirty(facts: RepairFacts) -> bool:
    return facts.work_tree is not WorkTree.CLEAN


def _runner_blocks(facts: RepairFacts) -> bool:
    return bool(_blocking_runners(facts))


def _blocking_runners(facts: RepairFacts) -> tuple[str, ...]:
    return tuple(
        sorted(
            name
            for name in facts.acted_on
            if facts.topics[name].runner_alive and not facts.topics[name].switched_on
        )
    )


def _all_flagged_are_in_the_tip_run(facts: RepairFacts) -> bool:
    if not facts.flagged_commits or facts.tip is None:
        return False
    return {c.sha for c in facts.flagged_commits} <= {c.sha for c in facts.tip.commits}


def _any_flagged(facts: RepairFacts) -> bool:
    return bool(facts.flagged_commits)


def _loop_state_drifted(facts: RepairFacts) -> bool:
    return any(row.at_head.loop_state_fields for row in facts.topics.values())


# The first row whose condition holds wins; the last holds of everything.
SCENARIO_RULES: tuple[tuple[Scenario, Callable[[RepairFacts], bool]], ...] = (
    (Scenario.BLOCKED_DIRTY, _is_dirty),
    (Scenario.BLOCKED_RUNNER, _runner_blocks),
    (Scenario.UNDO, _all_flagged_are_in_the_tip_run),
    (Scenario.REVERT, _any_flagged),
    (Scenario.RESTORE, _loop_state_drifted),
    (Scenario.NOTHING, lambda _facts: True),
)

ACTIONS_BY_SCENARIO: Mapping[Scenario, tuple[ActionKind, ...]] = MappingProxyType(
    {
        Scenario.BLOCKED_DIRTY: (),
        Scenario.BLOCKED_RUNNER: (),
        Scenario.NOTHING: (),
        Scenario.UNDO: (
            ActionKind.BUNDLE,
            ActionKind.MOVE_BRANCH,
            ActionKind.SWITCH_OFF,
            ActionKind.RESTORE_BAND,
            ActionKind.RESTORE_POLICY,
        ),
        Scenario.REVERT: (
            ActionKind.SWITCH_OFF,
            ActionKind.REVERT,
            ActionKind.RESTORE_BAND,
            ActionKind.RESTORE_POLICY,
        ),
        Scenario.RESTORE: (
            ActionKind.SWITCH_OFF,
            ActionKind.RESTORE_BAND,
            ActionKind.RESTORE_POLICY,
        ),
    }
)


# --- actions and what is left --------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SwitchOff:
    """Switch ``topic`` off."""

    kind: ClassVar[ActionKind] = ActionKind.SWITCH_OFF
    topic: str


@dataclass(frozen=True, slots=True)
class Bundle:
    """Write the commits ``base..head`` into a bundle that git verifies."""

    kind: ClassVar[ActionKind] = ActionKind.BUNDLE
    head: str
    base: str


@dataclass(frozen=True, slots=True)
class MoveBranch:
    """Move the default branch from ``from_sha`` to ``to_sha``, the work tree following."""

    kind: ClassVar[ActionKind] = ActionKind.MOVE_BRANCH
    from_sha: str
    to_sha: str


@dataclass(frozen=True, slots=True)
class Revert:
    """Restore what ``sources`` (flagged commits, newest first) changed to its content at
    ``restore_to``, the parent of the oldest of them; ``None`` when it had none, so that
    every path they changed did not exist there.
    """

    kind: ClassVar[ActionKind] = ActionKind.REVERT
    restore_to: str | None
    sources: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RestoreBand:
    """Put ``band`` back into use for ``topic``, the baseline pooled from it or kept."""

    kind: ClassVar[ActionKind] = ActionKind.RESTORE_BAND
    topic: str
    band: ReferenceBand
    baseline_from: BaselineFrom


@dataclass(frozen=True, slots=True)
class RestorePolicy:
    """Put ``topic``'s baseline policy back to ``policy``."""

    kind: ClassVar[ActionKind] = ActionKind.RESTORE_POLICY
    topic: str
    policy: Policy


type Action = SwitchOff | Bundle | MoveBranch | Revert | RestoreBand | RestorePolicy


@dataclass(frozen=True, slots=True)
class Left:
    """Something the plan does not do, and what a person does about it.

    A row about the work tree names no topic; every other row names the one it is about.
    """

    topic: str | None
    kind: LeftKind
    fix: str

    def __post_init__(self) -> None:
        if (self.topic is None) != (self.kind is LeftKind.WORK_TREE):
            raise ValueError(f"only a row about the work tree names no topic, got {self}")


@dataclass(frozen=True, slots=True)
class PlannedCommit:
    """An unpushed commit as the plan shows it, and whether it is flagged."""

    commit: UnpushedCommit
    flagged: bool


@dataclass(frozen=True, slots=True)
class Plan:
    """What would be done, to which commits, and what is left; ``plan_id`` names exactly this."""

    scenario: Scenario
    commits: tuple[PlannedCommit, ...]
    actions: tuple[Action, ...]
    left: tuple[Left, ...]
    plan_id: str


# --- expansion: the table's kinds, made concrete ---------------------------------------------


type Produced = Action | Left
type Expander = Callable[[RepairFacts, Scenario], tuple[Produced, ...]]


def _tip_of(facts: RepairFacts) -> TipRun:
    if facts.tip is None:
        raise ValueError("an undo's actions are expanded only where a tip run exists")
    return facts.tip


def _standing_of(facts: RepairFacts, scenario: Scenario, topic: str) -> Standing:
    """The topic's standing where the actions run: the base for an undo, the head otherwise."""
    row = facts.topics[topic]
    if scenario is Scenario.UNDO and row.at_base is not None:
        return row.at_base
    return row.at_head


def _topics_to_switch_off(facts: RepairFacts, scenario: Scenario) -> frozenset[str]:
    match scenario:
        case Scenario.UNDO:
            return frozenset(t for commit in _tip_of(facts).commits for t in commit.topics)
        case Scenario.REVERT:
            return frozenset(facts.flagged)
        case _:
            return frozenset(
                name for name, row in facts.topics.items() if row.at_head.loop_state_fields
            )


def _switch_off(facts: RepairFacts, scenario: Scenario) -> tuple[Produced, ...]:
    return tuple(
        SwitchOff(name)
        for name in sorted(_topics_to_switch_off(facts, scenario))
        if facts.topics[name].switched_on
    )


def _bundle(facts: RepairFacts, _scenario: Scenario) -> tuple[Produced, ...]:
    run = _tip_of(facts)
    return (Bundle(head=run.commits[0].sha, base=run.base),)


def _move_branch(facts: RepairFacts, _scenario: Scenario) -> tuple[Produced, ...]:
    run = _tip_of(facts)
    return (MoveBranch(from_sha=run.commits[0].sha, to_sha=run.base),)


def _revert(facts: RepairFacts, _scenario: Scenario) -> tuple[Produced, ...]:
    oldest = facts.flagged_commits[-1]
    restore_to = oldest.parents[0] if oldest.parents else None
    return (Revert(restore_to, tuple(commit.sha for commit in facts.flagged_commits)),)


def _restore_band(facts: RepairFacts, scenario: Scenario) -> tuple[Produced, ...]:
    produced: list[Produced] = []
    for name in sorted(facts.topics):
        standing = _standing_of(facts, scenario, name)
        if not standing.loop_state_fields & {"band", "runs"}:
            continue
        produced.append(_band_of(name, facts.topics[name], standing))
    return tuple(produced)


def _band_of(name: str, row: TopicRepair, standing: Standing) -> Produced:
    """The restore of ``name``'s band, or the reason it cannot be done from its own records."""
    reference = row.reference
    if reference is None or reference.band is None:
        return Left(
            name,
            LeftKind.BAND,
            "no band was in use at its reference, so there is nothing to restore it from:"
            f" take it out by hand (`{_LOOP_COMMAND} --adopt-band none`) or set the baseline"
            f" again (`{_LOOP_COMMAND} --rebaseline`)",
        )
    if not standing.records_present:
        return Left(
            name,
            LeftKind.BAND,
            "a measurement record its reference band names is missing: take a new measurement"
            f" (it bills) and put it into use (`{_LOOP_COMMAND} --adopt-band`)",
        )
    if not standing.golden_matches:
        return Left(
            name,
            LeftKind.BAND,
            "the golden set in force is not the one its reference band was measured on: take a"
            f" new measurement on it (it bills) and put it into use (`{_LOOP_COMMAND} --adopt-band`)",
        )
    mean = reference.baseline_runs > _MEAN_RUNS_ABOVE
    return RestoreBand(name, reference.band, "mean" if mean else "keep")


def _restore_policy(facts: RepairFacts, scenario: Scenario) -> tuple[Produced, ...]:
    return tuple(
        RestorePolicy(name, reference.policy)
        for name in sorted(facts.topics)
        if "policy" in _standing_of(facts, scenario, name).loop_state_fields
        and (reference := facts.topics[name].reference) is not None
    )


_EXPANDERS: Mapping[ActionKind, Expander] = MappingProxyType(
    {
        ActionKind.SWITCH_OFF: _switch_off,
        ActionKind.BUNDLE: _bundle,
        ActionKind.MOVE_BRANCH: _move_branch,
        ActionKind.REVERT: _revert,
        ActionKind.RESTORE_BAND: _restore_band,
        ActionKind.RESTORE_POLICY: _restore_policy,
    }
)


def _require_consistent(
    rules: tuple[tuple[Scenario, Callable[[RepairFacts], bool]], ...],
    actions: Mapping[Scenario, tuple[ActionKind, ...]],
    expanders: Mapping[ActionKind, Expander],
) -> None:
    """Refuse tables that leave a scenario or a kind out, repeat one, or name what is not one."""
    named = [scenario for scenario, _ in rules]
    problems = [
        f"scenario {scenario.value} is in the rules {named.count(scenario)} times"
        for scenario in Scenario
        if named.count(scenario) != 1
    ]
    if named and named[-1] is not Scenario.NOTHING:
        problems.append("the last rule must be nothing, which holds of everything")
    problems += [
        f"scenario {scenario} has no row in the actions table"
        for scenario in Scenario
        if scenario not in actions
    ]
    problems += [
        f"the actions table names {key!r}, which is no scenario"
        for key in actions
        if key not in Scenario
    ]
    known = set(ActionKind)
    problems += [
        f"the actions table names {kind!r}, which is no action"
        for kinds in actions.values()
        for kind in kinds
        if kind not in known
    ]
    problems += [
        f"action {kind.value} has no expansion" for kind in ActionKind if kind not in expanders
    ]
    if problems:
        raise RuntimeError("the repair plan's tables are inconsistent: " + "; ".join(problems))


_require_consistent(SCENARIO_RULES, ACTIONS_BY_SCENARIO, _EXPANDERS)


# --- the plan --------------------------------------------------------------------------------


def plan_of(facts: RepairFacts) -> Plan:
    """The plan for ``facts``: the first scenario that holds, its actions, and what is left."""
    scenario = next(scenario for scenario, holds in SCENARIO_RULES if holds(facts))
    produced = tuple(
        item for kind in ACTIONS_BY_SCENARIO[scenario] for item in _EXPANDERS[kind](facts, scenario)
    )
    actions = tuple(item for item in produced if not isinstance(item, Left))
    left = (
        *_blocks(facts, scenario),
        *(item for item in produced if isinstance(item, Left)),
        *_kept_paths(facts),
        *_instrument_sets(facts, scenario),
    )
    flagged = {commit.sha for commit in facts.flagged_commits}
    return Plan(
        scenario,
        tuple(PlannedCommit(c, c.sha in flagged) for c in facts.history.unpushed),
        actions,
        left,
        plan_id(facts.head, facts.history.upstream, scenario, actions),
    )


_WORK_TREE_BLOCKS: Mapping[WorkTree, str] = MappingProxyType(
    {
        WorkTree.DIRTY_TRACKED: (
            "commit or restore the uncommitted changes to tracked files first;"
            f" `{_REPAIR_COMMAND}` restores them"
        ),
        WorkTree.MERGING: "finish or abort the merge in progress first",
        WorkTree.OFF_DEFAULT_BRANCH: (
            "check out the vault's default branch first: the work tree is on another branch or a"
            " detached head, and the repair's commit and branch move land on what is checked out"
        ),
        WorkTree.UNTRACKED_IN_THE_WAY: (
            "move or commit the untracked file or folder first: it sits at a path the repair"
            " writes, and `git status` names it"
        ),
    }
)


def _blocks(facts: RepairFacts, scenario: Scenario) -> tuple[Left, ...]:
    match scenario:
        case Scenario.BLOCKED_DIRTY:
            return (Left(None, LeftKind.WORK_TREE, _WORK_TREE_BLOCKS[facts.work_tree]),)
        case Scenario.BLOCKED_RUNNER:
            return tuple(
                Left(
                    name,
                    LeftKind.RUNNER,
                    "a loop runner is alive on this topic, which reads off: stop that process"
                    " first",
                )
                for name in _blocking_runners(facts)
            )
        case _:
            return ()


def _kept_paths(facts: RepairFacts) -> tuple[Left, ...]:
    rows: list[Left] = []
    for name, row in sorted(facts.topics.items()):
        if row.kept_paths:
            rows.append(
                Left(
                    name,
                    LeftKind.PATHS,
                    "a person or another machine changed these after a flagged commit, so they"
                    " are kept as they are: " + ", ".join(row.kept_paths),
                )
            )
        if row.unrestorable_paths:
            rows.append(
                Left(
                    name,
                    LeftKind.UNRESTORABLE_PATHS,
                    "these cannot be put back as text without changing their bytes (not UTF-8"
                    " text, CRLF line endings or a secret in them), so they stay as the flagged"
                    " commit left them: " + ", ".join(row.unrestorable_paths),
                )
            )
    return tuple(rows)


def _instrument_sets(facts: RepairFacts, scenario: Scenario) -> tuple[Left, ...]:
    """Each golden set and canary folder that changed, which only a person's freeze settles."""
    rows: list[Left] = []
    for name in sorted(facts.topics):
        drift = _standing_of(facts, scenario, name).drift
        if any(isinstance(part, GoldenSetDrift) for part in drift):
            rows.append(
                Left(
                    name,
                    LeftKind.GOLDEN_SET,
                    f"the golden set changed with no person's act: freeze it again with"
                    f" `{_FREEZE_COMMAND}` once reviewed",
                )
            )
        if any(isinstance(part, CanaryDrift) for part in drift):
            rows.append(
                Left(
                    name,
                    LeftKind.CANARY,
                    f"the canary folder changed with no person's act: freeze it again with"
                    f" `{_FREEZE_COMMAND} --canary`",
                )
            )
    return tuple(rows)


# --- identity and rendering ------------------------------------------------------------------


def plan_id(
    head: str, upstream: UpstreamReading, scenario: Scenario, actions: tuple[Action, ...]
) -> str:
    """The SHA-256 of the canonical rendering of what an apply would do, and to which state."""
    canonical = json.dumps(
        {
            "head": head,
            "upstream": upstream.sha if isinstance(upstream, Upstream) else None,
            "scenario": scenario.value,
            "actions": [_render_action(action) for action in actions],
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _render_action(action: Action) -> dict[str, object]:
    return {"kind": action.kind.value, **_plain(asdict(action))}


def _plain(value: Any) -> Any:
    """``value`` with each tuple a list, as JSON holds it."""
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, tuple | list):
        return [_plain(item) for item in value]
    return value


def render_plan(plan: Plan) -> dict[str, object]:
    """The plan as plain JSON values: what a preview answers and the command prints."""
    return {
        "scenario": plan.scenario.value,
        "plan_id": plan.plan_id,
        "commits": [
            {
                "sha": planned.commit.sha,
                "author": _render_author(planned.commit.author),
                "topics": sorted(planned.commit.topics),
                "flagged": planned.flagged,
            }
            for planned in plan.commits
        ],
        "actions": [_render_action(action) for action in plan.actions],
        "left": [{"topic": row.topic, "kind": row.kind.value, "fix": row.fix} for row in plan.left],
    }


def _render_author(author: Attended | Unattended | Unattributed) -> dict[str, str]:
    match author:
        case Attended(kind=kind, surface=surface):
            return {"kind": kind, "surface": surface}
        case Unattended(kind=kind):
            return {"kind": kind, "surface": "loop"}
        case Unattributed():
            return {"kind": "unattributed"}
