"""The words of a canary act's refusals: each closed reason, what its sentence names, the sentence and its fix.

A refusal is a closed reason and the numbers, identifiers and paths its sentence names; the
sentence is composed here from them and from nothing else, so a failure's message, a record
or a question has no way into one. :data:`SENTENCES` has an entry for every reason (a test
holds it), and :func:`check_names` refuses, when a value is built, one that lacks what its
reason's sentence names, so a missing id is an error where it is made, never an index error
where it is printed. ``output`` holds the value (:class:`~knotica.evals.canary.output.Refused`)
and calls :func:`refusal`; this module imports the layouts' amount and commit spellings, which
are the ones a preview uses, and the value only for the checker.
"""

from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum
from typing import TYPE_CHECKING, NamedTuple, NewType, cast

from knotica.evals.canary.seal import CommitSha, OtherSet, StoppedBy, UnloadableReason
from knotica.evals.canary.tables import confirmable_usd, git_short, plural, typed_usd

if TYPE_CHECKING:
    from knotica.core.errors import ErrorCode, KnoticaError
    from knotica.evals.canary.output import GenerationDone, Refused

#: A topic's name, as the person typed it on the command line.
TopicName = NewType("TopicName", str)
#: A git branch's name.
BranchName = NewType("BranchName", str)
#: A path in the vault, or on the person's disk, that an act names.
LocalPath = NewType("LocalPath", str)

_SHORT_COMMIT = 7
#: The two environment variables the model's client reads its credential from, spelled out
#: here because this module imports no client; a test holds them equal to the client's.
_OAUTH_TOKEN_VARIABLE = "CLAUDE_CODE_OAUTH_TOKEN"
_API_KEY_VARIABLE = "ANTHROPIC_API_KEY"


class RefusalReason(StrEnum):
    """Why an act stopped before or instead of its work; each has its own fixed wording."""

    BELOW_ESTIMATE = "below-estimate"
    UNPRICED_MODEL = "unpriced-model"
    UNKNOWN_DOCUMENT = "unknown-document"
    COMMIT_OFF_LINE = "commit-off-line"
    BRANCH_NOT_DEFAULT = "branch-not-default"
    NO_STAGING_FILE = "no-staging-file"
    DIGEST_DIFFERS = "digest-differs"
    FEWER_ACCEPTED_THAN_SIZE = "fewer-accepted-than-size"
    DISJOINTNESS = "disjointness"
    CANARY_UNLOADABLE = "canary-unloadable"
    UNKNOWN_DROP_ID = "unknown-drop-id"
    STAGING_UNPARSEABLE = "staging-unparseable"
    UNKNOWN_REF = "unknown-ref"
    NO_CREDENTIAL = "no-credential"
    IGNORE_RULE = "ignore-rule"
    UNSTORABLE_SET = "unstorable-set"
    NO_CANARY = "no-canary"
    RECORDS_MISSING = "records-missing"
    COMMIT_FAILED = "commit-failed"
    FAILED = "failed"
    FAILED_NOTHING_BILLED = "failed-nothing-billed"
    INTERRUPTED = "interrupted"


class CommitFailure(StrEnum):
    """Why the vault would not take a look's record: the closed causes a refusal can name."""

    LOCK_BUSY = "lock-busy"
    ACCESS_DENIED = "access-denied"
    GIT_ERROR = "git-error"
    BRANCH_SWITCHED = "branch-switched"
    REFUSED = "refused"


#: What the writer's refusals read as when a person is told why a record was not kept, keyed by
#: the error code's own text (this module takes nothing from the core at run time; a test holds
#: each key to its code); any other cause is the vault refusing the record itself.
_COMMIT_FAILURES: dict[str, CommitFailure] = {
    "LOCK_BUSY": CommitFailure.LOCK_BUSY,
    "ACCESS_DENIED": CommitFailure.ACCESS_DENIED,
    "GIT_ERROR": CommitFailure.GIT_ERROR,
}


def commit_failure_of(failure: ErrorCode | KnoticaError) -> CommitFailure:
    """The closed cause a writer's refusal reads as, for a look or a measurement alike.

    Given the error itself it reads the cause the writer named, where it named one (the
    default branch not checked out has no code of its own); given a code, or an error that
    names none, it reads the code. Never the error's text.
    """
    cause = getattr(failure, "cause", None)
    if cause is not None:
        return CommitFailure(cause)
    code = failure if isinstance(failure, str) else failure.code
    return _COMMIT_FAILURES.get(code, CommitFailure.REFUSED)


class Names(NamedTuple):
    """How many ids, amounts and counts a sentence names, in the order it names them."""

    ids: int = 0
    usd: int = 0
    counts: int = 0


