"""What a canary generation prints (``output.render``): the preview, the run and every refusal.

The wordings are the interface design's, asserted word for word with invented values: a
person compares two runs by eye, so alignment, decimals and the order of lines are held too.
The values a render takes hold no candidate's text, which the census of
``test_canary_output.py`` shows; here a failure whose message is a question is rendered and
the question is not found in the output.
"""

import ast
import dataclasses
import json
import re
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from knotica.cli.eval_repeats import _confirmable_usd
from knotica.evals.canary.output import (
    Ceilings,
    BranchName,
    Estimate,
    GenerationDone,
    GenerationPreview,
    LocalPath,
    Refused,
    RefusalReason,
    TopicName,
    refusal_for_failure,
    render,
    sheet_location,
)
from knotica.evals.canary.seal import (
    CandidateId,
    CommitSha,
    Digest,
    DocumentKey,
    DropReason,
    Flag,
    OtherSet,
    Seed,
    StoppedBy,
    UnloadableReason,
)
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

TOPIC = TopicName("memory-core")
SHA = CommitSha("6791b9e3" + "a1" * 16)
SHEET = LocalPath("/vault/memory-core/.knotica/canary/canary.review.md")
DIGEST = Digest("9f2c4b7e" + "5a1dc8e0" * 7)
SEED = Seed("5be0d1c49a7f4e0d8b2c63a1f09e7d44")
MODEL = ModelName("claude-sonnet-5")
SECRET = "which ferry sails from the north quay at dawn"

SRC = Path(__file__).resolve().parent.parent / "src" / "knotica"


def _id(head: str, tail: str) -> CandidateId:
    """A candidate id: ``canary-`` and sixteen hex digits, the head four and the tail two shown."""
    return CandidateId(f"canary-{head}{'0123456789'}{tail}")


def _preview(**changes: Any) -> GenerationPreview:
    fields: dict[str, Any] = {
        "topic": TOPIC,
        "corpus_ref": SHA,
        "ref_named": False,
        "size": 42,
        "target": 53,
        "seed_drawn": True,
        "excluded_documents": (),
        "eligible_records": 148,
        "eligible_documents": 11,
        "models": ModelPair(generator=MODEL, reviewer=MODEL),
        "ceilings": Ceilings(generator=1024, criteria_review=256, overlap_review=256),
        "estimate": Estimate(candidates_priced=106, usd=4.8123451, basis="ceiling"),
    }
    return GenerationPreview(**{**fields, **changes})


def _stored(kind: str, who: str | None, day: str, records: int) -> StoredBy:
    return StoredBy(
        principal=PrincipalRef(kind=kind, id=PrincipalId(who) if who else None),  # type: ignore[arg-type]
        date=date.fromisoformat(day),
        records=records,
    )


def _coverage(eligible: int, candidates: int, accepted: int, in_set: int, *stored: StoredBy):
    return Coverage(
        eligible=eligible,
        candidates=candidates,
        accepted=accepted,
        in_set=in_set,
        stored_by=tuple(stored),
    )


def _summary(**changes: Any) -> GenerationSummary:
    by_reason = {reason: 0 for reason in DropReason}
    by_reason.update(
        {
            DropReason.NOT_GROUNDED: 12,
            DropReason.NOT_STANDALONE: 7,
            DropReason.ANSWER_IN_QUESTION: 1,
            DropReason.LIVING_COUNT: 1,
            DropReason.TRIVIAL: 5,
            DropReason.OVERLAP: 3,
            DropReason.EQUAL_TEXT: 2,
        }
    )
    flags: dict[Flag, tuple[CandidateId, ...]] = {flag: () for flag in Flag}
    flags[Flag.QUOTE_NOT_FOUND] = (_id("1f0e", "a3"), _id("77c2", "09"))
    flags[Flag.REFERS_TO_DOCUMENT] = (_id("2b81", "4e"),)
    flags[Flag.COPIED_WORDING] = tuple(_id(f"{n:04x}", "d0") for n in range(0x03AA, 0x03AA + 9))
    flags[Flag.NEAR_DUPLICATE] = (_id("9c3d", "57"), _id("a018", "2f"), _id("c4e5", "b8"))
    fields: dict[str, Any] = {
        "principal": PrincipalRef(kind="human", id=PrincipalId("owner")),
        "corpus_ref": SHA,
        "seed": SEED,
        "seed_drawn": True,
        "size": 42,
        "candidates": 84,
        "accepted": 53,
        "dropped": 31,
        "by_reason": by_reason,
        "coverage": {
            DocumentKey("roadmap"): _coverage(
                41, 13, 10, 7, _stored("unknown", None, "2026-12-05", 41)
            ),
            DocumentKey("design"): _coverage(
                19, 10, 8, 6, _stored("unknown", None, "2026-12-05", 19)
            ),
            DocumentKey("lessons"): _coverage(
                15, 9, 6, 5, _stored("unknown", None, "2026-12-05", 15)
            ),
            DocumentKey("pasted-note"): _coverage(
                1, 1, 1, 1, _stored("agent", "improver-7", "2026-12-11", 1)
            ),
        },
        "excluded_documents": (),
        "excluded_in_force": None,
        "flags": flags,
        "models": ModelPair(generator=MODEL, reviewer=MODEL),
        "stopped_by": StoppedBy.TARGET,
        "spent_usd": 3.8124,
        "scrubbed": 0,
        "digest": DIGEST,
    }
    return GenerationSummary(**{**fields, **changes})


