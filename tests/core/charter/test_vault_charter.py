"""A vault's charter: its rules, its one validation, its parser, its renderer and its reader."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from knotica.core.goals.record import Absent, Unreadable
from knotica.core.principal import Principal
from knotica.core.vault_charter import (
    CHARTER_PATH,
    FIELDS,
    PROBLEM_KINDS,
    RULES,
    CharterSet,
    DraftFields,
    Invalid,
    Valid,
    VaultCharter,
    VaultKind,
    parse,
    read_in,
    render,
    validate_draft,
)
from knotica.core.vault_layout import machine_record_kind
from knotica.store.local import LocalFSStore

OWNER = Principal("human", "owner", "cli")
STAMP = "2026-12-20T10:00:00Z"
ASTRAL = "\U0001f600"


def a_draft(**changes: Any) -> dict[str, Any]:
    draft: dict[str, Any] = {
        "kind": "subject",
        "summary": "Agent memory systems and how they are evaluated.",
        "covers": ["agent memory", "retrieval benchmarks"],
        "leaves_out": ["model training"],
        "owner_words": "I keep what I read about agents that remember.",
    }
    draft.update(changes)
    return draft


def a_charter(**changes: Any) -> VaultCharter:
    fields: dict[str, Any] = {
        "schema_version": 1,
        "kind": VaultKind.SUBJECT,
        "summary": "Agent memory systems and how they are evaluated.",
        "covers": ("agent memory", "retrieval benchmarks"),
        "leaves_out": ("model training",),
        "owner_words": "I keep what I read about agents that remember.",
        "approved_at": STAMP,
        "approved_by": OWNER,
    }
    fields.update(changes)
    return VaultCharter(**fields)


def a_record(**changes: Any) -> dict[str, Any]:
    """The stored record as a JSON object; a field set to ``None`` is left out."""
    record = json.loads(render(a_charter()))
    record.update(changes)
    return {key: value for key, value in record.items() if value is not None}


def stored(**changes: Any) -> str:
    return json.dumps(a_record(**changes))


def valid_fields(**changes: Any) -> DraftFields:
    checked = validate_draft(a_draft(**changes))
    assert isinstance(checked, Valid), checked
    return checked.fields


def problems_of(raw: dict[str, Any] | None) -> tuple[Any, ...]:
    checked = validate_draft(raw)
    assert isinstance(checked, Invalid), checked
    return checked.problems


def a_vault(tmp_path: Path) -> LocalFSStore:
    vault = tmp_path / "vault"
    vault.mkdir()
    return LocalFSStore(vault)


def put_charter(store: LocalFSStore, content: str | bytes) -> Path:
    target = store.root / CHARTER_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        target.write_bytes(content)
    else:
        target.write_text(content, encoding="utf-8")
    return target


# --- the five rules -----------------------------------------------------------------------------


def test_the_rules_are_one_sentence_for_each_field_in_the_order_a_draft_is_read() -> None:
    assert tuple(RULES) == FIELDS == ("kind", "summary", "covers", "leaves_out", "owner_words")
    assert all(sentence.endswith(".") for sentence in RULES.values())


def test_the_rules_state_the_limits_the_validation_enforces() -> None:
    assert "subject" in RULES["kind"] and "project" in RULES["kind"] and "personal" in RULES["kind"]
    assert "1,024" in RULES["summary"]
    assert "1 to 12" in RULES["covers"] and "120" in RULES["covers"]
    assert "0 to 12" in RULES["leaves_out"] and "120" in RULES["leaves_out"]
    assert "2,000" in RULES["owner_words"]


def test_the_problem_kinds_are_the_closed_seven_the_act_answers() -> None:
    assert set(PROBLEM_KINDS) == {
        "field_empty",
        "field_too_long",
        "too_many_items",
        "kind_unknown",
        "item_has_line_break",
        "item_repeated",
        "field_unknown",
    }


# --- what a draft holds -------------------------------------------------------------------------

ONE_WRONG = [
    pytest.param({"kind": None}, "kind", "field_empty", id="no-kind"),
    pytest.param({"kind": "team"}, "kind", "kind_unknown", id="kind-team"),
    pytest.param({"kind": "Subject"}, "kind", "kind_unknown", id="kind-in-upper-case"),
    pytest.param({"summary": ""}, "summary", "field_empty", id="empty-summary"),
    pytest.param({"summary": "s" * 1025}, "summary", "field_too_long", id="summary-of-1025"),
    pytest.param({"covers": []}, "covers", "field_empty", id="empty-covers"),
    pytest.param(
        {"covers": [f"c{n}" for n in range(13)]}, "covers", "too_many_items", id="13-covers"
    ),
    pytest.param({"covers": ["c" * 121]}, "covers[0]", "field_too_long", id="a-cover-of-121"),
    pytest.param(
        {"covers": ["one\ntwo"]}, "covers[0]", "item_has_line_break", id="a-cover-with-a-break"
    ),
    pytest.param({"covers": ["twice", "twice"]}, "covers[1]", "item_repeated", id="a-cover-twice"),
    pytest.param(
        {"leaves_out": [f"l{n}" for n in range(13)]},
        "leaves_out",
        "too_many_items",
        id="13-left-out",
    ),
    pytest.param(
        {"leaves_out": ["one\ntwo"]},
        "leaves_out[0]",
        "item_has_line_break",
        id="a-left-out-with-a-break",
    ),
    pytest.param({"owner_words": ""}, "owner_words", "field_empty", id="empty-owner-words"),
    pytest.param(
        {"owner_words": "o" * 2001}, "owner_words", "field_too_long", id="owner-words-of-2001"
    ),
]


@pytest.mark.parametrize(("wrong", "where", "kind"), ONE_WRONG)
def test_a_draft_wrong_in_one_way_answers_one_problem_naming_its_place_and_its_fix(
    wrong: dict[str, Any], where: str, kind: str
) -> None:
    draft = {key: value for key, value in a_draft(**wrong).items() if value is not None}

    (problem,) = problems_of(draft)

    assert (problem.kind, problem.where) == (kind, where)
    assert problem.message.strip() and problem.fix.strip(), problem


@pytest.mark.parametrize("kind", ["subject", "project", "personal"])
def test_a_draft_at_every_upper_bound_in_code_points_outside_the_basic_plane_is_valid(
    kind: str,
) -> None:
    checked = validate_draft(
        {
            "kind": kind,
            "summary": ASTRAL * 1024,
            "covers": [chr(0x1F300 + n) * 120 for n in range(12)],
            "leaves_out": [chr(0x1F400 + n) * 120 for n in range(12)],
            "owner_words": ASTRAL * 2000,
        }
    )

    assert isinstance(checked, Valid)
    assert checked.fields.kind == VaultKind(kind)
    assert len(checked.fields.summary) == 1024 and len(checked.fields.owner_words) == 2000


@pytest.mark.parametrize(
    ("wrong", "where"),
    [
        ({"summary": ASTRAL * 1025}, "summary"),
        ({"covers": [ASTRAL * 121]}, "covers[0]"),
        ({"owner_words": ASTRAL * 2001}, "owner_words"),
    ],
)
def test_one_code_point_over_a_bound_outside_the_basic_plane_is_a_problem(
    wrong: dict[str, Any], where: str
) -> None:
    (problem,) = problems_of(a_draft(**wrong))

    assert (problem.kind, problem.where) == ("field_too_long", where)


@pytest.mark.parametrize("nothing", [None, {}])
def test_a_draft_with_nothing_drafted_answers_one_problem_for_each_required_field(
    nothing: dict[str, Any] | None,
) -> None:
    problems = problems_of(nothing)

    assert [(problem.kind, problem.where) for problem in problems] == [
        ("field_empty", "kind"),
        ("field_empty", "summary"),
        ("field_empty", "covers"),
        ("field_empty", "owner_words"),
    ]


def test_a_draft_may_leave_out_nothing_by_omitting_the_list() -> None:
    draft = {key: value for key, value in a_draft().items() if key != "leaves_out"}

    checked = validate_draft(draft)

    assert isinstance(checked, Valid) and checked.fields.leaves_out == ()


def test_an_entry_is_named_by_its_zero_based_place_in_the_list_as_it_was_sent() -> None:
    covers = ["fine", "also fine", "fine too", "x" * 121]

    (problem,) = problems_of(a_draft(covers=covers))

    assert problem.where == "covers[3]"


def test_a_repeated_entry_is_named_where_it_repeats() -> None:
    (problem,) = problems_of(a_draft(leaves_out=["a", "b", "a"]))

    assert (problem.kind, problem.where) == ("item_repeated", "leaves_out[2]")


def test_a_blank_entry_is_an_empty_one() -> None:
    (problem,) = problems_of(a_draft(covers=["fine", "   "]))

    assert (problem.kind, problem.where) == ("field_empty", "covers[1]")


@pytest.mark.parametrize("separator", ["\r", "\x0b", "\x0c", "\x85", " "])
def test_every_line_separator_breaks_a_line_in_an_entry(separator: str) -> None:
    (problem,) = problems_of(a_draft(covers=[f"one{separator}two"]))

    assert problem.kind == "item_has_line_break"


def test_a_summary_may_run_over_several_lines() -> None:
    assert isinstance(validate_draft(a_draft(summary="first line\n\nsecond line")), Valid)


@pytest.mark.parametrize(
    ("wrong", "where"),
    [
        ({"summary": 5}, "summary"),
        ({"owner_words": ["a"]}, "owner_words"),
        ({"covers": "agent memory"}, "covers"),
        ({"covers": ["fine", 7]}, "covers[1]"),
        ({"leaves_out": {"a": "b"}}, "leaves_out"),
    ],
)
def test_a_value_of_the_wrong_type_is_an_empty_field_and_never_an_exception(
    wrong: dict[str, Any], where: str
) -> None:
    (problem,) = problems_of(a_draft(**wrong))

    assert (problem.kind, problem.where) == ("field_empty", where)


def test_a_kind_of_the_wrong_type_is_an_unknown_kind() -> None:
    (problem,) = problems_of(a_draft(kind=5))

    assert (problem.kind, problem.where) == ("kind_unknown", "kind")


def test_a_key_the_draft_may_not_hold_is_a_problem_of_its_own_after_the_fields() -> None:
    problems = problems_of(a_draft(summary="", approved_by="me", extra={}))

    assert [(problem.kind, problem.where) for problem in problems] == [
        ("field_empty", "summary"),
        ("field_unknown", "approved_by"),
        ("field_unknown", "extra"),
    ]


def test_a_valid_draft_carries_exactly_the_five_fields_in_their_types() -> None:
    assert valid_fields() == DraftFields(
        kind=VaultKind.SUBJECT,
        summary="Agent memory systems and how they are evaluated.",
        covers=("agent memory", "retrieval benchmarks"),
        leaves_out=("model training",),
        owner_words="I keep what I read about agents that remember.",
    )


# --- the stored record reads by the same rules --------------------------------------------------


def test_a_stored_record_parses_to_a_set_charter_with_every_field() -> None:
    read = parse(render(a_charter()))

    assert read == CharterSet(a_charter(), newer=False)


@pytest.mark.parametrize(("wrong", "where", "kind"), ONE_WRONG)
def test_a_stored_record_breaking_a_rule_of_a_draft_reads_unreadable_malformed(
    wrong: dict[str, Any], where: str, kind: str
) -> None:
    read = parse(stored(**wrong))

    assert isinstance(read, Unreadable) and read.reason == "malformed", read
    assert where in read.detail, read.detail


def test_a_stored_record_may_leave_out_nothing_by_omitting_the_list() -> None:
    read = parse(stored(leaves_out=None))

    assert isinstance(read, CharterSet) and read.charter.leaves_out == ()


def test_a_stored_record_that_is_not_json_reads_malformed() -> None:
    read = parse("{not json")

    assert isinstance(read, Unreadable) and read.reason == "malformed"


@pytest.mark.parametrize("text", ["[]", "null", '"charter"', "3"])
def test_a_stored_record_that_is_not_an_object_reads_malformed(text: str) -> None:
    read = parse(text)

    assert isinstance(read, Unreadable) and read.reason == "malformed"


def test_a_stored_record_nested_past_the_depth_json_allows_reads_malformed() -> None:
    read = parse("[" * 100_000)

    assert isinstance(read, Unreadable) and read.reason == "malformed"


@pytest.mark.parametrize(
    "changes",
    [
        {"schema_version": 0},
        {"schema_version": True},
        {"schema_version": "1"},
        {"schema_version": None},
        {"approved_at": None},
        {"approved_at": "yesterday"},
        {"approved_at": "2026-13-45T10:00:00Z"},
        {"approved_by": None},
        {"approved_by": "owner"},
        {"approved_by": {"kind": "human", "id": "own er", "surface": "cli"}},
        {"approved_by": {"kind": "robot", "id": "owner", "surface": "cli"}},
    ],
)
def test_a_stored_record_with_no_stamp_or_a_broken_one_reads_malformed(
    changes: dict[str, Any],
) -> None:
    read = parse(stored(**changes))

    assert isinstance(read, Unreadable) and read.reason == "malformed", read


def test_a_record_of_a_higher_version_reads_set_for_the_fields_it_knows_and_says_newer() -> None:
    read = parse(stored(schema_version=2, flavour="spicy"))

    assert isinstance(read, CharterSet) and read.newer is True
    assert read.charter.summary == a_charter().summary
    assert read.charter.extra == {"flavour": "spicy"}


def test_a_record_of_version_one_is_not_newer() -> None:
    read = parse(stored())

    assert isinstance(read, CharterSet) and read.newer is False


@pytest.mark.parametrize(
    "unknown",
    [
        pytest.param("text", id="a-string"),
        pytest.param(7, id="an-integer"),
        pytest.param(1.5, id="a-float"),
        pytest.param(True, id="a-boolean"),
        pytest.param(None, id="null"),
        pytest.param(["a", {"b": [1, 2]}], id="a-list"),
        pytest.param({"nested": {"deep": [1, "x", None]}}, id="an-object"),
    ],
)
def test_a_field_of_every_json_type_this_build_does_not_know_is_carried_unchanged(
    unknown: object,
) -> None:
    text = json.dumps({**a_record(), "mystery": unknown}, indent=2) + "\n"

    read = parse(text)

    assert isinstance(read, CharterSet)
    assert read.charter.extra == {"mystery": unknown}
    assert json.loads(render(read.charter))["mystery"] == unknown


def test_a_record_rewritten_keeps_the_unknown_fields_after_the_known_ones() -> None:
    read = parse(stored(zeta=1, alpha=2))

    assert isinstance(read, CharterSet)
    assert list(json.loads(render(read.charter))) == [
        "schema_version",
        "kind",
        "summary",
        "covers",
        "leaves_out",
        "owner_words",
        "approved_at",
        "approved_by",
        "zeta",
        "alpha",
    ]


# --- rendering ----------------------------------------------------------------------------------


def test_a_charter_renders_to_the_same_bytes_every_time() -> None:
    charter = a_charter(extra={"b": 1, "a": [1, 2]})

    assert render(charter) == render(charter)


def test_a_rendered_charter_parses_back_to_the_same_charter_and_renders_the_same_text() -> None:
    charter = a_charter(extra={"future": {"x": [1, None, "y"]}})

    read = parse(render(charter))

    assert read == CharterSet(charter, newer=False)
    assert isinstance(read, CharterSet) and render(read.charter) == render(charter)


def test_a_charter_renders_known_fields_in_a_fixed_order_with_its_stamp() -> None:
    record = json.loads(render(a_charter()))

    assert list(record) == [
        "schema_version",
        "kind",
        "summary",
        "covers",
        "leaves_out",
        "owner_words",
        "approved_at",
        "approved_by",
    ]
    assert record["kind"] == "subject"
    assert record["approved_by"] == {"kind": "human", "id": "owner", "surface": "cli"}
    assert render(a_charter()).endswith("}\n")


def test_an_unknown_field_that_names_a_known_one_never_overrides_it() -> None:
    charter = a_charter(extra={"summary": "forged", "kind": "personal", "schema_version": 9})

    record = json.loads(render(charter))

    assert record["summary"] == a_charter().summary
    assert record["kind"] == "subject" and record["schema_version"] == 1


def test_text_outside_the_basic_plane_renders_as_itself_and_not_as_an_escape() -> None:
    text = render(a_charter(summary=f"{ASTRAL} memory"))

    assert f"{ASTRAL} memory" in text and "\\ud83d" not in text


# --- reading the working tree -------------------------------------------------------------------


def test_a_vault_with_no_charter_reads_absent(tmp_path: Path) -> None:
    assert read_in(a_vault(tmp_path)) == Absent()


def test_a_vault_with_a_valid_charter_reads_it_set(tmp_path: Path) -> None:
    store = a_vault(tmp_path)
    put_charter(store, render(a_charter()))

    assert read_in(store) == CharterSet(a_charter(), newer=False)


def test_a_charter_that_is_not_json_reads_malformed(tmp_path: Path) -> None:
    store = a_vault(tmp_path)
    put_charter(store, "not json at all")

    read = read_in(store)

    assert isinstance(read, Unreadable) and read.reason == "malformed"


def test_a_charter_that_is_not_utf_8_reads_read_failed(tmp_path: Path) -> None:
    store = a_vault(tmp_path)
    put_charter(store, b'\xff\xfe{"kind": "subject"}')

    read = read_in(store)

    assert isinstance(read, Unreadable) and read.reason == "read_failed"


def test_a_charter_whose_fields_break_a_rule_reads_malformed(tmp_path: Path) -> None:
    store = a_vault(tmp_path)
    put_charter(store, stored(kind="team", covers=[f"c{n}" for n in range(13)]))

    read = read_in(store)

    assert isinstance(read, Unreadable) and read.reason == "malformed"


def test_a_link_at_the_charter_to_a_valid_charter_outside_the_vault_reads_unreadable(
    tmp_path: Path,
) -> None:
    store = a_vault(tmp_path)
    outside = tmp_path / "outside.json"
    outside.write_text(render(a_charter(summary="only the linked file says this")))
    (store.root / ".knotica").mkdir()
    (store.root / CHARTER_PATH).symlink_to(outside)

    read = read_in(store)

    assert isinstance(read, Unreadable) and read.reason == "read_failed"


def test_a_machine_folder_that_is_a_link_leaves_the_charter_unreadable(tmp_path: Path) -> None:
    store = a_vault(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "charter.json").write_text(render(a_charter()))
    (store.root / ".knotica").symlink_to(elsewhere, target_is_directory=True)

    read = read_in(store)

    assert isinstance(read, Unreadable) and read.reason == "read_failed"


def test_a_dangling_link_at_the_charter_reads_unreadable_and_not_absent(tmp_path: Path) -> None:
    store = a_vault(tmp_path)
    (store.root / ".knotica").mkdir()
    (store.root / CHARTER_PATH).symlink_to(tmp_path / "nowhere.json")

    read = read_in(store)

    assert isinstance(read, Unreadable) and read.reason == "read_failed"


def test_a_folder_at_the_charters_place_reads_read_failed(tmp_path: Path) -> None:
    store = a_vault(tmp_path)
    (store.root / CHARTER_PATH).mkdir(parents=True)

    read = read_in(store)

    assert isinstance(read, Unreadable) and read.reason == "read_failed"


def test_a_charter_of_a_higher_version_reads_set_and_newer_in_the_working_tree(
    tmp_path: Path,
) -> None:
    store = a_vault(tmp_path)
    put_charter(store, stored(schema_version=2, flavour="spicy"))

    read = read_in(store)

    assert isinstance(read, CharterSet) and read.newer is True


def test_reading_the_working_tree_changes_nothing_in_it(tmp_path: Path) -> None:
    store = a_vault(tmp_path)
    target = put_charter(store, render(a_charter()))
    before = (target.read_bytes(), target.stat().st_mtime_ns, sorted(store.root.rglob("*")))

    read_in(store)

    assert (target.read_bytes(), target.stat().st_mtime_ns, sorted(store.root.rglob("*"))) == before


# --- where the charter lives --------------------------------------------------------------------


def test_the_charters_path_is_the_one_the_merge_guard_protects() -> None:
    assert CHARTER_PATH == ".knotica/charter.json"
    assert machine_record_kind(CHARTER_PATH) == "vault-charter"
