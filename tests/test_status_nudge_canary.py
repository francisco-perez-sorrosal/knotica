"""The session nudge's canary clause, and the nudge it leaves as it was.

An attention row's ``canary_alarm`` is null unless the topic's alarm is fired, and then it is
the fired object whose ``word`` says what the main answers did. A topic carrying a
``canary_alarm`` signal counts by that word -- never the message -- and the nudge adds one
clause among the ``Needs attention:`` items, after the blocked signals and before the pending
suggestions. A vault with no fired alarm prints the
nudge it always printed, byte for byte.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pytest

from knotica.cli.common import Console
from knotica.cli.status import render_nudge
from knotica.core.config import ResolvedVault
from test_status_nudge import _signals

VAULT = ResolvedVault(name="main", path=Path("/data/knotica"))


def _render(topics: list[dict[str, Any]]) -> str:
    out = io.StringIO()
    console = Console(quiet=False, verbose=False, use_color=False, out=out, err=io.StringIO())
    payload = {
        "topics": topics,
        "last_lint": {"date": "2026-08-20", "age_days": 0, "stale": False},
        "drift": {"default_collapsed": True, "count": None},
    }
    render_nudge(console, payload, VAULT)
    return out.getvalue()


def _row(name: str, **fields: Any) -> dict[str, Any]:
    return {"topic": name, "signals": []} | fields


def _fired(word: str, message: str = "a message that counts for nothing") -> dict[str, Any]:
    return {
        "state": "fired",
        "rests_on": ["r1"],
        "generation": 7,
        "word": word,
        "message": message,
        "fix": "a person's decision",
    }


def _alarmed(name: str, alarm: dict[str, Any]) -> dict[str, Any]:
    """A row the server raised the canary signal for, carrying the fired alarm's object."""
    return _row(name, canary_alarm=alarm, signals=_signals(canary_alarm=1))


def _attention_line(output: str) -> str:
    return next(line for line in output.splitlines() if line.startswith("Needs attention:"))


# --- What the nudge printed before the clause, held for rows that carry the key -----------


def _busy_rows(**extra: Any) -> list[dict[str, Any]]:
    return [
        _row(
            "alpha",
            signals=_signals(
                baseline_unreachable=1,
                refused_rework=1,
                arena_aborted=1,
                pending_suggestions=2,
                compile_ready=1,
                runner_active=1,
            ),
            **extra,
        ),
        _row("beta", **extra),
    ]


def test_a_row_whose_canary_alarm_is_null_prints_the_nudge_of_a_row_without_the_key() -> None:
    assert _render(_busy_rows(canary_alarm=None)) == _render(_busy_rows())


def test_the_nudge_with_every_other_signal_is_pinned_word_for_word() -> None:
    assert _attention_line(_render(_busy_rows(canary_alarm=None))) == (
        "Needs attention: 1 gate(s) blocked -- baseline unreachable, rebaseline needed, "
        "1 refused-awaiting-rework, 1 arena race(s) aborted, 2 pending suggestion(s), "
        "1 topic(s) compile-ready, 1 runner(s) running"
    )


def test_a_vault_with_nothing_to_say_prints_no_attention_line_when_the_alarm_is_null() -> None:
    assert "Needs attention" not in _render([_row("alpha", canary_alarm=None)])


# --- The clause ---------------------------------------------------------------------------


def test_a_fired_alarm_adds_one_clause_counting_its_word() -> None:
    line = _attention_line(_render([_alarmed("alpha", _fired("held"))]))

    assert line == (
        "Needs attention: 1 canary alarm(s) fired -- main answers rose on 0, held on 1, "
        "a person's review needed"
    )


def test_two_topics_one_that_rose_and_one_that_held_add_to_two() -> None:
    topics = [
        _alarmed("alpha", _fired("rose")),
        _alarmed("beta", _fired("held")),
        _row("gamma", canary_alarm=None),
    ]

    assert "2 canary alarm(s) fired -- main answers rose on 1, held on 1, a person's" in (
        _attention_line(_render(topics))
    )


def test_the_clause_comes_after_the_blocked_signals_and_before_the_pending_suggestions() -> None:
    topics = _busy_rows()
    topics[1] = _alarmed("beta", _fired("rose"))

    assert _attention_line(_render(topics)) == (
        "Needs attention: 1 gate(s) blocked -- baseline unreachable, rebaseline needed, "
        "1 refused-awaiting-rework, 1 arena race(s) aborted, "
        "1 canary alarm(s) fired -- main answers rose on 1, held on 0, a person's review needed, "
        "2 pending suggestion(s), 1 topic(s) compile-ready, 1 runner(s) running"
    )


def test_the_counts_come_from_the_word_and_never_from_the_message() -> None:
    topics = [_alarmed("alpha", _fired("rose", "answers held, held, held"))]

    assert "rose on 1, held on 0" in _attention_line(_render(topics))


@pytest.mark.parametrize("alarm", [None, "absent"])
def test_a_row_with_a_null_or_absent_alarm_adds_nothing(alarm: str | None) -> None:
    row = _row("alpha") if alarm == "absent" else _row("alpha", canary_alarm=alarm)

    assert "canary" not in _render([row])


def test_a_fired_alarm_object_without_its_signal_is_not_counted() -> None:
    topics = [_row("alpha", canary_alarm=_fired("held"))]

    assert "canary" not in _render(topics)


@pytest.mark.parametrize("word", ["fell", "", "ROSE", None, 3])
def test_a_word_outside_rose_and_held_is_counted_in_neither_and_never_raised(
    word: object,
) -> None:
    topics = [_alarmed("alpha", _fired("held") | {"word": word}), _row("beta")]

    assert "canary" not in _render(topics)


def test_a_skipped_word_leaves_the_counts_of_the_others_unchanged() -> None:
    topics = [
        _alarmed("alpha", _fired("fell")),
        _alarmed("beta", _fired("held")),
    ]

    assert "1 canary alarm(s) fired -- main answers rose on 0, held on 1," in (
        _attention_line(_render(topics))
    )
