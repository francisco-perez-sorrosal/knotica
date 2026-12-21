"""Acceptance: a vault's charter is approved on the vault's default branch only.

While the vault's checkout is on another branch, or its head is detached, the dry run says so
in one problem and answers that it would not commit, and a person's apply is refused on the
tool and on the command line, with no commit on any branch and the checkout and every ref as
they were. Once the default branch is checked out, the same apply commits the charter there.

The scratch vault is the template vault the fixtures build, configured under a name that is
no branch's, so a message naming the vault is told apart from one naming the branch.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from drivers.session_protocol import _cli_reply
from drivers.session_world import written_state
from drivers.vault_catalog_acts import (
    A_PERSON,
    APPLY,
    CHARTER_ACT,
    CLI,
    KIND,
    MCP,
    VAULT_CHARTER,
    charter_act,
    run_act_on_the_command_line,
    stored_form,
)
from drivers.vault_catalog_answers import drafted
from drivers.vault_catalog_world import configure
from support.vault import run_git

VAULT = "keel"


@pytest.fixture
def vault(vault_config: Path, template_vault: Path) -> Path:
    """The template vault, configured as ``keel``, the default."""
    configure(vault_config, {VAULT: template_vault})
    return template_vault


def a_draft() -> dict[str, Any]:
    return {
        KIND: "subject",
        "summary": "What agents keep between sessions.",
        "covers": ["workflow memory", "retrieval of past sessions"],
        "leaves_out": ["model fine-tuning"],
        "owner_words": "I keep this vault to remember how agents remember.",
    }


def _default_branch(vault: Path) -> str:
    return run_git(vault, "symbolic-ref", "--short", "HEAD").strip()


def _on_another_branch(vault: Path) -> str:
    """The checkout moved to a branch of its own; the word that names what is checked out."""
    run_git(vault, "checkout", "-q", "-b", "elsewhere")
    return "elsewhere"


def _detached(vault: Path) -> str:
    """The head detached at the default branch's tip; the word that names what is checked out."""
    run_git(vault, "checkout", "-q", "--detach")
    return "detached"


OFF_THE_DEFAULT = [
    pytest.param(_on_another_branch, id="another-branch"),
    pytest.param(_detached, id="detached-head"),
]


def _names_the_vault_the_checkout_and_the_default(
    said: str, checked_out: str, default: str
) -> bool:
    return VAULT in said and checked_out in said.lower() and default in said


def _refused_apply(surface: str) -> tuple[str | None, str]:
    """A person's apply of the draft on ``surface``: the refusal's code and what it says. The
    command line prints no document for a refusal, so there ``INVALID_ARGUMENT`` is its exit
    status 1, and the refusal's cause is read from its words."""
    if surface == MCP:
        reply = charter_act(VAULT, a_draft(), mode=APPLY, declaration=A_PERSON)
        assert reply.refused, f"the apply was not refused: {reply.text}"
        return reply.code, reply.message
    arguments = {"vault": VAULT, "mode": APPLY, "draft": a_draft()}
    run = run_act_on_the_command_line(CHARTER_ACT, arguments, A_PERSON)
    reply = _cli_reply(run)
    assert reply.refused, f"the apply was not refused: {reply.text}"
    code = reply.code or ("INVALID_ARGUMENT" if run.returncode == 1 else f"exit {run.returncode}")
    return code, run.stdout + run.stderr


@pytest.mark.parametrize("leave_the_default", OFF_THE_DEFAULT)
def test_a_dry_run_off_the_default_branch_answers_one_problem_naming_it_and_would_not_commit(
    leave_the_default: Callable[[Path], str], vault: Path
) -> None:
    default = _default_branch(vault)
    checked_out = leave_the_default(vault)

    answered = drafted(charter_act(VAULT, a_draft()))

    assert len(answered.problems) == 1, answered.problems
    (problem,) = answered.problems
    assert _names_the_vault_the_checkout_and_the_default(problem.message, checked_out, default), (
        problem.message
    )
    assert default in problem.fix and "check" in problem.fix.lower(), problem.fix
    assert answered.would_commit is False


@pytest.mark.parametrize("surface", [MCP, CLI])
@pytest.mark.parametrize("leave_the_default", OFF_THE_DEFAULT)
def test_a_persons_apply_off_the_default_branch_is_refused_naming_it_and_writes_on_no_branch(
    leave_the_default: Callable[[Path], str], surface: str, vault: Path
) -> None:
    default = _default_branch(vault)
    checked_out = leave_the_default(vault)
    before = written_state(vault)

    code, said = _refused_apply(surface)

    assert code == "INVALID_ARGUMENT", (code, said)
    assert _names_the_vault_the_checkout_and_the_default(said, checked_out, default), said
    assert written_state(vault) == before


@pytest.mark.parametrize("leave_the_default", OFF_THE_DEFAULT)
def test_after_the_default_branch_is_checked_out_the_same_apply_commits_the_charter_there(
    leave_the_default: Callable[[Path], str], vault: Path
) -> None:
    default = _default_branch(vault)
    leave_the_default(vault)
    charter_act(VAULT, a_draft(), mode=APPLY, declaration=A_PERSON)
    run_git(vault, "checkout", "-q", default)
    tip = run_git(vault, "rev-parse", f"refs/heads/{default}").strip()

    answered = drafted(charter_act(VAULT, a_draft(), mode=APPLY, declaration=A_PERSON))

    assert answered.committed is True, answered
    assert run_git(vault, "rev-parse", f"refs/heads/{default}").strip() == answered.commit
    assert run_git(vault, "rev-parse", f"{answered.commit}^").strip() == tip
    stored = json.loads(run_git(vault, "show", f"{default}:{VAULT_CHARTER}"))
    expected = stored_form(a_draft())
    assert {name: stored.get(name) for name in expected} == expected, stored
