"""A source whose evaluation ended is merged or refused, in the pass that found it out.

The gate merges the evaluated tip of a source, which carries the evaluation's own commit. A
conflict with the default branch, a history that shares no commit with it and the merge guard each
refuse the source with a reason, keep it whole and leave nothing pending. A collision on nothing but
the files the evaluation wrote refuses nothing: the source's own tip is merged instead. A merge git
fails for another cause leaves the source waiting.

What is known not to merge is refused before anything is evaluated, so it has no reading.

A source whose evaluation failed, and one that no approved suggestion stands behind any more, end
refused and kept in the same way. A vault moved off its default branch while a source was evaluated
cannot be written, so there the source waits, unchanged.

No scenario calls a model: the evaluation is a stand-in that commits on a real clone.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from support.bands import evaluating
from support.baseline_moved import TOPIC, set_by_hand
from support.bound import LoopDecision, LoopRunner, VaultVcs, gapfill
from support.principal import TEST_PRINCIPAL
from support.source_candidate import (
    INGESTED_PAGE,
    approved_suggestion,
    candidate_source,
    gap_record,
    publish_source_candidate,
    seed_suggestions,
    stub_headless_trainset_grower,
)
from support.vault import run_git

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.loop_state import (
    LoopStage,
    LoopState,
    loop_state_path,
    read_loop_state,
    write_loop_state,
)
from knotica.core.operations.create_topic import create_topic
from knotica.core.principal import Principal
from knotica.core.records import SuggestionRecord, parse_suggestions_jsonl
from knotica.store import LocalFSStore

BASELINE = 0.50
NOT_WORSE = 0.95
WORSE = 0.10
METRICS = f"{TOPIC}/.knotica/metrics.jsonl"
MANIFEST = f"{TOPIC}/.knotica/eval-runs/gen-1/manifest.json"


@pytest.fixture(autouse=True)
def _no_trainset_grower(monkeypatch: pytest.MonkeyPatch) -> None:
    stub_headless_trainset_grower(monkeypatch)


def _published_source(vault: Path) -> tuple[str, str]:
    """A source waiting at its candidate name under a frozen baseline: its suggestion and branch."""
    store = LocalFSStore(vault)
    suggestion_id = approved_suggestion(vault, store, qa_id="golden-end", gap_id="gap-end")
    branch = publish_source_candidate(vault, store, suggestion_id)
    set_by_hand(vault, BASELINE)
    return suggestion_id, branch


def _runner(
    vault: Path,
    evaluate: Callable[..., object] | None = None,
    principal: Principal = TEST_PRINCIPAL,
) -> LoopRunner:
    return LoopRunner(
        vault,
        TOPIC,
        evaluate=evaluate or evaluating(NOT_WORSE),
        branch_prefix="loop/c/",
        arena_enabled=False,
        principal=principal,
    )


def _counted(evaluate: Callable[..., object], asked: list[str | None]) -> Callable[..., object]:
    def _evaluate(topic: str, source_root: Path, ref: str | None) -> object:
        asked.append(ref)
        return evaluate(topic, source_root, ref)

    return _evaluate


def _failing(_topic: str, _source_root: Path, _ref: str | None) -> object:
    raise RuntimeError("the judge gave no answer")


def _while(happens: Callable[[], object], evaluate: Callable[..., object]) -> Callable[..., object]:
    """``evaluate``, with ``happens`` done to the vault while it runs."""

    def _evaluate(topic: str, source_root: Path, ref: str | None) -> object:
        happens()
        return evaluate(topic, source_root, ref)

    return _evaluate


def _leaving_the_evaluations_files(scalar: float) -> Callable[..., object]:
    """An evaluation that commits on its clone the two files a real one writes, as generation 1."""
    plain = evaluating(scalar)

    def _evaluate(topic: str, source_root: Path, ref: str | None) -> object:
        outcome = plain(topic, source_root, ref)
        _commit(outcome.clone_root, METRICS, f'{{"generation": 1, "of": "{ref}"}}\n')
        _commit(outcome.clone_root, MANIFEST, f'{{"of": "{ref}"}}\n')
        return outcome

    return _evaluate


def _commit(repo: Path, path: str, body: str) -> str:
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(body, encoding="utf-8")
    run_git(repo, "add", "-f", "--", path)
    run_git(repo, "commit", "-q", "-m", f"write {path}")
    return _tip(repo, "HEAD")


def _the_wiki_took_generation_1(vault: Path) -> None:
    _commit(vault, METRICS, '{"generation": 1, "of": "the wiki"}\n')
    _commit(vault, MANIFEST, '{"of": "the wiki"}\n')


def _tip(repo: Path, ref: str) -> str:
    return run_git(repo, "rev-parse", ref).strip()


def _heads(vault: Path, prefix: str) -> dict[str, str]:
    return dict(VaultVcs(vault).list_branch_tips(prefix))


def _kept_name(suggestion_id: str) -> str:
    return f"loop/x/{TOPIC}/source-{suggestion_id[:8]}"


def _suggestion(vault: Path, suggestion_id: str) -> SuggestionRecord:
    text = LocalFSStore(vault).read_text(gapfill.suggestions_path(TOPIC))
    return next(r for r in parse_suggestions_jsonl(text) if r.suggestion_id == suggestion_id)


def _gate_outcome(vault: Path, suggestion_id: str) -> dict[str, object]:
    outcome = _suggestion(vault, suggestion_id).gate_outcome
    assert outcome is not None, "the ending is stamped on the suggestion"
    return dict(outcome)


def _state(vault: Path) -> LoopState:
    state = read_loop_state(LocalFSStore(vault), TOPIC)
    assert state is not None
    return state


def _assert_clean(vault: Path) -> None:
    assert VaultVcs(vault).is_merge_in_progress() is False
    assert run_git(vault, "status", "--porcelain") == ""


# --- what cannot be merged ------------------------------------------------------------------------


def _conflicts(vault: Path, _branch: str) -> None:
    _commit(vault, INGESTED_PAGE, "# Agent Workflow Memory\n\nthe wiki's own words\n")


def _changes_a_guarded_record(vault: Path, branch: str) -> None:
    default = VaultVcs(vault).default_branch()
    run_git(vault, "checkout", "-q", branch)
    _commit(vault, loop_state_path(TOPIC), "{}\n")
    run_git(vault, "checkout", "-q", default)


def _has_a_history_of_its_own(vault: Path, branch: str) -> None:
    alone = run_git(vault, "commit-tree", f"{branch}^{{tree}}", "-m", "no parent").strip()
    run_git(vault, "update-ref", f"refs/heads/{branch}", alone)


CANNOT_BE_MERGED = [
    pytest.param(_conflicts, "merge_conflicted", INGESTED_PAGE, id="conflict"),
    pytest.param(
        _changes_a_guarded_record, "merge_guarded", loop_state_path(TOPIC), id="merge guard"
    ),
    pytest.param(
        _has_a_history_of_its_own, "merge_conflicted", "shares no history", id="no shared history"
    ),
]


@pytest.mark.parametrize(("spoil", "reason", "cause"), CANNOT_BE_MERGED)
def test_a_source_that_cannot_be_merged_is_kept_whole_with_its_reason_and_no_reading(
    template_vault: Path, spoil: Callable[[Path, str], None], reason: str, cause: str
) -> None:
    suggestion_id, branch = _published_source(template_vault)
    spoil(template_vault, branch)
    tip = _tip(template_vault, branch)

    result = _runner(template_vault).poll_once()

    assert (result.acted, result.decision, result.scalar) == (True, LoopDecision.fail, None)
    assert reason in result.message and cause in result.message
    assert _heads(template_vault, "loop/x/") == {_kept_name(suggestion_id): tip}
    outcome = _gate_outcome(template_vault, suggestion_id)
    assert (outcome["verdict"], outcome["refusal_reason"]) == ("refused", reason)
    assert (outcome["scalar"], outcome["baseline_scalar"]) == (None, None)
    assert (outcome["ref"], outcome["regressed_questions"]) == (_kept_name(suggestion_id), [])
    assert cause in str(outcome["reason"])
    assert _suggestion(template_vault, suggestion_id).status == "approved"
    _assert_clean(template_vault)


def test_a_conflicting_page_is_named_as_it_is_spelled_and_on_one_line(
    template_vault: Path,
) -> None:
    store = LocalFSStore(template_vault)
    page = f"{TOPIC}/café\u2028notes.md"
    suggestion_id = approved_suggestion(template_vault, store, qa_id="golden-end", gap_id="gap-end")
    publish_source_candidate(template_vault, store, suggestion_id, page=page)
    set_by_hand(template_vault, BASELINE)
    _commit(template_vault, page, "the wiki's own words\n")

    _runner(template_vault).poll_once()

    outcome = _gate_outcome(template_vault, suggestion_id)
    assert outcome["refusal_reason"] == "merge_conflicted"
    assert f"{TOPIC}/café notes.md" in str(outcome["reason"])


@pytest.mark.parametrize(("spoil", "reason", "cause"), CANNOT_BE_MERGED)
def test_a_source_that_cannot_be_merged_leaves_nothing_for_the_next_pass(
    template_vault: Path, spoil: Callable[[Path, str], None], reason: str, cause: str
) -> None:
    _suggestion_id, branch = _published_source(template_vault)
    spoil(template_vault, branch)
    asked: list[str | None] = []
    runner = _runner(template_vault, _counted(evaluating(NOT_WORSE), asked))
    runner.poll_once()

    assert runner.poll_once().acted is False

    assert asked == []
    assert _heads(template_vault, "loop/c/") == {}
    assert _heads(template_vault, "loop/r/") == {}
    state = _state(template_vault)
    assert branch not in state.cursors
    assert (state.stage, state.candidate_branch) == (LoopStage.failed, None)
    assert state.last_error is not None and reason in state.last_error and cause in state.last_error


def test_a_refusal_the_merge_decided_is_not_stamped_as_replayable(template_vault: Path) -> None:
    """What refused it is the default branch's state, which the stamped inputs do not hold."""
    suggestion_id, branch = _published_source(template_vault)
    _conflicts(template_vault, branch)

    _runner(template_vault).poll_once()

    assert "inputs" not in _gate_outcome(template_vault, suggestion_id)


