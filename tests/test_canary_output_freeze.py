"""What a canary freeze prints (``output.render``): its preview, its run, its rerun and its refusals.

The wordings are the interface design's, asserted word for word with invented values. The
preview prints the exact command that freezes what it shows, so the command is parsed back
the way a shell would read it. Nothing a freeze prints can carry a question: the values hold
none (the census of ``test_canary_output.py`` is run over them here too) and a hostile
failure message is rendered and not found.
"""

import json
import re
import shlex
from datetime import date
from typing import Any

import pytest
from test_canary_output import bare_fields
from test_canary_output_generation import (
    DIGEST,
    RUN,
    SECRET,
    TOPIC,
    _done,
    _err,
    _id,
    _out,
    _summary,
)

from knotica.evals.canary.output import (
    FreezeFinished,
    FreezePreview,
    Frozen,
    FrozenManifest,
    LocalFile,
    Refused,
    RefusalReason,
    refusal_for_failure,
    render,
)
from knotica.evals.canary.seal import CandidateId, CommitSha, Digest, DropReason, OtherSet
from knotica.evals.canary.summary import GenerationSummary

OLD_DIGEST = Digest("1f3a" + "07c9" * 15)
DROP = CandidateId("canary-77c2d4e8a1b3f009")
COMMIT = CommitSha("4c1e9a07" + "b3" * 16)
LOCAL_FILES = (LocalFile.STAGING, LocalFile.SHEET)


def _signed(**changes: Any) -> GenerationSummary:
    """The run's summary after a person dropped one candidate."""
    by_reason = {reason: 0 for reason in DropReason}
    by_reason.update(_summary().by_reason)
    by_reason[DropReason.PERSON] = 1
    fields: dict[str, Any] = {"by_reason": by_reason, "dropped": 32}
    return _summary(**{**fields, **changes})


def _preview(*drops: CandidateId, **changes: Any) -> FreezePreview:
    fields: dict[str, Any] = {"topic": TOPIC, "summary": _signed(), "drops": tuple(drops)}
    return FreezePreview(**{**fields, **changes})


def _manifest(**changes: Any) -> FrozenManifest:
    fields: dict[str, Any] = {
        "sha256": DIGEST,
        "version": date(2026, 12, 14),
        "source": "canary-generation",
        "split": "canary",
        "size": 42,
    }
    return FrozenManifest(**{**fields, **changes})


def _frozen(**changes: Any) -> Frozen:
    fields: dict[str, Any] = {
        "topic": TOPIC,
        "n_frozen": 42,
        "commit": COMMIT,
        "manifest": _manifest(),
        "replaced_sha256": None,
        "removed": LOCAL_FILES,
    }
    return Frozen(**{**fields, **changes})


def _finished(**changes: Any) -> FreezeFinished:
    fields: dict[str, Any] = {
        "topic": TOPIC,
        "manifest": _manifest(),
        "removed": LOCAL_FILES,
    }
    return FreezeFinished(**{**fields, **changes})


# --- The preview -------------------------------------------------------------------

PREVIEW_HEAD = """\
knotica freeze --canary    topic: memory-core    (preview)

  drawn from         git:6791b9e3
  run by             human:owner
  seed               5be0d1c49a7f4e0d8b2c63a1f09e7d44  (drawn)
  models             generator claude-sonnet-5 · reviewer claude-sonnet-5
  stopped by         target    spent $3.8124

  candidates         84
  accepted           53    the first 42 in the selection order are the set; 11 are spares
  dropped            32    not-grounded 12 · not-standalone 7 · trivial 5 · overlap 3
                           equal-text 2 · answer-in-question 1 · living-count 1
                           person 1 · unparseable 0 · unreviewed 0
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
"""

PREVIEW_TAIL = f"""\

  would-be set       42 of 53 accepted, in the selection order; 1 dropped by you (person)
  digest             sha256:{DIGEST}  (all 64 digits, unbroken)
                     the sha256 the frozen set's manifest will carry

  Preview only: nothing was written.
  To freeze exactly this set:
    knotica improve freeze --canary --topic memory-core --confirm-digest {DIGEST} --drop {DROP}"""


