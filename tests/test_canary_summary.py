"""The summary a person signs: its types (``summary``) and their computation (``signing``).

Whether a field of the types could carry free text is the census of
``test_canary_output.py``, which reads that module with the output values. The computation is
tested from a staging file of invented candidates; the digest is compared with a recomputation
written here from the stored format, never with the code's own. Every question, answer and
quote is invented, and the one secret-shaped string is assembled at run time.
"""

import ast
import dataclasses
import hashlib
import json
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from knotica.core.scrub import scrub
from knotica.evals.canary import signing
from knotica.evals.canary.seal import (
    CandidateId,
    CitationKey,
    CommitSha,
    Digest,
    DocumentKey,
    DropReason,
    Flag,
    Seed,
    StoppedBy,
    canary_id,
)
from knotica.evals.canary.signing import (
    StoredAt,
    UnknownDropIdError,
    generated,
    stored_body,
    summarise,
)
from knotica.evals.canary.staging import (
    Accepted,
    Candidate,
    CandidateVerdict,
    Dropped,
    StagingFile,
)
from knotica.evals.canary.summary import (
    GenerationSummary,
    ModelName,
    ModelPair,
    PrincipalId,
    PrincipalRef,
)


def _summary(**changes: Any) -> GenerationSummary:
    fields: dict[str, Any] = {
        "principal": PrincipalRef(kind="human", id=PrincipalId("owner")),
        "corpus_ref": CommitSha("a" * 40),
        "seed": Seed("b" * 32),
        "seed_drawn": True,
        "size": 42,
        "candidates": 0,
        "accepted": 0,
        "dropped": 0,
        "by_reason": {reason: 0 for reason in DropReason},
        "coverage": {},
        "excluded_documents": (),
        "excluded_in_force": None,
        "flags": {flag: () for flag in Flag},
        "models": ModelPair(generator=ModelName("g"), reviewer=ModelName("r")),
        "stopped_by": StoppedBy.TARGET,
        "spent_usd": 0.0,
        "scrubbed": 0,
        "digest": Digest("c" * 64),
    }
    return GenerationSummary(**{**fields, **changes})


def test_a_summary_holds_every_reason_and_every_flag_even_at_zero() -> None:
    summary = _summary()
    assert set(summary.by_reason) == set(DropReason)
    assert set(summary.flags) == set(Flag)

    with pytest.raises(ValueError, match="every drop reason"):
        _summary(by_reason={DropReason.TRIVIAL: 1})
    with pytest.raises(ValueError, match="every flag"):
        _summary(flags={Flag.NEAR_DUPLICATE: ()})


def test_a_summary_cannot_be_changed_after_it_is_built() -> None:
    summary = _summary()

    with pytest.raises(dataclasses.FrozenInstanceError):
        summary.accepted = 5  # type: ignore[misc]
    with pytest.raises(TypeError):
        summary.by_reason[DropReason.TRIVIAL] = 5  # type: ignore[index]
    with pytest.raises(TypeError):
        summary.flags[Flag.NEAR_DUPLICATE] = ()  # type: ignore[index]


def test_a_principal_is_unknown_exactly_when_it_has_no_id() -> None:
    PrincipalRef(kind="unknown", id=None)
    PrincipalRef(kind="agent", id=PrincipalId("scribe"))

    with pytest.raises(ValueError, match="unknown"):
        PrincipalRef(kind="unknown", id=PrincipalId("x"))
    with pytest.raises(ValueError, match="needs an id"):
        PrincipalRef(kind="human", id=None)


# --- What a person signs: the summary computed from a staging file --------------------

_TOPIC_SIZE = 3
_FERRY = "the ferry leaves the quay at dawn"


def _fake_secret() -> str:
    """A credential-shaped string, assembled here so no one literal of it exists."""
    return "".join(["sk", "-", "Ab1Cd2Ef3Gh4", "Ij5Kl6Mn7Op8"])


def _fake_scrub(text: str) -> tuple[str, list[str]]:
    """The shape of the writer's scrub, redacting the one invented secret."""
    secret = _fake_secret()
    return text.replace(secret, "[REDACTED:key]"), [secret] * text.count(secret)


def _candidate(
    word: str,
    *,
    document: str = "alpha",
    section: int = 1,
    verdict: CandidateVerdict | None = None,
    flags: frozenset[Flag] = frozenset(),
    answer: str | None = None,
) -> Candidate:
    question = f"what does the {word} do at the harbour?"
    reference_answer = answer if answer is not None else f"the {word} {_FERRY}"
    return Candidate(
        candidate_id=canary_id(question, reference_answer),
        question=question,
        reference_answer=reference_answer,
        support=f"{word} {_FERRY}",
        citation_key=CitationKey(f"{document}-s{section:02d}-{word}"),
        verdict=verdict if verdict is not None else Accepted(),
        flags=flags,
    )


