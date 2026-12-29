"""A vault charter's apply: one commit on the default branch, made by a person or refused whole."""

from __future__ import annotations

import contextlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from support.vault import git_status_porcelain, run_git

from knotica.core import format_level, transaction
from knotica.core.access import SHIPPED_POLICY, Policy
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.goals.record import SCHEMA_VERSION
from knotica.core.lock import LOCK_RELATIVE_PATH, vault_lock
from knotica.core.operation_classes import TransactionOperation, read_trailer_block
from knotica.core.operations.vault_charter_approve import CharterApplied, apply, plan
from knotica.core.principal import Principal, parse_declaration
from knotica.core.vault_charter import CHARTER_PATH, VaultCharter, VaultKind, render
from knotica.core.vcs import VaultVcs
from knotica.core.writer_floor import FLOOR_PATH
from knotica.store.local import LocalFSStore

DECLARED = parse_declaration("human", "fran", surface="mcp")
UNDECLARED = parse_declaration("", "", surface="mcp")
OWNER = Principal("human", "owner", "cli")
NOT_PEOPLE = [
    pytest.param(Principal("agent", "an-agent", "mcp"), id="agent"),
    pytest.param(Principal("gate", "a-gate", "loop"), id="gate"),
    pytest.param(Principal("policy", "a-policy", "loop"), id="policy"),
]
NOW = datetime(2026, 12, 21, 10, 0, 0, tzinfo=UTC)
NOW_TEXT = "2026-12-21T10:00:00Z"
EARLIER = "2026-12-01T09:00:00Z"
OFF_THE_DEFAULT = [
    pytest.param(("-b", "side"), "side checked out", id="another-branch"),
    pytest.param(("--detach",), "a detached head", id="detached-head"),
]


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


def commit_by_hand(vault: Path, path: str, data: bytes) -> None:
    (vault / path).parent.mkdir(parents=True, exist_ok=True)
    (vault / path).write_bytes(data)
    run_git(vault, "add", "--", path)
    run_git(vault, "commit", "-q", "-m", f"by hand: {path}")


def commit_charter_text(vault: Path, text: str) -> None:
    commit_by_hand(vault, CHARTER_PATH, text.encode("utf-8"))


def apply_of(
    vault: Path,
    drafted: dict[str, Any] | None,
    *,
    principal: Principal = OWNER,
    clock: Callable[[], datetime] = lambda: NOW,
    name: str | None = None,
) -> CharterApplied:
    return apply(LocalFSStore(vault), VaultVcs(vault), drafted, principal, clock, vault=name)


def refusal_of(vault: Path, drafted: dict[str, Any] | None, **how: Any) -> KnoticaError:
    with pytest.raises(KnoticaError) as refused:
        apply_of(vault, drafted, **how)
    return refused.value


def vault_state(vault: Path) -> tuple[str, ...]:
    """Every ref, the index, the working tree's status and the charter's bytes."""
    held = vault / CHARTER_PATH
    return (
        git_status_porcelain(vault),
        run_git(vault, "for-each-ref"),
        run_git(vault, "ls-files", "--stage"),
        run_git(vault, "rev-parse", "HEAD"),
        held.read_bytes().hex() if held.is_file() and not held.is_symlink() else "",
    )


def commits_on(vault: Path) -> int:
    return int(run_git(vault, "rev-list", "--all", "--count").strip())


def files_of_the_last_commit(vault: Path) -> set[str]:
    return set(run_git(vault, "diff", "--name-only", "HEAD~1", "HEAD").split())


def stored_json(vault: Path) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads((vault / CHARTER_PATH).read_text(encoding="utf-8"))
    return loaded


def locks_folder(vault: Path) -> Path:
    return (vault / LOCK_RELATIVE_PATH).parent


