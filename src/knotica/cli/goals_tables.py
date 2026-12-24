"""The text of ``knotica improve goals`` and ``improve goals check``: what each prints, as strings.

Pure layout, called by :mod:`knotica.cli.goals` and nothing else: the pass rate and the table of a
topic's goals, the preview of a check, the line a landed check prints and the summary of a run.
Goals reach these functions as the ``goals.read`` answer shapes (plain dictionaries), so what is
said of a goal here is what every other surface says, in the same closed set of words: a goal is
``failing, never checked``, ``failing: last check <day> <reason words>``, ``passing, closed <day>``
or ``failing: reopened <day>, closed <day>``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from knotica.cli.common import truncate
from knotica.core.goals.check import CheckQuote
from knotica.evals.usd_text import money

__all__ = [
    "check_line",
    "goals_lines",
    "preview_lines",
    "run_summary",
    "stop_words",
    "summary_words",
]

_GAP = "  "
_HEADER = ("#", "id", "state", "question", "sources")
_RANK, _STATE, _QUESTION, _SOURCES = 0, 2, 3, 4
_LABEL_WIDTH = 13
_CHARTER_LABEL_WIDTH = 12
_STATE_MIN = len("state")
_SOURCES_MAX = 26
_QUESTION_MIN = 16
_PER_QUERY_DECIMALS = 4
_COMMIT_SHORT = 7
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

_STATE_WORDS = {
    "absent": "no goals",
    "none_approved": "no approved goals",
    "unreadable": "goals unreadable",
}
_REASON_WORDS = {
    "no_citations": "cited nothing",
    "unresolved_citation": "cited a source that is not stored",
}
_STOP_WORDS = {
    "amount_reached": "the amount left does not cover the next check",
    "request_failed": "a request failed",
    "not_recorded": "a verdict could not be recorded",
}


# --- the pass rate and the table -------------------------------------------------------------


def summary_words(goals: Mapping[str, Any]) -> str:
    """The pass rate in words; a state this build does not know is shown as itself, spaced."""
    state = goals["state"]
    if state == "counted":
        return f"{goals['passing']} of {goals['total']} passing"
    return _STATE_WORDS.get(state) or str(state).replace("_", " ")


def goals_lines(answer: Mapping[str, Any], width: int) -> list[str]:
    """What ``improve goals`` prints for a ``goals.read`` answer: the rate, the charter, the table."""
    lines = [f"{answer['topic']}: {summary_words(answer['goals'])}"]
    lines += _charter_lines(answer["charter"], width)
    if answer["items"]:
        lines += _table(answer["items"], width)
    return lines


def _charter_lines(charter: Mapping[str, Any], width: int) -> list[str]:
    if charter["state"] == "unreadable":
        return [f"Charter     unreadable ({str(charter['reason']).replace('_', ' ')})"]
    if charter["state"] != "set":
        return []
    rows = (
        ("Charter", charter["summary"]),
        ("Covers", "; ".join(charter["covers"])),
        ("Leaves out", "; ".join(charter["leaves_out"])),
    )
    return [truncate(f"{label:<{_CHARTER_LABEL_WIDTH}}{text}", width) for label, text in rows]


def _table(items: Sequence[Mapping[str, Any]], width: int) -> list[str]:
    """One row per goal, the question taking what the other columns leave; no line wraps."""
    rows = [_HEADER, *(_row(item) for item in items)]
    widths = [max(len(row[column]) for row in rows) for column in range(len(_HEADER))]
    widths[_SOURCES] = min(widths[_SOURCES], _SOURCES_MAX)
    beside = len(_GAP) * len(_HEADER) + sum(widths) - widths[_QUESTION]
    # The question gives way first, down to a floor; then the state words give way.
    shortfall = _QUESTION_MIN - (width - beside)
    if shortfall > 0:
        cut = min(shortfall, widths[_STATE] - _STATE_MIN)
        widths[_STATE] -= cut
        beside -= cut
    widths[_QUESTION] = max(_QUESTION_MIN, width - beside)
    return [_aligned(row, widths, width) for row in rows]


def _row(item: Mapping[str, Any]) -> tuple[str, ...]:
    return (
        str(item["rank"]),
        item["id"],
        state_words(item),
        item["question"],
        _sources(item["must_cite"]),
    )


def _aligned(row: Sequence[str], widths: Sequence[int], width: int) -> str:
    cells = [truncate(cell, room).ljust(room) for cell, room in zip(row, widths, strict=True)]
    cells[_RANK] = cells[_RANK].strip().rjust(widths[_RANK])
    return truncate(_GAP + _GAP.join(cells).rstrip(), width)


def _sources(must_cite: Sequence[str]) -> str:
    """The first source a goal must cite, and how many more would also do."""
    return must_cite[0] if len(must_cite) == 1 else f"{must_cite[0]}, +{len(must_cite) - 1}"


def state_words(item: Mapping[str, Any]) -> str:
    """A goal's standing in the closed set of words every surface uses."""
    last = item["last_check"]
    if item["passes"]:
        return f"passing, closed {_day(item['closed_at'])}"
    if last is None:
        return "failing, never checked"
    if item["closed_at"] is not None:
        return f"failing: reopened {_day(last['at'])}, closed {_day(item['closed_at'])}"
    reasons = "; ".join(reason_words(r, item["must_cite"]) for r in last["reasons"])
    return f"failing: last check {_day(last['at'])} {reasons}".rstrip()


