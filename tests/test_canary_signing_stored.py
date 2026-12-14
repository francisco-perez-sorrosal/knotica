"""What the freeze stores is what a person signs: ids, digests and the body come from the stored text.

Every question, answer and quote is invented; the one secret-shaped string is assembled at run
time. The expected values are written out here from the stored format, never got from the code
under test, except where a test says it pins a digest taken before the change.
"""

import hashlib
import json
from dataclasses import replace
from datetime import date

import pytest

from knotica.core.records.qa import question_digest
from knotica.core.scrub import scrub as writer_scrub
from knotica.evals.canary import signing
from knotica.evals.canary.seal import (
    CitationKey,
    CommitSha,
    DocumentKey,
    DropReason,
    Flag,
    Seed,
    StoppedBy,
    canary_id,
    parse_canary_line,
)
from knotica.evals.canary.signing import (
    StoredAt,
    UnstorableSetError,
    stored_body,
    stored_members,
    summarise,
)
from knotica.evals.canary.staging import Accepted, Candidate, StagingFile, Unrowed
from knotica.evals.canary.summary import (
    ModelName,
    ModelPair,
    PrincipalId,
    PrincipalRef,
)

_FERRY = "the ferry leaves the quay at dawn"
_REDACTED = "[REDACTED:key]"


def _fake_secret() -> str:
    """A credential-shaped string, assembled here so no one literal of it exists."""
    return "".join(["sk", "-", "Ab1Cd2Ef3Gh4", "Ij5Kl6Mn7Op8"])


def _fake_scrub(text: str) -> tuple[str, list[str]]:
    """The shape of the writer's scrub, redacting the one invented secret."""
    secret = _fake_secret()
    return text.replace(secret, _REDACTED), [secret] * text.count(secret)


def _no_scrub(text: str) -> tuple[str, list[str]]:
    return text, []


def _candidate(word: str, *, question: str | None = None, answer: str | None = None) -> Candidate:
    asked = question if question is not None else f"what does the {word} do at the harbour?"
    reply = answer if answer is not None else f"the {word} {_FERRY}"
    return Candidate(
        candidate_id=canary_id(asked, reply),
        question=asked,
        reference_answer=reply,
        support=f"{word} {_FERRY}",
        citation_key=CitationKey(f"alpha-s01-{word}"),
        verdict=Accepted(),
        flags=frozenset[Flag](),
    )


def _staging(*candidates: Candidate, size: int | None = None) -> StagingFile:
    return StagingFile(
        principal=PrincipalRef(kind="human", id=PrincipalId("owner")),
        corpus_ref=CommitSha("a" * 40),
        seed=Seed("b" * 32),
        seed_drawn=False,
        size=size if size is not None else len(candidates),
        models=ModelPair(generator=ModelName("g"), reviewer=ModelName("r")),
        stopped_by=StoppedBy.TARGET,
        spent_usd=1.25,
        excluded_documents=(DocumentKey("left-out"),),
        excluded_in_force=None,
        scrubbed=0,
        candidates=candidates,
    )


def _provenance(staging: StagingFile) -> dict[CitationKey, StoredAt]:
    unknown = StoredAt(principal=PrincipalRef(kind="unknown", id=None), date=date(2026, 12, 5))
    return {candidate.citation_key: unknown for candidate in staging.candidates}


def _fixed_staging() -> StagingFile:
    return _staging(_candidate("pilot"), _candidate("pier"), _candidate("buoy"))


def _stored_id(question: str, answer: str) -> str:
    digest = hashlib.sha256(f"{question}\0{answer}".encode()).hexdigest()
    return f"canary-{digest[:16]}"


# The digest of the fixed staging file above, taken with the code as it was before the change.
_FIXED_DIGEST_BEFORE = "a9c35e3155d5647a65e4da102262f3e61b34e35506140c042e2dedfa339c3e57"


def test_a_scrub_that_changes_nothing_leaves_the_digest_of_a_fixed_staging_file_as_it_was() -> None:
    staging = _fixed_staging()

    summary = summarise(staging, frozenset(), _provenance(staging), _no_scrub)

    assert summary.digest == _FIXED_DIGEST_BEFORE
    assert summary.scrubbed == 0


def _leaky_question_staging() -> StagingFile:
    leaky = _candidate("pilot", question=f"what does the {_fake_secret()} unlock at the harbour?")
    return _staging(leaky, _candidate("pier"))