def _done(**changes: Any) -> GenerationDone:
    fields: dict[str, Any] = {
        "topic": TOPIC,
        "summary": _summary(),
        "sheet": SHEET,
        "confirmed_usd": 5.0,
    }
    return GenerationDone(**{**fields, **changes})


def _out(value: Any, *, as_json: bool = False) -> str:
    return render(value, as_json).stdout


def _err(value: Any, *, as_json: bool = False) -> str:
    return render(value, as_json).stderr


# --- The preview ------------------------------------------------------------------

PREVIEW = """\
knotica eval --canary --bootstrap    topic: memory-core    (preview)

  drawn from         git:6791b9e3  (the vault's head)
  size               42    stops once 53 are accepted (the size and a quarter, rounded up)
  seed               drawn at random when it runs
  left out           no document
  eligible           148 records in 11 documents
  models             generator claude-sonnet-5 · reviewer claude-sonnet-5 (the judge's)
  per call           at most 1024 output tokens to write, 256 to review; input bounded by its prompt
  estimated cost     $4.812346    (basis: ceiling: 106 candidates, 3 calls each, at their ceilings)

  Preview only: no model was called and nothing was written.
  To run it, repeat the command with --confirm-usd 4.812346 (or more).
  It writes two local files in the topic's canary folder, commits nothing and
  never spends past the amount you confirm."""


def test_the_preview_is_the_mockup_word_for_word() -> None:
    assert _out(_preview()) == PREVIEW


def test_a_preview_prints_everything_on_standard_output_and_nothing_on_standard_error() -> None:
    printed = render(_preview(), False)

    assert printed.stdout and printed.stderr == ""


def test_a_named_commit_is_said_to_be_named() -> None:
    rows = _out(_preview(corpus_ref=CommitSha("3bef923a" + "0" * 32), ref_named=True)).splitlines()

    assert rows[2] == "  drawn from         git:3bef923a  (--ref)"


def test_a_passed_seed_is_said_so_and_its_value_is_never_printed() -> None:
    printed = _out(_preview(seed_drawn=False))

    assert (
        "  seed               passed with --seed (it chooses which records are examined)" in printed
    )
    assert "drawn at random" not in printed


def test_documents_left_out_are_listed_by_key() -> None:
    two = _out(_preview(excluded_documents=(DocumentKey("lessons"), DocumentKey("design"))))
    one = _out(_preview(excluded_documents=(DocumentKey("lessons"),)))

    assert "  left out           2 documents: lessons, design" in two
    assert "  left out           1 document: lessons" in one


def test_one_record_in_one_document_reads_in_the_singular() -> None:
    printed = _out(_preview(eligible_records=1, eligible_documents=1))

    assert "  eligible           1 record in 1 document" in printed


def test_every_row_of_a_preview_starts_its_value_at_column_21() -> None:
    rows = _out(_preview()).splitlines()[2:10]

    assert all(row.startswith("  ") and row[21] != " " and row[19:21] == "  " for row in rows)


