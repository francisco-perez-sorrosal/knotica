"""The command-line flow of a repeat run: what it refuses, what it previews, how it ends.

A repeat run bills, so the adapter's own decisions are pinned here without a model: the
misuses it refuses with status 2 before anything is planned, the preview it prints
instead of running, and the exit status and output of each way a run can end. Planning
and running are the harness's (``test_repeat_plan``, ``test_repeat_run``); the two calls
that reach them are replaced at this module's boundary by stand-ins that record whether
they were reached, so "billed nothing" is a fact the test reads, not an inference.

The flow is driven with a parsed namespace, as ``improve eval`` will call it.
"""

import argparse
import io
import json
import subprocess
import sys
import warnings
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from knotica.cli import eval_repeats
from knotica.cli.common import (
    EXIT_ERROR,
    EXIT_MISUSE,
    EXIT_NO_GOLDEN_SET,
    EXIT_NOT_CONFIGURED,
    EXIT_SUCCESS,
    console_from_args,
)
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.principal import Principal
from knotica.core.vcs import GitError
from knotica.evals.config import DEFAULT_CONFIG, HarnessConfig
from knotica.evals.golden import GoldenSetMissingError
from knotica.evals.llm import MeteredApiKeyFallbackWarning
from knotica.evals.harness.repeat import (
    Completed,
    Confirmed,
    RecordedMeasurement,
    RepeatPlan,
    Stopped,
    decide_start,
)

# ``dspy`` lives in the eval-only dependency group; skip the module, not the collection.
pytest.importorskip("dspy")

TOPIC = "agentic-systems"
OWNER = Principal("human", "owner", "cli")
RECORDED = RecordedMeasurement(
    "20261208T101500Z-0a1b2c3d", f"{TOPIC}/.knotica/noise/20261208T101500Z-0a1b2c3d.json"
)
UNPRICED_MODEL = "claude-not-in-the-price-table-9"


def _plan(estimated_usd: float = 1.0, repeats: int = 5) -> RepeatPlan:
    return RepeatPlan(
        topic=TOPIC,
        commit="a" * 40,
        repeats=repeats,
        questions=12,
        judge_snapshot=DEFAULT_CONFIG.judge_snapshot,
        worker_snapshot=DEFAULT_CONFIG.worker_snapshot,
        max_usd=0.25,
        max_total_tokens=DEFAULT_CONFIG.max_total_tokens,
        estimated_usd=estimated_usd,
        estimate_basis="ceiling",
    )


def _args(**given: object) -> argparse.Namespace:
    flags: dict[str, object] = {
        "topic": TOPIC,
        "ref": None,
        "bootstrap": False,
        "json": False,
        "repeats": 5,
        "confirm_usd": None,
    }
    return argparse.Namespace(**{**flags, **given})


@dataclass
class Reached:
    """What the flow asked of the harness, so a test can read whether it billed."""

    planned: list[dict[str, object]] = field(default_factory=list)
    ran: list[Confirmed] = field(default_factory=list)


@dataclass(frozen=True)
class Result:
    status: int
    stdout: str
    stderr: str

    def json(self) -> dict[str, object]:
        return json.loads(self.stdout)  # type: ignore[no-any-return]


@pytest.fixture
def reached(monkeypatch: pytest.MonkeyPatch) -> Reached:
    """Stand-ins for planning and running; ``plan`` and ``ending`` are set per test."""
    seen = Reached()

    def planning(topic: str, **kwargs: object) -> RepeatPlan:
        seen.planned.append({"topic": topic, **kwargs})
        repeats = kwargs["repeats"]
        assert isinstance(repeats, int)
        return _plan(estimated_usd=1.0, repeats=repeats)

    def running(confirmed: Confirmed, **kwargs: object) -> Completed | Stopped:
        seen.ran.append(confirmed)
        return Completed(confirmed.plan, 0.8, RECORDED)

    monkeypatch.setattr(eval_repeats, "plan_repeats", planning)
    monkeypatch.setattr(eval_repeats, "run_repeats", running)
    return seen


