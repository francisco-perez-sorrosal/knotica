# ruff: noqa: F811 -- the fixtures of the other test files are used by name, as parameters
"""A staged set the freeze is certain to refuse is never offered a command to freeze it.

One function of ``freeze`` says what the freeze would refuse for a staged set: the freeze runs it
before it commits and the preview asks it, so what the preview says and what the pasted command
meets cannot differ. These tests drive both from the library over a real temporary vault, then
the whole loop through ``knotica.cli.main``: a run that stopped short of its size, a run that
accepted nothing, and a staged question that a golden question now equals each leave the person
told what stands in the way and what to do, on the table and under ``--json``, with no command
to paste. Every question, answer and quote is invented.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from test_canary_freeze import (  # noqa: F401 -- the fixtures are used by name
    TOPIC as LIBRARY_TOPIC,
    _blind_git as _library_blind_git,
    a_candidate,
    provenance_of,
    put,
    qa_line,
    stage,
    two_candidates,
    vault as library_vault,
)
from test_cli_freeze_canary import (  # noqa: F401 -- the fixtures are used by name
    ANSWER,
    FREEZE,
    GENERATE,
    QUESTION,
    SUPPORT,
    TOPIC,
    USAGE,
    Run,
    _blind_git,
    main,
    model,
    vault,
)

from knotica.cli.common import EXIT_ERROR, EXIT_SUCCESS
from knotica.evals.canary import prompts
from knotica.evals.canary.freeze import (
    FewerAccepted,
    FreezePreview,
    NotDisjoint,
    freeze,
    preview,
)
from knotica.evals.canary.output import RefusalReason
from knotica.evals.canary.seal import DropReason, sheet_path, staging_path
from knotica.evals.canary.staging import read_staging
from knotica.evals.golden.contract import golden_dataset_path
from knotica.evals.llm import API_KEY_ENV_VAR, OAUTH_TOKEN_ENV_VAR, AnthropicClient, Completion
from knotica.store import LocalFSStore
from test_canary_freeze import PERSON, TODAY

#: The records the template vault and the fixture store: each is accepted, none is dropped.
STORED = 5

#: What a preview must never print once the freeze is certain to refuse the set.
COMMAND_WORDS = ("--confirm-digest", "To freeze exactly this set")
DROPPED = json.dumps({"verdict": "drop", "reason": DropReason.NOT_GROUNDED.value})


# --- The library: the preview asks what the freeze runs ---------------------------------------------


def test_a_preview_of_a_set_the_freeze_would_refuse_for_being_short_holds_that_reason(
    library_vault: Path,
) -> None:
    case = stage(library_vault, a_candidate(1), size=2)

    shown = preview(case.store, LIBRARY_TOPIC, (), provenance_of(case.staging))

    assert isinstance(shown, FreezePreview)
    (blocked,) = shown.blocked
    assert blocked.reason is RefusalReason.FEWER_ACCEPTED_THAN_SIZE
    assert blocked.counts == (1, 2)


def test_a_preview_of_a_set_nothing_stands_in_the_way_of_holds_no_reason(
    library_vault: Path,
) -> None:
    case = two_candidates(library_vault)

    shown = preview(case.store, LIBRARY_TOPIC, (), provenance_of(case.staging))

    assert isinstance(shown, FreezePreview) and shown.blocked == ()


def test_a_preview_names_every_reason_the_freeze_would_refuse_for_not_only_the_first(
    library_vault: Path,
) -> None:
    case = stage(library_vault, a_candidate(1), size=2)
    put(
        library_vault,
        golden_dataset_path(LIBRARY_TOPIC),
        qa_line(case.staging.candidates[0].question),
    )

    shown = preview(case.store, LIBRARY_TOPIC, (), provenance_of(case.staging))

    assert isinstance(shown, FreezePreview)
    assert [r.reason for r in shown.blocked] == [
        RefusalReason.FEWER_ACCEPTED_THAN_SIZE,
        RefusalReason.DISJOINTNESS,
    ]


def test_the_freeze_refuses_for_the_first_reason_the_preview_names(library_vault: Path) -> None:
    case = stage(library_vault, a_candidate(1), size=2)
    put(
        library_vault,
        golden_dataset_path(LIBRARY_TOPIC),
        qa_line(case.staging.candidates[0].question),
    )
    shown = preview(case.store, LIBRARY_TOPIC, (), provenance_of(case.staging))
    assert isinstance(shown, FreezePreview)

    refused = case.freeze(shown.summary.digest)

    assert refused == FewerAccepted(accepted=1, size=2)


def test_a_staged_question_a_golden_question_equals_is_blocked_with_the_ids_to_drop(
    library_vault: Path,
) -> None:
    case = two_candidates(library_vault)
    equal, *_ = case.staging.candidates
    put(library_vault, golden_dataset_path(LIBRARY_TOPIC), qa_line(equal.question))

    shown = preview(case.store, LIBRARY_TOPIC, (), provenance_of(case.staging))

    assert isinstance(shown, FreezePreview)
    (blocked,) = shown.blocked
    assert blocked.reason is RefusalReason.DISJOINTNESS
    assert blocked.candidates == (equal.candidate_id,)


def test_the_ids_the_preview_names_to_drop_are_the_ones_whose_drop_clears_the_reason(
    library_vault: Path,
) -> None:
    case = two_candidates(library_vault)
    equal, *_ = case.staging.candidates
    put(library_vault, golden_dataset_path(LIBRARY_TOPIC), qa_line(equal.question))
    shown = preview(case.store, LIBRARY_TOPIC, (), provenance_of(case.staging))
    assert isinstance(shown, FreezePreview)

    cleared = preview(
        case.store, LIBRARY_TOPIC, shown.blocked[0].candidates, provenance_of(case.staging)
    )

    assert isinstance(cleared, FreezePreview) and cleared.blocked == ()


def test_the_refusal_a_freeze_returns_is_still_the_library_value_it_always_was(
    library_vault: Path,
) -> None:
    case = two_candidates(library_vault)
    put(
        library_vault,
        golden_dataset_path(LIBRARY_TOPIC),
        qa_line(case.staging.candidates[0].question),
    )

    refused = freeze(
        case.store,
        library_vault,
        LIBRARY_TOPIC,
        confirmed=case.digest(),
        drops=(),
        provenance=provenance_of(case.staging),
        principal=PERSON,
        today=TODAY,
    )

    assert isinstance(refused, NotDisjoint)


# --- The loop: generation, the preview, the pasted command --------------------------------------------


@dataclass
class Rejecting:
    """A model whose reviewer drops every candidate."""

    def complete(self, *, system: str, **_call: object) -> Completion:
        if system != prompts.GENERATOR_INSTRUCTIONS:
            return Completion(text=DROPPED, usage=USAGE)
        candidate = {
            "question": f"Which {QUESTION} alpha beta gamma delta figure is stated",
            "reference_answer": f"{ANSWER} states seven things",
            "support": f"{SUPPORT} alpha",
        }
        return Completion(text=json.dumps(candidate), usage=USAGE)


@pytest.fixture
def rejecting(monkeypatch: pytest.MonkeyPatch) -> Rejecting:
    scripted = Rejecting()
    monkeypatch.setenv(OAUTH_TOKEN_ENV_VAR, "zzcredentialwordzz")
    monkeypatch.delenv(API_KEY_ENV_VAR, raising=False)
    monkeypatch.setattr(
        AnthropicClient, "complete", lambda _self, *, messages, **call: scripted.complete(**call)
    )
    return scripted


@pytest.fixture
def short(vault: Path, model: Any, main: Callable[..., Run]) -> Run:
    """A generation of a size the four records cannot reach: it ends short, with a set left behind."""
    run = main(*GENERATE, "--size", "40")
    assert run.status == EXIT_ERROR
    return run


def _offers_no_command(run: Run) -> bool:
    return not any(words in run.out for words in COMMAND_WORDS)


def test_a_run_that_stopped_short_of_its_size_does_not_send_the_person_to_the_freeze(
    short: Run, vault: Path
) -> None:
    assert "then preview what you would sign" not in short.out
    assert f"too few accepted to freeze ({STORED} of the size 40)" in short.out
    assert "generate again, or with a smaller --size" in short.out
    assert str(vault) in short.out


def test_a_run_that_stopped_short_prints_no_digest_of_a_set_that_cannot_be_frozen(
    short: Run,
) -> None:
    assert "  digest " not in short.out and "sha256:" not in short.out


def test_the_json_of_a_run_that_stopped_short_still_carries_its_digest(
    vault: Path, model: Any, main: Callable[..., Run]
) -> None:
    run = main(*GENERATE, "--size", "40", "--json")

    assert len(run.document()["digest"]) == 64


def test_the_preview_of_a_short_set_exits_0_and_says_what_stands_in_the_way_and_what_to_do(
    short: Run, main: Callable[..., Run]
) -> None:
    run = main(*FREEZE)

    assert (run.status, run.err) == (EXIT_SUCCESS, "")
    assert _offers_no_command(run)
    assert "Preview only: nothing was written." in run.out
    assert (
        f"The freeze would refuse this set: {STORED} candidates are accepted, fewer than the size 40."
        in run.out
    )
    assert (
        "To fix: generate again, with a larger --confirm-usd if the generation stopped for its amount, or with a smaller --size"
        in run.out
    )


def test_the_json_preview_of_a_short_set_has_no_command_and_lists_the_reasons(
    short: Run, main: Callable[..., Run]
) -> None:
    document = main(*FREEZE, "--json").document()

    assert document["confirm"] is None
    assert document["would_refuse"] == ["fewer-accepted-than-size"]
    assert document["preview"] is True


def test_the_json_preview_of_a_set_that_can_be_frozen_lists_no_reason(
    vault: Path, model: Any, main: Callable[..., Run]
) -> None:
    assert main(*GENERATE, "--size", "1").status == EXIT_SUCCESS

    document = main(*FREEZE, "--json").document()

    assert document["would_refuse"] == []
    assert document["confirm"].startswith("knotica improve freeze --canary")


def test_the_digest_of_a_short_preview_is_refused_by_the_freeze_for_the_reason_the_preview_gave(
    short: Run, main: Callable[..., Run]
) -> None:
    digest = main(*FREEZE, "--json").document()["digest"]

    refused = main(*FREEZE, "--confirm-digest", digest)

    assert refused.status == EXIT_ERROR
    assert f"{STORED} candidates are accepted, fewer than the size 40" in refused.err


def test_the_review_sheet_of_a_short_run_offers_no_command_to_freeze_it(
    short: Run, vault: Path
) -> None:
    sheet = (vault / sheet_path(TOPIC)).read_text(encoding="utf-8")

    assert "--confirm-digest" not in sheet and "To freeze with no drops" not in sheet
    assert "The freeze refuses a short set: generate again, or with a smaller --size." in sheet


def test_a_run_that_accepted_nothing_offers_no_command_and_no_digest_of_nothing(
    vault: Path, rejecting: Rejecting, main: Callable[..., Run]
) -> None:
    generated = main(*GENERATE, "--size", "1")
    previewed = main(*FREEZE)

    assert generated.status == EXIT_ERROR
    assert "too few accepted to freeze (0 of the size 1)" in generated.out
    assert "e3b0c44298fc1c14" not in generated.out + previewed.out
    assert (previewed.status, _offers_no_command(previewed)) == (EXIT_SUCCESS, True)
    assert "0 candidates are accepted, fewer than the size 1." in previewed.out


def test_a_question_a_golden_question_now_equals_blocks_the_command_and_names_what_to_drop(
    vault: Path, model: Any, main: Callable[..., Run]
) -> None:
    assert main(*GENERATE, "--size", "1").status == EXIT_SUCCESS
    staging = read_staging(LocalFSStore(vault), TOPIC)
    assert staging is not None
    equal = staging.candidates[0]
    put(vault, golden_dataset_path(TOPIC), qa_line(equal.question))

    run = main(*FREEZE)

    assert (run.status, run.err) == (EXIT_SUCCESS, "")
    assert _offers_no_command(run)
    assert (
        "The freeze would refuse this set: 1 of the staged questions equals a golden question"
        in run.out
    )
    assert f"--drop {equal.candidate_id}" in run.out
    assert QUESTION not in run.out and ANSWER not in run.out


def test_dropping_what_the_preview_names_gives_a_preview_with_a_command_that_freezes(
    vault: Path, model: Any, main: Callable[..., Run]
) -> None:
    assert main(*GENERATE, "--size", "1").status == EXIT_SUCCESS
    staging = read_staging(LocalFSStore(vault), TOPIC)
    assert staging is not None
    equal = staging.candidates[0]
    put(vault, golden_dataset_path(TOPIC), qa_line(equal.question))

    fixed = main(*FREEZE, "--drop", str(equal.candidate_id))

    assert fixed.status == EXIT_SUCCESS and not _offers_no_command(fixed)
    assert main(*fixed.pasted_command()).status == EXIT_SUCCESS


def test_the_blocked_preview_writes_nothing_and_leaves_the_two_local_files(
    short: Run, vault: Path, main: Callable[..., Run]
) -> None:
    from support.vault import run_git

    before = run_git(vault, "rev-parse", "HEAD"), run_git(vault, "status", "--porcelain")

    main(*FREEZE)

    assert (run_git(vault, "rev-parse", "HEAD"), run_git(vault, "status", "--porcelain")) == before
    assert (vault / staging_path(TOPIC)).exists()


def test_a_refusal_the_cannot_freeze_cases_print_names_no_candidate_text(
    short: Run, main: Callable[..., Run]
) -> None:
    runs = [main(*FREEZE), main(*FREEZE, "--json")]

    assert all(run.leaks() == [] for run in runs)