def _staging(candidates: tuple[Candidate, ...], *, size: int = _TOPIC_SIZE) -> StagingFile:
    return StagingFile(
        principal=PrincipalRef(kind="human", id=PrincipalId("owner")),
        corpus_ref=CommitSha("a" * 40),
        seed=Seed("b" * 32),
        seed_drawn=False,
        size=size,
        models=ModelPair(generator=ModelName("g"), reviewer=ModelName("r")),
        stopped_by=StoppedBy.TARGET,
        spent_usd=1.25,
        excluded_documents=(DocumentKey("left-out"),),
        excluded_in_force=None,
        scrubbed=0,
        candidates=candidates,
    )


def _five() -> tuple[Candidate, ...]:
    """Five candidates in two documents: four accepted, one dropped by the reviewer."""
    return (
        _candidate("pilot", document="alpha"),
        _candidate("tug", document="beta", verdict=Dropped(DropReason.TRIVIAL)),
        _candidate("pier", document="alpha", section=2, flags=frozenset({Flag.COPIED_WORDING})),
        _candidate("crane", document="beta", flags=frozenset({Flag.NEAR_DUPLICATE})),
        _candidate("buoy", document="alpha", section=3),
    )


def _provenance(*, extra: dict[CitationKey, StoredAt] | None = None) -> dict[CitationKey, StoredAt]:
    unknown = StoredAt(principal=PrincipalRef(kind="unknown", id=None), date=date(2026, 12, 5))
    keys = [candidate.citation_key for candidate in _five()]
    return {**{key: unknown for key in keys}, **(extra or {})}


def _independent_digest(members: tuple[Candidate, ...], scrub: Any = _fake_scrub) -> Digest:
    """The sha256 of the stored format, written out here and not got from the code under test.

    Each text is scrubbed first and the id is the hash of the text stored, as the writer stores it.
    """
    lines = []
    for member in members:
        question, answer, support = (
            scrub(text)[0] for text in (member.question, member.reference_answer, member.support)
        )
        stored_id = "canary-" + hashlib.sha256(f"{question}\0{answer}".encode()).hexdigest()[:16]
        fields = {
            "id": stored_id,
            "question": question,
            "reference_answer": answer,
            "citation_key": member.citation_key,
            "support": support,
        }
        lines.append(json.dumps(fields, ensure_ascii=False) + "\n")
    return Digest(hashlib.sha256("".join(lines).encode("utf-8")).hexdigest())


def _sign(
    staging: StagingFile | None = None,
    drops: frozenset[CandidateId] = frozenset(),
    provenance: dict[CitationKey, StoredAt] | None = None,
) -> GenerationSummary:
    return summarise(
        staging if staging is not None else _staging(_five()),
        drops,
        provenance if provenance is not None else _provenance(),
        _fake_scrub,
    )


def test_a_summary_holds_every_field_and_every_zero_entry() -> None:
    staging = _staging(_five())
    summary = _sign(staging)

    assert (summary.candidates, summary.accepted, summary.dropped) == (5, 4, 1)
    assert summary.by_reason[DropReason.TRIVIAL] == 1
    assert {reason: n for reason, n in summary.by_reason.items() if n == 0} == {
        reason: 0 for reason in DropReason if reason is not DropReason.TRIVIAL
    }
    assert set(summary.flags) == set(Flag)
    assert summary.flags[Flag.QUOTE_NOT_FOUND] == ()
    assert summary.flags[Flag.COPIED_WORDING] == (staging.candidates[2].candidate_id,)
    assert summary.principal == staging.principal
    assert (summary.corpus_ref, summary.seed, summary.seed_drawn) == (
        staging.corpus_ref,
        staging.seed,
        staging.seed_drawn,
    )
    assert (summary.models, summary.stopped_by, summary.spent_usd, summary.size) == (
        staging.models,
        staging.stopped_by,
        staging.spent_usd,
        staging.size,
    )
    assert summary.excluded_documents == (DocumentKey("left-out"),)
    assert summary.excluded_in_force is None


