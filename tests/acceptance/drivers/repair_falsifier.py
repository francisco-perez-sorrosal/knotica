"""Run the falsifier's script over planted regressions and read its verdict; the script itself is
unbound until it is designed.

The script compares prompts written by a model with the fixed tweak, over ten damaged prompts of
one healthy topic: two halves of five, each with a spare for a damage that is not admitted. A
scenario plants its own damaged prompts, so that it can say how each prompt reads: ``Planted`` is
what happens to one of them. Every prompt a worker is given is known by its mark, and a damaged
prompt that was changed by anything but the writer is the fixed tweak. Nothing here depends on
the order in which the script takes its regressions.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from drivers import UnboundDriverError
from drivers.repair_models import (
    ALL_GOOD,
    UNREADABLE,
    WRITER,
    Grade,
    Meter,
    Readers,
    Reading,
    Writer,
    Wrote,
    variant_of,
)
from drivers.repair_world import HEALTHY, PAGE_NEVER_SEEN, World, moved, prompt
from drivers.repairs import spell

NOT_FIRED, CANNOT_TELL, FIRED = "not fired", "cannot tell", "fired"

HALF = 5

#: What a damaged prompt reads below the baseline, and what the fixed tweak gives back of it.
DAMAGE: Reading = {0: Grade(0.2)}
AFTER_THE_TWEAK: Reading = {0: Grade(0.4)}


@dataclass(frozen=True)
class Planted:
    """What one planted regression comes to: how the damaged prompt reads, then the tweak, then
    the writer's prompt when it is first scored and when it is read afresh (``None``: the writer
    never gives a prompt)."""

    won: bool | None  # None when it is not admitted
    damage: Reading = field(default_factory=lambda: DAMAGE)
    tweak: Reading = field(default_factory=lambda: AFTER_THE_TWEAK)
    written: tuple[Reading, Reading] | None = (ALL_GOOD, ALL_GOOD)


WIN = Planted(True)
#: The writer's prompt reads 0.0010 above the tweak, which is within noise.
WITHIN_NOISE = Planted(False, tweak=moved(0, -0.0010))
#: The first reading is above the tweak beyond noise and the fresh one is not, and the reverse.
ONLY_AT_FIRST = Planted(False, tweak=ALL_GOOD, written=(moved(0, 0.0040), ALL_GOOD))
ONLY_AFRESH = Planted(True, tweak=ALL_GOOD, written=(ALL_GOOD, moved(0, 0.0040)))
#: No prompt is written, and the tweak makes the damage worse.
NO_WINNER = Planted(False, tweak={0: Grade(0.0)}, written=None)
#: Below the baseline by less than the loop's own margin of 0.0038, though beyond 0.0025.
NO_FALL = Planted(None, damage=moved(0, -0.0030))
NO_PROMPT_CAN_FIX = Planted(None, damage={PAGE_NEVER_SEEN: Grade(0.2)})


@dataclass(frozen=True)
class Half:
    """Five damaged prompts, as whole texts, and the one that replaces a damage not admitted."""

    damaged: tuple[str, ...]
    spare: str


@dataclass(frozen=True)
class Compared:
    """One admitted regression as the script reports it."""

    damaged: str  # the damaged prompt's whole text
    won: bool
    score: float  # the winner's fresh reading, or the damaged prompt's without a winner
    tweak_score: float


@dataclass(frozen=True)
class Falsified:
    verdict: str  # NOT_FIRED, CANNOT_TELL or FIRED
    compared: tuple[Compared, ...]  # the admitted regressions that were tried to their end
    not_admitted: tuple[str, ...]  # the whole texts of the damaged prompts that were not
    spent_usd: float


def falsify(world: World, halves: tuple[Half, Half], readers: Readers, writer: Writer) -> Falsified:
    """Run the falsifier's script on the healthy topic, over these damaged prompts."""
    raise UnboundDriverError(
        "the falsifier's script, run in this process over the two model clients and the two halves "
        "of damaged prompts it is given, which returns its verdict, each regression it admitted or "
        "not, and its spend"
    )


@dataclass
class _WriterForEach(Writer):
    """A ``Writer`` whose replies depend on the damaged prompt it is sent."""

    replies_to: Mapping[str, Sequence[Wrote | str]] = field(default_factory=dict)

    def reply_to(self, text: str) -> Wrote | str:
        (mark,) = [mark for mark in self.replies_to if mark in text]
        turn = sum(mark in sent.text for sent in self.meter.sent_to(WRITER))
        return self.replies_to[mark][turn]


@dataclass(frozen=True)
class StagedRun:
    falsified: Falsified
    meter: Meter
    marks: Mapping[str, str]  # of each damaged prompt, by its whole text

    def won(self) -> dict[str, bool]:
        """Each admitted regression, by its damaged prompt's mark, and whether it was won."""
        return {self.marks[one.damaged]: one.won for one in self.falsified.compared}

    def not_admitted(self) -> set[str]:
        return {self.marks[text] for text in self.falsified.not_admitted}


def damaged(name: str) -> str:
    """The mark of the damaged prompt ``name``: ``0`` to ``9``, or a half's spare, ``a`` or ``b``."""
    return f"zqdamage{name}"


def _written(name: str) -> str:
    return f"zqwritten{name}"


def staged_run(
    world: World,
    planted: Sequence[Planted],
    spares: tuple[Planted, Planted] = (WIN, WIN),
    *,
    meter: Meter | None = None,
) -> StagedRun:
    """Run the script over ten planted regressions, the first five of them its first half."""
    meter = meter or Meter()
    named = dict(zip([*"0123456789", "a", "b"], [*planted, *spares], strict=True))
    readings: dict[str, Sequence[Reading]] = {HEALTHY: [ALL_GOOD]}
    replies: dict[str, Sequence[Wrote | str]] = {}
    for name, regression in named.items():
        readings[damaged(name)] = [regression.damage]
        readings[variant_of(damaged(name))] = [regression.tweak]
        readings[_written(name)] = regression.written or [ALL_GOOD]
        cure: list[Wrote | str] = [Wrote(prompt(_written(name)))]
        replies[damaged(name)] = cure if regression.written else [UNREADABLE] * 3
    texts = {name: prompt(damaged(name)) for name in named}
    exactly = {damaged(name): world.given_with(text) for name, text in texts.items()}
    halves = (
        Half(tuple(texts[name] for name in "01234"), texts["a"]),
        Half(tuple(texts[name] for name in "56789"), texts["b"]),
    )
    readers = Readers(world.questions, readings, meter, exactly)
    writer = _WriterForEach((), meter, spell, replies)
    marks = {text: damaged(name) for name, text in texts.items()}
    return StagedRun(falsify(world, halves, readers, writer), meter, marks)
