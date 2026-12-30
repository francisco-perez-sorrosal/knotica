"""``begin`` shows the refusal that kept the work, which is not always the verdict judged last.

A commit keeps one name however often it is refused, so several records can name it: a refusal by a
floor that fell away before it was finished, or one from before the work was published again. The
refusal given last is the one its author must mend, and nothing that moved since changes which it is.

No scenario calls a model: the evaluation is a stand-in that commits on a real clone.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from support.bands import evaluating
from support.baseline_moved import TOPIC, set_by_hand
from support.source_candidate import stub_headless_trainset_grower
from support.vault import run_git
from test_content_gate_floors import _records, _sha, _turn
from test_content_gate_second_judgement import _Floors, _work_alone, floors
from test_source_endings import BASELINE, NOT_WORSE, WORSE, _runner, _while
from test_unfinished_endings import (
    _WIKI_PAGE,
    _a_stale_lock,
    _dies,
    _kept_name,
    _next_pass,
    _refused_late_and_left,
)

from knotica.cli import work_session
from knotica.core import content_gate
from knotica.core.floors.verdict import Floor
from knotica.core.principal import Principal
from knotica.core.session import bearings, flight
from knotica.core.vcs import GitError, VaultVcs
from knotica.store import LocalFSStore

__all__ = ["floors"]

_AUTHOR = Principal("human", "owner", "cli")


@pytest.fixture(autouse=True)
def _no_trainset_grower(monkeypatch: pytest.MonkeyPatch) -> None:
    stub_headless_trainset_grower(monkeypatch)


def _begin(vault: Path) -> dict[str, Any]:
    return bearings.assemble(LocalFSStore(vault), VaultVcs(vault), TOPIC, _AUTHOR)


def _shown(vault: Path) -> tuple[str | None, str]:
    """The reason ``begin`` gives for the one refused work item, and the id of its verdict."""
    (item,) = _begin(vault)["bearings"]["work_in_flight"]["awaiting_rework"]["items"]
    return item["refusal_reason"], item["floors_verdict"]["id"]


def _id_of(vault: Path, reason: str) -> str:
    """The id of the one record that says the work was refused for ``reason``."""
    (its,) = [
        one.id for one in _records(vault) if one.fate.model_dump()["refusal_reason"] == reason
    ]
    return its


def _refused_worse_with_the_switch_off(vault: Path, floors: _Floors) -> tuple[str, str]:
    """Work a floor fails that was read worse before the switch could refuse it: name, commit."""
    branch = _work_alone(vault)
    sha = _sha(vault, branch)
    set_by_hand(vault, BASELINE)
    floors.failing.add(Floor.STRUCTURE)
    assert _next_pass(vault, [], WORSE).refusal_reason == "worse"
    return branch, sha


def _published_again(vault: Path, published: tuple[str, str], switch: str) -> None:
    run_git(vault, "branch", *published)
    _turn(vault, switch)


# --- a floor's refusal that fell away before it was finished ---------------------------------------


def test_a_refusal_that_fell_away_with_the_switch_gives_way_to_the_worse_reading(
    template_vault: Path, floors: _Floors
) -> None:
    branch = _work_alone(template_vault)
    set_by_hand(template_vault, BASELINE)
    floors.failing.add(Floor.STRUCTURE)
    turns = _while(lambda: _turn(template_vault, "on"), evaluating(NOT_WORSE))
    kept = _kept_name(branch, _sha(template_vault, branch))
    with _a_stale_lock(template_vault, kept), pytest.raises(GitError):
        _runner(template_vault, turns).poll_once()
    _turn(template_vault, "off")

    assert _next_pass(template_vault, [], WORSE).refusal_reason == "worse"

    assert _shown(template_vault) == ("worse", _id_of(template_vault, "worse"))
    text = work_session.render_bearings(_begin(template_vault), _AUTHOR, "")
    assert "reason: worse" in text and "reason: floors failed" not in text


def test_a_refusal_that_fell_away_with_the_wiki_gives_way_to_the_worse_reading(
    template_vault: Path, floors: _Floors
) -> None:
    _refused_late_and_left(template_vault, floors, _work_alone)
    run_git(template_vault, "rm", "-q", _WIKI_PAGE)
    run_git(template_vault, "commit", "-q", "-m", "the wiki takes its page back")
    floors.failing.clear()

    assert _next_pass(template_vault, [], WORSE).refusal_reason == "worse"

    assert _shown(template_vault) == ("worse", _id_of(template_vault, "worse"))


# --- work refused, published again unchanged and refused again ---------------------------------------


def test_each_new_refusal_of_the_same_commit_is_the_one_shown(
    template_vault: Path, floors: _Floors
) -> None:
    """The third and the fourth ending are ones on record already, so no record changes."""
    published = _refused_worse_with_the_switch_off(template_vault, floors)

    for switch, reason in (("on", "floors_failed"), ("off", "worse"), ("on", "floors_failed")):
        _published_again(template_vault, published, switch)
        assert _next_pass(template_vault, [], WORSE).refusal_reason == reason
        assert _shown(template_vault) == (reason, _id_of(template_vault, reason))
    assert len(_records(template_vault)) == 2


def test_the_switch_turned_since_changes_nothing_of_what_is_shown(
    template_vault: Path, floors: _Floors
) -> None:
    published = _refused_worse_with_the_switch_off(template_vault, floors)
    _published_again(template_vault, published, "on")
    _next_pass(template_vault, [])

    _turn(template_vault, "off")

    assert _shown(template_vault)[0] == "floors_failed"


def test_a_refusal_whose_pass_died_once_the_work_was_kept_is_shown(
    template_vault: Path, floors: _Floors, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The loop's own record of the refusal is then missing; the verdict's says it."""
    published = _refused_worse_with_the_switch_off(template_vault, floors)
    _published_again(template_vault, published, "on")
    with monkeypatch.context() as during_the_pass:
        during_the_pass.setattr(content_gate, "record_verdict", _dies)
        with pytest.raises(KeyboardInterrupt):
            _runner(template_vault).poll_once()

    assert _shown(template_vault)[0] == "floors_failed"


def test_a_history_git_cannot_read_leaves_the_work_listed(
    template_vault: Path, floors: _Floors, monkeypatch: pytest.MonkeyPatch
) -> None:
    published = _refused_worse_with_the_switch_off(template_vault, floors)
    _published_again(template_vault, published, "on")
    _next_pass(template_vault, [])

    def _fail(*_args: object) -> object:
        raise GitError("no answer")

    monkeypatch.setattr(VaultVcs, "topic_log", _fail)

    (item,) = flight.read_flight(VaultVcs(template_vault), TOPIC).awaiting_rework.items
    assert item.refusal_reason in ("worse", "floors_failed")
