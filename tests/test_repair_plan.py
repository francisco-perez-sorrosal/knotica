"""The repair plan: the scenario table is data, closed and first-match; the plan is a pure value.

Facts are built in memory (no git, no vault): a history of unpushed commits, each topic's switch,
runner and instrument standing, the work tree. The table's rules are read here as data, and an
independent oracle written from the specification's own sentences is held against ``plan_of`` over
many generated facts, so a rule edited without its sentence fails.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import random
import sys
from dataclasses import replace
from collections.abc import Mapping
from pathlib import Path

import pytest

from knotica.core import repair_plan
from knotica.core.autonomy import Off, On
from knotica.core.repair_plan import (
    ACTIONS_BY_SCENARIO,
    SCENARIO_RULES,
    ActionKind,
    Bundle,
    Left,
    LeftKind,
    MoveBranch,
    ReferenceBand,
    ReferenceInstrument,
    RepairFacts,
    RestoreBand,
    RestorePolicy,
    Revert,
    Scenario,
    Standing,
    SwitchOff,
    TopicRepair,
    WorkTree,
    plan_id,
    plan_of,
    render_plan,
)
from knotica.core.unattended_facts import (
    Attended,
    CanaryDrift,
    GoldenSetDrift,
    InstrumentDrift,
    LoopStateDrift,
    Mark,
    NoUpstream,
    Unattended,
    UnpushedCommit,
    Unattributed,
    Upstream,
    VaultHistoryFacts,
    tip_run,
)


A, B, C = "alpha", "beta", "gamma"
OLDEST = Mark("oldest", 1000)
BAND = ReferenceBand(("m1", "m2", "m3"), better=2.0, worse=2.0, alarm=3.0)
REFERENCE = ReferenceInstrument(band=BAND, baseline_runs=1, policy="latest")
MEAN_REFERENCE = ReferenceInstrument(band=BAND, baseline_runs=3, policy="best")
PERSON = Attended("human", "cli", "write-page")


# --- builders ---------------------------------------------------------------------------------


def loop_commit(
    sha: str, position: int, *topics: str, parent: str | None, on: bool = False
) -> UnpushedCommit:
    reading = On() if on else Off("absent")
    return UnpushedCommit(
        sha,
        position,
        (parent,) if parent else (),
        Unattended("policy"),
        frozenset(topics),
        {topic: reading for topic in topics},
    )


def other_commit(
    sha: str, position: int, author: Attended | Unattributed, *topics: str, parent: str | None
) -> UnpushedCommit:
    return UnpushedCommit(sha, position, (parent,) if parent else (), author, frozenset(topics), {})


def vault_history(*unpushed: UnpushedCommit, upstream: str = "up") -> VaultHistoryFacts:
    reading = Upstream(upstream) if unpushed else NoUpstream()
    return VaultHistoryFacts(reading, unpushed, OLDEST, None, {})


def loop_drift(*fields: str) -> InstrumentDrift:
    return frozenset({LoopStateDrift(frozenset(fields))})  # type: ignore[arg-type]


def standing(drift: InstrumentDrift = frozenset(), **checks: bool) -> Standing:
    return Standing(drift, **checks)


def topic(
    *,
    on: bool = False,
    runner: bool = False,
    head: Standing | None = None,
    base: Standing | None = None,
    reference: ReferenceInstrument | None = REFERENCE,
    kept: tuple[str, ...] = (),
) -> TopicRepair:
    return TopicRepair(on, runner, head or standing(), base, reference, kept)


def repair_facts(
    history: VaultHistoryFacts,
    topics: Mapping[str, TopicRepair],
    *,
    work_tree: WorkTree = WorkTree.CLEAN,
    head: str = "head",
) -> RepairFacts:
    """Facts whose topics hold a quiet standing at the base where the tip run needs one."""
    needs_base = tip_run(history) is not None
    return RepairFacts(
        head,
        history,
        work_tree,
        {
            name: row if row.at_base or not needs_base else replace(row, at_base=standing())
            for name, row in topics.items()
        },
    )


def sixteen_loop_commits(*topics: str) -> VaultHistoryFacts:
    """The incident: unattended commits at the tip, over the upstream's commit."""
    commits = tuple(
        loop_commit(f"c{n}", n, *topics, parent=f"c{n + 1}" if n < 2 else "up") for n in range(3)
    )
    return vault_history(*commits)


