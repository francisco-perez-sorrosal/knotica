"""What a person reads when the act that arms the canary's alarm is refused.

Each refusal says in the command's own words what was wrong and what to type: the flag as
typed, the ids as given, no internal name and no rendering of a list or a mapping. Measurements
at two commits steer to the commit the main baseline stands at, the only one that arms the
alarm. The worlds are the adoption's own; each sentence is worked out from them by hand.
"""

from pathlib import Path

import pytest
from test_adopt_canary_band import (
    FIRST_ID,
    SECOND_ID,
    TOPIC,
    adopt,
    build_world,
    refusal,
    world,  # noqa: F401  (a fixture)
)

from knotica.core.errors import ErrorCode
from knotica.core.operations.adopt_canary_band import AdoptionRefused

MAIN_COMMIT = "3" * 40
INTERNAL_NAMES = ("adopt_band", "baseline_from", "corpus_ref", "harness_version", "{", "[")


def test_a_refusal_is_the_adoptions_own_value_and_closes_on_nothing_written(world: Path) -> None:  # noqa: F811
    refused = refusal(world, baseline_from="keep")

    assert isinstance(refused, AdoptionRefused)
    assert refused.code is ErrorCode.INVALID_ARGUMENT
    assert refused.fix.endswith(" Nothing was written.")


def test_keep_with_no_baseline_says_to_add_the_flag_as_typed(world: Path) -> None:  # noqa: F811
    refused = refusal(world, baseline_from="keep")

    assert refused.message == f"the canary of topic {TOPIC} has no baseline to keep."
    assert refused.fix == "To fix: add --baseline-from mean. Nothing was written."


def test_a_measurement_named_twice_is_listed_without_a_list_rendering(world: Path) -> None:  # noqa: F811
    refused = refusal(world, ids=(SECOND_ID, SECOND_ID))

    assert refused.message == f"the same measurement is named more than once: {SECOND_ID}."
    assert refused.fix == "To fix: name each measurement once. Nothing was written."


def test_a_multiple_out_of_range_names_the_flag_and_the_value_as_typed(world: Path) -> None:  # noqa: F811
    refused = refusal(world, multiples={"alarm": 11.0, "better": 12.5})

    assert (
        refused.message
        == "a multiple is out of range: --alarm-multiple 11, --better-multiple 12.5."
    )
    assert (
        refused.fix == "To fix: give each multiple as a number from 0 to 10. Nothing was written."
    )


def test_measurements_at_two_commits_steer_to_the_commit_the_main_baseline_stands_at(
    template_vault: Path,
) -> None:
    build_world(template_vault, second={"corpus_ref": "git:" + "2" * 40})

    refused = refusal(template_vault, main_baseline_commit=lambda: f"git:{MAIN_COMMIT}")

    assert refused.message == (
        "the measurements were taken at different commits of the vault "
        "(git:11111111, git:22222222)."
    )
    assert refused.fix == (
        "To fix: measure the canary again at the commit the main baseline stands at, "
        f"git:33333333 (knotica improve eval --canary --repeats 5 --topic {TOPIC} "
        f"--ref {MAIN_COMMIT}), and put the measurements taken there into use; only a canary "
        "baseline taken at that commit arms the alarm. Nothing was written."
    )


def test_measurements_at_two_commits_with_a_main_baseline_that_has_none_say_so(
    template_vault: Path,
) -> None:
    build_world(template_vault, second={"corpus_ref": "git:" + "2" * 40})

    refused = refusal(template_vault, main_baseline_commit=lambda: None)

    assert "--ref" not in refused.fix
    assert "the main baseline records no commit" in refused.fix


@pytest.mark.parametrize(
    "kwargs",
    [
        {"baseline_from": "keep"},
        {"ids": (SECOND_ID, SECOND_ID)},
        {"multiples": {"alarm": 11.0}},
        {"ids": ("none", FIRST_ID)},
        {"ids": ("none",), "baseline_from": "mean"},
        {"ids": ("none",), "baseline_from": "keep", "multiples": {"alarm": 4.0}},
        {"ids": (FIRST_ID,)},
        {"ids": ("20250101T000000Z-00000000", SECOND_ID)},
    ],
    ids=["keep", "twice", "multiple", "none-and-id", "none-mean", "none-multiple", "few", "absent"],
)
def test_no_refusal_uses_an_internal_name_or_a_programming_languages_rendering(
    world: Path,  # noqa: F811
    kwargs: dict[str, object],
) -> None:
    refused = refusal(world, **kwargs)

    assert not [word for word in INTERNAL_NAMES if word in refused.message + refused.fix]
    assert refused.fix.startswith("To fix: ")


def test_a_topic_the_vault_lacks_is_refused_in_the_same_words(world: Path) -> None:  # noqa: F811
    with pytest.raises(AdoptionRefused) as refused:
        adopt(world, topic="no-such-topic")

    assert refused.value.code is ErrorCode.TOPIC_NOT_FOUND
    assert refused.value.message == "the vault has no topic named no-such-topic."
