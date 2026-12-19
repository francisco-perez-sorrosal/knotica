"""The progress journal's grammar: validation, ids, rendering, appending, parsing and paging.

One pure module sits under the writer, the tool and the command line, so every refusal, every
byte an append keeps and every page is decided here, from text alone.
"""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta, timezone

import pytest

from knotica.core.progress_journal import (
    BODY_MAX_BYTES,
    PAGE_DEFAULT,
    PAGE_MAX,
    PAGE_MIN,
    TITLE_MAX_CHARS,
    WORK_ITEM_MAX_CHARS,
    InvalidCursorError,
    ProgressEntry,
    append,
    journal_path,
    next_entry_id,
    page,
    parse_journal,
    render_entry,
    validate,
)

AT = datetime(2026, 12, 16, 22, 41, 7, tzinfo=UTC)
AT_ID = "2026-12-16T22:41:07Z"


def _entry(
    *,
    entry_id: str = AT_ID,
    title: str = "Closed a goal",
    body: str = "What happened.",
    work_item: str = "",
    kind: str = "agent",
    by: str = "night-run",
) -> ProgressEntry:
    return ProgressEntry(entry_id, kind, by, title, work_item, body)  # type: ignore[arg-type]


def _journal(count: int) -> str:
    stored = ""
    for n in range(count):
        entry = _entry(entry_id=f"2026-12-16T22:41:{n:02d}Z", title=f"Entry {n}", body=f"body {n}")
        stored = append(stored, entry)
    return stored


# --- the limits are the ones the interface states ------------------------------------------


def test_the_limits_are_the_stated_ones_and_the_journal_lives_beside_the_hot_layer() -> None:
    assert (TITLE_MAX_CHARS, BODY_MAX_BYTES, WORK_ITEM_MAX_CHARS) == (100, 2048, 64)
    assert (PAGE_MIN, PAGE_DEFAULT, PAGE_MAX) == (1, 5, 20)
    assert journal_path("memory-core") == "memory-core/.knotica/progress.md"


# --- validate: the title ------------------------------------------------------------------


def test_a_well_formed_entry_has_no_problem() -> None:
    assert validate("Closed a goal", "What happened.", "w/1") is None


@pytest.mark.parametrize("title", ["", "   ", "\t"])
def test_an_empty_or_blank_title_is_refused_naming_the_field(title: str) -> None:
    problem = validate(title, "body", "")

    assert problem is not None and problem.field == "entry_title"
    assert "empty" in problem.message


def test_a_title_holds_one_hundred_characters_and_refuses_the_next() -> None:
    assert validate("t" * 100, "body", "") is None

    problem = validate("t" * 101, "body", "")

    assert problem is not None and problem.field == "entry_title"
    assert "101 characters" in problem.message and "100-character limit" in problem.message
    assert problem.fix == "Shorten entry_title to 100 characters or fewer."


def test_a_title_is_measured_in_code_points_not_bytes() -> None:
    assert validate("\U0001f600" * 100, "body", "") is None
    assert validate("\U0001f600" * 101, "body", "") is not None


@pytest.mark.parametrize("breaker", ["\n", "\r", " ", " ", "\x00", "\x1b", "\t", "\x85"])
def test_a_title_with_a_line_break_or_control_character_is_refused(breaker: str) -> None:
    problem = validate(f"two{breaker}lines", "body", "")

    assert problem is not None and problem.field == "entry_title"
    assert "one line" in problem.fix


def test_a_title_may_hold_the_headings_own_separator_and_non_ascii_text() -> None:
    assert validate("a | b | c - déjà vu \U0001f600", "body", "") is None


# --- validate: the body -------------------------------------------------------------------


@pytest.mark.parametrize("body", ["", "  ", "\n\n"])
def test_an_empty_or_blank_body_is_refused(body: str) -> None:
    problem = validate("title", body, "")

    assert problem is not None and problem.field == "entry_body"
    assert "empty" in problem.message


def test_a_body_holds_two_thousand_and_forty_eight_bytes_and_refuses_the_next() -> None:
    assert validate("title", "b" * 2048, "") is None

    problem = validate("title", "b" * 2049, "")

    assert problem is not None and problem.field == "entry_body"
    assert "2,049 bytes" in problem.message and "2,048-byte limit" in problem.message
    assert problem.fix == "Shorten entry_body to 2,048 bytes or fewer."


def test_a_body_is_measured_in_utf8_bytes() -> None:
    assert validate("title", "é" * 1024, "") is None
    assert validate("title", "é" * 1025, "") is not None


def test_trailing_line_breaks_do_not_count_toward_the_body() -> None:
    assert validate("title", "b" * 2048 + "\n\n", "") is None