# --- a person's apply ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "person",
    [pytest.param(DECLARED, id="declared-human"), pytest.param(UNDECLARED, id="undeclared")],
)
def test_a_persons_apply_makes_exactly_one_commit_on_the_default_branch(
    template_vault: Path, person: Principal
) -> None:
    default = VaultVcs(template_vault).default_branch()
    before = commits_on(template_vault)

    applied = apply_of(template_vault, a_draft(), principal=person)

    assert commits_on(template_vault) == before + 1
    assert (
        applied.committed
        and applied.commit == run_git(template_vault, "rev-parse", default).strip()
    )
    assert VaultVcs(template_vault).current_branch() == default


@pytest.mark.parametrize(
    "person",
    [pytest.param(DECLARED, id="declared-human"), pytest.param(UNDECLARED, id="undeclared")],
)
def test_the_stored_charter_carries_the_clocks_time_and_the_callers_principal(
    template_vault: Path, person: Principal
) -> None:
    applied = apply_of(template_vault, a_draft(), principal=person)

    stored = stored_json(template_vault)
    assert stored["approved_at"] == NOW_TEXT
    assert stored["approved_by"] == {"kind": "human", "id": person.id, "surface": "mcp"}
    assert applied.plan.draft is not None
    written = (template_vault / CHARTER_PATH).read_text(encoding="utf-8")
    assert written == render(applied.plan.draft)


def test_the_undeclared_caller_is_stamped_as_the_owner(template_vault: Path) -> None:
    apply_of(template_vault, a_draft(), principal=UNDECLARED)

    assert stored_json(template_vault)["approved_by"]["id"] == "owner"


@pytest.mark.parametrize(
    "person",
    [pytest.param(DECLARED, id="declared-human"), pytest.param(UNDECLARED, id="undeclared")],
)
def test_the_commit_names_the_callers_principal_and_the_charters_own_operation(
    template_vault: Path, person: Principal
) -> None:
    apply_of(template_vault, a_draft(), principal=person)

    recorded = read_trailer_block(run_git(template_vault, "log", "-1", "--format=%B"))
    assert recorded is not None
    assert recorded.operation is TransactionOperation.VAULT_CHARTER_APPROVE
    assert recorded.principal == person


@pytest.mark.parametrize(
    "person",
    [pytest.param(DECLARED, id="declared-human"), pytest.param(UNDECLARED, id="undeclared")],
)
def test_the_commit_holds_the_charter_and_the_log_and_nothing_else(
    template_vault: Path, person: Principal
) -> None:
    apply_of(template_vault, a_draft(), principal=person)

    assert files_of_the_last_commit(template_vault) == {CHARTER_PATH, "log.md"}
    assert git_status_porcelain(template_vault) == ""


@pytest.mark.usefixtures("no_floor")
def test_on_a_vault_with_no_format_record_the_commit_also_holds_the_floors_record_alone(
    template_vault: Path,
) -> None:
    apply_of(template_vault, a_draft())

    assert files_of_the_last_commit(template_vault) == {CHARTER_PATH, "log.md", FLOOR_PATH}
    assert git_status_porcelain(template_vault) == ""


def test_the_answer_is_the_plan_made_where_the_commit_was_made(template_vault: Path) -> None:
    applied = apply_of(template_vault, a_draft())

    assert applied.plan.problems == () and applied.plan.would_commit
    assert (applied.plan.changes.state, applied.plan.changes.fields) == ("new", ())


def test_the_clock_is_read_once_for_the_whole_apply(template_vault: Path) -> None:
    readings: list[datetime] = []

    def clock() -> datetime:
        readings.append(NOW)
        return NOW

    apply_of(template_vault, a_draft(), clock=clock)

    assert len(readings) == 1


# --- revising: equal, one entry, the kind ---------------------------------------------------


def test_an_apply_equal_to_the_stored_charter_commits_nothing_and_keeps_the_stamp(
    template_vault: Path,
) -> None:
    commit_charter_text(template_vault, render(stored_charter()))
    before = vault_state(template_vault)

    applied = apply_of(template_vault, a_draft())

    assert (applied.committed, applied.commit) == (False, None)
    assert applied.plan.changes.state == "unchanged"
    assert vault_state(template_vault) == before
    assert stored_json(template_vault)["approved_at"] == EARLIER


