"""Acceptance: what every report says of a canary that is stale, unloadable or gone, and a few refusals.

A canary present in its folder is ``frozen`` or ``unloadable`` with the first reason that
holds (``manifest``, then ``seal``, then ``equal-text``); a folder holding neither frozen
file reads ``none``. A canary band adopted on another set is ``stale`` and arms nothing,
so a firing ends at a new freeze or when the band is taken out of use. These scenarios
damage a canary by hand, as an editor or a merge could, and read the reports over MCP.
They also hold the refusal of a model the price table lacks, and ``notes.promote``.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from drivers.canary_acts import (
    GENEROUS_USD,
    adopt,
    canary_report,
    evaluate,
    generate,
    measure,
    metrics_canary,
    reading_of,
)
from drivers.canary_corpus import EVERY_RECORD, commit_corpus
from drivers.canary_models import CanaryAuthor
from drivers.canary_sets import (
    CANARY_FILE,
    CANARY_MANIFEST,
    READINGS_FOLDER,
    TRAINSET_FILE,
    CanaryQuestion,
    append_trainset_row,
    canary_body,
    canary_questions,
    commit_canary,
    commit_paths_removed,
    question_digest,
    write_canary_files,
)
from drivers.canary_world import FALLEN, World, armed_world, grade_canary
from drivers.entry_points import TOPIC, McpClient, _data
from drivers.evaluations import command_text, golden_questions, seed_golden_set
from drivers.scripted_models import UNPRICED_MODEL, ScriptedModels
from drivers.vault_history import every_commit
from support.vault import run_git

# ---------------------------------------------------------------------------
# A stale canary band, and the firings it ends
# ---------------------------------------------------------------------------


@pytest.fixture
def models() -> ScriptedModels:
    return ScriptedModels({})


@pytest.fixture
def armed(models: ScriptedModels, vault_config: Path, template_vault: Path) -> World:
    return armed_world(models, template_vault)


def _fired(models: ScriptedModels, world: World, vault: Path) -> None:
    grade_canary(models, world, FALLEN)
    assert reading_of(models, vault)["alarm"]["state"] == "fired"


def test_a_new_freeze_leaves_the_band_stale_on_another_set_and_ends_a_firing(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    _fired(models, armed, template_vault)

    commit_canary(template_vault, canary_questions(3, "b"), message="freeze another canary")

    report = canary_report()
    assert (report["band"]["state"], report["band"]["reason"]) == ("stale", "canary-set")
    assert (report["alarm"]["state"], report["alarm"]["reason"]) == ("unarmed", "band-stale")


def test_with_no_readable_manifest_the_band_reads_stale_on_another_set_and_looks_are_null(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    write_canary_files(template_vault, None, "{ not json")
    run_git(template_vault, "commit", "-q", "-am", "break the manifest by hand")

    report = canary_report()

    assert (report["band"]["state"], report["band"]["reason"]) == ("stale", "canary-set")
    assert report["looks"] is None


def test_taking_the_canary_band_out_of_use_ends_a_firing(
    models: ScriptedModels, armed: World, template_vault: Path
) -> None:
    _fired(models, armed, template_vault)

    run = adopt(models, template_vault, ["none"])

    report = canary_report()
    assert run.exit_code == 0, command_text(run)
    assert report["band"]["state"] == "none"
    assert (report["alarm"]["state"], report["alarm"]["reason"]) == ("unarmed", "no-band")


# ---------------------------------------------------------------------------
# An unloadable canary, in every report
# ---------------------------------------------------------------------------


def _manifest_missing(vault: Path) -> str:
    commit_canary(vault, canary_questions(3))
    commit_paths_removed(vault, CANARY_MANIFEST)
    return "manifest"


def _manifest_unreadable(vault: Path) -> str:
    commit_canary(vault, canary_questions(3))
    write_canary_files(vault, None, "{ not json")
    run_git(vault, "commit", "-q", "-am", "break the manifest by hand")
    return "manifest"


def _manifest_of_another_split(vault: Path) -> str:
    commit_canary(vault, canary_questions(3), split="held_out")
    return "manifest"


def _manifest_without_its_digests(vault: Path) -> str:
    questions = canary_questions(3)
    commit_canary(vault, questions)
    manifest = json.loads((vault / CANARY_MANIFEST).read_text(encoding="utf-8"))
    del manifest["question_digests"]
    write_canary_files(vault, None, manifest)
    run_git(vault, "commit", "-q", "-am", "drop a manifest field by hand")
    return "manifest"


def _file_missing(vault: Path) -> str:
    commit_canary(vault, canary_questions(3))
    commit_paths_removed(vault, CANARY_FILE)
    return "seal"


def _file_edited(vault: Path) -> str:
    questions = canary_questions(3)
    commit_canary(vault, questions)
    write_canary_files(vault, canary_body(questions[:2]), None)
    run_git(vault, "commit", "-q", "-am", "edit the canary by hand")
    return "seal"


def _two_questions_equal(vault: Path) -> str:
    first, second = canary_questions(2)
    echo = CanaryQuestion(
        first.question.upper(), "The zqanswerecho value.", "canaryecho-s01-body", "zqsupportecho"
    )
    commit_canary(vault, [first, second, echo])
    return "equal-text"


def _equal_to_a_golden_question(vault: Path) -> str:
    golden = golden_questions()[0]
    echo = CanaryQuestion(golden.upper(), "The zqanswergold value.", "canarygold-s01-body", "zqsg")
    commit_canary(vault, [*canary_questions(2), echo])
    return "equal-text"


def _equal_to_a_trainset_row(vault: Path) -> str:
    questions = canary_questions(3)
    commit_canary(vault, questions)
    append_trainset_row(vault, questions[0].question.upper())
    return "equal-text"


def _another_split_and_an_edited_file(vault: Path) -> str:
    questions = canary_questions(3)
    commit_canary(vault, questions, split="held_out")
    write_canary_files(vault, canary_body(questions[:2]), None)
    run_git(vault, "commit", "-q", "-am", "edit the canary by hand")
    return "manifest"


UNLOADABLE: list[Callable[[Path], str]] = [
    _manifest_missing,
    _manifest_unreadable,
    _manifest_of_another_split,
    _manifest_without_its_digests,
    _file_missing,
    _file_edited,
    _two_questions_equal,
    _equal_to_a_golden_question,
    _equal_to_a_trainset_row,
    _another_split_and_an_edited_file,
]


@pytest.fixture
def golden_topic(vault_config: Path, template_vault: Path) -> Path:
    seed_golden_set(template_vault, golden_questions())
    return template_vault


@pytest.mark.parametrize("damage", UNLOADABLE, ids=lambda damage: damage.__name__.strip("_"))
def test_an_unloadable_canary_reads_unloadable_with_the_first_reason_in_every_report(
    damage: Callable[[Path], str], golden_topic: Path
) -> None:
    reason = damage(golden_topic)

    report = canary_report()

    assert (report["state"], report["reason"]) == ("unloadable", reason), report
    assert (report["alarm"]["state"], report["alarm"]["reason"]) == (
        "unarmed",
        "canary-unloadable",
    )
    assert (metrics_canary()["state"], metrics_canary()["reason"]) == ("unloadable", reason)


@pytest.mark.parametrize(
    "damage",
    [_manifest_of_another_split, _file_edited, _equal_to_a_trainset_row],
    ids=["manifest", "seal", "equal-text"],
)
def test_an_unloadable_canary_refuses_its_measurement_with_exit_1_naming_the_reason(
    damage: Callable[[Path], str], golden_topic: Path
) -> None:
    reason = damage(golden_topic)
    models = ScriptedModels({})

    run = measure(models, 5)

    assert run.exit_code == 1, command_text(run)
    assert reason in run.stdout + run.stderr
    assert models.total_requests() == 0


def test_digests_edited_by_hand_with_the_seal_kept_read_frozen_and_are_refused_at_the_next_act(
    golden_topic: Path,
) -> None:
    questions = canary_questions(3)
    edited = sorted(question_digest(f"another question {index}") for index in range(3))
    commit_canary(golden_topic, questions, question_digests=edited)
    models = ScriptedModels({})

    run = evaluate(models)

    assert canary_report()["state"] == "frozen"
    assert run.exit_code == 1, command_text(run)
    assert "seal" in run.stdout + run.stderr
    assert models.total_requests() == 0


def test_a_canary_folder_holding_neither_frozen_file_reads_none_whatever_readings_remain(
    golden_topic: Path,
) -> None:
    commit_canary(golden_topic, canary_questions(3))
    reading = golden_topic / READINGS_FOLDER / "kept.json"
    reading.parent.mkdir(parents=True, exist_ok=True)
    reading.write_text("{}\n", encoding="utf-8")
    run_git(golden_topic, "add", "-A", "-f", READINGS_FOLDER)
    run_git(golden_topic, "commit", "-q", "-m", "a reading left behind")

    commit_paths_removed(golden_topic, CANARY_FILE, CANARY_MANIFEST)

    assert canary_report() == {"state": "none"}


# ---------------------------------------------------------------------------
# A model the price table lacks
# ---------------------------------------------------------------------------


def _judge_configured_as(vault_config: Path, model: str) -> None:
    with vault_config.open("a", encoding="utf-8") as config:
        config.write(f'\n[models]\njudge = "{model}"\n')


@pytest.mark.parametrize("act", ["generation", "evaluation", "measurement"])
def test_a_canary_act_whose_configured_model_the_price_table_lacks_exits_2_before_any_request(
    act: str, vault_config: Path, golden_topic: Path
) -> None:
    commit_corpus(golden_topic)
    commit_canary(golden_topic, canary_questions(3))
    _judge_configured_as(vault_config, UNPRICED_MODEL)
    models, author = ScriptedModels({}), CanaryAuthor(EVERY_RECORD)
    before = every_commit(golden_topic)

    run = {
        "generation": lambda: generate(author, confirm_usd=GENEROUS_USD, replies=False),
        "evaluation": lambda: evaluate(models),
        "measurement": lambda: measure(models, 5),
    }[act]()

    assert run.exit_code == 2, command_text(run)
    assert UNPRICED_MODEL in run.stdout + run.stderr
    assert (models.total_requests(), author.requests()) == (0, 0)
    assert every_commit(golden_topic) == before


# ---------------------------------------------------------------------------
# Promoting a note whose question is a canary question
# ---------------------------------------------------------------------------


def _a_sentence_of(vault: Path, page: str) -> str:
    """A prose line of a template page, so a capture can anchor to it."""
    text = (vault / page).read_text(encoding="utf-8").split("\n---\n", 1)[-1]
    lines = [line.strip() for line in text.splitlines()]
    return next(line for line in lines if len(line) > 40 and line[0].isalpha())


def test_promoting_a_note_whose_question_equals_a_canary_question_is_refused_without_quoting_it(
    golden_topic: Path,
) -> None:
    canary = commit_canary(golden_topic, canary_questions(3))
    echo = canary.questions[0].question.lower().replace("?", "")
    page = f"{TOPIC}/agent-memory.md"
    client = McpClient()
    captured = client.call(
        "note_capture",
        {"topic": TOPIC, "note": echo, "intent": "question", "pages": [page],
         "quote": _a_sentence_of(golden_topic, page)},
    )  # fmt: skip
    assert not captured.is_error, captured.payload
    trainset = (golden_topic / TRAINSET_FILE).read_text(encoding="utf-8")

    promoted = client.call(
        "tend",
        {"action": "notes", "notes_action": "promote", "topic": TOPIC,
         "note_id": _data(captured.payload)["note_id"], "target": "trainset", "question": echo,
         "answer": "An answer grounded in the page.", "verdict": "good", "mode": "apply"},
    )  # fmt: skip

    assert promoted.is_error, promoted.payload
    assert echo not in json.dumps(promoted.payload, ensure_ascii=False).lower()
    assert (golden_topic / TRAINSET_FILE).read_text(encoding="utf-8") == trainset
