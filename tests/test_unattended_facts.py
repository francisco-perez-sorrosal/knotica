"""The detection facts and their predicates: pure values in, pure answers out, no git.

A vault's history is read once into :class:`VaultHistoryFacts` (another module's job); here the
facts are built in memory, so each term of the specification is one small fixture: a flagged
commit, a part of the instrument's drift, a tip run. A commit's position is its place in the
default branch's topological order, newest first, so a smaller position is a newer commit.
"""

from __future__ import annotations

from collections.abc import Mapping

import pytest
from support.bands import band

from knotica.core.autonomy import Off, On
from knotica.core.loop_state import LoopState
from knotica.core.operation_classes import TransactionOperation, render_trailer_block
from knotica.core.principal import Principal
from knotica.core.unattended_facts import (
    Attended,
    CanaryDrift,
    GoldenSetDrift,
    InstrumentSet,
    LoopStateDrift,
    Mark,
    NoReference,
    NoUpstream,
    Reference,
    TipRun,
    TopicHistory,
    TopicUnattended,
    Touch,
    Unattended,
    UnpushedCommit,
    Unattributed,
    Upstream,
    VaultHistoryFacts,
    author_of,
    flagged_by_topic,
    instrument_drift,
    instrument_set_of,
    is_persons_act_on,
    is_persons_unattended_revert,
    parse_reference,
    reference_commit,
    reference_mark,
    tip_run,
    topic_unattended,
)

TOPIC = "memory-core"
OTHER = "build-journal"
LOOP = Unattended("policy")
PERSON = Attended("human", "cli", "write-page")
AGENT = Attended("agent", "mcp", "write-page")
OLDEST = Mark("oldest", 1000)


def person_does(operation: TransactionOperation) -> Attended:
    return Attended("human", "cli", operation.trailer)


def commit(
    sha: str,
    position: int,
    author: object = LOOP,
    topics: tuple[str, ...] = (TOPIC,),
    *,
    parents: tuple[str, ...] = (),
    switch: Mapping[str, On | Off] | None = None,
) -> UnpushedCommit:
    """An unpushed commit; an unattended one reads ``off`` on each topic unless told otherwise."""
    assert isinstance(author, Attended | Unattended | Unattributed)
    if switch is None:
        switch = (
            {topic: Off("absent") for topic in topics} if isinstance(author, Unattended) else {}
        )
    return UnpushedCommit(sha, position, parents, author, frozenset(topics), switch)


def facts(
    *unpushed: UnpushedCommit,
    oldest: Mark | None = OLDEST,
    revert: Mark | None = None,
    topics: Mapping[str, TopicHistory] | None = None,
    upstream: NoUpstream | Upstream | None = None,
) -> VaultHistoryFacts:
    if upstream is None:
        upstream = Upstream("up") if unpushed else NoUpstream()
    return VaultHistoryFacts(upstream, unpushed, oldest, revert, topics or {})


def state(**fields: object) -> LoopState:
    return LoopState(topic=TOPIC, **fields)  # type: ignore[arg-type]


def history(reference: LoopState | None, **touches: object) -> TopicHistory:
    return TopicHistory(reference=Reference(reference), **touches)  # type: ignore[arg-type]


def drift(
    head: LoopState | None,
    reference: LoopState | None | NoReference,
    **touches: object,
) -> frozenset[object]:
    topic_history = (
        TopicHistory(**touches)  # type: ignore[arg-type]
        if isinstance(reference, NoReference)
        else history(reference, **touches)
    )
    return instrument_drift(facts(topics={TOPIC: topic_history}), TOPIC, head)


# --- who made a commit ---------------------------------------------------------------------


def block(kind: str, surface: str, operation: TransactionOperation) -> str:
    principal = Principal(kind, "someone", surface)  # type: ignore[arg-type]
    return f"knotica(x): a title\n\n{render_trailer_block(principal, operation)}\n"


@pytest.mark.parametrize("surface", ["cli", "mcp", "dashboard"])
def test_a_complete_block_naming_a_surface_other_than_loop_is_attended(surface: str) -> None:
    author = author_of(block("human", surface, TransactionOperation.WRITE_PAGE))
    assert author == Attended("human", surface, "write-page")


