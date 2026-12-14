"""``knotica improve eval``: the canary's line in the table and its object in the JSON.

The first half pins, byte for byte, what the table and the ``--json`` object print for a topic
with no canary, so that the second half changes nothing but the one key and the one line the
specification adds: a topic with a canary gets a ``canary`` object (the report the one builder
made, without the recorded measurements) and one line after ``scalar``, naming whose scalar it
shows. The evaluation itself is replaced at the command's boundary by a stand-in that returns one
canned record, so only the report is pinned. Every question, answer and id here is invented.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from test_canary_alarm_on_read import quiet
from test_canary_in_force import a_question, write_canary
from test_status_canary import TOPIC, World, build

from knotica.cli import main
from knotica.cli.common import EXIT_SUCCESS
from knotica.core.loop_state import loop_state_path
from knotica.core.records import MetricsComponents, MetricsRecord
from knotica.core.status_canary import canary_report
from knotica.evals.canary.seal import CanaryQuestion, canary_id, parse_canary_line
from knotica.evals.harness import EvalRunResult
from knotica.store import LocalFSStore

SCALAR = 0.8137
MARKER = "marker-of-a-canary-question-that-must-not-leave"

#: What the table printed before the canary had a line in it, for a topic with no canary.
TODAYS_TABLE = """\
knotica eval    topic: memory-core

  scalar             0.8137 (no band in use)
  qa accuracy        0.9200
  citation validity  0.7100
  lint violations    0
  token cost factor  0.0400

  generation         2
  examples           24
  corpus             git:c0ffee1234567
  harness version    hv-1
  clone              /nowhere/clone
  manifest           /nowhere/clone/memory-core/.knotica/eval-manifest-2.json

  Review: this run evaluated a throwaway clone at the path above; its one
  knotica(eval) commit holds the frozen corpus and this manifest. Inspect or
  diff that clone to review the run -- the live vault was not touched.
"""

#: What ``--json`` printed before the ``canary`` key existed, for a topic with no canary.
TODAYS_JSON = """\
{
  "schema_version": 1,
  "topic": "memory-core",
  "timestamp": "2026-07-15T12:00:00+00:00",
  "generation": 2,
  "harness_version": "hv-1",
  "scalar": 0.8137,
  "band": {
    "state": "none"
  },
  "components": {
    "qa_accuracy": 0.92,
    "citation_validity": 0.71,
    "lint_violations": 0.13,
    "token_cost": 0.04
  },
  "n_examples": 24,
  "corpus_ref": "git:c0ffee1234567",
  "artifact_ref": "memory-core/.knotica/eval-manifest-2.json",
  "clone_root": "/nowhere/clone",
  "manifest_path": "/nowhere/clone/memory-core/.knotica/eval-manifest-2.json"
}
"""


@pytest.fixture
def evaluation(monkeypatch: pytest.MonkeyPatch, vault_config: Path) -> None:
    record = MetricsRecord(
        topic=TOPIC,
        timestamp="2026-07-15T12:00:00+00:00",
        generation=2,
        harness_version="hv-1",
        scalar=SCALAR,
        components=MetricsComponents(
            qa_accuracy=0.92, citation_validity=0.71, lint_violations=0.13, token_cost=0.04
        ),
        n_examples=24,
        corpus_ref="git:c0ffee1234567",
        artifact_ref=f"{TOPIC}/.knotica/eval-manifest-2.json",
    )
    result = EvalRunResult(record=record, clone_root=Path("/nowhere/clone"))
    monkeypatch.setattr("knotica.cli.eval.run_eval", lambda topic, **_: result)


def eval_command(capsys: pytest.CaptureFixture[str], *flags: str) -> tuple[str, str]:
    exit_code = main(["improve", "eval", "--topic", TOPIC, "--no-color", *flags])
    captured = capsys.readouterr()
    assert exit_code == EXIT_SUCCESS, captured.err
    return captured.out, captured.err


def table_of(capsys: pytest.CaptureFixture[str]) -> list[str]:
    return eval_command(capsys)[0].splitlines()


def payload_of(capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    payload: dict[str, Any] = json.loads(eval_command(capsys, "--json")[0])
    return payload


def canary_lines(lines: list[str]) -> list[str]:
    return [line for line in lines if line.startswith(("  canary", "  no canary"))]


def marked_question(number: int) -> CanaryQuestion:
    """An invented question whose text, answer and support all carry the marker."""
    question = f"{MARKER} {number}?"
    answer = f"{MARKER} answer {number}."
    line = {
        "id": canary_id(question, answer),
        "question": question,
        "reference_answer": answer,
        "citation_key": f"smith2024-s{number:02d}",
        "support": f"{MARKER} support {number}",
    }
    return parse_canary_line(json.dumps(line), 1)


def put_loop_state(world: World) -> None:
    """The main side's state as the vault keeps it, so the command reads what the report reads."""
    assert world.loop is not None
    target = world.root / loop_state_path(TOPIC)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(world.loop.model_dump_json(), encoding="utf-8")


