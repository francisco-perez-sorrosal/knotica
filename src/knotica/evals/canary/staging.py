"""The staging file a generation leaves for a freeze, and the two raw writes of the canary.

``canary.staging.jsonl`` is one JSON header line (who ran the generation, from which commit,
with which seed and models, what stopped it and what it spent) and then one line per
candidate in the selection order. :func:`parse_staging` reads the whole file once into a
:class:`StagingFile`; a line that does not parse is refused by its number, and what is on it
is never quoted, since a candidate's text must reach no error, log or terminal.

The staging file and the review sheet are local files: git ignores both, nothing commits
them, and they are written and removed here and nowhere else, outside the vault's single
writer, as golden's review staging file is. :func:`write_files` and :func:`remove_files` are
the canary's only raw writes, listed by name in the build's raw-write scan, and each is
confined to the vault's root.
"""

import json
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal, TypeVar, cast, get_args

from knotica.core.vcs import GitError, VaultVcs
from knotica.evals.canary.output import LocalFile
from knotica.evals.canary.refusals import (
    is_commit,
    is_digest,
    is_document_key,
    is_model_name,
    is_principal_id,
    is_seed,
)
from knotica.evals.canary.seal import (
    STAGING_FILENAME,
    CandidateId,
    CanaryQuestion,
    CitationKey,
    CommitSha,
    Digest,
    DocumentKey,
    DropReason,
    Flag,
    Seed,
    StoppedBy,
    Verdict,
    sheet_path,
    staging_path,
)
from knotica.evals.canary.summary import (
    InForce,
    ModelName,
    ModelPair,
    PrincipalId,
    PrincipalRef,
)
from knotica.evals.golden.manifest import NotJson, NotObject, parse_json_object
from knotica.store import VaultStore

__all__ = [
    "IGNORE_PATTERNS",
    "Accepted",
    "Candidate",
    "CandidateVerdict",
    "Dropped",
    "IgnoreRuleError",
    "StagingError",
    "StagingFile",
    "Unrowed",
    "ensure_ignored",
    "parse_staging",
    "read_staging",
    "remove_files",
    "render_staging",
    "write_files",
]

#: The two rules the template's ``.gitignore`` holds for the local files, for any topic.
IGNORE_PATTERNS = (staging_path("**"), sheet_path("**"))
_HEADER_LINE = 1
#: The header's key for the replies that left no row (absent from a file written before they were counted).
_UNROWED_KEY = "left_no_row"
#: The header's key for the source records the canary in force left out of the draw (absent: none).
_LEFT_OUT_KEY = "excluded_in_force_keys"
#: ``PrincipalRef``'s kinds, as the file spells them: mypy holds this to the field's own type.
_PrincipalKind = Literal["human", "agent", "gate", "policy", "unknown"]
_PRINCIPAL_KINDS = frozenset(get_args(_PrincipalKind))

_Field = TypeVar("_Field")


# --- Values -----------------------------------------------------------------------


@dataclass(frozen=True)
class Accepted:
    """A candidate every review let through: the person may keep it."""


@dataclass(frozen=True)
class Dropped:
    """A candidate left out, and why: no reason, no dropped candidate."""

    reason: DropReason


CandidateVerdict = Accepted | Dropped


@dataclass(frozen=True, kw_only=True)
class Unrowed:
    """How many generator replies were paid for and left no row to keep, by why.

    Both are counts and nothing else: a reply outside the generator's format has no question to
    hold, and a candidate whose question and answer an earlier candidate has word for word would
    have its id twice, which the file never does. No text of either is kept.
    """

    unparseable: int = 0
    equal_text: int = 0

    def __post_init__(self) -> None:
        if self.unparseable < 0 or self.equal_text < 0:
            raise ValueError("a count of replies is not negative")

    @property
    def total(self) -> int:
        return self.unparseable + self.equal_text