@pytest.mark.parametrize("kind", ["policy", "gate", "agent", "human"])
def test_a_block_naming_the_loop_surface_is_unattended_whoever_the_kind(kind: str) -> None:
    assert author_of(block(kind, "loop", TransactionOperation.LOOP_STATE)) == Unattended(kind)


@pytest.mark.parametrize(
    "message",
    [
        "",
        "knotica(loop): update loop state\n",
        "Knotica-Principal-Kind: human\nKnotica-Surface: cli\n",
        "Knotica-Principal-Kind: human\nKnotica-Principal-Id: me\nKnotica-Surface: cli\n"
        "Knotica-Operation: no-such-operation\n",
        "Knotica-Principal-Kind: robot\nKnotica-Principal-Id: me\nKnotica-Surface: cli\n"
        "Knotica-Operation: write-page\n",
        "Knotica-Principal-Kind: human\nKnotica-Principal-Id: me\nKnotica-Surface: cli\n"
        "Knotica-Operation: write-page\nKnotica-Surface: loop\n",
    ],
)
def test_no_complete_valid_block_is_unattributed(message: str) -> None:
    assert author_of(message) == Unattributed()


# --- what a path is, and who counts as a person acting on it -------------------------------


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (f"{TOPIC}/.knotica/loop-state.json", "loop_state"),
        (f"{TOPIC}/.knotica/datasets/golden.jsonl", "golden_set"),
        (f"{TOPIC}/.knotica/datasets/MANIFEST.json", "golden_set"),
        (f"{TOPIC}/.knotica/canary/state.json", "canary"),
        (f"{TOPIC}/.knotica/canary/looks/one/deep.json", "canary"),
        (f"{TOPIC}/.KNOTICA/Canary/state.json", "canary"),
        (f"{TOPIC}/.knotica/datasets/golden.staging.reviewed.jsonl", None),
        (f"{TOPIC}/wiki/page.md", None),
        (f"{TOPIC}/.knotica/autonomy.json", None),
        ("log.md", None),
        ("", None),
        (f"{TOPIC}/../escape/.knotica/loop-state.json", None),
    ],
)
def test_a_path_is_in_one_instrument_set_or_none_by_its_name_alone(
    path: str, expected: InstrumentSet | None
) -> None:
    assert instrument_set_of(path) == expected


@pytest.mark.parametrize(
    ("which", "operation", "is_act"),
    [
        ("loop_state", TransactionOperation.REBASELINE, True),
        ("loop_state", TransactionOperation.BASELINE_POLICY, True),
        ("loop_state", TransactionOperation.BAND_ADOPT, True),
        ("loop_state", TransactionOperation.LOOP_STATE, False),
        ("loop_state", TransactionOperation.GOLDEN_FREEZE, False),
        ("golden_set", TransactionOperation.GOLDEN_FREEZE, True),
        ("golden_set", TransactionOperation.GOLDEN_REVIEW, True),
        ("golden_set", TransactionOperation.BAND_ADOPT, False),
        ("golden_set", TransactionOperation.REBASELINE, False),
        ("canary", TransactionOperation.CANARY_FREEZE, True),
        ("canary", TransactionOperation.CANARY_RECORD, True),
        ("canary", TransactionOperation.CANARY_NOISE_RECORD, True),
        ("canary", TransactionOperation.BAND_ADOPT, True),
        ("canary", TransactionOperation.REBASELINE, False),
        ("canary", TransactionOperation.LOOP_STATE, False),
    ],
)
def test_a_persons_instrument_act_is_the_operations_each_set_names(
    which: InstrumentSet, operation: TransactionOperation, is_act: bool
) -> None:
    assert is_persons_act_on(person_does(operation), which) is is_act


@pytest.mark.parametrize("which", ["loop_state", "golden_set", "canary"])
def test_only_a_human_commit_is_a_persons_act_whatever_the_operation(which: InstrumentSet) -> None:
    for operation in TransactionOperation:
        for author in (
            Attended("agent", "mcp", operation.trailer),
            Attended("gate", "cli", operation.trailer),
        ):
            assert not is_persons_act_on(author, which)
        assert not is_persons_act_on(LOOP, which)
        assert not is_persons_act_on(Unattributed(), which)


