"""A vault charter's dry run: what an approval would store, said without writing anything."""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from support.vault import git_status_porcelain, run_git

from knotica.core.goals.record import SCHEMA_VERSION
from knotica.core.lock import LOCK_RELATIVE_PATH, vault_lock
from knotica.core.operations.vault_charter_approve import Changes, CharterPlan, PlanProblem, plan
from knotica.core.principal import Principal
from knotica.core.vault_charter import (
    CHARTER_PATH,
    FIELDS,
    RULES,
    VaultCharter,
    VaultKind,
    render,
)
from knotica.core.vcs import VaultVcs
from knotica.store.local import LocalFSStore

OWNER = Principal("human", "owner", "cli")
EARLIER = "2026-12-01T09:00:00Z"
THE_CHECKOUT_FIX = "Check out {default} in the vault and call again."


def a_draft(**changes: Any) -> dict[str, Any]:
    draft: dict[str, Any] = {
        "kind": "subject",
        "summary": "Agent memory systems and how they are evaluated.",
        "covers": ["agent memory", "retrieval benchmarks"],
        "leaves_out": ["model training"],
        "owner_words": "I keep what I read about agents that remember.",
    }
    draft.update(changes)
    return draft


def stored_charter(**changes: Any) -> VaultCharter:
    fields: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "kind": VaultKind.SUBJECT,
        "summary": "Agent memory systems and how they are evaluated.",
        "covers": ("agent memory", "retrieval benchmarks"),
        "leaves_out": ("model training",),
        "owner_words": "I keep what I read about agents that remember.",
        "approved_at": EARLIER,
        "approved_by": Principal("human", "earlier-owner", "cli"),
    }
    fields.update(changes)
    return VaultCharter(**fields)


def commit_charter_text(vault: Path, text: str) -> None:
    (vault / CHARTER_PATH).parent.mkdir(parents=True, exist_ok=True)
    (vault / CHARTER_PATH).write_text(text, encoding="utf-8")
    run_git(vault, "add", "--", CHARTER_PATH)
    run_git(vault, "commit", "-q", "-m", "by hand: the charter")


def plan_of(
    vault: Path,
    drafted: dict[str, Any] | None,
    *,
    clock: Callable[[], datetime] | None = None,
    principal: Principal = OWNER,
) -> CharterPlan:
    return plan(
        LocalFSStore(vault),
        VaultVcs(vault),
        drafted,
        principal,
        clock or (lambda: datetime(2026, 12, 21, 10, 0, 0, tzinfo=UTC)),
    )


def by_kind(answer: CharterPlan) -> dict[str, str]:
    return {problem.kind: problem.where for problem in answer.problems}


# --- nothing drafted, and drafts that break a rule ---------------------------------------


def test_nothing_drafted_answers_the_rules_and_what_is_missing(template_vault: Path) -> None:
    answer = plan_of(template_vault, None)

    assert answer.rules == RULES
    assert {problem.where for problem in answer.problems} == {
        "kind",
        "summary",
        "covers",
        "owner_words",
    }
    assert answer.draft is None
    assert not answer.would_commit


@pytest.mark.parametrize("field", ["kind", "summary", "covers", "owner_words"])
def test_a_draft_missing_one_field_gets_one_problem_naming_it(
    template_vault: Path, field: str
) -> None:
    draft = a_draft()
    del draft[field]

    answer = plan_of(template_vault, draft)

    assert [problem.where for problem in answer.problems] == [field]
    assert answer.problems[0].kind == "field_empty"
    assert answer.draft is None and not answer.would_commit


def test_a_draft_without_leaves_out_is_valid(template_vault: Path) -> None:
    draft = a_draft()
    del draft["leaves_out"]

    answer = plan_of(template_vault, draft)

    assert answer.problems == () and answer.draft is not None
    assert answer.draft.leaves_out == ()


def test_a_kind_that_is_not_one_of_the_three_is_a_problem_of_the_draft(
    template_vault: Path,
) -> None:
    answer = plan_of(template_vault, a_draft(kind="team"))

    assert by_kind(answer) == {"kind_unknown": "kind"}