#: What each fixed-shape sentence names: a commit and the default branch, a branch and the
#: default, the typed amount and the estimate, the digest given and the staged one, the number
#: accepted and the size, the number of a line. (A disjointness refusal's own shape is
#: :func:`_check_disjointness`'s.)
_NAMES: dict[RefusalReason, Names] = {
    RefusalReason.BELOW_ESTIMATE: Names(usd=2),
    RefusalReason.UNPRICED_MODEL: Names(ids=1),
    RefusalReason.COMMIT_OFF_LINE: Names(ids=2),
    RefusalReason.BRANCH_NOT_DEFAULT: Names(ids=2),
    RefusalReason.DIGEST_DIFFERS: Names(ids=2),
    RefusalReason.FEWER_ACCEPTED_THAN_SIZE: Names(counts=2),
    RefusalReason.STAGING_UNPARSEABLE: Names(counts=1),
    RefusalReason.RECORDS_MISSING: Names(ids=1, counts=2),
}
#: The reasons whose sentence names the topic.
_NAMES_TOPIC = frozenset(
    {
        RefusalReason.UNKNOWN_DOCUMENT,
        RefusalReason.CANARY_UNLOADABLE,
        RefusalReason.NO_STAGING_FILE,
        RefusalReason.STAGING_UNPARSEABLE,
        RefusalReason.NO_CANARY,
    }
)


def check_names(refused: Refused) -> None:
    """Refuse a value that does not hold what its reason's sentence names (called when it is built)."""
    reason = refused.reason
    if reason in _NAMES_TOPIC and refused.topic is None:
        raise ValueError(f"a {reason} refusal names the topic")
    held = Names(len(refused.ids), len(refused.usd), len(refused.counts))
    if reason in _NAMES and held != _NAMES[reason]:
        raise ValueError(f"a {reason} refusal names {_NAMES[reason]}, not {held}")
    if reason is RefusalReason.UNKNOWN_DOCUMENT and held.ids < 2:
        raise ValueError("an unknown-document refusal names the commit and a document")
    if reason is RefusalReason.UNKNOWN_DROP_ID and not held.ids:
        raise ValueError("an unknown-drop-id refusal names the ids it was given")
    if reason is RefusalReason.IGNORE_RULE and len(refused.paths) != 2:
        raise ValueError("an ignore-rule refusal names the two lines to add")
    if (reason is RefusalReason.CANARY_UNLOADABLE) != (refused.unloadable is not None):
        raise ValueError("only an unloadable-canary refusal says why it cannot be loaded")
    if (reason is RefusalReason.COMMIT_FAILED) != (refused.commit_failure is not None):
        raise ValueError("only a commit-failed refusal says why the vault would not commit")
    if reason is RefusalReason.DISJOINTNESS:
        _check_disjointness(refused)
    elif refused.unloadable is UnloadableReason.EQUAL_TEXT and (
        refused.other_set is None or held.counts != 1
    ):
        raise ValueError("equal questions are named by the set they equal and a count")


def _check_disjointness(refused: Refused) -> None:
    """A set of the vault, or the canary in force named by its digest, and a count of equal questions."""
    held = Names(len(refused.ids), len(refused.usd), len(refused.counts))
    expected = Names(counts=1) if refused.other_set is not None else Names(ids=1, counts=1)
    if held != expected:
        raise ValueError(
            "a disjointness refusal names a count and the set the questions equal: "
            "golden, the trainset, itself, or the canary in force by its digest"
        )


def refusal(refused: Refused) -> str:
    """A refusal as standard error carries it: what was refused and why, then what to do."""
    what, fix = SENTENCES[refused.reason](refused)
    return f"knotica: {what}\nTo fix: {fix}"


def unreadable_notice(reason: UnloadableReason | None) -> str:
    """The one line a generation says when the canary in force could not be read; empty when it could.

    Generation leaves a canary's records out of its draw, and an unreadable one leaves none out.
    """
    if reason is None:
        return ""
    return (
        f"knotica: the canary in force cannot be read ({reason}); "
        "no record was left out of the draw for it."
    )


def run_notes(done: GenerationDone) -> str:
    """What a generation's run says on standard error: a canary left unread, then why it stopped short, if it did."""
    stopped = done.summary.stopped_by
    stop = "" if stopped is StoppedBy.TARGET else f"Stopped: {stopped}"
    return "\n".join(line for line in (unreadable_notice(done.unreadable_canary), stop) if line)