def test_only_a_humans_attended_unattended_revert_answers_flagged_commits() -> None:
    assert is_persons_unattended_revert(Attended("human", "cli", "unattended-revert"))
    assert not is_persons_unattended_revert(Attended("agent", "mcp", "unattended-revert"))
    assert not is_persons_unattended_revert(Attended("human", "cli", "write-page"))
    assert not is_persons_unattended_revert(Unattended("human"))
    assert not is_persons_unattended_revert(Unattributed())


# --- the reference loop state --------------------------------------------------------------


def test_a_reference_text_that_parses_is_a_reference_and_no_file_is_an_empty_one() -> None:
    parsed = parse_reference(state(baseline_policy="best").model_dump_json())
    assert isinstance(parsed, Reference) and parsed.state is not None
    assert (parsed.state.topic, parsed.state.baseline_policy) == (TOPIC, "best")
    assert parse_reference(None) == Reference(None)


@pytest.mark.parametrize(
    "text",
    ["", "not json", "[]", "{}", '{"schema_version": 2, "topic": "t"}', '{"topic": 4}', "null"],
)
def test_a_reference_that_cannot_be_read_is_no_reference(text: str) -> None:
    assert parse_reference(text) == NoReference()


def test_the_reference_commit_is_the_newer_of_the_persons_last_act_and_the_oldest_attributed() -> (
    None
):
    act = Mark("act", 40)
    assert reference_mark(OLDEST, act) == act
    assert reference_mark(Mark("oldest", 10), act) == Mark("oldest", 10)
    assert reference_mark(OLDEST, None) == OLDEST
    assert reference_mark(None, act) == act
    assert reference_mark(None, None) is None


def test_the_reference_commit_of_a_topic_reads_its_own_history() -> None:
    with_act = facts(topics={TOPIC: TopicHistory(loop_state_act=Mark("act", 40))})
    assert reference_commit(with_act, TOPIC) == Mark("act", 40)
    assert reference_commit(with_act, OTHER) == OLDEST
    assert reference_commit(facts(oldest=None), TOPIC) is None


# --- flagged commits -----------------------------------------------------------------------


def shas(flagged: Mapping[str, tuple[UnpushedCommit, ...]], topic: str) -> list[str]:
    return [item.sha for item in flagged.get(topic, ())]


def test_an_unattributed_commit_after_an_attributed_history_is_flagged_on_each_topic_it_touches() -> (
    None
):
    two = commit("two", 3, Unattributed(), (TOPIC, OTHER))
    flagged = flagged_by_topic(facts(two))
    assert shas(flagged, TOPIC) == ["two"]
    assert shas(flagged, OTHER) == ["two"]


def test_an_unattributed_commit_with_no_attributed_commit_older_is_not_flagged() -> None:
    older_than_all = commit("old", 2000, Unattributed())
    assert flagged_by_topic(facts(older_than_all)) == {}
    assert flagged_by_topic(facts(commit("any", 3, Unattributed()), oldest=None)) == {}


@pytest.mark.parametrize("cause", ["absent", "switched_off", "unreadable"])
def test_a_loop_commit_made_while_the_topic_read_off_is_flagged(cause: str) -> None:
    made_off = commit("loop", 3, LOOP, switch={TOPIC: Off(cause)})  # type: ignore[arg-type]
    assert shas(flagged_by_topic(facts(made_off)), TOPIC) == ["loop"]


def test_a_loop_commit_made_while_the_topic_read_on_is_not_flagged() -> None:
    made_on = commit("loop", 3, LOOP, switch={TOPIC: On()})
    assert flagged_by_topic(facts(made_on)) == {}


def test_each_topic_of_a_loop_commit_is_judged_by_its_own_switch_at_that_commit() -> None:
    mixed = commit("loop", 3, LOOP, (TOPIC, OTHER), switch={TOPIC: On(), OTHER: Off("absent")})
    flagged = flagged_by_topic(facts(mixed))
    assert shas(flagged, TOPIC) == []
    assert shas(flagged, OTHER) == ["loop"]


def test_the_switch_as_it_reads_now_is_never_asked() -> None:
    # The facts hold the reading at each commit and no reading at the tip: a commit made while
    # the topic read on stays unflagged whatever a person did to the switch afterwards.
    made_on = commit("loop", 3, LOOP, switch={TOPIC: On()})
    assert not hasattr(facts(made_on), "tip_switch")
    assert flagged_by_topic(facts(made_on)) == {}