@pytest.mark.parametrize(
    ("changed", "kind", "where"),
    [
        pytest.param(
            {"extra_field": "x"}, "field_unknown", "extra_field", id="a-key-it-may-not-hold"
        ),
        pytest.param({"covers": ["a", "a"]}, "item_repeated", "covers[1]", id="a-repeated-entry"),
        pytest.param({"covers": ["a\nb"]}, "item_has_line_break", "covers[0]", id="a-line-break"),
        pytest.param({"summary": "x" * 5000}, "field_too_long", "summary", id="a-long-summary"),
    ],
)
def test_each_rule_a_draft_can_break_is_one_problem_where_it_was_broken(
    template_vault: Path, changed: dict[str, Any], kind: str, where: str
) -> None:
    answer = plan_of(template_vault, a_draft(**changed))

    assert [(p.kind, p.where) for p in answer.problems] == [(kind, where)]
    assert answer.draft is None


def test_the_problems_of_a_draft_are_listed_in_the_order_of_the_rules(template_vault: Path) -> None:
    answer = plan_of(template_vault, {"owner_words": "x", "kind": "team", "extra_field": 1})

    assert [problem.where for problem in answer.problems] == [
        "kind",
        "summary",
        "covers",
        "extra_field",
    ]


# --- the draft, as an apply would store it -----------------------------------------------


def test_a_valid_draft_on_a_vault_with_no_charter_is_new_and_would_commit(
    template_vault: Path,
) -> None:
    answer = plan_of(template_vault, a_draft())

    assert answer.problems == ()
    assert (answer.changes.state, answer.changes.fields) == ("new", ())
    assert answer.would_commit
    assert answer.draft == VaultCharter(
        schema_version=SCHEMA_VERSION,
        kind=VaultKind.SUBJECT,
        summary=a_draft()["summary"],
        covers=("agent memory", "retrieval benchmarks"),
        leaves_out=("model training",),
        owner_words=a_draft()["owner_words"],
        approved_at="2026-12-21T10:00:00Z",
        approved_by=OWNER,
    )


def test_the_stamp_is_the_callers_principal_and_the_time_of_one_reading_of_the_clock(
    template_vault: Path,
) -> None:
    readings: list[datetime] = []

    def clock() -> datetime:
        readings.append(
            datetime(2026, 12, 21, 10, 0, 0, tzinfo=UTC) + timedelta(minutes=len(readings))
        )
        return readings[-1]

    caller = Principal("agent", "claude", "mcp")
    before = clock()
    answer = plan_of(template_vault, a_draft(), clock=clock, principal=caller)
    after = clock()

    assert len(readings) == 3
    assert answer.draft is not None
    assert answer.draft.approved_by == caller
    stamped = datetime.strptime(answer.draft.approved_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    assert before < stamped < after


def test_the_time_is_read_in_utc_whatever_the_zone_the_clock_gives(template_vault: Path) -> None:
    answer = plan_of(
        template_vault,
        a_draft(),
        clock=lambda: datetime(2026, 12, 21, 12, 0, 0, tzinfo=timezone(timedelta(hours=2))),
    )

    assert answer.draft is not None and answer.draft.approved_at == "2026-12-21T10:00:00Z"


def test_the_same_fields_as_the_stored_charter_are_unchanged_and_would_not_commit(
    template_vault: Path,
) -> None:
    commit_charter_text(template_vault, render(stored_charter()))

    answer = plan_of(template_vault, a_draft())

    assert answer.problems == ()
    assert (answer.changes.state, answer.changes.fields) == ("unchanged", ())
    assert not answer.would_commit
    assert answer.draft is not None


@pytest.mark.parametrize(
    ("changed", "fields"),
    [
        pytest.param({"covers": ["agent memory", "evaluation"]}, ("covers",), id="one-entry"),
        pytest.param({"kind": "project"}, ("kind",), id="the-kind"),
        pytest.param(
            {"owner_words": "Other words.", "kind": "personal", "summary": "Another summary."},
            ("kind", "summary", "owner_words"),
            id="three-fields-in-the-rules-order",
        ),
    ],
)
def test_a_draft_that_differs_from_the_stored_one_names_the_fields_in_the_rules_order(
    template_vault: Path, changed: dict[str, Any], fields: tuple[str, ...]
) -> None:
    commit_charter_text(template_vault, render(stored_charter()))

    answer = plan_of(template_vault, a_draft(**changed))

    assert (answer.changes.state, answer.changes.fields) == ("replaced", fields)
    assert answer.would_commit
    assert [name for name in FIELDS if name in fields] == list(fields)


def test_a_field_the_stored_record_holds_beyond_the_ones_known_stays_in_the_draft(
    template_vault: Path,
) -> None:
    commit_charter_text(template_vault, render(stored_charter(extra={"reviewed_by": "someone"})))

    answer = plan_of(template_vault, a_draft(summary="A new summary."))

    assert answer.draft is not None and dict(answer.draft.extra) == {"reviewed_by": "someone"}


# --- a stored charter an apply would refuse: the refusal is the apply's ------------------


def test_a_stored_charter_of_a_newer_version_does_not_add_a_problem(template_vault: Path) -> None:
    commit_charter_text(template_vault, render(stored_charter(schema_version=SCHEMA_VERSION + 1)))

    answer = plan_of(template_vault, a_draft())

    assert answer.problems == () and answer.draft is not None


def test_a_malformed_stored_charter_does_not_add_a_problem(template_vault: Path) -> None:
    commit_charter_text(template_vault, '{"kind": ')

    answer = plan_of(template_vault, a_draft())

    assert answer.problems == () and answer.draft is not None
    assert (answer.changes.state, answer.changes.fields) == ("replaced", FIELDS)


def test_a_link_at_the_charters_place_does_not_add_a_problem(template_vault: Path) -> None:
    (template_vault / ".knotica").mkdir(exist_ok=True)
    os.symlink("elsewhere.json", template_vault / CHARTER_PATH)

    answer = plan_of(template_vault, a_draft())

    assert answer.problems == () and answer.draft is not None


# --- the checkout ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("checkout", "standing"),
    [
        pytest.param(("-b", "side"), "has side checked out", id="another-branch"),
        pytest.param(("--detach",), "has a detached head", id="detached-head"),
    ],
)
def test_a_vault_off_its_default_branch_is_one_problem_that_stops_a_valid_draft(
    template_vault: Path, checkout: tuple[str, ...], standing: str
) -> None:
    default = VaultVcs(template_vault).default_branch()
    run_git(template_vault, "checkout", "-q", *checkout)

    answer = plan_of(template_vault, a_draft())

    (problem,) = answer.problems
    assert problem.kind == "checkout_off_default" and problem.where == "vault"
    assert problem.message == f"{template_vault.name} {standing}, not its default branch {default}."
    assert problem.fix == THE_CHECKOUT_FIX.format(default=default)
    assert answer.draft is None and not answer.would_commit