def test_a_source_kept_after_a_conflict_is_judged_again_at_the_same_commit(
    template_vault: Path,
) -> None:
    suggestion_id, branch = _published_source(template_vault)
    tip, before = _tip(template_vault, branch), _tip(template_vault, "HEAD")
    _conflicts(template_vault, branch)
    _runner(template_vault).poll_once()
    run_git(template_vault, "checkout", "-q", before, "--", INGESTED_PAGE)
    run_git(template_vault, "commit", "-q", "-m", "the wiki takes its words back")
    run_git(template_vault, "branch", branch, _kept_name(suggestion_id))

    asked: list[str | None] = []
    _runner(template_vault, _counted(evaluating(NOT_WORSE), asked)).poll_once()

    assert asked == [tip]


# --- a reading that is worse ----------------------------------------------------------------------


def test_a_source_that_reads_worse_names_that_reason_and_stays_replayable(
    template_vault: Path,
) -> None:
    suggestion_id, branch = _published_source(template_vault)

    _runner(template_vault, evaluating(WORSE)).poll_once()

    outcome = _gate_outcome(template_vault, suggestion_id)
    assert (outcome["verdict"], outcome["refusal_reason"]) == ("refused", "worse")
    assert (outcome["scalar"], outcome["baseline_scalar"]) == (WORSE, BASELINE)
    assert "inputs" in outcome
    assert branch not in _state(template_vault).cursors


