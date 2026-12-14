"""``improve eval --canary --bootstrap --confirm-usd`` on the command line: the run a person pays for.

The whole command is driven through the model's real client class, whose one network call is
replaced by a scripted reply (so the credential is resolved and the metered fallback is
raised exactly as in use, and nothing leaves the process). What is asserted is what the run
leaves behind and what it lets out: the exit status for each way it ends, the two local files
and an untouched history, one JSON object on standard output with ``--json``, and, on both
streams, none of the invented marker words that stand for a candidate, a source, a model's raw
reply, an exception's message and the credential. Every record and question is invented, and
the credential is a placeholder; a failure message names a marker, never prints a stream.
"""

from __future__ import annotations

import json
import math
import warnings
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

import knotica.cli as cli_mod
from knotica.cli.common import EXIT_ERROR, EXIT_NO_GOLDEN_SET, EXIT_NOT_CONFIGURED, EXIT_SUCCESS
from knotica.evals.canary import prompts
from knotica.evals.canary.seal import MANIFEST_FILENAME, sheet_path, staging_path
from knotica.evals.canary.staging import IGNORE_PATTERNS, IgnoreRuleError
from knotica.evals.llm import (
    API_KEY_ENV_VAR,
    OAUTH_TOKEN_ENV_VAR,
    AnthropicClient,
    Completion,
    Message,
    TokenUsage,
)
from support.vault import run_git

TOPIC = "agentic-systems"
SEED = "0123456789abcdef0123456789abcdef"
BASE = ["improve", "eval", "--topic", TOPIC]
GENERATE = [*BASE, "--canary", "--bootstrap"]
ACCEPT = json.dumps({"verdict": "accept"})

#: One invented word for each kind of text that must never reach a terminal.
SOURCE = "zzsourcewordzz"
QUESTION = "zzquestionwordzz"
ANSWER = "zzanswerwordzz"
SUPPORT = "zzsupportwordzz"
RAW_REPLY = "zzrawreplywordzz"
FAILURE = "zzexceptionwordzz"
CREDENTIAL = "zzcredentialwordzz"
MARKERS = {
    "source": SOURCE,
    "question": QUESTION,
    "answer": ANSWER,
    "support": SUPPORT,
    "raw reply": RAW_REPLY,
    "exception": FAILURE,
    "credential": CREDENTIAL,
}

#: Enough tokens that one candidate's calls pass any amount a test confirms.
HEAVY = TokenUsage(input_tokens=10_000_000, output_tokens=0)
LIGHT = TokenUsage(input_tokens=100, output_tokens=50)


@pytest.fixture(autouse=True)
def _blind_git(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the developer's own git configuration out of what git ignores in these vaults."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", "/dev/null")


@pytest.fixture
def vault(vault_config: Path, template_vault: Path) -> Path:
    folder = template_vault / "sources" / TOPIC
    for key in ("alpha-s01-one", "alpha-s02-two", "beta-s01-one", "gamma-s01-one"):
        words = " ".join(f"{key.replace('-', '')}w{n}" for n in range(60))
        (folder / f"{key}.md").write_text(f"# {key}\n\n{SOURCE} {words}\n", encoding="utf-8")
    run_git(template_vault, "add", "-A")
    run_git(template_vault, "commit", "-q", "-m", "store the records")
    return template_vault


@dataclass
class Scripted:
    """The model: a candidate for every generator call, an acceptance for every review."""

    usage: TokenUsage = LIGHT
    generator_reply: str | None = None
    fails: BaseException | None = None
    fails_after: int = 0
    requests: int = 0
    drafted: int = 0
    seen: list[str] = field(default_factory=list)

    def complete(
        self,
        *,
        snapshot: str,
        system: str,
        messages: list[Message],
        temperature: float = 0.0,
        max_tokens: int,
        json_schema: dict[str, object] | None = None,
    ) -> Completion:
        self.requests += 1
        self.seen.append(messages[0].content)
        if self.fails is not None and self.requests > self.fails_after:
            raise self.fails
        if system != prompts.GENERATOR_INSTRUCTIONS:
            return Completion(text=ACCEPT, usage=self.usage)
        self.drafted += 1
        text = self.generator_reply or json.dumps(self._candidate(self.drafted))
        return Completion(text=text, usage=self.usage)

    @staticmethod
    def _candidate(number: int) -> dict[str, str]:
        stem = f"item{number}"
        return {
            "question": f"Which {QUESTION} {stem}a {stem}b {stem}c {stem}d figure is stated",
            "reference_answer": f"{ANSWER} {stem} states seven things",
            "support": f"{SUPPORT} {stem}",
        }


@pytest.fixture
def credential(monkeypatch: pytest.MonkeyPatch) -> None:
    """A subscription credential in the environment, as a person's would be (a placeholder)."""
    monkeypatch.setenv(OAUTH_TOKEN_ENV_VAR, CREDENTIAL)
    monkeypatch.delenv(API_KEY_ENV_VAR, raising=False)


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch, credential: None) -> Scripted:
    """The real client class with its one network call replaced by the script."""
    scripted = Scripted()
    monkeypatch.setattr(
        AnthropicClient, "complete", lambda _self, **call: scripted.complete(**call)
    )
    return scripted


