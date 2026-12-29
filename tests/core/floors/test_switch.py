"""How a topic's floors' switch reads: ``on`` for one document at the default branch's tip, and
``off`` for everything else, with the cause kept."""

from __future__ import annotations

from pathlib import Path

import pytest
from support.vault import run_git

from knotica.core.floors.switch import floors_switch_path, read_switches, state_of
from knotica.core.kept_whole import Absent, Parsed, Unreadable
from knotica.core.vcs import VaultVcs

TOPIC = "agentic-systems"
ON = b'{"schema_version": 1, "state": "on"}\n'
OFF = b'{"schema_version": 1, "state": "off"}\n'


@pytest.fixture
def vault(template_vault: Path) -> Path:
    return template_vault


def commit(vault: Path, content: bytes, topic: str = TOPIC) -> None:
    path = vault / floors_switch_path(topic)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    commit_all(vault, topic)


def commit_all(vault: Path, topic: str = TOPIC) -> None:
    run_git(vault, "add", "--force", "--", topic)
    run_git(vault, "commit", "-q", "-m", "test: the switch by hand")


def read(vault: Path, topic: str = TOPIC) -> object:
    return read_switches(VaultVcs(vault), [topic])[topic]


def state(vault: Path, topic: str = TOPIC) -> str:
    return state_of(read_switches(VaultVcs(vault), [topic])[topic])


def test_the_switch_lies_in_the_topics_machine_folder() -> None:
    assert floors_switch_path(TOPIC) == "agentic-systems/.knotica/floors.json"


def test_a_topic_with_no_record_reads_off(vault: Path) -> None:
    assert (read(vault), state(vault)) == (Absent(), "off")


@pytest.mark.parametrize(("content", "expected"), [(ON, "on"), (OFF, "off")])
def test_a_topic_reads_what_its_record_says(vault: Path, content: bytes, expected: str) -> None:
    commit(vault, content)

    assert isinstance(read(vault), Parsed)
    assert state(vault) == expected


def test_a_field_of_a_later_build_neither_hides_the_state_nor_is_lost(vault: Path) -> None:
    commit(vault, b'{"schema_version": 1, "state": "on", "later": [1]}')

    stored = read(vault)

    assert isinstance(stored, Parsed)
    assert (state_of(stored), stored.raw["later"]) == ("on", [1])


@pytest.mark.parametrize(
    "content",
    [
        pytest.param(b"{ not json", id="no-json"),
        pytest.param(b"", id="empty"),
        pytest.param(b"\xff\xfe\x00", id="no-text"),
        pytest.param(b'["on"]', id="no-object"),
        pytest.param(b'{"state": "on"}', id="no-version"),
        pytest.param(b'{"schema_version": 2, "state": "on"}', id="a-later-version"),
        pytest.param(b'{"schema_version": 1.0, "state": "on"}', id="a-version-that-is-no-integer"),
        pytest.param(b'{"schema_version": true, "state": "on"}', id="a-version-that-is-a-boolean"),
        pytest.param(b'{"schema_version": 1, "state": true}', id="a-state-that-is-no-word"),
        pytest.param(b'{"schema_version": 1, "state": "ON"}', id="another-spelling"),
        pytest.param(b'{"schema_version": 1, "state": "strict"}', id="a-state-of-a-later-build"),
    ],
)
def test_a_record_this_build_cannot_read_reads_off_and_says_why(
    vault: Path, content: bytes
) -> None:
    commit(vault, content)

    stored = read(vault)

    assert isinstance(stored, Unreadable) and stored.reason
    assert state_of(stored) == "off"


def test_the_reason_never_quotes_what_is_stored(vault: Path) -> None:
    commit(vault, b'{"schema_version": 1, "state": "a private word"}')

    stored = read(vault)

    assert isinstance(stored, Unreadable)
    assert "private" not in stored.reason and "state" in stored.reason


def test_a_link_in_the_records_place_reads_off(vault: Path) -> None:
    path = vault / floors_switch_path(TOPIC)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(ON.decode().strip())  # git stores the target, which here is a sound record
    commit_all(vault)

    assert isinstance(read(vault), Unreadable)
    assert state(vault) == "off"


def test_only_the_default_branchs_tip_is_read(vault: Path) -> None:
    commit(vault, OFF)
    run_git(vault, "checkout", "-q", "-b", "a-candidate")
    commit(vault, ON)

    assert state(vault) == "off"

    run_git(vault, "checkout", "-q", "-")
    (vault / floors_switch_path(TOPIC)).write_bytes(ON)
    assert state(vault) == "off"


def test_one_topics_damaged_record_leaves_the_others_read(vault: Path) -> None:
    commit(vault, b"\xff\xfe")
    commit(vault, ON, topic="another-topic")

    read_at_once = read_switches(VaultVcs(vault), [TOPIC, "another-topic", "no-such-topic", TOPIC])

    assert {topic: state_of(stored) for topic, stored in read_at_once.items()} == {
        TOPIC: "off",
        "another-topic": "on",
        "no-such-topic": "off",
    }


def test_the_topics_are_read_by_the_names_they_are_asked_by(vault: Path) -> None:
    commit(vault, ON)

    assert state(vault, TOPIC.upper()) == "off"
