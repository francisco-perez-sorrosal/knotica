"""The switch's one transaction: a person's, one commit, none when nothing changes.

``switch_autonomy`` is the only writer of a topic's ``autonomy.json``. These tests drive it
against a real vault: what it writes and keeps, what it refuses before anything is touched,
and that no other module opens a transaction that names the record.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from support.vault import git_commit_count, git_head_sha, run_git
from test_transaction_merge_refusal import (
    CONTESTED,
    begin_a_merge,
    merging,
    what_a_person_sees,
)

from knotica.core.autonomy import autonomy_path
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.operation_classes import TransactionOperation
from knotica.core.operations.switch_autonomy import switch_autonomy
from knotica.core.principal import Principal
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
PERSON = Principal("human", "owner", "cli")
NOT_PEOPLE = [
    pytest.param(Principal("agent", "an-agent", "mcp"), id="agent"),
    pytest.param(Principal("gate", "a-gate", "loop"), id="gate"),
    pytest.param(Principal("policy", "a-policy", "loop"), id="policy"),
]
SOURCE_ROOT = Path(__file__).resolve().parents[1] / "src" / "knotica"


def _switch(vault: Path, state: str, *, topic: str = TOPIC, principal: Principal = PERSON) -> dict:
    return switch_autonomy(
        LocalFSStore(vault), vault, topic=topic, state=state, principal=principal
    )


def _store(vault: Path, text: str) -> None:
    path = vault / autonomy_path(TOPIC)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    run_git(vault, "add", "--", autonomy_path(TOPIC))
    run_git(vault, "commit", "-q", "-m", "store the switch by hand")


def _stored(vault: Path) -> dict:
    return json.loads((vault / autonomy_path(TOPIC)).read_text(encoding="utf-8"))


class TestTheAct:
    def test_switching_on_writes_the_record_in_one_commit(self, template_vault: Path) -> None:
        before = git_commit_count(template_vault)

        answer = _switch(template_vault, "on")

        assert _stored(template_vault) == {"schema_version": 1, "state": "on"}
        assert git_commit_count(template_vault) == before + 1
        assert answer["changed"] is True
        assert answer["commit_sha"] == git_head_sha(template_vault)

    def test_the_commit_is_the_operation_autonomy_of_the_topic(self, template_vault: Path) -> None:
        _switch(template_vault, "on")

        subject = run_git(template_vault, "log", "-1", "--format=%s").strip()
        trailers = run_git(template_vault, "log", "-1", "--format=%B")
        assert subject.startswith(f"knotica({TransactionOperation.AUTONOMY.subject_op}): {TOPIC}")
        assert "Knotica-Operation: autonomy" in trailers

    def test_switching_off_a_topic_that_is_on_writes_off(self, template_vault: Path) -> None:
        _switch(template_vault, "on")

        answer = _switch(template_vault, "off")

        assert _stored(template_vault) == {"schema_version": 1, "state": "off"}
        assert (answer["autonomy"], answer["changed"]) == ("off", True)

    @pytest.mark.parametrize("state", ["on", "off"])
    def test_the_answer_names_the_topic_and_the_state(
        self, state: str, template_vault: Path
    ) -> None:
        answer = _switch(template_vault, state)

        assert (answer["topic"], answer["autonomy"]) == (TOPIC, state)

    def test_a_topic_with_no_record_asked_off_makes_no_record_and_no_commit(
        self, template_vault: Path
    ) -> None:
        before = git_head_sha(template_vault)

        answer = _switch(template_vault, "off")

        assert git_head_sha(template_vault) == before
        assert not (template_vault / autonomy_path(TOPIC)).exists()
        assert (answer["changed"], answer["commit_sha"]) == (False, None)

    def test_the_same_state_again_makes_no_commit(self, template_vault: Path) -> None:
        _switch(template_vault, "on")
        before = git_head_sha(template_vault)

        answer = _switch(template_vault, "on")

        assert git_head_sha(template_vault) == before
        assert (answer["changed"], answer["commit_sha"]) == (False, None)
        assert answer["autonomy"] == "on"

    def test_a_record_that_reads_off_asked_off_makes_no_commit(self, template_vault: Path) -> None:
        _store(template_vault, json.dumps({"schema_version": 1, "state": "off"}))
        before = git_head_sha(template_vault)

        answer = _switch(template_vault, "off")

        assert git_head_sha(template_vault) == before
        assert answer["changed"] is False


class TestTheMessage:
    def test_switching_on_names_the_next_cycle_and_that_passes_may_bill(
        self, template_vault: Path
    ) -> None:
        message = _switch(template_vault, "on")["message"]

        assert re.search(r"\bnext cycle\b", message)
        assert re.search(r"\bbill\b", message)

    def test_switching_off_makes_no_claim_about_billing(self, template_vault: Path) -> None:
        _switch(template_vault, "on")

        message = _switch(template_vault, "off")["message"]

        assert TOPIC in message
        assert not re.search(r"\bbill\b", message)


class TestWhatItKeeps:
    def test_fields_this_build_does_not_know_are_kept_whole(self, template_vault: Path) -> None:
        newer = {"schema_version": 1, "state": "off", "added_later": {"by": "a newer build"}}
        _store(template_vault, json.dumps(newer))

        _switch(template_vault, "on")

        assert _stored(template_vault) == {**newer, "state": "on"}


class TestWhatItRefuses:
    @pytest.mark.parametrize(
        "stored",
        [
            '{ "schema_version": 1, "state": ',
            '{"schema_version": 2, "state": "on"}',
            '{"schema_version": 1, "state": ["on"]}',
            '["on"]',
        ],
        ids=["not-json", "unknown-schema-version", "known-field-wrong-type", "not-an-object"],
    )
    def test_an_unreadable_record_is_refused_and_its_bytes_are_left(
        self, stored: str, template_vault: Path
    ) -> None:
        _store(template_vault, stored)
        before = git_head_sha(template_vault)

        with pytest.raises(KnoticaError) as refused:
            _switch(template_vault, "on")

        assert refused.value.code is ErrorCode.RECORD_UNREADABLE
        assert git_head_sha(template_vault) == before
        assert (template_vault / autonomy_path(TOPIC)).read_text(encoding="utf-8") == stored

    def test_an_unreadable_record_is_refused_before_the_lock_is_taken(
        self, template_vault: Path
    ) -> None:
        _store(template_vault, "not json")
        lock = template_vault / ".knotica" / "locks" / "vault.lock"

        with pytest.raises(KnoticaError):
            _switch(template_vault, "on")

        assert not lock.exists()

    def test_an_unreadable_record_is_refused_even_when_the_asked_state_is_off(
        self, template_vault: Path
    ) -> None:
        _store(template_vault, "not json")

        with pytest.raises(KnoticaError) as refused:
            _switch(template_vault, "off")

        assert refused.value.code is ErrorCode.RECORD_UNREADABLE

    @pytest.mark.parametrize("topic", ["no-such-topic", "", ".hidden", "a/b"])
    def test_a_topic_that_does_not_exist_is_refused_and_changes_nothing(
        self, topic: str, template_vault: Path
    ) -> None:
        before = git_head_sha(template_vault)

        with pytest.raises(KnoticaError) as refused:
            _switch(template_vault, "on", topic=topic)

        assert refused.value.code is ErrorCode.TOPIC_NOT_FOUND
        assert git_head_sha(template_vault) == before
        assert run_git(template_vault, "status", "--porcelain").strip() == ""

    def test_the_refusal_of_a_missing_topic_names_it(self, template_vault: Path) -> None:
        with pytest.raises(KnoticaError) as refused:
            _switch(template_vault, "on", topic="no-such-topic")

        assert "no-such-topic" in refused.value.message

    @pytest.mark.parametrize("state", ["", "ON", "maybe", "supervised"])
    def test_a_state_other_than_on_or_off_is_refused(
        self, state: str, template_vault: Path
    ) -> None:
        before = git_head_sha(template_vault)

        with pytest.raises(KnoticaError) as refused:
            _switch(template_vault, state)

        assert refused.value.code is ErrorCode.INVALID_ARGUMENT
        assert git_head_sha(template_vault) == before

    @pytest.mark.parametrize("principal", NOT_PEOPLE)
    def test_a_principal_that_is_not_a_person_is_refused_and_changes_nothing(
        self, principal: Principal, template_vault: Path
    ) -> None:
        before = git_head_sha(template_vault)

        with pytest.raises(KnoticaError) as refused:
            _switch(template_vault, "on", principal=principal)

        assert refused.value.code is ErrorCode.ACCESS_DENIED
        assert git_head_sha(template_vault) == before
        assert not (template_vault / autonomy_path(TOPIC)).exists()


def test_no_module_but_the_switch_opens_a_transaction_that_names_the_record() -> None:
    names_the_record = re.compile(r"autonomy_path|autonomy\.json|TransactionOperation\.AUTONOMY")
    opens_a_transaction = re.compile(r"VaultTransaction\(")

    writers = sorted(
        path.name
        for path in SOURCE_ROOT.rglob("*.py")
        if names_the_record.search(text := path.read_text(encoding="utf-8"))
        and opens_a_transaction.search(text)
    )

    assert writers == ["switch_autonomy.py"]


@pytest.mark.parametrize("asked", ["on", "off"])
def test_a_merge_a_person_has_in_progress_is_refused_and_left_as_it_stands(
    template_vault: Path, asked: str
) -> None:
    begin_a_merge(template_vault)
    (template_vault / CONTESTED).write_text("resolved by hand\n", encoding="utf-8")
    before = what_a_person_sees(template_vault)

    with pytest.raises(KnoticaError) as refused:
        _switch(template_vault, asked)

    assert refused.value.code == ErrorCode.GIT_ERROR
    assert "a merge is in progress" in refused.value.message
    assert merging(template_vault)
    assert what_a_person_sees(template_vault) == before