def _state(vault: Path) -> tuple[str, str]:
    return run_git(vault, "rev-parse", "HEAD"), run_git(vault, "status", "--porcelain")


def _run(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    status = cli_mod.main(argv)
    captured = capsys.readouterr()
    return status, captured.out, captured.err


def _leaks(*streams: str) -> list[str]:
    """The names of the markers found on the streams (never the streams themselves)."""
    return [name for name, word in MARKERS.items() if any(word in text for text in streams)]


def _estimate(capsys: pytest.CaptureFixture[str], *flags: str) -> float:
    status, out, _ = _run([*GENERATE, "--json", *flags], capsys)
    assert status == EXIT_SUCCESS
    return float(json.loads(out)["estimated_usd"])


def _just_covering(estimate: float) -> str:
    return f"{math.ceil(estimate * 1e6) / 1e6:.6f}"


# --- the exit status follows how the run ended ------------------------------------------------


@pytest.mark.parametrize(
    ("flags", "usage", "status", "stopped_by"),
    [
        pytest.param(["--size", "1"], LIGHT, EXIT_SUCCESS, "target", id="target"),
        pytest.param(["--size", "40"], LIGHT, EXIT_ERROR, "records-exhausted", id="records"),
        pytest.param(["--size", "1"], HEAVY, EXIT_ERROR, "confirmed-amount", id="amount"),
    ],
)
def test_the_run_exits_0_only_when_the_target_was_reached_and_says_why_otherwise(
    flags: list[str],
    usage: TokenUsage,
    status: int,
    stopped_by: str,
    vault: Path,
    model: Scripted,
    capsys: pytest.CaptureFixture[str],
):
    model.usage = usage
    amount = "1000" if usage is LIGHT else _just_covering(_estimate(capsys, *flags))

    got, out, err = _run(
        [*GENERATE, "--json", "--seed", SEED, *flags, "--confirm-usd", amount], capsys
    )

    document = json.loads(out)
    assert (got, document["preview"], document["stopped_by"]) == (status, False, stopped_by)
    assert err.strip() == ("" if status == EXIT_SUCCESS else f"Stopped: {stopped_by}")


def test_a_run_that_stopped_short_keeps_the_two_files_it_wrote(
    vault: Path, model: Scripted, capsys: pytest.CaptureFixture[str]
):
    status, _, _ = _run(
        [*GENERATE, "--seed", SEED, "--size", "40", "--confirm-usd", "1000"], capsys
    )

    assert status == EXIT_ERROR
    assert (vault / staging_path(TOPIC)).is_file() and (vault / sheet_path(TOPIC)).is_file()


# --- what a run leaves behind -------------------------------------------------------------------


def test_a_run_writes_its_two_local_files_git_ignores_and_the_history_is_unchanged(
    vault: Path, model: Scripted, capsys: pytest.CaptureFixture[str]
):
    before = _state(vault)

    status, _, _ = _run([*GENERATE, "--seed", SEED, "--size", "1", "--confirm-usd", "1000"], capsys)

    assert status == EXIT_SUCCESS
    assert _state(vault) == before
    for path in (staging_path(TOPIC), sheet_path(TOPIC)):
        assert (vault / path).is_file()
        assert run_git(vault, "check-ignore", path).strip() == path


def test_with_json_standard_output_is_exactly_one_object_naming_the_sheet(
    vault: Path, model: Scripted, capsys: pytest.CaptureFixture[str]
):
    status, out, err = _run(
        [*GENERATE, "--json", "--seed", SEED, "--size", "1", "--confirm-usd", "1000"], capsys
    )

    document = json.loads(out)
    assert (status, err) == (EXIT_SUCCESS, "")
    assert (document["preview"], document["seed"]) == (False, SEED)
    assert Path(document["sheet_path"]).resolve() == (vault / sheet_path(TOPIC)).resolve()


def test_without_json_a_run_prints_the_table(
    vault: Path, model: Scripted, capsys: pytest.CaptureFixture[str]
):
    status, out, err = _run(
        [*GENERATE, "--seed", SEED, "--size", "1", "--confirm-usd", "1000"], capsys
    )

    assert (status, err) == (EXIT_SUCCESS, "")
    assert out.startswith("knotica eval --canary --bootstrap")
    assert "(preview)" not in out.splitlines()[0]


# --- what a run lets out: no text of a candidate, a source, a reply, a failure, the key -------------


@dataclass(frozen=True)
class Scenario:
    flags: tuple[str, ...]
    configure: Callable[[Scripted], None]
    status: int


def _fails(model: Scripted) -> None:
    model.fails = RuntimeError(f"the service said: {QUESTION} {FAILURE} {CREDENTIAL}")


def _raw(model: Scripted) -> None:
    model.generator_reply = f"I would rather write prose: {RAW_REPLY} {QUESTION}"


SCENARIOS = {
    "a normal run": Scenario(("--size", "1"), lambda m: None, EXIT_SUCCESS),
    "a run that stops short": Scenario(("--size", "40"), lambda m: None, EXIT_ERROR),
    "a client that raises": Scenario(("--size", "1"), _fails, EXIT_ERROR),
    "replies outside the format": Scenario(("--size", "1"), _raw, EXIT_ERROR),
}


@pytest.mark.parametrize("as_json", [True, False], ids=["json", "table"])
@pytest.mark.parametrize("name", SCENARIOS)
def test_neither_stream_holds_a_candidate_a_source_a_raw_reply_an_exception_or_the_credential(
    name: str, as_json: bool, vault: Path, model: Scripted, capsys: pytest.CaptureFixture[str]
):
    scenario = SCENARIOS[name]
    scenario.configure(model)
    flags = [*scenario.flags, "--seed", SEED, "--confirm-usd", "1000", *(["--json"] * as_json)]

    status, out, err = _run([*GENERATE, *flags], capsys)

    assert model.requests > 0
    assert _leaks(out, err) == []
    assert status == scenario.status


def test_a_client_that_raises_is_a_closed_failure_that_writes_nothing(
    vault: Path, model: Scripted, capsys: pytest.CaptureFixture[str]
):
    _fails(model)
    before = _state(vault)

    status, out, err = _run(
        [*GENERATE, "--seed", SEED, "--size", "1", "--confirm-usd", "1000"], capsys
    )

    assert (status, out) == (EXIT_ERROR, "")
    assert "the canary act failed" in err
    assert _state(vault) == before
    assert not (vault / staging_path(TOPIC)).exists()


# --- a request that fails, or a person who interrupts, after candidates were written ------------------


#: Three calls make a candidate, so a model that goes on for these many requests has written one.
ONE_CANDIDATE = 3
STOPS = {
    "a failed request": (RuntimeError(f"the service said: {QUESTION} {FAILURE}"), "failed"),
    "an interrupt": (KeyboardInterrupt(f"{QUESTION} {FAILURE}"), "interrupted"),
}


@pytest.mark.parametrize("name", STOPS)
def test_a_stop_after_a_candidate_exits_1_keeps_the_two_files_and_says_why_on_standard_error(
    name: str, vault: Path, model: Scripted, capsys: pytest.CaptureFixture[str]
):
    model.fails, reason = STOPS[name]
    model.fails_after = ONE_CANDIDATE
    before = _state(vault)

    status, out, err = _run(
        [*GENERATE, "--seed", SEED, "--size", "1", "--confirm-usd", "1000"], capsys
    )

    assert status == EXIT_ERROR
    assert err.strip() == f"Stopped: {reason}"
    assert out.startswith("knotica eval --canary --bootstrap")
    assert (vault / staging_path(TOPIC)).is_file() and (vault / sheet_path(TOPIC)).is_file()
    assert _state(vault) == before
    assert model.requests == ONE_CANDIDATE + 1
    assert _leaks(out, err) == []


@pytest.mark.parametrize("name", STOPS)
def test_with_json_a_stop_after_a_candidate_is_one_object_that_names_why_it_stopped(
    name: str, vault: Path, model: Scripted, capsys: pytest.CaptureFixture[str]
):
    model.fails, reason = STOPS[name]
    model.fails_after = ONE_CANDIDATE

    status, out, err = _run(
        [*GENERATE, "--json", "--seed", SEED, "--size", "1", "--confirm-usd", "1000"], capsys
    )

    document = json.loads(out)
    assert (status, document["preview"], document["stopped_by"]) == (EXIT_ERROR, False, reason)
    assert document["candidates"] == 1
    assert err.strip() == f"Stopped: {reason}"
    assert _leaks(out, err) == []


@pytest.mark.parametrize("name", STOPS)
def test_a_stop_before_any_candidate_is_one_refusal_and_writes_nothing(
    name: str, vault: Path, model: Scripted, capsys: pytest.CaptureFixture[str]
):
    model.fails, _ = STOPS[name]
    before = _state(vault)

    status, out, err = _run(
        [*GENERATE, "--seed", SEED, "--size", "1", "--confirm-usd", "1000"], capsys
    )

    assert (status, out) == (EXIT_ERROR, "")
    assert err.startswith("knotica: the canary act ")
    assert _state(vault) == before
    assert not (vault / staging_path(TOPIC)).exists()
    assert _leaks(out, err) == []


def test_a_source_reaches_the_model_and_only_the_model(
    vault: Path, model: Scripted, capsys: pytest.CaptureFixture[str]
):
    _, out, err = _run([*GENERATE, "--seed", SEED, "--size", "1", "--confirm-usd", "1000"], capsys)

    assert any(SOURCE in sent for sent in model.seen)
    assert SOURCE not in out + err


# --- the credential --------------------------------------------------------------------------------


def test_the_metered_fallback_is_one_warning_line_and_the_key_is_never_echoed(
    vault: Path,
    model: Scripted,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    monkeypatch.delenv(OAUTH_TOKEN_ENV_VAR)
    monkeypatch.setenv(API_KEY_ENV_VAR, CREDENTIAL)

    status, out, err = _run(
        [*GENERATE, "--json", "--seed", SEED, "--size", "1", "--confirm-usd", "1000"], capsys
    )

    warned = [line for line in err.splitlines() if line.startswith("WARNING: ")]
    assert status == EXIT_SUCCESS
    assert len(warned) == 1 and API_KEY_ENV_VAR in warned[0]
    assert json.loads(out)["preview"] is False
    assert _leaks(out, err) == []


def test_the_subscription_credential_raises_no_warning(
    vault: Path, model: Scripted, capsys: pytest.CaptureFixture[str]
):
    _, _, err = _run([*GENERATE, "--seed", SEED, "--size", "1", "--confirm-usd", "1000"], capsys)

    assert "WARNING" not in err


def test_without_any_credential_the_run_exits_3_naming_both_variables_before_any_request(
    vault: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.delenv(OAUTH_TOKEN_ENV_VAR, raising=False)
    monkeypatch.delenv(API_KEY_ENV_VAR, raising=False)
    before = _state(vault)

    status, out, err = _run([*GENERATE, "--seed", SEED, "--confirm-usd", "1000"], capsys)

    assert (status, out) == (EXIT_NOT_CONFIGURED, "")
    assert OAUTH_TOKEN_ENV_VAR in err and API_KEY_ENV_VAR in err
    assert _state(vault) == before
    assert not (vault / staging_path(TOPIC)).exists()


def test_a_preview_and_a_refusal_never_resolve_a_credential(
    vault: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.delenv(OAUTH_TOKEN_ENV_VAR, raising=False)
    monkeypatch.delenv(API_KEY_ENV_VAR, raising=False)

    preview, _, _ = _run(GENERATE, capsys)
    refused, _, _ = _run([*GENERATE, "--confirm-usd", "0.000001"], capsys)

    assert (preview, refused) == (EXIT_SUCCESS, EXIT_ERROR)


# --- the vault that cannot hide its files, the canary that cannot be read ------------------------------


def test_a_vault_that_would_not_ignore_the_two_files_is_refused_before_any_request(
    vault: Path,
    model: Scripted,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    def _cannot(*_a: Any, **_k: Any) -> None:
        raise IgnoreRuleError

    monkeypatch.setattr("knotica.evals.canary.walk.ensure_ignored", _cannot)

    status, out, err = _run(
        [*GENERATE, "--seed", SEED, "--size", "1", "--confirm-usd", "1000"], capsys
    )

    assert (status, out, model.requests) == (EXIT_ERROR, "", 0)
    assert all(pattern in err for pattern in IGNORE_PATTERNS)
    assert "To fix: " in err


def _damage_the_canary(vault: Path) -> None:
    folder = vault / TOPIC / ".knotica" / "canary"
    folder.mkdir(parents=True)
    (folder / MANIFEST_FILENAME).write_text("{ not json", encoding="utf-8")
    (folder / "canary.jsonl").write_text("", encoding="utf-8")


def test_a_run_says_once_on_standard_error_that_the_canary_in_force_was_unreadable(
    vault: Path, model: Scripted, capsys: pytest.CaptureFixture[str]
):
    _damage_the_canary(vault)

    status, out, err = _run(
        [*GENERATE, "--json", "--seed", SEED, "--size", "1", "--confirm-usd", "1000"], capsys
    )

    notes = [line for line in err.splitlines() if "the canary in force cannot be read" in line]
    assert (status, json.loads(out)["preview"]) == (EXIT_SUCCESS, False)
    assert len(notes) == 1 and "(manifest)" in notes[0]
    assert "nothing was left out" in notes[0] or "no record was left out" in notes[0]


# --- the plain evaluation is the plain evaluation -----------------------------------------------------


def test_improve_eval_without_canary_never_reaches_the_canary_and_is_unchanged(
    vault: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    reached: list[str] = []
    monkeypatch.setattr("knotica.cli.eval_canary.run", lambda *_a, **_k: reached.append("x") or 0)
    monkeypatch.setenv(OAUTH_TOKEN_ENV_VAR, CREDENTIAL)
    warnings.simplefilter("default")

    status, out, _ = _run(BASE, capsys)

    assert reached == []
    assert (status, out) == (EXIT_NO_GOLDEN_SET, "")
    assert not (vault / staging_path(TOPIC)).exists()
