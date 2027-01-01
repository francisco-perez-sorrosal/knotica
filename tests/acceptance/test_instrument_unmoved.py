"""Acceptance: the instrument reads today as it read before repairs existed.

Every stored score, baseline and band was taken with one instrument. Its fingerprint under the
packaged models and the score it gives to the same answers were recorded at commit e0750236, by
the run this scenario repeats; while both hold, old and new scores can be compared. A deliberate
change of the instrument moves both, and then this record moves with it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drivers.entry_points import TOPIC
from drivers.repair_models import Grade, Readers
from drivers.repair_world import DAMAGED, World, command, fallen_topic

RECORDED_FINGERPRINT = "7246fa29156e652dfc6dfd237f3959a0ebc2df157ea3c13634de61c63594e15b"
RECORDED_SCORE = 0.85193


@pytest.fixture
def world(
    vault_config: Path, template_vault: Path, tmp_path_factory: pytest.TempPathFactory
) -> World:
    return fallen_topic(template_vault, tmp_path_factory.getbasetemp())


def test_the_packaged_models_and_the_same_answers_give_the_recorded_fingerprint_and_score(
    world: World,
) -> None:
    readers = Readers(world.questions, {DAMAGED: [{0: Grade(0.37, cites_well=False)}]})

    read = command(readers, "improve", "eval", "--topic", TOPIC, "--json").json()

    assert read["harness_version"] == RECORDED_FINGERPRINT
    assert read["scalar"] == pytest.approx(RECORDED_SCORE, abs=1e-9)