def _invoke(args: argparse.Namespace, config: HarnessConfig = DEFAULT_CONFIG) -> Result:
    out, err = io.StringIO(), io.StringIO()
    console = console_from_args(args, out=out, err=err, environ={})
    status = eval_repeats.run(console, Path("/nonexistent-vault"), args, OWNER, config)
    return Result(status, out.getvalue(), err.getvalue())


def _run_ends_with(monkeypatch: pytest.MonkeyPatch, ending: Completed | Stopped) -> None:
    monkeypatch.setattr(eval_repeats, "run_repeats", lambda confirmed, **kwargs: ending)


# ---------------------------------------------------------------------------
# Misuse: refused with status 2 before anything is planned or billed
# ---------------------------------------------------------------------------

MISUSE = [
    pytest.param({"repeats": 1}, "--repeats", id="one-repeat"),
    pytest.param({"repeats": 0}, "--repeats", id="no-repeats"),
    pytest.param({"repeats": -3}, "--repeats", id="negative-repeats"),
    pytest.param({"bootstrap": True}, "--bootstrap", id="repeats-with-bootstrap"),
    pytest.param({"repeats": None, "confirm_usd": 1.0}, "--repeats", id="confirmation-alone"),
    pytest.param({"confirm_usd": 0.0}, "positive", id="confirmation-of-nothing"),
    pytest.param({"confirm_usd": -2.0}, "positive", id="negative-confirmation"),
    pytest.param({"confirm_usd": float("nan")}, "positive", id="confirmation-not-a-number"),
    pytest.param({"confirm_usd": float("inf")}, "positive", id="unbounded-confirmation"),
]


@pytest.mark.parametrize(("given", "named"), MISUSE)
def test_a_misused_flag_exits_2_naming_it_and_reaches_neither_planning_nor_running(
    given: dict[str, object], named: str, reached: Reached
) -> None:
    result = _invoke(_args(**given))

    assert result.status == EXIT_MISUSE
    assert named in result.stderr
    assert result.stdout == ""
    assert (reached.planned, reached.ran) == ([], [])


def test_the_repeat_mode_is_requested_by_either_of_its_flags() -> None:
    asked = [
        eval_repeats.requested(_args(repeats=5, confirm_usd=None)),
        eval_repeats.requested(_args(repeats=None, confirm_usd=1.0)),
    ]
    not_asked = eval_repeats.requested(_args(repeats=None, confirm_usd=None))

    assert (asked, not_asked) == ([True, True], False)


# ---------------------------------------------------------------------------
# Without a confirmed amount: the preview, and nothing is billed
# ---------------------------------------------------------------------------


def test_without_a_confirmed_amount_the_table_previews_the_cost_and_runs_nothing(
    reached: Reached,
) -> None:
    result = _invoke(_args())

    assert result.status == EXIT_SUCCESS
    assert reached.ran == []
    assert "preview" in result.stdout and "1.000000" in result.stdout
    assert "--confirm-usd 1.000000" in result.stdout
    assert result.stderr == ""


def test_without_a_confirmed_amount_json_is_one_preview_object_and_runs_nothing(
    reached: Reached,
) -> None:
    result = _invoke(_args(json=True))

    preview = result.json()
    assert result.status == EXIT_SUCCESS
    assert reached.ran == []
    assert preview["preview"] is True
    assert (preview["topic"], preview["corpus_ref"]) == (TOPIC, f"git:{'a' * 40}")
    assert (preview["questions"], preview["repeats_asked"]) == (12, 5)
    assert {"judge_snapshot", "worker_snapshot", "max_usd", "max_total_tokens"} <= set(preview)
    assert (preview["estimated_usd"], preview["estimate_basis"]) == (1.0, "ceiling")


def test_the_amount_a_preview_prints_is_accepted_when_typed_back_as_printed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    awkward = 0.1 + 0.2  # 0.30000000000000004
    monkeypatch.setattr(eval_repeats, "plan_repeats", lambda topic, **kw: _plan(awkward))

    printed = _invoke(_args(json=False)).stdout.split("--confirm-usd ")[1].split()[0]

    assert isinstance(decide_start(_plan(awkward), float(printed)), Confirmed)


