"""A work item's name: the one parser, the case-fold key and the claim collision rule."""

from __future__ import annotations

import pytest

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.session.work_item import (
    ClaimHandle,
    Collision,
    WorkItemName,
    claims_collide,
    fold,
    parse_work_item,
)

#: A name the journal's alphabet and length admit but git's ref rules refuse, or the reverse,
#: with a word the refusal's message must carry so a caller learns which rule it broke.
BAD_NAMES = [
    pytest.param("", "empty", id="empty"),
    pytest.param("w" * 65, "65 characters", id="65-characters"),
    pytest.param("has space", "outside letters, digits", id="outside-the-alphabet"),
    pytest.param("trailing\n", "outside letters, digits", id="trailing-newline"),
    pytest.param("two..dots", "'..'", id="two-dots-in-a-row"),
    pytest.param("..", "'..'", id="only-two-dots"),
    pytest.param("trailing.", "ends with '.'", id="trailing-dot"),
    pytest.param("mid./part", "ends with '.'", id="part-ending-in-a-dot"),
    pytest.param("trailing/", "empty part", id="trailing-slash"),
    pytest.param("/leading", "empty part", id="leading-slash"),
    pytest.param("double//slash", "empty part", id="doubled-slash"),
    pytest.param("part/.hidden", "begins with '.'", id="part-beginning-with-a-dot"),
    pytest.param(".hidden", "begins with '.'", id="name-beginning-with-a-dot"),
    pytest.param("name.lock", "'.lock'", id="ending-in-lock"),
    pytest.param("name.lock/inner", "'.lock'", id="part-ending-in-lock"),
    pytest.param("name.LOCK", "'.lock'", id="ending-in-lock-in-capitals"),
]

GOOD_NAMES = [
    "g-007",
    "a",
    "Upper_Case",
    "v1.2.3",
    "build/journal",
    "a/b/c",
    "x" * 64,
    "lock",
    "dot.lockfile",
    "a-.b",
]


def _refusal(raw: str) -> KnoticaError:
    with pytest.raises(KnoticaError) as raised:
        parse_work_item(raw)
    return raised.value


@pytest.mark.parametrize("raw", GOOD_NAMES)
def test_a_name_the_alphabet_and_git_both_admit_parses_to_itself(raw: str) -> None:
    assert parse_work_item(raw) == raw


@pytest.mark.parametrize(("raw", "rule"), BAD_NAMES)
def test_a_name_no_work_item_or_branch_can_carry_is_refused_naming_its_rule(
    raw: str, rule: str
) -> None:
    refusal = _refusal(raw)

    assert refusal.code is ErrorCode.INVALID_ARGUMENT
    assert rule in refusal.message, refusal.message
    assert refusal.fix.strip()


def test_sixty_four_characters_is_the_longest_name() -> None:
    assert parse_work_item("a" * 64) == "a" * 64
    assert "65 characters" in _refusal("a" * 65).message


def test_a_name_that_breaks_two_rules_is_refused_for_the_first_in_the_documented_order() -> None:
    # The journal's rules come first (length, alphabet), then git's, '..' before the part rules.
    assert "65 characters" in _refusal("." * 65).message
    assert "outside letters, digits" in _refusal("a b..c").message
    assert "'..'" in _refusal("a../.b").message


def test_fold_gives_one_key_to_names_that_differ_only_in_letter_case() -> None:
    assert fold(parse_work_item("G-007/Sub")) == fold(parse_work_item("g-007/sub"))


def test_fold_keeps_names_that_differ_in_more_than_case_apart() -> None:
    assert fold(parse_work_item("g-007")) != fold(parse_work_item("g-008"))


def test_fold_is_the_lower_case_key() -> None:
    assert fold(parse_work_item("Mixed/CASE")) == "mixed/case"


COLLISIONS = [
    pytest.param("item", "item", Collision.SAME, id="the-same-name"),
    pytest.param("Item", "iTEM", Collision.SAME, id="the-same-name-in-another-case"),
    pytest.param("a", "a/b", Collision.NESTS, id="a-name-and-one-under-it"),
    pytest.param("a/b", "a", Collision.NESTS, id="one-under-a-name-and-that-name"),
    pytest.param("A", "a/B/c", Collision.NESTS, id="nesting-across-letter-case"),
    pytest.param("a/b", "a/b/c/d", Collision.NESTS, id="nesting-two-parts-deep"),
    pytest.param("a", "ab", None, id="a-prefix-that-is-not-a-part"),
    pytest.param("a/b", "a/c", None, id="two-siblings"),
    pytest.param("a-b", "a/b", None, id="a-hyphen-is-not-a-slash"),
    pytest.param("a.b", "a/b", None, id="a-dot-is-not-a-slash"),
    pytest.param("a/bc", "a/b", None, id="a-part-prefix-that-is-not-a-part"),
    pytest.param("x", "y", None, id="two-unrelated-names"),
]


@pytest.mark.parametrize(("first", "second", "expected"), COLLISIONS)
def test_two_claims_collide_when_one_branch_cannot_sit_beside_the_other(
    first: str, second: str, expected: Collision | None
) -> None:
    assert claims_collide(parse_work_item(first), parse_work_item(second)) is expected


@pytest.mark.parametrize(("first", "second", "expected"), COLLISIONS)
def test_the_collision_does_not_depend_on_which_name_is_asked_first(
    first: str, second: str, expected: Collision | None
) -> None:
    forward = claims_collide(parse_work_item(first), parse_work_item(second))
    backward = claims_collide(parse_work_item(second), parse_work_item(first))

    assert forward is backward


def test_the_collision_kinds_are_the_two_the_claim_step_words_differently() -> None:
    assert {kind.value for kind in Collision} == {"same", "nests"}


def test_a_work_item_name_and_a_claim_handle_are_plain_strings_at_run_time() -> None:
    name: WorkItemName = parse_work_item("g-007")
    handle = ClaimHandle("work/claim/build-journal/g-007")

    assert (type(name), type(handle)) == (str, str)
