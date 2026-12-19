"""``knotica loop`` -- the self-improvement watcher (observe → gate → heal).

One command owns the whole autonomous loop for a topic:

* Watching (the default): pass no mode flag and it polls forever. Each tick
  observes the default branch (new content → eval on a clone → metrics merged
  home; first observation auto-freezes the gate baseline), then processes at
  most one pending ``loop/c/*`` candidate. A regression below baseline
  triggers the arena prompt-heal. A heartbeat under ``.knotica/locks/`` lets
  ``wiki_status`` and the dashboard report the runner as alive.
* ``--once``: one watch tick (observation + at most one candidate), then exit.
* ``--set-baseline SCALAR``: freeze the gate baseline explicitly and exit
  (rarely needed now that the first observation freezes itself).
* ``--adopt-band ID [ID ...]``: put noise measurements into use as the topic's band
  and exit; ``--adopt-band none`` takes the band out of use. No eval runs. With
  ``--canary`` the ids are the canary's measurements and the act sets the canary's band
  and baseline, saying where the alarm stands; it prints through the canary's output.
* ``--autonomy on|off``: a person's switch of the topic's unattended work, then exit. The
  watcher works only while the topic reads ``on`` and the code on disk is the code it started
  with, and ends at the top of a tick that finds either no longer so.

All state lands in loop-state / ``metrics.jsonl`` via ``VaultTransaction`` --
``wiki_status`` / ``metrics_read`` remain the only dashboard data paths.
"""

from __future__ import annotations

import argparse
import shlex
import sys
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import assert_never

from knotica.cli.common import (
    EXIT_ACCESS_DENIED,
    EXIT_ERROR,
    EXIT_MISUSE,
    EXIT_SUCCESS,
    common_parent,
    console_from_args,
    principal_from_args,
    unconfigured,
)
from knotica.core.access import SHIPPED_POLICY, AccessRequest, Policy, decide
from knotica.core.arena import VariantSpec
from knotica.core.autonomy import reads_on
from knotica.core.band import Multiples, MultipleName
from knotica.core.capabilities import SCHEDULED_PASS
from knotica.core.code_freshness import CODE_CHANGED_EXIT_STATUS, CodeWatch
from knotica.core.config import diagnose
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.gapfill_config import resolve_gapfill_config
from knotica.core.loop import (
    DEFAULT_BRANCH_PREFIX,
    EvalOutcome,
    EvaluateFn,
    LoopRunner,
    build_loop_runner,
    harness_evaluate,
)
from knotica.core.loop_cadence_config import LoopCadenceConfig, resolve_loop_cadence_config
from knotica.core.loop_heartbeat import clear_heartbeat, write_heartbeat
from knotica.core.loop_observe import off_default_checkout
from knotica.core.loop_progress import read_progress
from knotica.core.loop_state import LoopDecision, read_loop_state
from knotica.core.operations.adopt_band import OUT_OF_USE, BaselineFrom, adopt_band
from knotica.core.operations.adopt_canary_band import (
    BASELINE_FROM_FLAG,
    MULTIPLE_FLAGS,
    adopt_canary_band,
)
from knotica.core.operations.switch_autonomy import STATES, switch_autonomy
from knotica.core.overview_read import READ_FAILURES
from knotica.core.principal import SCHEDULED_LOOP_PRINCIPAL, Principal
from knotica.core.status_canary import alarm_now
from knotica.core.vcs import VaultVcs
from knotica.evals.canary.alarm_tables import (
    AdoptionDone,
    AdoptionOff,
    AdoptionRefusal,
    AlarmNow,
    adoption_refusal,
    adoption_result,
)
from knotica.evals.canary.output import LocalPath, Refused, refusal_for_failure, render
from knotica.evals.canary.quiet import sealed_channels
from knotica.service.manager import current_code_fingerprint
from knotica.store import LocalFSStore

__all__ = ["configure", "run"]

#: Default poll interval; observation evals are cache-cheap on unchanged content,
#: and a beat per tick keeps the liveness readout honest.
_DEFAULT_INTERVAL_SECONDS = 5.0

#: Default HEAD-stability window before a watch-mode observation fires — long
#: enough to coalesce a multi-commit burst, short enough to feel live.
_DEFAULT_OBSERVE_QUIET_SECONDS = 20.0

