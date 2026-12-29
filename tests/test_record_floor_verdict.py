"""The one writer of the verdicts on candidates, on scratch vaults: one commit for each change,
the fate alone after the first, and nothing written over a record that cannot be read."""

from __future__ import annotations

import json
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
    WorkSubject,
    new_record,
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