def kinds(plan_actions: tuple[object, ...]) -> list[ActionKind]:
    return [action.kind for action in plan_actions]  # type: ignore[attr-defined]


# --- the table as data -------------------------------------------------------------------------


def test_the_scenarios_are_the_six_of_the_specification_in_order() -> None:
    assert [scenario.value for scenario, _ in SCENARIO_RULES] == [
        "blocked_dirty",
        "blocked_runner",
        "undo",
        "revert",
        "restore",
        "nothing",
    ]


def test_every_scenario_is_in_the_rules_once_with_nothing_last() -> None:
    names = [scenario for scenario, _ in SCENARIO_RULES]
    assert sorted(names) == sorted(Scenario) and names[-1] is Scenario.NOTHING


def test_the_actions_table_has_the_scenarios_keys_and_known_kinds() -> None:
    assert set(ACTIONS_BY_SCENARIO) == set(Scenario)
    assert all(kind in ActionKind for kinds_ in ACTIONS_BY_SCENARIO.values() for kind in kinds_)


_SWITCH, _BUNDLE, _MOVE = ActionKind.SWITCH_OFF, ActionKind.BUNDLE, ActionKind.MOVE_BRANCH
_REVERT, _BAND, _POLICY = ActionKind.REVERT, ActionKind.RESTORE_BAND, ActionKind.RESTORE_POLICY


@pytest.mark.parametrize(
    ("scenario", "expected"),
    [
        (Scenario.BLOCKED_DIRTY, ()),
        (Scenario.BLOCKED_RUNNER, ()),
        (Scenario.NOTHING, ()),
        (Scenario.UNDO, (_BUNDLE, _MOVE, _SWITCH, _BAND, _POLICY)),
        (Scenario.REVERT, (_SWITCH, _REVERT, _BAND, _POLICY)),
        (Scenario.RESTORE, (_SWITCH, _BAND, _POLICY)),
    ],
)
def test_each_scenario_lists_the_actions_of_the_specification_in_order(
    scenario: Scenario, expected: tuple[ActionKind, ...]
) -> None:
    assert ACTIONS_BY_SCENARIO[scenario] == expected


# --- the table is checked at import --------------------------------------------------------------


def test_a_rules_table_that_leaves_a_scenario_out_is_refused() -> None:
    rules = tuple(row for row in SCENARIO_RULES if row[0] is not Scenario.RESTORE)
    with pytest.raises(RuntimeError, match="restore"):
        repair_plan._require_consistent(rules, ACTIONS_BY_SCENARIO, repair_plan._EXPANDERS)


def test_a_rules_table_that_does_not_end_with_nothing_is_refused() -> None:
    rules = (*SCENARIO_RULES[-1:], *SCENARIO_RULES[:-1])
    with pytest.raises(RuntimeError, match="nothing"):
        repair_plan._require_consistent(rules, ACTIONS_BY_SCENARIO, repair_plan._EXPANDERS)


def test_a_rules_table_that_repeats_a_scenario_is_refused() -> None:
    rules = (SCENARIO_RULES[0], *SCENARIO_RULES)
    with pytest.raises(RuntimeError, match="blocked_dirty"):
        repair_plan._require_consistent(rules, ACTIONS_BY_SCENARIO, repair_plan._EXPANDERS)


def test_an_actions_table_that_leaves_a_scenario_out_is_refused() -> None:
    actions: Mapping[Scenario, tuple[ActionKind, ...]] = {
        key: value for key, value in ACTIONS_BY_SCENARIO.items() if key is not Scenario.UNDO
    }
    with pytest.raises(RuntimeError, match="undo"):
        repair_plan._require_consistent(SCENARIO_RULES, actions, repair_plan._EXPANDERS)


