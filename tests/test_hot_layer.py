"""The hot layer's cap, stamp and reader: one pure module under every reader and the writer."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path, PurePath

import pytest

from knotica.core.hot_layer import (
    HARD_LIMIT_BYTES,
    SOFT_LIMIT_BYTES,
    Absent,
    HotStamp,
    Present,
    Unreadable,
    cut,
    hot_path,
    measure,
    read_hot,
    render_stamped,
    split_stamp,
)
from knotica.core.principal import Principal
from knotica.store import LocalFSStore

AT = datetime(2026, 12, 16, 20, 30, 0, tzinfo=UTC)
AN_AGENT = Principal("agent", "night-run", "mcp")
A_PERSON = Principal("human", "owner", "cli")


def _store_with(tmp_path: Path, content: bytes | None) -> LocalFSStore:
    """A vault root holding one topic's layer with exactly ``content`` (none: no file)."""
    if content is not None:
        layer = tmp_path / hot_path("topic")
        layer.parent.mkdir(parents=True)
        layer.write_bytes(content)
    else:
        (tmp_path / "topic").mkdir()
    return LocalFSStore(tmp_path)


# --- the cap and the measure ---------------------------------------------------------------


def test_the_cap_is_2048_bytes_and_the_soft_level_1536() -> None:
    assert (HARD_LIMIT_BYTES, SOFT_LIMIT_BYTES) == (2048, 1536)


def test_the_layer_lives_in_the_topics_machine_folder() -> None:
    assert hot_path("memory-core") == "memory-core/.knotica/HOT.md"


@pytest.mark.parametrize(
    ("body", "size"),
    [("", 0), ("abc", 3), ("é", 2), ("€", 3), ("😀", 4), ("a\nb\n", 4)],
)
def test_the_size_is_counted_in_bytes_of_utf8_not_characters(body: str, size: int) -> None:
    assert measure(body) == size


# --- cutting at a line boundary ------------------------------------------------------------


def test_a_body_within_the_limit_is_not_cut() -> None:
    body = "one\ntwo\n"

    assert cut(body, 8) == body
    assert cut(body, 100) == body


def test_a_body_over_the_limit_is_cut_after_its_last_whole_line() -> None:
    assert cut("one\ntwo\nthree\n", 10) == "one\ntwo\n"


def test_a_line_ending_exactly_at_the_limit_is_kept_without_its_break() -> None:
    assert cut("abc\ndef\n", 3) == "abc"


def test_a_body_with_no_line_break_within_the_limit_is_cut_to_nothing() -> None:
    assert cut("a very long single line\n", 5) == ""


def test_a_limit_of_zero_cuts_everything() -> None:
    assert cut("abc\n", 0) == ""


def test_a_multibyte_character_straddling_the_limit_is_never_split() -> None:
    body = "é" * 10 + "\n" + "é" * 10 + "\n"  # a line is 21 bytes with its break

    assert cut(body, 30) == "é" * 10 + "\n"
    assert cut("é" * 30, 31) == ""


@pytest.mark.parametrize("limit", range(0, 64, 3))
def test_every_cut_is_a_prefix_within_the_limit_that_ends_on_a_line_boundary(limit: int) -> None:
    body = "".join(f"line {n} é€😀\n" for n in range(8))

    shown = cut(body, limit)

    assert measure(shown) <= limit
    assert body.startswith(shown)
    followed_by = body[len(shown) : len(shown) + 1]
    assert shown == "" or shown.endswith("\n") or followed_by == "\n"


# --- the stamp -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    ["Keep the canary out of reach.\n", "", "---\nnot a stamp\n---\n", "no break", "é€😀\n\n\n"],
)
def test_a_stamped_body_reads_back_whole_with_its_stamp(body: str) -> None:
    text = render_stamped(body, AT, AN_AGENT)

    stamp, rest = split_stamp(text)

    assert stamp == HotStamp(AT, AN_AGENT)
    assert rest == body


def test_the_stamp_is_a_two_key_front_matter_block_before_the_body() -> None:
    assert render_stamped("Body.\n", AT, AN_AGENT) == (
        "---\nwritten_at: 2026-12-16T20:30:00Z\nwritten_by: agent:night-run:mcp\n---\nBody.\n"
    )


def test_the_stamp_records_the_time_in_utc_to_the_second() -> None:
    later = datetime(2026, 12, 16, 20, 30, 59, 999_999, tzinfo=UTC)

    stamp, _ = split_stamp(render_stamped("x", later, A_PERSON))

    assert stamp is not None and stamp.at == datetime(2026, 12, 16, 20, 30, 59, tzinfo=UTC)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Just a layer.\n",
        "---\nwritten_at: 2026-12-16T20:30:00Z\n---\nonly one key\n",
        "---\nwritten_by: agent:n:mcp\nwritten_at: 2026-12-16T20:30:00Z\n---\nwrong order\n",
        "---\nwritten_at: yesterday\nwritten_by: agent:n:mcp\n---\nbad time\n",
        "---\nwritten_at: 2026-12-16T20:30:00Z\nwritten_by: robot:n:mcp\n---\nbad kind\n",
        "---\nwritten_at: 2026-12-16T20:30:00Z\nwritten_by: agent:n:fax\n---\nbad surface\n",
        "---\nwritten_at: 2026-12-16T20:30:00Z\nwritten_by: agent:n\n---\ntwo parts\n",
        "---\nwritten_at: 2026-12-16T20:30:00Z\nwritten_by: agent:n:mcp\nextra: 1\n---\nx\n",
        "---\nwritten_at: 2026-12-16T20:30:00Z\nwritten_by: agent:n:mcp\nno closing line\n",
    ],
)
def test_text_without_a_well_formed_stamp_reads_whole_with_no_stamp(text: str) -> None:
    assert split_stamp(text) == (None, text)


