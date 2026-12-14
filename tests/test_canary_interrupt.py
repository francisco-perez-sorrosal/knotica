"""A look that is interrupted ends cleanly: nothing leaves the process, no request starts after the signal, and no spend passes the amount.

The look scores through a library that runs worker threads and, on an interrupt, does not wait
for them. These tests are in two halves.

As real children of the installed command (``improve eval --canary`` and ``--repeats``, against
a server this test runs on 127.0.0.1 that keeps every request it receives, with the time of
each): a signal (SIGINT, SIGTERM or SIGHUP) arrives while every question's request is held, the
server answers a moment later (an error that quotes the question, or a reply that reports its
usage), and the child must end inside its limit having let out no word of the set by any
channel, the server must have received no request that started after the signal, and the record
must hold what the replies reported. A look whose replies report far more than the most it may
spend must stop at it, and the server counts the requests.

In this process: the stop and the ceiling of the accounting client every act scores through, the
bounded wait for calls in flight, the amount confirmed and the per-run ceiling as hard stops of
a look and of a measurement, the refusal of a principal that is not a person before any request,
the signals the command handles, and the way an interrupted command ends.

Every question and reply is invented; a child gets a home, a configuration and a temporary folder
of its own and a hard time limit, and no test's id holds a word of the set.
"""

# ruff: noqa: F401, F811 -- the fixtures imported from the neighbouring file are used by their names
import os
import signal
import threading
import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any, NoReturn

import pytest

import knotica.cli as cli_mod
from knotica.core.principal import Principal
from knotica.core.records.canary import LookOutcome, UnscoredReading
from knotica.evals.canary.look import run_evaluation
from knotica.evals.canary.look_output import LookRecorded
from knotica.evals.canary.output import Refused
from knotica.evals.canary.quiet import sealed_channels
from knotica.evals.canary.refusals import CommitFailure, RefusalReason
from knotica.evals.canary.scored import ActStop, CallGuard, CallStopped, accounted
from knotica.evals.config import DEFAULT_CONFIG
from knotica.evals.llm import Completion, TokenUsage
from support.vault import git_commit_count
from test_canary_look import CONFIG, TOPIC, Scripted, confirmed, look, recorded
from test_canary_look_records_hold_no_text import (
    ERROR_WORD,
    HOLD_SECONDS,
    INTERRUPT_LIMIT_SECONDS,
    QUESTIONS,
    Mode,
    ModelServer,
    World,
    _Ended,
    _error,
    process_end,
    vault,
    world,
)
from test_canary_measure import measure, stored
from test_canary_records import reading

pytest.importorskip("dspy")

#: How long after the signal the server answers the requests it held: long enough for the child
#: to have taken the signal and begun to stop, short of the child's wait for calls in flight.
ANSWER_AFTER_SIGNAL_SECONDS = 0.7
#: What a reply reports as used, by the server's own message.
USUAL_TOKENS = (100, 20)
#: A reply that reports more than any amount a test lets a look spend, so the first of them passes it.
FAR_MORE_TOKENS = (1_000_000, 20)
SMALL_AMOUNT = "0.05"
SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
ACTS = {"a look": (), "a measurement": ("--repeats", "3")}


class CountingServer(ModelServer):
    """The Messages API, keeping the time each request arrived, holding them if asked, answering as asked."""

    def __init__(
        self, *, hold: bool, error: bool = False, tokens: tuple[int, int] = USUAL_TOKENS
    ) -> None:
        super().__init__(Mode.ANSWER)
        self._hold, self._error, self._tokens = hold, error, tokens
        self._lock = threading.Lock()
        self._arrived: list[float] = []
        self._answered = 0

    def arrivals_after(self, moment: float) -> int:
        with self._lock:
            return sum(1 for arrival in self._arrived if arrival > moment)

    @property
    def requests(self) -> int:
        with self._lock:
            return len(self._arrived)

    @property
    def tokens_in_answers(self) -> int:
        """The input tokens the server reported in the replies it sent."""
        with self._lock:
            return self._answered * self._tokens[0]

    def wait_for_requests(self, count: int, child: Any) -> None:
        """Wait until ``count`` requests have arrived (they are all held, if the server holds)."""
        deadline = time.monotonic() + HOLD_SECONDS
        while self.requests < count:
            assert child.poll() is None, "the act ended before its requests were held"
            assert time.monotonic() < deadline, "the act made fewer requests than expected"
            time.sleep(0.05)

    def release(self) -> None:
        self._release.set()

    def _reply(self, request: dict[str, Any]) -> tuple[int, dict[str, str], dict[str, Any]]:
        with self._lock:
            self._arrived.append(time.monotonic())
        if self._hold:
            self._release.wait(timeout=HOLD_SECONDS)
        if self._error:
            return 400, {}, _error(f"{ERROR_WORD} failure while handling: {_asked(request)}")
        status, headers, payload = super()._reply(request)
        payload["usage"] = {"input_tokens": self._tokens[0], "output_tokens": self._tokens[1]}
        with self._lock:
            self._answered += 1
        return status, headers, payload