@dataclass(frozen=True, kw_only=True)
class Candidate:
    """One generated question as the staging file holds it, with its verdict and its flags.

    It is a possible canary question: no text is empty and ``candidate_id`` is the one its
    question and answer give, as a frozen question's id is (the same check builds both).
    """

    candidate_id: CandidateId
    question: str
    reference_answer: str
    support: str
    citation_key: CitationKey
    verdict: CandidateVerdict
    flags: frozenset[Flag]

    def __post_init__(self) -> None:
        CanaryQuestion(
            id=self.candidate_id,
            question=self.question,
            reference_answer=self.reference_answer,
            citation_key=self.citation_key,
            support=self.support,
        )


@dataclass(frozen=True, kw_only=True)
class StagingFile:
    """What a generation left: the header's fields, then ``candidates`` in the selection order.

    ``left_out_keys`` are the source records the canary in force kept out of the draw, so the
    freeze can draw them out again; a header written before they were kept reads as none.
    """

    principal: PrincipalRef
    corpus_ref: CommitSha
    seed: Seed
    seed_drawn: bool
    size: int
    models: ModelPair
    stopped_by: StoppedBy
    spent_usd: float
    excluded_documents: tuple[DocumentKey, ...]
    excluded_in_force: InForce | None
    scrubbed: int
    candidates: tuple[Candidate, ...]
    unrowed: Unrowed = Unrowed()
    left_out_keys: tuple[CitationKey, ...] = ()

    def __post_init__(self) -> None:
        spend_is_sane = math.isfinite(self.spent_usd) and self.spent_usd >= 0
        if self.size < 1 or self.scrubbed < 0 or not spend_is_sane:
            raise ValueError(
                "a staging file has a size of 1 or more and no negative count or spend"
            )
        identifiers = [candidate.candidate_id for candidate in self.candidates]
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("a staging file holds no candidate twice")
        if self.left_out_keys and self.excluded_in_force is None:
            raise ValueError("records are left out for a canary only when one is in force")


class StagingError(ValueError):
    """A line of the staging file does not parse; the message names its number and nothing on it."""

    def __init__(self, line_number: int) -> None:
        super().__init__(f"{STAGING_FILENAME} line {line_number} does not parse")
        self.line_number = line_number


class IgnoreRuleError(RuntimeError):
    """Git could not be made to ignore the two local files in this vault.

    The message says so and how to ignore them by hand; it names the two patterns and no content.
    """

    def __init__(self) -> None:
        super().__init__(
            "git would not ignore the staging file and the review sheet in this vault, and the "
            "rule that would could not be written. Add these two lines to the vault's "
            f".gitignore, or to the file info/exclude in its git directory: {IGNORE_PATTERNS[0]} "
            f"and {IGNORE_PATTERNS[1]}"
        )


# --- Rendering and parsing ----------------------------------------------------------


def render_staging(staging: StagingFile) -> str:
    """The file's text: the header line, then a line per candidate, each ended by a newline."""
    header = {
        "principal": {"kind": staging.principal.kind, "id": staging.principal.id},
        "corpus_ref": staging.corpus_ref,
        "seed": staging.seed,
        "seed_drawn": staging.seed_drawn,
        "size": staging.size,
        "models": {
            "generator": staging.models.generator,
            "reviewer": staging.models.reviewer,
        },
        "stopped_by": staging.stopped_by,
        "spent_usd": staging.spent_usd,
        "excluded_documents": list(staging.excluded_documents),
        "excluded_in_force": _in_force_object(staging.excluded_in_force),
        "scrubbed": staging.scrubbed,
        _UNROWED_KEY: {
            DropReason.UNPARSEABLE: staging.unrowed.unparseable,
            DropReason.EQUAL_TEXT: staging.unrowed.equal_text,
        },
        _LEFT_OUT_KEY: list(staging.left_out_keys),
    }
    lines = [header, *(_candidate_object(candidate) for candidate in staging.candidates)]
    return "".join(f"{json.dumps(line, ensure_ascii=False)}\n" for line in lines)


