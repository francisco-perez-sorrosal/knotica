"""The seeded draw of a replay's verdicts for a person to read: the same list every time.

The order is pinned here as a literal, so a change of what is hashed, the separator included,
is seen: a seed written into a record must draw the same verdicts on every machine.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from knotica.core.floors.audit import AuditList, draw
from knotica.core.floors.verdict import Finding, FloorResult, Outcome, Sizes, Verdict

TOPIC = "memory-core"
_NO_SIZES = Sizes(pages=(), before=None, after=None)


def a_verdict(number: int, outcome: Outcome) -> Verdict:
    """The verdict of commit ``number``, which comes to ``outcome``."""
    examined = 0 if outcome is Outcome.NOT_APPLICABLE else 1
    findings = ()
    if outcome in (Outcome.FAILED, Outcome.DOUBTFUL):
        findings = (Finding(outcome, None, "a claim", "It is at fault."),)
    nothing = FloorResult(examined=0)
    return Verdict(
        topic=TOPIC,
        commit=f"{number:012x}" + "0" * 28,
        base="b" * 40,
        traceability=FloorResult(examined=examined, findings=findings),
        quotations=nothing,
        structure=nothing,
        source_preservation=nothing,
        sizes=_NO_SIZES,
    )


def verdicts(outcome: Outcome, numbers: Sequence[int]) -> list[Verdict]:
    return [a_verdict(number, outcome) for number in numbers]


def drawn_from(judged: Iterable[Verdict], seed: str) -> AuditList:
    return draw(((verdict.id, verdict.outcome) for verdict in judged), seed)


def ids(*numbers: int) -> tuple[str, ...]:
    return tuple(f"{TOPIC}.{number:012x}" for number in numbers)


def test_the_ids_are_ordered_by_the_hash_of_the_seed_a_separator_and_the_id() -> None:
    failing = verdicts(Outcome.FAILED, range(1, 7))

    assert drawn_from(failing, "7") == AuditList("7", failed=ids(1, 4, 6, 2, 3, 5), passed=())
    assert drawn_from(failing, "8").failed == ids(2, 3, 6, 4, 5, 1)


def test_the_order_the_verdicts_come_in_changes_nothing() -> None:
    mixed = [*verdicts(Outcome.FAILED, range(1, 7)), *verdicts(Outcome.PASSED, range(7, 13))]

    assert drawn_from(reversed(mixed), "7") == drawn_from(mixed, "7")


def test_thirty_failed_and_ten_passed_are_drawn_from_more() -> None:
    history = [*verdicts(Outcome.FAILED, range(40)), *verdicts(Outcome.PASSED, range(40, 60))]

    drawn = drawn_from(history, "7")

    assert (len(drawn.failed), len(set(drawn.failed))) == (30, 30)
    assert (len(drawn.passed), len(set(drawn.passed))) == (10, 10)
    assert set(drawn.failed) <= {v.id for v in history[:40]}
    assert set(drawn.passed) <= {v.id for v in history[40:]}


def test_all_are_drawn_when_there_are_no_more_than_the_most() -> None:
    history = [*verdicts(Outcome.FAILED, range(12)), *verdicts(Outcome.PASSED, [20])]

    drawn = drawn_from(history, "7")

    assert sorted(drawn.failed) == sorted(ids(*range(12)))
    assert drawn.passed == ids(20)


def test_a_verdict_that_neither_failed_nor_passed_is_never_drawn() -> None:
    history = [*verdicts(Outcome.DOUBTFUL, [1, 2]), *verdicts(Outcome.NOT_APPLICABLE, [3])]

    assert drawn_from(history, "7") == AuditList("7", failed=(), passed=())


def test_a_seed_the_command_line_could_not_decode_still_draws() -> None:
    as_the_command_line_gives_it = b"\xff".decode("utf-8", errors="surrogateescape")

    assert drawn_from(verdicts(Outcome.FAILED, [1]), as_the_command_line_gives_it).failed == ids(1)