def _asked(request: dict[str, Any]) -> str:
    text = str(request)
    return next((q.question for q in QUESTIONS if q.question in text), QUESTIONS[0].question)


# --- A signal in the middle of a look, as real children ------------------------------------------


@pytest.mark.parametrize("act", ACTS.values(), ids=ACTS.keys())
@pytest.mark.parametrize("sent", SIGNALS, ids=lambda sent: sent.name)
def test_a_signal_while_requests_are_in_flight_lets_out_no_word_and_starts_no_request(
    world: World,
    sent: signal.Signals,
    act: tuple[str, ...],
) -> None:
    with CountingServer(hold=True, error=True) as server:
        child = world.start(server, *act, slow_exit=True)
        server.wait_for_requests(len(QUESTIONS), child)
        signalled_at = time.monotonic()
        child.send_signal(sent)
        time.sleep(ANSWER_AFTER_SIGNAL_SECONDS)
        server.release()
        run = world.finish(child, limit=INTERRUPT_LIMIT_SECONDS)

    assert (run.exit_code, run.leaks()) == (1, [])
    assert run.outcomes() == ["interrupted"]
    assert server.arrivals_after(signalled_at) == 0


@pytest.mark.parametrize("act", ACTS.values(), ids=ACTS.keys())
def test_the_record_of_an_interrupted_act_holds_what_the_replies_in_flight_reported(
    world: World,
    act: tuple[str, ...],
) -> None:
    with CountingServer(hold=True) as server:
        child = world.start(server, *act, slow_exit=True)
        server.wait_for_requests(len(QUESTIONS), child)
        signalled_at = time.monotonic()
        child.send_signal(signal.SIGINT)
        time.sleep(ANSWER_AFTER_SIGNAL_SECONDS)
        server.release()
        run = world.finish(child, limit=INTERRUPT_LIMIT_SECONDS)

    assert run.exit_code == 1
    assert server.arrivals_after(signalled_at) == 0
    assert server.tokens_in_answers > 0
    assert run.billed_input_tokens() == server.tokens_in_answers


# --- The amount, inside the look ----------------------------------------------------------------


@pytest.mark.parametrize("act", ACTS.values(), ids=ACTS.keys())
def test_replies_that_report_far_more_than_the_ceiling_stop_the_act_at_it_and_the_server_counts_the_requests(
    world: World,
    act: tuple[str, ...],
) -> None:
    with CountingServer(hold=False, tokens=FAR_MORE_TOKENS) as server:
        run = world.finish(world.start(server, "--max-usd", SMALL_AMOUNT, *act))

    assert (run.exit_code, run.leaks()) == (1, [])
    assert run.outcomes() == ["ceiling"]
    assert 1 <= server.requests <= len(QUESTIONS)
    assert run.billed_input_tokens() == server.tokens_in_answers


# --- The stop and the ceiling of the accounting client ------------------------------------------

WORKER = DEFAULT_CONFIG.worker_snapshot
#: One call that costs exactly this many USD on the worker's price (a million input tokens at $1).
ONE_DOLLAR = TokenUsage(input_tokens=1_000_000, output_tokens=0)
SOMEONE_ELSE = [Principal("agent", "assistant", "mcp"), Principal("gate", "check", "loop")]