@pytest.mark.parametrize(
    ("changed", "field"),
    [
        pytest.param({"covers": ["agent memory", "memory benchmarks"]}, "covers", id="one-entry"),
        pytest.param({"kind": "project"}, "kind", id="the-kind"),
    ],
)
def test_a_changed_field_replaces_the_whole_charter_with_a_new_stamp_in_one_commit(
    template_vault: Path, changed: dict[str, Any], field: str
) -> None:
    commit_charter_text(template_vault, render(stored_charter()))
    before = commits_on(template_vault)

    applied = apply_of(template_vault, a_draft(**changed), principal=DECLARED)

    assert commits_on(template_vault) == before + 1 and applied.committed
    assert (applied.plan.changes.state, applied.plan.changes.fields) == ("replaced", (field,))
    stored = stored_json(template_vault)
    assert stored[field] == changed[field]
    assert (stored["approved_at"], stored["approved_by"]["id"]) == (NOW_TEXT, "fran")


def test_a_field_this_build_does_not_know_is_kept_through_a_summary_change(
    template_vault: Path,
) -> None:
    held = json.loads(render(stored_charter()))
    held["written_by_a_later_tool"] = {"kept": ["as", "it", "was"]}
    commit_charter_text(template_vault, json.dumps(held))

    apply_of(template_vault, a_draft(summary="What agents keep between sessions."))

    stored = stored_json(template_vault)
    assert stored["summary"] == "What agents keep between sessions."
    assert stored["written_by_a_later_tool"] == {"kept": ["as", "it", "was"]}


# --- who may apply ---------------------------------------------------------------------------


@pytest.mark.parametrize("principal", NOT_PEOPLE)
def test_a_principal_that_is_not_a_person_is_refused_writing_nothing(
    template_vault: Path, principal: Principal
) -> None:
    before = vault_state(template_vault)

    refused = refusal_of(template_vault, a_draft(), principal=principal)

    assert refused.code is ErrorCode.ACCESS_DENIED
    assert vault_state(template_vault) == before
    assert not locks_folder(template_vault).exists()


@pytest.mark.parametrize("principal", NOT_PEOPLE)
def test_the_refusal_says_approving_is_a_persons_act_and_never_to_declare_another(
    template_vault: Path, principal: Principal
) -> None:
    refused = refusal_of(template_vault, a_draft(), principal=principal, name="keel")

    said = f"{refused.message} {refused.fix}".lower()
    assert "approving a vault's charter is a person's act" in said and "ask the person" in said
    assert "keel" in refused.fix
    assert not any(words in said for words in ("principal_kind", "--principal-kind", "as human"))


def test_an_agent_a_policy_grants_the_instrument_is_still_refused_where_the_commit_is_made(
    template_vault: Path,
) -> None:
    grants = dict(SHIPPED_POLICY.grants)
    grants["agent"] = grants["agent"] | {"instrument"}
    assert Policy(grants).holds("agent", "instrument")
    before = vault_state(template_vault)

    refused = refusal_of(template_vault, a_draft(), principal=Principal("agent", "a", "mcp"))

    assert refused.code is ErrorCode.ACCESS_DENIED
    assert vault_state(template_vault) == before and not locks_folder(template_vault).exists()


def test_a_non_person_is_refused_before_its_drafts_problems_are_named(template_vault: Path) -> None:
    refused = refusal_of(
        template_vault, a_draft(summary=""), principal=Principal("agent", "a", "mcp")
    )

    assert refused.code is ErrorCode.ACCESS_DENIED


# --- refused before the lock: problems, a merge -----------------------------------------------


def no_lock(vault: Path) -> contextlib.AbstractContextManager[None]:
    return contextlib.nullcontext()


def lock_held(vault: Path) -> contextlib.AbstractContextManager[None]:
    return vault_lock(vault, 0)


