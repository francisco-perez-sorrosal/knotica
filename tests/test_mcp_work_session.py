"""The session verb's handlers at the tool edge: what the edge parses, answers and refuses.

The core decides every bearing and the recommendation; these cases hold what the edge adds:
the call shape, the principal it resolves, the answer it returns unchanged and the refusals it
renders. A handler is a plain function of the call's arguments, so a case calls it as the lane
does, with no server in between; the census and the lane's wiring are pinned where they land.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from support.dispatch import payload_of
from support.vault import run_git

from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.principal import Principal
from knotica.core.session import bearings
from knotica.core.session.work_item import Outcome
from knotica.core.vcs import VaultVcs
from knotica.mcp_server import tools_dispatch_work_session as work_session
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
EIGHT_BEARINGS = [
    "work_in_flight",
    "health",
    "goals",
    "gaps",
    "hot",
    "progress",
    "commits",
    "budget",
]


def _begin(**arguments: Any) -> tuple[bool, dict[str, Any]]:
    result = work_session.begin(**{"topic": TOPIC, **arguments})
    return bool(result.isError), dict(payload_of(result))


def _snapshot(vault: Path) -> tuple[str, str, dict[str, str]]:
    """The vault's head, its refs and every file outside ``.git``: what a read must leave alone."""
    head = run_git(vault, "rev-parse", "HEAD").strip()
    refs = run_git(vault, "for-each-ref", "--format=%(refname) %(objectname)")
    files = {
        str(path.relative_to(vault)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(vault.rglob("*"))
        if path.is_file() and ".git" not in path.relative_to(vault).parts
    }
    return head, refs, files


def test_begin_answers_the_recommendation_before_the_eight_bearings(
    vault_config: Path,
) -> None:
    failed, answer = _begin(vault="main")

    assert not failed, answer
    assert list(answer) == ["topic", "recommendation", "bearings"]
    assert answer["topic"] == TOPIC
    assert list(answer["bearings"]) == EIGHT_BEARINGS


def test_begin_answers_what_the_assembler_answers_for_the_same_vault_and_principal(
    vault_config: Path, template_vault: Path
) -> None:
    _failed, answer = _begin(principal_kind="agent", principal_id="night-run")

    expected = bearings.assemble(
        LocalFSStore(template_vault),
        VaultVcs(template_vault),
        TOPIC,
        Principal("agent", "night-run", "mcp"),
    )
    assert answer == expected


def test_begin_carries_no_next_stage(vault_config: Path) -> None:
    _failed, answer = _begin()

    assert "next_stage" not in answer


def test_begin_writes_nothing(vault_config: Path, template_vault: Path) -> None:
    before = _snapshot(template_vault)

    failed, answer = _begin()

    assert not failed, answer
    assert _snapshot(template_vault) == before
    assert run_git(template_vault, "status", "--porcelain") == ""


def test_begin_reads_no_clock(vault_config: Path) -> None:
    with patch(
        "knotica.mcp_server.tools_dispatch_session._clock", side_effect=AssertionError("clock read")
    ):
        failed, answer = _begin()

    assert not failed, answer


@pytest.mark.parametrize("kind", ["human", "agent", "gate", "policy"])
def test_every_principal_kind_gets_the_bearings(vault_config: Path, kind: str) -> None:
    failed, answer = _begin(principal_kind=kind, principal_id="someone")

    assert not failed, answer
    assert list(answer["bearings"]) == EIGHT_BEARINGS


def test_an_unknown_topic_is_refused_topic_not_found_writing_nothing(
    vault_config: Path, template_vault: Path
) -> None:
    before = _snapshot(template_vault)

    failed, answer = _begin(topic="no-such-topic")

    assert failed
    assert answer["error"]["code"] == ErrorCode.TOPIC_NOT_FOUND
    assert _snapshot(template_vault) == before


def test_no_vault_configured_is_refused_not_configured(unconfigured_env: Path) -> None:
    failed, answer = _begin()

    assert failed
    assert answer["error"]["code"] == ErrorCode.NOT_CONFIGURED


def test_a_malformed_principal_declaration_is_refused_invalid_argument(
    vault_config: Path,
) -> None:
    failed, answer = _begin(principal_id="night-run")

    assert failed
    assert answer["error"]["code"] == ErrorCode.INVALID_ARGUMENT


# --- the claim outcome, parsed once at the edge --------------------------------------------


def test_no_outcome_is_none_not_a_default() -> None:
    assert work_session.parse_outcome("") is None


@pytest.mark.parametrize(
    ("raw", "outcome"), [("publish", Outcome.PUBLISH), ("keep_open", Outcome.KEEP_OPEN)]
)
def test_each_outcome_of_the_wire_parses_to_its_member(raw: str, outcome: Outcome) -> None:
    assert work_session.parse_outcome(raw) is outcome


@pytest.mark.parametrize("raw", ["Publish", "keep-open", "merge", " publish"])
def test_a_spelling_the_wire_does_not_have_is_refused_naming_the_two(raw: str) -> None:
    with pytest.raises(KnoticaError) as refused:
        work_session.parse_outcome(raw)

    assert refused.value.code is ErrorCode.INVALID_ARGUMENT
    assert repr(raw) in refused.value.message
    assert "publish" in refused.value.fix
    assert "keep_open" in refused.value.fix