def test_an_attended_commit_is_never_flagged() -> None:
    kinds = [
        PERSON,
        AGENT,
        Attended("gate", "cli", "gate-outcome"),
        Attended("human", "dashboard", "x"),
    ]
    attended = [commit(f"a{index}", index + 1, author) for index, author in enumerate(kinds)]
    assert flagged_by_topic(facts(*attended)) == {}


def test_a_commit_touching_only_the_roots_files_is_no_topics() -> None:
    root_only = [commit("u", 3, Unattributed(), ()), commit("l", 4, LOOP, ())]
    assert flagged_by_topic(facts(*root_only)) == {}


def test_a_persons_unattended_revert_answers_every_flagged_commit_older_than_it_in_every_topic() -> (
    None
):
    older = [commit("a", 5, LOOP), commit("b", 6, Unattributed(), (OTHER,))]
    newer = commit("c", 2, LOOP)
    answered = flagged_by_topic(facts(newer, *older, revert=Mark("revert", 3)))
    assert shas(answered, TOPIC) == ["c"]
    assert shas(answered, OTHER) == []


def test_a_revert_older_than_a_commit_does_not_answer_it() -> None:
    assert shas(flagged_by_topic(facts(commit("a", 2), revert=Mark("revert", 3))), TOPIC) == ["a"]


def test_the_flagged_commits_of_a_topic_keep_the_newest_first_order_of_the_facts() -> None:
    chain = [commit(f"c{index}", index + 1) for index in range(5)]
    assert shas(flagged_by_topic(facts(*chain)), TOPIC) == ["c0", "c1", "c2", "c3", "c4"]


def test_a_vault_with_no_upstream_has_no_flagged_commit() -> None:
    assert flagged_by_topic(facts(upstream=NoUpstream())) == {}


# --- the facts refuse the shapes the predicates cannot read --------------------------------


def test_a_loop_commit_must_carry_its_switch_for_each_topic_it_touches() -> None:
    with pytest.raises(ValueError, match="switch"):
        UnpushedCommit("x", 1, (), LOOP, frozenset({TOPIC, OTHER}), {TOPIC: On()})


def test_a_commit_that_is_not_a_loop_commit_carries_no_switch() -> None:
    with pytest.raises(ValueError, match="switch"):
        UnpushedCommit("x", 1, (), PERSON, frozenset({TOPIC}), {TOPIC: On()})


def test_a_vault_with_no_upstream_holds_no_unpushed_commit() -> None:
    with pytest.raises(ValueError, match="upstream"):
        VaultHistoryFacts(NoUpstream(), (commit("x", 1),), OLDEST, None, {})


# --- part (a): the loop state against its reference ---------------------------------------


def test_a_head_state_equal_to_the_reference_raises_no_part() -> None:
    assert drift(state(baseline_scalar=0.5), state(baseline_scalar=0.5)) == frozenset()


def test_a_band_added_removed_or_changed_is_the_band_part() -> None:
    adopted = state(band=band())
    wider = state(band=band(spread=0.05))
    only_band = frozenset({LoopStateDrift(frozenset({"band"}))})
    assert drift(adopted, state()) == only_band
    assert drift(state(), adopted) == only_band
    assert drift(wider, adopted) == only_band


def test_a_policy_change_is_the_policy_part() -> None:
    assert drift(state(baseline_policy="best"), state()) == {LoopStateDrift(frozenset({"policy"}))}


def test_a_run_count_or_measurements_change_with_the_same_baseline_is_the_runs_part() -> None:
    kept = {"baseline_scalar": 0.5, "baseline_harness_version": "h", "baseline_corpus_ref": "c"}
    reference = state(**kept, baseline_golden_manifest_sha="g")
    more_runs = state(
        **kept, baseline_golden_manifest_sha="g", baseline_runs=5, baseline_measurements=("m1",)
    )
    other_runs = state(
        **kept, baseline_golden_manifest_sha="g", baseline_runs=5, baseline_measurements=("m2",)
    )
    only_runs = frozenset({LoopStateDrift(frozenset({"runs"}))})
    assert drift(more_runs, reference) == only_runs
    assert drift(other_runs, more_runs) == only_runs
    assert drift(reference, more_runs) == only_runs


