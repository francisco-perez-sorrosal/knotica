"""The one writer of the verdicts on candidates, on scratch vaults: one commit for each change,
the fate alone after the first, and nothing written over a record that cannot be read. What is
kept is what the default branch's tip holds, whatever lies in the work tree."""

from __future__ import annotations

import json
import unicodedata
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from support.vault import run_git

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.floors.recorded import (
    ComparedRefusal,
    Fate,
    MergedFate,
    UncomparedRefusal,
    VerdictRecord,
    WaitingFate,
    WorkSubject,
    new_record,
    read_verdicts,
    verdict_by_id,
    verdict_record_path,
)
from knotica.core.floors.verdict import Finding, FloorResult, Outcome, Sizes, Verdict
from knotica.core.lock import vault_lock
from knotica.core.operation_classes import RecordedCommit, TransactionOperation, read_trailer_block
from knotica.core.operations.record_floor_verdict import (
    RecordedVerdict,
    record_fate,
    record_floor_verdict,
)
from knotica.core.principal import Principal
from knotica.core.vcs import VaultVcs
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
GATE = Principal("gate", "loop-gate", "cli")
PERSON = Principal("human", "owner", "cli")
WHEN = datetime(2026, 12, 29, 10, 4, 11, tzinfo=UTC)

FAULT = Finding(
    Outcome.FAILED, f"{TOPIC}/a.md", "Nobody measured the quagga.", "It cites no source."
)
NONE = FloorResult(0)
VERDICT = Verdict(
    topic=TOPIC,
    commit="3f2a9c1b7d04" + "a" * 28,
    base="b" * 40,
    traceability=FloorResult(3, (FAULT,)),
    quotations=NONE,
    structure=FloorResult(1),
    source_preservation=NONE,
    sizes=Sizes((), None, None),
)
WORSE = ComparedRefusal(
    state="refused",
    refusal_reason="worse",
    kept_at="work/refused/x",
    scalar=0.51,
    baseline_scalar=0.58,
)
NOT_EVALUATED = UncomparedRefusal(
    state="refused", refusal_reason="evaluation_failed", kept_at="loop/x/agentic-systems/source-1"
)
MERGED = MergedFate(state="merged", scalar=0.61, baseline_scalar=0.58)


def a_record(verdict: Verdict = VERDICT, *, at: datetime = WHEN) -> VerdictRecord:
    return new_record(
        verdict,
        WorkSubject(kind="work", work_item="g-002"),
        branch="loop/c/agentic-systems/work-1",
        wiki_digest="c" * 64,
        switch="off",
        build="0.8.0",
        judged_at=at,
        judged_by=PERSON,
    )


RECORD = a_record()
PATH = verdict_record_path(TOPIC, RECORD.id)


def keep(vault: Path, record: VerdictRecord = RECORD) -> RecordedVerdict:
    return record_floor_verdict(LocalFSStore(vault), vault, record, principal=GATE)


def end(vault: Path, fate: Fate, verdict_id: str = RECORD.id) -> RecordedVerdict:
    return record_fate(LocalFSStore(vault), vault, TOPIC, verdict_id, fate, principal=GATE)


def head(vault: Path) -> str:
    return run_git(vault, "rev-parse", "HEAD").strip()


def commits_since(vault: Path, before: str) -> int:
    return int(run_git(vault, "rev-list", "--count", f"{before}..HEAD"))


# --- the first writing ------------------------------------------------------------------------------


def test_a_verdict_is_kept_in_one_commit_of_the_gates(template_vault: Path) -> None:
    before = head(template_vault)

    recorded = keep(template_vault)

    assert commits_since(template_vault, before) == 1
    assert recorded.commit == head(template_vault)
    changed = run_git(template_vault, "diff", "--name-only", before, "HEAD").splitlines()
    assert {*changed} - {".knotica/format.json"} == {"log.md", PATH}
    message = run_git(template_vault, "log", "-1", "--format=%B")
    assert read_trailer_block(message) == RecordedCommit(GATE, TransactionOperation.FLOORS_VERDICT)
    assert RECORD.id in message and "failed" in message
    assert "quagga" not in message + (template_vault / "log.md").read_text(encoding="utf-8")


def test_what_is_kept_is_what_the_reader_reads(template_vault: Path) -> None:
    recorded = keep(template_vault)

    assert recorded.record == RECORD
    assert verdict_by_id(VaultVcs(template_vault), TOPIC, RECORD.id) == RECORD