def _equal_words(subject: str, count: int, other_set: OtherSet | None) -> str:
    """How many of a set's questions equal one of another set, in words that name no question."""
    verb = "equals" if count == 1 else "equal"
    match other_set:
        case OtherSet.GOLDEN:
            return f"{count} of {subject} {verb} a golden question"
        case OtherSet.TRAINSET:
            return f"{count} of {subject} {verb} a trainset question"
        case _:
            return f"{count} of {subject} repeat one another"


_UNLOADABLE_WORDS: dict[UnloadableReason, str] = {
    UnloadableReason.MANIFEST: "its manifest cannot be read as a canary's",
    UnloadableReason.SEAL: "the set is not the one its manifest was sealed over",
}


def _unloadable_words(refused: Refused) -> str:
    """Why the canary cannot be loaded, in words that name no question: the set and a count at most."""
    if refused.unloadable in _UNLOADABLE_WORDS:
        return _UNLOADABLE_WORDS[refused.unloadable]
    (count,) = refused.counts
    return _equal_words("its questions", count, refused.other_set)


_COMMIT_FAILURE_WORDS: dict[CommitFailure, str] = {
    CommitFailure.LOCK_BUSY: "the vault is locked by another process",
    CommitFailure.ACCESS_DENIED: "only a person may record a look",
    CommitFailure.GIT_ERROR: "git refused the commit",
    CommitFailure.BRANCH_SWITCHED: (
        "the vault's default branch is no longer checked out (it was switched while the "
        "look was scored), and a record kept on another branch would count nowhere"
    ),
    CommitFailure.REFUSED: "the vault refused the record",
}

#: What to do, for the causes that call for more than running the command again.
_COMMIT_FIXES: dict[CommitFailure, str] = {
    CommitFailure.BRANCH_SWITCHED: (
        "check out the vault's default branch, then run the command again; the requests of "
        "this look were made and are billed, and are not recorded."
    ),
}
_RUN_AGAIN = "run the command again; the requests of this look were made and are not recorded."


def _commit_failed(refused: Refused) -> str:
    failure = cast(CommitFailure, refused.commit_failure)  # held by check_names when built
    return (
        f"the canary reading could not be committed: {_COMMIT_FAILURE_WORDS[failure]}. "
        "The look is not counted and nothing of its score is shown."
    )


def _fewer_accepted(refused: Refused) -> str:
    accepted, size = refused.counts
    verb = "is" if accepted == 1 else "are"
    return f"{plural(accepted, 'candidate')} {verb} accepted, fewer than the size {size}."


def _disjointness(refused: Refused) -> str:
    (count,) = refused.counts
    if refused.other_set is None:
        verb = "equals" if count == 1 else "equal"
        words = f"{count} of the staged questions {verb} a question of the canary in force (sha256 {refused.ids[0]})"
    else:
        words = _equal_words("the staged questions", count, refused.other_set)
    return f"{words} (normalised text); the freeze is refused."