class Model:
    """A model that counts its calls, bills ``usage`` for each, and can hold a call until released."""

    def __init__(self, usage: TokenUsage = ONE_DOLLAR, *, hold: bool = False) -> None:
        self.usage = usage
        self.calls = 0
        self.started = threading.Event()
        self.released = threading.Event()
        if not hold:
            self.released.set()

    def complete(self, **_call: object) -> Completion:
        self.calls += 1
        self.started.set()
        assert self.released.wait(timeout=HOLD_SECONDS), "the call was never released"
        return Completion(text="an answer", usage=self.usage)


def call(client: Any) -> Completion:
    return client.complete(snapshot=WORKER, system="s", messages=[], max_tokens=1)


def test_a_stopped_act_makes_no_call_and_says_it_was_interrupted() -> None:
    stop = ActStop()
    stop.set()
    model, guard = Model(), CallGuard(stop)

    with pytest.raises(CallStopped):
        call(accounted(model, guard))  # type: ignore[arg-type]

    assert (model.calls, guard.stopped_as) == (0, LookOutcome.INTERRUPTED)


def test_a_call_starts_while_the_spend_is_below_the_ceiling_and_not_once_it_has_reached_it() -> (
    None
):
    model, guard = Model(), CallGuard(ceiling_usd=1.0)
    client = accounted(model, guard)  # type: ignore[arg-type]

    call(client)
    with pytest.raises(CallStopped):
        call(client)

    assert (model.calls, guard.stopped_as) == (1, LookOutcome.CEILING)


def test_a_ceiling_a_hair_above_the_spend_still_admits_the_next_call() -> None:
    model, guard = Model(), CallGuard(ceiling_usd=1.000001)
    client = accounted(model, guard)  # type: ignore[arg-type]

    call(client)
    call(client)

    assert (model.calls, guard.stopped_as) == (2, None)


def test_an_act_with_no_stop_and_no_ceiling_admits_every_call() -> None:
    model = Model()
    client = accounted(model)  # type: ignore[arg-type]

    for _ in range(3):
        call(client)

    assert model.calls == 3


def test_the_wait_for_calls_in_flight_returns_once_they_have_returned_and_their_usage_is_counted() -> (
    None
):
    model, guard = Model(hold=True), CallGuard()
    client = accounted(model, guard)  # type: ignore[arg-type]
    caller = threading.Thread(target=call, args=(client,))
    caller.start()
    assert model.started.wait(timeout=HOLD_SECONDS)
    threading.Timer(0.1, model.released.set).start()

    unreturned = guard.wait_for_calls(HOLD_SECONDS)
    caller.join()

    assert (unreturned, guard.stop.unawaited) == (0, 0)
    assert client.total_tokens == ONE_DOLLAR.input_tokens


def test_the_wait_for_calls_in_flight_ends_at_its_bound_and_counts_what_it_did_not_reach() -> None:
    model, guard = Model(hold=True), CallGuard()
    caller = threading.Thread(target=call, args=(accounted(model, guard),))  # type: ignore[arg-type]
    caller.start()
    assert model.started.wait(timeout=HOLD_SECONDS)
    try:
        unreturned = guard.wait_for_calls(0.05)
    finally:
        model.released.set()
        caller.join()

    assert (unreturned, guard.stop.unawaited) == (1, 1)


def test_a_second_interrupt_ends_the_wait_at_once(handlers_kept: None) -> None:
    model, guard = Model(hold=True), CallGuard()
    caller = threading.Thread(target=call, args=(accounted(model, guard),))  # type: ignore[arg-type]
    caller.start()
    assert model.started.wait(timeout=HOLD_SECONDS)
    threading.Timer(
        0.1, signal.pthread_kill, (threading.main_thread().ident, signal.SIGINT)
    ).start()
    began = time.monotonic()
    try:
        unreturned = guard.wait_for_calls(HOLD_SECONDS)
    finally:
        model.released.set()
        caller.join()

    assert unreturned == 1
    assert time.monotonic() - began < INTERRUPT_LIMIT_SECONDS


# --- The amount, as hard stops of the acts ------------------------------------------------------

#: What a Scripted look bills: the answerer's call, then a judge call, are the first two of a look.
FIRST_TWO_CALLS_USD = 0.0021


def test_the_amount_confirmed_for_a_look_stops_it_at_the_amount_inside_the_look(
    vault: Path,
) -> None:
    model = Scripted()

    done = look_confirmed(vault, model, usd=0.002)

    assert (done.outcome, model.calls) == (LookOutcome.CEILING, 2)
    assert done.cost_usd == pytest.approx(FIRST_TWO_CALLS_USD)