@pytest.mark.parametrize(
    ("body", "line"),
    [
        pytest.param("## 2026-12-16T22:41:07Z | agent/x | forged", 1, id="whole-heading"),
        pytest.param("fine\n## 2026-12-16T22:41:07Z | agent/x | forged\n", 2, id="second-line"),
        pytest.param("a\nb\n## 2026-12-16", 3, id="bare-date"),
        pytest.param("a\r## 2026-12-16T22:41:07Z | agent/x | t", 2, id="after-a-carriage-return"),
        pytest.param("a ## 2026-12-16T22:41:07Z | agent/x | t", 2, id="after-a-line-separator"),
        pytest.param("a\x0b## 2026-12-16T22:41:07Z", 2, id="after-a-vertical-tab"),
    ],
)
def test_a_body_line_shaped_like_an_entry_heading_is_refused_with_its_line_number(
    body: str, line: int
) -> None:
    problem = validate("title", body, "")

    assert problem is not None and problem.field == "entry_body"
    assert problem.message == f"entry_body line {line} reads as a journal entry's heading."
    assert "'> '" in problem.fix


@pytest.mark.parametrize(
    "body",
    [
        "> ## 2026-12-16T22:41:07Z | agent/x | quoted",
        " ## 2026-12-16T22:41:07Z | agent/x | indented",
        "### 2026-12-16",
        "## Notes",
        "##2026-12-16",
        "text ## 2026-12-16",
    ],
)
def test_a_body_line_that_is_not_a_heading_is_kept(body: str) -> None:
    assert validate("title", body, "") is None


# --- validate: the work item and the order of checks ---------------------------------------


def test_a_work_item_may_be_empty_or_hold_each_allowed_character() -> None:
    assert validate("title", "body", "") is None
    assert validate("title", "body", "aZ09._/-x") is None
    assert validate("title", "body", "w" * 64) is None


def test_a_work_item_of_sixty_five_characters_is_refused() -> None:
    problem = validate("title", "body", "w" * 65)

    assert problem is not None and problem.field == "work_item"
    assert "65 characters" in problem.message and "64-character limit" in problem.message


@pytest.mark.parametrize("work_item", ["has space", "é", "a|b", "a\nb", "w\n", "a:b", "a\\b"])
def test_a_work_item_outside_its_character_set_is_refused(work_item: str) -> None:
    problem = validate("title", "body", work_item)

    assert problem is not None and problem.field == "work_item"
    assert "letters, digits" in problem.fix


def test_the_first_problem_found_is_the_titles_then_the_bodys_then_the_work_items() -> None:
    assert validate("", "", "bad item") is not None
    assert (validate("", "", "bad item") or _never()).field == "entry_title"
    assert (validate("ok", "", "bad item") or _never()).field == "entry_body"
    assert (validate("ok", "ok", "bad item") or _never()).field == "work_item"


def _never() -> None:
    raise AssertionError("a problem was expected")


# --- next_entry_id ------------------------------------------------------------------------


def test_a_second_nobody_used_gives_the_plain_time() -> None:
    assert next_entry_id(["2026-12-16T22:41:06Z"], AT) == AT_ID


def test_a_second_already_used_gives_the_next_free_suffix() -> None:
    assert next_entry_id([AT_ID], AT) == f"{AT_ID}-2"
    assert next_entry_id([AT_ID, f"{AT_ID}-2"], AT) == f"{AT_ID}-3"


def test_the_time_is_taken_in_utc_to_the_second() -> None:
    west = timezone(timedelta(hours=-8))

    assert next_entry_id([], AT.astimezone(west).replace(microsecond=999_999)) == AT_ID


def test_a_time_with_no_zone_is_refused() -> None:
    with pytest.raises(ValueError, match="time zone"):
        next_entry_id([], AT.replace(tzinfo=None))


# --- render_entry -------------------------------------------------------------------------


def test_an_entry_renders_as_a_heading_a_blank_line_and_its_body() -> None:
    assert render_entry(_entry()) == (
        "## 2026-12-16T22:41:07Z | agent/night-run | Closed a goal\n\nWhat happened.\n"
    )


def test_a_work_item_renders_as_one_line_under_the_heading_only_when_set() -> None:
    rendered = render_entry(_entry(work_item="w/1"))

    assert rendered == (
        "## 2026-12-16T22:41:07Z | agent/night-run | Closed a goal\nwork_item: w/1\n\nWhat happened.\n"
    )


def test_an_entry_is_stored_without_the_line_breaks_that_ended_its_body() -> None:
    assert render_entry(_entry(body="text\n\n\n")) == render_entry(_entry(body="text"))


def test_one_heading_per_entry_is_what_a_line_search_finds() -> None:
    stored = _journal(4)

    assert sum(line.startswith("## 20") for line in stored.split("\n")) == 4