@pytest.mark.parametrize(
    "moved",
    [
        {"baseline_scalar": 0.7},
        {"baseline_harness_version": "h2"},
        {"baseline_corpus_ref": "c2"},
        {"baseline_golden_manifest_sha": "g2"},
    ],
    ids=["a best raise", "an instrument re-freeze", "a corpus move", "a golden set move"],
)
def test_the_loops_own_bookkeeping_moves_the_run_count_with_the_baseline_and_raises_no_part(
    moved: dict[str, object],
) -> None:
    reference = state(baseline_scalar=0.5, baseline_harness_version="h", baseline_corpus_ref="c")
    head = state(
        **{
            "baseline_scalar": 0.5,
            "baseline_harness_version": "h",
            "baseline_corpus_ref": "c",
            **moved,
        },
        baseline_runs=5,
        baseline_measurements=("m1",),
    )
    assert drift(head, reference) == frozenset()


def test_a_first_observation_moves_the_baseline_from_nothing_and_raises_no_part() -> None:
    first = state(baseline_scalar=0.4, baseline_harness_version="h", baseline_runs=1)
    assert drift(first, state()) == frozenset()
    assert drift(first, None) == frozenset()


def test_several_fields_that_moved_are_one_part_naming_each() -> None:
    head = state(band=band(), baseline_policy="best")
    assert drift(head, state()) == {LoopStateDrift(frozenset({"band", "policy"}))}


def test_a_head_state_that_is_absent_reads_as_the_empty_state() -> None:
    assert drift(None, state()) == frozenset()
    assert drift(None, None) == frozenset()
    assert drift(None, state(band=band())) == {LoopStateDrift(frozenset({"band"}))}
    assert drift(state(band=band()), None) == {LoopStateDrift(frozenset({"band"}))}


def test_a_topic_with_no_reference_raises_no_part_for_its_loop_state() -> None:
    assert drift(state(band=band(), baseline_policy="best"), NoReference()) == frozenset()


def test_a_topic_the_facts_do_not_know_has_no_part_at_all() -> None:
    assert instrument_drift(facts(), "unknown", state(band=band())) == frozenset()


def test_a_change_followed_by_a_persons_adopt_is_the_reference_so_nothing_differs() -> None:
    # The reference commit is the person's own band-adopt (the newer of it and the oldest
    # attributed commit); the head state is what that commit left, so no part holds.
    adopted = state(band=band(), baseline_policy="best")
    act = Mark("adopt", 4)
    topic_history = TopicHistory(loop_state_act=act, reference=Reference(adopted))
    assert reference_commit(facts(topics={TOPIC: topic_history}), TOPIC) == act
    assert instrument_drift(facts(topics={TOPIC: topic_history}), TOPIC, adopted) == frozenset()


# --- parts (b) and (c): the golden set and the canary, from trailers and paths alone -------


NEWER = Mark("newer", 10)
OLDER_THAN_ALL = Mark("older", 2000)
THE_SETS = [("golden", GoldenSetDrift()), ("canary", CanaryDrift())]


@pytest.mark.parametrize(("name", "part"), THE_SETS)
@pytest.mark.parametrize("author", [LOOP, AGENT, PERSON, Unattributed()], ids=repr)
def test_a_set_last_changed_by_anything_but_a_persons_act_is_a_part(
    name: str, part: object, author: object
) -> None:
    assert drift(state(), NoReference(), **{name: Touch(NEWER, author)}) == {part}  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("name", "acts"),
    [
        ("golden", [TransactionOperation.GOLDEN_FREEZE, TransactionOperation.GOLDEN_REVIEW]),
        (
            "canary",
            [
                TransactionOperation.CANARY_FREEZE,
                TransactionOperation.CANARY_RECORD,
                TransactionOperation.CANARY_NOISE_RECORD,
                TransactionOperation.BAND_ADOPT,
            ],
        ),
    ],
)
def test_a_set_last_changed_by_a_persons_own_act_is_no_part(
    name: str, acts: list[TransactionOperation]
) -> None:
    for operation in acts:
        touch = Touch(NEWER, person_does(operation))
        assert drift(state(), NoReference(), **{name: touch}) == frozenset()