def test_a_verdict_already_kept_stands_and_makes_no_commit(template_vault: Path) -> None:
    keep(template_vault)
    end(template_vault, WORSE)
    before = head(template_vault)

    again = keep(template_vault, a_record(replace(VERDICT, base="d" * 40), at=WHEN + timedelta(1)))

    assert (head(template_vault), again.commit) == (before, None)
    assert again.record == RECORD.model_copy(update={"fate": WORSE})


def test_another_verdict_under_a_kept_id_is_refused(template_vault: Path) -> None:
    keep(template_vault)
    before, stored = head(template_vault), (template_vault / PATH).read_bytes()

    with pytest.raises(KnoticaError, match=RECORD.id) as refused:
        keep(template_vault, a_record(replace(VERDICT, traceability=FloorResult(3))))

    assert refused.value.code is ErrorCode.INVALID_ARGUMENT
    assert (head(template_vault), (template_vault / PATH).read_bytes()) == (before, stored)


def test_a_secret_in_a_finding_is_scrubbed_and_the_answer_is_what_was_kept(
    template_vault: Path,
) -> None:
    secret = "ghp_" + "a1B2" * 9
    fault = replace(FAULT, about=f"The token is {secret}.")
    record = a_record(replace(VERDICT, traceability=FloorResult(3, (fault,))))

    recorded = keep(template_vault, record)

    assert secret not in (template_vault / PATH).read_text(encoding="utf-8")
    assert recorded.record == verdict_by_id(VaultVcs(template_vault), TOPIC, record.id)
    assert [warning.code for warning in recorded.warnings] == [ErrorCode.SECRET_SCRUBBED]


def test_a_record_the_scrub_would_leave_unreadable_is_not_written(template_vault: Path) -> None:
    opens = replace(FAULT, about="-----BEGIN PRIVATE KEY-----")
    closes = replace(FAULT, about="-----END PRIVATE KEY-----")
    before = head(template_vault)

    with pytest.raises(KnoticaError, match="secret"):
        keep(
            template_vault, a_record(replace(VERDICT, traceability=FloorResult(3, (opens, closes))))
        )

    assert (head(template_vault), (template_vault / PATH).exists()) == (before, False)


# --- what became of the candidate ---------------------------------------------------------------------


def test_the_fate_is_filled_in_by_one_commit_and_nothing_else_of_the_record_moves(
    template_vault: Path,
) -> None:
    keep(template_vault)
    stored = json.loads((template_vault / PATH).read_text(encoding="utf-8"))
    before = head(template_vault)

    ended = end(template_vault, WORSE)

    assert commits_since(template_vault, before) == 1
    assert ended.record == RECORD.model_copy(update={"fate": WORSE})
    assert json.loads((template_vault / PATH).read_text(encoding="utf-8")) == stored | {
        "fate": {
            "state": "refused",
            "refusal_reason": "worse",
            "kept_at": "work/refused/x",
            "scalar": 0.51,
            "baseline_scalar": 0.58,
        }
    }
    subject = run_git(template_vault, "log", "-1", "--format=%s")
    assert RECORD.id in subject and "refused" in subject and "worse" in subject


def test_the_same_fate_again_makes_no_commit(template_vault: Path) -> None:
    keep(template_vault)
    end(template_vault, WORSE)
    before = head(template_vault)

    again = end(template_vault, WORSE)

    assert (head(template_vault), again.commit, again.record.fate) == (before, None, WORSE)


def test_a_record_laid_out_otherwise_is_not_rewritten_to_say_the_same(template_vault: Path) -> None:
    ended = RECORD.model_copy(update={"fate": MERGED})
    (template_vault / PATH).parent.mkdir(parents=True, exist_ok=True)
    (template_vault / PATH).write_text(ended.model_dump_json(), encoding="utf-8")
    run_git(template_vault, "add", "-f", "--", PATH)
    run_git(template_vault, "commit", "-qm", "test: one line")

    assert end(template_vault, MERGED).commit is None


def test_a_candidate_refused_once_and_merged_later_keeps_no_trace_of_the_refusal(
    template_vault: Path,
) -> None:
    keep(template_vault)
    end(template_vault, NOT_EVALUATED)

    end(template_vault, MERGED)

    stored = json.loads((template_vault / PATH).read_text(encoding="utf-8"))
    assert stored["fate"] == {"state": "merged", "scalar": 0.61, "baseline_scalar": 0.58}


