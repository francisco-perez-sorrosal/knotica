"""The canary's loader: the one place a frozen canary's questions are parsed.

Only the canary's own acts import this module. A report asks :func:`canary_in_force`
whether a canary is in force and gets a state; an act that has to ask the questions
loads them here, and gets a canary that is whole or a refusal naming the reason, the
set and the count where there are such, and never any text of the set.

The order of the reasons is the one :class:`UnloadableReason` declares, so a canary
whose digests disagree with its manifest is refused as ``seal`` even when the manifest's
own digests also repeat: ``equal-text`` is told only of a set whose questions are the
ones its manifest names.
"""

from dataclasses import dataclass

from knotica.core.records.qa import question_digest
from knotica.evals.canary.seal import (
    CanaryLineError,
    CanaryManifest,
    CanaryQuestion,
    CitationKey,
    Frozen,
    OtherSets,
    Unloadable,
    UnloadableReason,
    judge_canary,
    other_sets_held,
    parse_canary_line,
    read_canary_files,
)
from knotica.store import VaultStore

__all__ = [
    "CanaryAbsentError",
    "CanaryUnloadableError",
    "FrozenCanary",
    "citation_keys",
    "load",
]


class CanaryAbsentError(LookupError):
    """The topic has no canary: its folder holds neither ``MANIFEST.json`` nor ``canary.jsonl``."""


class CanaryUnloadableError(ValueError):
    """A canary is present and cannot be used; carries the state and never a question.

    ``detail`` is a sentence about what failed that holds a line number at most.
    """

    def __init__(self, unloadable: Unloadable, detail: str = "") -> None:
        reason = unloadable.reason.value
        named = ""
        if unloadable.other_set is not None:
            named = f" with {unloadable.other_set.value} on {unloadable.count} question(s)"
        super().__init__(f"the canary cannot be loaded ({reason}{named}){detail}")
        self.unloadable = unloadable
        self.reason = unloadable.reason


@dataclass(frozen=True, kw_only=True)
class FrozenCanary:
    """A canary that was loaded: its manifest and its questions, whole.

    Every invariant is checked by :func:`load`: as many questions as the manifest's
    ``size``, a different citation key on each, and their sorted digests the manifest's.
    """

    manifest: CanaryManifest
    questions: tuple[CanaryQuestion, ...]


def load(store: VaultStore, topic: str, others: OtherSets) -> FrozenCanary:
    """The topic's canary with its questions parsed, or the refusal that says why not.

    Raises :class:`CanaryAbsentError` for a topic with no canary and
    :class:`CanaryUnloadableError` for one that is present and cannot be used.
    """
    files = read_canary_files(store, topic)
    if files is None:
        raise CanaryAbsentError(topic)
    presence = judge_canary(files, others)
    if isinstance(presence, Frozen):
        manifest, clash = presence.manifest, None
    elif presence.reason is UnloadableReason.EQUAL_TEXT and presence.manifest is not None:
        manifest, clash = presence.manifest, presence
    else:
        raise CanaryUnloadableError(presence)
    questions = _parse_questions(files.body, manifest)
    if clash is not None:
        # Only a set whose questions are the manifest's can clash by digest.
        raise CanaryUnloadableError(clash)
    return FrozenCanary(manifest=manifest, questions=questions)


def citation_keys(store: VaultStore, topic: str) -> frozenset[CitationKey]:
    """The citation keys of the canary's questions: all generation learns of the canary in force.

    A topic with no canary leaves none out. A canary that is present and cannot be
    loaded raises :class:`CanaryUnloadableError`, for the caller to decide what to do.
    """
    try:
        canary = load(store, topic, other_sets_held(store, topic))
    except CanaryAbsentError:
        return frozenset()
    return frozenset(question.citation_key for question in canary.questions)


def _parse_questions(body: str | None, manifest: CanaryManifest) -> tuple[CanaryQuestion, ...]:
    """The questions of ``body``, refused as ``seal`` unless they are what the manifest names.

    ``body`` is the text that was hashed; a set that could not be read is already refused
    by the judgement and is a broken seal here too.
    """
    if body is None:
        raise CanaryUnloadableError(_broken_seal(manifest))
    questions = _parse_lines(body, manifest)
    digests = tuple(sorted(question_digest(question.question) for question in questions))
    distinct_keys = {question.citation_key for question in questions}
    if (
        len(questions) != manifest.size
        or len(distinct_keys) != len(questions)
        or digests != manifest.question_digests
    ):
        raise CanaryUnloadableError(_broken_seal(manifest))
    return questions


def _parse_lines(body: str, manifest: CanaryManifest) -> tuple[CanaryQuestion, ...]:
    """One question per line, every line strict: a blank line is not a question."""
    lines = body.split("\n")
    if lines[-1] == "":
        lines.pop()
    try:
        return tuple(parse_canary_line(line, number) for number, line in enumerate(lines, start=1))
    except CanaryLineError as error:
        raise CanaryUnloadableError(_broken_seal(manifest), f": {error}") from error


def _broken_seal(manifest: CanaryManifest) -> Unloadable:
    return Unloadable(reason=UnloadableReason.SEAL, manifest=manifest, other_set=None, count=None)
