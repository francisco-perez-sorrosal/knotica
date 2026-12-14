"""``improve eval --canary`` and ``--canary --repeats`` on the command line: the two looks' face.

What the command decides before it spends is pinned here against a real temporary vault and no
model: each misuse in the order the command checks it, the previews as the renderer builds
them, every refusal with the status it exits and the order the refusals come in, the money (a
preview bills nothing, an amount below the estimate is refused, nothing runs unconfirmed), and
the closed output of a failure of any kind. A client that fails the test when it is built or
called stands in for the model, and the vault's head and ``git status`` are read before and
after, so "billed nothing and wrote nothing" is a fact the test reads. The two acts themselves
are not here: a confirmed run reaches the function that carries it out, which these tests
replace. Every record and question is invented.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NoReturn

import pytest

import knotica.cli as cli_mod
from knotica.cli.common import (
    EXIT_ERROR,
    EXIT_MISUSE,
    EXIT_NO_CANARY,
    EXIT_NOT_CONFIGURED,
    EXIT_SUCCESS,
)
from knotica.core.band import CanaryBand, CanaryBaseline, CanaryState, Multiples
from knotica.core.loop_state import LoopState
from knotica.core.records.canary import LookOutcome, UnscoredReading
from knotica.evals.canary.look_output import LookRecorded, MeasurementRecorded
from knotica.evals.canary.look_plan import Confirmed, LookPlan
from knotica.evals.canary.output import Refused, RefusalReason
from knotica.evals.canary.seal import canary_state_path
from knotica.evals.config import harness_version
from knotica.evals.judge import JUDGE_PROMPT_HASH
from knotica.evals.llm import (
    API_KEY_ENV_VAR,
    OAUTH_TOKEN_ENV_VAR,
    AnthropicClient,
    Completion,
    TokenUsage,
)
from knotica.core.models_config import resolve_models_config
from support.vault import run_git
from test_canary_in_force import a_question, write_canary
from test_canary_measurement_record import measurement, stopped_after_one
from test_canary_records import reading

TOPIC = "agentic-systems"
BASE = ["improve", "eval", "--topic", TOPIC]
EVALUATE = [*BASE, "--canary"]
MEASURE = [*BASE, "--canary", "--repeats", "3"]
UNPRICED = "a-model-the-price-table-lacks"
QUESTIONS = tuple(a_question(number) for number in range(1, 4))
KEYS = tuple(question.citation_key for question in QUESTIONS)
CREDENTIAL = "zzcredentialwordzz"
#: A word of text that must never leave a look: an exception's message.
FAILURE = "zzexceptionwordzz"
JUDGE_AMOUNT = "0.000001"


def _commit_all(vault: Path, message: str) -> str:
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-q", "-m", message)
    return run_git(vault, "rev-parse", "HEAD").strip()


def _store_sources(vault: Path) -> None:
    folder = vault / "sources" / TOPIC
    for key in KEYS:
        (folder / f"{key}.md").write_text(f"# {key}\n\nProse of {key}.\n", encoding="utf-8")


@pytest.fixture
def vault(vault_config: Path, template_vault: Path) -> Path:
    """A topic with a frozen canary of three questions and the source record each cites."""
    write_canary(template_vault, QUESTIONS, topic=TOPIC)
    _store_sources(template_vault)
    _commit_all(template_vault, "freeze the canary and store its records")
    return template_vault


@pytest.fixture
def no_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make building or calling the model's client a failure: a preview and a refusal never reach it."""

    def _called(*_a: object, **_k: object) -> NoReturn:
        raise AssertionError("a canary preview or refusal reached the model's client")

    monkeypatch.setattr("knotica.evals.llm.AnthropicClient.__init__", _called)
    monkeypatch.setattr("knotica.evals.llm.AnthropicClient.complete", _called)