@pytest.mark.parametrize(
    "estimated",
    [4.8123451, 0.1, 1e-7, 2.0, 0.0000015, 12.3456789, 5.0000000001, 0.3, 1 / 3, 106 * 0.0453],
)
def test_the_amount_a_preview_asks_for_is_the_one_the_repeat_mode_would_ask_for(
    estimated: float,
) -> None:
    printed = _out(
        _preview(estimate=Estimate(candidates_priced=106, usd=estimated, basis="ceiling"))
    )
    asked = re.search(r"--confirm-usd (\S+) \(or more\)", printed)
    shown = re.search(r"estimated cost     \$(\S+) ", printed)

    assert asked is not None and shown is not None
    assert asked.group(1) == shown.group(1) == _confirmable_usd(estimated)
    assert float(asked.group(1)) >= estimated


def test_the_json_preview_is_the_object_of_the_contract() -> None:
    printed = _out(_preview(), as_json=True)

    assert json.loads(printed) == {
        "schema_version": 1,
        "preview": True,
        "topic": "memory-core",
        "corpus_ref": f"git:{SHA}",
        "size": 42,
        "target": 53,
        "seed_drawn": True,
        "excluded_documents": [],
        "eligible_records": 148,
        "eligible_documents": 11,
        "models": {"generator": "claude-sonnet-5", "reviewer": "claude-sonnet-5"},
        "max_output_tokens": {"generator": 1024, "criteria_review": 256, "overlap_review": 256},
        "candidates_priced": 106,
        "estimated_usd": 4.8123451,
        "estimate_basis": "ceiling",
    }
    assert list(json.loads(printed))[:3] == ["schema_version", "preview", "topic"]
    assert render(_preview(), True).stderr == ""


# --- The run ------------------------------------------------------------------------

RUN = """\
knotica eval --canary --bootstrap    topic: memory-core

  drawn from         git:6791b9e3
  run by             human:owner
  seed               5be0d1c49a7f4e0d8b2c63a1f09e7d44  (drawn)
  models             generator claude-sonnet-5 · reviewer claude-sonnet-5
  stopped by         target: 53 accepted    spent $3.8124 of $5.00

  candidates         84
  accepted           53    the first 42 in the selection order are the set; 11 are spares
  dropped            31    not-grounded 12 · not-standalone 7 · trivial 5 · overlap 3
                           equal-text 2 · answer-in-question 1 · living-count 1
                           unparseable 0 · person 0 · unreviewed 0
  scrubbed           0

  flags              quote-not-found     2   canary-1f0e…a3 canary-77c2…09
                     refers-to-document  1   canary-2b81…4e
                     answer-in-question  0
                     copied-wording      9   canary-03aa…d0 canary-03ab…d0 canary-03ac…d0 …(6 more in the sheet)
                     near-duplicate      3   canary-9c3d…57 canary-a018…2f canary-c4e5…b8

  coverage           document        eligible  candidates  accepted  in set   stored by
                     roadmap               41          13        10       7   unknown 2026-12-05 ×41
                     design                19          10         8       6   unknown 2026-12-05 ×19
                     lessons               15           9         6       5   unknown 2026-12-05 ×15
                     pasted-note            1           1         1       1   agent:improver-7 2026-12-11 ×1
  left out           no document · no record of the canary in force

  digest             sha256:9f2c4b7e5a1dc8e05a1dc8e05a1dc8e05a1dc8e05a1dc8e05a1dc8e05a1dc8e0  (changes with --drop)

  Next: spot-check  /vault/memory-core/.knotica/canary/canary.review.md
        then preview what you would sign:  knotica improve freeze --canary --topic memory-core"""


def test_the_run_is_the_mockup_word_for_word() -> None:
    assert _out(_done()) == RUN


def test_a_run_that_reached_its_target_says_nothing_on_standard_error() -> None:
    assert _err(_done()) == ""


def test_a_canary_that_could_not_be_read_is_said_on_standard_error_before_the_stop_and_not_on_standard_output() -> (
    None
):
    unread = _done(unreadable_canary=UnloadableReason.MANIFEST)
    stopped = _done(
        unreadable_canary=UnloadableReason.MANIFEST,
        summary=_summary(stopped_by=StoppedBy.RECORDS_EXHAUSTED),
    )

    assert _err(unread).count("\n") == 0 and "(manifest)" in _err(unread)
    assert _out(unread) == _out(_done())
    assert _err(stopped).splitlines() == [_err(unread), "Stopped: records-exhausted"]


def test_a_preview_says_on_standard_error_that_the_canary_in_force_was_not_read() -> None:
    unread = _preview(unreadable_canary=UnloadableReason.SEAL)

    assert "(seal)" in _err(unread) and _err(unread).count("\n") == 0
    assert _out(unread) == _out(_preview()) and _err(_preview()) == ""