@pytest.mark.parametrize(
    "lock", [pytest.param(no_lock, id="lock-free"), pytest.param(lock_held, id="lock-held")]
)
def test_an_apply_with_problems_is_refused_naming_the_first_and_how_many(
    template_vault: Path, lock: Callable[[Path], contextlib.AbstractContextManager[None]]
) -> None:
    bad = a_draft(summary="", covers=[])
    problems = plan(LocalFSStore(template_vault), VaultVcs(template_vault), bad, OWNER, lambda: NOW)
    before = vault_state(template_vault)

    with lock(template_vault):
        refused = refusal_of(template_vault, bad)

    assert refused.code is ErrorCode.INVALID_ARGUMENT
    first = problems.problems[0]
    assert f"{first.where}: {first.message}" in refused.message
    assert f"{len(problems.problems)} problems" in refused.message
    assert vault_state(template_vault) == before


def test_a_refusal_for_problems_leaves_no_lock_file(template_vault: Path) -> None:
    refusal_of(template_vault, a_draft(kind="team"))

    assert not locks_folder(template_vault).exists()


def test_the_refusal_names_the_vault_by_the_name_it_was_called_with(template_vault: Path) -> None:
    refused = refusal_of(template_vault, a_draft(kind="team"), name="keel")

    assert refused.message.startswith("Approving keel's charter failed because")


def merge_in_progress(vault: Path) -> None:
    """A merge stopped on a conflict in a file of the vault's that git does not merge by union."""
    default = VaultVcs(vault).default_branch()
    run_git(vault, "checkout", "-q", "-b", "theirs")
    commit_by_hand(vault, "SCHEMA.md", b"Theirs.\n")
    run_git(vault, "checkout", "-q", default)
    commit_by_hand(vault, "SCHEMA.md", b"Ours.\n")
    with pytest.raises(RuntimeError, match="rc=1"):
        run_git(vault, "merge", "-q", "theirs")
    assert (vault / ".git" / "MERGE_HEAD").exists(), "the merge was meant to stop on its conflict"


def test_an_apply_with_a_merge_in_progress_is_refused_and_leaves_the_merge(
    template_vault: Path,
) -> None:
    merge_in_progress(template_vault)
    before = vault_state(template_vault)

    refused = refusal_of(template_vault, a_draft(), name="keel")

    assert refused.code is ErrorCode.GIT_ERROR
    assert refused.message == (
        "Approving keel's charter failed because a merge is in progress in keel."
    )
    assert "merge" in refused.fix.lower() and "person" in refused.fix.lower()
    assert (template_vault / ".git" / "MERGE_HEAD").exists(), "the merge is no longer in progress"
    assert vault_state(template_vault) == before


# --- refused by the transaction: the lock, the floor --------------------------------------------


@pytest.fixture
def short_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """The transaction waits a tenth of a second for the lock instead of its five."""

    def waiting_briefly(root: Any, timeout: float) -> Any:
        return vault_lock(root, timeout=0.1)

    monkeypatch.setattr("knotica.core.transaction.vault_lock", waiting_briefly)


@pytest.mark.usefixtures("short_wait")
def test_a_valid_draft_with_the_lock_held_past_its_wait_answers_lock_busy(
    template_vault: Path,
) -> None:
    with vault_lock(template_vault, 0):
        before = vault_state(template_vault)
        refused = refusal_of(template_vault, a_draft())

    assert refused.code is ErrorCode.LOCK_BUSY
    assert vault_state(template_vault) == before


def test_a_vault_whose_writer_floor_is_above_this_build_answers_writer_floor(
    template_vault: Path,
) -> None:
    above = int(format_level.FORMAT_LEVEL) + 1
    commit_by_hand(template_vault, FLOOR_PATH, json.dumps({"writer_floor": above}).encode())
    before = vault_state(template_vault)

    refused = refusal_of(template_vault, a_draft())

    assert refused.code is ErrorCode.WRITER_FLOOR
    assert vault_state(template_vault) == before


# --- the checkout ------------------------------------------------------------------------------


