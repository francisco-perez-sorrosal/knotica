"""Every sentence a report says about the canary's alarm.

One pure module: closed values in, text out, so no surface can word an alarm another would
not. A sentence is built from numbers, a commit, and members of a closed set (a reason, a
word, an unloadable canary); it never takes a question, an answer, an id of a question or any
free text, and a value outside its set is refused at the call rather than printed.

A person reads these sentences when the alarm is armed, quiet, fired or unarmed, and agents
read them too (through the session nudge and ``wiki_status``), so every remedy is named as a
person's act. Where a sentence of the unarmed table says only what is missing, it ends with
one more sentence saying what a person does about it.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Literal, get_args

from knotica.evals.canary.seal import OtherSet, Unloadable, UnloadableReason

__all__ = [
    "CANARY_SCALAR_LABEL",
    "COMMIT_DIGITS",
    "NO_LOOK_YET",
    "UNARMED_REASONS",
    "UNARMED_SENTENCES",
    "FiredWord",
    "UnarmedReason",
    "canary_scalar_line",
    "fired_fix",
    "fired_message",
    "fired_standing",
    "no_look_yet_line",
    "no_main_commit_message",
    "nudge_clause",
    "quiet_message",
    "unarmed_message",
    "unloadable_line",
]

# --- Closed sets, each declared once and read as data ------------------------------

#: Why the alarm is unarmed, in the order the design lists them: the topic's reasons on read
#: and the per-look reasons together.
UnarmedReason = Literal[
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
]
UNARMED_REASONS: tuple[UnarmedReason, ...] = get_args(UnarmedReason)

#: What the main set's answers did against the main baseline when the canary fell. A fall of
#: the main set's answers never fires the alarm, so it has no sentence here.
FiredWord = Literal["rose", "held"]
FIRED_WORDS: tuple[FiredWord, ...] = get_args(FiredWord)

#: A canary scalar's place in the ordinary table: the band's spread when in use, else why not.
BandNote = float | Literal["none", "stale"]
_NO_BAND_NOTES = ("none", "stale")

# --- Sentences ----------------------------------------------------------------------

#: Digits of a commit a sentence names, after ``git:``.
COMMIT_DIGITS = 8

CANARY_SCALAR_LABEL = "canary scalar"
NO_LOOK_YET = "no look yet"

#: A reading's id: the time it was taken (UTC) and eight hex digits.
_READING_ID = re.compile(r"\d{8}T\d{6}Z-[0-9a-f]{8}")
_COMMIT_REF = re.compile(r"(?:git:)?([0-9a-f]{8,40})")
_LOOK_NOTE_GAP = "    "
_FIX_AFTER_LOAD = (
    "A person restores the canary's files from the vault's history, or generates and "
    "freezes a replacement."
)

#: The unarmed sentence of each reason. The first sentence of each is the interface design's;
#: a second one, where there is one, is the remedy. ``{...}`` names the only values a
#: sentence takes: ``reason`` and ``words`` of an unloadable canary, the two commits.
UNARMED_SENTENCES: Mapping[UnarmedReason, str] = {
    "canary-unloadable": (
        "Unarmed: the canary cannot be loaded ({reason}): {words}. " + _FIX_AFTER_LOAD
    ),
    "no-band": (
        "Unarmed: no canary band is in use. A person measures the canary's noise and puts "
        "its band into use."
    ),
    "band-stale": (
        "Unarmed: the canary's band was measured on another canary set, or its baseline on "
        "another instrument, so it is not applied. A person measures the canary's noise "
        "again and puts its band into use again to arm it."
    ),
    "no-reading": (
        "Unarmed: no scored look has been taken under the canary band now in use. "
        "A person takes a canary look."
    ),
    "reading-mismatch": (
        "Unarmed: the newest look ran on another instrument or canary set than the canary's "
        "baseline. A person puts the canary's band into use again from measurements taken "
        "on the instrument and set now in use, then takes a new look."
    ),
    "unpaired": (
        "Unarmed: the newest look's commit has no main reading on the same instrument to "
        "pair it with. A person evaluates the main set at that commit, then takes a new "
        "canary look."
    ),
    "main-no-baseline": "Unarmed: the topic has no main baseline. A person sets a main baseline.",
    "main-baseline-mismatch": (
        "Unarmed: the main baseline was taken on another instrument or golden set than the "
        "paired main reading. A person takes the main baseline again on the instrument and "
        "golden set now in use."
    ),
    "main-baseline-commit": (
        "Unarmed: the canary's baseline ({canary}) and the main baseline ({main}) were "
        "taken at different commits. A person measures the canary at {main} and puts its "
        "band into use again."
    ),
    "main-no-baseline-quality": (
        "Unarmed: the main baseline's answer quality cannot be derived from the stored "
        "records. A person takes the main baseline again."
    ),
    "main-no-band": (
        "Unarmed: the main band is not in use. A person measures the main set's noise and "
        "puts its band into use."
    ),
}

#: ``main-baseline-commit`` read where the table's sentence would be false: a loop state from
#: before baselines recorded a commit, or a look recorded while the two baselines differed and
#: read after they were brought to one commit.
_NO_MAIN_COMMIT = "Unarmed: the main baseline records no commit. A person takes it again."
_COMMITS_NOW_AGREE = (
    "Unarmed: the newest look was recorded while the canary's baseline and the main "
    "baseline were at different commits; both are at {commit} now. "
    "A person takes a new canary look."
)

_UNLOADABLE_WORDS: Mapping[UnloadableReason, str] = {
    UnloadableReason.MANIFEST: "its manifest cannot be read as a canary's",
    UnloadableReason.SEAL: "the canary's set no longer matches its manifest",
}

_FIRED = (
    "The canary fell {z:.1f} standard errors below its baseline at main generation "
    "{generation}, while the main set's answers {word} against the main baseline's."
)
_FIRED_FIX = (
    "Whether this means the main scalar is fitting its own questions is a person's "
    "decision. A person reads both lines in improve → observe; the alarm ends only "
    "with a person's canary look paired with a higher main generation, a new canary "
    "freeze, or the canary's band put into use again."
)
_STANDS = "a look at the same or a lower generation does not clear it"
_QUIET_HELD = (
    "Quiet: the canary's look at main generation {generation} did not fall beyond its noise."
)
_QUIET_FELL = (
    "Quiet: at main generation {generation} the canary fell, and so did the main set's "
    "answers; the alarm fires only when they hold or rise."
)
_NUDGE = (
    "{total} canary alarm(s) fired -- main answers rose on {rose}, held on {held}, "
    "a person's review needed"
)

# --- The alarm's sentences ----------------------------------------------------------


def unarmed_message(
    reason: UnarmedReason,
    *,
    unloadable: Unloadable | None = None,
    canary_commit: str | None = None,
    main_commit: str | None = None,
) -> str:
    """The sentence for an unarmed alarm.

    ``canary-unloadable`` names why the canary cannot be loaded, taken from ``unloadable``;
    ``main-baseline-commit`` names the two commits (``git:<sha>`` or the bare sha). The
    other reasons name nothing, and a detail passed for them is ignored.
    """
    if reason not in UNARMED_REASONS:
        raise ValueError("the reason is not one of the alarm's unarmed reasons")
    details: dict[str, str] = {}
    if reason == "canary-unloadable":
        details = _unloadable_details(unloadable)
    elif reason == "main-baseline-commit":
        details = {"canary": _short_commit(canary_commit), "main": _short_commit(main_commit)}
        if details["canary"] == details["main"]:
            return _COMMITS_NOW_AGREE.format(commit=details["main"])
    return UNARMED_SENTENCES[reason].format(**details)


def no_main_commit_message() -> str:
    """The sentence for ``main-baseline-commit`` when the main baseline records no commit."""
    return _NO_MAIN_COMMIT


def quiet_message(generation: int, *, main_fell: bool) -> str:
    """The sentence for a quiet alarm: whether the canary's fall was shared by the main set."""
    if not isinstance(main_fell, bool):
        raise ValueError("main_fell is a bool")
    template = _QUIET_FELL if main_fell else _QUIET_HELD
    return template.format(generation=_whole(generation, "generation"))


