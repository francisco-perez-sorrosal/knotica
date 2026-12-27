"""Planning a canary generation: what it draws from, in what order, what it would cost, and why not.

:func:`plan_generation` decides everything that can be decided before one request is made,
and makes none: it holds no model client and reaches none, and it writes nothing to the
vault. It reads the topic's stored sources as they stood at one commit, from a clone that
is removed whatever ends the plan, and returns a :class:`Plan` or a :class:`Refused` whose
reason is closed. The refusals come in one fixed order, so a person who meets two sees the
first: the checked-out branch, the commit's place on the default branch's line, a document
that does not exist, a model the price table lacks, an amount below the estimate. A ``ref``
that names no single commit raises :class:`UnknownRefError` and is not a refusal, because
there is no commit to name.

The estimate is a ceiling and the owner pays for the run, so it errs high and never low:
each candidate is three calls, each priced as if its input were as long as its prompt in
bytes (a token is never shorter than a byte) and its output as long as its maximum, and the
candidates priced are the costliest eligible ones, so the figure is the same for every seed.
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import assert_never

from knotica.core.operations.create_topic import qa_dataset_path
from knotica.core.records import parse_qa_jsonl
from knotica.core.vault_layout import SOURCES_DIR
from knotica.core.vcs import GitError, VaultVcs
from knotica.evals.canary.load import CanaryUnloadableError, citation_keys
from knotica.evals.canary.output import (
    BranchName,
    Ceilings,
    Estimate,
    GenerationPreview,
    Refused,
    TopicName,
)
from knotica.evals.canary.refusals import Act, RefusalReason
from knotica.evals.canary.prompts import (
    CRITERIA_REVIEW_MAX_TOKENS,
    GENERATOR_MAX_TOKENS,
    OVERLAP_REVIEW_MAX_TOKENS,
    Candidate,
    Request,
    criteria_review_request,
    generator_request,
    overlap_review_request,
)
from knotica.evals.canary.seal import (
    CanaryPresence,
    CitationKey,
    CommitSha,
    Digest,
    DocumentKey,
    Frozen,
    NoCanary,
    Seed,
    Unloadable,
    UnloadableReason,
    canary_in_force,
    digests_held,
    other_sets_held,
)
from knotica.evals.canary.select import (
    InForceExclusion,
    Selection,
    document_key_of,
    draw_seed,
    select_order,
    source_record,
)
from knotica.evals.canary.summary import ModelName, ModelPair
from knotica.evals.golden.contract import golden_dataset_path
from knotica.evals.harness.accounting import price_of
from knotica.evals.harness.scratch import scratch_directory
from knotica.store import LocalFSStore, VaultStore

__all__ = [
    "Plan",
    "Tokens",
    "UnknownRefError",
    "candidate_tokens",
    "commit_named",
    "plan_generation",
    "sources_at",
    "target_for",
    "usd_of",
]

#: Candidates the estimate prices per accepted one it hopes for: it assumes half are dropped.
CANDIDATES_PRICED_PER_TARGET = 2
#: What a review prompt holds of a candidate before the bound on what a real one adds.
_STAND_IN = "x"
#: What a detached head is called where a branch's name is wanted.
_DETACHED = BranchName("HEAD")
_TOKENS_PER_PRICE_UNIT = 1_000_000


class UnknownRefError(ValueError):
    """``--ref`` names no single commit of the vault. The message holds none of the text given."""


@dataclass(frozen=True)
class Tokens:
    """What a call or a run would send and receive, in tokens."""

    input: int
    output: int

    def __add__(self, other: "Tokens") -> "Tokens":
        return Tokens(self.input + other.input, self.output + other.output)


@dataclass(frozen=True, kw_only=True)
class Plan:
    """What a generation would do and what it would cost: everything the walk needs, read once.

    ``texts`` holds the text of each record of ``selection.order``, read from the commit and not
    from the vault as it is now; ``held_questions`` the golden set's and the trainset's questions,
    which the overlap review is shown; ``held_digests`` the digests a candidate's question may not
    have (those two sets' and the canary in force's); none of the three is in a representation.
    ``in_force_keys`` are the records the canary in force kept out. ``confirmed_usd`` is None for
    a preview; ``unreadable_canary`` says why that canary could not be read (it left nothing out).
    """

    topic: TopicName
    selection: Selection
    ref_named: bool
    size: int
    target: int
    models: ModelPair
    estimate: Estimate
    confirmed_usd: float | None
    texts: Mapping[CitationKey, str] = field(repr=False)
    held_questions: tuple[str, ...] = field(repr=False)
    held_digests: frozenset[Digest] = field(repr=False)
    unreadable_canary: UnloadableReason | None
    in_force_keys: frozenset[CitationKey] = field(default=frozenset(), repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "texts", MappingProxyType(dict(self.texts)))

    @property
    def preview(self) -> GenerationPreview:
        """The free preview of this plan, as the renderer takes it."""
        selection = self.selection
        return GenerationPreview(
            topic=self.topic,
            corpus_ref=selection.corpus_ref,
            ref_named=self.ref_named,
            size=self.size,
            target=self.target,
            seed_drawn=selection.seed_drawn,
            excluded_documents=selection.excluded_documents,
            eligible_records=len(selection.order),
            eligible_documents=len({document_key_of(key) for key in selection.order}),
            models=self.models,
            ceilings=CEILINGS,
            estimate=self.estimate,
        )


CEILINGS = Ceilings(
    generator=GENERATOR_MAX_TOKENS,
    criteria_review=CRITERIA_REVIEW_MAX_TOKENS,
    overlap_review=OVERLAP_REVIEW_MAX_TOKENS,
)


def plan_generation(
    vcs: VaultVcs,
    store: VaultStore,
    *,
    topic: str,
    ref: str | None,
    seed: Seed | None,
    size: int,
    excluded_documents: Collection[str],
    confirmed_usd: float | None,
    judge_snapshot: str,
) -> Plan | Refused:
    """Plan a generation of ``size`` accepted questions, or say why it cannot be.

    ``ref`` is the commit to draw from (the head when None) and ``seed`` the seed to draw
    with (drawn when None). ``store`` is the vault as it stands, where the canary in force
    and the other sets are read; the sources are read at the commit. The generator and
    the reviewer are the judge's model.
    """
    if size < 1:
        raise ValueError("a generation's size is at least 1")
    default = BranchName(vcs.default_branch())
    checked_out = BranchName(vcs.current_branch() or _DETACHED)
    if checked_out != default:
        return Refused(reason=RefusalReason.BRANCH_NOT_DEFAULT, ids=(checked_out, default))
    commit = commit_named(vcs, ref)
    if commit not in vcs.first_parent_line(vcs.default_ref()):
        return Refused(reason=RefusalReason.COMMIT_OFF_LINE, ids=(commit, default))
    stored = sources_at(vcs, commit, topic)
    left_out = tuple(sorted({DocumentKey(key) for key in excluded_documents}))
    unknown = sorted(set(left_out) - {document_key_of(key) for key in stored})
    if unknown:
        return Refused(
            reason=RefusalReason.UNKNOWN_DOCUMENT, topic=TopicName(topic), ids=(commit, *unknown)
        )
    if not _is_priced(judge_snapshot):
        return Refused(
            reason=RefusalReason.UNPRICED_MODEL,
            ids=(ModelName(judge_snapshot),),
            act=Act.GENERATION,
        )
    return _plan(
        store,
        topic=TopicName(topic),
        commit=commit,
        ref_named=ref is not None,
        stored=stored,
        seed=seed,
        size=size,
        left_out=left_out,
        confirmed_usd=confirmed_usd,
        judge_snapshot=judge_snapshot,
    )


def target_for(size: int) -> int:
    """The size and a quarter of it rounded up: the spares screening may drop."""
    return size + -(-size // 4)


def candidate_tokens(record_text: str, held_questions: Collection[str]) -> Tokens:
    """The ceiling of one candidate's three calls: the generator, the criteria and overlap reviews.

    A call's input is bounded by its prompt's length in bytes. A review is shown the
    candidate the generator wrote, which no prompt holds yet: one byte stands in for each
    of its fields and the generator's maximum output bounds what the real ones add.
    """
    stand_in = Candidate(_STAND_IN, _STAND_IN, _STAND_IN)
    generator = Tokens(_prompt_bytes(generator_request(record_text)), GENERATOR_MAX_TOKENS)
    criteria = Tokens(
        _prompt_bytes(criteria_review_request(stand_in, record_text)) + GENERATOR_MAX_TOKENS,
        CRITERIA_REVIEW_MAX_TOKENS,
    )
    overlap = Tokens(
        _prompt_bytes(overlap_review_request(_STAND_IN, _STAND_IN, tuple(held_questions)))
        + GENERATOR_MAX_TOKENS,
        OVERLAP_REVIEW_MAX_TOKENS,
    )
    return generator + criteria + overlap


def usd_of(snapshot: str, tokens: Tokens) -> float:
    """What ``tokens`` cost on ``snapshot`` at the price table; a model it lacks raises ``ValueError``."""
    input_rate, output_rate = price_of(snapshot)
    return (tokens.input * input_rate + tokens.output * output_rate) / _TOKENS_PER_PRICE_UNIT


def _plan(
    store: VaultStore,
    *,
    topic: TopicName,
    commit: CommitSha,
    ref_named: bool,
    stored: Mapping[CitationKey, str],
    seed: Seed | None,
    size: int,
    left_out: tuple[DocumentKey, ...],
    confirmed_usd: float | None,
    judge_snapshot: str,
) -> Plan | Refused:
    in_force = _in_force(store, topic, stored)
    chosen = draw_seed() if seed is None else seed
    order = select_order(
        (source_record(key, text) for key, text in stored.items()),
        chosen,
        excluded_documents=left_out,
        in_force_keys=in_force.keys,
    )
    held = _held_questions(store, topic)
    target = target_for(size)
    estimate = _estimate(judge_snapshot, [stored[key] for key in order], held, target)
    if confirmed_usd is not None and confirmed_usd < estimate.usd:
        return Refused(reason=RefusalReason.BELOW_ESTIMATE, usd=(confirmed_usd, estimate.usd))
    judge = ModelName(judge_snapshot)
    return Plan(
        topic=topic,
        selection=Selection(
            corpus_ref=commit,
            seed=chosen,
            seed_drawn=seed is None,
            order=order,
            excluded_documents=left_out,
            excluded_in_force=in_force.exclusion,
        ),
        ref_named=ref_named,
        size=size,
        target=target,
        models=ModelPair(generator=judge, reviewer=judge),
        estimate=estimate,
        confirmed_usd=confirmed_usd,
        texts={key: stored[key] for key in order},
        held_questions=held,
        held_digests=_held_digests(store, topic),
        unreadable_canary=in_force.unreadable,
        in_force_keys=in_force.keys,
    )


def _estimate(
    judge_snapshot: str, texts: list[str], held: tuple[str, ...], target: int
) -> Estimate:
    """The ceiling of the candidates the walk would ask about, whatever order it takes them in.

    The costliest eligible records are the ones priced, as many as are eligible: a seed drawn
    at random orders them differently at the preview and at the run, and an amount confirmed
    from one must cover the other.
    """
    dearest_first = sorted(
        (candidate_tokens(text, held) for text in texts),
        key=lambda tokens: usd_of(judge_snapshot, tokens),
        reverse=True,
    )
    priced = dearest_first[: CANDIDATES_PRICED_PER_TARGET * target]
    total = Tokens(0, 0)
    for tokens in priced:
        total += tokens
    return Estimate(
        candidates_priced=len(priced), usd=usd_of(judge_snapshot, total), basis="ceiling"
    )


def _is_priced(snapshot: str) -> bool:
    try:
        price_of(snapshot)
    except ValueError:
        return False
    return True


def _prompt_bytes(request: Request) -> int:
    return len(request.system.encode()) + len(request.message.content.encode())


# --- What is read: the commit, its sources, the canary in force, the other sets -----------


def commit_named(vcs: VaultVcs, ref: str | None) -> CommitSha:
    """The commit ``ref`` names (the head when None), as git's own id and never the text given.

    A name that starts with a dash is never handed to git, which could read it as an option;
    git resolves anything else, and what it returns is checked to be one commit before it is
    used (``first_parent_line`` refuses a range, an exclusion, a tree or an unknown name).
    """
    if ref is not None and ref.startswith("-"):
        raise UnknownRefError("--ref names no single commit of the vault")
    try:
        named = vcs.head_sha() if ref is None else vcs.ref_sha(ref)
        return CommitSha(vcs.first_parent_line(named)[0])
    except (GitError, IndexError):
        raise UnknownRefError("--ref names no single commit of the vault") from None


def sources_at(vcs: VaultVcs, commit: CommitSha, topic: str) -> dict[CitationKey, str]:
    """Each stored source record's text as ``commit`` held it, read from a clone removed on every exit."""
    with scratch_directory("knotica-canary-") as scratch:
        clone = vcs.clone_to(Path(scratch) / "vault", commit)
        store = LocalFSStore(clone.root)
        folder = f"{SOURCES_DIR}/{topic}"
        if not store.exists(folder):
            return {}
        return {
            CitationKey(name.removesuffix(".md")): store.read_text(f"{folder}/{name}")
            for name in sorted(store.list_dir(folder))
            if name.endswith(".md")
        }


