"""Checks seven to twelve, read from the attention rule's own facts, and the twelve together."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest

from knotica.core.attention_signals import Signal, SignalKind
from knotica.core.session.health import (
    PERSON_FIX_OPENING,
    Failing,
    HealthChecked,
    HealthUnreadable,
    Ok,
    check_all,
    check_attention,
    read_attention,
)
from knotica.core.session.work_item import CLEARED_BY, CheckId
from knotica.core.status import STATUS_SCHEMA_VERSION
from knotica.core.status_attention import attention_status
from knotica.core.unattended_read import HistoryUnavailable
from knotica.core.vcs import VaultVcs
from knotica.store import LocalFSStore
from support.vault import run_git

# The builders of the acceptance scenarios make each condition alone; the same vaults are used
# here, so the unit's verdict and the scenario's are about one state. The folder is read, never
# edited, and leaves the import path once the package is loaded.
_ACCEPTANCE = str(Path(__file__).resolve().parents[2] / "acceptance")
sys.path.insert(0, _ACCEPTANCE)
try:
    from drivers import attention_states  # noqa: E402
    from drivers import session_world as world  # noqa: E402
finally:
    sys.path.remove(_ACCEPTANCE)

TOPIC = world.TOPIC
ATTENTION_CHECKS = tuple(CheckId)[6:]
#: The builders of checks 7 to 12, in the checks' order.
CONDITIONS: dict[CheckId, Callable[[Path], None]] = dict(
    zip(
        ATTENTION_CHECKS,
        (
            world.refused_source_candidate,
            world.arena_aborted,
            world.baseline_unreachable,
            world.instrument_changed,
            world.canary_alarm,
            world.unattended_commits,
        ),
        strict=True,
    )
)
GIT_PROCESSES_PER_VAULT = 8


@pytest.fixture
def vault(vault_config: Path, template_vault: Path) -> Path:
    return template_vault


def checked(vault: Path) -> HealthChecked:
    answer = check_all(LocalFSStore(vault), VaultVcs(vault), TOPIC)
    assert isinstance(answer, HealthChecked), answer
    return answer


def failing_places(vault: Path) -> list[CheckId]:
    return [failure.check for failure in checked(vault).failing]


def attention_kinds_raised(vault: Path) -> set[str]:
    """What the attention view itself says about the topic, restricted to the six kinds."""
    view = attention_status(
        LocalFSStore(vault), vault, "main", schema_version=STATUS_SCHEMA_VERSION
    )
    row = next(row for row in view["topics"] if row["topic"] == TOPIC)
    return {signal["kind"] for signal in row["signals"]} & {c.value for c in ATTENTION_CHECKS}


# ---------------------------------------------------------------------------
# The pure mapping from the rule's rows to checks seven to twelve
# ---------------------------------------------------------------------------


def test_no_signal_leaves_checks_seven_to_twelve_ok_in_the_list_order() -> None:
    assert check_attention(()) == tuple(Ok(check) for check in ATTENTION_CHECKS)


def test_a_signal_of_the_six_kinds_fails_its_check_with_the_signals_own_count() -> None:
    results = check_attention((Signal(SignalKind.INSTRUMENT_CHANGED, 3),))

    failure = results[ATTENTION_CHECKS.index(CheckId.INSTRUMENT_CHANGED)]

    assert isinstance(failure, Failing)
    assert failure.count == 3
    assert [result for result in results if isinstance(result, Failing)] == [failure]


@pytest.mark.parametrize(
    "kind",
    [
        SignalKind.PENDING_SUGGESTIONS,
        SignalKind.GAPS_AWAITING_DISCOVERY,
        SignalKind.GAPS_ANSWERED_IN_VAULT,
        SignalKind.COMPILE_READY,
        SignalKind.RUNNER_ACTIVE,
    ],
)
def test_a_signal_of_another_kind_is_not_a_check(kind: SignalKind) -> None:
    assert check_attention((Signal(kind, 4),)) == tuple(Ok(check) for check in ATTENTION_CHECKS)


def test_results_come_in_the_list_order_whatever_order_the_signals_arrive_in() -> None:
    rows = (Signal(SignalKind.UNATTENDED_COMMITS, 2), Signal(SignalKind.REFUSED_REWORK, 1))

    failing = [r.check for r in check_attention(rows) if isinstance(r, Failing)]

    assert failing == [CheckId.REFUSED_REWORK, CheckId.UNATTENDED_COMMITS]


def test_the_checks_a_person_clears_say_so_and_the_others_do_not() -> None:
    every_kind = tuple(Signal(SignalKind(check.value), 1) for check in ATTENTION_CHECKS)

    failures = [r for r in check_attention(every_kind) if isinstance(r, Failing)]

    assert len(failures) == 6
    assert {f.check for f in failures if f.cleared_by == "human"} == {
        check for check in ATTENTION_CHECKS if CLEARED_BY[check] == "human"
    }
    assert all(f.fix.startswith(PERSON_FIX_OPENING) == (f.cleared_by == "human") for f in failures)


def test_a_check_counts_only_where_the_list_marks_it() -> None:
    every_kind = tuple(Signal(SignalKind(check.value), 5) for check in ATTENTION_CHECKS)

    counted = {r.check for r in check_attention(every_kind) if isinstance(r, Failing) and r.count}

    assert counted == {
        CheckId.REFUSED_REWORK,
        CheckId.INSTRUMENT_CHANGED,
        CheckId.UNATTENDED_COMMITS,
    }


# ---------------------------------------------------------------------------
# One vault per signal, against the attention view itself
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("check", ATTENTION_CHECKS, ids=lambda check: check.value)
def test_a_vault_raising_only_one_signal_fails_exactly_that_check_in_its_place(
    vault: Path, check: CheckId
) -> None:
    CONDITIONS[check](vault)

    results = checked(vault).results

    assert [result.check for result in results] == list(CheckId)
    assert [result.check for result in results if isinstance(result, Failing)] == [check]
    assert attention_kinds_raised(vault) == {check.value}


def test_a_vault_raising_no_signal_shows_all_twelve_checks_ok(vault: Path) -> None:
    health = checked(vault)

    assert health.results == tuple(Ok(check) for check in CheckId)
    assert attention_kinds_raised(vault) == set()


def test_a_signal_of_another_topic_leaves_this_topics_checks_ok(vault: Path) -> None:
    world.add_second_topic(vault)
    world.arena_aborted(vault)  # the topic under test
    attention_states.arena_stage(vault, world.SECOND, "aborted")

    assert failing_places(vault) == [CheckId.ARENA_ABORTED]


def test_the_attention_read_starts_a_bounded_number_of_git_processes(
    vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.unattended_commits(vault)
    vcs = VaultVcs(vault)
    started: list[Sequence[str]] = []
    real = VaultVcs._run

    def counting(self: VaultVcs, arguments: Sequence[str], **options: object):  # type: ignore[no-untyped-def]
        started.append(arguments)
        return real(self, arguments, **options)  # type: ignore[arg-type]

    monkeypatch.setattr(VaultVcs, "_run", counting)

    read_attention(LocalFSStore(vault), vcs, TOPIC)

    assert 0 < len(started) <= GIT_PROCESSES_PER_VAULT, started


def test_reading_the_twelve_checks_changes_nothing_in_the_vault(vault: Path) -> None:
    world.arena_aborted(vault)
    world.unattended_commits(vault)

    def state() -> tuple[str, str, str]:
        return (
            run_git(vault, "for-each-ref"),
            run_git(vault, "status", "--porcelain=v1", "--ignored"),
            run_git(vault, "rev-parse", "HEAD"),
        )

    before = state()
    checked(vault)

    assert state() == before


# ---------------------------------------------------------------------------
# The twelve together, and a source that cannot be read
# ---------------------------------------------------------------------------


def test_the_twelve_results_are_a_failing_count_and_the_failing_ones_in_order(
    vault: Path,
) -> None:
    run_git(vault, "switch", "-q", "-c", "elsewhere")
    world.arena_aborted(vault)

    health = checked(vault)

    assert [failure.check for failure in health.failing] == [
        CheckId.OFF_DEFAULT_BRANCH,
        CheckId.ARENA_ABORTED,
    ]


@pytest.mark.parametrize("count", [0, 11, 13])
def test_a_health_that_is_not_the_twelve_checks_cannot_be_built(count: int) -> None:
    results = tuple(Ok(check) for check in CheckId)

    with pytest.raises(ValueError):
        HealthChecked((results * 2)[:count])


def test_twelve_results_out_of_the_lists_order_cannot_be_built() -> None:
    results = tuple(Ok(check) for check in CheckId)

    with pytest.raises(ValueError):
        HealthChecked((results[1], results[0], *results[2:]))


def test_a_history_that_cannot_be_read_makes_the_health_unreadable_not_clean(
    vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "knotica.core.session.health.read_vault_history",
        lambda *_args, **_kwargs: HistoryUnavailable("git said no"),
    )

    answer = check_all(LocalFSStore(vault), VaultVcs(vault), TOPIC)

    assert isinstance(answer, HealthUnreadable)
    assert answer.reason.startswith(CheckId.INSTRUMENT_CHANGED.value)


def test_an_unreadable_checkout_makes_the_health_unreadable_without_reading_the_attention(
    vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("the attention facts were read")

    monkeypatch.setattr("knotica.core.session.health.read_vault_history", refuse)
    vcs = VaultVcs(vault)
    monkeypatch.setattr(
        vcs, "list_dirty_entries", lambda *_a, **_k: (_ for _ in ()).throw(OSError("no"))
    )

    answer = check_all(LocalFSStore(vault), vcs, TOPIC)

    assert isinstance(answer, HealthUnreadable)
    assert answer.reason.startswith(CheckId.OFF_DEFAULT_BRANCH.value)


# ---------------------------------------------------------------------------
# The lean path
# ---------------------------------------------------------------------------


def test_importing_the_health_loads_no_program_package_and_no_billed_client() -> None:
    """The attention seam reads the canary's and the gate's records through ``knotica.evals``
    data modules, so that package loads; what must not load is a program or a model client."""
    probe = (
        "import sys, knotica.core.session.health\n"
        "clients = {'dspy', 'anthropic', 'litellm', 'openai'}\n"
        "print(sorted(m for m in sys.modules\n"
        "    if m.split('.')[0] in clients or m.startswith('knotica.programs')))\n"
    )
    result = subprocess.run(
        [sys.executable, "-I", "-c", probe], capture_output=True, text=True, check=True
    )

    assert result.stdout.strip() == "[]"