def reason_words(reason: str, must_cite: Sequence[str]) -> str:
    if reason == "must_cite_not_cited":
        return f"did not cite any of {', '.join(must_cite)}"
    return _REASON_WORDS.get(reason) or reason.replace("_", " ")


def _day(stamp: object) -> str:
    """``17 Dec``: the UTC calendar day of a stored time; a time that does not parse is shown as it is."""
    try:
        moment = datetime.fromisoformat(str(stamp))
    except ValueError:
        return str(stamp)
    return f"{moment.day} {_MONTHS[moment.month - 1]}"


# --- the preview -----------------------------------------------------------------------------


def preview_lines(  # noqa: PLR0913 -- one preview's whole content, each a row of it
    *,
    vault: str,
    topic: str,
    quotes: Sequence[CheckQuote],
    estimate_usd: float,
    command: str,
) -> list[str]:
    """What a check without an amount prints: what it would ask, what it would cost, how to run it."""
    first = quotes[0]
    queries = sum(quote.queries for quote in quotes)
    per_query = money(round(estimate_usd / queries, _PER_QUERY_DECIMALS))
    ids = ", ".join(quote.goal_id for quote in quotes)
    rows = (
        ("Vault", vault),
        ("Topic", topic),
        ("Goals", f"{len(quotes)} to check: {ids} (priority order)"),
        ("Model", f"{first.model} ([models].query), {first.runner} program"),
        ("Queries", _queries_words(quotes, queries)),
        ("Estimate", f"${money(estimate_usd)} (about ${per_query} a query, price table)"),
        ("To run", command),
    )
    return [
        "Goal check preview: nothing was asked and nothing was written.",
        *(f"{label:<{_LABEL_WIDTH}}{value}" for label, value in rows),
    ]


def _queries_words(quotes: Sequence[CheckQuote], queries: int) -> str:
    siblings = queries - len(quotes)
    if not siblings:
        return f"{queries}: one per goal"
    return (
        f"{queries}: one per goal, plus one sibling for each of the {siblings} goals never closed"
    )


# --- a run -----------------------------------------------------------------------------------


def check_line(goal_id: str, verdict: str, detail: str, commit: str) -> str:
    """The line one landed check prints."""
    return f"{goal_id}  {verdict}  {detail}  recorded {commit[:_COMMIT_SHORT]}"


def run_summary(
    *, checked: int, wanted: int, spent_usd: float, confirm_usd: float, topic: str, rate: str
) -> str:
    return (
        f"Checked {checked} of {wanted}; spent ${money(spent_usd)} of ${money(confirm_usd)}; "
        f"{topic} now {rate}."
    )


def stop_words(stopped: str) -> str:
    return _STOP_WORDS[stopped]