def test_what_a_later_build_stored_beside_the_verdict_is_kept(template_vault: Path) -> None:
    keep(template_vault)
    body = json.loads((template_vault / PATH).read_text(encoding="utf-8"))
    body["a_later_field"] = {"x": [1]}
    body["verdict"]["took"] = 2
    (template_vault / PATH).write_text(json.dumps(body), encoding="utf-8")
    run_git(template_vault, "commit", "-qam", "test: a later build's record")

    end(template_vault, MERGED)

    stored = json.loads((template_vault / PATH).read_text(encoding="utf-8"))
    assert stored == body | {"fate": stored["fate"]}
    assert stored["fate"]["state"] == "merged"


def test_a_fate_needs_a_verdict_to_belong_to(template_vault: Path) -> None:
    before = head(template_vault)

    with pytest.raises(KnoticaError, match=RECORD.id) as refused:
        end(template_vault, MERGED)

    assert (refused.value.code, head(template_vault)) == (ErrorCode.INVALID_ARGUMENT, before)


# --- when nothing may be written -----------------------------------------------------------------------

EITHER_ACT = pytest.mark.parametrize(
    "act",
    (pytest.param(keep, id="keep"), pytest.param(lambda vault: end(vault, MERGED), id="end")),
)


@EITHER_ACT
@pytest.mark.parametrize("damage", (b"\xff\xfe { no record", b"{}\n", b"another"))
def test_a_record_that_cannot_be_read_is_never_written_over(
    template_vault: Path, act: Callable[[Path], object], damage: bytes
) -> None:
    keep(template_vault)
    if damage == b"another":
        other = a_record(replace(VERDICT, commit="9" * 40))
        damage = other.model_dump_json().encode()
    (template_vault / PATH).write_bytes(damage)
    run_git(template_vault, "commit", "-qam", "test: damaged by hand")
    before = head(template_vault)

    with pytest.raises(KnoticaError) as refused:
        act(template_vault)

    assert refused.value.code is ErrorCode.RECORD_UNREADABLE
    assert PATH in str(refused.value) and "history" in refused.value.fix
    assert (head(template_vault), (template_vault / PATH).read_bytes()) == (before, damage)


@EITHER_ACT
def test_a_checkout_off_the_default_branch_takes_no_record(
    template_vault: Path, act: Callable[[Path], object]
) -> None:
    keep(template_vault, a_record(replace(VERDICT, commit="9" * 40)))
    run_git(template_vault, "checkout", "-qb", "side")
    before = head(template_vault)

    with pytest.raises(KnoticaError, match="default branch") as refused:
        act(template_vault)

    assert (refused.value.code, head(template_vault)) == (ErrorCode.INVALID_ARGUMENT, before)


def test_an_unknown_topic_and_a_held_lock_are_refused(template_vault: Path) -> None:
    before = head(template_vault)

    with pytest.raises(KnoticaError) as unknown:
        keep(template_vault, a_record(replace(VERDICT, topic="no-such-topic")))
    with vault_lock(template_vault), pytest.raises(KnoticaError) as busy:
        keep(template_vault)

    assert (unknown.value.code, busy.value.code) == (ErrorCode.TOPIC_NOT_FOUND, ErrorCode.LOCK_BUSY)
    assert head(template_vault) == before


# --- the tip decides, not the work tree -----------------------------------------------------------------


def at_the_tip(vault: Path, record: VerdictRecord = RECORD) -> VerdictRecord | None:
    return verdict_by_id(VaultVcs(vault), record.verdict.topic, record.id)