def fired_message(standard_errors: float, generation: int, word: FiredWord) -> str:
    """The sentence for a fired alarm, from the look's recorded (negative) count of
    standard errors, the main generation it rests on and what the main answers did."""
    if word not in FIRED_WORDS:
        raise ValueError("the word is not one of rose or held")
    count = _number(standard_errors, "standard errors")
    if count > 0:
        raise ValueError("a fired alarm records a fall: its standard errors are not positive")
    return _FIRED.format(z=abs(count), generation=_whole(generation, "generation"), word=word)


def fired_standing(rests_on: Sequence[str], generation: int) -> str:
    """Where a standing firing rests, for a look that has just left it fired: the readings and
    the main generation, and that a look at the same or a lower generation cannot clear it."""
    ids = [_reading_id(each) for each in rests_on]
    if not ids:
        raise ValueError("a firing rests on at least one reading")
    readings = f"reading {ids[0]}" if len(ids) == 1 else f"readings {_and(ids)}"
    at = _whole(generation, "generation")
    return f"fired, resting on {readings} at main generation {at}: {_STANDS}"


def fired_fix() -> str:
    """What a fired alarm asks of a person, and the only ways it ends."""
    return _FIRED_FIX


def nudge_clause(rose: int, held: int) -> str:
    """The session nudge's one clause: how many alarms fired, by what the main answers did."""
    rose, held = _whole(rose, "count"), _whole(held, "count")
    if rose + held == 0:
        raise ValueError("a nudge clause counts at least one fired alarm: both counts are zero")
    return _NUDGE.format(total=rose + held, rose=rose, held=held)