def test_the_sheet_is_named_by_its_absolute_path_in_the_vault() -> None:
    assert (
        sheet_location(Path("/vault"), TOPIC)
        == "/vault/memory-core/.knotica/canary/canary.review.md"
    )


def test_the_table_shortens_a_candidate_id_and_the_json_keeps_it_whole() -> None:
    summary = _summary()
    table = _out(_done())
    full = [i for ids in summary.flags.values() for i in ids]

    assert not any(i in table for i in full)
    document = json.loads(_out(_done(), as_json=True))
    assert document["flags"]["quote-not-found"] == [
        str(i) for i in summary.flags[Flag.QUOTE_NOT_FOUND]
    ]
    assert document["flags"]["copied-wording"] == [
        str(i) for i in summary.flags[Flag.COPIED_WORDING]
    ]


def test_a_flag_row_shows_at_most_three_ids_and_counts_the_rest() -> None:
    row = next(r for r in _out(_done()).splitlines() if "copied-wording" in r)

    assert row.count("canary-") == 3 and row.endswith("…(6 more in the sheet)")


def test_a_count_of_two_digits_keeps_the_flag_rows_aligned() -> None:
    many = dataclasses.replace(
        _summary(),
        flags={
            **_summary().flags,
            Flag.COPIED_WORDING: tuple(_id(f"{n:04x}", "d0") for n in range(12)),
        },
    )
    rows = [r for r in _out(_done(summary=many)).splitlines() if "canary-" in r and "·" not in r]

    assert len({r.index("canary-") for r in rows}) == 1


def test_a_passed_seed_is_marked_passed_in_the_run() -> None:
    printed = _out(_done(summary=_summary(seed_drawn=False)))

    assert f"  seed               {SEED}  (passed)" in printed


def test_a_document_left_out_and_a_canary_in_force_are_named_in_the_left_out_row() -> None:
    summary = _summary(
        excluded_documents=(DocumentKey("lessons"), DocumentKey("design")),
        excluded_in_force=InForce(sha256=Digest("c" * 64), records=40),
    )

    assert (
        "  left out           2 documents: lessons, design · 40 records of the canary in force"
        in _out(_done(summary=summary))
    )


def test_a_document_with_two_storers_keeps_each_on_its_own_line_under_the_column() -> None:
    summary = _summary(
        coverage={
            DocumentKey("roadmap"): _coverage(
                3,
                2,
                2,
                2,
                _stored("unknown", None, "2026-12-05", 2),
                _stored("human", "owner", "2026-12-09", 1),
            )
        }
    )
    rows = _out(_done(summary=summary)).splitlines()
    first = next(i for i, r in enumerate(rows) if r.startswith("                     roadmap"))

    assert rows[first].endswith("unknown 2026-12-05 ×2")
    assert rows[first + 1].strip() == "human:owner 2026-12-09 ×1"
    assert rows[first + 1].index("human") == rows[first].index("unknown")


def test_the_confirmed_amount_has_at_least_two_decimals_and_the_spend_has_four() -> None:
    printed = _out(_done(confirmed_usd=4.812346, summary=_summary(spent_usd=0.5)))

    assert "spent $0.5000 of $4.812346" in printed
    assert "spent $1.2000 of $5.00" in _out(_done(summary=_summary(spent_usd=1.2)))
    assert "spent $1.2000 of $0.50" in _out(
        _done(confirmed_usd=0.5, summary=_summary(spent_usd=1.2))
    )


def test_every_row_of_a_run_starts_its_value_at_column_21() -> None:
    blocks = _out(_done()).split("\n\n")[1:-1]
    rows = [r for block in blocks for r in block.splitlines() if r[2:19].strip()]

    assert len(rows) >= 12
    assert all(r.startswith("  ") and r[21] != " " and r[19:21] == "  " for r in rows)


def test_a_run_stopped_by_the_amount_with_enough_accepted_says_the_freeze_can_still_take_the_size() -> (
    None
):
    summary = _summary(
        stopped_by=StoppedBy.CONFIRMED_AMOUNT, accepted=47, dropped=37, spent_usd=4.9711
    )
    printed = render(_done(summary=summary), False)
    rows = printed.stdout.splitlines()

    assert "  stopped by         confirmed-amount: 47 accepted    spent $4.9711 of $5.00" in rows
    at = rows.index("  stopped by         confirmed-amount: 47 accepted    spent $4.9711 of $5.00")
    assert (
        rows[at + 1] == " " * 21 + "47 accepted, at least the size: the freeze can still take 42."
    )
    assert printed.stderr == "Stopped: confirmed-amount"