def test_the_preview_is_the_mockup_word_for_word() -> None:
    assert _out(_preview(DROP)) == PREVIEW_HEAD + PREVIEW_TAIL


def test_a_preview_prints_on_standard_output_alone() -> None:
    printed = render(_preview(DROP), False)

    assert printed.stdout and printed.stderr == ""


def _summary_body(table: str) -> list[str]:
    """The rows from ``candidates`` to ``left out``: the counts, the flags and the coverage."""
    lines = table.splitlines()
    first = lines.index("  candidates         84")
    last = next(at for at, line in enumerate(lines) if line.startswith("  left out "))
    return lines[first : last + 1]


def test_the_preview_shows_the_body_of_the_runs_summary_unchanged() -> None:
    assert _summary_body(_out(_preview(summary=_summary()))) == _summary_body(RUN)


def test_a_preview_without_a_drop_says_none_was_dropped_and_prints_no_drop_flag() -> None:
    printed = _out(_preview(summary=_summary()))

    assert "42 of 53 accepted, in the selection order; 0 dropped by you (person)" in printed
    assert "--drop" not in printed.splitlines()[-1]
    assert printed.splitlines()[-1] == (
        f"    knotica improve freeze --canary --topic memory-core --confirm-digest {DIGEST}"
    )


def test_fewer_accepted_than_the_size_counts_the_would_be_set_by_what_is_accepted() -> None:
    printed = _out(_preview(summary=_summary(accepted=39)))

    assert "  would-be set       39 of 39 accepted, in the selection order;" in printed


def test_the_digest_is_whole_and_unbroken_on_its_own_row() -> None:
    lines = _out(_preview(DROP)).splitlines()
    at = lines.index(f"  digest             sha256:{DIGEST}  (all 64 digits, unbroken)")

    assert re.fullmatch(r"[0-9a-f]{64}", DIGEST)
    assert lines[at + 1] == "                     the sha256 the frozen set's manifest will carry"


def _command(printed: str) -> list[str]:
    return shlex.split(printed.splitlines()[-1])


def test_the_command_line_is_one_a_person_can_paste() -> None:
    other = _id("0b0b", "11")
    printed = _out(_preview(DROP, other))

    assert _command(printed) == [
        "knotica",
        "improve",
        "freeze",
        "--canary",
        "--topic",
        "memory-core",
        "--confirm-digest",
        DIGEST,
        "--drop",
        DROP,
        "--drop",
        other,
    ]
    assert "\n" not in printed.splitlines()[-1].strip()


def test_every_drop_id_is_repeated_as_given_and_in_the_order_given() -> None:
    first, second, third = _id("fff0", "01"), _id("0001", "02"), _id("8888", "03")

    given = _command(_out(_preview(first, second, third)))
    flipped = _command(_out(_preview(third, first, second)))

    assert given[given.index("--drop") :][1::2] == [first, second, third]
    assert flipped[flipped.index("--drop") :][1::2] == [third, first, second]


def test_the_command_has_the_full_digest_and_the_ids_are_not_shortened() -> None:
    printed = _out(_preview(DROP))

    assert DIGEST in printed.splitlines()[-1]
    assert DROP in printed.splitlines()[-1]
    assert "…" not in printed.splitlines()[-1]


def test_a_flag_id_is_shortened_in_the_table_and_the_drop_id_is_whole_in_the_command() -> None:
    printed = _out(_preview(_id("1f0e", "a3")))
    table = "\n".join(printed.splitlines()[:-1])

    assert _id("1f0e", "a3") not in table
    assert printed.splitlines()[-1].endswith(f"--drop {_id('1f0e', 'a3')}")