def leave(vault: Path, record: VerdictRecord, *, staged: bool = False) -> None:
    """The work tree as a writer killed before its commit leaves it."""
    (vault / PATH).parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(record.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n"
    (vault / PATH).write_text(text, encoding="utf-8")
    if staged:
        run_git(vault, "add", "--", PATH)


@pytest.mark.parametrize("staged", (False, True))
def test_a_record_a_killed_writer_left_uncommitted_is_committed_by_the_same_call(
    template_vault: Path, staged: bool
) -> None:
    leave(template_vault, RECORD, staged=staged)
    before = head(template_vault)

    recorded = keep(template_vault)

    assert commits_since(template_vault, before) == 1
    assert (recorded.commit, recorded.record) == (head(template_vault), RECORD)
    assert at_the_tip(template_vault) == RECORD
    assert run_git(template_vault, "status", "--porcelain") == ""
    assert keep(template_vault).commit is None


def test_a_fate_a_killed_writer_left_uncommitted_is_committed_by_the_same_call(
    template_vault: Path,
) -> None:
    keep(template_vault)
    leave(template_vault, RECORD.model_copy(update={"fate": WORSE}))
    before = head(template_vault)

    asked_again = keep(template_vault)
    ended = end(template_vault, WORSE)

    assert (asked_again.commit, asked_again.record) == (None, RECORD)
    assert commits_since(template_vault, before) == 1
    assert ended.record == at_the_tip(template_vault) == RECORD.model_copy(update={"fate": WORSE})
    assert run_git(template_vault, "status", "--porcelain") == ""
    assert end(template_vault, WORSE).commit is None


def test_a_verdict_no_commit_holds_has_no_fate(template_vault: Path) -> None:
    leave(template_vault, RECORD)
    before = head(template_vault)

    with pytest.raises(KnoticaError, match="No verdict") as refused:
        end(template_vault, MERGED)

    assert (refused.value.code, head(template_vault)) == (ErrorCode.INVALID_ARGUMENT, before)


def test_an_uncommitted_record_with_other_outcomes_is_not_written_over(
    template_vault: Path,
) -> None:
    leave(template_vault, RECORD)
    before, left = head(template_vault), (template_vault / PATH).read_bytes()

    with pytest.raises(KnoticaError, match=RECORD.id):
        keep(template_vault, a_record(replace(VERDICT, traceability=FloorResult(3))))

    assert (head(template_vault), (template_vault / PATH).read_bytes()) == (before, left)


def _unlink(record: Path) -> None:
    record.unlink()


def _edit(record: Path) -> None:
    body = json.loads(record.read_text(encoding="utf-8"))
    record.write_text(json.dumps(body | {"branch": "elsewhere"}), encoding="utf-8")


def _spoil(record: Path) -> None:
    record.write_bytes(b"half sav")


def _link_to_a_copy(record: Path) -> None:
    (record.parent / "copy").write_bytes(record.read_bytes())
    record.unlink()
    record.symlink_to("copy")


@EITHER_ACT
@pytest.mark.parametrize("change", (_unlink, _edit, _spoil, _link_to_a_copy))
def test_a_kept_record_the_work_tree_does_not_hold_as_committed_is_refused_by_name(
    template_vault: Path, act: Callable[[Path], object], change: Callable[[Path], None]
) -> None:
    keep(template_vault)
    end(template_vault, WORSE)
    change(template_vault / PATH)
    before = head(template_vault)
    status = run_git(template_vault, "status", "--porcelain")

    with pytest.raises(KnoticaError) as refused:
        act(template_vault)

    assert refused.value.code is ErrorCode.RECORD_UNREADABLE
    assert PATH in str(refused.value) and PATH in refused.value.fix
    assert head(template_vault) == before
    assert run_git(template_vault, "status", "--porcelain") == status
    kept = at_the_tip(template_vault)
    assert kept is not None and kept.fate == WORSE


@EITHER_ACT
def test_a_damaged_record_is_refused_though_its_file_is_gone(
    template_vault: Path, act: Callable[[Path], object]
) -> None:
    keep(template_vault)
    (template_vault / PATH).write_bytes(b"{}")
    run_git(template_vault, "commit", "-qam", "test: damaged by hand")
    (template_vault / PATH).unlink()
    before = head(template_vault)

    with pytest.raises(KnoticaError) as refused:
        act(template_vault)

    assert refused.value.code is ErrorCode.RECORD_UNREADABLE
    assert (head(template_vault), (template_vault / PATH).exists()) == (before, False)


# --- something else in the record's place -----------------------------------------------------------------


def _folder_for_a_record(vault: Path) -> None:
    (vault / PATH).mkdir(parents=True)
    (vault / PATH / "x").write_text("x", encoding="utf-8")


def _file_for_the_folder(vault: Path) -> None:
    (vault / PATH).parent.write_text("x", encoding="utf-8")


def _link_for_the_folder(vault: Path) -> None:
    (vault / PATH).parent.symlink_to("/nowhere", target_is_directory=True)


def _link_for_a_record(vault: Path) -> None:
    keep(vault)
    _link_to_a_copy(vault / PATH)


@EITHER_ACT
@pytest.mark.parametrize("committed", (True, False))
@pytest.mark.parametrize(
    "put", (_folder_for_a_record, _file_for_the_folder, _link_for_the_folder, _link_for_a_record)
)
def test_what_stands_in_the_place_of_a_record_is_refused_as_one_that_cannot_be_read(
    template_vault: Path,
    act: Callable[[Path], object],
    put: Callable[[Path], None],
    committed: bool,
) -> None:
    (template_vault / PATH).parent.parent.mkdir(parents=True, exist_ok=True)
    put(template_vault)
    if committed:
        run_git(template_vault, "add", "-A")
        run_git(template_vault, "commit", "-qm", "test: by hand")
    before = head(template_vault)

    with pytest.raises(KnoticaError) as refused:
        act(template_vault)

    assert refused.value.code is ErrorCode.RECORD_UNREADABLE
    assert ("history" in refused.value.fix) is committed
    assert str(template_vault) not in f"{refused.value} {refused.value.fix}"
    assert head(template_vault) == before


# --- the topic as the vault spells it ----------------------------------------------------------------------


@pytest.mark.parametrize("topic", (f"{TOPIC}/", f" {TOPIC}", f"{TOPIC} "))
def test_a_record_whose_topic_is_not_the_vaults_name_of_it_is_refused(
    template_vault: Path, topic: str
) -> None:
    before = head(template_vault)

    with pytest.raises(KnoticaError, match="topic") as refused:
        keep(template_vault, a_record(replace(VERDICT, topic=topic)))

    assert (refused.value.code, head(template_vault)) == (ErrorCode.INVALID_ARGUMENT, before)
    assert run_git(template_vault, "status", "--porcelain") == ""


def test_a_topic_typed_in_another_unicode_form_takes_no_record_that_nobody_reads(
    template_vault: Path,
) -> None:
    topic = unicodedata.normalize("NFC", "caf\u00e9")
    (template_vault / topic).mkdir()
    (template_vault / topic / "a.md").write_text("# A\n", encoding="utf-8")
    run_git(template_vault, "add", "-A")
    run_git(template_vault, "commit", "-qm", "test: a topic")
    before = head(template_vault)

    with pytest.raises(KnoticaError) as refused:
        keep(
            template_vault,
            a_record(replace(VERDICT, topic=unicodedata.normalize("NFD", topic))),
        )

    assert (refused.value.code, head(template_vault)) == (ErrorCode.TOPIC_NOT_FOUND, before)
    spelled_alike = a_record(replace(VERDICT, topic=topic))
    keep(template_vault, spelled_alike)
    assert read_verdicts(VaultVcs(template_vault), [topic])[topic].records == (spelled_alike,)


# --- secrets, and records built past validation ---------------------------------------------------------------


@pytest.mark.parametrize("quoted", ('api_key="{}"', "password:\n{}"))
def test_a_secret_is_hidden_in_a_finding_as_it_reads_and_not_as_json_spells_it(
    template_vault: Path, quoted: str
) -> None:
    secret = "a1B2c3D4e5F6g7H8i9J0"
    fault = replace(FAULT, about=quoted.format(secret))
    record = a_record(replace(VERDICT, traceability=FloorResult(3, (fault,))))

    recorded = keep(template_vault, record)

    assert secret not in run_git(template_vault, "show", "HEAD")
    assert recorded.record == at_the_tip(template_vault, record)
    (warning,) = recorded.warnings
    assert warning.code is ErrorCode.SECRET_SCRUBBED
    assert "assigned-secret" in warning.message and secret not in warning.message
    assert keep(template_vault, record).commit is None


def test_a_fate_whose_place_reads_as_a_secret_is_committed_once(template_vault: Path) -> None:
    fate = NOT_EVALUATED.model_copy(update={"kept_at": "x/ghp_" + "a1B2" * 9})
    keep(template_vault)
    end(template_vault, fate)

    assert end(template_vault, fate).commit is None


def test_an_ending_built_past_validation_is_refused_for_what_it_is(template_vault: Path) -> None:
    keep(template_vault)
    before = head(template_vault)

    with pytest.raises(KnoticaError, match="fate") as refused:
        end(template_vault, WORSE.model_copy(update={"scalar": None}))

    assert (refused.value.code, head(template_vault)) == (ErrorCode.INVALID_ARGUMENT, before)
    assert "secret" not in f"{refused.value} {refused.value.fix}"


def test_what_a_later_build_stored_of_the_ending_is_kept_when_it_changes(
    template_vault: Path,
) -> None:
    keep(template_vault)
    body = json.loads((template_vault / PATH).read_text(encoding="utf-8"))
    body["fate"]["a_later_field"] = [1]
    (template_vault / PATH).write_text(json.dumps(body), encoding="utf-8")
    run_git(template_vault, "commit", "-qam", "test: a later build's record")

    end(template_vault, WORSE)
    end(template_vault, WaitingFate(state="waiting"))

    stored = json.loads((template_vault / PATH).read_text(encoding="utf-8"))
    assert stored == body