@pytest.mark.parametrize("stopped", [StoppedBy.FAILED, StoppedBy.INTERRUPTED])
def test_a_run_cut_short_by_a_failure_or_an_interrupt_says_so_on_both_streams_and_prints_its_summary(
    stopped: StoppedBy,
) -> None:
    summary = _summary(stopped_by=stopped, accepted=39, dropped=0, spent_usd=3.8124)

    table = render(_done(summary=summary), False)
    document = render(_done(summary=summary), True)

    assert f"  stopped by         {stopped}: 39 accepted    spent $3.8124 of $5.00" in table.stdout
    assert table.stderr == document.stderr == f"Stopped: {stopped}"
    assert json.loads(document.stdout)["stopped_by"] == stopped.value


def test_a_run_stopped_short_of_the_size_prints_no_such_sentence() -> None:
    summary = _summary(stopped_by=StoppedBy.RECORDS_EXHAUSTED, accepted=39, dropped=45)
    printed = render(_done(summary=summary), False)

    assert "at least the size" not in printed.stdout
    assert (
        "  stopped by         records-exhausted: 39 accepted    spent $3.8124 of $5.00"
        in printed.stdout
    )
    assert printed.stderr == "Stopped: records-exhausted"
    assert "  accepted           39    fewer than the size 42" in printed.stdout


def test_the_json_run_is_the_summary_with_the_preview_flag_and_the_sheet() -> None:
    printed = render(_done(), True)
    document = json.loads(printed.stdout)

    assert printed.stderr == ""
    assert list(document) == [
        "schema_version",
        "preview",
        "principal",
        "corpus_ref",
        "seed",
        "seed_drawn",
        "size",
        "candidates",
        "accepted",
        "dropped",
        "by_reason",
        "coverage",
        "excluded_documents",
        "excluded_in_force",
        "flags",
        "models",
        "stopped_by",
        "spent_usd",
        "scrubbed",
        "digest",
        "sheet_path",
    ]
    assert document["schema_version"] == 1 and document["preview"] is False
    assert document["sheet_path"] == str(SHEET)
    assert document["principal"] == {"kind": "human", "id": "owner"}
    assert document["corpus_ref"] == f"git:{SHA}"
    assert document["digest"] == DIGEST and len(document["digest"]) == 64
    assert document["models"] == {"generator": "claude-sonnet-5", "reviewer": "claude-sonnet-5"}
    assert document["stopped_by"] == "target" and document["spent_usd"] == 3.8124


def test_the_json_run_names_every_reason_and_every_flag_with_zero() -> None:
    document = json.loads(_out(_done(), as_json=True))

    assert list(document["by_reason"]) == [reason.value for reason in DropReason]
    assert document["by_reason"]["person"] == 0 and document["by_reason"]["unparseable"] == 0
    assert list(document["flags"]) == [flag.value for flag in Flag]
    assert document["flags"]["answer-in-question"] == []


def test_the_json_coverage_and_who_stored_it() -> None:
    document = json.loads(_out(_done(), as_json=True))

    assert document["coverage"]["pasted-note"] == {
        "eligible": 1,
        "candidates": 1,
        "accepted": 1,
        "in_set": 1,
        "stored_by": [
            {"principal": {"kind": "agent", "id": "improver-7"}, "date": "2026-12-11", "records": 1}
        ],
    }
    unknown = document["coverage"]["roadmap"]["stored_by"][0]
    assert unknown["principal"] == {"kind": "unknown", "id": None}
    assert list(document["coverage"]) == ["roadmap", "design", "lessons", "pasted-note"]


def test_the_json_in_force_object_is_null_or_the_digest_and_the_count() -> None:
    held = InForce(sha256=Digest("c" * 64), records=40)

    assert json.loads(_out(_done(), as_json=True))["excluded_in_force"] is None
    assert json.loads(_out(_done(summary=_summary(excluded_in_force=held)), as_json=True))[
        "excluded_in_force"
    ] == {"sha256": "c" * 64, "records": 40}


