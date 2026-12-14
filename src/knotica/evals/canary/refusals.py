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

import re
from collections.abc import Callable, Sequence
from enum import StrEnum
from typing import TYPE_CHECKING, NamedTuple, NewType, cast

from knotica.evals.canary.seal import (
    CANARY_ID_PREFIX,
    CommitSha,
    OtherSet,
    StoppedBy,
    UnloadableReason,
    with_vault,
)
from knotica.evals.canary.tables import confirmable_usd, git_short, plural, typed_usd

if TYPE_CHECKING:
    from knotica.core.errors import ErrorCode, KnoticaError
    from knotica.evals.canary.output import GenerationDone, Refused, VaultRef

#: A topic's name, as the person typed it on the command line.
TopicName = NewType("TopicName", str)
#: A git branch's name.
BranchName = NewType("BranchName", str)
#: A path in the vault, or on the person's disk, that an act names.
LocalPath = NewType("LocalPath", str)
#: A configured vault's name, as the configuration spells it.
VaultName = NewType("VaultName", str)

_SHORT_COMMIT = 7
#: The two environment variables the model's client reads its credential from, spelled out
#: here because this module imports no client; a test holds them equal to the client's.
_OAUTH_TOKEN_VARIABLE = "CLAUDE_CODE_OAUTH_TOKEN"
_API_KEY_VARIABLE = "ANTHROPIC_API_KEY"

# --- Shapes ---------------------------------------------------------------------------------
# A value a person typed, or a file they may have edited, is named by a sentence or taken into a
# manifest only once it has the shape of what it claims to be. The patterns are the ones the
# values are made with (a test holds each to its maker); anything else is counted, never shown.

_CANDIDATE_ID = re.compile(re.escape(CANARY_ID_PREFIX) + "[0-9a-f]{16}")
_DOCUMENT_KEY = re.compile(r"[A-Za-z0-9._-]{1,64}")
_MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@-]{0,127}")
_SEED = re.compile(r"[0-9a-fA-F]{1,128}")
_PRINCIPAL_ID = re.compile(r"[A-Za-z0-9._@-]{1,64}")
_COMMIT = re.compile(r"[0-9a-f]{40}")
_DIGEST = re.compile(r"[0-9a-f]{64}")


def is_candidate_id(text: str) -> bool:
    return _CANDIDATE_ID.fullmatch(text) is not None


def is_document_key(text: str) -> bool:
    return _DOCUMENT_KEY.fullmatch(text) is not None


def is_model_name(text: str) -> bool:
    return _MODEL_NAME.fullmatch(text) is not None


def is_seed(text: str) -> bool:
    return _SEED.fullmatch(text) is not None


def is_principal_id(text: str) -> bool:
    return _PRINCIPAL_ID.fullmatch(text) is not None


def is_commit(text: str) -> bool:
    return _COMMIT.fullmatch(text) is not None


def is_digest(text: str) -> bool:
    return _DIGEST.fullmatch(text) is not None


def _named(values: Sequence[str], is_shaped: Callable[[str], bool]) -> str:
    """The values that have the shape, joined; the others only counted, because they are never echoed."""
    shaped = [value for value in values if is_shaped(value)]
    unshaped = len(values) - len(shaped)
    if not unshaped:
        return ", ".join(shaped)
    counted = f"{plural(unshaped, 'value')} of another shape (not shown)"
    return f"{', '.join(shaped)} and {counted}" if shaped else counted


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
    MALFORMED_DROP_ID = "malformed-drop-id"
    CANARY_CHANGED = "canary-changed"


class Act(StrEnum):
    """The canary act a refusal belongs to, for the sentences whose truth depends on it."""

    GENERATION = "generation"
    FREEZE = "freeze"
    LOOK = "look"
    MEASUREMENT = "measurement"