def test_the_coverage_counts_each_document_and_lists_one_with_no_candidate() -> None:
    lonely = CitationKey("gamma")
    stored = StoredAt(principal=PrincipalRef(kind="unknown", id=None), date=date(2026, 12, 5))
    summary = _sign(provenance=_provenance(extra={lonely: stored}))

    alpha, beta, gamma = (
        summary.coverage[DocumentKey(name)] for name in ("alpha", "beta", "gamma")
    )
    assert (alpha.eligible, alpha.candidates, alpha.accepted, alpha.in_set) == (3, 3, 3, 2)
    assert (beta.eligible, beta.candidates, beta.accepted, beta.in_set) == (2, 2, 1, 1)
    assert (gamma.eligible, gamma.candidates, gamma.accepted, gamma.in_set) == (1, 0, 0, 0)
    assert list(summary.coverage) == ["alpha", "beta", "gamma"]


def test_the_first_size_accepted_candidates_are_the_set_and_the_rest_are_spares() -> None:
    staging = _staging(_five(), size=2)
    summary = _sign(staging)

    in_set = {key: entry.in_set for key, entry in summary.coverage.items()}
    assert in_set == {"alpha": 2, "beta": 0}
    assert summary.digest == _independent_digest((staging.candidates[0], staging.candidates[2]))


def test_a_drop_of_a_member_changes_the_digest_and_a_spare_changes_only_the_counts() -> None:
    staging = _staging(_five(), size=2)
    pilot, _tug, pier, crane, _buoy = staging.candidates
    plain = _sign(staging)

    member = _sign(staging, frozenset({pilot.candidate_id}))
    spare = _sign(staging, frozenset({crane.candidate_id}))

    assert member.digest != plain.digest
    assert spare.digest == plain.digest
    assert (spare.accepted, spare.dropped, spare.by_reason[DropReason.PERSON]) == (3, 2, 1)
    assert (member.accepted, member.dropped, member.by_reason[DropReason.PERSON]) == (3, 2, 1)
    assert spare.coverage["beta"].accepted == 0
    assert member.digest == _independent_digest((pier, crane))


def test_the_next_accepted_candidate_takes_a_dropped_members_place() -> None:
    staging = _staging(_five(), size=2)
    pilot, _tug, pier, crane, _buoy = staging.candidates

    summary = _sign(staging, frozenset({pier.candidate_id}))

    assert summary.digest == _independent_digest((pilot, crane))
    assert summary.coverage["beta"].in_set == 1
    assert summary.coverage["alpha"].in_set == 1


def test_a_drop_of_a_candidate_the_reviewer_dropped_changes_nothing_and_a_repeat_counts_once() -> (
    None
):
    staging = _staging(_five())
    tug, pilot = staging.candidates[1], staging.candidates[0]

    summary = _sign(staging, frozenset({tug.candidate_id, pilot.candidate_id}))
    again = summarise(staging, [pilot.candidate_id, pilot.candidate_id], _provenance(), _fake_scrub)

    assert summary.by_reason[DropReason.TRIVIAL] == 1
    assert summary.by_reason[DropReason.PERSON] == 1
    assert summary.dropped == 2
    assert again.by_reason[DropReason.PERSON] == 1
    assert summary.candidates == summary.accepted + summary.dropped


def test_an_id_that_is_no_candidate_is_refused_naming_it() -> None:
    unknown = CandidateId("canary-0000000000000001")

    with pytest.raises(UnknownDropIdError, match=unknown) as raised:
        _sign(drops=frozenset({unknown}))

    assert raised.value.ids == (unknown,)


def test_the_digest_is_the_sha256_of_the_body_the_freeze_will_store() -> None:
    staging = _staging(_five())
    plain = _sign(staging)

    body = stored_body(staging, frozenset(), _fake_scrub)

    assert plain.digest == _independent_digest(staging.candidates[:1] + staging.candidates[2:4])
    assert plain.digest == hashlib.sha256(body.encode("utf-8")).hexdigest()
    assert body.count("\n") == _TOPIC_SIZE


def test_a_secret_in_an_answer_is_scrubbed_before_the_digest_and_counted() -> None:
    leaky = _candidate("pilot", answer=f"the pilot keeps {_fake_secret()} in a drawer")
    staging = _staging((leaky, *_five()[2:4]))

    summary = _sign(staging)
    body = stored_body(staging, frozenset(), _fake_scrub)

    assert _fake_secret() not in body
    assert "[REDACTED:key]" in body
    assert summary.scrubbed == 1
    assert summary.digest == _independent_digest(staging.candidates)
    assert summary.digest != _independent_digest(staging.candidates, scrub=lambda text: (text, []))


