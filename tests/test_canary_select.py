"""The order a canary's generation asks about the stored source records (``evals.canary.select``).

The rule is pure: a seed and the records' citation keys (and which of them pass the
prose floor) give one order, whatever the interpreter and whatever order the records
arrive in. The order is held three ways: against a literal order worked out once by
hand with a SHA-256 tool outside the code (so a change of the rule fails by value, on
any interpreter), against the rule recomputed here, and against itself under every
shuffle of the input.
"""

import ast
import hashlib
import itertools
import random
import re
import sys
from collections.abc import Iterable
from pathlib import Path

import pytest

from knotica.evals.canary import select
from knotica.evals.canary.select import (
    PROSE_FLOOR_WORDS,
    InForceExclusion,
    Selection,
    SourceRecord,
    document_key_of,
    draw_seed,
    select_order,
    source_record,
)

SEED = "00112233445566778899aabbccddeeff"
OTHER_SEED = "ffeeddccbbaa99887766554433221100"
ENOUGH = 80

# Worked out once by hand: the documents rank beta, delta, alpha, gamma by the SHA-256 of
# the seed, a newline and the document's key; within a document the records rank by the
# SHA-256 of the seed, a newline and their own key; the rounds then take one record of each
# document that has one left. ``gamma`` is a document of one record and is in round one.
LITERAL_ORDER = [
    "beta-s01-x",
    "delta-s01-p",
    "alpha-s02-two",
    "gamma",
    "beta-s02-y",
    "delta-s03-r",
    "alpha-s01-one",
    "delta-s04-s",
    "alpha-s03-three",
    "delta-s02-q",
]
ELIGIBLE_KEYS = [
    "alpha-s01-one",
    "alpha-s02-two",
    "alpha-s03-three",
    "beta-s01-x",
    "beta-s02-y",
    "gamma",
    "delta-s01-p",
    "delta-s02-q",
    "delta-s03-r",
    "delta-s04-s",
]
SPINE_KEY = "alpha"
UNDER_THE_FLOOR_KEY = "beta-s03-stub"


def record(key: str, words: int = ENOUGH) -> SourceRecord:
    return SourceRecord(
        citation_key=key,  # type: ignore[arg-type]
        document_key=document_of(key),  # type: ignore[arg-type]
        prose_words=words,
    )


def document_of(key: str) -> str:
    match = re.search(r"-s[0-9]{2}-", key)
    return key if match is None else key[: match.start()]


def stored() -> list[SourceRecord]:
    """The eligible records, a spine, and a record under the floor."""
    return [
        *(record(key) for key in ELIGIBLE_KEYS),
        record(SPINE_KEY),
        record(UNDER_THE_FLOOR_KEY, words=PROSE_FLOOR_WORDS - 1),
    ]


def rank(seed: str, key: str) -> str:
    return hashlib.sha256(f"{seed}\n{key}".encode()).hexdigest()


def rule(seed: str, keys: Iterable[str]) -> list[str]:
    """The specification's rule, written again from its sentence."""
    documents: dict[str, list[str]] = {}
    for key in keys:
        documents.setdefault(document_of(key), []).append(key)
    by_rank = sorted(documents, key=lambda document: rank(seed, document))
    within = {
        d: sorted(members, key=lambda key: rank(seed, key)) for d, members in documents.items()
    }
    order: list[str] = []
    for turn in range(max((len(members) for members in within.values()), default=0)):
        order += [within[d][turn] for d in by_rank if turn < len(within[d])]
    return order


def test_the_order_is_the_literal_one_worked_out_by_hand() -> None:
    assert list(select_order(stored(), SEED)) == LITERAL_ORDER


def test_the_order_is_the_rule_recomputed_from_the_seed_and_the_keys() -> None:
    for seed in (SEED, OTHER_SEED, "0" * 32):
        assert list(select_order(stored(), seed)) == rule(seed, ELIGIBLE_KEYS)


def test_the_order_is_the_same_for_any_order_the_records_arrive_in() -> None:
    records = stored()
    shuffler = random.Random(20261214)
    for _ in range(25):
        shuffler.shuffle(records)
        assert list(select_order(records, SEED)) == LITERAL_ORDER
    assert list(select_order(reversed(records), SEED)) == LITERAL_ORDER


def test_a_different_seed_gives_a_different_order() -> None:
    assert list(select_order(stored(), OTHER_SEED)) != LITERAL_ORDER


def test_a_spine_is_left_out_and_a_key_that_only_shares_a_prefix_is_not_one() -> None:
    assert SPINE_KEY not in select_order(stored(), SEED)
    lookalike = [record("alpha"), record("alphabet-s01-a"), record("alpha-notes")]
    assert set(select_order(lookalike, SEED)) == {"alphabet-s01-a", "alpha", "alpha-notes"}


def test_a_key_with_no_section_segment_is_a_spine_only_while_a_section_follows_it() -> None:
    with_sections = [record("ledger"), record("ledger-s01-a"), record("ledger-s02-b")]
    alone = [record("ledger")]
    assert "ledger" not in select_order(with_sections, SEED)
    assert list(select_order(alone, SEED)) == ["ledger"]


