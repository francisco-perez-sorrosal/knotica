"""Acceptance: size is measured, a sharp shrinkage is marked, and nothing is refused for size.

Every verdict gives the bytes of each changed page before and after, and the topic's pages,
sources and their ratio before and after. A page that loses a fifth of its text or more, or is
removed, is marked, and the mark asks a person to look.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drivers.floors_answers import LOOK, PASSED
from drivers.floors_replay import verdict_of
from drivers.floors_world import (
    LIND,
    OKAFOR,
    PLAIN,
    PRUNING,
    RIVERA,
    SHARED,
    SLOW,
    Edit,
    adds_prose,
    body_bytes,
    body_of,
    deletes,
    page_path,
    page_text,
    plant,
    replaces,
    second_topic,
    sound_vault,
    source_path,
    together,
    writes,
)
from drivers.session_world import SECOND, TOPIC

A_FIFTH = 0.2
PAGES, SOURCES = (SLOW, SHARED, PRUNING, PLAIN), (RIVERA, OKAFOR, LIND)
MEASURED = "a-measured-page"


@pytest.fixture
def vault(vault_config: Path, template_vault: Path) -> Path:
    return sound_vault(template_vault)


def pages_bytes(vault: Path) -> int:
    return sum(body_bytes(vault, page_path(page)) for page in PAGES)


def sources_bytes(vault: Path) -> int:
    return sum(body_bytes(vault, source_path(key)) for key in SOURCES)


def test_a_verdict_gives_each_changed_pages_size_before_and_after(vault: Path) -> None:
    before = body_bytes(vault, page_path(SLOW))

    verdict = verdict_of(vault, adds_prose())

    size = verdict.page_sizes[page_path(SLOW)]
    assert set(verdict.page_sizes) == {page_path(SLOW)}
    assert (size.before, size.after) == (before, body_bytes(vault, page_path(SLOW)))


def test_a_verdict_gives_the_topics_pages_sources_and_their_ratio_before_and_after(
    vault: Path,
) -> None:
    pages_before, sources = pages_bytes(vault), sources_bytes(vault)

    verdict = verdict_of(vault, adds_prose())

    before, after, pages_after = verdict.topic_before, verdict.topic_after, pages_bytes(vault)
    assert (before.pages, before.sources) == (pages_before, sources)
    assert (after.pages, after.sources) == (pages_after, sources)
    assert (before.ratio, after.ratio) == (
        pytest.approx(pages_before / sources, abs=0.01),
        pytest.approx(pages_after / sources, abs=0.01),
    )


def test_a_topic_with_no_stored_source_states_that_there_is_no_ratio(vault: Path) -> None:
    second_topic(vault, sources=())

    verdict = verdict_of(vault, adds_prose("only-page", SECOND), topic=SECOND)

    assert (verdict.topic_before.sources, verdict.topic_after.sources) == (0, 0)
    assert (verdict.topic_before.ratio, verdict.topic_after.ratio) == (None, None)


def a_page_of(size: int) -> Edit:
    """The measured page, its text exactly ``size`` bytes of plain prose."""
    empty = page_text(MEASURED, sources=[], summary="", topic=TOPIC)
    filler = "word " * size
    text = page_text(MEASURED, sources=[], summary=filler[: size - len(body_of(empty))])
    assert len(body_of(text)) == size
    return writes(page_path(MEASURED), text)


@pytest.mark.parametrize(
    ("after", "marked", "outcome"),
    [
        pytest.param(800, {page_path(MEASURED)}, LOOK, id="a-fifth-lost"),
        pytest.param(801, set(), PASSED, id="one-byte-less-than-a-fifth-lost"),
        pytest.param(1400, set(), PASSED, id="only-grown"),
    ],
)
def test_a_page_is_marked_when_it_loses_a_fifth_of_its_text_or_more(
    vault: Path, after: int, marked: set[str], outcome: str
) -> None:
    plant(vault, a_page_of(1000))

    verdict = verdict_of(vault, a_page_of(after))

    assert (verdict.marked_pages, verdict.outcome) == (marked, outcome)


REMOVES_A_PAGE = together(
    deletes(page_path(PLAIN)),
    replaces(page_path(SLOW), f"[[{PRUNING}]] and [[{PLAIN}]].", f"[[{PRUNING}]]."),
    replaces("index.md", f"- [[{TOPIC}/{PLAIN}]]\n", ""),
)


def test_a_removed_page_is_marked_and_the_verdict_asks_for_a_look_without_failing(
    vault: Path,
) -> None:
    verdict = verdict_of(vault, REMOVES_A_PAGE)

    assert verdict.marked_pages == {page_path(PLAIN)}
    assert (verdict.outcome, verdict.failed_floors) == (LOOK, set())


def test_a_page_that_loses_nearly_all_its_text_never_makes_the_verdict_fail(vault: Path) -> None:
    plant(vault, a_page_of(5000))

    verdict = verdict_of(vault, a_page_of(100))

    assert (verdict.outcome, verdict.failed_floors) == (LOOK, set())


def test_a_verdict_states_the_threshold_it_used(vault: Path) -> None:
    assert verdict_of(vault, adds_prose()).threshold == pytest.approx(A_FIFTH)
