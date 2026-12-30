"""The one order of the content gate: as a source goes through it.

A source is evaluated, landed or kept by the same order as published work. What a source has of its
own stands here: the words and the commits each of its endings leaves, the pass that finds the
candidate ended already, and what follows a merge once the lock is released.

No scenario calls a model: the evaluation is a stand-in that commits on a real clone.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from support.bands import evaluating
from support.baseline_moved import TOPIC, set_by_hand
from support.bound import LoopDecision, VaultVcs
from support.source_candidate import INGESTED_PAGE, stub_headless_trainset_grower
from support.vault import run_git
from test_source_endings import (
    BASELINE,
    NOT_WORSE,
    WORSE,
    _conflicts,
    _failing,
    _published_source,
    _runner,
    _state,
    _while,
    _withdraw,
)
from test_work_gate import _gate, _publish
from test_work_gate_guards import _a_kind, _in_the_order

from knotica.core.floors.recorded import read_verdicts
from knotica.core.lock import span_is_active
from knotica.core.loop import LoopCycleResult
from knotica.core.loop_state import loop_state_path

Evaluate = Callable[..., object]


@pytest.fixture(autouse=True)
def _no_trainset_grower(monkeypatch: pytest.MonkeyPatch) -> None:
    stub_headless_trainset_grower(monkeypatch)


# --- the words and the commits of a source's ending -----------------------------------------------


@dataclass(frozen=True)
class _Ending:
    """What a pass leaves: its commits, oldest first, each with who made it, and its words."""

    commits: tuple[str, ...]
    error: str | None
    message: str


_JUDGED = "gate: knotica(floors_verdict): {topic} — {verdict} {outcome}"
_VERDICT = "gate: knotica(floors_verdict): {topic} — {verdict}"
_EVALUATING = "human: knotica(loop): {topic} — evaluating {branch}"
_MERGING = "human: knotica(loop): {topic} — merging {branch}"
_STAMPED_REFUSED = "gate: knotica(suggestion_review): {topic} — gate refused suggestion {id8}"
_RECORDED_REFUSED = "gate: knotica(loop): {topic} — source refused {branch}"
_CONFLICT = f"merge_conflicted: conflicts with the default branch in {INGESTED_PAGE}"
_FAILED = "evaluation_failed: the judge gave no answer"
#: The published page fails the floor of structure, which with the switch off only reports.
_FLOORS_SAID = "; floors failed: structure (the switch is off)"
_UNAPPROVED = "suggestion_not_approved: its suggestion is pending, not approved"


def _nothing(_vault: Path, _branch: str, _suggestion_id: str) -> None:
    pass


def _the_wiki_conflicts(vault: Path, branch: str, _suggestion_id: str) -> None:
    _conflicts(vault, branch)


def _the_approval_is_withdrawn(vault: Path, _branch: str, suggestion_id: str) -> None:
    _withdraw(vault, suggestion_id)


@pytest.mark.parametrize(
    ("evaluate", "beforehand", "ending"),
    [
        pytest.param(
            evaluating(NOT_WORSE),
            _nothing,
            _Ending(
                (
                    _JUDGED,
                    _EVALUATING,
                    _MERGING,
                    "gate: Merge branch '{result}'",
                    f"{_VERDICT} merged",
                    "human: knotica(loop): {topic} — kept {branch} scalar=0.9500",
                    "gate: knotica(suggestion_review): {topic} — gate merged suggestion {id8}",
                ),
                None,
                f"passed gate; merged {{result}} into {{default}}{_FLOORS_SAID}",
            ),
            id="merged",
        ),
        pytest.param(
            evaluating(WORSE),
            _nothing,
            _Ending(
                (
                    _JUDGED,
                    _EVALUATING,
                    f"{_VERDICT} refused worse",
                    _STAMPED_REFUSED,
                    f"{_RECORDED_REFUSED} scalar=0.1000",
                ),
                None,
                f"source refused; quarantined at {{kept}}{_FLOORS_SAID}",
            ),
            id="worse",
        ),
        pytest.param(
            evaluating(NOT_WORSE),
            _the_wiki_conflicts,
            _Ending(
                (
                    _JUDGED,
                    f"{_VERDICT} refused merge_conflicted",
                    _STAMPED_REFUSED,
                    _RECORDED_REFUSED,
                ),
                _CONFLICT,
                f"source refused ({_CONFLICT}); quarantined at {{kept}}",
            ),
            id="conflict",
        ),
        pytest.param(
            _failing,
            _nothing,
            _Ending(
                (
                    _JUDGED,
                    _EVALUATING,
                    f"{_VERDICT} refused evaluation_failed",
                    _STAMPED_REFUSED,
                    _RECORDED_REFUSED,
                ),
                _FAILED,
                f"source refused ({_FAILED}); quarantined at {{kept}}{_FLOORS_SAID}",
            ),
            id="not evaluated",
        ),
        pytest.param(
            evaluating(NOT_WORSE),
            _the_approval_is_withdrawn,
            _Ending(
                (
                    _JUDGED,
                    f"{_VERDICT} refused suggestion_not_approved",
                    _STAMPED_REFUSED,
                    _RECORDED_REFUSED,
                ),
                _UNAPPROVED,
                f"source refused ({_UNAPPROVED}); quarantined at {{kept}}{_FLOORS_SAID}",
            ),
            id="not approved",
        ),
    ],
)
def test_an_ending_of_a_source_keeps_its_commits_and_its_words(
    template_vault: Path,
    evaluate: Evaluate,
    beforehand: Callable[[Path, str, str], None],
    ending: _Ending,
) -> None:
    suggestion_id, branch = _published_source(template_vault)
    beforehand(template_vault, branch, suggestion_id)
    before = run_git(template_vault, "rev-parse", "HEAD").strip()
    tip = run_git(template_vault, "rev-parse", branch).strip()
    named = {
        "topic": TOPIC,
        "branch": branch,
        "id8": suggestion_id[:8],
        "result": f"loop/r/{tip[:12]}",
        "kept": f"loop/x/{TOPIC}/source-{suggestion_id[:8]}",
        "default": VaultVcs(template_vault).default_branch(),
    }

    result = _runner(template_vault, evaluate).poll_once()

    (record,) = read_verdicts(VaultVcs(template_vault), [TOPIC])[TOPIC].records
    named |= {"verdict": record.id, "outcome": record.verdict.outcome.value}
    made_by = "%(trailers:key=Knotica-Principal-Kind,valueonly,separator=%x2C)"
    commits = run_git(
        template_vault,
        "log",
        "--first-parent",
        "--reverse",
        f"--format={made_by}: %s",
        f"{before}..HEAD",
    )
    assert commits.splitlines() == [commit.format(**named) for commit in ending.commits]
    assert _state(template_vault).last_error == ending.error
    assert result.message == ending.message.format(**named)


# --- a candidate another pass has ended ----------------------------------------------------------

ENDED = "another pass has ended it"
PERSON_BRANCH = "a-persons-branch"


def test_a_candidate_ended_elsewhere_is_not_evaluated(template_vault: Path) -> None:
    runner, asked = _gate(template_vault, NOT_WORSE)
    kind = _a_kind(template_vault, elsewhere=[ENDED])
    before = _refs(template_vault)

    result = _in_the_order(runner, template_vault, kind)

    assert (kind.asked, asked) == ([("ended elsewhere?", True)], [])
    assert result == LoopCycleResult(
        False,
        kind.branch,
        kind.sha,
        LoopDecision.none,
        scalar=None,
        message=ENDED,
        evaluation_asked=False,
    )
    assert _refs(template_vault) == before


@pytest.mark.parametrize(
    ("scalar", "evaluate"),
    [(NOT_WORSE, None), (WORSE, None), (NOT_WORSE, _failing)],
    ids=["not worse", "worse", "failed"],
)
def test_a_candidate_ended_while_it_was_evaluated_is_answered_before_the_vault_is_asked(
    template_vault: Path, scalar: float, evaluate: Evaluate | None
) -> None:
    """Under the lock and first of all: a checkout that moved as well raises nothing."""
    runner, _ = _gate(template_vault, scalar, evaluate=evaluate)
    kind = _a_kind(template_vault, elsewhere=[None, ENDED])
    left: list[str] = []

    def _a_person_moves_the_checkout() -> None:
        run_git(template_vault, "checkout", "-q", "-b", PERSON_BRANCH)
        left.append(_refs(template_vault))

    runner._evaluate = _while(_a_person_moves_the_checkout, runner._evaluate)

    result = _in_the_order(runner, template_vault, kind)

    waiting = [("ended elsewhere?", True), ("refused before?", True)]
    assert kind.asked == [*waiting, ("ended elsewhere?", True)]
    assert result == LoopCycleResult(
        True,
        kind.branch,
        kind.sha,
        LoopDecision.none,
        scalar=None,
        message=ENDED,
        evaluation_asked=True,
    )
    assert [_refs(template_vault)] == left


def _refs(vault: Path) -> str:
    return run_git(vault, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads")


# --- a loop state that is gone when the ending is decided ----------------------------------------


@pytest.mark.parametrize(
    ("published", "decision"),
    [
        pytest.param(_published_source, LoopDecision.pass_, id="a source, against no baseline"),
        pytest.param(
            lambda vault: (_publish(vault, "an-item"), set_by_hand(vault, BASELINE)),
            LoopDecision.fail,
            id="work, against the baseline it began with",
        ),
    ],
)
def test_a_loop_state_deleted_during_the_evaluation_is_read_as_each_kind_always_read_it(
    template_vault: Path, published: Callable[[Path], object], decision: LoopDecision
) -> None:
    published(template_vault)

    def _a_person_deletes_it() -> None:
        run_git(template_vault, "rm", "-q", loop_state_path(TOPIC))
        run_git(template_vault, "commit", "-q", "-m", "the loop's state is deleted")

    evaluate = _while(_a_person_deletes_it, evaluating(WORSE))

    assert _runner(template_vault, evaluate).poll_once().decision is decision


# --- what follows a merge ------------------------------------------------------------------------


def test_the_training_set_grows_from_the_merged_pages_once_the_lock_is_released(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _published_source(template_vault)
    # A page the wiki took after the source forked is not the merge's.
    _write_a_page_of_the_wiki(template_vault)
    grown: list[tuple[list[str], bool]] = []
    monkeypatch.setattr(
        "knotica.evals.train_bootstrap.bootstrap_trainset",
        lambda *_a, pages, **_k: grown.append((pages, span_is_active(template_vault))),
    )

    result = _runner(template_vault).poll_once()

    assert result.decision is LoopDecision.pass_
    assert grown == [([INGESTED_PAGE], False)]


def _write_a_page_of_the_wiki(vault: Path) -> None:
    page = vault / TOPIC / "a-page-of-the-wiki.md"
    page.write_text("# the wiki's own\n", encoding="utf-8")
    run_git(vault, "add", "--", str(page.relative_to(vault)))
    run_git(vault, "commit", "-q", "-m", "a page of the wiki")
