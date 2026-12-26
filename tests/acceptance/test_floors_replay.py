"""Acceptance: the replay judges a vault's history and prints what the owner audits.

It follows the default branch along first parents and gives one verdict for each commit and
topic whose pages changed, a merge being one change. It writes nothing, waits for no lock, goes
on past a commit it cannot judge, prints the same bytes for the same history on any machine, and
draws an audit list only when it is given a seed.
"""

from __future__ import annotations

from collections import Counter
from datetime import date
from pathlib import Path

import pytest

from drivers.access_calls import vault_lock_held
from drivers.census import census_entries
from drivers.control_center import Configured, footprint, write_config
from drivers.entry_points import Declaration
from drivers.evaluations import CliRun
from drivers.floors_answers import (
    FAILED,
    FLOORS,
    LOOK,
    PASSED,
    QUOTATIONS,
    TRACEABILITY,
    Replay,
)
from drivers.floors_gate import in_another_checkout
from drivers.floors_replay import (
    printed,
    replay_on_the_lean_installation,
    replay_unit,
    replayed,
    replayed_with_no_topic,
    run_replay,
)
from drivers.floors_world import (
    LIND,
    PLAIN,
    PRUNING,
    RIVERA,
    SHARED,
    SLOW,
    Edit,
    adds_claim,
    adds_passage,
    adds_prose,
    deletes,
    head,
    lose_the_text_of,
    merged_side_branch,
    page_path,
    plant,
    quotes,
    second_topic,
    sound_vault,
    source_path,
    stored_source,
    together,
    writes,
)
from drivers.session_world import SECOND, TOPIC, VAULT, day, written_state
from drivers.vault_history import principal
from support.vault import run_git

A_PAGES_WRITER = principal("agent", "night-run", "mcp", "write-page")
WRITES_ONLY_A_SOURCE = writes(source_path("new2020one"), stored_source("new2020one", "# New\n"))
A_FAULT = adds_claim("Nobody ever measured this.")


@pytest.fixture
def vault(vault_config: Path, template_vault: Path) -> Path:
    """The sound vault: its history is one commit, the first."""
    return sound_vault(template_vault)


# --- which commits are judged ---------------------------------------------------------------------


def test_the_replay_judges_the_default_branchs_own_commits_that_change_a_page_a_merge_as_one(
    vault: Path,
) -> None:
    root = head(vault)
    a_page = plant(vault, adds_prose())
    no_page = plant(vault, WRITES_ONLY_A_SOURCE)
    merge, *brought_in = merged_side_branch(
        vault, [adds_prose(SHARED), adds_prose(PRUNING), adds_prose(PLAIN)]
    )

    replay = replayed()

    judged = {verdict.commit: verdict.base for verdict in replay.verdicts}
    assert judged == {a_page: root, merge: no_page}
    assert not set(brought_in) & set(judged)
    counts = (replay.commits_on_the_line, replay.commits_judged, replay.commits_not_judged)
    assert counts == (4, 2, 2)


def test_a_commit_that_removes_a_page_is_judged(vault: Path) -> None:
    root = head(vault)

    removes = plant(vault, deletes(page_path(PLAIN)))

    assert replayed().of(removes).base == root


def test_a_commit_that_changes_only_what_is_no_page_of_the_topic_is_not_judged(
    vault: Path,
) -> None:
    schema = writes(page_path("SCHEMA"), "---\ntype: schema\n---\n# Another overlay\n")
    report = writes(f"{TOPIC}/reports/guillotine/a.md", "---\ntype: report\n---\n# A report\n")
    record = writes(f"{TOPIC}/.knotica/note.md", "A record's note.\n")
    for edit in (schema, report, record):
        plant(vault, edit)
    a_page = plant(vault, adds_prose())

    assert [verdict.commit for verdict in replayed().verdicts] == [a_page]


def test_a_commit_that_changes_pages_of_two_topics_gets_one_verdict_for_each(vault: Path) -> None:
    second_topic(vault)
    both = plant(vault, together(adds_prose(), adds_prose("only-page", SECOND)))

    replays = replayed_with_no_topic()

    ids = {topic: replays[topic].of(both).verdict_id for topic in (TOPIC, SECOND)}
    assert set(replays) == {TOPIC, SECOND}
    assert len(set(ids.values())) == 2


# --- it writes nothing and waits for nothing ------------------------------------------------------


def test_the_replay_writes_nothing(vault: Path) -> None:
    plant(vault, A_FAULT)
    before = (written_state(vault), footprint(vault))

    replayed()

    assert (written_state(vault), footprint(vault)) == before


def test_the_replay_answers_the_same_while_the_vaults_lock_is_held(vault: Path) -> None:
    plant(vault, A_FAULT)
    alone = replayed()

    with vault_lock_held(vault):
        held = replayed()

    assert held == alone


def test_the_replay_answers_the_same_with_changes_not_committed(vault: Path) -> None:
    plant(vault, A_FAULT)
    alone = replayed()
    together(adds_claim("Not committed at all."), deletes(page_path(PLAIN)))(vault)

    assert replayed() == alone


