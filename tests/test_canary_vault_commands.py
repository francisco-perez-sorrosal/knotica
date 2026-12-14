"""Every command a canary output prints names the vault when ``--vault`` chose it, and is unchanged otherwise.

A person who named a vault pastes what the output prints: it must act on that vault, never on the
configuration's default. The unit cases here build each value that prints a command; the command line
itself is driven in ``test_cli_canary_vault_flag``.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from test_canary_output_freeze import DROP, _frozen, _preview
from test_canary_output_generation import TOPIC, _done, _out
from test_canary_output_looks import measurement

from knotica.evals.canary import refusals
from knotica.evals.canary.look_output import MeasurementRecorded, RecordId
from knotica.evals.canary.output import LocalPath, Refused, RefusalReason, VaultName, VaultRef
from knotica.evals.canary.seal import with_vault
from knotica.evals.canary.tables import freeze_command

NAMED = VaultRef(name=VaultName("other"), path=LocalPath("/v/other dir"), chosen_by="flag")
DEFAULT = VaultRef(name=VaultName("main"), path=LocalPath("/v/main"), chosen_by="default")
FREEZE = f"knotica improve freeze --canary --topic {TOPIC}"
GENERATE = f"knotica improve eval --canary --bootstrap --topic {TOPIC}"
EARLIER = RecordId("20261212T120000Z-1a2b3c4d")


def test_a_command_names_the_vault_by_name_when_the_flag_chose_it_and_by_folder_for_the_loop() -> (
    None
):
    assert with_vault(FREEZE, NAMED) == f"{FREEZE} --vault other"
    assert with_vault("knotica improve loop", NAMED, as_path=True) == (
        "knotica improve loop --vault '/v/other dir'"
    )


@pytest.mark.parametrize("vault", [DEFAULT, None], ids=["default", "no-vault"])
def test_a_command_stands_as_it_is_when_the_configurations_default_is_in_force(
    vault: VaultRef | None,
) -> None:
    assert with_vault(FREEZE, vault) == FREEZE
    assert with_vault(FREEZE, vault, as_path=True) == FREEZE


def test_a_generation_run_suggests_the_freeze_preview_on_the_vault_the_flag_chose() -> None:
    assert (
        f"then preview what you would sign:  {FREEZE} --vault other\n"
        in _out(_done(vault=NAMED)) + "\n"
    )
    assert f"then preview what you would sign:  {FREEZE}\n" in _out(_done(vault=DEFAULT)) + "\n"


@pytest.mark.parametrize("drops", [(), (DROP,)], ids=["no-drop", "with-drops"])
def test_the_command_that_freezes_a_set_names_the_vault_the_flag_chose(
    drops: tuple[Any, ...],
) -> None:
    plain = freeze_command(_preview(*drops, vault=DEFAULT))
    named = freeze_command(_preview(*drops, vault=NAMED))

    assert named == plain.replace(f"--topic {TOPIC}", f"--topic {TOPIC} --vault other")
    assert named != plain


def test_a_freeze_run_suggests_the_noise_measurement_on_the_vault_the_flag_chose() -> None:
    topic = _frozen().topic

    assert f"--topic {topic} --vault other" in _out(replace(_frozen(), vault=NAMED))
    assert "--vault" not in _out(_frozen())


def test_a_second_measurement_suggests_the_adoption_with_the_vaults_folder_the_loops_own_flag_takes() -> (
    None
):
    record = measurement(repeats_asked=3)
    done = MeasurementRecorded.from_record(record).after(EARLIER).on(NAMED)

    assert _out(done).rstrip().endswith("--baseline-from mean --vault '/v/other dir'")


def test_a_first_measurement_suggests_measuring_again_on_the_vault_the_flag_chose() -> None:
    done = MeasurementRecorded.from_record(measurement(repeats_asked=3)).on(NAMED)

    assert "--topic agentic-systems --vault other" in _out(done)
    assert "--vault" not in _out(done.on(DEFAULT))


@pytest.mark.parametrize(
    ("reason", "ids", "commands"),
    [
        (RefusalReason.NO_CANARY, (), (GENERATE, FREEZE)),
        (RefusalReason.NO_STAGING_FILE, (), (GENERATE, FREEZE)),
    ],
    ids=["no-canary", "no-staging-file"],
)
def test_a_refusal_that_gives_a_command_gives_it_on_the_vault_the_flag_chose(
    reason: RefusalReason, ids: tuple[Any, ...], commands: tuple[str, ...]
) -> None:
    named = refusals.refusal(Refused(reason=reason, topic=TOPIC, ids=ids, vault=NAMED))
    default = refusals.refusal(Refused(reason=reason, topic=TOPIC, ids=ids, vault=DEFAULT))

    assert all(f"{command} --vault other" in named for command in commands)
    assert all(f"{command} --vault" not in default for command in commands)
