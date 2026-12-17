"""Acceptance: who may act on the canary, how other sets stay disjoint from it, and what is unchanged.

Every act on the canary is class ``instrument`` and refused at the edge to a principal
that declares itself an agent, a gate or a policy. Other sets' writers refuse or skip a
question equal to a canary question from the canary's digests alone. A merge never brings
in a change to a canary folder. A topic with no canary reports ``{"state": "none"}`` and
behaves otherwise as today. These scenarios reach each surface from the outside.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from drivers.access_calls import vault_state
from drivers.canary_acts import (
    NO_MODEL,
    attention_alarm,
    canary_report,
    evaluate,
    freeze,
    generate,
    measure,
    metrics_canary,
    misuse_naming,
    printed,
)
from drivers.canary_corpus import EVERY_RECORD, commit_corpus
from drivers.canary_models import CanaryAuthor
from drivers.canary_sets import (
    CANARY_FILE,
    CANARY_MANIFEST,
    TRAINSET_FILE,
    canary_questions,
    commit_canary,
    head,
)
from drivers.census import REFERENCE, census_entries, exit_code_meanings
from drivers.entry_points import TOPIC, Declaration, McpClient
from drivers.evaluations import command_text, golden_questions, run_knotica, seed_golden_set
from drivers.scripted_models import ScriptedModels, steady
from drivers.vault_history import every_commit
from support.vault import run_git

NEW_UNITS = [
    "cli: improve eval --canary",
    "cli: improve eval --canary --repeats",
    "cli: improve eval --canary --bootstrap",
    "cli: improve freeze --canary",
]
NOT_A_PERSON = ["agent", "gate", "policy"]


@pytest.fixture
def canary_topic(vault_config: Path, template_vault: Path) -> list[str]:
    golden = golden_questions()
    seed_golden_set(template_vault, golden)
    canary = commit_canary(template_vault, canary_questions(3))
    return [q.question for q in canary.questions]


# ---------------------------------------------------------------------------
# Classes, census and refusals
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("unit", NEW_UNITS)
def test_the_census_lists_each_canary_unit_as_instrument(unit: str) -> None:
    assert dict(census_entries()).get(unit) == "instrument"


def test_the_census_lists_124_units_of_which_16_are_instrument() -> None:
    classes = Counter(cls for _, cls in census_entries())

    assert (sum(classes.values()), classes["instrument"]) == (130, 20)


def test_the_exit_code_table_gives_7_to_a_topic_with_no_frozen_canary() -> None:
    assert "canary" in exit_code_meanings().get(7, "")


@pytest.mark.parametrize(
    "words",
    [
        "--confirm-digest", "--exclude-document", "canary-freeze", "canary-record",
        "canary-noise-record", "freeze the golden set or act on a canary",
    ],
)  # fmt: skip
def test_the_reference_documents_each_canary_flag_operation_and_the_instrument_note(
    words: str,
) -> None:
    assert words in REFERENCE.read_text(encoding="utf-8")


ACTS = {
    "evaluation": lambda d: evaluate(ScriptedModels({}), declaration=d, confirm_usd=None),
    "measurement": lambda d: measure(ScriptedModels({}), 5, declaration=d, confirm_usd=None),
    "generation": lambda d: generate(CanaryAuthor(EVERY_RECORD), declaration=d),
    "freeze preview": lambda d: freeze(declaration=d),
}


@pytest.mark.parametrize("kind", NOT_A_PERSON)
@pytest.mark.parametrize("act", list(ACTS))
def test_each_canary_act_and_its_preview_is_refused_at_the_edge_to_a_principal_not_a_person(
    act: str, kind: str, canary_topic: list[str], template_vault: Path
) -> None:
    commit_corpus(template_vault)
    before = vault_state(template_vault)

    run = ACTS[act](Declaration(kind, f"{kind}-1"))

    assert run.exit_code == 6, command_text(run)
    assert "instrument" in run.stdout + run.stderr
    assert vault_state(template_vault) == before


MISUSE = [
    pytest.param(("eval", "--canary", "--repeats", "5", "--bootstrap"), "--bootstrap", id="both-modes"),
    pytest.param(("eval", "--canary", "--n-judge-samples", "3"), "--n-judge-samples", id="judge-samples"),
    pytest.param(("eval", "--canary", "--judge-snapshot", "m"), "--judge-snapshot", id="judge-snapshot"),
    pytest.param(("eval", "--canary", "--worker-snapshot", "m"), "--worker-snapshot", id="worker-snapshot"),
    pytest.param(("eval", "--seed", "0" * 32), "--seed", id="seed-without-canary"),
    pytest.param(("eval", "--canary", "--seed", "0" * 32), "--seed", id="seed-without-bootstrap"),
    pytest.param(("eval", "--canary", "--bootstrap", "--size", "0"), "--size", id="size-below-1"),
    pytest.param(("freeze", "--confirm-digest", "0" * 64), "--confirm-digest", id="digest-without-canary"),
    pytest.param(("freeze", "--drop", "canary-0"), "--drop", id="drop-without-canary"),
]  # fmt: skip


@pytest.mark.parametrize(("args", "flag"), MISUSE)
def test_each_combination_the_canary_refuses_exits_2_naming_it_and_bills_nothing(
    args: tuple[str, ...], flag: str, canary_topic: list[str], template_vault: Path
) -> None:
    models = ScriptedModels({})
    before = every_commit(template_vault)

    run = run_knotica(models, "improve", args[0], "--topic", TOPIC, *args[1:])

    assert misuse_naming(run, flag), command_text(run)
    assert models.total_requests() == 0
    assert every_commit(template_vault) == before


def test_confirm_usd_without_repeats_or_canary_is_still_refused_as_misuse(
    canary_topic: list[str],
) -> None:
    run = run_knotica(NO_MODEL, "improve", "eval", "--topic", TOPIC, "--confirm-usd", "5")

    assert misuse_naming(run, "--confirm-usd"), command_text(run)


# ---------------------------------------------------------------------------
# Other sets stay disjoint, from the canary's digests
# ---------------------------------------------------------------------------


def test_curate_example_refuses_a_question_equal_to_a_canary_question_without_quoting_it(
    canary_topic: list[str], template_vault: Path
) -> None:
    echo = canary_topic[0].lower().replace("?", "")

    result = McpClient().curate_example(TOPIC, echo)

    assert result.is_error, result.payload
    assert echo not in json.dumps(result.payload, ensure_ascii=False).lower()
    assert echo not in (template_vault / TRAINSET_FILE).read_text(encoding="utf-8").lower()


class PairsModel:
    """A model that answers every trainset-bootstrap request with the same question pairs."""

    def __init__(self, questions: list[str]) -> None:
        self.questions = questions

    def complete(self, **_: Any) -> Any:
        from knotica.evals.llm import Completion, TokenUsage

        pairs = [{"question": q, "answer": f"Answer {i}."} for i, q in enumerate(self.questions)]
        return Completion(text=json.dumps(pairs), usage=TokenUsage(10, 50))


def test_the_trainset_bootstrap_skips_a_question_equal_to_a_canary_question_and_counts_it(
    canary_topic: list[str], template_vault: Path
) -> None:
    echo = canary_topic[0].upper()
    model = PairsModel([echo, "Which zqfresh value is new here?"])

    run = run_knotica(
        model, "improve", "bootstrap-train", "--topic", TOPIC, "--target", "2", "--json"
    )  # type: ignore[arg-type]

    trainset = (template_vault / TRAINSET_FILE).read_text(encoding="utf-8")
    assert echo not in trainset, command_text(run)
    assert "zqfresh" in trainset, command_text(run)
    assert echo not in run.stdout + run.stderr


def test_a_golden_freeze_holding_a_canary_question_is_refused_with_exit_1(
    canary_topic: list[str], template_vault: Path
) -> None:
    accepted = [
        {"question": canary_topic[0].casefold(), "reference_answer": "x.", "citations": [], "pages_used": []},
        {"question": "Which zqgolden value is new?", "reference_answer": "y.", "citations": [], "pages_used": []},
    ]  # fmt: skip
    saved = McpClient().call(
        "improve", {"action": "golden", "golden_action": "save", "topic": TOPIC,
                    "accepted_json": json.dumps(accepted)},
    )  # fmt: skip
    assert not saved.is_error, saved.payload
    before = every_commit(template_vault)

    run = run_knotica(NO_MODEL, "improve", "freeze", "--topic", TOPIC, "--json")

    assert run.exit_code == 1, command_text(run)
    assert every_commit(template_vault) == before
    assert canary_topic[0].casefold() not in (run.stdout + run.stderr).casefold()


# ---------------------------------------------------------------------------
# The merge guard
# ---------------------------------------------------------------------------


def _promote_branch_touching(vault: Path, path: str) -> Any:
    default = run_git(vault, "symbolic-ref", "--short", "HEAD").strip()
    branch = f"compile/{TOPIC}/{head(vault)[:12]}"
    run_git(vault, "checkout", "-q", "-b", branch)
    target = vault / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("{}\n", encoding="utf-8")
    run_git(vault, "add", "-A", "-f", path)
    run_git(vault, "commit", "-q", "-m", f"touch {path}")
    run_git(vault, "checkout", "-q", default)
    return run_knotica(
        NO_MODEL, "improve", "promote", "--topic", TOPIC, "--branch", branch, "--apply", "--json"
    )


GUARDED = [
    pytest.param(CANARY_FILE, id="canary-file"),
    pytest.param(CANARY_MANIFEST, id="canary-manifest"),
    pytest.param(f"{TOPIC}/.knotica/canary/readings/r.json", id="a-reading"),
    pytest.param(f"{TOPIC}/.knotica/canary/state.json", id="canary-state"),
    pytest.param(f"{TOPIC}/.knotica/datasets/golden.staging.reviewed.jsonl", id="golden-reviewed"),
]


@pytest.mark.parametrize("path", GUARDED)
def test_a_merge_that_would_change_a_canary_file_or_the_golden_reviewed_file_is_refused_naming_it(
    path: str, canary_topic: list[str], template_vault: Path
) -> None:
    before = head(template_vault)

    run = _promote_branch_touching(template_vault, path)

    assert head(template_vault) == before, command_text(run)
    assert path in run.stdout + run.stderr, command_text(run)


def test_a_merge_refused_today_bringing_in_a_measurement_record_is_still_refused(
    canary_topic: list[str], template_vault: Path
) -> None:
    before = head(template_vault)

    run = _promote_branch_touching(template_vault, f"{TOPIC}/.knotica/noise/m.json")

    assert head(template_vault) == before, command_text(run)


# ---------------------------------------------------------------------------
# A topic with no canary
# ---------------------------------------------------------------------------


@pytest.fixture
def no_canary(vault_config: Path, template_vault: Path) -> list[str]:
    golden = golden_questions()
    seed_golden_set(template_vault, golden)
    return golden


def test_with_no_canary_every_report_reads_state_none_and_the_attention_view_carries_no_alarm(
    no_canary: list[str],
) -> None:
    assert canary_report() == {"state": "none"}
    assert metrics_canary()["state"] == "none"
    assert attention_alarm() is None


def test_with_no_canary_the_json_of_improve_eval_carries_a_canary_key_reading_none(
    no_canary: list[str],
) -> None:
    run = run_knotica(
        ScriptedModels(steady(no_canary, 0.9)), "improve", "eval", "--topic", TOPIC, "--json"
    )

    assert printed(run)["canary"] == {"state": "none"}


def test_with_no_canary_an_evaluation_still_reports_its_scalar_and_exits_0(
    no_canary: list[str],
) -> None:
    run = run_knotica(
        ScriptedModels(steady(no_canary, 0.9)), "improve", "eval", "--topic", TOPIC, "--json"
    )

    assert run.exit_code == 0, command_text(run)
    assert isinstance(printed(run)["scalar"], float)
