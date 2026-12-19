"""Acceptance: a topic's autonomy is off unless a person switched it on, and only a person does.

A topic reads ``on`` exactly when its ``.knotica/autonomy.json`` exists, is valid JSON, holds
``schema_version`` 1 and ``state`` ``on``; every other case reads ``off``, and nothing else (the
configured default, another record of the topic) changes the reading. The overview's topic
row, the topic's status and the daemon's status each answer it. The switch is ``loop`` with
``action`` ``autonomy`` over MCP and ``knotica improve loop --autonomy`` on the command line:
refused ``ACCESS_DENIED`` to any principal but a person, one commit recorded ``human`` with
the operation ``autonomy`` for a person, none when the record already reads as asked.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from knotica.cli.common import EXIT_ACCESS_DENIED

from drivers.control_center import (
    Configured,
    answer_text,
    error_code,
    footprint,
    over_stdio,
    stdio_answer,
    write_config,
)
from drivers.entry_points import TOPIC, Declaration, McpClient, _data
from drivers.unattended import (
    NOT_PEOPLE,
    PERSON,
    autonomy_record_at_head,
    daemon_cycles,
    person_only_writers_called_as,
    readings,
    store_autonomy,
    store_autonomy_text,
    switch_from_cli,
    switch_over_mcp,
    switched,
)
from drivers.vault_history import principal, principal_trailers
from drivers.vault_states import new_vault
from support.vault import run_git

EVERY_SURFACE_OFF = {"overview": "off", "topic status": "off", "service status": "off"}
EVERY_SURFACE_ON = {"overview": "on", "topic status": "on", "service status": "on"}

#: Each stored shape that must read ``off``, as the text committed at the switch's path.
READS_OFF = [
    pytest.param(None, id="no-record"),
    pytest.param('{"schema_version": 1, "state": "off"}', id="state-off"),
    pytest.param('{"schema_version": 1, "state": "on"', id="not-valid-json"),
    pytest.param('{"schema_version": 2, "state": "on"}', id="schema-version-2"),
    pytest.param(
        '{"schema_version": 1, "state": "supervised"}', id="state-this-build-does-not-know"
    ),
    pytest.param('["on"]', id="not-an-object"),
]


def head_and_refs(vault: Path) -> tuple[str, str]:
    return run_git(vault, "rev-parse", "HEAD").strip(), run_git(vault, "for-each-ref")


def commits_since(vault: Path, sha: str) -> list[str]:
    return run_git(vault, "rev-list", f"{sha}..HEAD").split()


# ---------------------------------------------------------------------------
# The reading
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("stored", READS_OFF)
def test_a_topic_reads_off_on_every_surface_unless_its_record_says_on_in_version_one(
    stored: str | None, vault_config: Path, template_vault: Path
) -> None:
    if stored is not None:
        store_autonomy_text(template_vault, TOPIC, stored)

    assert readings("main", TOPIC) == EVERY_SURFACE_OFF


def test_a_record_whose_state_is_on_in_version_one_reads_on_on_every_surface(
    vault_config: Path, template_vault: Path
) -> None:
    store_autonomy(template_vault, TOPIC, {"schema_version": 1, "state": "on"})

    assert readings("main", TOPIC) == EVERY_SURFACE_ON


@pytest.mark.parametrize("stored", READS_OFF)
def test_the_daemon_gives_no_tick_to_a_topic_that_reads_off(
    stored: str | None, vault_config: Path, template_vault: Path
) -> None:
    if stored is not None:
        store_autonomy_text(template_vault, TOPIC, stored)

    ran = daemon_cycles(1, fake_tick=True)

    assert ran.ticks == []


def test_a_topic_a_person_creates_has_no_record_and_reads_off(
    vault_config: Path, template_vault: Path
) -> None:
    created = McpClient().create_topic("a-new-topic", PERSON)
    assert not created.is_error, created.payload

    assert autonomy_record_at_head(template_vault, "a-new-topic") is None
    assert readings("main", "a-new-topic") == EVERY_SURFACE_OFF


def test_moving_the_configured_default_changes_no_topics_reading(
    vault_config: Path, template_vault: Path, vault_seed: Path, tmp_path: Path
) -> None:
    other = new_vault(vault_seed, tmp_path, "other")
    store_autonomy(other, TOPIC, {"schema_version": 1, "state": "on"})
    vaults = [Configured("main", template_vault), Configured("other", other)]
    write_config(vault_config, vaults, "main")
    before = {"main": readings("main", TOPIC), "other": readings("other", TOPIC)}

    write_config(vault_config, vaults, "other")

    after = {"main": readings("main", TOPIC), "other": readings("other", TOPIC)}
    assert before == after == {"main": EVERY_SURFACE_OFF, "other": EVERY_SURFACE_ON}


def test_the_topics_other_records_never_turn_its_autonomy_on(
    vault_config: Path, template_vault: Path
) -> None:
    from drivers.evaluations import golden_questions, seed_golden_set
    from drivers.unattended import one_pass

    seed_golden_set(template_vault, golden_questions())
    passed = one_pass(template_vault, TOPIC)
    assert passed.exit_code == 0, passed.stderr

    assert readings("main", TOPIC) == EVERY_SURFACE_OFF


# ---------------------------------------------------------------------------
# The act: a person's, one commit, none when nothing changes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("declaration", NOT_PEOPLE, ids=lambda d: d.kind)
def test_a_switch_over_mcp_by_a_principal_that_is_not_a_person_is_refused_and_changes_nothing(
    declaration: Declaration, vault_config: Path, template_vault: Path
) -> None:
    before = footprint(template_vault)

    result = switch_over_mcp(TOPIC, "on", "main", declaration)

    assert error_code(result) == "ACCESS_DENIED", result.payload
    assert footprint(template_vault) == before


@pytest.mark.parametrize("declaration", NOT_PEOPLE, ids=lambda d: d.kind)
def test_a_switch_on_the_command_line_by_a_principal_that_is_not_a_person_is_refused(
    declaration: Declaration, vault_config: Path, template_vault: Path
) -> None:
    before = footprint(template_vault)

    run = switch_from_cli(template_vault, TOPIC, "on", declaration)

    # The command line answers ACCESS_DENIED with one line on stderr and exit status 6
    # (EXIT_ACCESS_DENIED), as every instrument command does; it prints no code word.
    assert run.exit_code == EXIT_ACCESS_DENIED, (run.exit_code, run.stderr)
    assert run.stderr.strip(), run.stderr
    assert footprint(template_vault) == before


def test_the_refusal_says_the_switch_is_a_persons_to_make(
    vault_config: Path, template_vault: Path
) -> None:
    result = switch_over_mcp(TOPIC, "on", "main", Declaration("agent", "agent-acceptance"))

    assert "person" in answer_text(result.payload).lower(), result.payload


@pytest.mark.parametrize("state", ["on", "off"])
def test_a_persons_switch_over_mcp_makes_one_commit_recorded_human_with_the_operation_autonomy(
    state: str, vault_config: Path, template_vault: Path
) -> None:
    if state == "off":
        store_autonomy(template_vault, TOPIC, {"schema_version": 1, "state": "on"})
    before = run_git(template_vault, "rev-parse", "HEAD").strip()

    result = switch_over_mcp(TOPIC, state, "main", PERSON)

    assert not result.is_error, result.payload
    (commit,) = commits_since(template_vault, before)
    assert principal_trailers(template_vault, commit) == principal(
        "human", "owner", "mcp", "autonomy"
    )
    assert autonomy_record_at_head(template_vault, TOPIC) == {"schema_version": 1, "state": state}


def test_a_persons_switch_on_the_command_line_makes_one_commit_recorded_on_the_command_line(
    vault_config: Path, template_vault: Path
) -> None:
    before = run_git(template_vault, "rev-parse", "HEAD").strip()

    run = switch_from_cli(template_vault, TOPIC, "on")

    assert run.exit_code == 0, run.stderr
    (commit,) = commits_since(template_vault, before)
    assert principal_trailers(template_vault, commit) == principal(
        "human", "owner", "cli", "autonomy"
    )
    assert readings("main", TOPIC) == EVERY_SURFACE_ON


def test_a_persons_switch_over_the_stdio_transport_makes_one_commit_and_answers_the_autonomy(
    vault_config: Path, template_vault: Path, tmp_path: Path
) -> None:
    before = run_git(template_vault, "rev-parse", "HEAD").strip()
    workdir = tmp_path / "stdio"
    workdir.mkdir()
    request = {"action": "loop", "loop_action": "autonomy", "topic": TOPIC, "state": "on"}

    (reply,) = over_stdio([("improve", {**request, "vault": "main"})], workdir)

    assert stdio_answer(reply).get("autonomy") == "on", reply
    (commit,) = commits_since(template_vault, before)
    assert dict(principal_trailers(template_vault, commit))["Knotica-Operation"] == "autonomy"


@pytest.mark.parametrize("state", ["on", "off"])
def test_the_same_switch_again_makes_no_commit(
    state: str, vault_config: Path, template_vault: Path
) -> None:
    if state == "on":
        switched(TOPIC, "on", "main")
    before = head_and_refs(template_vault)

    result = switch_over_mcp(TOPIC, state, "main", PERSON)

    assert not result.is_error, result.payload
    assert head_and_refs(template_vault) == before


#: The answer must tell a person both facts; any wording does, so each is matched by the
#: words a sentence stating it cannot avoid, never by a phrase.
SAYS_THE_NEXT_CYCLE = re.compile(r"\bcycle", re.IGNORECASE)
SAYS_IT_MAY_BILL = re.compile(r"\b(bill|cost|charg|spend|pa(y|id))", re.IGNORECASE)


def test_switching_on_answers_the_autonomy_and_says_the_daemon_works_from_its_next_cycle_and_may_bill(
    vault_config: Path, template_vault: Path
) -> None:
    result = switch_over_mcp(TOPIC, "on", "main", PERSON)

    assert not result.is_error, result.payload
    assert _data(result.payload).get("autonomy") == "on", result.payload
    text = answer_text(result.payload)
    assert SAYS_THE_NEXT_CYCLE.search(text) and SAYS_IT_MAY_BILL.search(text), text
    assert (template_vault.resolve(), TOPIC) in daemon_cycles(1, fake_tick=True).ticks


def test_switching_on_from_the_command_line_prints_the_daemons_next_cycle_and_the_bill(
    vault_config: Path, template_vault: Path
) -> None:
    run = switch_from_cli(template_vault, TOPIC, "on")

    printed = run.stdout + run.stderr
    assert run.exit_code == 0, printed
    assert SAYS_THE_NEXT_CYCLE.search(printed) and SAYS_IT_MAY_BILL.search(printed), printed
    assert (template_vault.resolve(), TOPIC) in daemon_cycles(1, fake_tick=True).ticks


def test_a_switch_of_a_topic_that_does_not_exist_is_refused_topic_not_found_and_changes_nothing(
    vault_config: Path, template_vault: Path
) -> None:
    before = footprint(template_vault)

    result = switch_over_mcp("no-such-topic", "on", "main", PERSON)

    assert error_code(result) == "TOPIC_NOT_FOUND", result.payload
    assert "no-such-topic" in answer_text(result.payload), result.payload
    assert footprint(template_vault) == before


@pytest.mark.parametrize("declaration", NOT_PEOPLE, ids=lambda d: d.kind)
def test_the_switchs_writer_called_below_every_entry_point_refuses_a_principal_that_is_not_a_person(
    declaration: Declaration, vault_config: Path, template_vault: Path
) -> None:
    before = footprint(template_vault)

    answered = person_only_writers_called_as(declaration, template_vault)

    assert answered["autonomy"] == "ACCESS_DENIED"
    assert footprint(template_vault) == before