def test_a_stopped_run_with_json_prints_one_object_and_the_stop_on_standard_error() -> None:
    printed = render(_done(summary=_summary(stopped_by=StoppedBy.CONFIRMED_AMOUNT)), True)

    assert json.loads(printed.stdout)["stopped_by"] == "confirmed-amount"
    assert printed.stderr == "Stopped: confirmed-amount"


def test_two_renders_of_one_value_are_equal() -> None:
    assert render(_done(), False) == render(_done(), False)
    assert render(_preview(), True) == render(_preview(), True)


# --- The refusals --------------------------------------------------------------------


@pytest.mark.parametrize("as_json", [False, True])
@pytest.mark.parametrize(
    "refusal",
    [
        Refused(reason=RefusalReason.BELOW_ESTIMATE, usd=(0.5, 4.8123451)),
        Refused(reason=RefusalReason.UNPRICED_MODEL, ids=(ModelName("claude-x"),)),
        Refused(reason=RefusalReason.FAILED),
    ],
)
def test_a_refusal_goes_to_standard_error_only_with_or_without_json(
    refusal: Refused, as_json: bool
) -> None:
    printed = render(refusal, as_json)

    assert printed.stdout == "" and printed.stderr.startswith("knotica: ")
    assert "\nTo fix: " in printed.stderr


def test_a_typed_amount_below_the_estimate_is_echoed_as_typed_with_the_estimate() -> None:
    refusal = Refused(reason=RefusalReason.BELOW_ESTIMATE, usd=(0.5, 4.8123451))

    assert _err(refusal) == (
        "knotica: --confirm-usd 0.5 is below the estimated cost $4.812346; nothing was called.\n"
        "To fix: run without --confirm-usd to see the preview, "
        "then confirm at least its estimate."
    )


@pytest.mark.parametrize(
    ("typed", "echoed"), [(3.0, "3"), (0.25, "0.25"), (0.000001, "0.000001"), (12.5, "12.5")]
)
def test_the_amount_typed_is_echoed_without_a_decimal_it_did_not_have(
    typed: float, echoed: str
) -> None:
    refusal = Refused(reason=RefusalReason.BELOW_ESTIMATE, usd=(typed, 20.0))

    assert f"--confirm-usd {echoed} is below the estimated cost $20.000000;" in _err(refusal)


def test_a_model_without_a_price_is_named() -> None:
    refusal = Refused(reason=RefusalReason.UNPRICED_MODEL, ids=(ModelName("claude-x"),))

    assert _err(refusal) == (
        "knotica: model claude-x is not in the price table, so the act cannot be priced; "
        "nothing was called.\n"
        "To fix: set [models] judge (a generation) or judge and worker (a look) in knotica's "
        "config.toml to models the price table lists, or remove the key to use the default; "
        "the price table is in knotica's source, evals/harness/accounting.py."
    )


def test_a_document_key_that_names_no_document_is_named_with_the_topic_and_the_commit() -> None:
    refusal = Refused(
        reason=RefusalReason.UNKNOWN_DOCUMENT,
        topic=TOPIC,
        ids=(SHA, DocumentKey("roadmapp")),
    )

    assert _err(refusal) == (
        "knotica: --exclude-document names no document of memory-core at git:6791b9e3: roadmapp.\n"
        "To fix: nothing was called; name only documents of the topic that exist at that "
        "commit, or leave --exclude-document out."
    )
    several = dataclasses.replace(refusal, ids=(SHA, DocumentKey("a"), DocumentKey("b")))
    assert "at git:6791b9e3: a, b." in _err(several)


def test_a_commit_off_the_default_branchs_line_is_refused_by_its_short_id() -> None:
    refusal = Refused(
        reason=RefusalReason.COMMIT_OFF_LINE,
        ids=(CommitSha("3bef923" + "0" * 33), BranchName("main")),
    )

    assert _err(refusal) == (
        "knotica: commit 3bef923 is not on the default branch's line (reached only through a "
        "merge's second parent, or not at all); a canary act evaluates only commits the "
        "default branch has stood at.\n"
        "To fix: name a commit on main's first-parent line with --ref."
    )


def test_a_branch_that_is_not_the_default_is_refused_with_both_names() -> None:
    refusal = Refused(
        reason=RefusalReason.BRANCH_NOT_DEFAULT, ids=(BranchName("wip/x"), BranchName("main"))
    )

    assert _err(refusal) == (
        "knotica: the vault has branch wip/x checked out, not its default branch main; "
        "a canary act runs on the default branch only.\n"
        "To fix: check out main in the vault."
    )