@pytest.mark.parametrize(("checkout", "standing"), OFF_THE_DEFAULT)
def test_an_apply_off_the_default_branch_is_refused_and_writes_on_no_branch(
    template_vault: Path, checkout: tuple[str, ...], standing: str
) -> None:
    default = VaultVcs(template_vault).default_branch()
    run_git(template_vault, "checkout", "-q", *checkout)
    before = vault_state(template_vault)

    refused = refusal_of(template_vault, a_draft(), name="keel")

    assert refused.code is ErrorCode.INVALID_ARGUMENT
    assert f"keel has {standing}, not its default branch {default}." in refused.message
    assert refused.fix == f"Check out {default} in the vault and call again."
    assert vault_state(template_vault) == before


def test_the_dry_run_names_the_vault_by_the_name_it_was_called_with(template_vault: Path) -> None:
    run_git(template_vault, "checkout", "-q", "-b", "side")

    planned = plan(
        LocalFSStore(template_vault),
        VaultVcs(template_vault),
        a_draft(),
        OWNER,
        lambda: NOW,
        vault="keel",
    )

    assert planned.problems[0].message.startswith("keel has side checked out")


@contextlib.contextmanager
def before_the_lock(monkeypatch: pytest.MonkeyPatch, act: Callable[[], object]) -> Iterator[None]:
    """Run ``act`` after the apply's first look, as its transaction goes to take the lock."""
    taking = transaction.vault_lock

    def acting_then_taking(root: Any, timeout: float) -> Any:
        act()
        return taking(root, timeout=timeout)

    monkeypatch.setattr(transaction, "vault_lock", acting_then_taking)
    yield