def test_an_actions_table_that_names_an_unknown_action_is_refused() -> None:
    actions = {**ACTIONS_BY_SCENARIO, Scenario.RESTORE: ("teleport",)}
    with pytest.raises(RuntimeError, match="teleport"):
        repair_plan._require_consistent(SCENARIO_RULES, actions, repair_plan._EXPANDERS)  # type: ignore[arg-type]


def test_a_kind_with_no_expansion_is_refused() -> None:
    expanders = dict(repair_plan._EXPANDERS)
    del expanders[ActionKind.BUNDLE]
    with pytest.raises(RuntimeError, match="bundle"):
        repair_plan._require_consistent(SCENARIO_RULES, ACTIONS_BY_SCENARIO, expanders)


def _scratch_module(tmp_path: Path, old: str, new: str) -> None:
    source = Path(repair_plan.__file__).read_text(encoding="utf-8")
    assert old in source, old
    scratch = tmp_path / "scratch_repair_plan.py"
    scratch.write_text(source.replace(old, new, 1), encoding="utf-8")
    spec = importlib.util.spec_from_file_location("scratch_repair_plan", scratch)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name, None)


def test_a_scratch_module_that_leaves_a_scenario_out_fails_at_import(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="undo"):
        _scratch_module(tmp_path, "Scenario.UNDO: (\n", "Scenario.NOTHING: (\n")


def test_a_scratch_module_that_names_an_unknown_action_fails_at_import(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="teleport"):
        _scratch_module(
            tmp_path,
            "Scenario.RESTORE: (\n            ActionKind.SWITCH_OFF,",
            'Scenario.RESTORE: (\n            "teleport",',
        )


