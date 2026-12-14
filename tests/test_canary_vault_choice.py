"""How the canary's output says the vault was chosen: named by ``--vault``, or the configuration's default.

The renderings of the default are pinned beside each layout's other tests; the cases here are the
vault a person named, and the one additive ``chosen_by`` key of every JSON ``vault`` object.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from test_canary_output_generation import _done, _out, _preview
from test_canary_output_looks import look_preview, measurement_preview

from knotica.evals.canary import refusals
from knotica.evals.canary.output import LocalPath, Refused, RefusalReason, VaultName, VaultRef

NAMED = VaultRef(name=VaultName("other"), path=LocalPath("/v/other"), chosen_by="flag")
DEFAULT = VaultRef(name=VaultName("main"), path=LocalPath("/v/main"), chosen_by="default")


def _json_vault(value: Any) -> dict[str, str]:
    return dict(json.loads(_out(value, as_json=True))["vault"])


@pytest.mark.parametrize("build", [_preview, _done], ids=["generation-preview", "generation-run"])
def test_a_generation_names_the_vault_the_flag_chose_in_its_row(build: Any) -> None:
    assert "other  /v/other  (named by --vault)" in _out(build(vault=NAMED))


@pytest.mark.parametrize("build", [look_preview, measurement_preview], ids=["look", "measurement"])
def test_a_look_or_measurement_preview_names_the_vault_the_flag_chose_in_its_row(
    build: Any,
) -> None:
    assert "  vault              other  /v/other  (named by --vault)" in _out(build(vault=NAMED))


def test_a_refusal_ends_by_saying_the_flag_named_the_vault() -> None:
    printed = refusals.refusal(Refused(reason=RefusalReason.UNKNOWN_REF, vault=NAMED))

    assert printed.splitlines()[-1] == "Vault: other (/v/other), named by --vault."


@pytest.mark.parametrize(
    ("vault", "chosen_by"), [(NAMED, "flag"), (DEFAULT, "default")], ids=["flag", "default"]
)
@pytest.mark.parametrize("build", [_preview, _done, look_preview, measurement_preview])
def test_every_json_vault_object_says_how_the_vault_was_chosen_after_its_name_and_path(
    build: Any, vault: VaultRef, chosen_by: str
) -> None:
    shown = _json_vault(build(vault=vault))

    assert list(shown) == ["name", "path", "chosen_by"]
    assert shown["chosen_by"] == chosen_by
