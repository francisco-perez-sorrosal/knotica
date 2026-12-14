"""The types of the summary a person signs (``evals.canary.summary``): their invariants.

Whether a field of any of them could carry free text is the census of
``test_canary_output.py``, which reads this module with the output values.
"""

import dataclasses
from typing import Any

import pytest

from knotica.evals.canary.seal import (
    CommitSha,
    Digest,
    DropReason,
    Flag,
    Seed,
    StoppedBy,
)
from knotica.evals.canary.summary import (
    GenerationSummary,
    ModelName,
    ModelPair,
    PrincipalId,
    PrincipalRef,
)


def _summary(**changes: Any) -> GenerationSummary:
    fields: dict[str, Any] = {
        "principal": PrincipalRef(kind="human", id=PrincipalId("owner")),
        "corpus_ref": CommitSha("a" * 40),
        "seed": Seed("b" * 32),
        "seed_drawn": True,
        "size": 42,
        "candidates": 0,
        "accepted": 0,
        "dropped": 0,
        "by_reason": {reason: 0 for reason in DropReason},
        "coverage": {},
        "excluded_documents": (),
        "excluded_in_force": None,
        "flags": {flag: () for flag in Flag},
        "models": ModelPair(generator=ModelName("g"), reviewer=ModelName("r")),
        "stopped_by": StoppedBy.TARGET,
        "spent_usd": 0.0,
        "scrubbed": 0,
        "digest": Digest("c" * 64),
    }
    return GenerationSummary(**{**fields, **changes})


def test_a_summary_holds_every_reason_and_every_flag_even_at_zero() -> None:
    summary = _summary()
    assert set(summary.by_reason) == set(DropReason)
    assert set(summary.flags) == set(Flag)

    with pytest.raises(ValueError, match="every drop reason"):
        _summary(by_reason={DropReason.TRIVIAL: 1})
    with pytest.raises(ValueError, match="every flag"):
        _summary(flags={Flag.NEAR_DUPLICATE: ()})


def test_a_summary_cannot_be_changed_after_it_is_built() -> None:
    summary = _summary()

    with pytest.raises(dataclasses.FrozenInstanceError):
        summary.accepted = 5  # type: ignore[misc]
    with pytest.raises(TypeError):
        summary.by_reason[DropReason.TRIVIAL] = 5  # type: ignore[index]
    with pytest.raises(TypeError):
        summary.flags[Flag.NEAR_DUPLICATE] = ()  # type: ignore[index]


def test_a_principal_is_unknown_exactly_when_it_has_no_id() -> None:
    PrincipalRef(kind="unknown", id=None)
    PrincipalRef(kind="agent", id=PrincipalId("scribe"))

    with pytest.raises(ValueError, match="unknown"):
        PrincipalRef(kind="unknown", id=PrincipalId("x"))
    with pytest.raises(ValueError, match="needs an id"):
        PrincipalRef(kind="human", id=None)
