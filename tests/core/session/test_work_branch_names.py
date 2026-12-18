"""The names of a work item's branches: where each is made, and how a leaf reads back to its item."""

from __future__ import annotations

import pytest

from knotica.core import branch_namespaces as names
from knotica.core import source_gate

TOPIC = "build-journal"
TIP = "0123456789abcdef0123456789abcdef01234567"
SHA12 = "0123456789ab"

#: Items a work-item name may hold: plain, nested, dotted, and one whose tail looks like a sha.
ITEMS = ("g-002", "area/sub", "v1.2.3", "a.0123456789ab", "x/y.z/w")


def test_a_claim_lives_under_its_own_root_outside_the_loop_namespaces() -> None:
    assert names.claim_branch(TOPIC, "g-002") == "work/claim/build-journal/g-002"
    assert names.claim_branch(TOPIC, "area/sub") == "work/claim/build-journal/area/sub"


def test_published_work_stays_a_candidate_with_the_item_and_the_tips_first_twelve_characters() -> (
    None
):
    assert names.published_branch(TOPIC, "g-002", TIP) == f"loop/c/build-journal/work-g-002.{SHA12}"


def test_refused_work_and_work_whose_evaluation_failed_each_have_a_root_and_use_no_quarantine() -> (
    None
):
    refused = names.refused_branch(TOPIC, "g-002", TIP)
    failed = names.failed_branch(TOPIC, "g-002", TIP)

    assert refused == f"work/refused/build-journal/g-002.{SHA12}"
    assert failed == f"work/failed/build-journal/g-002.{SHA12}"
    assert not refused.startswith(names.QUARANTINE_BRANCH_PREFIX)
    assert not failed.startswith(names.QUARANTINE_BRANCH_PREFIX)


@pytest.mark.parametrize("tip", ["", "0123456789a", "0123456789AB", "0123456789xy", "not a sha!!"])
def test_a_tip_that_is_not_twelve_or_more_lowercase_hex_characters_names_no_branch(
    tip: str,
) -> None:
    for build in (names.published_branch, names.refused_branch, names.failed_branch):
        with pytest.raises(ValueError, match="tip"):
            build(TOPIC, "g-002", tip)


@pytest.mark.parametrize("item", ITEMS)
def test_a_published_branch_reads_back_to_its_item_and_sha(item: str) -> None:
    branch = names.published_branch(TOPIC, item, TIP)
    leaf = branch.removeprefix(f"{names.CANDIDATE_BRANCH_PREFIX}{TOPIC}/")

    assert names.work_item_from_leaf(leaf) == (item, SHA12)


@pytest.mark.parametrize("item", ITEMS)
@pytest.mark.parametrize("build", [names.refused_branch, names.failed_branch])
def test_a_refused_or_failed_branch_reads_back_to_its_item_and_sha(item: str, build) -> None:  # type: ignore[no-untyped-def]
    leaf = build(TOPIC, item, TIP).split(f"/{TOPIC}/", 1)[1]

    assert names.rework_item_from_leaf(leaf) == (item, SHA12)


def test_the_sha_is_taken_from_the_right_so_an_item_that_ends_like_a_sha_keeps_its_tail() -> None:
    assert names.work_item_from_leaf("work-a.0123456789ab.fedcba987654") == (
        "a.0123456789ab",
        "fedcba987654",
    )


@pytest.mark.parametrize(
    "leaf",
    [
        "g-002.0123456789ab",  # no work- prefix: a refused leaf, not a published one
        "work-g-002",
        "work-g-002.",
        "work-g-002.0123456789a",
        "work-g-002.0123456789abc",
        "work-g-002.0123456789AB",
        "work-.0123456789ab",
        "work-0123456789ab",
    ],
)
def test_a_published_leaf_that_does_not_end_in_twelve_hex_after_an_item_is_refused(
    leaf: str,
) -> None:
    with pytest.raises(ValueError, match="leaf"):
        names.work_item_from_leaf(leaf)


@pytest.mark.parametrize("leaf", ["g-002", "g-002.0123456789a", ".0123456789ab", ""])
def test_a_rework_leaf_that_does_not_end_in_twelve_hex_after_an_item_is_refused(leaf: str) -> None:
    with pytest.raises(ValueError, match="leaf"):
        names.rework_item_from_leaf(leaf)


@pytest.mark.parametrize("item", ITEMS)
def test_a_published_work_branch_classifies_as_work(item: str) -> None:
    assert names.classify_candidate(names.published_branch(TOPIC, item, TIP)) == "work"


@pytest.mark.parametrize(
    ("branch", "expected"),
    [
        (f"loop/c/{TOPIC}/source-1a2b3c4d", "source"),
        (f"loop/c/{TOPIC}/prompt-1a2b3c4d", "prompt"),
        ("loop/c/wound", "prompt"),
        # A work- leaf without a twelve-character sha, or without an item, is no published work.
        (f"loop/c/{TOPIC}/work-g-002", "prompt"),
        (f"loop/c/{TOPIC}/work-.{SHA12}", "prompt"),
        (f"loop/c/{TOPIC}/work-g-002.{SHA12[:-1]}", "prompt"),
        (f"loop/c/{TOPIC}/g-002.{SHA12}", "prompt"),
        ("loop/c/work-g-002.0123456789ab", "prompt"),
        (f"loop/wip/{TOPIC}/source-1a2b3c4d", None),
        (f"loop/x/{TOPIC}/source-1a2b3c4d", None),
        (f"loop/x/{TOPIC}/work-g-002.{SHA12}", None),
        (f"work/claim/{TOPIC}/g-002", None),
        (f"work/refused/{TOPIC}/g-002.{SHA12}", None),
        (f"work/failed/{TOPIC}/g-002.{SHA12}", None),
        ("main", None),
    ],
)
def test_every_other_branch_shape_classifies_as_it_did_before_the_work_kind(
    branch: str, expected: str | None
) -> None:
    assert names.classify_candidate(branch) == expected


def test_the_source_gate_re_exports_the_one_classifier_so_both_see_the_work_kind() -> None:
    branch = names.published_branch(TOPIC, "g-002", TIP)

    assert source_gate.classify_candidate is names.classify_candidate
    assert source_gate.classify_candidate(branch) == "work"