#: Each reason's sentence and its fix. A refusal holds what its sentence names, in the order
#: it names it (see :class:`Names`).
SENTENCES: dict[RefusalReason, Callable[[Refused], tuple[str, str]]] = {
    RefusalReason.BELOW_ESTIMATE: lambda r: (
        f"--confirm-usd {typed_usd(r.usd[0])} is below the estimated cost "
        f"${confirmable_usd(r.usd[1])}; nothing was called.",
        "run without --confirm-usd to see the preview, then confirm at least its estimate.",
    ),
    RefusalReason.UNPRICED_MODEL: lambda r: (
        f"model {r.ids[0]} is not in the price table; nothing was called.",
        "set a judge model the price table lists; a generation cannot be estimated "
        "without a price.",
    ),
    RefusalReason.UNKNOWN_DOCUMENT: lambda r: (
        f"--exclude-document names no document of {r.topic} at "
        f"{git_short(CommitSha(r.ids[0]))}: {', '.join(r.ids[1:])}.",
        "name only documents of the topic that exist at that commit, "
        "or leave --exclude-document out.",
    ),
    RefusalReason.COMMIT_OFF_LINE: lambda r: (
        f"commit {r.ids[0][:_SHORT_COMMIT]} is not on the default branch's line "
        "(reached only through a merge's second parent, or not at all); a canary act "
        "evaluates only commits the default branch has stood at.",
        f"name a commit on {r.ids[1]}'s first-parent line with --ref.",
    ),
    RefusalReason.BRANCH_NOT_DEFAULT: lambda r: (
        f"the vault has branch {r.ids[0]} checked out, not its default branch {r.ids[1]}; "
        "a canary act runs on the default branch only.",
        f"check out {r.ids[1]} in the vault.",
    ),
    RefusalReason.CANARY_UNLOADABLE: lambda r: (
        f"the canary of topic {r.topic} cannot be loaded ({r.unloadable}): {_unloadable_words(r)}.",
        "restore the canary's files from the vault's history, "
        "or generate and freeze a replacement.",
    ),
    RefusalReason.NO_STAGING_FILE: lambda r: (
        f"no canary staging file for {r.topic}; generate candidates first.",
        "a person generates candidates (knotica improve eval --canary --bootstrap "
        f"--topic {r.topic}, previewed first), then previews the freeze "
        f"(knotica improve freeze --canary --topic {r.topic}).",
    ),
    RefusalReason.DIGEST_DIFFERS: lambda r: (
        f"the confirmed digest {r.ids[0]} is not the staged set's {r.ids[1]}; "
        "preview again with the same --drop ids.",
        "run the freeze without --confirm-digest to preview the staged set, "
        "then repeat it with the digest and the --drop ids the preview prints.",
    ),
    RefusalReason.FEWER_ACCEPTED_THAN_SIZE: lambda r: (
        _fewer_accepted(r),
        "generate again, or generate with a smaller --size; "
        "--drop can only lower the number accepted.",
    ),
    RefusalReason.DISJOINTNESS: lambda r: (
        _disjointness(r),
        "generate candidates again, so that the screening runs against the sets as they stand now.",
    ),
    RefusalReason.UNKNOWN_DROP_ID: lambda r: (
        f"--drop names no candidate of the staged set: {', '.join(r.ids)}.",
        "give a full candidate id, as the freeze preview's command line has it; "
        "a shortened id is never accepted.",
    ),
    RefusalReason.STAGING_UNPARSEABLE: lambda r: (
        f"line {r.counts[0]} of the canary staging file of {r.topic} does not parse; "
        "it is not shown.",
        "generate candidates again; a generation replaces the staging file.",
    ),
    RefusalReason.UNKNOWN_REF: lambda _: (
        "--ref names no single commit of the vault; nothing was called.",
        "name a commit of the vault with --ref, or leave it out.",
    ),
    RefusalReason.NO_CREDENTIAL: lambda _: (
        f"no credential for the model: neither {_OAUTH_TOKEN_VARIABLE} nor "
        f"{_API_KEY_VARIABLE} is set; nothing was called.",
        f"set {_OAUTH_TOKEN_VARIABLE} (your Claude subscription, no metered spend) or "
        f"{_API_KEY_VARIABLE} (metered credits) in the environment; neither is read from "
        "the configuration or the vault.",
    ),
    RefusalReason.IGNORE_RULE: lambda r: (
        "git would not ignore the canary's staging file and review sheet in this vault, "
        "and the rule that would could not be written; nothing was called.",
        "add these two lines to the vault's .gitignore, or to info/exclude in its git "
        f"directory: {r.paths[0]} and {r.paths[1]}",
    ),
    RefusalReason.UNSTORABLE_SET: lambda _: (
        "the set cannot be stored as signed: the vault writer's secret scrub would change it "
        "once more after the text is stored.",
        "drop the candidates the summary counts as scrubbed, or generate again.",
    ),
    RefusalReason.NO_CANARY: lambda r: (
        f"topic {r.topic} has no frozen canary.",
        "a person generates candidates (knotica improve eval --canary --bootstrap "
        f"--topic {r.topic}, previewed first), then freezes them "
        f"(knotica improve freeze --canary --topic {r.topic}).",
    ),
    RefusalReason.RECORDS_MISSING: lambda r: (
        f"the canary cannot be measured at {git_short(CommitSha(r.ids[0]))}: "
        f"{r.counts[0]} of its {r.counts[1]} source records are not in the vault at that "
        "commit. No request was made.",
        "measure at a commit that holds them (--ref <commit>); the alarm stays unarmed until "
        "the canary's baseline and the main baseline lie at one commit.",
    ),
    RefusalReason.COMMIT_FAILED: lambda r: (
        _commit_failed(r),
        _COMMIT_FIXES.get(cast(CommitFailure, r.commit_failure), _RUN_AGAIN),
    ),
    RefusalReason.FAILED: lambda _: (
        "the canary act failed; no detail is shown, because it could hold a record's text.",
        "run the command again; if it fails again, report it.",
    ),
    RefusalReason.FAILED_NOTHING_BILLED: lambda _: (
        "the canary act failed before any request was reported as billed; nothing was written. "
        "No detail is shown, because it could hold a record's text.",
        "run the command again; if it fails again, report it.",
    ),
    RefusalReason.INTERRUPTED: lambda _: (
        "the canary act was interrupted.",
        "run the command again; a preview shows first what it would cost.",
    ),
}