# ---------------------------------------------------------------------------
# Refused before any request
# ---------------------------------------------------------------------------


def test_a_confirmed_amount_below_the_estimate_exits_1_naming_both_and_runs_nothing(
    reached: Reached,
) -> None:
    result = _invoke(_args(confirm_usd=0.75))

    assert result.status == EXIT_ERROR
    assert "$0.75" in result.stderr and "$1.00" in result.stderr
    assert result.stdout == ""
    assert reached.ran == []


def test_a_model_the_price_table_does_not_price_exits_2_naming_it_before_any_vault_read() -> None:
    unpriced = DEFAULT_CONFIG.with_overrides(judge_snapshot=UNPRICED_MODEL)

    result = _invoke(_args(confirm_usd=100.0), unpriced)

    assert result.status == EXIT_MISUSE
    assert UNPRICED_MODEL in result.stderr
    assert result.stdout == ""


# ---------------------------------------------------------------------------
# How a run that started ends
# ---------------------------------------------------------------------------


def test_a_completed_run_exits_0_printing_the_measurement_id_and_the_record_path(
    reached: Reached,
) -> None:
    result = _invoke(_args(confirm_usd=1.0))

    assert result.status == EXIT_SUCCESS
    assert [(run.confirmed_usd, run.plan.repeats) for run in reached.ran] == [(1.0, 5)]
    assert RECORDED.measurement_id in result.stdout
    assert RECORDED.record_path in result.stdout
    assert result.stderr == ""


def test_a_completed_run_in_json_names_the_record_it_committed(reached: Reached) -> None:
    result = _invoke(_args(confirm_usd=1.0, json=True))

    report = result.json()
    assert report["preview"] is False
    assert (report["measurement_id"], report["record_path"]) == (
        RECORDED.measurement_id,
        RECORDED.record_path,
    )
    assert (report["repeats_asked"], report["repeats"], report["stopped_reason"]) == (5, 5, None)
    assert report["cost_usd"] == pytest.approx(0.8)


def _stopped(recorded: RecordedMeasurement | None, kept: int) -> Stopped:
    return Stopped(
        plan=_plan(),
        reason="repeat 3 breached a per-run ceiling and was dropped: too many tokens",
        repeats_kept=kept,
        spent_usd=0.4,
        recorded=recorded,
        dropped=True,
    )


def _stopped_by_the_confirmed_amount(recorded: RecordedMeasurement | None, kept: int) -> Stopped:
    return Stopped(
        plan=_plan(),
        reason="repeat 3 was not started: $0.4 spent plus one repeat's estimate would pass $0.5",
        repeats_kept=kept,
        spent_usd=0.4,
        recorded=recorded,
        dropped=False,
    )


def test_a_run_stopped_with_a_record_exits_1_naming_the_record_and_that_the_spend_leaves_out_a_dropped_repeat(
    monkeypatch: pytest.MonkeyPatch, reached: Reached
) -> None:
    _run_ends_with(monkeypatch, _stopped(RECORDED, kept=2))

    table = _invoke(_args(confirm_usd=1.0))

    assert table.status == EXIT_ERROR
    assert RECORDED.record_path in table.stdout
    assert "dropped" in table.stdout and "kept only" in table.stdout
    assert "Stopped: repeat 3 breached a per-run ceiling" in table.stderr
    assert "kept only" in table.stderr


def test_a_run_stopped_by_the_confirmed_amount_does_not_say_a_repeat_was_dropped(
    monkeypatch: pytest.MonkeyPatch, reached: Reached
) -> None:
    _run_ends_with(monkeypatch, _stopped_by_the_confirmed_amount(RECORDED, kept=2))

    table = _invoke(_args(confirm_usd=1.0))
    as_json = _invoke(_args(confirm_usd=1.0, json=True))

    assert table.status == EXIT_ERROR
    assert "Stopped: repeat 3 was not started" in table.stderr
    assert "kept only" not in table.stdout + table.stderr + as_json.stdout + as_json.stderr