def with_a_look(root: Path, *, main: bool = True) -> World:
    """A frozen canary with its band in use and one quiet look; ``main`` puts the main side in use too."""
    world = build(root, main=main)
    world.look(quiet(1, 7, canary_manifest_sha=world.sha))
    if main:
        put_loop_state(world)
    return world


# --- A topic with no canary: today's table and JSON, but for the one key ----------------------


@pytest.mark.usefixtures("evaluation")
def test_the_table_of_a_topic_with_no_canary_is_todays_byte_for_byte(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert "\n".join(table_of(capsys)) + "\n" == TODAYS_TABLE


@pytest.mark.usefixtures("evaluation")
def test_the_json_of_a_topic_with_no_canary_is_todays_but_for_the_canary_key(
    capsys: pytest.CaptureFixture[str],
) -> None:
    payload = payload_of(capsys)

    without = {key: value for key, value in payload.items() if key != "canary"}
    assert json.dumps(without, ensure_ascii=False, indent=2) + "\n" == TODAYS_JSON


@pytest.mark.usefixtures("evaluation")
def test_the_json_of_a_topic_with_no_canary_reads_the_state_none_under_canary(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert payload_of(capsys)["canary"] == {"state": "none"}


@pytest.mark.usefixtures("evaluation")
def test_a_topic_with_a_canary_folder_holding_neither_frozen_file_prints_no_line(
    template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (template_vault / TOPIC / ".knotica" / "canary" / "readings").mkdir(parents=True)

    assert "\n".join(table_of(capsys)) + "\n" == TODAYS_TABLE


# --- A topic with a canary: one line after the scalar, and the report's object ----------------


@pytest.mark.usefixtures("evaluation")
def test_a_scored_look_with_the_band_in_use_adds_one_line_after_the_scalar(
    template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with_a_look(template_vault)

    lines = table_of(capsys)

    scalar = next(i for i, line in enumerate(lines) if line.startswith("  scalar "))
    assert lines[scalar + 1] == (
        "  canary scalar      0.7000 ± 0.0200    newest canary look, 2026-12-13 (not this run)"
    )
    assert len(canary_lines(lines)) == 1


@pytest.mark.usefixtures("evaluation")
def test_the_table_is_todays_with_that_one_line_added_and_nothing_else_changed(
    template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with_a_look(template_vault, main=False)

    lines = table_of(capsys)

    # The closing note of a topic with a canary is two lines after a blank one: today's table, then those.
    assert [line for line in lines if "canary" not in line][:-2] == TODAYS_TABLE.splitlines()


@pytest.mark.usefixtures("evaluation")
def test_a_canary_with_no_band_in_use_says_so_beside_the_scalar_of_its_newest_look(
    template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    world = build(template_vault, band=False)
    world.look(quiet(1, 7, canary_manifest_sha=world.sha))

    (line,) = canary_lines(table_of(capsys))

    assert line == (
        "  canary scalar      0.7000 (no canary band in use)"
        "    newest canary look, 2026-12-13 (not this run)"
    )


@pytest.mark.usefixtures("evaluation")
def test_a_band_adopted_on_a_set_since_replaced_is_called_stale(
    template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    world = with_a_look(template_vault)
    body = write_canary(template_vault, (a_question(7), a_question(8), a_question(9)))
    world.look(quiet(2, 7, canary_manifest_sha=hashlib.sha256(body.encode()).hexdigest()))

    (line,) = canary_lines(table_of(capsys))

    assert line == (
        "  canary scalar      0.7000 (no canary band in use: the adopted band is stale)"
        "    newest canary look, 2026-12-13 (not this run)"
    )


@pytest.mark.usefixtures("evaluation")
def test_a_frozen_canary_with_no_scored_look_says_no_look_yet(
    template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    build(template_vault)

    (line,) = canary_lines(table_of(capsys))

    assert line == "  canary scalar      no look yet"


@pytest.mark.usefixtures("evaluation")
def test_a_canary_that_cannot_be_loaded_says_why_in_one_word(
    template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    build(template_vault)
    (template_vault / TOPIC / ".knotica" / "canary" / "MANIFEST.json").write_text(
        "not a manifest", encoding="utf-8"
    )

    (line,) = canary_lines(table_of(capsys))

    assert line == "  canary scalar      unloadable (manifest)"


@pytest.mark.usefixtures("evaluation")
def test_the_json_carries_the_report_the_builder_makes_without_the_measurements(
    template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    world = with_a_look(template_vault)

    canary = payload_of(capsys)["canary"]

    assert canary == canary_report(LocalFSStore(template_vault), TOPIC, world.loop)
    assert "recorded_measurements" not in canary


@pytest.mark.usefixtures("evaluation")
def test_the_json_of_a_topic_with_a_canary_is_todays_with_the_one_key_added(
    template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with_a_look(template_vault, main=False)

    payload = payload_of(capsys)

    without = {key: value for key, value in payload.items() if key != "canary"}
    assert json.dumps(without, ensure_ascii=False, indent=2) + "\n" == TODAYS_JSON
    assert payload["canary"]["state"] == "frozen"


@pytest.mark.usefixtures("evaluation")
def test_nothing_of_the_canary_set_reaches_either_stream_of_an_ordinary_evaluation(
    template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    world = build(template_vault)
    body = write_canary(template_vault, tuple(marked_question(n) for n in (1, 2, 3)))
    world.look(quiet(1, 7, canary_manifest_sha=hashlib.sha256(body.encode()).hexdigest()))
    put_loop_state(world)

    streams = [*eval_command(capsys), *eval_command(capsys, "--json")]

    assert [stream for stream in streams if MARKER in stream] == []


@pytest.mark.usefixtures("evaluation")
def test_a_new_freeze_with_no_look_yet_still_says_the_adopted_band_is_stale(
    template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    build(template_vault)
    write_canary(template_vault, (a_question(7), a_question(8), a_question(9)))

    (line,) = canary_lines(table_of(capsys))

    assert line == (
        "  canary scalar      no look yet (no canary band in use: the adopted band is stale)"
    )


@pytest.mark.usefixtures("evaluation")
def test_on_a_topic_with_a_frozen_canary_the_closing_lines_say_the_clone_holds_its_set(
    template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    build(template_vault)

    lines = table_of(capsys)

    assert lines[-2:] == [
        "  The clone also holds the canary's frozen questions, which the live vault keeps",
        "  apart from every other set: remove the clone when you are done with it.",
    ]


@pytest.mark.usefixtures("evaluation")
def test_on_a_topic_with_no_canary_the_closing_lines_say_nothing_of_one(
    capsys: pytest.CaptureFixture[str],
) -> None:
    lines = table_of(capsys)

    assert not [line for line in lines if "frozen questions" in line]