def test_a_merge_begun_while_the_apply_waits_for_the_lock_is_refused_and_left_in_progress(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    begun: list[tuple[str, ...]] = []

    def begin_a_merge() -> None:
        merge_in_progress(template_vault)
        begun.append(vault_state(template_vault))

    with before_the_lock(monkeypatch, begin_a_merge):
        refused = refusal_of(template_vault, a_draft(), name="keel")

    assert refused.code is ErrorCode.GIT_ERROR
    assert refused.message == (
        "Approving keel's charter failed because a merge is in progress in keel."
    )
    assert (template_vault / ".git" / "MERGE_HEAD").exists(), "the merge was aborted"
    assert vault_state(template_vault) == begun[0]
    with vault_lock(template_vault, 0):
        pass  # the refusal under the lock released it


@pytest.mark.parametrize(("checkout", "standing"), OFF_THE_DEFAULT)
def test_a_checkout_that_moves_between_the_look_and_the_lock_is_refused_with_the_plans_words(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch, checkout: tuple[str, ...], standing: str
) -> None:
    default = VaultVcs(template_vault).default_branch()
    before = commits_on(template_vault)

    with before_the_lock(monkeypatch, lambda: run_git(template_vault, "checkout", "-q", *checkout)):
        refused = refusal_of(template_vault, a_draft(), name="keel")

    assert refused.code is ErrorCode.INVALID_ARGUMENT
    assert f"keel has {standing}, not its default branch {default}." in refused.message
    assert commits_on(template_vault) == before, "a commit was made on some branch"
    assert not (template_vault / CHARTER_PATH).exists()


# --- what is stored at the charter's place -----------------------------------------------------


def test_a_link_at_the_charters_place_is_refused_and_left_as_it_is(template_vault: Path) -> None:
    (template_vault / ".knotica").mkdir(exist_ok=True)
    os.symlink("elsewhere.json", template_vault / CHARTER_PATH)
    run_git(template_vault, "add", "--", CHARTER_PATH)
    run_git(template_vault, "commit", "-q", "-m", "by hand: a link")
    before = vault_state(template_vault)

    refused = refusal_of(template_vault, a_draft(), name="keel")

    assert refused.code is ErrorCode.INVALID_FRONTMATTER
    assert "keel's charter cannot be read (read_failed" in refused.message
    assert os.readlink(template_vault / CHARTER_PATH) == "elsewhere.json"
    assert vault_state(template_vault) == before


def test_a_charter_a_newer_knotica_wrote_is_refused_and_its_bytes_unchanged(
    template_vault: Path,
) -> None:
    held = json.loads(render(stored_charter(schema_version=SCHEMA_VERSION + 1)))
    held["written_by_a_newer_build"] = "yes"
    commit_charter_text(template_vault, json.dumps(held))
    before = vault_state(template_vault)

    refused = refusal_of(template_vault, a_draft(summary="Something else."), name="keel")

    assert refused.code is ErrorCode.INVALID_FRONTMATTER
    assert refused.message == (
        "Approving keel's charter failed because keel's charter was written by a newer"
        f" knotica (schema_version {SCHEMA_VERSION + 1})."
    )
    assert refused.fix == "Approve it with that newer knotica."
    assert vault_state(template_vault) == before
    assert not locks_folder(template_vault).exists()


@pytest.mark.parametrize(
    "text",
    [
        pytest.param('{"kind": ', id="not-json"),
        pytest.param(render(stored_charter()).replace('"subject"', '"team"'), id="kind-team"),
        pytest.param(
            render(stored_charter(covers=tuple(f"area {n}" for n in range(13)))),
            id="thirteen-covers",
        ),
    ],
)
def test_a_malformed_charter_is_refused_and_its_bytes_unchanged(
    template_vault: Path, text: str
) -> None:
    commit_charter_text(template_vault, text)
    before = vault_state(template_vault)

    refused = refusal_of(template_vault, a_draft(), name="keel")

    assert refused.code is ErrorCode.INVALID_FRONTMATTER
    assert "keel's charter cannot be read (malformed" in refused.message
    assert ".knotica/charter.json" in refused.fix and "person" in refused.fix.lower()
    assert vault_state(template_vault) == before


def test_a_charter_that_is_not_utf8_is_refused_as_read_failed(template_vault: Path) -> None:
    commit_by_hand(template_vault, CHARTER_PATH, b"\xff\xfe not text")
    before = vault_state(template_vault)

    refused = refusal_of(template_vault, a_draft())

    assert refused.code is ErrorCode.INVALID_FRONTMATTER and "read_failed" in refused.message
    assert vault_state(template_vault) == before


def test_a_charter_spoiled_between_the_look_and_the_lock_is_refused_under_the_lock(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def spoil() -> None:
        commit_charter_text(template_vault, '{"kind": ')

    with before_the_lock(monkeypatch, spoil):
        refused = refusal_of(template_vault, a_draft())

    assert refused.code is ErrorCode.INVALID_FRONTMATTER
    assert (template_vault / CHARTER_PATH).read_text(encoding="utf-8") == '{"kind": '


# --- two applies racing ------------------------------------------------------------------------


def test_the_same_charter_approved_by_another_call_meanwhile_is_found_unchanged(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = lambda: commit_charter_text(template_vault, render(stored_charter()))  # noqa: E731
    with before_the_lock(monkeypatch, other):
        before = commits_on(template_vault)
        applied = apply_of(template_vault, a_draft())

    assert (applied.committed, applied.plan.changes.state) == (False, "unchanged")
    assert commits_on(template_vault) == before + 1  # the other call's commit, and no second
    assert stored_json(template_vault)["approved_at"] == EARLIER


def test_a_different_charter_approved_meanwhile_is_replaced_against_what_it_stored(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = lambda: commit_charter_text(  # noqa: E731
        template_vault, render(stored_charter(kind=VaultKind.PROJECT))
    )
    with before_the_lock(monkeypatch, other):
        applied = apply_of(template_vault, a_draft())

    assert applied.committed
    assert (applied.plan.changes.state, applied.plan.changes.fields) == ("replaced", ("kind",))
    assert stored_json(template_vault)["kind"] == "subject"


def test_two_threads_applying_the_same_charter_make_exactly_one_commit(
    template_vault: Path,
) -> None:
    before = commits_on(template_vault)

    with ThreadPoolExecutor(max_workers=2) as pool:
        answers = list(pool.map(lambda _: apply_of(template_vault, a_draft()), range(2)))

    assert sorted(answer.committed for answer in answers) == [False, True]
    assert commits_on(template_vault) == before + 1