def test_a_spine_is_judged_among_every_record_whatever_its_own_siblings_pass() -> None:
    sections_under_the_floor = [record("ledger"), record("ledger-s01-a", words=3)]
    assert list(select_order(sections_under_the_floor, SEED)) == []


def test_a_record_under_the_floor_is_left_out_and_one_at_the_floor_is_kept() -> None:
    assert UNDER_THE_FLOOR_KEY not in select_order(stored(), SEED)
    at_the_floor = [record("one-s01-a", words=PROSE_FLOOR_WORDS)]
    assert list(select_order(at_the_floor, SEED)) == ["one-s01-a"]
    assert PROSE_FLOOR_WORDS == 50


def test_every_record_of_an_excluded_document_is_left_out() -> None:
    kept = [key for key in LITERAL_ORDER if not key.startswith("delta-")]
    assert list(select_order(stored(), SEED, excluded_documents=["delta"])) == kept


def test_the_exclusion_of_a_document_with_a_spine_leaves_out_its_sections_too() -> None:
    order = select_order(stored(), SEED, excluded_documents=["alpha"])
    assert not [key for key in order if key.startswith("alpha")]


def test_every_key_of_the_canary_in_force_is_left_out() -> None:
    held = {"beta-s01-x", "gamma"}
    order = select_order(stored(), SEED, in_force_keys=held)
    assert list(order) == rule(SEED, [key for key in ELIGIBLE_KEYS if key not in held])
    assert not held & set(order)


def test_a_document_of_one_record_is_in_the_first_round_for_every_seed() -> None:
    documents = {document_of(key) for key in ELIGIBLE_KEYS}
    for number in range(40):
        seed = f"{number:032x}"
        order = select_order(stored(), seed)
        assert "gamma" in order[: len(documents)]


def test_a_topic_whose_keys_follow_no_convention_makes_every_record_its_own_document() -> None:
    keys = ["notes", "plan", "ideas", "log", "draft"]
    order = select_order([record(key) for key in keys], SEED)
    assert list(order) == sorted(keys, key=lambda key: rank(SEED, key))


def test_an_empty_eligible_set_yields_an_empty_order() -> None:
    assert select_order([], SEED) == ()
    assert select_order([record("a", words=0)], SEED) == ()
    assert (
        select_order(stored(), SEED, excluded_documents=["alpha", "beta", "gamma", "delta"]) == ()
    )


def test_the_order_is_a_tuple_of_every_eligible_key_once() -> None:
    order = select_order(stored(), SEED)
    assert isinstance(order, tuple)
    assert sorted(order) == sorted(ELIGIBLE_KEYS)


def test_a_citation_key_given_twice_is_refused() -> None:
    with pytest.raises(ValueError, match="twice"):
        select_order([record("a-s01-x"), record("a-s01-x")], SEED)


def test_a_record_cannot_claim_a_document_its_key_does_not_give() -> None:
    with pytest.raises(ValueError, match="document"):
        SourceRecord(citation_key="a-s01-x", document_key="b", prose_words=60)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("key", "document"),
    [
        ("foo-s01-bar", "foo"),
        ("foo-s99-bar-s01-baz", "foo"),
        ("foo-s1-bar", "foo-s1-bar"),
        ("foo-s100-bar", "foo-s100-bar"),
        ("foo-s001-bar", "foo-s001-bar"),
        ("foo-s\u0660\u0661-bar", "foo-s\u0660\u0661-bar"),
        ("foo-s\uff10\uff11-bar", "foo-s\uff10\uff11-bar"),
        ("foo-s01", "foo-s01"),
        ("foo-S01-bar", "foo-S01-bar"),
    ],
    ids=[
        "two-digits",
        "the-first-segment-wins",
        "one-digit",
        "three-digits",
        "leading-zero-three-digits",
        "arabic-indic-digits",
        "fullwidth-digits",
        "no-closing-hyphen",
        "capital-s",
    ],
)
def test_a_section_segment_is_a_hyphen_an_s_two_ascii_digits_and_a_hyphen(
    key: str, document: str
) -> None:
    assert document_key_of(key) == document


def test_a_key_with_one_or_three_digits_after_the_s_is_not_a_section_of_its_prefix() -> None:
    keys = ["foo", "foo-s1-a", "foo-s100-b"]

    assert sorted(select_order([record(key) for key in keys], SEED)) == sorted(keys)


@pytest.mark.parametrize("parameter", ["excluded_documents", "in_force_keys"])
def test_a_bare_string_is_refused_as_an_exclusion_and_the_error_names_the_parameter(
    parameter: str,
) -> None:
    records = [record("a"), record("l"), record("zzz")]

    with pytest.raises(TypeError, match=parameter):
        select_order(records, SEED, **{parameter: "alphabet"})  # type: ignore[arg-type]