def test_the_json_preview_is_the_summary_with_the_preview_flag_and_the_command() -> None:
    printed = render(_preview(DROP), True)
    document = json.loads(printed.stdout)
    run_keys = list(json.loads(_out(_done(), as_json=True)))

    assert printed.stderr == ""
    assert list(document) == [key for key in run_keys if key != "sheet_path"] + [
        "confirm",
        "would_refuse",
    ]
    assert document["preview"] is True and document["schema_version"] == 1
    assert document["digest"] == DIGEST
    assert document["confirm"] == (
        f"knotica improve freeze --canary --topic memory-core --confirm-digest {DIGEST}"
        f" --drop {DROP}"
    )


def test_the_json_confirm_is_the_same_command_the_table_ends_with() -> None:
    drops = (_id("fff0", "01"), _id("0001", "02"))
    document = json.loads(_out(_preview(*drops), as_json=True))

    assert _command(_out(_preview(*drops))) == shlex.split(document["confirm"])


# --- The freeze ---------------------------------------------------------------------

FROZEN = f"""\
knotica freeze --canary    topic: memory-core

  frozen             42 questions    commit 4c1e9a07 (canary-freeze)
  sha256             {DIGEST}
  replaced           nothing
  local files        removed: canary.staging.jsonl, canary.review.md

  Next: measure the canary's noise where the main baseline was taken:
        knotica improve eval --canary --repeats 5 --topic memory-core   (previews first)"""

REPLACED = (
    f"  replaced           the canary sha256 {OLD_DIGEST}: its band now reads stale (canary-set),\n"
    "                     its alarm starts afresh, and its readings stay in the vault"
)


def test_the_freeze_is_the_mockup_word_for_word() -> None:
    assert _out(_frozen()) == FROZEN


def test_a_freeze_prints_on_standard_output_alone() -> None:
    assert render(_frozen(), False).stderr == ""


def test_a_freeze_that_replaced_a_canary_says_what_follows_for_the_old_one() -> None:
    printed = _out(_frozen(replaced_sha256=OLD_DIGEST))

    assert REPLACED in printed
    assert "  replaced           nothing" not in printed
    assert printed.splitlines()[4] == REPLACED.splitlines()[0]


def test_one_question_reads_in_the_singular() -> None:
    printed = _out(_frozen(n_frozen=1, manifest=_manifest(size=1)))

    assert "  frozen             1 question    commit 4c1e9a07 (canary-freeze)" in printed


def test_a_freeze_that_found_no_local_file_to_remove_says_so() -> None:
    printed = _out(_frozen(removed=()))

    assert "  local files        removed: nothing" in printed


def test_the_removal_is_listed_in_the_order_given() -> None:
    printed = _out(_frozen(removed=(LocalFile.SHEET,)))

    assert "  local files        removed: canary.review.md" in printed


def test_the_json_freeze_is_the_one_object_of_the_contract() -> None:
    printed = render(_frozen(replaced_sha256=OLD_DIGEST), True)

    assert printed.stderr == ""
    assert list(json.loads(printed.stdout)) == [
        "schema_version",
        "preview",
        "topic",
        "committed",
        "n_frozen",
        "commit_sha",
        "manifest",
        "replaced_sha256",
        "removed",
    ]
    assert json.loads(printed.stdout) == {
        "schema_version": 1,
        "preview": False,
        "topic": "memory-core",
        "committed": True,
        "n_frozen": 42,
        "commit_sha": COMMIT,
        "manifest": {
            "sha256": DIGEST,
            "version": "2026-12-14",
            "source": "canary-generation",
            "split": "canary",
            "size": 42,
        },
        "replaced_sha256": OLD_DIGEST,
        "removed": ["canary.staging.jsonl", "canary.review.md"],
    }


def test_the_json_freeze_replaces_nothing_with_null() -> None:
    assert json.loads(_out(_frozen(), as_json=True))["replaced_sha256"] is None


@pytest.mark.parametrize("as_json", [False, True])
def test_the_confirmed_freeze_prints_nothing_of_the_manifests_generated_or_digests(
    as_json: bool,
) -> None:
    printed = _out(_frozen(), as_json=as_json)

    assert "generated" not in printed and "question_digests" not in printed