def _stored_lines(staging: StagingFile, scrub: signing.Scrub = _fake_scrub) -> list[str]:
    return stored_body(staging, frozenset(), scrub).splitlines()


def test_every_stored_line_parses_when_a_secret_sits_inside_a_question() -> None:
    lines = _stored_lines(_leaky_question_staging())

    parsed = [parse_canary_line(line, number) for number, line in enumerate(lines, start=1)]

    assert len(parsed) == 2


def test_a_stored_id_is_the_hash_of_the_text_stored_and_not_of_the_text_staged() -> None:
    staging = _leaky_question_staging()
    leaky = staging.candidates[0]
    stored_question = f"what does the {_REDACTED} unlock at the harbour?"

    stored = stored_members(staging, frozenset(), _fake_scrub)[0]

    assert stored.question == stored_question
    assert stored.id == _stored_id(stored_question, leaky.reference_answer)
    assert stored.id != leaky.candidate_id


def test_the_digest_is_the_sha256_of_the_body_and_the_scrub_is_counted_per_text() -> None:
    leaky = _candidate("pilot", question=f"what does the {_fake_secret()} unlock at the harbour?")
    staging = _staging(leaky, _candidate("pier"))

    summary = summarise(staging, frozenset(), _provenance(staging), _fake_scrub)

    body = stored_body(staging, frozenset(), _fake_scrub)
    assert summary.digest == hashlib.sha256(body.encode("utf-8")).hexdigest()
    assert summary.scrubbed == 1
    assert _fake_secret() not in body


def test_a_secret_in_a_question_and_in_its_quote_counts_twice() -> None:
    leaky = Candidate(
        candidate_id=canary_id(f"what is {_fake_secret()}?", "the answer"),
        question=f"what is {_fake_secret()}?",
        reference_answer="the answer",
        support=f"it is {_fake_secret()}",
        citation_key=CitationKey("alpha-s01-pilot"),
        verdict=Accepted(),
        flags=frozenset[Flag](),
    )
    staging = _staging(leaky)

    summary = summarise(staging, frozenset(), _provenance(staging), _fake_scrub)

    assert summary.scrubbed == 2


def test_the_stored_questions_are_the_scrubbed_text_that_the_digests_are_taken_from() -> None:
    staging = _leaky_question_staging()

    stored = stored_members(staging, frozenset(), _fake_scrub)

    assert [question_digest(member.question) for member in stored] == [
        question_digest(f"what does the {_REDACTED} unlock at the harbour?"),
        question_digest("what does the pier do at the harbour?"),
    ]


def test_the_body_is_the_stored_members_rendered_one_line_each() -> None:
    staging = _leaky_question_staging()

    stored = stored_members(staging, frozenset(), _fake_scrub)
    lines = _stored_lines(staging)

    assert [json.loads(line)["id"] for line in lines] == [member.id for member in stored]


def test_a_person_drops_a_candidate_by_the_id_the_staging_file_shows() -> None:
    staging = _leaky_question_staging()
    shown = staging.candidates[0].candidate_id

    stored = stored_members(staging, frozenset({shown}), _fake_scrub)

    assert [member.citation_key for member in stored] == [CitationKey("alpha-s01-pier")]


def test_the_real_writers_scrub_changes_nothing_in_a_body_it_has_already_scrubbed() -> None:
    staging = _leaky_question_staging()

    body = stored_body(staging, frozenset(), writer_scrub)

    assert writer_scrub(body)[0] == body
    assert [parse_canary_line(line, 1).id for line in body.splitlines()] == [
        member.id for member in stored_members(staging, frozenset(), writer_scrub)
    ]


def test_a_scrub_that_changes_an_id_in_the_body_refuses_the_set_with_counts_only() -> None:
    staging = _fixed_staging()
    an_id = stored_members(staging, frozenset(), _no_scrub)[0].id

    def across_fields(text: str) -> tuple[str, list[str]]:
        return text.replace(an_id, "[REDACTED:id]"), []

    with pytest.raises(UnstorableSetError) as raised:
        stored_body(staging, frozenset(), across_fields)

    assert (raised.value.rescrubbed, raised.value.repeated_questions) == (True, 0)
    message = str(raised.value)
    assert an_id not in message
    assert "pilot" not in message
    assert _FERRY not in message