def _in_force_object(held: InForce | None) -> dict[str, object] | None:
    return None if held is None else {"sha256": held.sha256, "records": held.records}


def _candidate_object(candidate: Candidate) -> dict[str, object]:
    verdict, reason = _verdict_fields(candidate.verdict)
    return {
        "id": candidate.candidate_id,
        "question": candidate.question,
        "reference_answer": candidate.reference_answer,
        "citation_key": candidate.citation_key,
        "support": candidate.support,
        "verdict": verdict,
        "reason": reason,
        "flags": sorted(candidate.flags),
    }


def _verdict_fields(verdict: CandidateVerdict) -> tuple[Verdict, DropReason | None]:
    match verdict:
        case Accepted():
            return Verdict.ACCEPT, None
        case Dropped(reason=reason):
            return Verdict.DROP, reason


def parse_staging(text: str) -> StagingFile:
    """The staging file ``text`` holds, or :class:`StagingError` naming its first bad line.

    The header is line 1. A blank line, a line that is not a JSON object, one that repeats a
    key, lacks a field, holds one of the wrong type or a value outside its closed set, and a
    candidate that appears a second time are each the line's refusal; none quotes the line.
    """
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    if not lines:
        raise StagingError(_HEADER_LINE)
    header = _parse_header(lines[0])
    candidates: list[Candidate] = []
    seen: set[CandidateId] = set()
    for number, line in enumerate(lines[1:], start=_HEADER_LINE + 1):
        candidate = _parse_candidate(line, number)
        if candidate.candidate_id in seen:
            raise StagingError(number)
        seen.add(candidate.candidate_id)
        candidates.append(candidate)
    return replace(header, candidates=tuple(candidates))


def _parse_header(line: str) -> StagingFile:
    """The header line as a file with no candidates yet."""
    data = _object(line, _HEADER_LINE)
    try:
        return StagingFile(
            principal=_principal(_nested(data, "principal")),
            corpus_ref=CommitSha(_shaped(_read(data, "corpus_ref", str), is_commit)),
            seed=Seed(_shaped(_read(data, "seed", str), is_seed)),
            seed_drawn=_read(data, "seed_drawn", bool),
            size=_read(data, "size", int),
            models=_models(_nested(data, "models")),
            stopped_by=StoppedBy(_read(data, "stopped_by", str)),
            spent_usd=_spend(data),
            excluded_documents=tuple(
                DocumentKey(_shaped(key, is_document_key))
                for key in _strings(data, "excluded_documents")
            ),
            excluded_in_force=_in_force(data),
            scrubbed=_read(data, "scrubbed", int),
            candidates=(),
            unrowed=_unrowed(data),
            left_out_keys=_left_out(data),
        )
    except ValueError:
        raise StagingError(_HEADER_LINE) from None


def _parse_candidate(line: str, number: int) -> Candidate:
    data = _object(line, number)
    try:
        return Candidate(
            candidate_id=CandidateId(_read(data, "id", str)),
            question=_read(data, "question", str),
            reference_answer=_read(data, "reference_answer", str),
            support=_read(data, "support", str),
            citation_key=CitationKey(_read(data, "citation_key", str)),
            verdict=_verdict(data),
            flags=frozenset(Flag(name) for name in _strings(data, "flags")),
        )
    except ValueError:
        raise StagingError(number) from None


def _object(line: str, number: int) -> Mapping[str, object]:
    data = parse_json_object(line, refuse_repeated_keys=True)
    if isinstance(data, NotJson | NotObject):
        raise StagingError(number)
    return data


def _read(data: Mapping[str, object], name: str, kind: type[_Field]) -> _Field:
    """The field as exactly ``kind`` (a boolean is not a number); a ValueError when it is not."""
    value = data.get(name)
    if type(value) is not kind or value == "":
        raise ValueError(f"field {name} is missing or not a {kind.__name__}")
    return value