def test_the_replay_answers_the_same_with_another_branch_checked_out(vault: Path) -> None:
    plant(vault, A_FAULT)
    alone = replayed()

    def on_another_branch() -> Replay:
        plant(vault, adds_claim("Committed on another branch."))
        return replayed()

    assert in_another_checkout(vault, on_another_branch) == alone


# --- what it cannot judge, and what it refuses ----------------------------------------------------


def test_a_commit_that_cannot_be_judged_asks_for_a_look_with_the_reason_and_the_replay_goes_on(
    vault: Path,
) -> None:
    unreadable = plant(vault, adds_prose())
    plant(vault, adds_passage("Another plain remark stands here."))
    after = plant(vault, adds_prose(SHARED))
    lose_the_text_of(vault, unreadable, page_path(SLOW))

    replay = replayed()

    assert (replay.of(unreadable).outcome, replay.of(after).outcome) == (LOOK, PASSED)
    assert replay.of(unreadable).reason != ""


def _refused_with(run: CliRun, code: str) -> bool:
    return run.exit_code != 0 and code in run.stdout + run.stderr


def test_an_unknown_topic_is_refused(vault: Path) -> None:
    run = run_replay(topic="no-such-topic").run

    assert _refused_with(run, "TOPIC_NOT_FOUND"), (run.exit_code, run.stdout, run.stderr)


def test_an_installation_with_no_vault_is_refused(unconfigured_env: Path) -> None:
    run = run_replay(vault=None).run

    assert _refused_with(run, "NOT_CONFIGURED"), (run.exit_code, run.stdout, run.stderr)


@pytest.mark.parametrize("kind", ["human", "agent", "gate", "policy"])
def test_any_principal_may_replay_and_a_failed_verdict_still_ends_with_status_0(
    vault: Path, kind: str
) -> None:
    plant(vault, A_FAULT)

    run = run_replay(declaration=Declaration(kind, "someone")).run

    assert run.exit_code == 0, run.stderr
    assert replayed().by_outcome[FAILED] == 1


# --- what it prints -------------------------------------------------------------------------------


@pytest.fixture
def mixed_history(vault: Path) -> dict[str, str]:
    """Four commits, by what each is: sound, two faults, one that asks for a look, one fault."""
    two_faults = together(A_FAULT, quotes('"a phrase that nobody ever wrote"'))
    planted: dict[str, tuple[Edit, str, int]] = {
        "sound": (adds_claim(f"Read again before each ({RIVERA})."), "a sound claim", 11),
        "two faults": (two_faults, "a doubtful pair of remarks", 12),
        "look": (quotes('"A memory that never answers is indistinguishable"'), "a look", 13),
        "one fault": (adds_claim("Stores double at night."), "a claim of the night", 14),
    }
    return {
        name: plant(vault, edit, subject, at=day(on), trailers=A_PAGES_WRITER)
        for name, (edit, subject, on) in planted.items()
    }


def test_two_replays_print_the_same_bytes_on_two_clones_at_two_paths_and_no_day_or_path(
    mixed_history: dict[str, str], vault: Path, vault_config: Path, tmp_path: Path
) -> None:
    outputs = []
    for place in (tmp_path / "one", tmp_path / "another" / "place"):
        run_git(vault, "clone", "-q", str(vault), str(place))
        write_config(vault_config, [Configured(VAULT, place)], VAULT)
        outputs.append((printed(seed="7"), run_replay(seed="7").run.stdout))

    assert outputs[0] == outputs[1]
    text = "".join(outputs[0])
    assert str(tmp_path) not in text and date.today().isoformat() not in text


def test_every_verdict_has_an_id_of_its_own_that_names_its_topic_and_its_commit(
    mixed_history: dict[str, str],
) -> None:
    verdicts = replayed().verdicts

    named = {
        v.verdict_id: (v.topic in v.verdict_id, v.commit[:7] in v.verdict_id) for v in verdicts
    }
    assert len(named) == len(verdicts) == 4
    assert set(named.values()) == {(True, True)}, named


def test_the_replay_prints_each_failing_verdict_with_its_commit_and_every_failed_floor(
    mixed_history: dict[str, str],
) -> None:
    failing = replayed().of(mixed_history["two faults"])

    text = printed()

    expected = [
        failing.verdict_id,
        failing.commit[:7],
        "2026-11-12",
        "a doubtful pair of remarks",
        "night-run",
        "Nobody ever measured this",
        "a phrase that nobody ever wrote",
    ]
    assert [words for words in expected if words not in text] == [], text


def test_the_replay_prints_each_look_verdict_and_each_page_that_shrank(
    mixed_history: dict[str, str], vault: Path
) -> None:
    shrinks = plant(vault, writes(page_path(PLAIN), "---\ntype: concept\n---\n# Plain\n"))
    replay = replayed()

    lines = printed().splitlines()

    looked = replay.of(mixed_history["look"]).verdict_id
    assert [line for line in lines if looked in line], "no line names the verdict of look"
    assert replay.of(shrinks).marked_pages == {page_path(PLAIN)}
    shrunk = [line for line in lines if PLAIN in line]
    assert [line for line in shrunk if any(c.isdigit() for c in line)], "the share it lost"