def test_the_per_run_ceiling_stops_a_look_at_it_though_more_was_confirmed(vault: Path) -> None:
    model = Scripted()

    done = look_confirmed(vault, model, usd=50.0, config=CONFIG.with_overrides(max_usd=0.002))

    assert (done.outcome, model.calls) == (LookOutcome.CEILING, 2)


def test_a_look_whose_amount_is_never_reached_scores(vault: Path) -> None:
    done = look_confirmed(vault, Scripted(), usd=50.0)

    assert done.outcome is LookOutcome.SCORED


def test_a_measurement_starts_no_call_of_a_repeat_once_the_amount_left_is_spent(
    vault: Path,
) -> None:
    one_look = recorded(look(vault, Scripted())).cost_usd
    measured = measure(vault, Scripted(), 2, amount=1.5 * one_look, per_look_usd=one_look / 100)

    runs = stored(vault, measured)["runs"]  # type: ignore[arg-type]
    assert [run["outcome"] for run in runs] == ["scored", "ceiling"]
    assert 0.5 * one_look <= runs[1]["cost_usd"] < one_look


def test_the_per_run_ceiling_stops_the_repeat_of_a_measurement_at_it(vault: Path) -> None:
    one_look = recorded(look(vault, Scripted())).cost_usd

    measured = measure(
        vault, Scripted(), 2, per_look_usd=one_look / 100,
        config=CONFIG.with_overrides(max_usd=one_look / 2),
    )  # fmt: skip

    runs = stored(vault, measured)["runs"]  # type: ignore[arg-type]
    assert [run["outcome"] for run in runs] == ["ceiling"]
    assert runs[0]["cost_usd"] < one_look


def look_confirmed(vault: Path, model: Scripted, *, usd: float, config: Any = CONFIG) -> Any:
    plan = replace(confirmed(vault, config=config), confirmed_usd=usd)
    with sealed_channels():
        done = run_evaluation(
            plan,
            source_root=vault,
            client=model,
            config=config,
            principal=OWNER,  # type: ignore[arg-type]
        )
    return recorded(done)


OWNER = Principal("human", "owner", "cli")


# --- A principal that is not a person is refused before any request ------------------------------


class NeverCalled:
    def complete(self, **_call: object) -> Completion:
        pytest.fail("a request was made for a principal that is not a person")


@pytest.mark.parametrize("principal", SOMEONE_ELSE, ids=lambda who: who.kind)
def test_the_look_refuses_a_principal_that_is_not_a_person_before_any_request(
    vault: Path,
    principal: Principal,
) -> None:
    before = git_commit_count(vault)
    with sealed_channels():
        refused = run_evaluation(
            confirmed(vault),
            source_root=vault,
            client=NeverCalled(),  # type: ignore[arg-type]
            config=CONFIG,
            principal=principal,
        )

    assert refused == Refused(
        reason=RefusalReason.COMMIT_FAILED, commit_failure=CommitFailure.ACCESS_DENIED
    )
    assert git_commit_count(vault) == before


@pytest.mark.parametrize("principal", SOMEONE_ELSE, ids=lambda who: who.kind)
def test_the_measurement_refuses_a_principal_that_is_not_a_person_before_any_request(
    vault: Path,
    principal: Principal,
) -> None:
    before = git_commit_count(vault)

    refused = measure(vault, NeverCalled(), 2, principal=principal)  # type: ignore[arg-type]

    assert refused == Refused(
        reason=RefusalReason.COMMIT_FAILED, commit_failure=CommitFailure.ACCESS_DENIED
    )
    assert git_commit_count(vault) == before


# --- The command: signals, and the way an interrupted act ends ------------------------------------

LOOK = ["improve", "eval", "--topic", TOPIC, "--canary", "--confirm-usd", "50", "--json"]


@pytest.fixture
def handlers_kept() -> Iterator[None]:
    """Put back the process's handlers for the three signals after a test that sends one."""
    before = {number: signal.getsignal(number) for number in SIGNALS}
    signal.signal(
        signal.SIGINT, signal.default_int_handler
    )  # a background job starts with it ignored
    yield
    for number, handler in before.items():
        signal.signal(number, handler)  # type: ignore[arg-type]