#: What each flag of the adoption stands for. They default to ``None`` so that one given
#: is told from one left out -- ``--baseline-from keep`` without the mode is a misuse too;
#: the defaults stated in the help are the operation's.
_ADOPTION_MODE = "--adopt-band"
_CANARY_FLAG = "--canary"
_BASELINE_FROM_DEFAULT: BaselineFrom = "keep"


def configure(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> argparse.ArgumentParser:
    """Register the ``loop`` subcommand and its flags."""
    parser = subparsers.add_parser(
        "loop",
        parents=[common_parent()],
        help="run the self-improvement loop (watch, eval, gate, heal)",
        description=(
            "Watch a topic: eval new content on the default branch, gate loop/c/* "
            "candidates against the frozen baseline, and heal prompt regressions "
            "via the arena. First observation auto-freezes the baseline."
        ),
    )
    parser.add_argument("--topic", required=True, metavar="NAME", help="topic whose loop to run")
    parser.add_argument("--vault", metavar="PATH", help="vault root (default: knotica config)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="one watch tick, then exit")
    mode.add_argument(
        "--set-baseline",
        type=float,
        metavar="SCALAR",
        help="freeze the gate baseline and exit (no eval)",
    )
    mode.add_argument(
        "--baseline-policy",
        choices=("latest", "best"),
        metavar="{latest,best}",
        help=(
            "set the gate policy and exit: latest = baseline tracks reality; "
            "best = high-water mark (better observations ratchet it up)"
        ),
    )
    mode.add_argument(
        "--rebaseline",
        choices=("best", "latest"),
        metavar="{best,latest}",
        help=(
            "re-freeze the baseline from metrics history and exit (best = "
            "high-water mark of the current instrument; latest = newest record)"
        ),
    )
    mode.add_argument(
        "--mark-observed",
        action="store_true",
        help=(
            "recovery: adopt the current HEAD as observed (cursor advanced, stage "
            "idle) after reconciling an interrupted observation by hand; no eval"
        ),
    )
    mode.add_argument(
        _ADOPTION_MODE,
        nargs="+",
        metavar="ID",
        help=(
            "put the noise measurements ID [ID ...] into use as the topic's band and exit "
            f"(no eval); the single id '{OUT_OF_USE}' takes the band out of use instead, "
            "and then takes none of the four flags below"
        ),
    )
    mode.add_argument(
        "--autonomy",
        choices=STATES,
        metavar="{on,off}",
        help=(
            "switch the topic's unattended work on or off and exit (no eval): the loop daemon "
            "and the watcher work only on a topic that reads on; a topic with no record reads "
            "off. A person's act"
        ),
    )
    _add_adoption_flags(parser)
    parser.add_argument(
        "--interval",
        type=float,
        default=_DEFAULT_INTERVAL_SECONDS,
        metavar="SECONDS",
        help=f"watch poll interval (default: {_DEFAULT_INTERVAL_SECONDS:g})",
    )
    parser.add_argument(
        "--eval-threads",
        type=int,
        default=None,
        metavar="N",
        help=(
            "parallel workers for the eval's per-question scoring (1-8; default: "
            "harness default, 4). Results are identical to sequential; N concurrent "
            "API calls while an eval runs"
        ),
    )
    parser.add_argument(
        "--observe-quiet",
        type=float,
        default=_DEFAULT_OBSERVE_QUIET_SECONDS,
        metavar="SECONDS",
        help=(
            "watch mode: observe only after HEAD has been stable this long, so a "
            "burst of commits coalesces into one eval "
            f"(default: {_DEFAULT_OBSERVE_QUIET_SECONDS:g}; ignored by --once)"
        ),
    )
    parser.add_argument(
        "--push", metavar="REMOTE", help="git remote to push after keep/observe (e.g. origin)"
    )
    parser.add_argument(
        "--no-arena",
        action="store_true",
        help="on regression, record the failure only (skip the prompt-heal race)",
    )
    parser.add_argument(
        "--no-observe",
        action="store_true",
        help="gate loop/c/* candidates only; skip default-branch observation",
    )
    parser.add_argument(
        "--branch-prefix",
        default=DEFAULT_BRANCH_PREFIX,
        help=f"candidate branch prefix (default: {DEFAULT_BRANCH_PREFIX})",
    )
    parser.add_argument(
        "--arena-variants",
        metavar="JSON",
        help="JSON file of [{id,label,body}, ...] to race instead of generated variants",
    )
    # Demo/test seam: skip the LLM eval and return a fixed scalar. Hidden from
    # help on purpose -- never part of the advertised surface.
    parser.add_argument("--fake-scalar", type=float, help=argparse.SUPPRESS)
    return parser


def _add_adoption_flags(parser: argparse.ArgumentParser) -> None:
    """The flags that go with ``--adopt-band`` and mean nothing without it."""
    parser.add_argument(
        _CANARY_FLAG,
        action="store_true",
        help=(
            f"with {_ADOPTION_MODE}: the ids are canary measurements, and the act sets the "
            "canary's band and baseline instead of the main band; it calls no model and bills "
            "nothing, and says where the alarm stands afterwards (default: off)"
        ),
    )
    parser.add_argument(
        BASELINE_FROM_FLAG,
        choices=("keep", "mean"),
        metavar="{keep,mean}",
        help=(
            f"with {_ADOPTION_MODE}: keep the stored baseline, or set it to the mean of the "
            f"pooled repeats (default: {_BASELINE_FROM_DEFAULT})"
        ),
    )
    defaults = Multiples()
    for name, flag in MULTIPLE_FLAGS.items():
        parser.add_argument(
            flag,
            type=float,
            metavar="MULTIPLE",
            help=(
                f"with {_ADOPTION_MODE}: the {name} multiple, a number of standard errors "
                f"(default: the topic's, else {defaults.named(name):g})"
            ),
        )


def run(args: argparse.Namespace) -> int:
    """Execute the selected loop mode; returns the process exit code."""
    adoption = _adoption(args)
    if adoption is not None:
        return adoption

    vault = _resolve_vault(args.vault)
    if vault is None:
        return unconfigured(console_from_args(args))

    if args.autonomy is not None:
        return _switch(args, vault)

    runner = _build_runner(args, vault)
    try:
        one_call = _one_call(runner, args)
    except KnoticaError as refusal:
        return _refused(refusal)
    return _watch(runner, args, vault) if one_call is None else one_call


def _one_call(runner: LoopRunner, args: argparse.Namespace) -> int | None:
    """The exit status of the one-call mode asked for, or ``None`` for the watcher."""
    if args.set_baseline is not None:
        state = runner.set_baseline(args.set_baseline)
        print(
            f"baseline frozen at {state.baseline_scalar} for topic={state.topic}",
            file=sys.stderr,
        )
        return EXIT_SUCCESS

    if args.baseline_policy:
        state = runner.set_baseline_policy(args.baseline_policy)
        print(
            f"gate policy set to {state.baseline_policy} for topic={state.topic}", file=sys.stderr
        )
        return EXIT_SUCCESS

    if args.rebaseline:
        try:
            state = runner.rebaseline(args.rebaseline)
        except ValueError as error:
            print(f"knotica loop: {error}", file=sys.stderr)
            return EXIT_ERROR
        print(
            f"baseline re-frozen ({args.rebaseline}) at {state.baseline_scalar:.4f}"
            f" for topic={state.topic}",
            file=sys.stderr,
        )
        return EXIT_SUCCESS

    if args.mark_observed:
        state = runner.mark_observed()
        cursor = next(iter(state.cursors.values()), "")
        print(
            f"marked observed at {cursor[:12]} for topic={state.topic}; stage=idle",
            file=sys.stderr,
        )
        return EXIT_SUCCESS

    if args.once:
        acted_fail = _tick(runner, observe=not args.no_observe)
        return EXIT_ERROR if acted_fail else EXIT_SUCCESS

    return None


def _refused(refusal: KnoticaError) -> int:
    """Say a refusal by its code, message and fix on stderr; exit 6 for access, else 1."""
    print(f"knotica loop: {refusal.code}: {refusal.message} {refusal.fix}", file=sys.stderr)
    return EXIT_ACCESS_DENIED if refusal.code is ErrorCode.ACCESS_DENIED else EXIT_ERROR


def _switch(args: argparse.Namespace, vault: Path) -> int:
    """Switch the topic's autonomy and say where it stands; a refusal is :func:`_refused`."""
    try:
        answer = switch_autonomy(
            LocalFSStore(vault),
            vault,
            topic=args.topic,
            state=args.autonomy,
            principal=principal_from_args(args),
        )
    except KnoticaError as refusal:
        return _refused(refusal)
    print(answer["message"], file=sys.stderr)
    return EXIT_SUCCESS


def _multiples_given(args: argparse.Namespace) -> dict[MultipleName, float]:
    """The multiples the caller gave, each under its name; one left out is not here."""
    given = {name: getattr(args, _dest(flag)) for name, flag in MULTIPLE_FLAGS.items()}
    return {name: value for name, value in given.items() if value is not None}


def _dest(flag: str) -> str:
    return flag.removeprefix("--").replace("-", "_")


def _adoption_misuse(args: argparse.Namespace) -> str | None:
    """Why the arguments are not a use of ``--adopt-band``, or ``None`` when they are.

    Decided from the arguments alone, before the operation is called: the operation
    refuses a misuse of the off form and a band that is not there to take out of use with
    the same error code, so only here can the first be told from the second (exit 2 and 1).
    """
    ids = args.adopt_band
    if ids is None:
        flags = (BASELINE_FROM_FLAG, *MULTIPLE_FLAGS.values())
        given = [flag for flag in flags if getattr(args, _dest(flag)) is not None]
        given = [_CANARY_FLAG, *given] if args.canary else given
        verb = "goes" if len(given) == 1 else "go"
        return f"{', '.join(given)} {verb} only with {_ADOPTION_MODE}" if given else None
    if OUT_OF_USE not in ids:
        return None
    if len(ids) != 1:
        return f"'{OUT_OF_USE}' takes the band out of use and names no measurement besides it"
    if args.baseline_from == "mean" or _multiples_given(args):
        return f"'{OUT_OF_USE}' takes the band out of use, so it takes no 'mean' and no multiple"
    return None


def _adoption(args: argparse.Namespace) -> int | None:
    """The exit status of ``--adopt-band`` and of a flag left without it, else ``None``.

    ``None`` means neither was given. The loop's other modes need a runner and this one
    does not, so it is answered whole, ahead of them.
    """
    misuse = _adoption_misuse(args)
    if misuse is not None:
        print(f"knotica loop: {misuse}", file=sys.stderr)
        return EXIT_MISUSE
    if args.adopt_band is None:
        return None
    vault = _resolve_vault(args.vault)
    if vault is None:
        return unconfigured(console_from_args(args))
    return _adopt_canary(args, vault) if args.canary else _adopt_band(args, vault)


def _adopt_band(args: argparse.Namespace, vault: Path) -> int:
    """Put the named measurements into use as the topic's band, or take it out.

    A refusal by the operation is exit 1 with its message and fix on stderr.
    """
    result = adopt_band(
        LocalFSStore(vault),
        vault,
        topic=args.topic,
        ids=args.adopt_band,
        baseline_from=args.baseline_from or _BASELINE_FROM_DEFAULT,
        multiples=_multiples_given(args),
        principal=principal_from_args(args),
        now=datetime.now(UTC),
    )
    refusal = result.get("error")
    if isinstance(refusal, dict):
        print(f"knotica loop: {refusal['message']} {refusal['fix']}", file=sys.stderr)
        return EXIT_ERROR
    print(f"band for topic={args.topic}: {result['band']}", file=sys.stderr)
    return EXIT_SUCCESS


def _adopt_canary(args: argparse.Namespace, vault: Path) -> int:
    """Put the named canary measurements into use as the canary's band, or take it out.

    Everything the act lets out is a closed value printed by the canary's one renderer, on
    standard error; ``--json`` changes nothing, as for the main adoption.
    """
    outcome = _canary_adoption(args, vault)
    print(render(outcome, as_json=False).stderr, file=sys.stderr)
    return _canary_exit(outcome)


def _canary_adoption(
    args: argparse.Namespace, vault: Path
) -> AdoptionDone | AdoptionOff | AdoptionRefusal | Refused:
    """The act and the alarm it leaves, inside the one sealed span.

    The declaration is parsed outside it, so a malformed one still says why (exit 2). A
    refusal of the adoption's own keeps its sentence; any other failure is the closed one.
    """
    principal = principal_from_args(args)
    baseline_from = args.baseline_from or _BASELINE_FROM_DEFAULT
    store = LocalFSStore(vault)
    try:
        with sealed_channels():
            state = adopt_canary_band(
                store,
                vault,
                topic=args.topic,
                ids=args.adopt_band,
                baseline_from=baseline_from,
                multiples=_multiples_given(args),
                principal=principal,
                now=datetime.now(UTC),
                main_baseline_commit=lambda: _main_baseline_commit(store, args.topic),
            )
            alarm = AlarmNow.of(alarm_now(store, args.topic, read_loop_state(store, args.topic)))
    except KnoticaError as error:
        return adoption_refusal(error) or refusal_for_failure(error)
    except (Exception, KeyboardInterrupt) as failure:
        return refusal_for_failure(failure)
    return adoption_result(state, baseline_from, alarm, LocalPath(str(vault)))


def _main_baseline_commit(store: LocalFSStore, topic: str) -> str | None:
    """The ref the main baseline stands at, read when a refusal needs to steer to it."""
    state = read_loop_state(store, topic)
    return None if state is None else state.baseline_corpus_ref


def _canary_exit(outcome: AdoptionDone | AdoptionOff | AdoptionRefusal | Refused) -> int:
    match outcome:
        case AdoptionDone() | AdoptionOff():
            return EXIT_SUCCESS
        case AdoptionRefusal(denied=True):
            return EXIT_ACCESS_DENIED
        case AdoptionRefusal() | Refused():
            return EXIT_ERROR
        case _:
            assert_never(outcome)


def _watch(
    runner: LoopRunner,
    args: argparse.Namespace,
    vault: Path,
    *,
    policy: Policy = SHIPPED_POLICY,
) -> int:
    """Poll while the topic reads ``on`` and the code is the code it started with.

    A topic that reads ``off`` ends the watcher with one line, before its heartbeat starts
    and at the top of any tick; so does a code change settled on disk, with the restart
    status. Neither is checked inside a tick, so an end never cuts a write.

    The beat runs on its own daemon thread because a tick can legitimately take
    minutes (a real eval): beating only between ticks would let the liveness
    readout go stale exactly when the runner is doing its most important work.

    Each tick is decided afresh: a refused one prints a line and is skipped while
    the schedule goes on. ``policy`` exists so a test can put another in force.
    """
    code = CodeWatch(current_code_fingerprint())
    switched_off = _end_if_switched_off(vault, args.topic)
    if switched_off is not None:
        return switched_off
    interval = max(0.2, float(args.interval))
    print(
        f"knotica loop watching {vault} topic={args.topic}"
        f" observe={'off' if args.no_observe else 'on'}"
        f" arena={'off' if args.no_arena else 'on'} interval={interval:g}s",
        file=sys.stderr,
    )
    stop_beating = threading.Event()

    def _beat_forever() -> None:
        last_reported: tuple[str, int, str, int] | None = None
        while not stop_beating.is_set():
            write_heartbeat(vault, args.topic, interval_seconds=interval)
            progress = read_progress(vault, args.topic)
            if progress is not None:
                key = (
                    progress["phase"],
                    progress["current"],
                    progress["substage"],
                    progress["sub_current"],
                )
                if key != last_reported:
                    last_reported = key
                    counter = (
                        f" {progress['current']}/{progress['total']}" if progress["total"] else ""
                    )
                    substage = ""
                    if progress["substage"]:
                        sub_counter = (
                            f" {progress['sub_current']}/{progress['sub_total']}"
                            if progress["sub_total"]
                            else ""
                        )
                        substage = f" · {progress['substage']}{sub_counter}"
                    detail = f" — {progress['detail'][:70]}" if progress["detail"] else ""
                    print(f"  {progress['phase']}{counter}{substage}{detail}", file=sys.stderr)
            stop_beating.wait(interval)

    beater = threading.Thread(target=_beat_forever, name="loop-heartbeat", daemon=True)
    write_heartbeat(vault, args.topic, interval_seconds=interval)
    beater.start()
    # `None` until the first successful read: the runner built above already
    # resolved this table, so the first read only records the digest.
    cadence: LoopCadenceConfig | None = None
    try:
        while True:
            ended = _end_of_watch(code, vault, args.topic)
            if ended is not None:
                return ended
            if _scheduled_pass_allowed(vault, args.topic, policy):
                _tick(runner, observe=not args.no_observe)
            time.sleep(interval)
            runner, cadence = _refresh_runner(runner, cadence, args, vault)
    except KeyboardInterrupt:
        print("loop stopped", file=sys.stderr)
        return EXIT_SUCCESS
    except KnoticaError as refusal:
        # A pass refused where it writes (a switch turned off mid-tick, a build below the
        # floor) ends the watcher, as the switch read at a tick's top does: one line, status 1.
        _refused(refusal)
        return EXIT_ERROR
    finally:
        stop_beating.set()
        beater.join(timeout=2.0)
        clear_heartbeat(vault, args.topic)


def _end_of_watch(code: CodeWatch, vault: Path, topic: str) -> int | None:
    """The status the watcher ends with at a tick's top, or ``None`` to go on.

    The code is probed first: a settled change ends the watcher with the restart status
    whatever the topic's switch reads.
    """
    if code.probe(current_code_fingerprint()) is not None:
        print(
            "knotica loop: the code on disk changed since the watcher started; ending with"
            f" status {CODE_CHANGED_EXIT_STATUS} so that a person can start the watcher again"
            " on the new code.",
            file=sys.stderr,
        )
        return CODE_CHANGED_EXIT_STATUS
    return _end_if_switched_off(vault, topic)


def _end_if_switched_off(vault: Path, topic: str) -> int | None:
    """``EXIT_ERROR``, after one line naming the act that switches ``topic`` on, if it reads off."""
    if _reads_on(vault, topic):
        return None
    switch_on = (
        f"knotica improve loop --topic {shlex.quote(topic)} --vault {shlex.quote(str(vault))}"
        " --autonomy on"
    )
    print(
        f"knotica loop: topic {topic} is switched off, so the watcher ends; a person switches"
        f" it on with `{switch_on}`.",
        file=sys.stderr,
    )
    return EXIT_ERROR


def _reads_on(vault: Path, topic: str) -> bool:
    """Whether the topic reads ``on``; a switch that cannot be read is no permission."""
    try:
        return reads_on(VaultVcs(vault), topic)
    except READ_FAILURES:
        return False


def _scheduled_pass_allowed(vault: Path, topic: str, policy: Policy) -> bool:
    """Whether the loop may run this tick; a refusal is said on stderr, and a checkout off the
    default branch where a tick's message goes, once per tick."""
    refusal = decide(
        AccessRequest(SCHEDULED_PASS, SCHEDULED_LOOP_PRINCIPAL, str(vault), topic), policy
    )
    if refusal is not None:
        print(refusal.command_line(), file=sys.stderr)
        return False
    off_default = off_default_checkout(VaultVcs(vault))
    if off_default is not None:
        print(off_default)
    return off_default is None


def _refresh_runner(
    runner: LoopRunner,
    cadence: LoopCadenceConfig | None,
    args: argparse.Namespace,
    vault: Path,
) -> tuple[LoopRunner, LoopCadenceConfig | None]:
    """Rebuild the runner only when the resolved ``[loop]`` table actually changed.

    A rebuild picks up a scorer switched from the dashboard without a restart --
    that is the whole point of rebuilding at all. But the runner also holds the
    observe debounce (``_pending_head``/``_pending_since``) in memory, so
    rebuilding on *every* tick resets the quiet window on every tick and watch
    mode never observes again. Keying the rebuild on the config digest gives a
    steady-state watcher one long-lived runner and still reacts on the very next
    tick after a change.

    A config that has gone unreadable logs and keeps the current runner: a
    transient bad ``[loop]`` value must not kill an unattended watcher that was
    healthy a second ago.
    """
    try:
        current = resolve_loop_cadence_config()
        if cadence is None or current == cadence:
            return runner, current
        return _build_runner(args, vault), current
    except KnoticaError as error:
        print(
            f"knotica loop: [loop] config unusable ({error}); keeping current settings",
            file=sys.stderr,
        )
        return runner, cadence


def _tick(runner: LoopRunner, *, observe: bool) -> bool:
    """One watch tick; returns True when an acted-on step failed its gate."""
    failed = False
    if observe:
        observed = runner.observe_default()
        if observed.acted:
            print(observed.message)
            failed |= observed.decision is LoopDecision.fail
    candidate = runner.poll_once()
    if candidate.acted:
        print(candidate.message)
        failed |= candidate.decision is LoopDecision.fail
    return failed


#: The truthy-when-given mode flags that make a run one call rather than the
#: poll-forever watcher; ``--set-baseline`` is tested apart because ``0.0`` is falsy.
#: ``--adopt-band`` and ``--autonomy`` build no runner, so they are not here.
_ONE_CALL_FLAGS = ("once", "baseline_policy", "rebaseline", "mark_observed")


def _runner_principal(args: argparse.Namespace) -> Principal:
    """Who the runner acts as: the caller for a single call, the loop itself for the watcher.

    The declaration is parsed even for the watcher, so a malformed one is refused
    (exit 2) before a runner is built rather than ignored.
    """
    declared = principal_from_args(args)
    one_call = getattr(args, "set_baseline", None) is not None or any(
        getattr(args, flag, None) for flag in _ONE_CALL_FLAGS
    )
    return declared if one_call else SCHEDULED_LOOP_PRINCIPAL


def _build_runner(args: argparse.Namespace, vault: Path) -> LoopRunner:
    principal = _runner_principal(args)
    evaluate: Callable[..., EvalOutcome] = harness_evaluate
    if args.eval_threads is not None:
        evaluate = partial(harness_evaluate, num_threads=max(1, args.eval_threads))
    if args.fake_scalar is not None:
        evaluate = _fake_evaluate_factory(args.fake_scalar)
    return build_loop_runner(
        vault,
        args.topic,
        evaluate=evaluate,
        branch_prefix=args.branch_prefix,
        push_remote=args.push,
        arena_enabled=not args.no_arena,
        # No explicit scorer: the factory resolves `[loop] arena_scorer` from
        # config at each build. Passing `heuristic_arena_score` here (as this
        # once did) silently outranked the config, so the dashboard's scorer
        # switch could never reach a CLI watcher.
        arena_score=None,
        arena_variants=_load_variants(args.arena_variants) if args.arena_variants else None,
        # Opt-in loop-side gap-fill batch, gated by the [gapfill] config table (off
        # by default). The resolved config is always passed; the drain only runs
        # when the config flag is enabled.
        gapfill_config=resolve_gapfill_config(),
        # One-shot invocations observe immediately; only watch mode debounces.
        observe_quiet_seconds=0.0 if args.once else max(0.0, args.observe_quiet),
        principal=principal,
    )


def _load_variants(path: str) -> list[VariantSpec]:
    import json

    payload = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise SystemExit("--arena-variants must be a JSON array")
    return [
        VariantSpec(
            id=str(item["id"]),
            label=str(item.get("label") or item["id"]),
            body=str(item["body"]),
        )
        for item in payload
    ]


def _resolve_vault(explicit: str | None) -> Path | None:
    if explicit:
        return Path(explicit).expanduser().resolve()
    diagnosis = diagnose()
    if diagnosis.vault is None:
        return None
    return Path(diagnosis.vault.path)


def _fake_evaluate_factory(scalar: float) -> EvaluateFn:
    """Zero-network evaluate: clone the ref, fabricate a metrics record at ``scalar``."""

    def _evaluate(topic: str, source_root: Path, ref: str | None) -> EvalOutcome:
        import tempfile
        from datetime import UTC, datetime

        from knotica.core.loop import wrap_harness_result
        from knotica.core.records import MetricsComponents, MetricsRecord
        from knotica.core.vcs import VaultVcs
        from knotica.evals.harness import EvalRunResult

        dest = Path(tempfile.mkdtemp(prefix="knotica-loop-fake-"))
        clone = VaultVcs(source_root).clone_to(dest, ref)
        record = MetricsRecord(
            topic=topic,
            timestamp=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            generation=0,
            harness_version="fake-loop",
            scalar=float(scalar),
            components=MetricsComponents(
                qa_accuracy=float(scalar),
                citation_validity=1.0,
                lint_violations=0.0,
                token_cost=0.0,
            ),
            n_examples=1,
            corpus_ref=f"git:{clone.head_sha()}",
            artifact_ref=None,
        )
        return wrap_harness_result(EvalRunResult(record=record, clone_root=clone.root))

    return _evaluate