def test_two_questions_equal_after_the_scrub_refuse_the_set_with_counts_only() -> None:
    other = "".join(["sk", "-", "Zy9Xw8Vu7Ts6", "Rq5Po4Nm3Lk2"])

    def both_secrets(text: str) -> tuple[str, list[str]]:
        return text.replace(_fake_secret(), _REDACTED).replace(other, _REDACTED), []

    staging = _staging(
        _candidate("pilot", question=f"what does {_fake_secret()} unlock?"),
        _candidate("pier", question=f"what does {other} unlock?", answer="the pilot answer"),
        size=2,
    )

    with pytest.raises(UnstorableSetError) as raised:
        stored_body(staging, frozenset(), both_secrets)

    assert (raised.value.repeated_questions, raised.value.repeated_ids) == (1, 0)
    assert other not in str(raised.value)


def test_a_candidate_pair_that_is_equal_after_the_scrub_in_question_and_answer_repeats_the_id() -> (
    None
):
    other = "".join(["sk", "-", "Zy9Xw8Vu7Ts6", "Rq5Po4Nm3Lk2"])

    def both_secrets(text: str) -> tuple[str, list[str]]:
        return text.replace(_fake_secret(), _REDACTED).replace(other, _REDACTED), []

    staging = _staging(
        _candidate("pilot", question=f"what does {_fake_secret()} unlock?", answer="the answer"),
        _candidate("pier", question=f"what does {other} unlock?", answer="the answer"),
        size=2,
    )

    with pytest.raises(UnstorableSetError) as raised:
        stored_body(staging, frozenset(), both_secrets)

    assert (raised.value.repeated_questions, raised.value.repeated_ids) == (1, 1)


def test_the_summary_refuses_the_same_unstorable_set_it_would_have_signed() -> None:
    staging = _fixed_staging()
    an_id = stored_members(staging, frozenset(), _no_scrub)[0].id

    def across_fields(text: str) -> tuple[str, list[str]]:
        return text.replace(an_id, "[REDACTED:id]"), []

    with pytest.raises(UnstorableSetError):
        summarise(staging, frozenset(), _provenance(staging), across_fields)


# --- Every reply the generator was paid for is counted -----------------------------------------------


def _with_unrowed(staging: StagingFile, **counts: int) -> StagingFile:
    return replace(staging, unrowed=Unrowed(**counts))


def test_replies_that_left_no_row_are_counted_in_candidates_dropped_and_by_reason() -> None:
    staging = _with_unrowed(_fixed_staging(), unparseable=2, equal_text=1)

    summary = summarise(staging, frozenset(), _provenance(staging), _no_scrub)

    assert (summary.candidates, summary.accepted, summary.dropped) == (6, 3, 3)
    assert summary.by_reason[DropReason.UNPARSEABLE] == 2
    assert summary.by_reason[DropReason.EQUAL_TEXT] == 1
    assert sum(summary.by_reason.values()) == summary.dropped


def test_the_replies_add_to_the_candidates_the_reviewers_and_the_persons_drops_already_count() -> (
    None
):
    staging = _with_unrowed(_fixed_staging(), unparseable=1)
    dropped = stored_members(staging, frozenset(), _no_scrub)[0].id

    summary = summarise(staging, {dropped}, _provenance(staging), _no_scrub)

    assert (summary.candidates, summary.accepted, summary.dropped) == (4, 2, 2)
    assert summary.by_reason[DropReason.PERSON] == 1
    assert summary.by_reason[DropReason.UNPARSEABLE] == 1


def test_a_reply_that_left_no_row_changes_neither_the_digest_nor_the_set_nor_the_coverage() -> None:
    plain = _fixed_staging()
    counted = _with_unrowed(plain, unparseable=5, equal_text=5)

    before = summarise(plain, frozenset(), _provenance(plain), _no_scrub)
    after = summarise(counted, frozenset(), _provenance(counted), _no_scrub)

    assert after.digest == before.digest == _FIXED_DIGEST_BEFORE
    assert after.coverage == before.coverage
    assert stored_body(counted, frozenset(), _no_scrub) == stored_body(
        plain, frozenset(), _no_scrub
    )


def test_a_staging_file_with_no_counts_is_summarised_as_it_was_before_they_existed() -> None:
    staging = _fixed_staging()

    summary = summarise(staging, frozenset(), _provenance(staging), _no_scrub)

    assert (summary.candidates, summary.dropped) == (3, 0)
    assert summary.by_reason[DropReason.UNPARSEABLE] == 0