@pytest.fixture
def an_act(monkeypatch: pytest.MonkeyPatch, vault_config: Path, vault: Path) -> list[ActStop]:
    """The look's act stood in for: it keeps the stop it was handed, which a test makes it use."""
    stops: list[ActStop] = []

    def _act(_confirmed: object, *, stop: ActStop, **_kwargs: object) -> Any:
        stops.append(stop)
        return acted(stop)

    monkeypatch.setattr("knotica.cli.eval_canary_looks.run_evaluation", _act)
    monkeypatch.setattr("knotica.cli.eval_canary_looks.AnthropicClient", lambda: object())
    acted = lambda stop: LookRecorded.from_record(  # noqa: E731
        reading(UnscoredReading(outcome=LookOutcome.INTERRUPTED)), None
    )
    return stops


@pytest.fixture
def a_worker_left_running() -> Iterator[threading.Event]:
    """A thread of the act's own that is still blocked in a request when the act returns."""
    release = threading.Event()
    yield release
    release.set()


def test_an_act_that_left_a_worker_running_shows_its_result_on_the_real_descriptors_and_ends_the_process(
    an_act: list[ActStop],
    process_end: list[int],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    a_worker_left_running: threading.Event,
) -> None:
    def _interrupted(_confirmed: object, *, stop: ActStop, **_kwargs: object) -> LookRecorded:
        threading.Thread(target=a_worker_left_running.wait, daemon=False).start()
        stop.unawaited = 2
        return LookRecorded.from_record(
            reading(UnscoredReading(outcome=LookOutcome.INTERRUPTED)), None
        )

    monkeypatch.setattr("knotica.cli.eval_canary_looks.run_evaluation", _interrupted)

    with pytest.raises(_Ended):
        cli_mod.main(LOOK)

    shown = capfd.readouterr()
    assert process_end == [1]
    assert '"outcome": "interrupted"' in shown.out
    assert "Stopped: interrupted" in shown.err
    assert "2 request(s) were still in flight" in shown.err


@pytest.mark.parametrize("sent", SIGNALS, ids=lambda sent: sent.name)
def test_a_signal_in_the_act_is_an_interrupt_that_sets_the_stop_and_the_command_exits_1(
    an_act: list[ActStop],
    handlers_kept: None,
    monkeypatch: pytest.MonkeyPatch,
    sent: signal.Signals,
) -> None:
    def _signalled(_confirmed: object, *, stop: ActStop, **_kwargs: object) -> NoReturn:
        an_act.append(stop)
        os.kill(os.getpid(), sent)
        raise AssertionError("the signal was not handled")

    monkeypatch.setattr("knotica.cli.eval_canary_looks.run_evaluation", _signalled)

    status = cli_mod.main(LOOK)

    (stop,) = an_act
    assert (stop.is_set(), status) == (True, 1)


def test_the_signals_are_the_processs_own_again_once_the_act_is_over(
    an_act: list[ActStop], handlers_kept: None
) -> None:
    before = {number: signal.getsignal(number) for number in SIGNALS}

    cli_mod.main(LOOK)

    assert {number: signal.getsignal(number) for number in SIGNALS} == before


def test_a_signal_the_process_was_told_to_ignore_stays_ignored_in_the_act(
    an_act: list[ActStop], handlers_kept: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    seen: list[object] = []

    def _watching(_confirmed: object, **_kwargs: object) -> Any:
        seen.append(signal.getsignal(signal.SIGHUP))
        return LookRecorded.from_record(reading(), None)

    monkeypatch.setattr("knotica.cli.eval_canary_looks.run_evaluation", _watching)

    cli_mod.main(LOOK)

    assert seen == [signal.SIG_IGN]


# --- The seal ------------------------------------------------------------------------------------


def test_the_seal_writes_to_the_real_descriptors_while_every_stream_is_closed(
    capfd: pytest.CaptureFixture[str],
) -> None:
    with sealed_channels() as seal:
        print("a library's line")
        os.write(2, b"a child's line\n")
        seal.stdout.write("the result\n")
        seal.stderr.write("the reason\n")
        seal.flush()

    shown = capfd.readouterr()
    assert (shown.out, shown.err) == ("the result\n", "the reason\n")