def _held_questions(store: VaultStore, topic: str) -> tuple[str, ...]:
    """The golden set's and the trainset's questions: what the overlap review is shown."""
    paths = (golden_dataset_path(topic), qa_dataset_path(topic))
    return tuple(
        record.query
        for path in paths
        if store.exists(path)
        for record in parse_qa_jsonl(store.read_text(path))
    )


def _held_digests(store: VaultStore, topic: str) -> frozenset[Digest]:
    others = other_sets_held(store, topic)
    return others.golden | others.trainset | digests_held(store, topic)


@dataclass(frozen=True, kw_only=True)
class _InForce:
    """What the canary in force leaves out of the draw, or why it could not be read."""

    keys: frozenset[CitationKey] = frozenset()
    exclusion: InForceExclusion | None = None
    unreadable: UnloadableReason | None = None


def _in_force(store: VaultStore, topic: str, stored: Mapping[CitationKey, str]) -> _InForce:
    presence: CanaryPresence = canary_in_force(store, topic, other_sets_held(store, topic))
    if isinstance(presence, NoCanary):
        return _InForce()
    if isinstance(presence, Unloadable):
        return _InForce(unreadable=presence.reason)
    if not isinstance(presence, Frozen):
        assert_never(presence)
    try:
        keys = citation_keys(store, topic)
    except CanaryUnloadableError as error:
        return _InForce(unreadable=error.reason)
    left_out = frozenset(keys & stored.keys())
    exclusion = InForceExclusion(sha256=presence.manifest.sha256, records=len(left_out))
    return _InForce(keys=left_out, exclusion=exclusion)
