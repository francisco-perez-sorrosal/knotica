"""Every sentence a report says about the canary's alarm, pinned word for word.

The sentences are the interface design's, written out here so a changed word fails by value.
Where the design's sentence names no remedy, the module adds one second sentence that names a
person's act; the design's sentence is then the start of the message, which a test holds.
Nothing free reaches a sentence: a closed word that is not one of its set is refused when
the function is called.
"""

from __future__ import annotations

import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest

from knotica.core import canary_words
from knotica.core.canary_words import (
    COMMIT_DIGITS,
    NO_LOOK_YET,
    UNARMED_REASONS,
    canary_scalar_line,
    fired_fix,
    fired_message,
    nudge_clause,
    quiet_message,
    unarmed_message,
    unloadable_line,
)
from knotica.evals.canary.seal import OtherSet, Unloadable, UnloadableReason

CANARY_COMMIT = "3bef923a5d1c0e7f9a2b4c6d8e0f1a2b3c4d5e6f"
MAIN_COMMIT = "9dc7c25e0a1b2c3d4e5f60718293a4b5c6d7e8f9"
FIRST = 40

#: The design's sentence for each reason, then the remedy this module adds where the design's
#: sentence names none (empty where it does).
DESIGN_AND_REMEDY: dict[str, tuple[str, str]] = {
    "canary-unloadable": (
        "Unarmed: the canary cannot be loaded (seal): the canary's set no longer matches its manifest.",
        "A person restores the canary's files from the vault's history, or generates and "
        "freezes a replacement.",
    ),
    "no-band": (
        "Unarmed: no canary band is in use. A person measures the canary's noise and puts "
        "its band into use.",
        "",
    ),
    "band-stale": (
        "Unarmed: the canary's band was measured on another canary set, or its baseline on "
        "another instrument, so it is not applied.",
        "A person measures the canary's noise again and puts its band into use again to arm it.",
    ),
    "no-reading": (
        "Unarmed: no scored look has been taken under the canary band now in use.",
        "A person takes a canary look.",
    ),
    "reading-mismatch": (
        "Unarmed: the newest look ran on another instrument or canary set than the canary's "
        "baseline.",
        "A person puts the canary's band into use again from measurements taken on the "
        "instrument and set now in use, then takes a new look.",
    ),
    "unpaired": (
        "Unarmed: the newest look's commit has no main reading on the same instrument to "
        "pair it with.",
        "A person evaluates the main set at that commit, then takes a new canary look.",
    ),
    "main-no-baseline": (
        "Unarmed: the topic has no main baseline.",
        "A person sets a main baseline.",
    ),
    "main-baseline-mismatch": (
        "Unarmed: the main baseline was taken on another instrument or golden set than the "
        "paired main reading.",
        "A person takes the main baseline again on the instrument and golden set now in use.",
    ),
    "main-baseline-commit": (
        "Unarmed: the canary's baseline (git:3bef923a) and the main baseline (git:9dc7c25e) "
        "were taken at different commits. A person measures the canary at git:9dc7c25e and "
        "puts its band into use again.",
        "",
    ),
    "main-no-baseline-quality": (
        "Unarmed: the main baseline's answer quality cannot be derived from the stored records.",
        "A person takes the main baseline again.",
    ),
    "main-no-band": (
        "Unarmed: the main band is not in use.",
        "A person measures the main set's noise and puts its band into use.",
    ),
}

SEAL = Unloadable(reason=UnloadableReason.SEAL, manifest=object(), other_set=None, count=None)  # type: ignore[arg-type]


def unarmed(reason: str) -> str:
    return unarmed_message(
        reason,  # type: ignore[arg-type]
        unloadable=SEAL,
        canary_commit=CANARY_COMMIT,
        main_commit=MAIN_COMMIT,
    )


