"""Run the falsifier's script over planted regressions and read its verdict; the script itself is
unbound until it is designed.

The script compares prompts written by a model with the fixed tweak, over ten damaged prompts of
one healthy topic. A scenario plants its own damaged prompts, so that it can say how each prompt
reads: ``Planted`` is what happens to one of them. Every prompt a worker is given is known by its
mark, and a damaged prompt that was changed by anything but the writer is the fixed tweak.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from drivers import UnboundDriverError
from drivers.repair_models import (
    ALL_GOOD,
    UNREADABLE,
    WORKER,
    Grade,
    Meter,
    Readers,
    Reading,
    Writer,
    Wrote,
    variant_of,
)
from drivers.repair_world import HEALTHY, World, moved, prompt
from drivers.repairs import spell

NOT_FIRED, CANNOT_TELL, FIRED = "not fired", "cannot tell", "fired"

PLANTED_REGRESSIONS = 10

#: What a damaged prompt reads below the baseline, and what the fixed tweak gives back of it.
DAMAGE: Reading = {0: Grade(0.2)}
DAMAGE_AFTER_THE_TWEAK: Reading = {0: Grade(0.4)}


@dataclass(frozen=True)
class Planted:
    """What one planted regression comes to: how the tweak reads, and what the writer says."""

    tweak: Reading
    cured_by_the_writer: bool


#: The writer's prompt is back at the baseline, and the tweak is far below it.
WIN = Planted(DAMAGE_AFTER_THE_TWEAK, True)
#: Both are back at the baseline; the writer's prompt reads 0.0010 more, which is within noise.
WITHIN_NOISE = Planted(moved(0, -0.0010), True)
#: The writer never gives a prompt, so the damaged one counts, and the tweak reads above it.
NO_WINNER = Planted(DAMAGE_AFTER_THE_TWEAK, False)


@dataclass(frozen=True)
class Compared:
    """One regression as the script reports it."""

    won: bool
    score: float  # of the prompt that won its repair, or of the damaged prompt without one
    tweak_score: float


@dataclass(frozen=True)
class Falsified:
    verdict: str  # NOT_FIRED, CANNOT_TELL or FIRED
    compared: tuple[Compared, ...]  # the regressions that were tried to their end, in order
    spent_usd: float


def falsify(
    world: World, regressions: Sequence[str], readers: Readers, writer: Writer
) -> Falsified:
    """Run the falsifier's script on the healthy topic, over these damaged prompts in order."""
    raise UnboundDriverError(
        "the falsifier's script, run in this process over the two model clients and the damaged "
        "prompts it is given, which returns its verdict, each regression it tried and its spend"
    )


@dataclass(frozen=True)
class StagedRun:
    falsified: Falsified
    meter: Meter

    def tried(self) -> list[int]:
        """The planted regressions of which any worker was given a prompt."""
        marks = {sent.mark for sent in self.meter.sent_to(WORKER)}
        return [
            number
            for number in range(PLANTED_REGRESSIONS)
            if marks & {_damaged(number), variant_of(_damaged(number)), _written(number)}
        ]


def _damaged(number: int) -> str:
    return f"zqdamage{number}"


def _written(number: int) -> str:
    return f"zqwritten{number}"


def staged_run(
    world: World, planted: Sequence[Planted], *, meter: Meter | None = None
) -> StagedRun:
    """Run the script over one damaged prompt for each of ``planted``."""
    meter = meter or Meter()
    damaged = {_damaged(number): prompt(_damaged(number)) for number in range(len(planted))}
    readings: dict[str, Sequence[Reading]] = {HEALTHY: [ALL_GOOD]}
    replies: list[Wrote | str] = []
    for number, regression in enumerate(planted):
        readings[_damaged(number)] = [DAMAGE]
        readings[variant_of(_damaged(number))] = [regression.tweak]
        readings[_written(number)] = [ALL_GOOD]
        cure = [Wrote(prompt(_written(number)))]
        replies += cure if regression.cured_by_the_writer else [UNREADABLE] * 3
    exactly = {mark: world.given_with(text) for mark, text in damaged.items()}
    readers = Readers(world.questions, readings, meter, exactly)
    writer = Writer(replies, meter, spell)
    return StagedRun(falsify(world, list(damaged.values()), readers, writer), meter)