def test_a_refused_source_takes_the_unmerged_result_of_a_killed_pass_with_it(
    template_vault: Path,
) -> None:
    _suggestion_id, branch = _published_source(template_vault)
    _left_by_a_killed_pass(template_vault, branch)

    _runner(template_vault, evaluating(WORSE)).poll_once()

    assert _heads(template_vault, "loop/r/") == {}


# --- files only the evaluation wrote --------------------------------------------------------------


def test_a_collision_of_the_evaluations_own_files_lands_the_sources_own_tip(
    template_vault: Path,
) -> None:
    suggestion_id, branch = _published_source(template_vault)
    tip = _tip(template_vault, branch)
    _the_wiki_took_generation_1(template_vault)

    result = _runner(template_vault, _leaving_the_evaluations_files(NOT_WORSE)).poll_once()

    assert result.decision is LoopDecision.pass_
    assert (template_vault / INGESTED_PAGE).is_file()
    assert json.loads((template_vault / METRICS).read_text(encoding="utf-8"))["of"] == "the wiki"
    assert json.loads((template_vault / MANIFEST).read_text(encoding="utf-8"))["of"] == "the wiki"
    outcome = _gate_outcome(template_vault, suggestion_id)
    assert (outcome["verdict"], outcome["scalar"]) == ("merged", NOT_WORSE)
    assert _heads(template_vault, "loop/r/") == {outcome["ref"]: tip}
    assert VaultVcs(template_vault).is_ancestor(tip, "HEAD")
    assert _state(template_vault).last_scalar == NOT_WORSE
    _assert_clean(template_vault)