@pytest.fixture
def no_vault_resolved(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make resolving the vault or the models a failure: a misuse is refused before either."""

    def _resolved(*_a: object, **_k: object) -> NoReturn:
        raise AssertionError("a misused canary command resolved the configuration or the vault")

    monkeypatch.setattr("knotica.cli.eval.diagnose", _resolved)
    monkeypatch.setattr("knotica.cli.eval_canary.diagnose", _resolved)
    monkeypatch.setattr("knotica.cli.eval_canary.resolve_models_config", _resolved)


@pytest.fixture
def no_other_act(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every act a canary look must never fall into a failure."""

    def _reached(*_a: object, **_k: object) -> NoReturn:
        raise AssertionError("a canary look fell through into another act")

    monkeypatch.setattr("knotica.cli.eval.run_eval", _reached)
    monkeypatch.setattr("knotica.cli.eval._run_bootstrap", _reached)
    monkeypatch.setattr("knotica.cli.eval_repeats.run", _reached)
    monkeypatch.setattr("knotica.cli.eval_canary.run_generation", _reached)


@dataclass
class Counting:
    """The model's one network call, replaced: it counts the requests and answers none."""

    requests: int = 0

    def complete(self, **_call: object) -> Completion:
        self.requests += 1
        return Completion(text="{}", usage=TokenUsage(input_tokens=1, output_tokens=1))


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch) -> Counting:
    """The real client class, a credential as a person's would be, and a count of requests."""
    counting = Counting()
    monkeypatch.setenv(OAUTH_TOKEN_ENV_VAR, CREDENTIAL)
    monkeypatch.delenv(API_KEY_ENV_VAR, raising=False)
    monkeypatch.setattr(
        AnthropicClient, "complete", lambda _self, **call: counting.complete(**call)
    )
    return counting


def _state(vault: Path) -> tuple[str, str]:
    return run_git(vault, "rev-parse", "HEAD"), run_git(vault, "status", "--porcelain", "--ignored")