def _shaped(value: str, has_shape: Callable[[str], bool]) -> str:
    """``value`` when it has the shape of what it claims to be; a ValueError, which names nothing, when not.

    The header is a file a person may have edited: nothing in it reaches a preview or a manifest
    unless it is, in form, what the program would have written.
    """
    if not has_shape(value):
        raise ValueError("a header field is not shaped as what it names")
    return value


def _nested(data: Mapping[str, object], name: str) -> Mapping[str, object]:
    value = data.get(name)
    if not isinstance(value, dict):
        raise ValueError(f"field {name} is not an object")
    return value


def _strings(data: Mapping[str, object], name: str) -> list[str]:
    value = data.get(name)
    if not (isinstance(value, list) and all(type(item) is str for item in value)):
        raise ValueError(f"field {name} is not a list of strings")
    return value


def _spend(data: Mapping[str, object]) -> float:
    value = data.get("spent_usd")
    if type(value) not in (int, float):
        raise ValueError("field spent_usd is not a number")
    return float(cast(float, value))


def _principal(data: Mapping[str, object]) -> PrincipalRef:
    kind, identifier = _read(data, "kind", str), data.get("id")
    if kind not in _PRINCIPAL_KINDS or not (identifier is None or type(identifier) is str):
        raise ValueError("a principal is a known kind and an id or none")
    if identifier is not None:
        _shaped(identifier, is_principal_id)
    return PrincipalRef(
        kind=cast(_PrincipalKind, kind),
        id=None if identifier is None else PrincipalId(identifier),
    )


def _models(data: Mapping[str, object]) -> ModelPair:
    return ModelPair(
        generator=ModelName(_shaped(_read(data, "generator", str), is_model_name)),
        reviewer=ModelName(_shaped(_read(data, "reviewer", str), is_model_name)),
    )


def _in_force(data: Mapping[str, object]) -> InForce | None:
    if data.get("excluded_in_force") is None:
        return None
    held = _nested(data, "excluded_in_force")
    digest = _shaped(_read(held, "sha256", str), is_digest)
    return InForce(sha256=Digest(digest), records=_read(held, "records", int))


def _unrowed(data: Mapping[str, object]) -> Unrowed:
    """The counts of replies that left no row; a header written before they were counted has none."""
    if _UNROWED_KEY not in data:
        return Unrowed()
    counts = _nested(data, _UNROWED_KEY)
    return Unrowed(
        unparseable=_read(counts, DropReason.UNPARSEABLE, int),
        equal_text=_read(counts, DropReason.EQUAL_TEXT, int),
    )


def _left_out(data: Mapping[str, object]) -> tuple[CitationKey, ...]:
    """The records left out for the canary in force; a header written before they were kept has none."""
    if _LEFT_OUT_KEY not in data:
        return ()
    return tuple(CitationKey(key) for key in _strings(data, _LEFT_OUT_KEY))


def _verdict(data: Mapping[str, object]) -> CandidateVerdict:
    reason = data.get("reason")
    match Verdict(_read(data, "verdict", str)):
        case Verdict.ACCEPT if reason is None:
            return Accepted()
        case Verdict.DROP if type(reason) is str:
            return Dropped(DropReason(reason))
    raise ValueError("an accepted candidate has no reason and a dropped one has one")


# --- The vault's files ---------------------------------------------------------------


def read_staging(store: VaultStore, topic: str) -> StagingFile | None:
    """``topic``'s staging file parsed whole, or None when it holds no staging file.

    A file that is not UTF-8 text is refused as a line that does not parse: the one the bad
    byte is on.
    """
    path = staging_path(topic)
    if not store.exists(path):
        return None
    try:
        return parse_staging(store.read_text(path))
    except UnicodeDecodeError as error:
        raise StagingError(error.object[: error.start].count(b"\n") + 1) from None