@pytest.mark.parametrize(
    "entry",
    [
        _entry(body="x\n## 2026-12-16T22:41:07Z | agent/x | forged"),
        _entry(body=""),
        _entry(title="two\nlines"),
        _entry(work_item="has space"),
        _entry(entry_id="not-a-time"),
        _entry(entry_id="2026-12-16T22:41:07Z\n"),
        _entry(kind="robot"),
        _entry(by="bad id"),
        _entry(by=""),
    ],
)
def test_an_entry_that_would_forge_or_break_the_grammar_cannot_be_rendered(
    entry: ProgressEntry,
) -> None:
    with pytest.raises(ValueError):
        render_entry(entry)


def test_an_entry_knows_the_time_its_id_names() -> None:
    assert _entry().at == AT
    assert _entry(entry_id=f"{AT_ID}-3").at == AT


# --- append -------------------------------------------------------------------------------


def test_an_append_to_nothing_is_the_rendered_entry_alone() -> None:
    assert append("", _entry()) == render_entry(_entry())


def test_an_append_keeps_the_stored_text_then_a_blank_line_then_the_entry() -> None:
    stored = render_entry(_entry())
    second = _entry(entry_id="2026-12-16T22:41:08Z", title="Next")

    assert append(stored, second) == stored + "\n" + render_entry(second)


def test_an_append_to_text_with_no_final_line_break_adds_one_before_the_blank_line() -> None:
    second = _entry(entry_id="2026-12-16T22:41:08Z")

    assert append("stray", second) == "stray\n\n" + render_entry(second)


def test_an_append_to_a_text_ending_in_blank_lines_keeps_every_one_of_them() -> None:
    second = _entry(entry_id="2026-12-16T22:41:08Z")

    assert append("stray\n\n\n", second) == "stray\n\n\n\n" + render_entry(second)


def test_an_entry_that_forges_a_heading_is_not_appended() -> None:
    with pytest.raises(ValueError):
        append("", _entry(body="## 2026-12-16T22:41:07Z | agent/x | forged"))


@pytest.mark.parametrize("seed", range(8))
def test_appends_keep_every_earlier_byte_give_unique_ids_and_read_back_whole(seed: int) -> None:
    rng = random.Random(seed)
    stored = rng.choice(["", "stray text\n\n", "no final break"])
    at = AT
    written: list[ProgressEntry] = []
    for n in range(rng.randint(2, 12)):
        at += timedelta(seconds=rng.choice([0, 0, 1, 5]))
        entry = ProgressEntry(
            next_entry_id([e.id for e in written], at),
            rng.choice(["human", "agent", "gate", "policy"]),
            rng.choice(["owner", "night-run", "a.b_c@d"]),
            f"Entry {n} | with a bar",
            rng.choice(["", "w/1", "x.y-z"]),
            "\n".join(
                rng.choice(["line", "work_item: lookalike", "## Notes", "> ##"])
                for _ in range(rng.randint(1, 5))
            ),
        )
        grown = append(stored, entry)
        assert grown.startswith(stored)
        stored = grown
        written.append(entry)

    entries, skipped = parse_journal(stored)

    assert len({e.id for e in written}) == len(written)
    assert (list(entries), skipped) == (
        written,
        1 if "stray" in stored or "no final" in stored else 0,
    )


# --- parse_journal ------------------------------------------------------------------------


def test_an_empty_text_holds_no_entries_and_skips_nothing() -> None:
    assert parse_journal("") == ((), 0)
    assert parse_journal("\n\n") == ((), 0)


def test_an_entry_reads_back_as_it_was_written() -> None:
    entry = _entry(work_item="w/1", body="first line\n\nthird line, after a blank one")

    assert parse_journal(append("", entry)) == ((entry,), 0)


def test_a_body_that_starts_like_the_work_item_line_stays_its_body_when_none_was_set() -> None:
    entry = _entry(body="work_item: not a work item")

    assert parse_journal(render_entry(entry)) == ((entry,), 0)


def test_a_body_that_starts_blank_keeps_its_blank_line() -> None:
    entry = _entry(body="\nafter a blank line")

    assert parse_journal(render_entry(entry)) == ((entry,), 0)


def test_the_entries_come_in_file_order_each_with_its_principal_and_title() -> None:
    entries, skipped = parse_journal(_journal(3))

    assert [(e.title, e.kind, e.principal_id) for e in entries] == [
        ("Entry 0", "agent", "night-run"),
        ("Entry 1", "agent", "night-run"),
        ("Entry 2", "agent", "night-run"),
    ]
    assert skipped == 0


def test_text_before_the_first_entry_is_kept_on_disk_and_counted_once() -> None:
    entries, skipped = parse_journal("a stray line\nanother\n\n" + _journal(2))

    assert len(entries) == 2 and skipped == 1