def test_the_module_imports_only_the_standard_library_and_the_facts() -> None:
    tree = ast.parse(Path(repair_plan.__file__).read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            modules.add(node.module or "")
    outside = {m for m in modules if m.startswith("knotica")}
    assert outside == {"knotica.core.unattended_facts"}, modules


# --- the scenarios, one by one ---------------------------------------------------------------


def test_a_changed_tracked_file_blocks_the_plan_and_names_the_repair() -> None:
    facts = repair_facts(
        sixteen_loop_commits(A), {A: topic(), B: topic()}, work_tree=WorkTree.DIRTY_TRACKED
    )
    plan = plan_of(facts)
    assert (plan.scenario, plan.actions) == (Scenario.BLOCKED_DIRTY, ())
    assert [(row.topic, row.kind) for row in plan.left] == [(None, LeftKind.WORK_TREE)]
    assert "knotica tend doctor repair" in plan.left[0].fix


def test_a_merge_in_progress_blocks_the_plan() -> None:
    plan = plan_of(repair_facts(vault_history(), {A: topic()}, work_tree=WorkTree.MERGING))
    assert plan.scenario is Scenario.BLOCKED_DIRTY


def test_a_dirty_tree_outranks_a_runner_alive() -> None:
    facts = repair_facts(
        sixteen_loop_commits(A),
        {A: topic(runner=True)},
        work_tree=WorkTree.DIRTY_TRACKED,
    )
    assert plan_of(facts).scenario is Scenario.BLOCKED_DIRTY


def test_a_runner_alive_on_a_topic_the_plan_acts_on_that_reads_off_blocks_the_plan() -> None:
    facts = repair_facts(sixteen_loop_commits(A), {A: topic(runner=True), B: topic()})
    plan = plan_of(facts)
    assert (plan.scenario, plan.actions) == (Scenario.BLOCKED_RUNNER, ())
    assert [(row.topic, row.kind) for row in plan.left] == [(A, LeftKind.RUNNER)]
    assert "stop" in plan.left[0].fix


def test_a_runner_alive_on_a_topic_that_reads_on_does_not_block() -> None:
    history = vault_history(
        other_commit("c0", 0, Unattributed(), A, parent="up"),
    )
    facts = repair_facts(history, {A: topic(on=True, runner=True)})
    assert plan_of(facts).scenario is Scenario.UNDO


def test_a_runner_alive_on_a_topic_the_plan_does_not_act_on_does_not_block() -> None:
    facts = repair_facts(sixteen_loop_commits(A), {A: topic(), B: topic(runner=True)})
    assert plan_of(facts).scenario is Scenario.UNDO


def test_a_runner_alive_where_only_the_loop_state_drifted_blocks_a_restore() -> None:
    facts = repair_facts(
        vault_history(), {A: topic(runner=True, head=standing(loop_drift("band")))}
    )
    assert plan_of(facts).scenario is Scenario.BLOCKED_RUNNER


def test_flagged_commits_all_in_the_tip_run_give_undo_with_its_actions_in_order() -> None:
    facts = repair_facts(
        sixteen_loop_commits(A, B),
        {
            A: topic(on=True, base=standing(loop_drift("band", "policy"), records_present=True)),
            B: topic(base=standing()),
        },
    )
    plan = plan_of(facts)
    assert plan.scenario is Scenario.UNDO
    assert kinds(plan.actions) == [
        ActionKind.BUNDLE,
        ActionKind.MOVE_BRANCH,
        ActionKind.SWITCH_OFF,
        ActionKind.RESTORE_BAND,
        ActionKind.RESTORE_POLICY,
    ]
    assert plan.actions[0] == Bundle(head="c0", base="up")
    assert plan.actions[1] == MoveBranch(from_sha="c0", to_sha="up")
    assert plan.actions[2] == SwitchOff(A)
    assert plan.actions[3] == RestoreBand(A, BAND, baseline_from="keep")
    assert plan.actions[4] == RestorePolicy(A, "latest")


def test_an_undo_with_both_topics_off_and_the_base_holding_the_band_has_no_switch_or_restore() -> (
    None
):
    facts = repair_facts(
        sixteen_loop_commits(A, B), {A: topic(base=standing()), B: topic(base=standing())}
    )
    plan = plan_of(facts)
    assert kinds(plan.actions) == [ActionKind.BUNDLE, ActionKind.MOVE_BRANCH]


def test_an_undo_restores_what_drifts_at_the_base_and_not_what_drifts_at_the_head() -> None:
    drifted = loop_drift("band")
    facts = repair_facts(
        sixteen_loop_commits(A),
        {A: topic(head=standing(drifted), base=standing())},
    )
    assert RestoreBand not in {type(action) for action in plan_of(facts).actions}


def test_flagged_commits_below_an_attended_commit_give_revert() -> None:
    history = vault_history(
        other_commit("p", 0, PERSON, A, parent="f1"),
        loop_commit("f1", 1, A, parent="f2"),
        loop_commit("f2", 2, A, parent="up"),
    )
    facts = repair_facts(history, {A: topic(on=True, head=standing(loop_drift("band")))})
    plan = plan_of(facts)
    assert plan.scenario is Scenario.REVERT
    assert kinds(plan.actions) == [
        ActionKind.SWITCH_OFF,
        ActionKind.REVERT,
        ActionKind.RESTORE_BAND,
    ]
    assert plan.actions[1] == Revert(restore_to="up", sources=("f1", "f2"))


def test_a_revert_restores_to_the_parent_of_the_oldest_flagged_commit() -> None:
    history = vault_history(
        other_commit("p", 0, PERSON, A, parent="f1"),
        loop_commit("f1", 1, A, parent="mid"),
        other_commit("mid", 2, PERSON, B, parent="f3"),
        loop_commit("f3", 3, B, parent="before"),
    )
    plan = plan_of(repair_facts(history, {A: topic(), B: topic()}))
    assert plan.scenario is Scenario.REVERT
    assert plan.actions == (Revert(restore_to="before", sources=("f1", "f3")),)


def test_a_revert_whose_oldest_flagged_commit_has_no_parent_restores_to_nothing_at_all() -> None:
    history = vault_history(
        other_commit("p", 0, PERSON, A, parent="f1"),
        loop_commit("f1", 1, A, parent=None),
    )
    plan = plan_of(repair_facts(history, {A: topic()}))
    assert plan.actions == (Revert(restore_to=None, sources=("f1",)),)


def test_a_revert_switches_off_only_the_topics_with_a_flagged_commit_that_read_on() -> None:
    history = vault_history(
        other_commit("p", 0, PERSON, A, parent="f1"),
        loop_commit("f1", 1, A, parent="up"),
    )
    facts = repair_facts(history, {A: topic(on=True), B: topic(on=True)})
    assert plan_of(facts).actions[0] == SwitchOff(A)
    assert SwitchOff(B) not in plan_of(facts).actions


def test_no_flagged_commit_and_a_drifted_loop_state_give_restore() -> None:
    facts = repair_facts(
        vault_history(),
        {
            A: topic(on=True, head=standing(loop_drift("band", "runs", "policy"))),
            B: topic(head=standing(loop_drift("policy")), reference=MEAN_REFERENCE),
        },
    )
    plan = plan_of(facts)
    assert plan.scenario is Scenario.RESTORE
    assert plan.actions == (
        SwitchOff(A),
        RestoreBand(A, BAND, baseline_from="keep"),
        RestorePolicy(A, "latest"),
        RestorePolicy(B, "best"),
    )


def test_a_mean_baseline_is_restored_as_a_mean() -> None:
    facts = repair_facts(
        vault_history(),
        {A: topic(head=standing(loop_drift("runs")), reference=MEAN_REFERENCE)},
    )
    assert plan_of(facts).actions == (RestoreBand(A, BAND, baseline_from="mean"),)


def test_nothing_drifted_and_nothing_flagged_gives_nothing() -> None:
    plan = plan_of(repair_facts(vault_history(), {A: topic(), B: topic()}))
    assert (plan.scenario, plan.actions, plan.left) == (Scenario.NOTHING, (), ())


def test_an_instrument_set_drift_alone_gives_nothing_and_is_only_left() -> None:
    drift: InstrumentDrift = frozenset({GoldenSetDrift(), CanaryDrift()})
    plan = plan_of(repair_facts(vault_history(), {A: topic(head=standing(drift))}))
    assert (plan.scenario, plan.actions) == (Scenario.NOTHING, ())
    assert [(row.topic, row.kind) for row in plan.left] == [
        (A, LeftKind.GOLDEN_SET),
        (A, LeftKind.CANARY),
    ]
    assert all("freeze" in row.fix for row in plan.left)


def test_the_two_sets_are_left_in_every_scenario_where_they_drifted() -> None:
    drift = frozenset({GoldenSetDrift()})
    for work_tree in WorkTree:
        facts = repair_facts(
            sixteen_loop_commits(A),
            {A: topic(head=standing(drift), base=standing(drift))},
            work_tree=work_tree,
        )
        assert (A, LeftKind.GOLDEN_SET) in [(row.topic, row.kind) for row in plan_of(facts).left]


def test_the_sets_an_undo_leaves_are_those_of_the_base() -> None:
    facts = repair_facts(
        sixteen_loop_commits(A),
        {A: topic(head=standing(frozenset({GoldenSetDrift()})), base=standing())},
    )
    assert plan_of(facts).left == ()


# --- what is restored and what is left ---------------------------------------------------------


def test_a_band_whose_measurement_records_are_missing_is_left_and_not_restored() -> None:
    facts = repair_facts(
        vault_history(),
        {A: topic(head=standing(loop_drift("band"), records_present=False))},
    )
    plan = plan_of(facts)
    assert plan.actions == ()
    assert [(row.topic, row.kind) for row in plan.left] == [(A, LeftKind.BAND)]
    assert "measurement" in plan.left[0].fix


def test_a_band_whose_golden_set_differs_is_left_and_not_restored() -> None:
    facts = repair_facts(
        vault_history(),
        {A: topic(head=standing(loop_drift("band"), golden_matches=False))},
    )
    plan = plan_of(facts)
    assert plan.actions == ()
    assert [(row.topic, row.kind) for row in plan.left] == [(A, LeftKind.BAND)]
    assert "golden" in plan.left[0].fix


def test_a_band_whose_reference_holds_none_is_left_with_its_fix() -> None:
    bare = ReferenceInstrument(band=None, baseline_runs=3, policy="latest")
    facts = repair_facts(
        vault_history(), {A: topic(head=standing(loop_drift("runs")), reference=bare)}
    )
    plan = plan_of(facts)
    assert plan.actions == ()
    assert [(row.topic, row.kind) for row in plan.left] == [(A, LeftKind.BAND)]
    assert "knotica improve loop" in plan.left[0].fix


def test_the_policy_is_restored_even_when_the_band_cannot_be() -> None:
    facts = repair_facts(
        vault_history(),
        {A: topic(head=standing(loop_drift("band", "policy"), records_present=False))},
    )
    plan = plan_of(facts)
    assert plan.actions == (RestorePolicy(A, "latest"),)
    assert [(row.topic, row.kind) for row in plan.left] == [(A, LeftKind.BAND)]


def test_a_path_a_person_changed_after_a_flagged_commit_is_left_under_paths() -> None:
    history = vault_history(
        other_commit("p", 0, PERSON, A, parent="f1"),
        loop_commit("f1", 1, A, parent="up"),
    )
    facts = repair_facts(history, {A: topic(kept=("a/query.md", "a/notes.md"))})
    plan = plan_of(facts)
    assert [(row.topic, row.kind) for row in plan.left] == [(A, LeftKind.PATHS)]
    assert "a/query.md" in plan.left[0].fix and "a/notes.md" in plan.left[0].fix


# --- the plan's identity -----------------------------------------------------------------------


def _undo_facts(head: str = "head", upstream: str = "up") -> RepairFacts:
    return repair_facts(
        vault_history(
            loop_commit("c0", 0, A, parent=upstream),
            upstream=upstream,
        ),
        {A: topic(base=standing())},
        head=head,
    )


def test_the_same_facts_give_the_same_plan_id() -> None:
    assert plan_of(_undo_facts()).plan_id == plan_of(_undo_facts()).plan_id


def test_the_plan_id_is_a_sha_256_hex_digest() -> None:
    value = plan_of(_undo_facts()).plan_id
    assert len(value) == 64 and int(value, 16) >= 0


def test_a_different_head_gives_a_different_plan_id() -> None:
    assert plan_of(_undo_facts()).plan_id != plan_of(_undo_facts(head="other")).plan_id


def test_a_different_upstream_gives_a_different_plan_id() -> None:
    assert plan_of(_undo_facts()).plan_id != plan_of(_undo_facts(upstream="elsewhere")).plan_id


def test_a_different_scenario_gives_a_different_plan_id() -> None:
    nothing = plan_of(repair_facts(vault_history(), {A: topic()}))
    blocked = plan_of(repair_facts(vault_history(), {A: topic()}, work_tree=WorkTree.MERGING))
    assert nothing.plan_id != blocked.plan_id


def test_a_different_action_gives_a_different_plan_id() -> None:
    drifted = repair_facts(vault_history(), {A: topic(head=standing(loop_drift("policy")))})
    best = repair_facts(
        vault_history(),
        {A: topic(head=standing(loop_drift("policy")), reference=MEAN_REFERENCE)},
    )
    assert plan_of(drifted).plan_id != plan_of(best).plan_id


def test_what_is_only_left_does_not_move_the_plan_id() -> None:
    plain = repair_facts(sixteen_loop_commits(A), {A: topic(base=standing())})
    with_set = repair_facts(
        sixteen_loop_commits(A),
        {A: topic(base=standing(frozenset({CanaryDrift()})))},
    )
    assert plan_of(plain).plan_id == plan_of(with_set).plan_id
    assert plan_of(plain).left != plan_of(with_set).left


def test_the_id_is_of_the_canonical_rendering_of_head_upstream_scenario_and_actions() -> None:
    plan = plan_of(_undo_facts())
    assert plan.plan_id == plan_id("head", Upstream("up"), plan.scenario, plan.actions)
    assert plan.plan_id != plan_id("head", NoUpstream(), plan.scenario, plan.actions)


def test_a_plan_renders_as_one_json_object() -> None:
    plan = plan_of(
        repair_facts(
            sixteen_loop_commits(A),
            {A: topic(on=True, base=standing(loop_drift("band", "policy")))},
        )
    )
    rendered = render_plan(plan)
    assert json.loads(json.dumps(rendered)) == rendered
    assert set(rendered) == {"scenario", "plan_id", "commits", "actions", "left"}
    assert rendered["scenario"] == "undo" and rendered["plan_id"] == plan.plan_id
    actions = rendered["actions"]
    assert isinstance(actions, list)
    assert [action["kind"] for action in actions] == [
        "bundle",
        "move_branch",
        "switch_off",
        "restore_band",
        "restore_policy",
    ]


def test_a_rendered_commit_names_its_author_its_topics_and_whether_it_is_flagged() -> None:
    history = vault_history(
        other_commit("p", 0, PERSON, A, parent="f1"),
        loop_commit("f1", 1, A, B, parent="u1", on=True),
        other_commit("u1", 2, Unattributed(), B, parent="up"),
    )
    rendered = render_plan(plan_of(repair_facts(history, {A: topic(), B: topic()})))
    assert rendered["commits"] == [
        {
            "sha": "p",
            "author": {"kind": "human", "surface": "cli"},
            "topics": [A],
            "flagged": False,
        },
        {
            "sha": "f1",
            "author": {"kind": "policy", "surface": "loop"},
            "topics": [A, B],
            "flagged": False,
        },
        {"sha": "u1", "author": {"kind": "unattributed"}, "topics": [B], "flagged": True},
    ]


# --- facts that cannot be built ----------------------------------------------------------------


def test_a_tip_run_needs_a_standing_at_its_base_for_each_topic() -> None:
    with pytest.raises(ValueError, match="base"):
        RepairFacts("head", sixteen_loop_commits(A), WorkTree.CLEAN, {A: topic()})


def test_a_standing_at_a_base_needs_a_tip_run() -> None:
    with pytest.raises(ValueError, match="base"):
        RepairFacts("head", vault_history(), WorkTree.CLEAN, {A: topic(base=standing())})


def test_a_topic_with_a_flagged_commit_must_be_listed() -> None:
    with pytest.raises(ValueError, match=A):
        RepairFacts("head", sixteen_loop_commits(A), WorkTree.CLEAN, {B: topic(base=standing())})


def test_a_loop_state_drift_needs_a_reference() -> None:
    with pytest.raises(ValueError, match="reference"):
        topic(head=standing(loop_drift("band")), reference=None)


def test_a_band_names_its_measurements() -> None:
    with pytest.raises(ValueError, match="measurement"):
        ReferenceBand((), better=2.0, worse=2.0, alarm=3.0)


def test_a_row_left_for_the_work_tree_names_no_topic_and_every_other_row_one() -> None:
    with pytest.raises(ValueError, match="topic"):
        Left(A, LeftKind.WORK_TREE, "fix")
    with pytest.raises(ValueError, match="topic"):
        Left(None, LeftKind.BAND, "fix")


# --- a property over generated facts -----------------------------------------------------------

_TOPICS = (A, B, C)
_AUTHORS = (Unattributed(), PERSON, Unattended("policy"), Unattended("policy"))
_PARTS = (
    LoopStateDrift(frozenset({"band"})),
    LoopStateDrift(frozenset({"policy"})),
    LoopStateDrift(frozenset({"runs"})),
    LoopStateDrift(frozenset({"band", "policy"})),
    GoldenSetDrift(),
    CanaryDrift(),
)


def _generated_history(rng: random.Random) -> VaultHistoryFacts:
    count = rng.randint(0, 6)
    shas = [f"c{n}" for n in range(count)]
    commits = []
    for position, sha in enumerate(shas):
        author = rng.choice(_AUTHORS)
        touched = frozenset(rng.sample(_TOPICS, rng.randint(1, 2)))
        parent = shas[position + 1] if position + 1 < count else "up"
        switch = (
            {name: On() if rng.random() < 0.3 else Off("absent") for name in touched}
            if isinstance(author, Unattended)
            else {}
        )
        commits.append(UnpushedCommit(sha, position, (parent,), author, touched, switch))
    return vault_history(*commits)


def _generated_standing(rng: random.Random) -> Standing:
    drift = frozenset(part for part in _PARTS if rng.random() < 0.2)
    return Standing(drift, records_present=rng.random() < 0.7, golden_matches=rng.random() < 0.8)


def _generated_facts(rng: random.Random) -> RepairFacts:
    history = _generated_history(rng)
    topics = {}
    for name in _TOPICS:
        head = _generated_standing(rng)
        base = _generated_standing(rng)
        topics[name] = TopicRepair(
            switched_on=rng.random() < 0.4,
            runner_alive=rng.random() < 0.15,
            at_head=head,
            at_base=base,
            reference=rng.choice((REFERENCE, MEAN_REFERENCE)),
            kept_paths=(f"{name}/page.md",) if rng.random() < 0.2 else (),
        )
    if tip_run(history) is None:
        topics = {name: replace(row, at_base=None) for name, row in topics.items()}
    work_tree = rng.choices(list(WorkTree), weights=[8, 1, 1, 1, 1])[0]
    return RepairFacts("head", history, work_tree, topics)


def _oracle(facts: RepairFacts) -> Scenario:
    """The table of the specification read as sentences, not as the module's rows."""
    if facts.work_tree is not WorkTree.CLEAN:
        return Scenario.BLOCKED_DIRTY
    flagged_topics = set(facts.flagged)
    has_loop_state_drift = {
        name for name, row in facts.topics.items() if _holds_part_a(row.at_head.drift)
    }
    acted_on = flagged_topics | has_loop_state_drift
    if any(
        facts.topics[name].runner_alive and not facts.topics[name].switched_on for name in acted_on
    ):
        return Scenario.BLOCKED_RUNNER
    flagged = {commit.sha for commits in facts.flagged.values() for commit in commits}
    if flagged:
        in_tip_run = {commit.sha for commit in facts.tip.commits} if facts.tip else set()
        return Scenario.UNDO if flagged <= in_tip_run else Scenario.REVERT
    return Scenario.RESTORE if has_loop_state_drift else Scenario.NOTHING


def _holds_part_a(drift: InstrumentDrift) -> bool:
    return any(isinstance(part, LoopStateDrift) for part in drift)


_CASES = 800


def test_over_generated_facts_exactly_one_scenario_is_chosen_the_first_that_holds() -> None:
    rng = random.Random(24)
    seen: set[Scenario] = set()
    for _ in range(_CASES):
        facts = _generated_facts(rng)
        plan = plan_of(facts)
        holding = [scenario for scenario, holds in SCENARIO_RULES if holds(facts)]
        assert holding[0] is plan.scenario
        assert holding[-1] is Scenario.NOTHING
        assert plan.scenario is _oracle(facts)
        seen.add(plan.scenario)
    assert seen == set(Scenario)


def test_over_generated_facts_the_actions_are_those_of_the_scenario_in_its_order() -> None:
    rng = random.Random(25)
    for _ in range(_CASES):
        plan = plan_of(_generated_facts(rng))
        listed = ACTIONS_BY_SCENARIO[plan.scenario]
        made = [action.kind for action in plan.actions]
        assert set(made) <= set(listed)
        assert made == sorted(made, key=listed.index)


def test_over_generated_facts_no_action_ever_touches_an_instrument_set() -> None:
    rng = random.Random(26)
    for _ in range(_CASES):
        plan = plan_of(_generated_facts(rng))
        rendered = json.dumps(render_plan(plan)["actions"])
        assert "golden" not in rendered and "canary" not in rendered