def test_a_page_in_conflict_beside_the_evaluations_files_refuses_and_is_the_one_named(
    template_vault: Path,
) -> None:
    suggestion_id, branch = _published_source(template_vault)
    _the_wiki_took_generation_1(template_vault)
    evaluate = _while(
        lambda: _conflicts(template_vault, branch), _leaving_the_evaluations_files(NOT_WORSE)
    )

    _runner(template_vault, evaluate).poll_once()

    outcome = _gate_outcome(template_vault, suggestion_id)
    assert outcome["refusal_reason"] == "merge_conflicted"
    assert INGESTED_PAGE in str(outcome["reason"])
    assert "metrics.jsonl" not in str(outcome["reason"])
    _assert_clean(template_vault)


def test_two_sources_of_a_topic_with_a_non_ascii_name_both_land(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    topic = "récherche"
    for shared in ("support.source_candidate", "support.baseline_moved", "support.bands"):
        monkeypatch.setattr(f"{shared}.TOPIC", topic)
    # In this order: the paths are renamed by the topic's old name, then the topic itself.
    for name in ("METRICS", "MANIFEST", "TOPIC"):
        monkeypatch.setitem(globals(), name, globals()[name].replace(TOPIC, topic))
    store = LocalFSStore(template_vault)
    create_topic(store, template_vault, topic, principal=TEST_PRINCIPAL)
    records = [
        record
        for gap in ("one", "two")
        for record in gapfill.build_suggestion_records(
            gap_record(gap_id=f"gap-{gap}", qa_id=f"golden-{gap}"),
            [candidate_source()],
            proposer_version=1,
        )
    ]
    seed_suggestions(store, template_vault, records)
    for record in records:
        gapfill.apply_decision(
            store, template_vault, topic, record.suggestion_id, decision="approve"
        )
        page = f"{topic}/{record.qa_id}.md"
        publish_source_candidate(template_vault, store, record.suggestion_id, page=page)
    set_by_hand(template_vault, BASELINE)
    runner = _runner(template_vault, _leaving_the_evaluations_files(NOT_WORSE))

    endings = [runner.poll_once().decision, runner.poll_once().decision]

    assert endings == [LoopDecision.pass_, LoopDecision.pass_]
    assert (template_vault / topic / "golden-one.md").is_file()
    assert (template_vault / topic / "golden-two.md").is_file()


# --- a pass that was killed, and a failure of git -------------------------------------------------


def _left_by_a_killed_pass(vault: Path, branch: str) -> str:
    """The result branch of an earlier evaluation of ``branch``, fetched and never merged."""
    result_branch = f"loop/r/{_tip(vault, branch)[:12]}"
    left = run_git(
        vault, "commit-tree", f"{branch}^{{tree}}", "-p", branch, "-m", "an earlier evaluation"
    ).strip()
    run_git(vault, "branch", result_branch, left)
    return result_branch


def test_a_result_branch_left_by_a_killed_pass_is_replaced_and_the_source_lands(
    template_vault: Path,
) -> None:
    suggestion_id, branch = _published_source(template_vault)
    result_branch = _left_by_a_killed_pass(template_vault, branch)
    left = _tip(template_vault, result_branch)

    result = _runner(template_vault).poll_once()

    assert result.decision is LoopDecision.pass_
    assert _suggestion(template_vault, suggestion_id).status == "ingested"
    assert _tip(template_vault, result_branch) != left


def test_a_merge_git_fails_for_another_cause_leaves_the_source_waiting_and_the_vault_clean(
    template_vault: Path,
) -> None:
    suggestion_id, branch = _published_source(template_vault)
    tip = _tip(template_vault, branch)
    in_the_way = template_vault / INGESTED_PAGE
    in_the_way.parent.mkdir(parents=True, exist_ok=True)
    in_the_way.write_text("a draft nobody committed\n", encoding="utf-8")

    with pytest.raises(KnoticaError) as failed:
        _runner(template_vault).poll_once()

    assert failed.value.code is ErrorCode.GIT_ERROR
    assert INGESTED_PAGE in failed.value.message and "still pending" in failed.value.message
    assert _heads(template_vault, "loop/c/") == {branch: tip}
    assert _suggestion(template_vault, suggestion_id).gate_outcome is None
    state = _state(template_vault)
    assert state.stage is LoopStage.failed and branch not in state.cursors
    assert VaultVcs(template_vault).is_merge_in_progress() is False
    assert in_the_way.read_text(encoding="utf-8") == "a draft nobody committed\n"

    in_the_way.unlink()
    assert _runner(template_vault).poll_once().decision is LoopDecision.pass_


def _refusing_the_stamp(vault: Path, hooks: Path) -> None:
    """Have git refuse the one commit that records what the gate decided on a suggestion."""
    hook = hooks / "commit-msg"
    hook.parent.mkdir()
    hook.write_text('#!/bin/sh\n! grep -q "gate refused suggestion" "$1"\n', encoding="utf-8")
    hook.chmod(0o755)
    run_git(vault, "config", "core.hooksPath", str(hooks))


def _spoils_nothing(_vault: Path, _branch: str) -> None:
    pass


@pytest.mark.parametrize("refused_before", [False, True], ids=["first refusal", "refused before"])
@pytest.mark.parametrize(
    ("evaluate", "spoil"),
    [
        pytest.param(evaluating(WORSE), _spoils_nothing, id="worse"),
        pytest.param(_failing, _spoils_nothing, id="failed"),
        pytest.param(evaluating(NOT_WORSE), _conflicts, id="conflict"),
    ],
)
def test_a_source_waits_unchanged_when_git_refuses_the_commit_that_records_its_refusal(
    template_vault: Path,
    tmp_path: Path,
    evaluate: Callable[..., object],
    spoil: Callable[[Path, str], None],
    refused_before: bool,
) -> None:
    suggestion_id, branch = _published_source(template_vault)
    spoil(template_vault, branch)
    if refused_before:
        _keep_an_older_tip(template_vault, _kept_name(suggestion_id))
    before = _heads(template_vault, "loop/")
    _refusing_the_stamp(template_vault, tmp_path / "hooks")

    with pytest.raises(KnoticaError):
        _runner(template_vault, evaluate).poll_once()

    assert _heads(template_vault, "loop/") == before
    assert _suggestion(template_vault, suggestion_id).gate_outcome is None
    _assert_clean(template_vault)

    run_git(template_vault, "config", "--unset", "core.hooksPath")
    assert _runner(template_vault, evaluate).poll_once().branch == branch
    assert _heads(template_vault, "loop/c/") == {}


def _keep_an_older_tip(vault: Path, kept: str) -> None:
    """An earlier refusal of the source, on a history its present tip does not contain."""
    older = run_git(vault, "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "an earlier try")
    run_git(vault, "branch", kept, older.strip())


# --- an evaluation that failed --------------------------------------------------------------------


def test_a_source_whose_evaluation_failed_is_kept_whole_with_its_reason_and_no_reading(
    template_vault: Path,
) -> None:
    suggestion_id, branch = _published_source(template_vault)
    tip = _tip(template_vault, branch)

    result = _runner(template_vault, _failing).poll_once()

    assert (result.acted, result.decision, result.scalar) == (True, LoopDecision.fail, None)
    assert "evaluation_failed: the judge gave no answer" in result.message
    assert _heads(template_vault, "loop/x/") == {_kept_name(suggestion_id): tip}
    outcome = _gate_outcome(template_vault, suggestion_id)
    assert (outcome["verdict"], outcome["refusal_reason"]) == ("refused", "evaluation_failed")
    assert (outcome["scalar"], outcome["baseline_scalar"]) == (None, None)
    assert outcome["reason"] == "evaluation failed: the judge gave no answer"
    assert "inputs" not in outcome, "a new submission always runs the gate"
    assert _suggestion(template_vault, suggestion_id).status == "approved"


def test_a_source_whose_evaluation_failed_is_paid_for_once(template_vault: Path) -> None:
    _suggestion_id, branch = _published_source(template_vault)
    before = _state(template_vault).last_scalar
    asked: list[str | None] = []
    runner = _runner(template_vault, _counted(_failing, asked))
    runner.poll_once()

    assert runner.poll_once().acted is False

    assert len(asked) == 1
    state = _state(template_vault)
    assert branch not in state.cursors
    assert (state.stage, state.candidate_branch) == (LoopStage.failed, None)
    assert state.last_error == "evaluation_failed: the judge gave no answer"
    assert state.last_scalar == before


def test_a_failed_evaluation_is_recorded_as_the_gates_verdict(template_vault: Path) -> None:
    _published_source(template_vault)
    agent = Principal("agent", "claude-code", "mcp")

    _runner(template_vault, _failing, principal=agent).poll_once()

    for path in (loop_state_path(TOPIC), gapfill.suggestions_path(TOPIC)):
        kind = "--format=%(trailers:key=Knotica-Principal-Kind,valueonly)"
        assert run_git(template_vault, "log", "-1", kind, "--", path).strip() == "gate", path


def test_an_evaluation_that_failed_without_words_is_named_by_its_error(
    template_vault: Path,
) -> None:
    suggestion_id, _branch = _published_source(template_vault)

    def _times_out(_topic: str, _source_root: Path, _ref: str | None) -> object:
        raise TimeoutError

    _runner(template_vault, _times_out).poll_once()

    reason = _gate_outcome(template_vault, suggestion_id)["reason"]
    assert reason == "evaluation failed: TimeoutError"


@pytest.mark.parametrize(
    ("words", "told"),
    [
        pytest.param("the judge\u2028gave no answer", "the judge gave no answer", id="U+2028"),
        pytest.param("the judge\u2029gave no answer", "the judge gave no answer", id="U+2029"),
        pytest.param("the judge\x85gave no answer", "the judge gave no answer", id="U+0085"),
        pytest.param("the judge\ngave no answer", "the judge gave no answer", id="line feed"),
        pytest.param("no answer: \udcff", "no answer: \\udcff", id="lone surrogate"),
        pytest.param("\u2028", "RuntimeError", id="a line break alone"),
    ],
)
def test_the_words_of_a_failed_evaluation_never_break_the_suggestions_file(
    template_vault: Path, words: str, told: str
) -> None:
    suggestion_id, _branch = _published_source(template_vault)

    def _fails_saying(_topic: str, _source_root: Path, _ref: str | None) -> object:
        raise RuntimeError(words)

    runner = _runner(template_vault, _fails_saying)
    result = runner.poll_once()

    assert f"evaluation_failed: {told}" in result.message
    assert _gate_outcome(template_vault, suggestion_id)["reason"] == f"evaluation failed: {told}"
    assert _state(template_vault).last_error == f"evaluation_failed: {told}"
    assert runner.poll_once().acted is False


@pytest.mark.parametrize("character", ["\u2028", "\u2029", "\u0085", "\ud800"])
def test_a_regressed_question_never_breaks_the_suggestions_file(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch, character: str
) -> None:
    suggestion_id, _branch = _published_source(template_vault)
    manifest = {
        "held_out_delta": {"per_id": {f"qa{character}1": {"quality_delta": -0.4}}},
        "per_example": [
            {"id": f"qa{character}1", "question": f"What is{character}asked?", "quality": 0.1}
        ],
    }
    monkeypatch.setattr(
        "knotica.core.gap_classifier.read_regression_manifest", lambda *_args: manifest
    )

    _runner(template_vault, evaluating(WORSE)).poll_once()

    (row,) = _gate_outcome(template_vault, suggestion_id)["regressed_questions"]
    assert character not in row["qa_id"] + row["question"]
    assert row["question"].startswith("What is")


def test_a_refusal_drops_the_cursor_an_earlier_pass_left_on_the_source(
    template_vault: Path,
) -> None:
    _suggestion_id, branch = _published_source(template_vault)
    cursors = {branch: "0" * 40, "loop/c/another": "1" * 40}
    write_loop_state(
        LocalFSStore(template_vault),
        template_vault,
        _state(template_vault).model_copy(update={"cursors": cursors}),
        principal=TEST_PRINCIPAL,
    )

    _runner(template_vault, _failing).poll_once()

    assert _state(template_vault).cursors == {"loop/c/another": "1" * 40}


# --- a source nobody approves any more ------------------------------------------------------------


def _withdraw(vault: Path, suggestion_id: str) -> None:
    gapfill.apply_decision(
        LocalFSStore(vault), vault, TOPIC, suggestion_id, decision="withdraw", reason="not wanted"
    )


def test_a_source_with_no_approved_suggestion_ends_without_an_evaluation(
    template_vault: Path,
) -> None:
    suggestion_id, branch = _published_source(template_vault)
    tip = _tip(template_vault, branch)
    _withdraw(template_vault, suggestion_id)
    asked: list[str | None] = []

    result = _runner(template_vault, _counted(evaluating(NOT_WORSE), asked)).poll_once()

    assert asked == []
    assert (result.acted, result.decision, result.scalar) == (True, LoopDecision.fail, None)
    assert _heads(template_vault, "loop/c/") == {}
    assert _heads(template_vault, "loop/x/") == {_kept_name(suggestion_id): tip}
    outcome = _gate_outcome(template_vault, suggestion_id)
    assert (outcome["refusal_reason"], outcome["scalar"]) == ("suggestion_not_approved", None)
    assert "pending" in str(outcome["reason"])
    assert "inputs" not in outcome
    assert _suggestion(template_vault, suggestion_id).status == "pending"


def test_a_source_whose_suggestion_is_gone_is_kept_and_leaves_the_queue(
    template_vault: Path,
) -> None:
    suggestion_id, branch = _published_source(template_vault)
    tip = _tip(template_vault, branch)
    _commit(template_vault, gapfill.suggestions_path(TOPIC), "")

    result = _runner(template_vault).poll_once()

    assert "suggestion_not_approved" in result.message
    assert _heads(template_vault, "loop/c/") == {}
    assert _heads(template_vault, "loop/x/") == {_kept_name(suggestion_id): tip}


def test_a_source_whose_approval_is_withdrawn_during_the_evaluation_is_not_merged(
    template_vault: Path,
) -> None:
    suggestion_id, branch = _published_source(template_vault)
    tip = _tip(template_vault, branch)
    evaluate = _while(lambda: _withdraw(template_vault, suggestion_id), evaluating(NOT_WORSE))

    result = _runner(template_vault, evaluate).poll_once()

    assert (result.decision, result.scalar) == (LoopDecision.fail, NOT_WORSE)
    assert not VaultVcs(template_vault).is_ancestor(tip, "HEAD")
    assert _heads(template_vault, "loop/x/") == {_kept_name(suggestion_id): tip}
    outcome = _gate_outcome(template_vault, suggestion_id)
    assert outcome["refusal_reason"] == "suggestion_not_approved"
    assert (outcome["scalar"], outcome["baseline_scalar"]) == (NOT_WORSE, BASELINE)
    assert "inputs" not in outcome


# --- a vault that cannot be written now -----------------------------------------------------------


@pytest.mark.parametrize(
    "evaluate",
    [
        pytest.param(evaluating(NOT_WORSE), id="not worse"),
        pytest.param(evaluating(WORSE), id="worse"),
        pytest.param(_failing, id="failed"),
    ],
)
def test_a_source_waits_unchanged_when_the_checkout_moved_while_it_was_evaluated(
    template_vault: Path, evaluate: Callable[..., object]
) -> None:
    suggestion_id, branch = _published_source(template_vault)
    tip = _tip(template_vault, branch)
    default = VaultVcs(template_vault).default_branch()
    moves = _while(lambda: run_git(template_vault, "checkout", "-q", "-b", "a-draft"), evaluate)

    with pytest.raises(KnoticaError) as waits:
        _runner(template_vault, moves).poll_once()

    assert waits.value.code is ErrorCode.GIT_ERROR
    assert VaultVcs(template_vault).current_branch() == "a-draft"
    assert _tip(template_vault, "a-draft") == _tip(template_vault, default)
    assert _heads(template_vault, "loop/") == {branch: tip}
    assert _suggestion(template_vault, suggestion_id).gate_outcome is None

    run_git(template_vault, "checkout", "-q", default)
    assert _runner(template_vault).poll_once().decision is LoopDecision.pass_