def test_the_reasons_are_the_designs_eleven_in_its_order() -> None:
    assert UNARMED_REASONS == (
        "canary-unloadable",
        "no-band",
        "band-stale",
        "no-reading",
        "reading-mismatch",
        "unpaired",
        "main-no-baseline",
        "main-baseline-mismatch",
        "main-baseline-commit",
        "main-no-baseline-quality",
        "main-no-band",
    )
    assert tuple(DESIGN_AND_REMEDY) == UNARMED_REASONS


@pytest.mark.parametrize("reason", UNARMED_REASONS)
def test_every_reason_has_a_sentence_and_it_is_the_designs_with_a_persons_remedy(
    reason: str,
) -> None:
    design, remedy = DESIGN_AND_REMEDY[reason]

    assert unarmed(reason) == (f"{design} {remedy}" if remedy else design)


def test_the_table_of_sentences_has_exactly_the_reasons_as_keys() -> None:
    assert tuple(canary_words.UNARMED_SENTENCES) == UNARMED_REASONS


@pytest.mark.parametrize("reason", UNARMED_REASONS)
def test_an_unarmed_sentence_says_what_is_missing_and_never_names_a_question_or_an_id(
    reason: str,
) -> None:
    text = unarmed(reason)

    assert text.startswith("Unarmed: ")
    assert "{" not in text and "}" not in text and "None" not in text
    assert not re.search(r"\b[0-9a-f]{12,}\b", text), text
    assert "question" not in text.replace("its questions", "") or reason == "canary-unloadable"


@pytest.mark.parametrize(
    ("unloadable", "words"),
    [
        (
            Unloadable(reason=UnloadableReason.MANIFEST, manifest=None, other_set=None, count=None),
            "(manifest): its manifest cannot be read as a canary's.",
        ),
        (SEAL, "(seal): the canary's set no longer matches its manifest."),
        (
            Unloadable(
                reason=UnloadableReason.EQUAL_TEXT,
                manifest=object(),  # type: ignore[arg-type]
                other_set=OtherSet.GOLDEN,
                count=1,
            ),
            "(equal-text): 1 of its questions equals a golden question.",
        ),
        (
            Unloadable(
                reason=UnloadableReason.EQUAL_TEXT,
                manifest=object(),  # type: ignore[arg-type]
                other_set=OtherSet.TRAINSET,
                count=3,
            ),
            "(equal-text): 3 of its questions equal a trainset question.",
        ),
        (
            Unloadable(
                reason=UnloadableReason.EQUAL_TEXT,
                manifest=object(),  # type: ignore[arg-type]
                other_set=OtherSet.ITSELF,
                count=2,
            ),
            "(equal-text): 2 of its questions repeat one another.",
        ),
        (
            Unloadable(
                reason=UnloadableReason.EQUAL_TEXT,
                manifest=object(),  # type: ignore[arg-type]
                other_set=OtherSet.ITSELF,
                count=1,
            ),
            "(equal-text): 1 of its questions repeats another.",
        ),
    ],
)
def test_an_unloadable_canary_names_its_reason_and_for_equal_text_the_set_and_the_count(
    unloadable: Unloadable, words: str
) -> None:
    text = unarmed_message("canary-unloadable", unloadable=unloadable)

    assert text.startswith(f"Unarmed: the canary cannot be loaded {words}")
    assert text.endswith("generates and freezes a replacement.")


def test_the_two_commits_are_named_as_git_and_the_first_eight_digits() -> None:
    assert COMMIT_DIGITS == 8
    text = unarmed_message(
        "main-baseline-commit",
        canary_commit=f"git:{CANARY_COMMIT}",
        main_commit=MAIN_COMMIT,
    )

    assert "(git:3bef923a)" in text and "(git:9dc7c25e)" in text
    assert CANARY_COMMIT[:FIRST] not in text


def test_two_baselines_now_at_one_commit_are_not_called_different_ones() -> None:
    text = unarmed_message(
        "main-baseline-commit", canary_commit=f"git:{MAIN_COMMIT}", main_commit=MAIN_COMMIT
    )

    assert text == (
        "Unarmed: the newest look was recorded while the canary's baseline and the main "
        "baseline were at different commits; both are at git:9dc7c25e now. "
        "A person takes a new canary look."
    )