def test_a_run_stopped_in_json_by_a_dropped_repeat_still_says_the_spend_leaves_it_out(
    monkeypatch: pytest.MonkeyPatch, reached: Reached
) -> None:
    _run_ends_with(monkeypatch, _stopped(RECORDED, kept=2))

    as_json = _invoke(_args(confirm_usd=1.0, json=True))

    assert "kept only" in as_json.stderr
    assert "kept only" not in as_json.stdout


def test_a_run_stopped_in_json_keeps_the_specs_fields_and_adds_none(
    monkeypatch: pytest.MonkeyPatch, reached: Reached
) -> None:
    _run_ends_with(monkeypatch, _stopped(RECORDED, kept=2))

    result = _invoke(_args(confirm_usd=1.0, json=True))

    report = result.json()
    assert result.status == EXIT_ERROR
    assert (report["repeats_asked"], report["repeats"]) == (5, 2)
    assert report["stopped_reason"] == _stopped(RECORDED, 2).reason
    assert report["record_path"] == RECORDED.record_path
    assert set(report) == {
        "schema_version",
        "preview",
        "topic",
        "corpus_ref",
        "repeats_asked",
        "repeats",
        "stopped_reason",
        "cost_usd",
        "measurement_id",
        "record_path",
    }


def test_a_run_stopped_before_two_repeats_exits_1_and_says_nothing_was_recorded(
    monkeypatch: pytest.MonkeyPatch, reached: Reached
) -> None:
    _run_ends_with(monkeypatch, _stopped(None, kept=1))

    table = _invoke(_args(confirm_usd=1.0))
    as_json = _invoke(_args(confirm_usd=1.0, json=True)).json()

    assert table.status == EXIT_ERROR
    assert "nothing" in table.stdout
    assert (as_json["measurement_id"], as_json["record_path"]) == (None, None)


# ---------------------------------------------------------------------------
# Failures the planner or the run raises
# ---------------------------------------------------------------------------

FAILURES = [
    pytest.param(GoldenSetMissingError(TOPIC), EXIT_NO_GOLDEN_SET, "golden", id="no-golden-set"),
    pytest.param(
        KnoticaError(ErrorCode.NOT_CONFIGURED, "no credential is set", fix="set one"),
        EXIT_NOT_CONFIGURED,
        "To fix: set one",
        id="not-configured",
    ),
    pytest.param(
        GitError("unknown revision 'nope'"),
        EXIT_ERROR,
        "unknown revision",
        id="a-ref-git-cannot-resolve",
    ),
    pytest.param(
        KnoticaError(ErrorCode.INVALID_ARGUMENT, "the record was refused"),
        EXIT_ERROR,
        "the record was refused",
        id="a-record-refused-after-the-repeats",
    ),
]