def test_the_digest_follows_the_real_writers_scrub_through_the_same_function() -> None:
    leaky = _candidate("pilot", answer=f"the pilot keeps {_fake_secret()} in a drawer")
    staging = _staging((leaky,))
    provenance = {leaky.citation_key: _provenance()[leaky.citation_key]}

    summary = summarise(staging, frozenset(), provenance, scrub)

    assert summary.scrubbed == 1
    assert summary.digest == _independent_digest((leaky,), scrub=scrub)
    assert _fake_secret() not in stored_body(staging, frozenset(), scrub)


def test_who_stored_each_document_is_ordered_by_date_then_kind_then_id() -> None:
    keys = [candidate.citation_key for candidate in _five() if "alpha" in candidate.citation_key]
    late = date(2026, 12, 11)
    early = date(2026, 12, 5)
    provenance = {
        keys[0]: StoredAt(principal=PrincipalRef(kind="agent", id=PrincipalId("zed")), date=late),
        keys[1]: StoredAt(principal=PrincipalRef(kind="agent", id=PrincipalId("amy")), date=late),
        keys[2]: StoredAt(principal=PrincipalRef(kind="unknown", id=None), date=early),
        CitationKey("alpha-s04-extra"): StoredAt(
            principal=PrincipalRef(kind="human", id=PrincipalId("owner")), date=late
        ),
        CitationKey("alpha-s05-more"): StoredAt(
            principal=PrincipalRef(kind="agent", id=PrincipalId("amy")), date=late
        ),
        **{
            c.citation_key: _provenance()[c.citation_key]
            for c in _five()
            if "beta" in c.citation_key
        },
    }

    rows = _sign(provenance=provenance).coverage[DocumentKey("alpha")].stored_by

    assert [
        (row.date.isoformat(), row.principal.kind, row.principal.id, row.records) for row in rows
    ] == [
        ("2026-12-05", "unknown", None, 1),
        ("2026-12-11", "agent", "amy", 2),
        ("2026-12-11", "agent", "zed", 1),
        ("2026-12-11", "human", "owner", 1),
    ]


def test_a_candidate_whose_record_has_no_provenance_is_refused() -> None:
    provenance = _provenance()
    del provenance[_five()[0].citation_key]

    with pytest.raises(ValueError, match="provenance"):
        _sign(provenance=provenance)


def _every_string(value: object) -> list[str]:
    """Every string reachable from ``value`` through fields, mappings and sequences."""
    if isinstance(value, str):
        return [value]
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return [
            text
            for field in dataclasses.fields(value)
            for text in _every_string(getattr(value, field.name))
        ]
    if isinstance(value, Mapping):
        return [text for item in value.items() for part in item for text in _every_string(part)]
    if isinstance(value, tuple | list | frozenset | set):
        return [text for part in value for text in _every_string(part)]
    return []


def test_no_text_of_a_question_an_answer_or_a_quote_is_reachable_from_the_summary() -> None:
    leaky = _candidate("pilot", answer=f"the pilot keeps {_fake_secret()} in a drawer")
    staging = _staging((leaky, *_five()[1:]))
    summary = _sign(staging)

    shown = [repr(summary), "\n".join(_every_string(summary))]
    shown.append(json.dumps(generated(summary), default=str))
    texts = [
        text
        for candidate in staging.candidates
        for text in (candidate.question, candidate.reference_answer, candidate.support)
    ]
    for rendering in shown:
        assert [text for text in texts if text in rendering] == []
        assert _fake_secret() not in rendering
        assert "harbour" not in rendering


def test_the_manifests_generated_is_the_summary_with_each_flag_as_its_count() -> None:
    staging = _staging(_five())
    summary = _sign(staging)

    object_ = generated(summary)

    assert object_["flags"] == {
        "quote-not-found": 0,
        "refers-to-document": 0,
        "answer-in-question": 0,
        "copied-wording": 1,
        "near-duplicate": 1,
    }
    assert object_["digest"] == summary.digest
    assert "schema_version" not in object_ and "preview" not in object_
    assert object_["accepted"] == summary.accepted
    assert staging.candidates[2].candidate_id not in json.dumps(object_)


def test_the_module_is_pure_and_holds_the_writers_scrub_only_as_an_argument() -> None:
    source = Path(signing.__file__).read_text(encoding="utf-8")
    imported = {
        node.module
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.ImportFrom) and node.module
    }

    assert {name for name in imported if name.startswith("knotica")} <= {
        "knotica.core.records",
        "knotica.evals.canary.output",
        "knotica.evals.canary.seal",
        "knotica.evals.canary.select",
        "knotica.evals.canary.staging",
        "knotica.evals.canary.summary",
    }
    assert not any(name.startswith(("anthropic", "dspy", "litellm", "httpx")) for name in imported)