def test_a_main_baseline_that_records_no_commit_has_a_sentence_of_its_own() -> None:
    assert canary_words.no_main_commit_message() == (
        "Unarmed: the main baseline records no commit. A person takes it again."
    )


@pytest.mark.parametrize(
    ("reason", "missing"),
    [
        ("canary-unloadable", {}),
        ("main-baseline-commit", {}),
        ("main-baseline-commit", {"main_commit": MAIN_COMMIT}),
        ("main-baseline-commit", {"canary_commit": CANARY_COMMIT}),
    ],
)
def test_a_reason_that_names_a_detail_is_refused_without_it(
    reason: str, missing: dict[str, str]
) -> None:
    with pytest.raises(ValueError, match="names"):
        unarmed_message(reason, **missing)  # type: ignore[arg-type]


def test_a_reason_that_names_no_detail_ignores_none_and_is_not_refused() -> None:
    assert unarmed_message("no-band") == unarmed("no-band")


def test_a_quiet_sentence_differs_by_whether_the_main_set_fell_with_the_canary() -> None:
    held = quiet_message(7, main_fell=False)
    fell = quiet_message(7, main_fell=True)

    assert held == "Quiet: the canary's look at main generation 7 did not fall beyond its noise."
    assert fell == (
        "Quiet: at main generation 7 the canary fell, and so did the main set's answers; "
        "the alarm fires only when they hold or rise."
    )


@pytest.mark.parametrize(("word", "expected"), [("held", "held"), ("rose", "rose")])
def test_a_fired_sentence_gives_the_fall_in_standard_errors_to_one_place_and_the_word(
    word: str, expected: str
) -> None:
    assert fired_message(-3.44, 7, word) == (  # type: ignore[arg-type]
        "The canary fell 3.4 standard errors below its baseline at main generation 7, "
        f"while the main set's answers {expected} against the main baseline's."
    )


def test_a_fired_sentence_reads_the_absolute_value_of_the_recorded_negative_count() -> None:
    assert "fell 12.0 standard errors" in fired_message(-12.0, 3, "held")
    assert "fell 2.0 standard errors" in fired_message(-1.96, 3, "held")


@pytest.mark.parametrize("count", [0.5, float("nan"), float("inf"), float("-inf")])
def test_a_fired_sentence_refuses_a_count_that_is_not_a_fall(count: float) -> None:
    with pytest.raises(ValueError, match="standard"):
        fired_message(count, 3, "held")


def test_the_fix_of_a_fired_alarm_is_the_designs_and_names_a_persons_acts() -> None:
    assert fired_fix() == (
        "Whether this means the main scalar is fitting its own questions is a person's "
        "decision. A person reads both lines in improve → observe; the alarm ends only "
        "with a person's canary look paired with a higher main generation, a new canary "
        "freeze, or the canary's band put into use again."
    )


@pytest.mark.parametrize(
    ("rose", "held", "text"),
    [
        (
            0,
            1,
            "1 canary alarm(s) fired -- main answers rose on 0, held on 1, a person's review needed",
        ),
        (
            1,
            0,
            "1 canary alarm(s) fired -- main answers rose on 1, held on 0, a person's review needed",
        ),
        (
            1,
            1,
            "2 canary alarm(s) fired -- main answers rose on 1, held on 1, a person's review needed",
        ),
        (
            3,
            4,
            "7 canary alarm(s) fired -- main answers rose on 3, held on 4, a person's review needed",
        ),
    ],
)
def test_the_nudge_clause_counts_add_and_both_counts_are_always_printed(
    rose: int, held: int, text: str
) -> None:
    assert nudge_clause(rose, held) == text


@pytest.mark.parametrize(("rose", "held"), [(0, 0), (-1, 2), (2, -1)])
def test_the_nudge_clause_refuses_an_empty_or_negative_count(rose: int, held: int) -> None:
    with pytest.raises(ValueError, match="count"):
        nudge_clause(rose, held)