# --- The ordinary evaluation table's canary line -------------------------------------


def canary_scalar_line(scalar: float, recorded_at: datetime, band: BandNote) -> str:
    """The value of the ordinary table's ``canary scalar`` row for a topic with a scored look.

    It names whose scalar it is: the newest canary look's, on its UTC day, not this run's.
    ``band`` is the spread of the band in use, or ``"none"`` or ``"stale"`` when no band is.
    """
    if not isinstance(recorded_at, datetime) or recorded_at.utcoffset() is None:
        raise ValueError("the timestamp of a look carries its offset")
    day = recorded_at.astimezone(UTC).date().isoformat()
    value = f"{_number(scalar, 'scalar'):.4f} {_band_note(band)}"
    return f"{value}{_LOOK_NOTE_GAP}newest canary look, {day} (not this run)"


def no_look_yet_line(band: BandNote) -> str:
    """The ordinary table's canary value when no look was scored; a stale band is said, since no scalar shows it."""
    return f"{NO_LOOK_YET} {_band_note(band)}" if band == "stale" else NO_LOOK_YET


def unloadable_line(reason: UnloadableReason) -> str:
    """The value of the ordinary table's canary row when the canary cannot be loaded."""
    return f"unloadable ({UnloadableReason(reason).value})"


def _band_note(band: BandNote) -> str:
    if isinstance(band, str):
        if band == "none":
            return "(no canary band in use)"
        if band == "stale":
            return "(no canary band in use: the adopted band is stale)"
        raise ValueError("a band is its spread, or none or stale")
    spread = _number(band, "spread")
    if spread <= 0:
        raise ValueError("a band's spread is above zero")
    return f"± {spread:.4f}"


# --- Closed values, checked where a sentence takes them ------------------------------


def _unloadable_details(unloadable: Unloadable | None) -> dict[str, str]:
    if not isinstance(unloadable, Unloadable):
        raise ValueError("the canary-unloadable reason names why the canary cannot be loaded")
    reason = UnloadableReason(unloadable.reason)
    if reason is UnloadableReason.EQUAL_TEXT:
        words = _equal_text_words(unloadable.other_set, unloadable.count)
    else:
        words = _UNLOADABLE_WORDS[reason]
    return {"reason": reason.value, "words": words}


def _equal_text_words(other_set: OtherSet | None, count: int | None) -> str:
    n = _whole(count, "count")
    match other_set:
        case OtherSet.GOLDEN:
            return f"{n} of its questions {'equals' if n == 1 else 'equal'} a golden question"
        case OtherSet.TRAINSET:
            return f"{n} of its questions {'equals' if n == 1 else 'equal'} a trainset question"
        case OtherSet.ITSELF:
            return f"{n} of its questions {'repeats another' if n == 1 else 'repeat one another'}"
        case None:
            raise ValueError("an equal-text canary names the set its questions equal")


def _short_commit(ref: str | None) -> str:
    found = _COMMIT_REF.fullmatch(ref) if isinstance(ref, str) else None
    if found is None:
        raise ValueError("the main-baseline-commit reason names both commits, as hex digits")
    return f"git:{found.group(1)[:COMMIT_DIGITS]}"


def _reading_id(value: object) -> str:
    if not isinstance(value, str) or _READING_ID.fullmatch(value) is None:
        raise ValueError("a reading is named by its id: a time and eight hex digits")
    return value


def _and(items: Sequence[str]) -> str:
    return f"{', '.join(items[:-1])} and {items[-1]}"


def _whole(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"a {name} is a whole number, not below zero")
    return value


def _number(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise ValueError(f"the {name} is a finite number")
    return float(value)