def test_a_persons_freeze_is_a_part_once_something_else_changes_the_set_after_it() -> None:
    freeze = Touch(Mark("freeze", 30), person_does(TransactionOperation.GOLDEN_FREEZE))
    after = Touch(Mark("after", 20), LOOP)
    assert drift(state(), NoReference(), golden=freeze) == frozenset()
    assert drift(state(), NoReference(), golden=after) == {GoldenSetDrift()}


def test_a_persons_act_on_the_wrong_set_does_not_answer_the_change() -> None:
    wrong = Touch(NEWER, person_does(TransactionOperation.GOLDEN_FREEZE))
    assert drift(state(), NoReference(), canary=wrong) == {CanaryDrift()}


@pytest.mark.parametrize(("name", "part"), THE_SETS)
def test_a_change_older_than_the_oldest_attributed_commit_is_no_part(
    name: str, part: object
) -> None:
    assert (
        drift(state(), NoReference(), **{name: Touch(OLDER_THAN_ALL, Unattributed())})
        == frozenset()
    )  # type: ignore[arg-type]


@pytest.mark.parametrize("name", ["golden", "canary"])
def test_a_vault_with_no_attributed_commit_has_no_set_part(name: str) -> None:
    topics = {TOPIC: TopicHistory(**{name: Touch(NEWER, Unattributed())})}  # type: ignore[arg-type]
    assert instrument_drift(facts(oldest=None, topics=topics), TOPIC, state()) == frozenset()


@pytest.mark.parametrize(("name", "part"), THE_SETS)
def test_a_set_never_changed_is_no_part(name: str, part: object) -> None:
    assert drift(state(), NoReference(), **{name: None}) == frozenset()


def test_a_commit_that_is_the_oldest_attributed_one_is_not_newer_than_it() -> None:
    same = Touch(OLDEST, LOOP)
    assert drift(state(), NoReference(), golden=same) == frozenset()


def test_the_parts_of_one_topic_are_not_the_parts_of_another() -> None:
    topics = {TOPIC: TopicHistory(golden=Touch(NEWER, LOOP))}
    assert instrument_drift(facts(topics=topics), OTHER, state()) == frozenset()


# --- the count -----------------------------------------------------------------------------


def test_the_count_is_the_number_of_parts_that_hold() -> None:
    touched = Touch(NEWER, LOOP)
    reference = Reference(state())
    head = state(band=band())
    none = facts(topics={TOPIC: TopicHistory(reference=reference)})
    two = facts(topics={TOPIC: TopicHistory(golden=touched, reference=reference)})
    three = facts(topics={TOPIC: TopicHistory(golden=touched, canary=touched, reference=reference)})
    assert topic_unattended(none, TOPIC, state()) == TopicUnattended(drift_parts=0, flagged=0)
    assert topic_unattended(none, TOPIC, head).drift_parts == 1
    assert topic_unattended(two, TOPIC, head).drift_parts == 2
    assert topic_unattended(three, TOPIC, head).drift_parts == 3


def test_a_loop_state_part_with_several_fields_counts_once() -> None:
    topics = {TOPIC: TopicHistory(reference=Reference(state()))}
    head = state(band=band(), baseline_policy="best")
    assert topic_unattended(facts(topics=topics), TOPIC, head).drift_parts == 1


def test_a_topics_row_counts_its_flagged_commits_and_its_parts_together() -> None:
    chain = [
        commit("a", 3),
        commit("b", 4, Unattributed()),
        commit("c", 5, LOOP, switch={TOPIC: On()}),
    ]
    topics = {TOPIC: TopicHistory(canary=Touch(NEWER, AGENT))}
    row = topic_unattended(facts(*chain, topics=topics), TOPIC, None)
    assert row == TopicUnattended(drift_parts=1, flagged=2)
    assert topic_unattended(facts(*chain, topics=topics), OTHER, None) == TopicUnattended(0, 0)


# --- the tip run ---------------------------------------------------------------------------


def chain_of(*authors: object, base: str = "pushed") -> list[UnpushedCommit]:
    """Linked commits, newest first, each one's first parent the next; the last one's is ``base``."""
    names = [f"c{index}" for index in range(len(authors))]
    parents = [*names[1:], base]
    return [
        commit(name, index + 1, author, parents=(parent,))
        for index, (name, author, parent) in enumerate(zip(names, authors, parents, strict=True))
    ]