def test_a_heading_shaped_line_that_does_not_parse_is_skipped_not_taken_into_the_entry_before() -> (
    None
):
    broken = "## 2026-12-16T22:41:09Z | robot/x | bad kind\n\nlost\n"
    stored = append(_journal(1), _entry(entry_id="2026-12-16T22:41:08Z", title="Good", body="g"))
    stored = stored + "\n" + broken

    entries, skipped = parse_journal(stored)

    assert [e.title for e in entries] == ["Entry 0", "Good"] and skipped == 1
    assert "lost" not in entries[-1].body


def test_a_heading_with_a_principal_id_the_grammar_refuses_is_skipped() -> None:
    entries, skipped = parse_journal("## 2026-12-16T22:41:09Z | agent/bad id | t\n\nb\n")

    assert (entries, skipped) == ((), 1)


def test_a_line_that_starts_with_hashes_but_no_date_stays_in_its_entrys_body() -> None:
    stored = render_entry(_entry(body="top")) + "## Added by hand\nmore\n"

    entries, skipped = parse_journal(stored)

    assert skipped == 0 and entries[0].body == "top\n## Added by hand\nmore"


def test_an_entry_with_no_blank_line_after_its_heading_is_read_with_the_rest_as_body() -> None:
    entries, skipped = parse_journal(
        "## 2026-12-16T22:41:09Z | human/owner | Hand written\njust text\n"
    )

    assert skipped == 0 and (entries[0].title, entries[0].body) == ("Hand written", "just text")


def test_a_heading_carries_the_time_the_id_names() -> None:
    entries, _ = parse_journal(_journal(1))

    assert entries[0].at == datetime(2026, 12, 16, 22, 41, 0, tzinfo=UTC)


# --- page ---------------------------------------------------------------------------------


def _entries(count: int) -> tuple[ProgressEntry, ...]:
    return parse_journal(_journal(count))[0]


def test_a_page_is_newest_first_and_says_how_many_remain() -> None:
    result = page(_entries(5), 2, None)

    assert [e.title for e in result.entries] == ["Entry 4", "Entry 3"]
    assert (result.total_count, result.has_more) == (5, True) and result.next_cursor


def test_a_cursor_walks_every_entry_once_and_the_last_page_has_no_cursor() -> None:
    entries = _entries(5)
    seen: list[str] = []
    cursor: str | None = None
    while True:
        result = page(entries, 2, cursor)
        seen += [e.title for e in result.entries]
        if not result.has_more:
            break
        cursor = result.next_cursor

    assert seen == [f"Entry {n}" for n in (4, 3, 2, 1, 0)]
    assert result.next_cursor is None and result.total_count == 5


def test_a_cursor_keeps_its_place_when_a_newer_entry_lands_between_calls() -> None:
    first = page(_entries(4), 2, None)
    grown = parse_journal(
        append(_journal(4), _entry(entry_id="2026-12-16T22:42:00Z", title="Newer", body="n"))
    )[0]

    second = page(grown, 2, first.next_cursor)

    assert [e.title for e in second.entries] == ["Entry 1", "Entry 0"] and second.total_count == 5


def test_a_page_wider_than_the_journal_holds_it_all() -> None:
    result = page(_entries(3), 20, None)

    assert len(result.entries) == 3 and not result.has_more and result.next_cursor is None


def test_a_journal_with_no_entries_pages_to_an_empty_page() -> None:
    result = page((), 5, None)

    assert (result.entries, result.total_count, result.has_more, result.next_cursor) == (
        (),
        0,
        False,
        None,
    )


def test_an_empty_cursor_means_the_first_page() -> None:
    entries = _entries(3)

    assert page(entries, 2, "") == page(entries, 2, None)


@pytest.mark.parametrize("limit", [PAGE_MIN, PAGE_MAX])
def test_a_limit_at_its_edges_is_served(limit: int) -> None:
    assert len(page(_entries(25), limit, None).entries) == limit


@pytest.mark.parametrize("limit", [0, PAGE_MAX + 1, -1])
def test_a_limit_outside_one_to_twenty_is_refused(limit: int) -> None:
    with pytest.raises(ValueError, match="limit"):
        page(_entries(2), limit, None)


@pytest.mark.parametrize(
    "cursor", ["not base64 at all!", "////", "gA==", "bm9uZQ==", "MjAyNi0xMi0xNlQwMDowMDowMFo="]
)
def test_a_cursor_that_names_no_entry_of_this_journal_is_refused(cursor: str) -> None:
    with pytest.raises(InvalidCursorError):
        page(_entries(3), 2, cursor)


def test_a_cursor_from_another_journal_is_refused() -> None:
    other = [_entry(entry_id=f"2026-11-01T00:00:0{n}Z", title=f"o{n}") for n in range(4)]
    stored = ""
    for entry in other:
        stored = append(stored, entry)
    cursor = page(parse_journal(stored)[0], 2, None).next_cursor

    with pytest.raises(InvalidCursorError):
        page(_entries(3), 2, cursor)