def write_files(store: VaultStore, topic: str, staging_text: str, sheet_text: str) -> None:
    """Write the staging file and the review sheet, replacing earlier ones.

    Both are written outside the vault's writer (the build lists this function by name) and
    never committed; git is made to ignore both first (:func:`ensure_ignored`), and nothing is
    written when it cannot be. The canary's folder is made when it is absent. Raises
    ``TypeError`` for a store with no place on disk and ``ValueError`` for a path that leaves the
    vault's root.
    """
    staging = _confined(store, staging_path(topic))
    sheet = _confined(store, sheet_path(topic))
    ensure_ignored(store, topic)
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(staging_text, encoding="utf-8")
    sheet.write_text(sheet_text, encoding="utf-8")


def ensure_ignored(store: VaultStore, topic: str) -> None:
    """Make git ignore ``topic``'s two local files in this vault, with no commit.

    Git is asked about each file. One that is not ignored (a vault made before the template's
    ``.gitignore`` named them) gets its pattern appended to the vault's own exclude file, the
    one git reads beside its repository (also where the vault is a linked worktree). That file
    is local to the clone: nothing tracked changes and nothing is staged or committed. A vault
    that already ignores both is left as it is, and a second call adds nothing. Raises
    :class:`IgnoreRuleError` when the rule cannot be written or git still would not ignore the
    files after it, and ``TypeError`` for a store with no place on disk.
    """
    vcs = VaultVcs(_vault_root(store))
    try:
        missing = _patterns_git_misses(vcs, topic)
        if missing:
            exclude = vcs.local_exclude_path()
            text = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
            separator = "" if text.endswith("\n") or not text else "\n"
            exclude.parent.mkdir(parents=True, exist_ok=True)
            with exclude.open("a", encoding="utf-8") as handle:
                handle.write(separator + "".join(f"{pattern}\n" for pattern in missing))
            missing = _patterns_git_misses(vcs, topic)
    except (GitError, OSError, UnicodeDecodeError):
        raise IgnoreRuleError from None
    if missing:
        raise IgnoreRuleError


def _patterns_git_misses(vcs: VaultVcs, topic: str) -> list[str]:
    """The patterns of ``topic``'s local files that git does not yet ignore in this vault.

    The only part of the rule that names the files, so the function that writes the exclude
    file names no canary folder (the raw-write scan reads each writer for that).
    """
    files = zip((staging_path(topic), sheet_path(topic)), IGNORE_PATTERNS, strict=True)
    return [pattern for path, pattern in files if not vcs.is_ignored(path)]


def remove_files(store: VaultStore, topic: str) -> tuple[LocalFile, ...]:
    """Remove the staging file and the sheet that remain; the files it removed, in that order.

    Raises as :func:`write_files` does. Nothing else in the folder is touched.
    """
    local_files = (
        (LocalFile.STAGING, _confined(store, staging_path(topic))),
        (LocalFile.SHEET, _confined(store, sheet_path(topic))),
    )
    removed: list[LocalFile] = []
    for local, path in local_files:
        try:
            path.unlink()
        except FileNotFoundError:
            continue
        removed.append(local)
    return tuple(removed)


def _confined(store: VaultStore, relative: str) -> Path:
    """The absolute path of ``relative`` in the vault, refusing any that leaves its root.

    The store's own confinement is bypassed by a raw write, so it is repeated here as golden's
    staging write repeats it: a malformed topic, or a link out of the vault, never aims a write
    outside it.
    """
    resolved_root = _vault_root(store)
    candidate = (resolved_root / relative).resolve()
    if not candidate.is_relative_to(resolved_root):
        raise ValueError(f"the canary path {relative!r} escapes the vault root.")
    return candidate


def _vault_root(store: VaultStore) -> Path:
    """The resolved root of a store that lives on disk; ``TypeError`` for one that does not."""
    root = getattr(store, "root", None)
    if root is None:
        raise TypeError(
            "the canary's local files need a filesystem-rooted vault store (one exposing a "
            "`.root` path, like LocalFSStore)."
        )
    return Path(root).resolve()
