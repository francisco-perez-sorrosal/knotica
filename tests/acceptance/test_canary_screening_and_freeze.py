"""Acceptance: how a canary's candidates are written, screened, summarised and frozen.

Generation shows the generator one stored record at a time, drops a candidate whose text
equals another set's question before any review, flags candidates by mechanical checks,
and asks a reviewer that sees only the candidate and what the specification lists. Nothing
is committed until a person, reading a summary that carries no question text, freezes the
set by the digest of what will be stored. These scenarios run generation against a stand-in
that records what every call was shown, then read the summary, the local files and the
vault's history from the outside.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drivers.canary_acts import (
    GENEROUS_USD,
    freeze,
    generate,
    generated,
    misuse_naming,
    printed,
)
from drivers.canary_corpus import EVERY_RECORD, LEDGER, MEMO, PAGE_MARKER, SEED, commit_corpus
from drivers.canary_models import (
    CRITERIA,
    GARBLED,
    GENERATOR,
    OVERLAP,
    CanaryAuthor,
    Candidate,
    Verdict,
)
from drivers.canary_sets import (
    CANARY_FILE,
    CANARY_FOLDER,
    CANARY_MANIFEST,
    REVIEW_SHEET,
    STAGING_FILE,
    at_head,
    canary_id,
    everything_text,
    head,
    is_ignored,
    json_at_head,
    normalised,
    question_digest,
    tree_ids,
)
from drivers.entry_points import Declaration
from drivers.evaluations import (
    LOOP_STATE_FILE,
    METRICS_FILE,
    command_text,
    golden_questions,
    seed_golden_set,
)
from drivers.scripted_models import JUDGE_MODEL
from drivers.vault_history import every_commit, principal_trailers
from support.vault import run_git

TARGET = LEDGER[0]


@pytest.fixture
def golden(vault_config: Path, template_vault: Path) -> list[str]:
    commit_corpus(template_vault)
    questions = golden_questions()
    seed_golden_set(template_vault, questions)
    return questions


def _walk(author: CanaryAuthor, *flags: str) -> dict:
    run = generate(author, "--seed", SEED, "--size", "40", *flags, confirm_usd=GENEROUS_USD)
    return printed(run)


def _with(candidate: Candidate, **verdicts: Verdict) -> CanaryAuthor:
    return CanaryAuthor(
        EVERY_RECORD,
        candidates={TARGET.key: candidate},
        criteria_verdicts={TARGET.key: verdicts["criteria"]} if "criteria" in verdicts else {},
        overlap_verdicts={TARGET.key: verdicts["overlap"]} if "overlap" in verdicts else {},
    )


# ---------------------------------------------------------------------------
# What the generator and the reviewer are shown
# ---------------------------------------------------------------------------


def test_the_generator_is_shown_one_record_and_no_page_golden_question_or_other_candidate(
    golden: list[str],
) -> None:
    author = CanaryAuthor(EVERY_RECORD)

    _walk(author)

    calls = author.of_kind(GENERATOR)
    others = author.written_questions()
    leaked = [
        call.subject
        for call in calls
        if PAGE_MARKER in call.text
        or any(question in call.text for question in golden)
        or any(question in call.text for question in others)
    ]
    assert calls and leaked == []


def test_the_criteria_review_is_shown_the_candidate_and_its_record_and_the_overlap_review_the_other_sets(
    golden: list[str],
) -> None:
    author = CanaryAuthor(EVERY_RECORD)

    _walk(author)

    criteria = {call.subject: call.text for call in author.of_kind(CRITERIA)}
    overlap = {call.subject: call.text for call in author.of_kind(OVERLAP)}
    record = TARGET.tag
    assert record in criteria[TARGET.key] and PAGE_MARKER not in criteria[TARGET.key]
    assert not any(question in criteria[TARGET.key] for question in golden)
    assert all(question in overlap[TARGET.key] for question in golden)
    assert record not in overlap[TARGET.key]


def test_a_reviewer_answer_outside_the_closed_set_drops_the_candidate_as_unparseable(
    golden: list[str],
) -> None:
    author = _with(
        Candidate("Which zqgarble value applies?", "The zqg value.", TARGET.quote),
        criteria=Verdict(GARBLED),
    )

    summary = _walk(author)

    assert summary["by_reason"].get("unparseable") == 1, summary["by_reason"]


def test_the_generator_and_the_reviewer_use_the_judges_model(golden: list[str]) -> None:
    author = CanaryAuthor(EVERY_RECORD)

    _walk(author)

    assert {call.snapshot for call in author.calls} == {JUDGE_MODEL}


def test_a_candidate_equal_to_a_golden_question_up_to_case_and_punctuation_is_dropped_before_any_review(
    golden: list[str],
) -> None:
    echo = golden[0].upper().replace("?", " !!")
    author = _with(Candidate(echo, "Some zqecho answer.", TARGET.quote))

    summary = _walk(author)

    reviewed = [call.subject for call in author.calls if call.kind in (CRITERIA, OVERLAP)]
    assert TARGET.key not in reviewed
    assert summary["by_reason"].get("equal-text") == 1, summary["by_reason"]


# ---------------------------------------------------------------------------
# The deterministic checks
# ---------------------------------------------------------------------------

_RUN = " ".join([TARGET.tag, *(f"fact{index}" for index in range(1, 8))])

FLAGGED = [
    pytest.param(
        Candidate("Which zqqnf value applies?", "The zqqnf value.", "zqnowhere in this record"),
        "quote-not-found",
        id="quote-not-found",
    ),
    pytest.param(
        Candidate("Which zqrtd value does the document give?", "The zqrtd value.", TARGET.quote),
        "refers-to-document",
        id="refers-to-document",
    ),
    pytest.param(
        Candidate("Is the zqaiq blue value the answer here?", "the zqaiq blue value", TARGET.quote),
        "answer-in-question",
        id="answer-in-question",
    ),
    pytest.param(
        Candidate(f"Does {_RUN} hold?", "Yes, zqcopied.", TARGET.quote),
        "copied-wording",
        id="copied-wording",
    ),
    pytest.param(
        Candidate(
            "What does the wiki say about workflow memory, case 0 zqnear?",
            "The zqnear value.",
            TARGET.quote,
        ),
        "near-duplicate",
        id="near-duplicate",
    ),
]


@pytest.mark.parametrize(("candidate", "flag"), FLAGGED)
def test_each_check_flags_the_candidate_by_id_and_never_drops_it(
    candidate: Candidate, flag: str, golden: list[str]
) -> None:
    summary = _walk(_with(candidate))

    flagged = summary["flags"].get(flag, [])
    assert canary_id(candidate.question, candidate.reference_answer) in flagged, summary["flags"]
    assert summary["accepted"] == summary["candidates"], summary


# ---------------------------------------------------------------------------
# The local files and the summary
# ---------------------------------------------------------------------------


def test_generation_writes_only_its_two_local_files_ignored_by_git_and_commits_nothing(
    golden: list[str], template_vault: Path
) -> None:
    before = every_commit(template_vault)

    _walk(CanaryAuthor(EVERY_RECORD))
    run_git(template_vault, "add", "-A")
    run_git(template_vault, "commit", "-q", "--allow-empty", "-m", "commit everything by hand")

    assert len(every_commit(template_vault) - before) == 1, "generation itself committed"
    assert (template_vault / STAGING_FILE).is_file() and (template_vault / REVIEW_SHEET).is_file()
    assert is_ignored(template_vault, STAGING_FILE) and is_ignored(template_vault, REVIEW_SHEET)
    assert tree_ids(template_vault, CANARY_FOLDER) == ""


SUMMARY_FIELDS = {
    "principal", "corpus_ref", "seed", "seed_drawn", "size", "candidates", "accepted",
    "dropped", "by_reason", "coverage", "excluded_documents", "excluded_in_force", "flags",
    "scrubbed", "digest", "stopped_by", "spent_usd", "models",
}  # fmt: skip


def test_the_summary_holds_its_fields_and_no_question_answer_or_quote(golden: list[str]) -> None:
    author = CanaryAuthor(EVERY_RECORD)
    run = generate(author, "--seed", SEED, "--size", "40", confirm_usd=GENEROUS_USD)

    preview = freeze()

    texts = [
        text
        for key in author.generator_order()
        for text in vars(author.candidate_for(key)).values()
    ]
    printed_text = everything_text(run.stdout, run.stderr, preview.stdout, preview.stderr)
    assert SUMMARY_FIELDS <= set(printed(preview)), sorted(printed(preview))
    assert [text for text in texts if text in printed_text] == []


def test_the_summary_shows_who_stored_each_document_and_unknown_for_a_commit_without_trailers(
    golden: list[str], template_vault: Path
) -> None:
    from drivers.canary_sets import Record, commit_records

    declared = Record("declaredsource")
    commit_records(
        template_vault,
        [declared],
        "store a declared source",
        [("Knotica-Principal-Kind", "agent"), ("Knotica-Principal-Id", "improver-7"),
         ("Knotica-Surface", "mcp"), ("Knotica-Operation", "store-source")],
    )  # fmt: skip

    summary = _walk(CanaryAuthor([*EVERY_RECORD, declared]))

    coverage = summary["coverage"]
    assert "agent" in everything_text(coverage["declaredsource"]["stored_by"])
    assert "improver-7" in everything_text(coverage["declaredsource"]["stored_by"])
    assert "unknown" in everything_text(coverage[MEMO.key]["stored_by"])


def test_dropping_an_id_of_the_would_be_set_changes_the_digest_and_any_other_only_the_counts(
    golden: list[str],
) -> None:
    author = CanaryAuthor(EVERY_RECORD)
    generate(author, "--seed", SEED, "--size", "2", confirm_usd=GENEROUS_USD)
    order = [author.candidate_for(key) for key in author.generator_order()]
    in_set, beyond = order[0], order[-1]

    plain = printed(freeze())
    without_member = printed(freeze("--drop", canary_id(in_set.question, in_set.reference_answer)))
    without_spare = printed(freeze("--drop", canary_id(beyond.question, beyond.reference_answer)))

    assert without_member["digest"] != plain["digest"]
    assert without_spare["digest"] == plain["digest"]
    assert without_spare["by_reason"].get("person") == 1


def test_a_drop_naming_no_candidate_exits_2(golden: list[str]) -> None:
    generate(CanaryAuthor(EVERY_RECORD), "--seed", SEED, "--size", "1", confirm_usd=GENEROUS_USD)

    run = freeze("--drop", "canary-0000000000000000")

    assert misuse_naming(run, "canary-0000000000000000"), command_text(run)


# ---------------------------------------------------------------------------
# The freeze
# ---------------------------------------------------------------------------


def test_the_freeze_commits_only_the_two_frozen_files_sealed_by_the_digest_the_person_signed(
    golden: list[str], template_vault: Path
) -> None:
    author = CanaryAuthor(EVERY_RECORD)
    generated(author, "--seed", SEED, "--size", "2")
    digest = str(printed(freeze())["digest"])
    before = head(template_vault)

    done = freeze(confirm_digest=digest)

    commit = head(template_vault)
    changed = run_git(template_vault, "diff", "--name-only", before, commit).split()
    manifest = json_at_head(template_vault, CANARY_MANIFEST)
    assert done.exit_code == 0, command_text(done)
    assert sorted(changed) == sorted([CANARY_FILE, CANARY_MANIFEST, "log.md"]) or sorted(
        changed
    ) == sorted([CANARY_FILE, CANARY_MANIFEST])
    assert dict(principal_trailers(template_vault, commit))["Knotica-Operation"] == "canary-freeze"
    assert (manifest["sha256"], manifest["split"], manifest["size"]) == (digest, "canary", 2)
    assert not (template_vault / STAGING_FILE).exists()
    assert not (template_vault / REVIEW_SHEET).exists()


def test_a_frozen_question_carries_its_id_and_digest_from_its_text_and_one_question_per_record(
    golden: list[str], template_vault: Path
) -> None:
    import json

    author = CanaryAuthor(EVERY_RECORD)
    generated(author, "--seed", SEED, "--size", "2")
    freeze(confirm_digest=str(printed(freeze())["digest"]))

    lines = [json.loads(line) for line in (at_head(template_vault, CANARY_FILE) or "").splitlines()]
    manifest = json_at_head(template_vault, CANARY_MANIFEST)
    assert [sorted(line) for line in lines] == [
        ["citation_key", "id", "question", "reference_answer", "support"]
    ] * 2
    assert [line["id"] for line in lines] == [
        canary_id(line["question"], line["reference_answer"]) for line in lines
    ]
    assert manifest["question_digests"] == sorted(
        question_digest(line["question"]) for line in lines
    )
    assert len({line["citation_key"] for line in lines}) == 2
    assert normalised(lines[0]["question"]) != normalised(lines[1]["question"])


def test_a_freeze_whose_digest_differs_exits_1_naming_both_and_writes_nothing(
    golden: list[str], template_vault: Path
) -> None:
    generated(CanaryAuthor(EVERY_RECORD), "--seed", SEED, "--size", "2")
    signed = str(printed(freeze())["digest"])
    before = every_commit(template_vault)

    run = freeze(confirm_digest="0" * 64)

    assert run.exit_code == 1, command_text(run)
    assert signed in run.stdout + run.stderr
    assert every_commit(template_vault) == before


def test_a_second_run_after_a_freeze_that_stopped_before_removing_its_files_only_removes_them(
    golden: list[str], template_vault: Path
) -> None:
    generated(CanaryAuthor(EVERY_RECORD), "--seed", SEED, "--size", "2")
    digest = str(printed(freeze())["digest"])
    staged = (template_vault / STAGING_FILE).read_bytes()
    freeze(confirm_digest=digest)
    (template_vault / STAGING_FILE).write_bytes(staged)
    before = every_commit(template_vault)

    again = freeze(confirm_digest=digest)

    assert again.exit_code == 0, command_text(again)
    assert every_commit(template_vault) == before
    assert not (template_vault / STAGING_FILE).exists()


def test_the_freeze_touches_no_metrics_line_loop_state_band_or_golden_file(
    golden: list[str], template_vault: Path
) -> None:
    generated(CanaryAuthor(EVERY_RECORD), "--seed", SEED, "--size", "2")
    watched = [METRICS_FILE, LOOP_STATE_FILE, "agentic-systems/.knotica/datasets"]
    before = [tree_ids(template_vault, path) for path in watched]

    freeze(confirm_digest=str(printed(freeze())["digest"]))

    assert [tree_ids(template_vault, path) for path in watched] == before


def test_the_freeze_is_refused_on_a_branch_that_is_not_the_default_branch(
    golden: list[str], template_vault: Path
) -> None:
    generated(CanaryAuthor(EVERY_RECORD), "--seed", SEED, "--size", "2")
    digest = str(printed(freeze())["digest"])
    run_git(template_vault, "checkout", "-q", "-b", "elsewhere")
    before = every_commit(template_vault)

    run = freeze(confirm_digest=digest)

    assert run.exit_code == 1, command_text(run)
    assert every_commit(template_vault) == before


@pytest.mark.parametrize("kind", ["agent", "gate", "policy"])
def test_the_freeze_and_its_preview_are_refused_to_a_principal_that_is_not_a_person(
    kind: str, golden: list[str], template_vault: Path
) -> None:
    generated(CanaryAuthor(EVERY_RECORD), "--seed", SEED, "--size", "2")
    digest = str(printed(freeze())["digest"])
    before = every_commit(template_vault)
    declaration = Declaration(kind, f"{kind}-1")

    preview = freeze(declaration=declaration)
    done = freeze(confirm_digest=digest, declaration=declaration)

    assert (preview.exit_code, done.exit_code) == (6, 6), command_text(done)
    assert every_commit(template_vault) == before