def test_the_run_is_the_unattended_commits_at_the_tip_down_to_the_pushed_base() -> None:
    run = tip_run(facts(*chain_of(LOOP, Unattributed(), LOOP)))
    assert isinstance(run, TipRun)
    assert run.base == "pushed"
    assert [item.sha for item in run.commits] == ["c0", "c1", "c2"]


def test_the_run_stops_at_the_newest_attended_commit_which_is_its_base() -> None:
    run = tip_run(facts(*chain_of(LOOP, LOOP, PERSON, LOOP)))
    assert run is not None
    assert run.base == "c2"
    assert [item.sha for item in run.commits] == ["c0", "c1"]


def test_an_unattributed_commit_belongs_to_the_run() -> None:
    run = tip_run(facts(*chain_of(Unattributed(), Unattributed())))
    assert run is not None and len(run.commits) == 2


@pytest.mark.parametrize("tip", [PERSON, AGENT, Attended("gate", "cli", "gate-outcome")])
def test_a_tip_that_is_attended_has_no_run(tip: Attended) -> None:
    assert tip_run(facts(*chain_of(tip, LOOP))) is None


def test_a_vault_with_nothing_unpushed_has_no_run() -> None:
    assert tip_run(facts()) is None


def test_a_run_that_reaches_a_root_commit_has_no_base_and_is_no_run() -> None:
    only = commit("root", 1, LOOP, parents=())
    assert tip_run(facts(only)) is None


def merge_bringing(side_author: object, *, shared: bool = False) -> list[UnpushedCommit]:
    """A loop merge ``m`` over ``top`` and a side commit ``side`` (``shared``: via a common parent)."""
    side_parent = "common" if shared else "pushed"
    commits = [
        commit("top", 1, LOOP, parents=("m",)),
        commit("m", 2, LOOP, parents=("first", "side")),
        commit("first", 3, LOOP, parents=("common" if shared else "pushed",)),
        commit("side", 4, side_author, parents=(side_parent,)),
    ]
    if shared:
        commits.append(commit("common", 5, PERSON, parents=("pushed",)))
    return commits


def test_a_merge_that_brings_an_attended_commit_ends_the_run_and_is_its_base() -> None:
    run = tip_run(facts(*merge_bringing(AGENT)))
    assert run is not None
    assert run.base == "m"
    assert [item.sha for item in run.commits] == ["top"]


def test_a_merge_that_brings_only_unattended_commits_is_inside_the_run() -> None:
    run = tip_run(facts(*merge_bringing(LOOP)))
    assert run is not None
    assert run.base == "pushed"
    assert [item.sha for item in run.commits] == ["top", "m", "first"]


def test_an_attended_commit_both_sides_share_is_not_brought_by_the_merge() -> None:
    run = tip_run(facts(*merge_bringing(LOOP, shared=True)))
    assert run is not None
    assert run.base == "common"
    assert [item.sha for item in run.commits] == ["top", "m", "first"]


def test_a_tip_that_is_itself_a_merge_bringing_an_attended_commit_has_no_run() -> None:
    commits = merge_bringing(AGENT)[1:]
    assert tip_run(facts(*commits)) is None


def test_a_tip_merge_whose_side_reaches_a_pushed_commit_the_first_parent_does_not_has_no_run() -> (
    None
):
    fetched = [
        commit("m", 1, Unattributed(), parents=("first", "elsewhere")),
        commit("first", 2, LOOP, parents=("pushed",)),
    ]
    assert tip_run(facts(*fetched)) is None


def test_such_a_merge_below_the_tip_is_the_base_of_the_run_above_it() -> None:
    fetched = [
        commit("top", 1, LOOP, parents=("m",)),
        commit("m", 2, Unattributed(), parents=("first", "elsewhere")),
        commit("first", 3, LOOP, parents=("pushed",)),
    ]
    run = tip_run(facts(*fetched))
    assert run is not None and run.base == "m"


def test_a_merge_whose_side_forked_from_the_pushed_commit_it_shares_stays_inside_the_run() -> None:
    forked = [
        commit("m", 1, Unattributed(), parents=("first", "side")),
        commit("first", 2, LOOP, parents=("pushed",)),
        commit("side", 3, Unattributed(), parents=("pushed",)),
    ]
    run = tip_run(facts(*forked))
    assert run is not None and run.base == "pushed"