def test_an_exclusion_given_as_a_set_a_tuple_or_a_list_still_leaves_the_keys_out() -> None:
    records = [record("a"), record("l"), record("zzz")]
    for holder in (frozenset({"a", "l"}), ("a", "l"), ["a", "l"]):
        assert list(select_order(records, SEED, in_force_keys=holder)) == ["zzz"]


#: Worked out with a throwaway script of ``hashlib`` alone (text encoded as UTF-8 with the
#: ``surrogatepass`` handler), one hash cross-checked with ``shasum -a 256`` over the bytes
#: ``ed b2 80`` and ``ed a0 80`` a lone surrogate takes.
SURROGATE_SEED = "0011\udc80ff"
SURROGATE_KEY = "a-s01-\ud800"
SURROGATE_ORDER = ["b-s01-y", "a-s02-x", "c", SURROGATE_KEY]


def test_a_key_and_a_seed_holding_lone_surrogates_give_the_one_order_and_no_encoding_error() -> (
    None
):
    records = [record(SURROGATE_KEY), record("a-s02-x"), record("b-s01-y"), record("c")]

    assert list(select_order(records, SURROGATE_SEED)) == SURROGATE_ORDER


def test_a_text_without_surrogates_is_ranked_as_it_was_by_its_utf8_bytes() -> None:
    assert rank(SEED, "beta-s01-x") == hashlib.sha256(f"{SEED}\nbeta-s01-x".encode()).hexdigest()
    assert list(select_order(stored(), SEED)) == LITERAL_ORDER


def test_a_drawn_seed_is_thirty_two_hex_digits_and_two_draws_differ() -> None:
    first, second = draw_seed(), draw_seed()
    assert re.fullmatch(r"[0-9a-f]{32}", first)
    assert re.fullmatch(r"[0-9a-f]{32}", second)
    assert first != second


def test_a_selection_is_a_frozen_value() -> None:
    selection = Selection(
        corpus_ref="a" * 40,  # type: ignore[arg-type]
        seed=SEED,  # type: ignore[arg-type]
        seed_drawn=False,
        order=tuple(LITERAL_ORDER),  # type: ignore[arg-type]
        excluded_documents=("delta",),  # type: ignore[arg-type]
        excluded_in_force=InForceExclusion(sha256="b" * 64, records=2),
    )
    with pytest.raises(AttributeError):
        selection.seed = OTHER_SEED  # type: ignore[misc]
    assert selection.excluded_in_force == InForceExclusion(sha256="b" * 64, records=2)


FRONTMATTER = "---\nschema_version: 1\ntype: source\ntitle: words that are not prose at all\n---\n"


def prose(count: int) -> str:
    return " ".join(f"w{number}" for number in range(count)) + "\n"


def count_of(text: str) -> int:
    return source_record("k-s01-a", text).prose_words


def test_a_records_words_leave_out_its_frontmatter() -> None:
    assert count_of(FRONTMATTER + "\n" + prose(7)) == 7


def test_a_records_words_leave_out_its_headings() -> None:
    assert (
        count_of(FRONTMATTER + "\n# A heading of five words\n\n## And another\n\n" + prose(7)) == 7
    )


def test_a_records_words_leave_out_every_line_that_holds_only_links() -> None:
    links = (
        "[[a-page]]\n"
        "[[a-page|with a label]] [[another]]\n"
        "[a label](https://example.org/x)\n"
        "- [[bulleted]]\n"
        "* [labelled](notes.md) , [[b]]\n"
        "<https://example.org/y>\n"
        "https://example.org/z\n"
    )
    assert count_of(FRONTMATTER + "\n" + links + prose(7)) == 7


def test_a_line_with_prose_and_a_link_counts_whole() -> None:
    assert count_of("See [[a-page]] for more words here\n") == 6


def test_a_record_without_frontmatter_counts_its_whole_text() -> None:
    assert count_of("# Title\n" + prose(9)) == 9
    assert count_of("---\nnot closed " + prose(4)) == 7


def test_a_blank_text_has_no_prose() -> None:
    assert count_of("") == 0
    assert count_of(FRONTMATTER) == 0


def test_a_record_is_built_with_its_document_from_its_key() -> None:
    built = source_record("ledger-s02-closing", prose(60))
    assert built == SourceRecord(
        citation_key="ledger-s02-closing",  # type: ignore[arg-type]
        document_key="ledger",  # type: ignore[arg-type]
        prose_words=60,
    )
    assert source_record("memo", prose(60)).document_key == "memo"


def test_the_module_imports_only_the_standard_library_and_the_seal() -> None:
    tree = ast.parse(Path(select.__file__).read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    outside = {
        name
        for name in imported
        if name.split(".")[0] not in sys.stdlib_module_names and name != "knotica.evals.canary.seal"
    }
    assert outside == set()


def test_every_order_of_a_few_records_is_the_one_the_rule_gives() -> None:
    keys = ["p-s01-a", "p-s02-b", "q", "r-s01-c"]
    for arrangement in itertools.permutations(keys):
        order = select_order([record(key) for key in arrangement], SEED)
        assert list(order) == rule(SEED, keys)