# --- reading a layer -----------------------------------------------------------------------


def test_a_topic_with_no_layer_reads_absent(tmp_path: Path) -> None:
    assert read_hot(_store_with(tmp_path, None), "topic") == Absent()


def test_a_topic_that_is_missing_reads_absent(tmp_path: Path) -> None:
    assert read_hot(LocalFSStore(tmp_path), "no-such-topic") == Absent()


def test_a_stamped_layer_reads_present_with_its_body_size_and_stamp(tmp_path: Path) -> None:
    text = render_stamped("A note.\n", AT, AN_AGENT)

    read = read_hot(_store_with(tmp_path, text.encode()), "topic")

    assert read == Present(body="A note.\n", size=8, written=HotStamp(AT, AN_AGENT))


def test_a_layer_with_no_stamp_reads_present_with_written_none(tmp_path: Path) -> None:
    read = read_hot(_store_with(tmp_path, b"By hand.\n"), "topic")

    assert isinstance(read, Present) and read.written is None and read.body == "By hand.\n"


def test_an_empty_layer_reads_present_and_empty(tmp_path: Path) -> None:
    read = read_hot(_store_with(tmp_path, b""), "topic")

    assert read == Present(body="", size=0, written=None)


def test_the_size_does_not_count_the_stamp(tmp_path: Path) -> None:
    text = render_stamped("x" * HARD_LIMIT_BYTES, AT, A_PERSON)

    read = read_hot(_store_with(tmp_path, text.encode()), "topic")

    assert isinstance(read, Present)
    assert (read.size, read.over_limit, read.truncated) == (2048, False, False)
    assert read.body == "x" * 2048


@pytest.mark.parametrize(("size", "soft"), [(1535, False), (1536, False), (1537, True)])
def test_the_soft_level_is_passed_above_1536_bytes(tmp_path: Path, size: int, soft: bool) -> None:
    read = read_hot(_store_with(tmp_path, b"h" * size), "topic")

    assert isinstance(read, Present) and read.over_soft_limit is soft
    assert read.over_limit is False


@pytest.mark.parametrize(("size", "over"), [(2047, False), (2048, False), (2049, True)])
def test_the_hard_cap_is_passed_above_2048_bytes(tmp_path: Path, size: int, over: bool) -> None:
    read = read_hot(_store_with(tmp_path, b"h" * size), "topic")

    assert isinstance(read, Present)
    assert (read.over_limit, read.truncated) == (over, over)


def test_a_layer_over_the_cap_reads_cut_at_a_line_with_its_stored_size(tmp_path: Path) -> None:
    lines = [f"line {n:03d} " + "é" * 20 for n in range(60)]  # 51 bytes a line with its break
    text = "\n".join(lines) + "\n"

    read = read_hot(_store_with(tmp_path, text.encode()[:2500]), "topic")

    assert isinstance(read, Present)
    assert (read.over_limit, read.truncated, read.size) == (True, True, 2500)
    assert measure(read.body) <= HARD_LIMIT_BYTES and text.startswith(read.body)
    assert read.body.endswith("\n")


def test_a_layer_that_is_not_utf8_reads_unreadable_not_utf8(tmp_path: Path) -> None:
    read = read_hot(_store_with(tmp_path, b"\xff\xfe not text\n"), "topic")

    assert read == Unreadable("not_utf8")


def test_a_layer_that_cannot_be_read_reads_unreadable_read_failed(tmp_path: Path) -> None:
    (tmp_path / hot_path("topic")).mkdir(parents=True)  # a folder where the file belongs

    assert read_hot(LocalFSStore(tmp_path), "topic") == Unreadable("read_failed")


def test_a_layer_an_editor_saved_with_crlf_keeps_its_stamp_and_its_bytes(tmp_path: Path) -> None:
    text = render_stamped("A note.\nSecond line.\n", AT, AN_AGENT).replace("\n", "\r\n")

    read = read_hot(_store_with(tmp_path, text.encode()), "topic")

    assert isinstance(read, Present)
    assert (read.body, read.written) == ("A note.\r\nSecond line.\r\n", HotStamp(AT, AN_AGENT))


def test_a_failure_that_is_not_the_layers_own_is_not_swallowed() -> None:
    class Exploding:
        def read_text_as_stored(self, path: str | PurePath) -> str:
            raise RuntimeError("the store itself broke")

    with pytest.raises(RuntimeError):
        read_hot(Exploding(), "topic")  # type: ignore[arg-type]
