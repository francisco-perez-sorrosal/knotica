"""``improve eval --canary --bootstrap`` on the command line: its misuse list, its preview and its refusals.

Generation bills, so what the command decides before it spends is pinned here against a
real temporary vault and no model: each misuse in the order the command checks it, naming
its flag; the preview as the one table or JSON object the renderer builds; and every refusal
with the status it exits. A client that fails the test when it is built or called stands in
for the model, and the vault's head and ``git status`` are read before and after, so "billed
nothing and wrote nothing" is a fact the test reads. Every record is invented.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, NoReturn

import pytest

import knotica.cli as cli_mod
from knotica.cli.common import EXIT_ERROR, EXIT_MISUSE, EXIT_NOT_CONFIGURED, EXIT_SUCCESS
from knotica.evals.canary.generate import plan_generation
from knotica.evals.canary.seal import MANIFEST_FILENAME
from support.vault import run_git

TOPIC = "agentic-systems"
SEED = "0123456789abcdef0123456789abcdef"
UNPRICED = "a-model-the-price-table-lacks"
BASE = ["improve", "eval", "--topic", TOPIC]
GENERATE = [*BASE, "--canary", "--bootstrap"]
#: The documents the stored records below make, beside the template's own source.
DOCUMENTS = ("alpha", "beta", "gamma")


def _prose(key: str, words: int = 60) -> str:
    return f"# {key}\n\n" + " ".join(f"{key.replace('-', '')}w{n}" for n in range(words)) + "\n"


def _store_records(vault: Path) -> None:
    folder = vault / "sources" / TOPIC
    for key in ("alpha-s01-one", "alpha-s02-two", "beta-s01-one", "gamma-s01-one"):
        (folder / f"{key}.md").write_text(_prose(key), encoding="utf-8")
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-q", "-m", "store the records")


@pytest.fixture
def vault(vault_config: Path, template_vault: Path) -> Path:
    _store_records(template_vault)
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
    monkeypatch.setattr("knotica.cli.eval_canary_looks.resolve_models_config", _resolved)


def _state(vault: Path) -> tuple[str, str]:
    return run_git(vault, "rev-parse", "HEAD"), run_git(vault, "status", "--porcelain", "--ignored")


def _run(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    status = cli_mod.main(argv)
    captured = capsys.readouterr()
    return status, captured.out, captured.err


def _preview(capsys: pytest.CaptureFixture[str], *flags: str) -> dict[str, Any]:
    status, out, err = _run([*GENERATE, "--json", *flags], capsys)
    assert status == EXIT_SUCCESS, err
    return dict(json.loads(out))


# --- the misuse list, in its order, each naming its flag ----------------------------------------


@pytest.mark.parametrize(
    ("flags", "named"),
    [
        pytest.param(["--canary", "--repeats", "5", "--bootstrap"], "--repeats", id="repeats"),
        pytest.param(["--canary", "--repeats", "5", "--bootstrap"], "--bootstrap", id="bootstrap"),
        pytest.param(["--canary", "--n-judge-samples", "3"], "--n-judge-samples", id="samples"),
        pytest.param(["--canary", "--judge-snapshot", "m"], "--judge-snapshot", id="judge"),
        pytest.param(["--canary", "--worker-snapshot", "m"], "--worker-snapshot", id="worker"),
        pytest.param(["--seed", SEED], "--seed", id="seed-without-canary"),
        pytest.param(["--canary", "--seed", SEED], "--seed", id="seed-without-bootstrap"),
        pytest.param(["--size", "3"], "--size", id="size-without-canary"),
        pytest.param(["--canary", "--size", "3"], "--size", id="size-without-bootstrap"),
        pytest.param(["--exclude-document", "a"], "--exclude-document", id="exclude-without-canary"),
        pytest.param(
            ["--canary", "--exclude-document", "a"], "--exclude-document", id="exclude-without-bootstrap"
        ),
        pytest.param(["--canary", "--bootstrap", "--size", "0"], "--size", id="size-zero"),
        pytest.param(["--canary", "--bootstrap", "--size", "-4"], "--size", id="size-negative"),
        pytest.param(["--canary", "--bootstrap", "--confirm-usd", "0"], "--confirm-usd", id="usd-zero"),
        pytest.param(["--canary", "--bootstrap", "--confirm-usd", "-1"], "--confirm-usd", id="usd-negative"),
        pytest.param(["--canary", "--bootstrap", "--confirm-usd", "nan"], "--confirm-usd", id="usd-nan"),
        pytest.param(["--canary", "--bootstrap", "--confirm-usd", "inf"], "--confirm-usd", id="usd-inf"),
    ],
)  # fmt: skip
def test_each_misuse_exits_2_naming_its_flag_before_any_configuration_or_vault_work(
    flags: list[str],
    named: str,
    no_vault_resolved: None,
    no_model: None,
    capsys: pytest.CaptureFixture[str],
):
    status, out, err = _run([*BASE, *flags], capsys)

    assert status == EXIT_MISUSE
    assert named in err
    assert out == ""


@pytest.mark.parametrize(
    ("flags", "first"),
    [
        pytest.param(
            ["--canary", "--repeats", "5", "--bootstrap", "--seed", SEED, "--judge-snapshot", "m"],
            "--repeats",
            id="both-modes-before-a-pinned-model",
        ),
        pytest.param(
            ["--canary", "--bootstrap", "--n-judge-samples", "3", "--judge-snapshot", "m"],
            "--n-judge-samples",
            id="samples-before-judge",
        ),
        pytest.param(
            ["--canary", "--bootstrap", "--judge-snapshot", "m", "--worker-snapshot", "m"],
            "--judge-snapshot",
            id="judge-before-worker",
        ),
        pytest.param(
            ["--canary", "--bootstrap", "--worker-snapshot", "m", "--size", "0"],
            "--worker-snapshot",
            id="a-pinned-model-before-the-size",
        ),
        pytest.param(["--seed", SEED, "--size", "0"], "--seed", id="seed-before-size"),
        pytest.param(["--size", "0", "--exclude-document", "a"], "--size", id="size-before-exclude"),
        pytest.param(
            ["--canary", "--bootstrap", "--size", "0", "--confirm-usd", "0"],
            "--size",
            id="size-before-the-amount",
        ),
        pytest.param(
            ["--canary", "--seed", SEED, "--bootstrap", "--confirm-usd", "-1", "--size", "2"],
            "--confirm-usd",
            id="the-amount-after-every-other",
        ),
    ],
)  # fmt: skip
def test_two_misuses_at_once_name_the_first_of_the_list(
    flags: list[str], first: str, no_vault_resolved: None, capsys: pytest.CaptureFixture[str]
):
    status, _, err = _run([*BASE, *flags], capsys)

    assert status == EXIT_MISUSE
    assert err.split()[0] == first, err


def test_a_seed_that_is_not_hexadecimal_is_refused_by_the_parser_naming_the_flag(
    no_vault_resolved: None, capsys: pytest.CaptureFixture[str]
):
    with pytest.raises(SystemExit) as stopped:
        cli_mod.main([*GENERATE, "--seed", "not-hex"])

    assert stopped.value.code == EXIT_MISUSE
    assert "--seed" in capsys.readouterr().err


def test_confirm_usd_without_repeats_or_canary_is_still_the_existing_refusal(
    vault: Path, no_model: None, capsys: pytest.CaptureFixture[str]
):
    status, _, err = _run([*BASE, "--confirm-usd", "5"], capsys)

    assert status == EXIT_MISUSE
    assert "--confirm-usd needs --repeats" in err


def test_the_flags_help_states_each_default():
    root, _ = cli_mod.build_parser()

    helps = {action.dest: action.help or "" for action in _eval_parser(root)._actions}

    assert "default: 42" in helps["size"]
    assert "default: drawn at random" in helps["seed"]
    assert "default: none" in helps["exclude_document"]


def _eval_parser(root: Any) -> Any:
    improve = root._subparsers._group_actions[0].choices["improve"]
    return improve._subparsers._group_actions[0].choices["eval"]


# --- the preview: free, the renderer's own, and silent about the seed ---------------------------


def test_a_preview_prints_the_one_json_object_on_stdout_and_nothing_on_stderr(
    vault: Path, no_model: None, capsys: pytest.CaptureFixture[str]
):
    status, out, err = _run([*GENERATE, "--json"], capsys)

    document = json.loads(out)
    assert (status, err) == (EXIT_SUCCESS, "")
    assert (document["preview"], document["size"], document["target"]) == (True, 42, 53)


def test_a_preview_without_json_prints_the_table(
    vault: Path, no_model: None, capsys: pytest.CaptureFixture[str]
):
    status, out, err = _run(GENERATE, capsys)

    assert (status, err) == (EXIT_SUCCESS, "")
    assert "(preview)" in out
    assert "Preview only: no model was called and nothing was written." in out


def test_a_preview_makes_no_request_and_leaves_the_vault_as_it_was(
    vault: Path, no_model: None, capsys: pytest.CaptureFixture[str]
):
    before = _state(vault)

    status, _, _ = _run([*GENERATE, "--seed", SEED], capsys)

    assert status == EXIT_SUCCESS
    assert _state(vault) == before


def test_a_preview_prints_whether_the_seed_was_passed_and_never_its_value(
    vault: Path, no_model: None, capsys: pytest.CaptureFixture[str]
):
    passed = _preview(capsys, "--seed", SEED)
    drawn = _preview(capsys)

    assert (passed["seed_drawn"], drawn["seed_drawn"]) == (False, True)
    assert SEED not in json.dumps(passed)


def test_size_sets_the_target_and_a_document_named_is_left_out_of_the_eligible(
    vault: Path, no_model: None, capsys: pytest.CaptureFixture[str]
):
    everything = _preview(capsys, "--size", "5")

    left_out = _preview(capsys, "--size", "5", "--exclude-document", "alpha", "beta")

    assert (everything["size"], everything["target"]) == (5, 7)
    assert left_out["excluded_documents"] == ["alpha", "beta"]
    assert left_out["eligible_records"] == everything["eligible_records"] - 3


def test_a_canary_that_cannot_be_read_still_previews_and_says_in_one_line_that_nothing_was_left_out(
    vault: Path, no_model: None, capsys: pytest.CaptureFixture[str]
):
    folder = vault / TOPIC / ".knotica" / "canary"
    folder.mkdir(parents=True)
    (folder / MANIFEST_FILENAME).write_text("{ not json", encoding="utf-8")
    (folder / "canary.jsonl").write_text("", encoding="utf-8")

    status, out, err = _run([*GENERATE, "--json"], capsys)

    assert status == EXIT_SUCCESS
    assert json.loads(out)["preview"] is True
    assert err.splitlines() == [
        "knotica: the canary in force cannot be read (manifest); "
        "no record was left out of the draw for it."
    ]


# --- the refusals: each with its status, before any request, writing nothing --------------------


def _refused(
    flags: list[str], vault: Path, capsys: pytest.CaptureFixture[str]
) -> tuple[int, str, str]:
    before = _state(vault)
    result = _run([*GENERATE, *flags], capsys)
    assert _state(vault) == before
    return result


def test_a_document_key_that_names_no_document_exits_2_naming_it(
    vault: Path, no_model: None, capsys: pytest.CaptureFixture[str]
):
    status, out, err = _refused(["--exclude-document", "alpha", "nosuchdocument"], vault, capsys)

    assert status == EXIT_MISUSE
    assert "nosuchdocument" in err
    assert out == ""


def test_a_ref_that_names_no_commit_exits_2_naming_the_flag_and_never_echoing_the_text(
    vault: Path, no_model: None, capsys: pytest.CaptureFixture[str]
):
    status, out, err = _refused(["--ref", "no-such-commit-text"], vault, capsys)

    assert status == EXIT_MISUSE
    assert "--ref" in err
    assert "no-such-commit-text" not in out + err


def test_a_ref_that_starts_with_a_dash_is_refused_as_no_commit_and_never_reaches_git_as_an_option(
    vault: Path, no_model: None, capsys: pytest.CaptureFixture[str]
):
    status, _, err = _refused(["--ref=--output=x"], vault, capsys)

    assert status == EXIT_MISUSE
    assert "--ref" in err
    assert "--output=x" not in err


def _default_branch(vault: Path) -> str:
    return run_git(vault, "symbolic-ref", "--short", "HEAD").strip()


def test_a_commit_off_the_default_branchs_line_exits_1_naming_it(
    vault: Path, no_model: None, capsys: pytest.CaptureFixture[str]
):
    default = _default_branch(vault)
    run_git(vault, "checkout", "-q", "-b", "side")
    (vault / "side.txt").write_text("x\n", encoding="utf-8")
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-q", "-m", "a side commit")
    off_the_line = run_git(vault, "rev-parse", "HEAD").strip()
    run_git(vault, "checkout", "-q", default)

    status, out, err = _refused(["--ref", off_the_line], vault, capsys)

    assert status == EXIT_ERROR
    assert off_the_line[:7] in err
    assert out == ""


def test_a_checked_out_branch_that_is_not_the_default_exits_1_naming_both(
    vault: Path, no_model: None, capsys: pytest.CaptureFixture[str]
):
    default = _default_branch(vault)
    run_git(vault, "checkout", "-q", "-b", "side")

    status, _, err = _refused([], vault, capsys)

    assert status == EXIT_ERROR
    assert "side" in err
    assert default in err


def test_a_confirmed_amount_below_the_estimate_exits_1_naming_both_before_any_request(
    vault: Path, no_model: None, capsys: pytest.CaptureFixture[str]
):
    estimate = float(_preview(capsys)["estimated_usd"])
    too_little = f"{estimate / 2:.4f}"

    status, out, err = _refused(["--confirm-usd", too_little], vault, capsys)

    assert status == EXIT_ERROR
    assert too_little.rstrip("0") in err
    assert out == ""


def _judge_configured_as(vault_config: Path, model: str) -> None:
    with vault_config.open("a", encoding="utf-8") as config:
        config.write(f'\n[models]\njudge = "{model}"\n')


def test_a_model_the_price_table_lacks_exits_2_naming_it_before_the_amount_is_compared(
    vault: Path, vault_config: Path, no_model: None, capsys: pytest.CaptureFixture[str]
):
    _judge_configured_as(vault_config, UNPRICED)

    status, out, err = _refused(["--confirm-usd", "0.000001"], vault, capsys)

    assert status == EXIT_MISUSE
    assert UNPRICED in err
    assert out == ""


def test_with_a_json_flag_a_refusal_is_still_only_a_message_on_stderr(
    vault: Path, no_model: None, capsys: pytest.CaptureFixture[str]
):
    status, out, err = _refused(["--json", "--exclude-document", "nosuchdocument"], vault, capsys)

    assert status == EXIT_MISUSE
    assert out == ""
    assert err.startswith("knotica: ")


def test_without_a_configured_vault_the_command_exits_3(
    unconfigured_env: Path, no_model: None, capsys: pytest.CaptureFixture[str]
):
    status, out, _ = _run(GENERATE, capsys)

    assert status == EXIT_NOT_CONFIGURED
    assert out == ""


# --- the whole act is inside the sealed span ----------------------------------------------------


def _chatty(real: Callable[..., Any]) -> Callable[..., Any]:
    def plan(*args: Any, **kwargs: Any) -> Any:
        print("LEAK-TO-STDOUT")
        import sys

        print("LEAK-TO-STDERR", file=sys.stderr)
        return real(*args, **kwargs)

    return plan


def test_whatever_planning_prints_is_closed_by_the_seal(
    vault: Path, no_model: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.setattr("knotica.cli.eval_canary.plan_generation", _chatty(plan_generation))

    status, out, err = _run([*GENERATE, "--json"], capsys)

    assert status == EXIT_SUCCESS
    assert "LEAK" not in out + err
    assert json.loads(out)["preview"] is True


def test_a_failure_inside_the_span_is_a_closed_refusal_that_carries_no_text_of_the_failure(
    vault: Path, no_model: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    def _fails(*_a: object, **_k: object) -> NoReturn:
        raise RuntimeError("a question that must never be printed")

    monkeypatch.setattr("knotica.cli.eval_canary.plan_generation", _fails)

    status, out, err = _run(GENERATE, capsys)

    assert status == EXIT_ERROR
    assert out == ""
    assert "must never be printed" not in err
    assert "the canary act failed" in err


def test_the_help_of_the_canary_flag_tells_its_four_uses_apart_with_what_each_costs(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit):
        cli_mod.main(["improve", "eval", "--help"])

    text = " ".join(capsys.readouterr().out.split())

    assert "the plain evaluation of the golden set bills one evaluation of its questions" in text
    assert (
        "with --bootstrap it generates the canary's candidate questions (billed per candidate"
        in text
    )
    assert (
        "alone it takes one look" in text and "(billed once; --max-usd, --max-total-tokens" in text
    )
    assert "with --repeats K it measures the canary's noise, up to K looks (billed per look" in text
    assert "improve loop --adopt-band --canary" in text