@pytest.mark.parametrize(
    ("reason", "words"),
    [
        (UnloadableReason.MANIFEST, "its manifest cannot be read as a canary's"),
        (UnloadableReason.SEAL, "the set is not the one its manifest was sealed over"),
    ],
)
def test_a_canary_in_force_that_cannot_be_loaded_gives_its_reason_in_words(
    reason: UnloadableReason, words: str
) -> None:
    refusal = Refused(reason=RefusalReason.CANARY_UNLOADABLE, topic=TOPIC, unloadable=reason)

    assert _err(refusal).splitlines()[0] == (
        f"knotica: the canary of topic memory-core cannot be loaded ({reason.value}): {words}."
    )
    assert "\nTo fix: " in _err(refusal)


@pytest.mark.parametrize(
    ("other", "count", "words"),
    [
        (OtherSet.GOLDEN, 2, "2 of its questions equal a golden question"),
        (OtherSet.TRAINSET, 1, "1 of its questions equals a trainset question"),
        (OtherSet.ITSELF, 3, "3 of its questions repeat one another"),
    ],
)
def test_an_equal_text_canary_names_the_set_and_the_count_and_no_question(
    other: OtherSet, count: int, words: str
) -> None:
    refusal = Refused(
        reason=RefusalReason.CANARY_UNLOADABLE,
        topic=TOPIC,
        unloadable=UnloadableReason.EQUAL_TEXT,
        other_set=other,
        counts=(count,),
    )

    assert _err(refusal).splitlines()[0] == (
        f"knotica: the canary of topic memory-core cannot be loaded (equal-text): {words}."
    )


def test_a_failure_is_refused_without_its_text() -> None:
    printed = render(refusal_for_failure(ValueError(SECRET)), False)

    assert printed.stdout == "" and SECRET not in printed.stderr
    assert printed.stderr.startswith("knotica: ") and "\nTo fix: " in printed.stderr


def test_an_interruption_is_refused_in_its_own_words() -> None:
    interrupted = render(refusal_for_failure(KeyboardInterrupt()), False).stderr
    failed = render(refusal_for_failure(RuntimeError(SECRET)), False).stderr

    assert interrupted != failed and "interrupted" in interrupted


@pytest.mark.parametrize(
    "refusal",
    [
        Refused(reason=RefusalReason.BELOW_ESTIMATE, usd=(0.5, 4.8)),
        Refused(reason=RefusalReason.UNKNOWN_DOCUMENT, topic=TOPIC, ids=(SHA, DocumentKey("k"))),
        Refused(
            reason=RefusalReason.CANARY_UNLOADABLE, topic=TOPIC, unloadable=UnloadableReason.SEAL
        ),
    ],
)
def test_a_refusal_prints_nothing_but_what_its_values_name(refusal: Refused) -> None:
    assert SECRET not in _err(refusal)


# --- The modules -----------------------------------------------------------------------


def test_tables_is_imported_by_the_renderer_and_the_refusals_alone() -> None:
    importers = []
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = (
                [node.module or "", *[f"{node.module}.{a.name}" for a in node.names]]
                if isinstance(node, ast.ImportFrom)
                else [a.name for a in node.names]
                if isinstance(node, ast.Import)
                else []
            )
            if any(name.endswith("canary.tables") for name in names):
                importers.append(path.name)

    assert sorted(set(importers)) == ["look_tables.py", "output.py", "refusals.py"]


@pytest.mark.parametrize(("name", "limit"), [("output.py", 450), ("tables.py", 455)])
def test_neither_module_passes_its_line_limit(name: str, limit: int) -> None:
    lines = (SRC / "evals" / "canary" / name).read_text(encoding="utf-8").count("\n")

    assert lines <= limit


def test_a_generation_run_names_the_vault_as_its_preview_does() -> None:
    from knotica.evals.canary.output import LocalPath, VaultName, VaultRef

    named = VaultRef(name=VaultName("main"), path=LocalPath("/v/main"), chosen_by="default")
    shown = "main  /v/main  (the configuration's default; --vault names another)" in _out(
        _done(vault=named)
    )

    assert shown and json.loads(_out(_done(vault=named), as_json=True))["vault"] == {
        "name": "main",
        "path": "/v/main",
        "chosen_by": "default",
    }
    assert "vault" not in json.loads(_out(_done(), as_json=True))
