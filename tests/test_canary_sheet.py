"""The review sheet a person reads before signing (``evals.canary.sheet``): its order, its wordings and its rules.

The sheet is a pure function of a staging file and a summary, built here by hand with invented
documents and candidates: no vault is read and no file is written.
"""

import inspect
import re
from datetime import date
from typing import Any

import pytest

from knotica.evals.canary.seal import (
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
from knotica.evals.canary.sheet import render_sheet
from knotica.evals.canary.staging import Accepted, Candidate, Dropped, StagingFile, Unrowed
from knotica.evals.canary.summary import (
    Coverage,
    GenerationSummary,
    InForce,
    ModelName,
    ModelPair,
    PrincipalId,
    PrincipalRef,
    StoredBy,
)

TOPIC = "memory-core"
COMMIT = CommitSha("6791b9e3" + "0" * 32)
SEED = Seed("5be0" + "1" * 24 + "7d44")
DIGEST = Digest("9f2c4b7e" + "d" * 48 + "c8e0")
GENERATED_ON = date(2026, 12, 14)
STORED_ON = date(2026, 12, 5)

SECTIONS = [
    "## 1. What you would sign",
    "## 2. Where the questions come from",
    "## 3. Open these first",
    "## 4. Candidates by document",
    "## 5. Dropped before review",
]
NOTHING_TO_OPEN = (
    "No candidate was flagged and every document was stored by a person or reads unknown."
)

UNKNOWN = PrincipalRef(kind="unknown", id=None)
OWNER = PrincipalRef(kind="human", id=PrincipalId("owner"))
IMPROVER = PrincipalRef(kind="agent", id=PrincipalId("improver-7"))


def a_candidate(
    key: str,
    number: int = 1,
    *,
    verdict: Accepted | Dropped | None = None,
    flags: frozenset[Flag] = frozenset(),
    question: str | None = None,
    answer: str | None = None,
    support: str | None = None,
) -> Candidate:
    question = (
        question or f"Which ferry timetable did the harbour office publish in {key}-{number}?"
    )
    answer = answer or f"The harbour office published timetable {number} of {key}."
    return Candidate(
        candidate_id=canary_id(question, answer),
        question=question,
        reference_answer=answer,
        support=support or f"timetable {number} of {key} was published",
        citation_key=CitationKey(f"{key}-s{number:02d}-part"),
        verdict=Accepted() if verdict is None else verdict,
        flags=flags,
    )


def stored(principal: PrincipalRef, records: int = 4) -> StoredBy:
    return StoredBy(principal=principal, date=STORED_ON, records=records)


def coverage_of(principal: PrincipalRef, **counts: int) -> Coverage:
    fields = {"eligible": 10, "candidates": 2, "accepted": 2, "in_set": 1} | counts
    return Coverage(stored_by=(stored(principal),), **fields)


def a_staging(candidates: tuple[Candidate, ...], **changes: Any) -> StagingFile:
    fields: dict[str, Any] = {
        "principal": OWNER,
        "corpus_ref": COMMIT,
        "seed": SEED,
        "seed_drawn": True,
        "size": 3,
        "models": ModelPair(generator=ModelName("model-a"), reviewer=ModelName("model-a")),
        "stopped_by": StoppedBy.TARGET,
        "spent_usd": 0.4375,
        "excluded_documents": (),
        "excluded_in_force": None,
        "scrubbed": 0,
        "candidates": candidates,
    }
    return StagingFile(**{**fields, **changes})


def a_summary(staging: StagingFile, **changes: Any) -> GenerationSummary:
    """A summary of ``staging`` with the four documents of the invented vault."""
    accepted = sum(isinstance(c.verdict, Accepted) for c in staging.candidates)
    fields: dict[str, Any] = {
        "principal": staging.principal,
        "corpus_ref": staging.corpus_ref,
        "seed": staging.seed,
        "seed_drawn": staging.seed_drawn,
        "size": staging.size,
        "candidates": len(staging.candidates),
        "accepted": accepted,
        "dropped": len(staging.candidates) - accepted,
        "by_reason": {reason: 0 for reason in DropReason},
        "coverage": {
            DocumentKey("roadmap"): coverage_of(UNKNOWN, eligible=41),
            DocumentKey("design"): coverage_of(OWNER, eligible=19),
            DocumentKey("pasted-note"): coverage_of(IMPROVER, eligible=1),
            DocumentKey("lessons"): coverage_of(UNKNOWN, eligible=7),
        },
        "excluded_documents": staging.excluded_documents,
        "excluded_in_force": staging.excluded_in_force,
        "flags": {flag: () for flag in Flag},
        "models": staging.models,
        "stopped_by": staging.stopped_by,
        "spent_usd": staging.spent_usd,
        "scrubbed": staging.scrubbed,
        "digest": DIGEST,
    }
    return GenerationSummary(**{**fields, **changes})


def a_world() -> tuple[StagingFile, tuple[Candidate, ...]]:
    """Eight candidates in the selection order: a set of three, spares, a drop, an equal-text drop."""
    candidates = (
        a_candidate("roadmap", 1, flags=frozenset({Flag.QUOTE_NOT_FOUND})),
        a_candidate("design", 1, flags=frozenset({Flag.COPIED_WORDING, Flag.REFERS_TO_DOCUMENT})),
        a_candidate("pasted-note", 1),
        a_candidate("lessons", 1, flags=frozenset({Flag.NEAR_DUPLICATE})),
        a_candidate("roadmap", 2),
        a_candidate(
            "design",
            2,
            verdict=Dropped(DropReason.NOT_GROUNDED),
            flags=frozenset({Flag.QUOTE_NOT_FOUND}),
        ),
        a_candidate("lessons", 2, verdict=Dropped(DropReason.EQUAL_TEXT)),
        a_candidate("pasted-note", 2),
    )
    return a_staging(candidates), candidates


def sheet_of(staging: StagingFile, summary: GenerationSummary | None = None, **changes: Any) -> str:
    arguments: dict[str, Any] = {
        "topic": TOPIC,
        "generated_on": GENERATED_ON,
        "confirmed_usd": 5.0,
    } | changes
    return render_sheet(staging, summary or a_summary(staging), **arguments)


def world_sheet() -> str:
    return sheet_of(a_world()[0])


def section(sheet: str, heading: str) -> str:
    """The text under one ``## `` heading, up to the next one."""
    start = sheet.index(f"{heading}\n") + len(heading)
    following = re.search(r"^## ", sheet[start:], flags=re.MULTILINE)
    return sheet[start : start + following.start()] if following else sheet[start:]


def headings(sheet: str) -> list[str]:
    return [line for line in sheet.splitlines() if re.match(r"#{1,6} ", line)]


# --- Order, headings, fixed wordings ------------------------------------------------------


def test_the_sheet_has_its_five_sections_in_the_order_a_person_asks_their_questions() -> None:
    sheet = world_sheet()

    positions = [sheet.index(f"\n{heading}\n") for heading in SECTIONS]

    assert positions == sorted(positions)
    assert sheet.startswith("# Canary review — memory-core\n")
    assert [h for h in headings(sheet) if h.startswith("## ")] == SECTIONS


def test_the_title_asks_the_person_to_keep_the_sheet_out_of_every_agent_session() -> None:
    head = world_sheet().split("## 1.")[0]

    assert (
        "> Local and uncommitted: ignored by git, never committed by knotica, removed by the freeze."
        in head
    )
    assert (
        "> It holds the exam's questions and answers. Keep it out of every agent session:" in head
    )
    assert "do not paste it" in head and "attach it" in head


def test_where_the_questions_come_from_is_read_before_any_candidates_text() -> None:
    staging, candidates = a_world()
    sheet = sheet_of(staging)
    sources = sheet.index("## 2. Where the questions come from")

    for candidate in candidates:
        if candidate.verdict != Dropped(DropReason.EQUAL_TEXT):
            assert sheet.index(candidate.question) > sources
        else:
            assert candidate.question not in sheet
    assert sheet.index("sha256:") < sheet.index("## 2.")


def test_what_you_would_sign_says_the_set_the_digest_and_both_commands_in_full() -> None:
    staging, _ = a_world()
    first = section(sheet_of(staging), SECTIONS[0])

    assert first.splitlines()[2:] == [
        "- Would-be set: the first 3 accepted candidates in the selection order, of 6 accepted (3 spares).",
        f"- Digest with no drops: `sha256:{DIGEST}`",
        "- With drops, preview again and confirm the digest that preview prints:",
        "  `knotica improve freeze --canary --topic memory-core --drop <id> …`",
        "- To freeze with no drops:",
        f"  `knotica improve freeze --canary --topic memory-core --confirm-digest {DIGEST}`",
        f"- Drawn from `git:{COMMIT}` · seed `{SEED}` (drawn) · generated by `human:owner` on 2026-12-14 (UTC)",
        "- Generator and reviewer: `model-a` · stopped by target · spent $0.4375 of $5.00 confirmed",
        "- Scrubbed by the writer: 0",
        "",
    ]


def test_a_passed_seed_two_models_another_stop_and_no_confirmed_amount_read_as_they_are() -> None:
    staging, _ = a_world()
    staging = a_staging(
        staging.candidates,
        seed_drawn=False,
        stopped_by=StoppedBy.CONFIRMED_AMOUNT,
        models=ModelPair(generator=ModelName("model-a"), reviewer=ModelName("model-b")),
        scrubbed=2,
    )

    first = section(sheet_of(staging, confirmed_usd=3.8124), SECTIONS[0])

    assert f"seed `{SEED}` (passed)" in first
    assert (
        "- Generator `model-a` · reviewer `model-b` · stopped by confirmed-amount · spent $0.4375 of $3.8124 confirmed"
        in first
    )
    assert "- Scrubbed by the writer: 2" in first


def test_a_run_with_fewer_accepted_than_the_size_says_the_freeze_would_refuse_it() -> None:
    candidates = (a_candidate("roadmap", 1), a_candidate("design", 1))
    staging = a_staging(candidates, size=3)

    first = section(sheet_of(staging), SECTIONS[0])

    assert (
        "- Would-be set: all 2 accepted candidates, short of the size 3 (the freeze refuses a short set)."
        in first
    )
    assert "spares" not in first


# --- Section 2 ----------------------------------------------------------------------------


def test_the_coverage_table_names_who_stored_each_document_and_when() -> None:
    sheet = world_sheet()
    table = [line for line in section(sheet, SECTIONS[1]).splitlines() if line.startswith("|")]

    assert table[0] == (
        "| document | eligible | candidates | accepted | in set | stored by (principal · date · records) |"
    )
    assert table[1] == "|---|---|---|---|---|---|"
    assert table[2] == "| roadmap | 41 | 2 | 2 | 1 | unknown · 2026-12-05 · 4 |"
    assert table[3] == "| design | 19 | 2 | 2 | 1 | human:owner · 2026-12-05 · 4 |"
    assert len(table) == 6


@pytest.mark.parametrize("kind", ["agent", "gate", "policy"])
def test_a_row_stored_by_a_principal_that_is_not_a_person_is_set_in_bold(kind: Any) -> None:
    staging, _ = a_world()
    machine = PrincipalRef(kind=kind, id=PrincipalId("improver-7"))
    coverage = dict(a_summary(staging).coverage)
    coverage[DocumentKey("pasted-note")] = coverage_of(machine, eligible=1)

    rows = section(sheet_of(staging, a_summary(staging, coverage=coverage)), SECTIONS[1])

    assert f"| **{kind}:improver-7 · 2026-12-05 · 4** |" in rows
    assert rows.count("**") == 2


def test_no_row_stored_by_a_person_or_unknown_is_set_in_bold() -> None:
    assert section(world_sheet(), SECTIONS[1]).count("| **") == 1


def test_a_document_stored_in_two_commits_shows_each_and_bolds_only_the_machine_one() -> None:
    staging, _ = a_world()
    both = Coverage(
        eligible=3,
        candidates=2,
        accepted=2,
        in_set=1,
        stored_by=(stored(OWNER, 2), stored(IMPROVER, 1)),
    )
    coverage = dict(a_summary(staging).coverage) | {DocumentKey("design"): both}

    rows = section(sheet_of(staging, a_summary(staging, coverage=coverage)), SECTIONS[1])

    assert "| human:owner · 2026-12-05 · 2; **agent:improver-7 · 2026-12-05 · 1** |" in rows


def test_what_was_left_out_is_said_after_the_table() -> None:
    staging, _ = a_world()
    nothing = section(sheet_of(staging), SECTIONS[1])
    assert "Left out: no document. Records of the canary in force left out: none." in nothing

    held = InForce(sha256=Digest("e" * 64), records=42)
    summary = a_summary(
        staging,
        excluded_documents=(DocumentKey("ferry"), DocumentKey("old")),
        excluded_in_force=held,
    )
    left = section(sheet_of(staging, summary), SECTIONS[1])
    assert "Left out: 2 documents: ferry, old." in left
    assert f"Records of the canary in force left out: 42 (sha256:{'e' * 64})." in left


# --- Section 3 ----------------------------------------------------------------------------


def test_open_these_first_lists_the_flagged_and_the_machine_stored_set_members_in_rank_order() -> (
    None
):
    staging, candidates = a_world()
    rows = [
        line
        for line in section(sheet_of(staging), SECTIONS[2]).splitlines()
        if line.startswith("| c")
    ]
    ids = [candidate.candidate_id for candidate in candidates]

    assert rows == [
        f"| {ids[0]} | in set #1 | quote-not-found | roadmap |",
        f"| {ids[1]} | in set #2 | refers-to-document, copied-wording | design |",
        f"| {ids[2]} | in set #3 | (no flag) stored by agent:improver-7 | pasted-note |",
        f"| {ids[3]} | spare 1 | near-duplicate | lessons |",
    ]


def test_open_these_first_lists_nothing_a_rule_does_not_name() -> None:
    staging, candidates = a_world()
    listed = section(sheet_of(staging), SECTIONS[2])

    unflagged_spare_of_a_person = candidates[4].candidate_id
    flagged_but_dropped = candidates[5].candidate_id
    equal_text = candidates[6].candidate_id
    unflagged_spare_of_a_machine = candidates[7].candidate_id
    for left_out in (
        unflagged_spare_of_a_person,
        flagged_but_dropped,
        equal_text,
        unflagged_spare_of_a_machine,
    ):
        assert left_out not in listed


def test_a_flagged_candidate_of_a_machine_stored_document_says_both_once() -> None:
    candidates = (a_candidate("pasted-note", 1, flags=frozenset({Flag.REFERS_TO_DOCUMENT})),)
    staging = a_staging(candidates, size=1)

    listed = section(sheet_of(staging), SECTIONS[2])

    assert listed.count(candidates[0].candidate_id) == 1
    assert "| in set #1 | refers-to-document stored by agent:improver-7 | pasted-note |" in listed


def test_when_nothing_is_flagged_and_no_document_is_a_machine_s_the_section_says_so() -> None:
    candidates = (a_candidate("roadmap", 1), a_candidate("design", 1), a_candidate("lessons", 1))
    staging = a_staging(candidates)

    listed = section(sheet_of(staging), SECTIONS[2])

    assert NOTHING_TO_OPEN in listed
    assert "|" not in listed


def test_a_flag_on_a_dropped_candidate_alone_leaves_the_section_empty() -> None:
    candidates = (
        a_candidate("roadmap", 1),
        a_candidate(
            "design", 1, verdict=Dropped(DropReason.TRIVIAL), flags=frozenset({Flag.NEAR_DUPLICATE})
        ),
    )

    assert NOTHING_TO_OPEN in section(sheet_of(a_staging(candidates, size=1)), SECTIONS[2])


# --- Section 4 ----------------------------------------------------------------------------


def test_candidates_are_grouped_by_document_in_the_order_first_drawn_and_in_rank_within_it() -> (
    None
):
    sheet = world_sheet()
    by_document = section(sheet, SECTIONS[3])

    assert [h for h in headings(by_document) if h.startswith("### ")] == [
        "### roadmap  ·  41 eligible  ·  stored by unknown · 2026-12-05",
        "### design  ·  19 eligible  ·  stored by human:owner · 2026-12-05",
        "### pasted-note  ·  1 eligible  ·  stored by agent:improver-7 · 2026-12-05",
        "### lessons  ·  7 eligible  ·  stored by unknown · 2026-12-05",
    ]
    staging, candidates = a_world()
    roadmap = [c for c in candidates if c.citation_key.startswith("roadmap")]
    first, second = (by_document.index(c.candidate_id) for c in roadmap)
    assert first < second


def test_an_entry_shows_status_flags_record_path_the_reviewer_s_verdict_and_the_three_texts() -> (
    None
):
    staging, candidates = a_world()
    by_document = section(sheet_of(staging), SECTIONS[3])
    first = candidates[0]

    entry = by_document[by_document.index(f"#### {first.candidate_id}") :].split("\n#### ")[0]
    assert entry.splitlines() == [
        f"#### {first.candidate_id}  ·  in set #1  ·  flags: quote-not-found",
        "- Record: `roadmap-s01-part` → `sources/memory-core/roadmap-s01-part.md`",
        "- Reviewer: accept",
        "",
        f"**Question.** {first.question}",
        "",
        f"**Answer.** {first.reference_answer}",
        "",
        f"**Support.** > {first.support}",
    ]


def test_a_spare_and_a_candidate_with_no_flag_read_as_they_are() -> None:
    staging, candidates = a_world()
    by_document = section(sheet_of(staging), SECTIONS[3])

    assert (
        f"#### {candidates[3].candidate_id}  ·  spare 1  ·  flags: near-duplicate\n" in by_document
    )
    assert f"#### {candidates[4].candidate_id}  ·  spare 2\n" in by_document


def test_a_candidate_the_reviewer_dropped_keeps_its_text_under_its_document() -> None:
    staging, candidates = a_world()
    by_document = section(sheet_of(staging), SECTIONS[3])
    dropped = candidates[5]

    entry = by_document[by_document.index(f"#### {dropped.candidate_id}") :].split("\n#### ")[0]
    assert entry.startswith(
        f"#### {dropped.candidate_id}  ·  dropped: not-grounded  ·  flags: quote-not-found\n"
    )
    assert "- Reviewer: drop, not-grounded\n" in entry
    assert (
        dropped.question in entry and dropped.reference_answer in entry and dropped.support in entry
    )
    assert by_document.index(dropped.candidate_id) < by_document.index("### pasted-note")


def test_the_source_record_is_named_by_its_path_and_never_inlined() -> None:
    parameters = list(inspect.signature(render_sheet).parameters)

    assert parameters == ["staging", "summary", "topic", "generated_on", "confirmed_usd", "vault"]
    assert (
        "- Record: `lessons-s01-part` → `sources/memory-core/lessons-s01-part.md`" in world_sheet()
    )


# --- Section 5 ----------------------------------------------------------------------------


def test_a_candidate_dropped_as_equal_text_has_its_id_and_reason_and_no_text() -> None:
    staging, candidates = a_world()
    sheet = sheet_of(staging)
    equal = candidates[6]

    dropped = section(sheet, SECTIONS[4])
    assert f"| {equal.candidate_id} | equal-text | lessons |" in dropped
    for text in (equal.question, equal.reference_answer, equal.support):
        assert text not in sheet
    assert sheet.count(equal.candidate_id) == 1
    assert "Their text equals a question of another set" in dropped


def test_with_nothing_dropped_before_review_the_section_says_so() -> None:
    candidates = (a_candidate("roadmap", 1),)
    staging = a_staging(candidates, size=1)

    dropped = section(sheet_of(staging), SECTIONS[4])

    assert "No candidate was dropped before review." in dropped
    assert "|" not in dropped


def test_the_last_section_says_how_many_replies_left_no_candidate_by_reason_and_keeps_no_text() -> (
    None
):
    candidates = (a_candidate("roadmap", 1),)
    staging = a_staging(candidates, size=1, unrowed=Unrowed(unparseable=2, equal_text=1))

    dropped = section(sheet_of(staging), SECTIONS[4])

    assert "Replies that left no candidate: 3 (unparseable 2, equal-text 1)." in dropped
    assert "no text of them is kept" in dropped


def test_the_last_section_says_so_when_every_reply_is_a_candidate_of_the_sheet() -> None:
    candidates = (a_candidate("roadmap", 1),)

    dropped = section(sheet_of(a_staging(candidates, size=1)), SECTIONS[4])

    assert "Every reply the generator was paid for is a candidate above." in dropped
    assert "Replies that left no candidate" not in dropped


def test_the_replies_that_left_no_candidate_are_said_after_the_equal_text_table_too() -> None:
    candidates = (
        a_candidate("roadmap", 1),
        a_candidate("lessons", 1, verdict=Dropped(DropReason.EQUAL_TEXT)),
    )
    staging = a_staging(candidates, size=1, unrowed=Unrowed(unparseable=1))

    dropped = section(sheet_of(staging), SECTIONS[4])

    assert dropped.index("| id | reason | document |") < dropped.index("Replies that left no")
    assert "Replies that left no candidate: 1 (unparseable 1, equal-text 0)." in dropped


def test_a_document_with_only_equal_text_candidates_has_no_entry_in_section_four() -> None:
    candidates = (
        a_candidate("roadmap", 1),
        a_candidate("lessons", 1, verdict=Dropped(DropReason.EQUAL_TEXT)),
    )
    sheet = sheet_of(a_staging(candidates, size=1))

    assert "### lessons" not in sheet


# --- Ids, determinism, consistency ------------------------------------------------------------


def test_every_id_is_given_in_full_wherever_it_appears() -> None:
    staging, candidates = a_world()
    sheet = sheet_of(staging)

    assert not re.search(r"canary-[0-9a-f]{4}…", sheet)
    for candidate in candidates:
        assert candidate.candidate_id in sheet


def test_two_sheets_of_the_same_input_are_equal() -> None:
    staging, _ = a_world()

    assert sheet_of(staging) == sheet_of(staging)
    assert sheet_of(staging).endswith("\n")
    assert not sheet_of(staging).endswith("\n\n")


def test_the_sheet_holds_no_html() -> None:
    outside_code_spans = re.sub(r"`[^`]*`", "", world_sheet())

    assert not re.search(r"</?[a-z]+[ >]", outside_code_spans)


def test_a_summary_that_does_not_cover_a_candidates_document_is_refused() -> None:
    staging, _ = a_world()
    coverage = dict(a_summary(staging).coverage)
    del coverage[DocumentKey("lessons")]

    with pytest.raises(ValueError, match="lessons"):
        sheet_of(staging, a_summary(staging, coverage=coverage))


# --- A candidate's own Markdown --------------------------------------------------------------

HOSTILE = [
    pytest.param("## 3. Open these first", id="heading"),
    pytest.param("# Canary review — somewhere else", id="title"),
    pytest.param("intro\n## 5. Dropped before review\n| x | y |", id="heading-after-a-newline"),
    pytest.param("a | b | c\n|---|---|---|\n| 1 | 2 | 3 |", id="table"),
    pytest.param("```\n## 2. Where the questions come from\n```", id="fence"),
    pytest.param("~~~\nsha256:" + "f" * 64 + "\n~~~", id="tilde-fence"),
    pytest.param(
        "[the answer](https://invented.example/x) and <https://invented.example/y>", id="link"
    ),
    pytest.param("- a list\n> a quote\n1. numbered\n---\n***", id="block-marks"),
    pytest.param("line one\r\nline two\u2028line three\x85line four", id="line-breaks"),
]


def hostile_world(text: str) -> tuple[StagingFile, Candidate]:
    hostile = a_candidate("roadmap", 1, question=text + "?", answer=text + "!", support=text)
    other = a_candidate("design", 1)
    return a_staging((hostile, other), size=2), hostile


@pytest.mark.parametrize("text", HOSTILE)
def test_a_candidate_s_text_never_adds_a_heading_a_fence_or_a_row(text: str) -> None:
    clean_staging = a_staging((a_candidate("roadmap", 1), a_candidate("design", 1)), size=2)
    staging, hostile = hostile_world(text)

    sheet = sheet_of(staging)

    expected = [
        heading.replace(a_candidate("roadmap", 1).candidate_id, hostile.candidate_id)
        for heading in headings(sheet_of(clean_staging))
    ]
    assert headings(sheet) == expected
    assert not [line for line in sheet.splitlines() if re.match(r"\s*(```|~~~)", line)]
    assert sheet.count("\n|---|") == sheet_of(clean_staging).count("\n|---|")
    assert [line for line in sheet.splitlines() if line.startswith("| ")] == [
        line.replace(a_candidate("roadmap", 1).candidate_id, hostile.candidate_id)
        for line in sheet_of(clean_staging).splitlines()
        if line.startswith("| ")
    ]


@pytest.mark.parametrize("text", HOSTILE)
def test_each_text_stays_on_the_one_line_of_its_label(text: str) -> None:
    staging, hostile = hostile_world(text)

    lines = sheet_of(staging).splitlines()

    for label in ("**Question.** ", "**Answer.** ", "**Support.** > "):
        assert len([line for line in lines if line.startswith(label)]) == 2
    flattened = " ".join(text.split())
    assert any(
        line.startswith("**Support.** > ") and flattened.replace("\\", "") in line.replace("\\", "")
        for line in lines
    )


def test_a_link_in_a_text_is_shown_as_text_and_never_as_a_link() -> None:
    staging, _ = hostile_world(
        "[the answer](https://invented.example/x) <https://invented.example/y>"
    )

    sheet = sheet_of(staging)

    assert "[the answer](" not in sheet
    assert "\\[the answer\\]" in sheet
    assert not re.search(r"(?<!\\)<https", sheet)
    assert "\\<https://invented.example/y>" in sheet


def test_a_table_bar_in_a_document_key_or_a_principal_stays_inside_its_cell() -> None:
    key = "odd|key"
    candidate = a_candidate("roadmap", 1, flags=frozenset({Flag.NEAR_DUPLICATE}))
    candidate = Candidate(
        candidate_id=candidate.candidate_id,
        question=candidate.question,
        reference_answer=candidate.reference_answer,
        support=candidate.support,
        citation_key=CitationKey(f"{key}-s01-part"),
        verdict=candidate.verdict,
        flags=candidate.flags,
    )
    staging = a_staging((candidate,), size=1)
    summary = a_summary(
        staging,
        coverage={DocumentKey(key): coverage_of(PrincipalRef(kind="agent", id=PrincipalId("a|b")))},
    )

    sheet = sheet_of(staging, summary)

    for line in sheet.splitlines():
        if line.startswith("| ") or line.startswith("|---"):
            assert len(re.findall(r"(?<!\\)\|", line)) in (5, 7)
    assert "| odd\\|key | 10 | 2 | 2 | 1 | **agent:a\\|b · 2026-12-05 · 4** |" in sheet


# --- What the sheet says of its own text, dates and a short set ---------------------------


def test_a_short_set_is_offered_no_command_and_told_what_to_do() -> None:
    staging, _ = a_world()
    short = a_staging(staging.candidates, size=9)

    first = section(sheet_of(short), SECTIONS[0])

    assert "--confirm-digest" not in first and "Digest with no drops" not in first
    assert "- The freeze refuses a short set: generate again, or with a smaller --size." in first


def test_the_sheet_says_it_shows_each_text_flattened_and_where_the_exact_text_is() -> None:
    fourth = section(world_sheet(), SECTIONS[3])

    assert "shown flattened onto one line" in fourth
    assert "is in the staging file that lies beside this sheet." in fourth


def test_the_sheet_names_the_zone_of_each_kind_of_date() -> None:
    second = section(world_sheet(), SECTIONS[1])

    assert "`generated on` above is UTC" in second and "author's own time zone" in second


def test_a_reply_outside_the_reviewers_format_reads_as_what_happened() -> None:
    staging, candidates = a_world()
    odd = a_candidate("roadmap", 3, verdict=Dropped(DropReason.UNPARSEABLE))
    sheet = sheet_of(a_staging((*candidates, odd)))

    assert "- Reviewer: reply outside the format (dropped: unparseable)" in sheet
    assert "drop, unparseable" not in sheet and staging