# --- The rerun ----------------------------------------------------------------------

RERUN = f"""\
knotica freeze --canary    topic: memory-core

  frozen             already: the canary in force is sha256 {DIGEST}; nothing committed
  local files        removed: canary.staging.jsonl, canary.review.md"""


def test_the_rerun_is_the_mockup_word_for_word() -> None:
    assert _out(_finished()) == RERUN


def test_a_rerun_prints_on_standard_output_alone() -> None:
    assert render(_finished(), False).stderr == ""


def test_the_json_rerun_is_the_same_object_with_committed_false() -> None:
    document = json.loads(render(_finished(), True).stdout)

    assert list(document) == list(json.loads(_out(_frozen(), as_json=True)))
    assert document["committed"] is False
    assert document["commit_sha"] is None and document["replaced_sha256"] is None
    assert document["n_frozen"] == 42 and document["manifest"]["sha256"] == DIGEST
    assert document["removed"] == ["canary.staging.jsonl", "canary.review.md"]


def test_a_rerun_that_has_nothing_left_to_remove_says_so() -> None:
    assert "  local files        removed: nothing" in _out(_finished(removed=()))


# --- The refusals --------------------------------------------------------------------


def test_a_missing_staging_file_is_named_with_its_topic() -> None:
    refusal = Refused(reason=RefusalReason.NO_STAGING_FILE, topic=TOPIC)

    assert _err(refusal) == (
        "knotica: no canary staging file for memory-core; generate candidates first. "
        "Nothing was written.\n"
        "To fix: a person generates candidates (knotica improve eval --canary --bootstrap "
        "--topic memory-core, previewed first), then previews the freeze "
        "(knotica improve freeze --canary --topic memory-core)."
    )


def test_a_digest_that_is_not_the_staged_sets_prints_both_in_full() -> None:
    refusal = Refused(reason=RefusalReason.DIGEST_DIFFERS, ids=(OLD_DIGEST, DIGEST))

    assert _err(refusal) == (
        f"knotica: the confirmed digest {OLD_DIGEST} is not the staged set's {DIGEST}; "
        "preview again with the same --drop ids. Nothing was written.\n"
        "To fix: run the freeze without --confirm-digest to preview the staged set, "
        "then repeat it with the digest and the --drop ids the preview prints."
    )


@pytest.mark.parametrize(
    ("accepted", "words"),
    [
        (39, "39 candidates are accepted"),
        (1, "1 candidate is accepted"),
        (0, "0 candidates are accepted"),
    ],
)
def test_fewer_accepted_than_the_size_names_both_numbers(accepted: int, words: str) -> None:
    refusal = Refused(reason=RefusalReason.FEWER_ACCEPTED_THAN_SIZE, counts=(accepted, 42))

    assert _err(refusal) == (
        f"knotica: {words}, fewer than the size 42. Nothing was written.\n"
        "To fix: generate again, with a larger --confirm-usd if the generation stopped for its "
        "amount, or with a smaller --size; --drop can only lower the number accepted."
    )


@pytest.mark.parametrize(
    ("other", "count", "words"),
    [
        (OtherSet.GOLDEN, 1, "1 of the staged questions equals a golden question"),
        (OtherSet.GOLDEN, 4, "4 of the staged questions equal a golden question"),
        (OtherSet.TRAINSET, 2, "2 of the staged questions equal a trainset question"),
    ],
)
def test_an_equal_question_names_the_set_and_the_count_and_never_the_question(
    other: OtherSet, count: int, words: str
) -> None:
    refusal = Refused(reason=RefusalReason.DISJOINTNESS, other_set=other, counts=(count,))

    assert _err(refusal) == (
        f"knotica: {words} (normalised text); the freeze is refused. Nothing was written.\n"
        "To fix: generate candidates again, so that the screening runs against the sets "
        "as they stand now."
    )


