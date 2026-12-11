"""Acceptance: a repeat run has one way in, previews its cost, and bills only what was confirmed.

``--repeats`` on ``improve eval`` is the only entry to the repeat mode. Without
``--confirm-usd`` it previews what the run would cost and stops; with it, the run bills
at most the confirmed amount (plus one repeat's overrun of its estimate), holds the
per-run ceilings for each repeat, and keeps what completed repeats it can. These
scenarios drive the command against scripted models that count every request, and
read what the vault holds afterwards.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drivers.access_calls import published_parameters
from drivers.bands import GENEROUS_USD, tracked_state
from drivers.census import REFERENCE
from drivers.entry_points import TOPIC, run_cli
from drivers.evaluations import (
    command_text,
    default_branch_commits_since,
    golden_questions,
    head,
    loop_pass,
    repeat_run,
    run_knotica,
    seed_golden_set,
)
from drivers.noise_records import read_record
from drivers.scripted_models import (
    ANSWERER_MODEL,
    JUDGE_MODEL,
    UNPRICED_MODEL,
    ScriptedModels,
    Usage,
    steady,
    wobbling,
)

REPEATS = 5


@pytest.fixture
def questions(vault_config: Path, template_vault: Path) -> list[str]:
    asked = golden_questions()
    seed_golden_set(template_vault, asked)
    return asked


@pytest.fixture
def recorded_evaluation(questions: list[str], template_vault: Path) -> ScriptedModels:
    """The topic's most recent evaluation recorded in the vault, by a loop pass, with the pinned models.

    The returned stand-in's ledger holds exactly that evaluation's requests.
    """
    models = ScriptedModels(steady(questions, 0.9))
    first = loop_pass(models, template_vault, "--no-arena")
    assert first.exit_code == 0, command_text(first)
    return models


# ---------------------------------------------------------------------------
# One way in
# ---------------------------------------------------------------------------

MISUSE = [
    pytest.param(("--repeats", "1", "--confirm-usd", GENEROUS_USD), id="one-repeat"),
    pytest.param(("--repeats", "0"), id="no-repeats"),
    pytest.param(("--repeats", "-3"), id="negative-repeats"),
    pytest.param(("--repeats", "two"), id="repeats-not-a-number"),
    pytest.param(("--repeats", "5", "--bootstrap"), id="repeats-with-bootstrap"),
    pytest.param(("--confirm-usd", GENEROUS_USD), id="confirmation-without-repeats"),
    pytest.param(("--repeats", "5", "--confirm-usd", "0"), id="confirmation-of-nothing"),
    pytest.param(("--repeats", "5", "--confirm-usd", "-2"), id="negative-confirmation"),
    pytest.param(("--repeats", "5", "--confirm-usd", "lots"), id="confirmation-not-an-amount"),
]


@pytest.mark.parametrize("flags", MISUSE)
def test_a_misused_repeat_flag_exits_2_having_made_no_request_and_written_nothing(
    flags: tuple[str, ...], questions: list[str], template_vault: Path
) -> None:
    models = ScriptedModels(wobbling(questions))
    before = tracked_state(template_vault)

    run = run_knotica(models, "improve", "eval", "--topic", TOPIC, "--json", *flags)

    assert run.exit_code == 2, command_text(run)
    assert models.total_requests() == 0
    assert tracked_state(template_vault) == before


@pytest.mark.parametrize("flag", ["--repeats", "--confirm-usd"])
def test_the_eval_help_lists_the_repeat_flags(flag: str, isolated_home: Path) -> None:
    help_text = run_cli("improve", "eval", "--help").stdout

    assert flag in help_text


@pytest.mark.parametrize("flag", ["--repeats", "--confirm-usd"])
def test_the_reference_documents_the_repeat_flags(flag: str) -> None:
    assert flag in REFERENCE.read_text(encoding="utf-8")


def test_no_published_mcp_tool_takes_a_number_of_repeats_or_a_confirmed_amount(
    isolated_home: Path,
) -> None:
    offering = {
        tool: names & {"repeats", "confirm_usd"}
        for tool, names in published_parameters().items()
        if names & {"repeats", "confirm_usd"}
    }

    assert offering == {}


# ---------------------------------------------------------------------------
# The preview
# ---------------------------------------------------------------------------


def test_without_a_confirmation_the_repeat_mode_previews_and_exits_0_with_no_request_and_no_write(
    questions: list[str], template_vault: Path
) -> None:
    models = ScriptedModels(wobbling(questions))
    before = tracked_state(template_vault)

    run = repeat_run(models, REPEATS)

    assert run.exit_code == 0, command_text(run)
    assert models.total_requests() == 0
    assert tracked_state(template_vault) == before
    preview = run.json()
    assert preview["preview"] is True
    assert (preview["topic"], preview["corpus_ref"]) == (TOPIC, f"git:{head(template_vault)}")
    assert (preview["questions"], preview["repeats_asked"]) == (len(questions), REPEATS)
    assert {"max_usd", "max_total_tokens", "estimated_usd", "estimate_basis"} <= set(preview)
    assert JUDGE_MODEL in run.stdout and ANSWERER_MODEL in run.stdout


def test_with_no_recorded_evaluation_the_preview_estimates_each_repeat_at_its_usd_ceiling(
    questions: list[str],
) -> None:
    run = repeat_run(ScriptedModels(wobbling(questions)), 4, "--max-usd", "0.25")

    assert run.exit_code == 0, command_text(run)
    preview = run.json()
    assert preview["estimate_basis"] == "ceiling"
    assert float(preview["max_usd"]) == pytest.approx(0.25)
    assert float(preview["estimated_usd"]) == pytest.approx(1.0)


def test_after_an_evaluation_with_the_same_models_the_preview_reprices_its_recorded_tokens(
    recorded_evaluation: ScriptedModels,
) -> None:
    one_evaluation_usd = recorded_evaluation.priced_usd()

    run = repeat_run(recorded_evaluation, REPEATS)

    assert run.exit_code == 0, command_text(run)
    preview = run.json()
    assert preview["estimate_basis"] == "last-evaluation"
    assert float(preview["estimated_usd"]) == pytest.approx(REPEATS * one_evaluation_usd, rel=1e-6)


def test_a_preview_for_another_judge_than_the_last_evaluations_estimates_at_the_ceiling(
    recorded_evaluation: ScriptedModels,
) -> None:
    run = repeat_run(
        recorded_evaluation, REPEATS, "--judge-snapshot", ANSWERER_MODEL, "--max-usd", "0.5"
    )

    assert run.exit_code == 0, command_text(run)
    preview = run.json()
    assert preview["estimate_basis"] == "ceiling"
    assert float(preview["estimated_usd"]) == pytest.approx(2.5)


# ---------------------------------------------------------------------------
# Confirmation, prices and ceilings
# ---------------------------------------------------------------------------


def test_a_confirmed_amount_below_the_estimate_exits_1_naming_both_before_any_request(
    questions: list[str], template_vault: Path
) -> None:
    models = ScriptedModels(wobbling(questions))
    before = tracked_state(template_vault)

    run = repeat_run(models, REPEATS, "--max-usd", "0.5", confirm_usd="0.75")

    assert run.exit_code == 1, command_text(run)
    assert models.total_requests() == 0
    assert tracked_state(template_vault) == before
    named = run.stderr + run.stdout
    assert "0.75" in named and "2.5" in named, named


@pytest.mark.parametrize("flag", ["--judge-snapshot", "--worker-snapshot"])
def test_a_model_the_price_table_does_not_price_exits_2_naming_it_before_any_request(
    flag: str, questions: list[str], template_vault: Path
) -> None:
    models = ScriptedModels(wobbling(questions))
    before = tracked_state(template_vault)

    run = repeat_run(models, REPEATS, flag, UNPRICED_MODEL, confirm_usd=GENEROUS_USD)

    assert run.exit_code == 2, command_text(run)
    assert models.total_requests() == 0
    assert tracked_state(template_vault) == before
    assert UNPRICED_MODEL in run.stderr + run.stdout


def test_a_run_that_would_spend_past_the_confirmed_amount_stops_and_records_its_two_repeats(
    recorded_evaluation: ScriptedModels, questions: list[str], template_vault: Path
) -> None:
    estimate = float(repeat_run(recorded_evaluation, REPEATS).json()["estimated_usd"])
    # Each repeat now costs three times the estimate, so after two repeats one more
    # estimated repeat would take the spend past the confirmed amount.
    models = _costlier(recorded_evaluation, questions, factor=3)

    run = repeat_run(models, REPEATS, confirm_usd=repr(estimate))

    assert run.exit_code == 1, command_text(run)
    assert models.requests_to(ANSWERER_MODEL) == 2 * len(questions), "no third repeat may start"
    record = read_record(template_vault, str(run.json()["record_path"]))
    assert (record["repeats_asked"], record["repeats"]) == (REPEATS, 2)
    assert isinstance(record["stopped_reason"], str) and record["stopped_reason"]


def test_a_run_stopped_after_one_repeat_records_nothing_and_exits_1(
    recorded_evaluation: ScriptedModels, questions: list[str], template_vault: Path
) -> None:
    estimate = float(repeat_run(recorded_evaluation, REPEATS).json()["estimated_usd"])
    models = _costlier(recorded_evaluation, questions, factor=5)
    before = head(template_vault)

    run = repeat_run(models, REPEATS, confirm_usd=repr(estimate))

    assert run.exit_code == 1, command_text(run)
    assert models.requests_to(ANSWERER_MODEL) == len(questions), "no second repeat may start"
    assert default_branch_commits_since(template_vault, before) == []


def test_a_repeat_that_breaches_the_per_run_token_ceiling_is_not_kept_and_the_run_exits_1(
    questions: list[str], template_vault: Path
) -> None:
    before = tracked_state(template_vault)

    run = repeat_run(
        ScriptedModels(wobbling(questions)),
        REPEATS,
        "--max-total-tokens",
        "1000",
        confirm_usd=GENEROUS_USD,
    )

    assert run.exit_code == 1, command_text(run)
    assert tracked_state(template_vault) == before


def test_a_run_stopped_by_a_failed_request_records_the_repeats_completed_before_it(
    questions: list[str], template_vault: Path
) -> None:
    models = ScriptedModels(wobbling(questions), fail_on_answer=2 * len(questions) + 1)

    run = repeat_run(models, REPEATS, confirm_usd=GENEROUS_USD)

    assert run.exit_code == 1, command_text(run)
    record = read_record(template_vault, str(run.json()["record_path"]))
    assert (record["repeats_asked"], record["repeats"]) == (REPEATS, 2)
    assert isinstance(record["stopped_reason"], str) and record["stopped_reason"]


def _costlier(recorded: ScriptedModels, questions: list[str], *, factor: int) -> ScriptedModels:
    """The same models, reporting ``factor`` times the tokens per request from now on."""
    return ScriptedModels(
        wobbling(questions),
        answerer_usage=Usage(
            recorded.answerer_usage.input_tokens * factor,
            recorded.answerer_usage.output_tokens * factor,
        ),
        judge_usage=Usage(
            recorded.judge_usage.input_tokens * factor,
            recorded.judge_usage.output_tokens * factor,
        ),
    )