@pytest.mark.parametrize(("failure", "status", "shown"), FAILURES)
def test_a_failure_renders_as_a_message_with_the_status_a_single_evaluation_gives(
    failure: Exception, status: int, shown: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def raising(*args: object, **kwargs: object) -> None:
        raise failure

    monkeypatch.setattr(eval_repeats, "plan_repeats", raising)

    result = _invoke(_args(confirm_usd=1.0))

    assert result.status == status
    assert shown in result.stderr
    assert result.stdout == ""


# ---------------------------------------------------------------------------
# Wired through ``improve eval``
# ---------------------------------------------------------------------------

METERED_FALLBACK = "metered ANTHROPIC_API_KEY fallback: the oauth token is unset"


def _improve_eval(capsys: pytest.CaptureFixture[str], *flags: str) -> Result:
    from knotica.cli import main

    status = main(["improve", "eval", "--topic", TOPIC, *flags])
    out, err = capsys.readouterr()
    return Result(status, out, err)


@dataclass
class Flow:
    """What ``improve eval`` handed to the repeat flow, and the status it answers with."""

    calls: list[tuple[argparse.Namespace, HarnessConfig]] = field(default_factory=list)
    status: int = EXIT_SUCCESS


@pytest.fixture
def flow(monkeypatch: pytest.MonkeyPatch) -> Flow:
    seen = Flow()

    def running(
        console: object,
        vault_path: Path,
        args: argparse.Namespace,
        principal: Principal,
        config: HarnessConfig,
    ) -> int:
        seen.calls.append((args, config))
        return seen.status

    monkeypatch.setattr(eval_repeats, "run", running)
    return seen


def test_the_repeat_flags_reach_the_flow_with_the_overrides_of_the_command_applied(
    vault_config: Path, flow: Flow, capsys: pytest.CaptureFixture[str]
) -> None:
    flow.status = EXIT_ERROR

    result = _improve_eval(
        capsys, "--repeats", "5", "--confirm-usd", "2.5", "--max-usd", "0.3", "--json"
    )

    [(args, config)] = flow.calls
    assert result.status == EXIT_ERROR
    assert (args.repeats, args.confirm_usd, args.json) == (5, 2.5, True)
    assert config.max_usd == 0.3


def test_a_confirmed_amount_alone_reaches_the_flow_which_refuses_it(
    vault_config: Path, flow: Flow, capsys: pytest.CaptureFixture[str]
) -> None:
    _improve_eval(capsys, "--confirm-usd", "2.5")

    [(args, _)] = flow.calls
    assert (args.repeats, args.confirm_usd) == (None, 2.5)


def test_repeats_with_bootstrap_is_refused_by_the_flow_and_the_bootstrap_is_not_run(
    vault_config: Path,
    reached: Reached,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def bootstrapped(*args: object, **kwargs: object) -> None:
        raise AssertionError("the bootstrap ran")

    monkeypatch.setattr("knotica.cli.eval.bootstrap", bootstrapped)

    result = _improve_eval(capsys, "--repeats", "5", "--bootstrap")

    assert result.status == EXIT_MISUSE
    assert "--bootstrap" in result.stderr
    assert (reached.planned, reached.ran) == ([], [])


def test_an_ordinary_evaluation_does_not_enter_the_repeat_flow(
    vault_config: Path,
    flow: Flow,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    evaluated: list[str] = []

    def failing_run_eval(topic: str, **kwargs: object) -> None:
        evaluated.append(topic)
        raise KnoticaError(ErrorCode.INVALID_ARGUMENT, "stopped here", fix="nothing to do")

    monkeypatch.setattr("knotica.cli.eval.run_eval", failing_run_eval)

    result = _improve_eval(capsys)

    assert (evaluated, flow.calls) == ([TOPIC], [])
    assert result.status == EXIT_ERROR


def test_a_bad_override_with_the_repeat_flags_exits_2_before_the_flow(
    vault_config: Path, flow: Flow, capsys: pytest.CaptureFixture[str]
) -> None:
    result = _improve_eval(capsys, "--repeats", "5", "--n-judge-samples", "2")

    assert result.status == EXIT_MISUSE
    assert flow.calls == []


def test_a_repeat_run_billed_to_the_metered_key_says_so_on_stderr(
    vault_config: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def billing(*args: object, **kwargs: object) -> int:
        warnings.warn(METERED_FALLBACK, MeteredApiKeyFallbackWarning, stacklevel=2)
        return EXIT_ERROR

    monkeypatch.setattr(eval_repeats, "run", billing)

    result = _improve_eval(capsys, "--repeats", "5", "--confirm-usd", "2.5")

    assert result.status == EXIT_ERROR
    assert f"WARNING: {METERED_FALLBACK}" in result.stderr


def test_the_help_states_what_each_repeat_flag_does_when_it_is_not_given(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit):
        _improve_eval(capsys, "--help")

    flat = " ".join(capsys.readouterr().out.split())
    assert "(default: none, one evaluation)" in flat
    assert "(default: none, preview only)" in flat


# ---------------------------------------------------------------------------
# Import weight
# ---------------------------------------------------------------------------


def test_importing_the_module_loads_neither_dspy_nor_anthropic() -> None:
    probe = (
        "import sys, knotica.cli.eval_repeats\n"
        "print(sorted(m for m in sys.modules if m.split('.')[0] in {'dspy', 'anthropic'}))"
    )

    run = subprocess.run(
        [sys.executable, "-c", probe], capture_output=True, text=True, check=True, timeout=60
    )

    assert run.stdout.strip() == "[]"