def test_a_drop_id_that_names_no_candidate_is_named_whole() -> None:
    refusal = Refused(reason=RefusalReason.UNKNOWN_DROP_ID, ids=(DROP,))

    assert _err(refusal) == (
        f"knotica: --drop names no candidate of the staged set: {DROP}. Nothing was written.\n"
        "To fix: give each id in full, canary- and 16 hexadecimal digits, as the review sheet "
        "and --json list them; a shortened id, as the tables print it, is never accepted."
    )
    several = Refused(reason=RefusalReason.UNKNOWN_DROP_ID, ids=(DROP, _id("0b0b", "11")))
    assert f"staged set: {DROP}, {_id('0b0b', '11')}." in _err(several)


def test_a_staging_line_that_does_not_parse_is_named_by_its_number_and_never_quoted() -> None:
    refusal = Refused(reason=RefusalReason.STAGING_UNPARSEABLE, topic=TOPIC, counts=(7,))

    assert _err(refusal) == (
        "knotica: line 7 of the canary staging file of memory-core does not parse; "
        "it is not shown. Nothing was written.\n"
        "To fix: generate candidates again (billed once an amount is confirmed; the preview is "
        "free); a generation replaces the staging file."
    )


@pytest.mark.parametrize("as_json", [False, True])
@pytest.mark.parametrize(
    "refusal",
    [
        Refused(reason=RefusalReason.NO_STAGING_FILE, topic=TOPIC),
        Refused(reason=RefusalReason.DIGEST_DIFFERS, ids=(OLD_DIGEST, DIGEST)),
        Refused(reason=RefusalReason.FEWER_ACCEPTED_THAN_SIZE, counts=(39, 42)),
        Refused(reason=RefusalReason.DISJOINTNESS, other_set=OtherSet.GOLDEN, counts=(1,)),
        Refused(reason=RefusalReason.UNKNOWN_DROP_ID, ids=(DROP,)),
        Refused(reason=RefusalReason.STAGING_UNPARSEABLE, topic=TOPIC, counts=(7,)),
    ],
)
def test_a_freeze_refusal_goes_to_standard_error_only_with_or_without_json(
    refusal: Refused, as_json: bool
) -> None:
    printed = render(refusal, as_json)

    assert printed.stdout == "" and printed.stderr.startswith("knotica: ")
    assert "\nTo fix: " in printed.stderr


@pytest.mark.parametrize(
    ("reason", "built"),
    [
        (RefusalReason.NO_STAGING_FILE, {}),
        (RefusalReason.STAGING_UNPARSEABLE, {"counts": (7,)}),
        (RefusalReason.DIGEST_DIFFERS, {"topic": TOPIC}),
        (RefusalReason.DIGEST_DIFFERS, {"ids": (DIGEST,)}),
        (RefusalReason.FEWER_ACCEPTED_THAN_SIZE, {"counts": (39,)}),
        (RefusalReason.DISJOINTNESS, {"counts": (1,)}),
        (RefusalReason.DISJOINTNESS, {"other_set": OtherSet.GOLDEN}),
        (RefusalReason.UNKNOWN_DROP_ID, {}),
    ],
)
def test_a_freeze_refusal_that_lacks_what_its_sentence_names_cannot_be_built(
    reason: RefusalReason, built: dict[str, Any]
) -> None:
    with pytest.raises(ValueError):
        Refused(reason=reason, **built)


# --- No question is reachable --------------------------------------------------------


def test_no_field_of_a_freeze_value_can_hold_free_text() -> None:
    assert bare_fields((FreezePreview, Frozen, FrozenManifest, FreezeFinished)) == []


@pytest.mark.parametrize("as_json", [False, True])
def test_a_failure_during_a_freeze_prints_no_text_of_its_message(as_json: bool) -> None:
    printed = render(refusal_for_failure(ValueError(SECRET)), as_json)

    assert SECRET not in printed.stdout + printed.stderr