class CanaryChanged(ValueError):
    """The canary in force is no longer the set a plan was priced for; raised before any request.

    The message names nothing: a refusal for it is the closed reason ``canary-changed``.
    """

    def __init__(self) -> None:
        super().__init__("the canary in force is no longer the one this plan was made for")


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
    RefusalReason.MALFORMED_DROP_ID: Names(counts=1),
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
#: The reasons whose sentence depends on which act was refused.
_ACT_AWARE = frozenset(
    {RefusalReason.UNPRICED_MODEL, RefusalReason.UNSTORABLE_SET, RefusalReason.FAILED}
)
#: The reasons of the freeze that leave the vault and its two local files as they were; their
#: refusals say so, as the sentence of a preview that cannot be frozen need not.
_WRITES_NOTHING = frozenset(
    {
        RefusalReason.NO_STAGING_FILE,
        RefusalReason.STAGING_UNPARSEABLE,
        RefusalReason.DIGEST_DIFFERS,
        RefusalReason.FEWER_ACCEPTED_THAN_SIZE,
        RefusalReason.DISJOINTNESS,
        RefusalReason.UNKNOWN_DROP_ID,
        RefusalReason.MALFORMED_DROP_ID,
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
    if reason is RefusalReason.NO_STAGING_FILE and held.ids > 1:
        raise ValueError(
            "a no-staging-file refusal names at most the canary in force, by its digest"
        )
    if refused.act is not None and reason not in _ACT_AWARE:
        raise ValueError(f"a {reason} refusal reads the same for every act")
    if refused.candidates and reason is not RefusalReason.DISJOINTNESS:
        raise ValueError("only a disjointness refusal names the candidates to drop")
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
    if refused.candidates and len(refused.candidates) != refused.counts[0]:
        raise ValueError("a disjointness refusal names the candidates it counts, or none")


def refusal(refused: Refused) -> str:
    """A refusal as standard error carries it: what was refused and why, then what to do, then the vault."""
    what, fix = obstacle(refused)
    wrote = " Nothing was written." if refused.reason in _WRITES_NOTHING else ""
    return f"knotica: {what}{wrote}\nTo fix: {fix}{_vault_line(refused.vault)}"


def obstacle(refused: Refused) -> tuple[str, str]:
    """What a refusal says is wrong and what to do, as a preview that cannot be acted on says it too."""
    return SENTENCES[refused.reason](refused)


def freeze_obstacle(refused: Refused) -> str:
    """What stands in the way of freezing a set, in the two lines a preview that cannot be frozen prints."""
    what, fix = obstacle(refused)
    return f"The freeze would refuse this set: {what}\nTo fix: {fix}"


def _vault_line(vault: VaultRef | None) -> str:
    """The vault the act ran on, and how it was chosen, said last."""
    if vault is None:
        return ""
    return f"\nVault: {vault.name} ({vault.path}), {vault.chosen_words}."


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

#: What to do, for the causes that call for more than running the command again. A look that was
#: scored was billed, so every fix says that running it again bills it again.
_COMMIT_FIXES: dict[CommitFailure, str] = {
    CommitFailure.BRANCH_SWITCHED: (
        "check out the vault's default branch, then run the command again; the requests of "
        "this look were made and are billed, and are not recorded, so a new look bills again."
    ),
}
_RUN_AGAIN = (
    "run the command again; the requests of this look were made and are billed, and are not "
    "recorded, so a new look bills again."
)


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


_AGAIN = "so that the screening runs against the sets as they stand now"


def _disjointness_fix(refused: Refused) -> str:
    if not refused.candidates:
        return f"generate candidates again, {_AGAIN}."
    ids = " ".join(refused.candidates)
    return (
        f"preview again with --drop {ids} (the staged candidates that are equal; a spare takes "
        f"each one's place), or generate candidates again, {_AGAIN}."
    )


def _unknown_document(refused: Refused) -> str:
    commit, *keys = refused.ids
    return (
        f"--exclude-document names no document of {refused.topic} at "
        f"{git_short(CommitSha(commit))}: {_named(keys, is_document_key)}."
    )


def _unknown_drop(refused: Refused) -> str:
    return f"--drop names no candidate of the staged set: {_named(refused.ids, is_candidate_id)}."


def _malformed_drop(refused: Refused) -> str:
    (count,) = refused.counts
    what = "the value" if count == 1 else f"{count} of the values"
    verb = "is" if count == 1 else "are"
    return (
        f"{what} given with --drop {verb} not a candidate id (canary- and 16 hexadecimal digits); "
        "nothing typed there is shown."
    )


_PRICE_TABLE = "the price table is in knotica's source, evals/harness/accounting.py"


def _unpriced(refused: Refused) -> tuple[str, str]:
    """A model without a price, for the act that needed it: a look is scored by two models, a generation by one."""
    act = refused.act
    needs = f"a {act} cannot be priced" if act else "the act cannot be priced"
    what = f"model {refused.ids[0]} is not in the price table, so {needs}; nothing was called."
    keys = (
        "[models] judge"
        if act is Act.GENERATION
        else "[models] judge and worker (a look scores with both)"
        if act in (Act.LOOK, Act.MEASUREMENT)
        else "[models] judge (a generation) or judge and worker (a look)"
    )
    return what, (
        f"set {keys} in knotica's config.toml to models the price table lists, or remove the "
        f"key to use the default; {_PRICE_TABLE}."
    )


def _unstorable(refused: Refused) -> tuple[str, str]:
    cause = "the vault writer's secret scrub would change it once more after the text is stored"
    if refused.act is Act.GENERATION:
        return (
            f"the generation's set cannot be stored as signed: {cause}. The requests were made "
            "and billed, and nothing was written.",
            "run the generation again, with a different --seed to draw other records (a "
            "generation has no summary to read and no --drop; the freeze is where candidates "
            "are dropped).",
        )
    return (
        f"the set cannot be stored as signed: {cause}, or two candidates would be stored as "
        "one. Nothing was written.",
        "read the review sheet for a candidate that holds a token or a key, --drop it by id "
        "and preview again; if none shows, generate again.",
    )


def _failed(refused: Refused) -> tuple[str, str]:
    if refused.act is Act.FREEZE:
        return (
            "the canary freeze failed; no detail is shown, because it could hold a record's "
            "text. It may have committed before it failed.",
            "look for a canary-freeze commit in the vault's git log; if there is one, run the "
            "same freeze command again (a rerun commits nothing and removes the two local "
            "files); if there is none, run it again.",
        )
    return (
        "the canary act failed; no detail is shown, because it could hold a record's text. "
        "Whether it made requests before it failed is not known here, so some may have been "
        "billed; no record was committed.",
        "check what was billed before running the command again; if it fails again, report it.",
    )


def _command(verb: str, refused: Refused) -> str:
    """The ``improve`` command for ``verb`` on the refused topic, naming the vault when ``--vault`` did."""
    return with_vault(f"knotica improve {verb} --topic {refused.topic}", refused.vault)


def _no_staging_file(refused: Refused) -> tuple[str, str]:
    generate = f"{_command('eval --canary --bootstrap', refused)}, previewed first"
    if refused.ids:
        return (
            f"no canary staging file for {refused.topic}; the canary in force is sha256 "
            f"{refused.ids[0]}.",
            "a freeze removes the staging file, so there is nothing left to freeze; generate "
            f"candidates only to replace this canary ({generate}).",
        )
    return (
        f"no canary staging file for {refused.topic}; generate candidates first.",
        f"a person generates candidates ({generate}), then previews the freeze "
        f"({_command('freeze --canary', refused)}).",
    )


def _ignore_rule(refused: Refused) -> tuple[str, str]:
    return (
        "git would not ignore the canary's staging file and review sheet in this vault: the "
        "rule that would ignore them could not be written, or a rule elsewhere un-ignores them; "
        "nothing was called.",
        "add these two lines to the vault's .gitignore, or to info/exclude in its git "
        f"directory: {refused.paths[0]} and {refused.paths[1]}; if git still lists them, "
        "git check-ignore -v shows the rule that wins (a ! line in a .gitignore beats "
        "info/exclude).",
    )


#: Each reason's sentence and its fix. A refusal holds what its sentence names, in the order
#: it names it (see :class:`Names`).
SENTENCES: dict[RefusalReason, Callable[[Refused], tuple[str, str]]] = {
    RefusalReason.BELOW_ESTIMATE: lambda r: (
        f"--confirm-usd {typed_usd(r.usd[0])} is below the estimated cost "
        f"${confirmable_usd(r.usd[1])}; nothing was called.",
        "run without --confirm-usd to see the preview, then confirm at least its estimate.",
    ),
    RefusalReason.UNPRICED_MODEL: _unpriced,
    RefusalReason.UNKNOWN_DOCUMENT: lambda r: (
        _unknown_document(r),
        "nothing was called; name only documents of the topic that exist at that commit, "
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
    RefusalReason.NO_STAGING_FILE: _no_staging_file,
    RefusalReason.DIGEST_DIFFERS: lambda r: (
        f"the confirmed digest {r.ids[0]} is not the staged set's {r.ids[1]}; "
        "preview again with the same --drop ids.",
        "run the freeze without --confirm-digest to preview the staged set, "
        "then repeat it with the digest and the --drop ids the preview prints.",
    ),
    RefusalReason.FEWER_ACCEPTED_THAN_SIZE: lambda r: (
        _fewer_accepted(r),
        "generate again, with a larger --confirm-usd if the generation stopped for its amount, "
        "or with a smaller --size; --drop can only lower the number accepted.",
    ),
    RefusalReason.DISJOINTNESS: lambda r: (_disjointness(r), _disjointness_fix(r)),
    RefusalReason.UNKNOWN_DROP_ID: lambda r: (
        _unknown_drop(r),
        "give each id in full, canary- and 16 hexadecimal digits, as the review sheet and "
        "--json list them; a shortened id, as the tables print it, is never accepted.",
    ),
    RefusalReason.MALFORMED_DROP_ID: lambda r: (
        _malformed_drop(r),
        "copy each id in full from the review sheet or from --json.",
    ),
    RefusalReason.STAGING_UNPARSEABLE: lambda r: (
        f"line {r.counts[0]} of the canary staging file of {r.topic} does not parse; "
        "it is not shown.",
        "generate candidates again (billed once an amount is confirmed; the preview is free); "
        "a generation replaces the staging file.",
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
    RefusalReason.IGNORE_RULE: _ignore_rule,
    RefusalReason.UNSTORABLE_SET: _unstorable,
    RefusalReason.NO_CANARY: lambda r: (
        f"topic {r.topic} has no frozen canary.",
        f"a person generates candidates ({_command('eval --canary --bootstrap', r)}, previewed "
        f"first), then freezes them ({_command('freeze --canary', r)}).",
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
    RefusalReason.FAILED: _failed,
    RefusalReason.FAILED_NOTHING_BILLED: lambda _: (
        "the canary act failed before any request was reported as billed; nothing was written. "
        "No detail is shown, because it could hold a record's text.",
        "run the command again; if it fails again, report it.",
    ),
    RefusalReason.INTERRUPTED: lambda _: (
        "the canary act was interrupted before it recorded anything. A request already sent "
        "may have been billed.",
        "run the command again; a preview shows first what it would cost.",
    ),
    RefusalReason.CANARY_CHANGED: lambda _: (
        "the canary in force is no longer the set the preview priced: a freeze replaced it "
        "after the preview. Nothing was called and nothing was recorded.",
        "run the command again without --confirm-usd to preview against the canary now in "
        "force, then confirm that estimate.",
    ),
}