def test_the_replay_states_the_vault_the_topic_the_tip_the_rules_and_the_threshold(
    mixed_history: dict[str, str], vault: Path
) -> None:
    replay = replayed()

    text = printed()

    assert (replay.vault, replay.tip) == (VAULT, head(vault))
    said = [VAULT, TOPIC, replay.tip[:7], replay.rules_version]
    assert [words for words in said if words not in text] == [], text
    assert replay.threshold == pytest.approx(0.2)


def test_the_replays_counts_add_up(mixed_history: dict[str, str]) -> None:
    replay = replayed()

    verdicts = replay.verdicts
    counts = (replay.commits_on_the_line, replay.commits_judged, replay.commits_not_judged)
    assert counts == (5, 4, 1)
    assert len(verdicts) == 4
    assert _positive(replay.by_outcome) == Counter(v.outcome for v in verdicts)
    assert {floor: _positive(replay.by_floor[floor]) for floor in FLOORS} == {
        floor: Counter(v.outcomes[floor] for v in verdicts) for floor in FLOORS
    }


def _positive(counts: dict[str, int]) -> dict[str, int]:
    return {outcome: count for outcome, count in counts.items() if count}


def test_the_machine_readable_answer_holds_every_verdict_passing_ones_included(
    mixed_history: dict[str, str],
) -> None:
    replay = replayed()

    outcomes = {name: replay.of(sha).outcome for name, sha in mixed_history.items()}
    assert outcomes == {"sound": PASSED, "two faults": FAILED, "look": LOOK, "one fault": FAILED}
    assert replay.of(mixed_history["two faults"]).failed_floors == {TRACEABILITY, QUOTATIONS}
    assert LIND in replay.of(mixed_history["look"]).floors[QUOTATIONS].words


# --- the audit list -------------------------------------------------------------------------------


def a_history_of(vault: Path, *, failing: int, passing: int) -> None:
    """``failing`` commits that each add a claim nobody can follow, then ``passing`` sound ones."""
    for n in range(failing):
        plant(vault, adds_claim(f"Row {n} of the night was never measured."))
    for n in range(passing):
        plant(vault, adds_claim(f"Row {n} of the day was read again ({RIVERA})."))


@pytest.mark.slow
def test_a_seed_draws_thirty_failing_and_ten_passing_verdicts_and_draws_them_again(
    vault: Path,
) -> None:
    a_history_of(vault, failing=40, passing=20)

    drawn, again, other = (replayed(seed=seed) for seed in ("7", "7", "8"))

    assert _positive(drawn.by_outcome) == {FAILED: 40, PASSED: 20}
    assert drawn.audit is not None and other.audit is not None
    failing, passing = drawn.audit.failing, drawn.audit.passing
    assert (len(failing), len(passing), drawn.audit.seed) == (30, 10, "7")
    assert len(set(drawn.audit.ids)) == 40 and set(drawn.audit.ids) == {*failing, *passing}
    outcomes = {v.verdict_id: v.outcome for v in drawn.verdicts}
    assert ({outcomes[i] for i in failing}, {outcomes[i] for i in passing}) == ({FAILED}, {PASSED})
    assert drawn == again
    assert drawn.audit.ids != other.audit.ids


def test_a_seed_lists_every_failing_verdict_when_there_are_fewer_than_thirty(vault: Path) -> None:
    a_history_of(vault, failing=12, passing=1)

    replay = replayed(seed="7")

    assert replay.audit is not None
    failing = {v.verdict_id for v in replay.verdicts if v.outcome == FAILED}
    assert (len(failing), set(replay.audit.failing)) == (12, failing)


def test_the_printed_output_ends_with_the_audit_list_and_its_seed(
    mixed_history: dict[str, str],
) -> None:
    audit = replayed(seed="4711").audit
    assert audit is not None

    text = printed(seed="4711")

    listed = text[text.rindex("4711") :]
    places = [listed.find(verdict_id) for verdict_id in audit.ids]
    assert -1 not in places and places == sorted(places), listed


def test_with_no_seed_no_audit_list_is_given(mixed_history: dict[str, str]) -> None:
    assert replayed().audit is None


# --- what the replay adds -------------------------------------------------------------------------


def test_the_replay_is_a_command_of_class_read_and_has_no_unit_on_the_tool_surface() -> None:
    units = dict(census_entries())
    word = replay_unit().rsplit(" ", 1)[-1]

    assert units.get(replay_unit()) == "read"
    assert [u for u in units if word in u and not u.startswith("cli: ")] == []


def test_the_replay_runs_on_the_lean_installation(vault: Path) -> None:
    plant(vault, A_FAULT)

    exit_code, printed_out, loaded = replay_on_the_lean_installation()

    assert (exit_code, loaded) == (0, []), printed_out