def test_the_checkout_problem_comes_after_the_drafts_own_problems(template_vault: Path) -> None:
    run_git(template_vault, "checkout", "-q", "-b", "side")

    answer = plan_of(template_vault, None)

    assert [problem.kind for problem in answer.problems][-1] == "checkout_off_default"
    assert len(answer.problems) == 5


def test_a_vault_on_its_default_branch_raises_no_checkout_problem(template_vault: Path) -> None:
    answer = plan_of(template_vault, a_draft())

    assert "checkout_off_default" not in by_kind(answer)


# --- it writes nothing and takes no lock -------------------------------------------------


def test_the_dry_run_answers_while_another_holder_has_the_vaults_lock(template_vault: Path) -> None:
    with vault_lock(template_vault, 0):
        answer = plan_of(template_vault, a_draft())

    assert answer.would_commit


def test_the_dry_run_leaves_no_lock_file(template_vault: Path) -> None:
    assert not (template_vault / LOCK_RELATIVE_PATH).exists()

    plan_of(template_vault, a_draft())

    assert not (template_vault / LOCK_RELATIVE_PATH).exists()


def vault_state(vault: Path) -> tuple[str, ...]:
    return (
        git_status_porcelain(vault),
        run_git(vault, "for-each-ref"),
        run_git(vault, "ls-files", "--stage"),
        run_git(vault, "rev-parse", "HEAD"),
        run_git(vault, "stash", "list"),
    )


@pytest.mark.parametrize("drafted", [None, a_draft(), a_draft(kind="team")], ids=str)
def test_no_file_ref_or_index_entry_changes(template_vault: Path, drafted: Any) -> None:
    commit_charter_text(template_vault, render(stored_charter()))
    before = vault_state(template_vault)

    plan_of(template_vault, drafted)

    assert vault_state(template_vault) == before


def test_a_plan_is_a_draft_with_no_problem_or_a_problem_with_no_draft(
    template_vault: Path,
) -> None:
    nothing = Changes("unchanged", ())
    problem = PlanProblem("checkout_off_default", "vault", "m", "f")
    drafted = plan_of(template_vault, a_draft()).draft

    with pytest.raises(ValueError, match="exactly when no problem stands"):
        CharterPlan(problems=(), draft=None, changes=nothing)
    with pytest.raises(ValueError, match="exactly when no problem stands"):
        CharterPlan(problems=(problem,), draft=drafted, changes=nothing)