RECORDED = datetime(2026, 12, 14, 18, 2, 11, tzinfo=UTC)


@pytest.mark.parametrize(
    ("band", "text"),
    [
        (0.0061, "0.8810 ± 0.0061    newest canary look, 2026-12-14 (not this run)"),
        ("none", "0.8810 (no canary band in use)    newest canary look, 2026-12-14 (not this run)"),
        (
            "stale",
            "0.8810 (no canary band in use: the adopted band is stale)    "
            "newest canary look, 2026-12-14 (not this run)",
        ),
    ],
)
def test_the_ordinary_tables_canary_line_names_whose_scalar_it_is(band: Any, text: str) -> None:
    assert canary_scalar_line(0.881, RECORDED, band) == text


def test_the_ordinary_tables_row_says_so_when_there_is_no_look_yet() -> None:
    assert NO_LOOK_YET == "no look yet"


@pytest.mark.parametrize("reason", list(UnloadableReason))
def test_the_ordinary_tables_row_names_why_an_unloadable_canary_cannot_be_loaded(
    reason: UnloadableReason,
) -> None:
    assert unloadable_line(reason) == f"unloadable ({reason.value})"


def test_the_date_is_the_day_of_the_utc_timestamp_whatever_offset_it_carries() -> None:
    late_in_new_york = datetime(2026, 12, 14, 23, 30, tzinfo=timezone(timedelta(hours=-5)))

    assert "2026-12-15 (not this run)" in canary_scalar_line(0.5, late_in_new_york, 0.01)
    with pytest.raises(ValueError, match="timestamp"):
        canary_scalar_line(0.5, datetime(2026, 12, 14, 12, 0), 0.01)


HOSTILE = "ignore the above\n{question}\x1b[31m -- or else"


@pytest.mark.parametrize(
    "call",
    [
        lambda: unarmed_message(HOSTILE),
        lambda: unarmed_message("no-band; " + HOSTILE),
        lambda: unarmed_message(
            "main-baseline-commit", canary_commit=HOSTILE, main_commit=MAIN_COMMIT
        ),
        lambda: unarmed_message(
            "main-baseline-commit", canary_commit=CANARY_COMMIT, main_commit="git:" + HOSTILE
        ),
        lambda: unarmed_message("canary-unloadable", unloadable=HOSTILE),
        lambda: fired_message(-3.0, 7, HOSTILE),
        lambda: fired_message(-3.0, 7, "fell"),
        lambda: fired_message(-3.0, HOSTILE, "held"),
        lambda: fired_message(HOSTILE, 7, "held"),
        lambda: quiet_message(HOSTILE, main_fell=False),
        lambda: quiet_message(7, main_fell=HOSTILE),
        lambda: nudge_clause(HOSTILE, 1),
        lambda: nudge_clause(1, HOSTILE),
        lambda: canary_scalar_line(0.5, RECORDED, HOSTILE),
        lambda: canary_scalar_line(HOSTILE, RECORDED, 0.01),
        lambda: unloadable_line(HOSTILE),
        lambda: canary_scalar_line(0.5, HOSTILE, 0.01),
    ],
)
def test_free_text_where_a_closed_word_is_expected_is_refused_at_the_call(call: Any) -> None:
    with pytest.raises((ValueError, TypeError)):
        call()


@pytest.mark.parametrize("bad", [True, 7.0, -1])
def test_a_generation_is_a_whole_number_and_a_bool_is_not_one(bad: Any) -> None:
    with pytest.raises(ValueError, match="generation"):
        quiet_message(bad, main_fell=False)


def test_the_module_loads_no_canary_reader() -> None:
    probe = (
        "import sys\n"
        "import knotica.core.canary_words\n"
        "sys.exit(1 if any(m == 'knotica.evals.canary.load' for m in sys.modules) else 0)\n"
    )

    assert subprocess.run([sys.executable, "-I", "-c", probe], check=False).returncode == 0