def _run(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    status = cli_mod.main(argv)
    captured = capsys.readouterr()
    return status, captured.out, captured.err


def _preview(
    capsys: pytest.CaptureFixture[str], mode: list[str] = EVALUATE, *flags: str
) -> dict[str, Any]:
    status, out, err = _run([*mode, "--json", *flags], capsys)
    assert status == EXIT_SUCCESS, err
    return dict(json.loads(out))


def _leaks(*streams: str) -> list[str]:
    """What of the canary the streams hold: a question's words or the key of a record it cites."""
    words = {word for question in QUESTIONS for word in question.question.split()}
    held = [word for word in words if word.isalpha() and len(word) > 6]
    held += list(KEYS)
    return [word for word in held if any(word in text for text in streams)]


# --- the misuse list: before any configuration or vault work, naming its flag ------------------

#: (the flags typed, the flag the refusal names first), in no order of their own.
MISUSES = [
    ("--canary --repeats 3 --bootstrap", "--repeats"),
    ("--canary --n-judge-samples 3", "--n-judge-samples"),
    ("--canary --judge-snapshot m", "--judge-snapshot"),
    ("--canary --worker-snapshot m", "--worker-snapshot"),
    ("--canary --repeats 3 --n-judge-samples 3", "--n-judge-samples"),
    ("--canary --repeats 3 --seed ab", "--seed"),
    ("--canary --size 3", "--size"),
    ("--canary --repeats 3 --exclude-document a", "--exclude-document"),
    ("--canary --bootstrap --max-usd 5", "--max-usd"),
    ("--canary --bootstrap --max-total-tokens 500", "--max-total-tokens"),
    ("--canary --bootstrap --num-threads 2", "--num-threads"),
    ("--canary --repeats 1", "--repeats"),
    ("--canary --repeats 0", "--repeats"),
    ("--canary --max-usd 0", "--max-usd"),
    ("--canary --max-usd nan", "--max-usd"),
    ("--canary --max-total-tokens 0", "--max-total-tokens"),
    ("--canary --num-threads 0", "--num-threads"),
    ("--canary --num-threads 999", "--num-threads"),
    ("--canary --confirm-usd 0", "--confirm-usd"),
    ("--canary --repeats 3 --confirm-usd -1", "--confirm-usd"),
]
#: Two misuses typed at once, and the one the list names first.
MISUSE_ORDER = [
    ("--canary --repeats 3 --bootstrap --max-usd 5", "--repeats"),
    ("--canary --bootstrap --max-usd 5 --judge-snapshot m", "--judge-snapshot"),
    ("--canary --bootstrap --num-threads 2 --max-total-tokens 5", "--max-total-tokens"),
    ("--canary --bootstrap --max-total-tokens 5 --max-usd 5", "--max-usd"),
    ("--canary --bootstrap --max-usd 5 --size 0", "--max-usd"),
    ("--canary --repeats 1 --seed ab", "--seed"),
    ("--canary --repeats 1 --max-usd 0", "--repeats"),
    ("--canary --max-usd 0 --num-threads 0", "--max-usd"),
    ("--canary --num-threads 0 --confirm-usd 0", "--num-threads"),
]


@pytest.mark.parametrize(("flags", "named"), MISUSES)
def test_each_misuse_exits_2_naming_its_flag_before_any_configuration_or_vault_work(
    flags: str,
    named: str,
    no_vault_resolved: None,
    no_model: None,
    capsys: pytest.CaptureFixture[str],
):
    status, out, err = _run([*BASE, *flags.split()], capsys)

    assert status == EXIT_MISUSE
    assert err.split()[0] == named, err
    assert out == ""


@pytest.mark.parametrize(("flags", "first"), MISUSE_ORDER)
def test_two_misuses_at_once_name_the_first_of_the_list(
    flags: str, first: str, no_vault_resolved: None, capsys: pytest.CaptureFixture[str]
):
    status, _, err = _run([*BASE, *flags.split()], capsys)

    assert status == EXIT_MISUSE
    assert err.split()[0] == first, err


def test_a_generation_refuses_the_caps_with_a_sentence_that_says_what_bounds_it(
    no_vault_resolved: None, capsys: pytest.CaptureFixture[str]
):
    _, _, err = _run([*BASE, "--canary", "--bootstrap", "--max-usd", "5"], capsys)

    assert "--confirm-usd" in err and "bounds a generation" in err


def test_the_three_caps_are_honoured_by_a_look_and_reach_the_act_in_its_configuration(
    vault: Path, no_model: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    seen: list[Any] = []

    def _act(confirmed: Confirmed, **kwargs: Any) -> Refused:
        seen.append((confirmed, kwargs["config"]))
        return Refused(reason=RefusalReason.FAILED)

    monkeypatch.setattr("knotica.cli.eval_canary.run_evaluation", _act)
    monkeypatch.setattr("knotica.cli.eval_canary.AnthropicClient", lambda: object())
    flags = ["--max-usd", "3", "--max-total-tokens", "1234", "--num-threads", "2"]

    _run([*EVALUATE, *flags, "--confirm-usd", "10"], capsys)

    ((confirmed, config),) = seen
    assert (config.max_usd, config.max_total_tokens, config.num_threads) == (3.0, 1234, 2)
    assert (confirmed.plan.max_usd, confirmed.plan.max_total_tokens) == (3.0, 1234)


#: The flags a person reads about in `improve eval --help` to run or pay for a look.
HELPED = ("canary", "ref", "repeats", "confirm_usd", "max_usd", "max_total_tokens", "num_threads")


def _eval_parser() -> Any:
    root, _ = cli_mod.build_parser()
    improve = root._subparsers._group_actions[0].choices["improve"]
    return improve._subparsers._group_actions[0].choices["eval"]


def test_every_flag_of_the_looks_states_its_default_in_its_help():
    helps = {action.dest: action.help or "" for action in _eval_parser()._actions}

    for dest in HELPED:
        assert "default" in helps[dest], dest


def test_the_help_tells_the_four_uses_apart_and_what_each_costs():
    helps = {action.dest: action.help or "" for action in _eval_parser()._actions}
    canary = " ".join(helps["canary"].split())

    for use in ("--bootstrap", "--repeats", "golden"):
        assert use in canary, use
    for cost in ("generat", "evaluat", "measur"):
        assert cost in canary, cost
    assert "preview" in canary and "--confirm-usd" in canary


def test_a_look_previews_for_free_with_its_pairing_its_looks_and_its_basis(
    vault: Path, no_model: None, capsys: pytest.CaptureFixture[str]
):
    before = _state(vault)

    preview = _preview(capsys)

    assert preview["preview"] is True
    assert (preview["paired"], preview["looks"], preview["questions"]) == (None, 0, 3)
    assert (preview["estimate_basis"], preview["band"]) == ("ceiling", {"state": "none"})
    assert preview["corpus_ref"] == f"git:{before[0].strip()}"
    assert _state(vault) == before


def test_a_measurement_previews_for_free_with_the_repeats_it_asks_and_the_looks_it_adds(
    vault: Path, no_model: None, capsys: pytest.CaptureFixture[str]
):
    before = _state(vault)

    preview = _preview(capsys, MEASURE)

    assert preview["preview"] is True
    assert (preview["repeats_asked"], preview["looks"], preview["questions"]) == (3, 0, 3)
    assert preview["estimate_basis"] == "ceiling"
    assert preview["estimated_usd"] == pytest.approx(3 * preview["max_usd"])
    assert _state(vault) == before


@pytest.mark.parametrize("mode", [EVALUATE, MEASURE], ids=["look", "measurement"])
def test_a_preview_without_json_is_the_table_on_standard_output(
    mode: list[str], vault: Path, no_model: None, capsys: pytest.CaptureFixture[str]
):
    status, out, err = _run(mode, capsys)

    assert (status, err) == (EXIT_SUCCESS, "")
    assert "(preview)" in out and "--confirm-usd" in out
    assert _leaks(out) == []


def test_a_look_names_the_commit_it_looks_at_and_why(
    vault: Path, no_model: None, capsys: pytest.CaptureFixture[str]
):
    first = run_git(vault, "rev-parse", "HEAD~1").strip()

    _, head_out, _ = _run(EVALUATE, capsys)
    _, ref_out, _ = _run([*EVALUATE, "--ref", first], capsys)

    assert "the vault's head: no main reading yet" in head_out
    assert first[:7] in ref_out and "(--ref)" in ref_out


def test_a_look_defaults_to_the_commit_of_the_newest_main_reading(
    vault: Path, no_model: None, capsys: pytest.CaptureFixture[str]
):
    from knotica.core.records import MetricsComponents, MetricsRecord

    config = resolve_models_config().to_harness_base()
    commit = run_git(vault, "rev-parse", "HEAD").strip()
    line = MetricsRecord(
        topic=TOPIC,
        timestamp="2026-12-01T10:00:00+00:00",
        generation=1,
        harness_version=harness_version(JUDGE_PROMPT_HASH, config),
        scalar=0.8,
        components=MetricsComponents(
            qa_accuracy=0.8, citation_validity=0.8, lint_violations=0.0, token_cost=0.1
        ),
        n_examples=3,
        corpus_ref=f"git:{commit}",
        artifact_ref=None,
    )
    (vault / TOPIC / ".knotica" / "metrics.jsonl").write_text(line.to_json_line() + "\n")
    _commit_all(vault, "a main reading")

    _, out, _ = _run(EVALUATE, capsys)

    assert commit[:7] in out and "the newest main reading's" in out
    assert _preview(capsys)["paired"] == 1


def test_a_measurement_defaults_to_the_commit_the_main_baseline_records(
    vault: Path, no_model: None, capsys: pytest.CaptureFixture[str]
):
    baseline = run_git(vault, "rev-parse", "HEAD").strip()
    state = LoopState(topic=TOPIC, baseline_scalar=0.8, baseline_corpus_ref=f"git:{baseline}")
    (vault / TOPIC / ".knotica" / "loop-state.json").write_text(state.model_dump_json())
    _commit_all(vault, "a later commit with a baseline")

    _, out, _ = _run(MEASURE, capsys)
    _, head_out, _ = _run([*MEASURE, "--ref", "HEAD"], capsys)

    assert baseline[:7] in out and "the main baseline's commit" in out
    assert "(--ref)" in head_out


def _adopt(vault: Path, *, set_sha: str) -> None:
    fields: dict[str, Any] = {
        "harness_version": "h-1",
        "judge_samples": 3,
        "canary_manifest_sha": set_sha,
        "measurement_ids": ("20261208T100000Z-aaaaaaaa", "20261208T110000Z-bbbbbbbb"),
    }
    band = CanaryBand(
        spread=0.0123,
        spread_upper=0.02,
        repeats=5,
        questions=3,
        adopted_at=datetime(2026, 12, 8, 10, 30, tzinfo=UTC),
        multiples=Multiples(),
        **fields,
    )
    baseline = CanaryBaseline(scalar=0.8, baseline_runs=5, baseline_corpus_ref="c0ffee", **fields)
    state = CanaryState(topic=TOPIC, band=band, baseline=baseline)
    (vault / canary_state_path(TOPIC)).write_text(state.model_dump_json(), encoding="utf-8")
    _commit_all(vault, "put the canary's band into use")


def _set_in_force(vault: Path) -> str:
    manifest = json.loads((vault / TOPIC / ".knotica" / "canary" / "MANIFEST.json").read_text())
    return str(manifest["sha256"])


@pytest.mark.parametrize(
    ("other_set", "shown"),
    [
        pytest.param(None, ("in_use", 0.0123), id="in-use"),
        pytest.param("e" * 64, ("stale", 0.0123), id="stale-for-another-set"),
    ],
)
def test_a_look_previews_the_band_that_was_put_into_use_and_whether_it_is_stale(
    other_set: str | None,
    shown: tuple[str, float],
    vault: Path,
    no_model: None,
    capsys: pytest.CaptureFixture[str],
):
    _adopt(vault, set_sha=other_set or _set_in_force(vault))

    band = _preview(capsys)["band"]

    assert (band["state"], band["spread"]) == shown


# --- the refusals, in the order they come, each with its status ---------------------------------

ORDER = ("no-canary", "unloadable", "branch", "commit", "unpriced", "records", "amount")
#: What each refusal exits with, and a phrase of its sentence.
REFUSED: dict[str, tuple[int, str]] = {
    "no-canary": (EXIT_NO_CANARY, "has no frozen canary"),
    "unloadable": (EXIT_ERROR, "cannot be loaded (manifest)"),
    "branch": (EXIT_ERROR, "checked out"),
    "commit": (EXIT_ERROR, "is not on the default branch's line"),
    "unpriced": (EXIT_MISUSE, "is not in the price table"),
    "records": (EXIT_ERROR, "source records are not in the vault at that commit"),
    "amount": (EXIT_ERROR, "is below the estimated cost"),
}


def _default_branch(vault: Path) -> str:
    return run_git(vault, "symbolic-ref", "--short", "HEAD").strip()


def _a_side_commit(vault: Path) -> str:
    """A commit on a side branch the default branch's first-parent line never holds."""
    default = _default_branch(vault)
    run_git(vault, "checkout", "-q", "-b", "side")
    (vault / "side.txt").write_text("x\n", encoding="utf-8")
    commit = _commit_all(vault, "a side commit")
    run_git(vault, "checkout", "-q", default)
    return commit


def _stack(problems: tuple[str, ...], vault: Path, vault_config: Path) -> list[str]:
    """Put every problem of ``problems`` into the vault at once; the flags that go with them."""
    flags: list[str] = []
    side = _a_side_commit(vault)
    if "no-canary" in problems:
        run_git(vault, "rm", "-rq", f"{TOPIC}/.knotica/canary")
        _commit_all(vault, "remove the canary")
    elif "unloadable" in problems:
        (vault / TOPIC / ".knotica" / "canary" / "MANIFEST.json").write_text("not a manifest\n")
        _commit_all(vault, "damage the canary's manifest")
    if "commit" in problems:
        flags += ["--ref", side]
    if "branch" in problems:
        run_git(vault, "checkout", "-q", "-b", "elsewhere")
    if "unpriced" in problems:
        with vault_config.open("a", encoding="utf-8") as config:
            config.write(f'\n[models]\njudge = "{UNPRICED}"\n')
    if "records" in problems:
        run_git(vault, "rm", "-rq", f"sources/{TOPIC}")
        _commit_all(vault, "lose the records")
    if "amount" in problems:
        flags += ["--confirm-usd", JUDGE_AMOUNT]
    return flags


#: Each refusal as the first one that holds, for a look and (all of them) for a measurement.
CASES = [(first, False) for first in ORDER if first != "records"] + [(f, True) for f in ORDER]


@pytest.mark.parametrize(("first", "measuring"), CASES)
def test_the_refusals_come_in_their_order_each_with_its_status_and_a_fix_and_no_request(
    first: str,
    measuring: bool,
    vault: Path,
    vault_config: Path,
    no_model: None,
    capsys: pytest.CaptureFixture[str],
):
    problems = tuple(p for p in ORDER[ORDER.index(first) :] if measuring or p != "records")
    flags = _stack(problems, vault, vault_config)
    before = _state(vault)

    status, out, err = _run([*(MEASURE if measuring else EVALUATE), *flags], capsys)

    exit_code, sentence = REFUSED[first]
    assert (status, out) == (exit_code, ""), err
    assert sentence in err
    assert "To fix: " in err
    assert _leaks(out, err) == []
    assert _state(vault) == before


def test_a_ref_that_names_no_commit_exits_2_and_never_echoes_the_text(
    vault: Path, no_model: None, capsys: pytest.CaptureFixture[str]
):
    status, out, err = _run([*EVALUATE, "--ref", FAILURE], capsys)

    assert (status, out) == (EXIT_MISUSE, "")
    assert "--ref" in err and FAILURE not in err


@pytest.mark.parametrize(
    ("damage", "reason"),
    [
        pytest.param(("MANIFEST.json", "not a manifest\n"), "manifest", id="manifest"),
        pytest.param(("canary.jsonl", "{}\n"), "seal", id="seal"),
    ],
)
def test_an_unloadable_canary_exits_1_naming_the_first_reason(
    damage: tuple[str, str],
    reason: str,
    vault: Path,
    no_model: None,
    capsys: pytest.CaptureFixture[str],
):
    name, text = damage
    (vault / TOPIC / ".knotica" / "canary" / name).write_text(text, encoding="utf-8")
    _commit_all(vault, "damage the canary")

    status, out, err = _run([*MEASURE, "--confirm-usd", "50"], capsys)

    assert (status, out) == (EXIT_ERROR, "")
    assert f"({reason})" in err and "To fix: " in err


def test_without_a_configured_vault_the_command_exits_3(
    unconfigured_env: Path, no_model: None, capsys: pytest.CaptureFixture[str]
):
    status, out, _ = _run(EVALUATE, capsys)

    assert (status, out) == (EXIT_NOT_CONFIGURED, "")


@pytest.mark.parametrize("mode", [EVALUATE, MEASURE], ids=["look", "measurement"])
def test_an_amount_below_the_estimate_exits_1_naming_both_and_calls_nothing(
    mode: list[str], vault: Path, no_model: None, capsys: pytest.CaptureFixture[str]
):
    estimate = float(_preview(capsys, mode)["estimated_usd"])
    too_little = f"{estimate / 2:g}"
    before = _state(vault)

    status, out, err = _run([*mode, "--confirm-usd", too_little], capsys)

    assert (status, out) == (EXIT_ERROR, "")
    assert too_little in err and "below the estimated cost" in err
    assert _state(vault) == before


@pytest.mark.parametrize("mode", [EVALUATE, MEASURE], ids=["look", "measurement"])
def test_an_unpriced_model_exits_2_naming_it_before_any_request(
    mode: list[str],
    vault: Path,
    vault_config: Path,
    no_model: None,
    capsys: pytest.CaptureFixture[str],
):
    with vault_config.open("a", encoding="utf-8") as config:
        config.write(f'\n[models]\njudge = "{UNPRICED}"\n')

    status, out, err = _run([*mode, "--confirm-usd", "50"], capsys)

    assert (status, out) == (EXIT_MISUSE, "")
    assert UNPRICED in err


@pytest.mark.parametrize("mode", [EVALUATE, MEASURE], ids=["look", "measurement"])
def test_the_amount_the_preview_printed_is_enough_and_one_unit_below_it_is_not(
    mode: list[str],
    vault: Path,
    no_other_act: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    reached: list[float] = []

    def _act(confirmed: Confirmed, **_kwargs: object) -> Refused:
        reached.append(confirmed.confirmed_usd)
        return Refused(reason=RefusalReason.FAILED)

    monkeypatch.setattr("knotica.cli.eval_canary.run_evaluation", _act)
    monkeypatch.setattr("knotica.cli.eval_canary.run_measurement", _act)
    monkeypatch.setattr("knotica.cli.eval_canary.AnthropicClient", lambda: object())
    estimate = float(_preview(capsys, mode)["estimated_usd"])

    _run([*mode, "--confirm-usd", f"{estimate - 0.01:.6f}"], capsys)
    assert reached == []
    _run([*mode, "--confirm-usd", f"{estimate:.6f}"], capsys)

    assert reached == [pytest.approx(estimate)]


def test_a_confirmed_look_reaches_the_evaluation_with_its_plan_and_nothing_else(
    vault: Path,
    no_other_act: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    seen: list[dict[str, Any]] = []

    def _act(confirmed: Confirmed, **kwargs: Any) -> Refused:
        seen.append({"confirmed": confirmed, **kwargs})
        return Refused(reason=RefusalReason.FAILED)

    monkeypatch.setattr("knotica.cli.eval_canary.run_evaluation", _act)
    monkeypatch.setattr("knotica.cli.eval_canary.AnthropicClient", lambda: "the client")

    _run([*EVALUATE, "--confirm-usd", "50"], capsys)

    (call,) = seen
    assert isinstance(call["confirmed"].plan, LookPlan)
    assert call["confirmed"].confirmed_usd == 50.0
    assert call["client"] == "the client"
    assert call["source_root"] == vault
    assert call["principal"].kind == "human"


@pytest.mark.parametrize(
    ("outcome", "status"),
    [
        pytest.param(None, EXIT_SUCCESS, id="scored"),
        pytest.param(LookOutcome.CEILING, EXIT_ERROR, id="ceiling"),
        pytest.param(LookOutcome.FAILED, EXIT_ERROR, id="failed"),
        pytest.param(LookOutcome.INTERRUPTED, EXIT_ERROR, id="interrupted"),
    ],
)
def test_a_look_exits_0_only_when_it_scored(
    outcome: LookOutcome | None,
    status: int,
    vault: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    record = reading() if outcome is None else reading(UnscoredReading(outcome=outcome))
    done = LookRecorded.from_record(record, None)
    monkeypatch.setattr("knotica.cli.eval_canary.run_evaluation", lambda *_a, **_k: done)
    monkeypatch.setattr("knotica.cli.eval_canary.AnthropicClient", lambda: object())

    got, out, _ = _run([*EVALUATE, "--json", "--confirm-usd", "50"], capsys)

    assert got == status
    assert json.loads(out)["preview"] is False


@pytest.mark.parametrize(
    ("kept_all", "status"),
    [pytest.param(True, EXIT_SUCCESS, id="kept-every-repeat"), pytest.param(False, EXIT_ERROR, id="stopped")],
)  # fmt: skip
def test_a_measurement_exits_0_only_when_it_kept_every_repeat_it_was_asked(
    kept_all: bool,
    status: int,
    vault: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    done = MeasurementRecorded.from_record(measurement() if kept_all else stopped_after_one())
    monkeypatch.setattr("knotica.cli.eval_canary.run_measurement", lambda *_a, **_k: done)
    monkeypatch.setattr("knotica.cli.eval_canary.AnthropicClient", lambda: object())

    got, out, _ = _run([*MEASURE, "--json", "--confirm-usd", "50"], capsys)

    assert got == status
    assert json.loads(out)["preview"] is False


def test_without_a_credential_a_confirmed_look_exits_3_naming_both_variables_before_any_request(
    vault: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.delenv(OAUTH_TOKEN_ENV_VAR, raising=False)
    monkeypatch.delenv(API_KEY_ENV_VAR, raising=False)
    before = _state(vault)

    status, out, err = _run([*EVALUATE, "--confirm-usd", "50"], capsys)

    assert (status, out) == (EXIT_NOT_CONFIGURED, "")
    assert OAUTH_TOKEN_ENV_VAR in err and API_KEY_ENV_VAR in err
    assert _state(vault) == before


@pytest.mark.parametrize("mode", [EVALUATE, MEASURE], ids=["look", "measurement"])
def test_a_confirmed_run_that_reaches_a_stub_exits_1_bills_nothing_and_writes_nothing(
    mode: list[str],
    vault: Path,
    model: Counting,
    no_other_act: None,
    capsys: pytest.CaptureFixture[str],
):
    before = _state(vault)

    status, out, err = _run([*mode, "--confirm-usd", "50"], capsys)

    assert (status, out) == (EXIT_ERROR, "")
    assert err.startswith("knotica: ")
    assert (model.requests, _state(vault)) == (0, before)


# --- the outermost handler: nothing raised inside the span reaches a stream ---------------------


class _Unforeseen(BaseException):
    """A failure that is neither an ``Exception`` nor an interrupt."""


@pytest.mark.parametrize(
    "failure",
    [
        pytest.param(SystemExit(FAILURE), id="system-exit"),
        pytest.param(_Unforeseen(FAILURE), id="base-exception"),
        pytest.param(RuntimeError(FAILURE), id="exception"),
    ],
)
@pytest.mark.parametrize("mode", [EVALUATE, MEASURE], ids=["look", "measurement"])
def test_a_failure_of_any_kind_inside_a_look_is_a_closed_refusal_that_carries_no_text(
    failure: BaseException,
    mode: list[str],
    vault: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    def _raises(*_a: object, **_k: object) -> NoReturn:
        raise failure

    monkeypatch.setattr("knotica.cli.eval_canary.plan_look", _raises)
    monkeypatch.setattr("knotica.cli.eval_canary.plan_measurement", _raises)

    status, out, err = _run(mode, capsys)

    assert (status, out) == (EXIT_ERROR, "")
    assert FAILURE not in err and "the canary act failed" in err


def test_a_failure_of_any_kind_inside_a_generation_is_a_closed_refusal_that_carries_no_text(
    vault: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    def _raises(*_a: object, **_k: object) -> NoReturn:
        raise SystemExit(FAILURE)

    monkeypatch.setattr("knotica.cli.eval_canary.plan_generation", _raises)

    status, out, err = _run([*BASE, "--canary", "--bootstrap"], capsys)

    assert (status, out) == (EXIT_ERROR, "")
    assert FAILURE not in err and "the canary act failed" in err


def test_whatever_planning_prints_is_closed_by_the_seal(
    vault: Path, no_model: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    from knotica.evals.canary.look_plan import plan_look

    def _chatty(*args: Any, **kwargs: Any) -> Any:
        import sys

        print("LEAK-TO-STDOUT")
        print("LEAK-TO-STDERR", file=sys.stderr)
        return plan_look(*args, **kwargs)

    monkeypatch.setattr("knotica.cli.eval_canary.plan_look", _chatty)

    status, out, err = _run([*EVALUATE, "--json"], capsys)

    assert status == EXIT_SUCCESS
    assert "LEAK" not in out + err and json.loads(out)["preview"] is True
