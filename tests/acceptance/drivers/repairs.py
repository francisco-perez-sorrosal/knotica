"""Ask for a repair of a fallen topic and read how it ended; unbound until it is designed.

A scenario speaks the specification's words. A repair is asked for in this process, over two
model clients: one answers and grades its readings, the other writes its new prompts. What it
returns is ``Repair``, plain values alone. ``repair``, ``spell`` and ``clears_the_bar`` are the
one place that turns the designed interface into these words, and each raises until then.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from drivers import UnboundDriverError
from drivers.repair_models import Meter, Readers, Reading, Writer, Wrote
from drivers.repair_world import World

# How a repair ends, before anybody is asked to let its winner through.
WON = "won"
FALSE_ALARM = "false alarm"
NOT_THE_PROMPTS = "not the prompt's"
NO_CURE_FOUND = "no cure found"
NOT_CONFIRMED = "not confirmed"
OUT_OF_MONEY = "out of money"

EDIT, REWRITE = "edit", "rewrite"

# The checks in code, as the record names them.
LOST_NAME = "lost name"
COPIED_WORDS = "copied words"
LENGTH = "length"
WEB_ADDRESS_ADDED = "web address"
INVISIBLE_CHARACTER = "invisible character"
EMPTY = "empty"


@dataclass(frozen=True)
class Attempt:
    """One new prompt the writer was asked for."""

    kind: str  # EDIT or REWRITE
    prompt: str | None  # None when its reply could not be used
    failed_check: str | None  # the check in code that stopped it, or None
    score: float | None  # None when it was never scored
    account: str | None  # what the writer said of it


@dataclass(frozen=True)
class Repair:
    """How one repair ended."""

    outcome: str
    winner: str | None  # the whole text of the prompt that won
    attempts: tuple[Attempt, ...]
    worse_questions: tuple[str, ...]
    best_score: float | None
    spent_usd: float
    commit: str  # the wiki's commit that every reading read
    fingerprint: str  # of the instrument that every reading used


def repair(
    world: World, readers: Readers, writer: Writer, *, cap_usd: float | None = None
) -> Repair:
    """Repair the topic as it stands, spending at most ``cap_usd`` (``None``: as shipped)."""
    raise UnboundDriverError(
        "a repair of one topic that runs in this process over the two model clients it is "
        "given, stops at a cap, and returns its outcome, its attempts and what it spent"
    )


def spell(reply: Wrote) -> str:
    """The text of a well-formed reply of the writer, as the interface asks for it."""
    raise UnboundDriverError(
        "the shape of a writer's reply that holds a whole new prompt and what was changed and why"
    )


def clears_the_bar(
    score: float, *, confirming: float, baseline: float, baseline_runs: int, spread: float
) -> bool:
    """Whether a prompt that reads ``score`` once is back at the baseline and above the confirming
    reading, both judged beyond noise."""
    raise UnboundDriverError(
        "the bar of a repair, decided from a score, the confirming reading, the baseline with "
        "its number of runs, and the band's spread"
    )


# ---------------------------------------------------------------------------
# A repair, staged
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Staged:
    """A repair that ended, and everything its models were asked."""

    repair: Repair
    meter: Meter


def staged(
    world: World,
    readings: Mapping[str, Sequence[Reading]],
    replies: Sequence[Wrote | str] = (),
    *,
    cap_usd: float | None = None,
    meter: Meter | None = None,
) -> Staged:
    """Run one repair: each prompt reads as ``readings`` says, by its mark, and the writer gives
    ``replies`` in order."""
    meter = meter or Meter()
    readers = Readers(world.questions, readings, meter)
    return Staged(repair(world, readers, Writer(replies, meter, spell), cap_usd=cap_usd), meter)
