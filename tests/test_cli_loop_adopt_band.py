"""``knotica improve loop --adopt-band``: the command line's reading of a person's act on a band.

The operation answers ``INVALID_ARGUMENT`` both for a misuse of the off form and for a band
that is not there to take out of use, so the exit status cannot come from the error code:
a misuse of the arguments is exit 2 and never reaches the operation, and what the operation
refuses is exit 1 with its reason on standard error. Standard output stays empty either way.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from knotica.cli import loop as loop_command
from knotica.cli import main
from knotica.cli.common import EXIT_ACCESS_DENIED, EXIT_ERROR, EXIT_MISUSE, EXIT_SUCCESS
from knotica.core.errors import ErrorCode, err, ok

TOPIC = "agentic-systems"
BAND_REPORT = {"band": {"state": "in_use", "spread": 0.02}}


class RecordedOperation:
    """Stands in for ``adopt_band`` and keeps the calls made to it."""

    def __init__(self, answer: dict[str, Any]) -> None:
        self.answer = answer
        self.calls: list[dict[str, Any]] = []

    def __call__(self, store: object, vault_root: object, **request: Any) -> dict[str, Any]:
        self.calls.append(request)
        return self.answer


@pytest.fixture
def operation(monkeypatch: pytest.MonkeyPatch) -> RecordedOperation:
    recorded = RecordedOperation(ok(BAND_REPORT))
    monkeypatch.setattr(loop_command, "adopt_band", recorded)
    return recorded


def _loop(vault: Path, *flags: str) -> int:
    return main(["improve", "loop", "--topic", TOPIC, "--vault", str(vault), *flags])


def _stdout(capsys: pytest.CaptureFixture[str]) -> str:
    return capsys.readouterr().out


# --- what the operation is handed -----------------------------------------------------


def test_the_ids_the_flags_and_a_person_reach_the_operation_as_given(
    operation: RecordedOperation, template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = _loop(
        template_vault,
        "--adopt-band",
        "first",
        "second",
        "--baseline-from",
        "mean",
        "--better-multiple",
        "2.5",
        "--alarm-multiple",
        "4",
    )

    (call,) = operation.calls
    assert exit_code == EXIT_SUCCESS
    assert call["topic"] == TOPIC
    assert list(call["ids"]) == ["first", "second"]
    assert call["baseline_from"] == "mean"
    assert dict(call["multiples"]) == {"better": 2.5, "alarm": 4.0}
    assert call["principal"].kind == "human"
    assert call["now"].tzinfo is UTC and abs(call["now"] - datetime.now(UTC)).seconds < 60
    assert _stdout(capsys) == ""


def test_the_baseline_is_kept_and_no_multiple_is_given_when_the_flags_are_left_out(
    operation: RecordedOperation, template_vault: Path
) -> None:
    _loop(template_vault, "--adopt-band", "first")

    (call,) = operation.calls
    assert call["baseline_from"] == "keep"
    assert dict(call["multiples"]) == {}


def test_a_success_says_the_band_in_use_on_standard_error_and_nothing_on_standard_output(
    operation: RecordedOperation, template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _loop(template_vault, "--adopt-band", "first")

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "in_use" in captured.err


def test_the_off_form_with_the_baseline_kept_by_name_is_still_the_off_form(
    operation: RecordedOperation, template_vault: Path
) -> None:
    exit_code = _loop(template_vault, "--adopt-band", "none", "--baseline-from", "keep")

    assert exit_code == EXIT_SUCCESS
    assert list(operation.calls[0]["ids"]) == ["none"]


@pytest.mark.parametrize("adoption", [("--adopt-band", "none"), ("--adopt-band", "first")])
@pytest.mark.parametrize("kind", ["agent", "gate", "policy"])
def test_putting_a_band_into_use_or_out_of_use_is_refused_to_a_principal_that_is_not_a_person(
    kind: str,
    adoption: Sequence[str],
    operation: RecordedOperation,
    template_vault: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = _loop(template_vault, *adoption, "--principal-kind", kind, "--principal-id", "x")

    captured = capsys.readouterr()
    assert exit_code == EXIT_ACCESS_DENIED
    assert operation.calls == []
    assert captured.out == ""
    assert kind in captured.err


# --- a misuse of the arguments is exit 2, decided before the operation ----------------

MISUSE_OF_THE_OFF_FORM = [
    pytest.param(("--adopt-band", "none", "another"), id="none-with-another-id"),
    pytest.param(("--adopt-band", "another", "none"), id="none-after-another-id"),
    pytest.param(("--adopt-band", "none", "--baseline-from", "mean"), id="none-with-the-mean"),
    pytest.param(("--adopt-band", "none", "--better-multiple", "2"), id="none-with-better"),
    pytest.param(("--adopt-band", "none", "--worse-multiple", "2"), id="none-with-worse"),
    pytest.param(("--adopt-band", "none", "--alarm-multiple", "3"), id="none-with-alarm"),
]


@pytest.mark.parametrize("flags", MISUSE_OF_THE_OFF_FORM)
def test_the_off_form_with_anything_else_exits_2_and_never_calls_the_operation(
    flags: Sequence[str],
    operation: RecordedOperation,
    template_vault: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = _loop(template_vault, *flags)

    captured = capsys.readouterr()
    assert exit_code == EXIT_MISUSE
    assert operation.calls == []
    assert captured.out == ""
    assert "none" in captured.err


@pytest.mark.parametrize(
    "flags",
    [
        pytest.param(("--baseline-from", "keep"), id="baseline-from-keep"),
        pytest.param(("--baseline-from", "mean"), id="baseline-from-mean"),
        pytest.param(("--better-multiple", "2"), id="better-multiple"),
        pytest.param(("--worse-multiple", "2"), id="worse-multiple"),
        pytest.param(("--alarm-multiple", "3"), id="alarm-multiple"),
    ],
)
def test_a_flag_of_the_adoption_without_the_mode_exits_2_naming_the_mode(
    flags: Sequence[str],
    operation: RecordedOperation,
    template_vault: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = _loop(template_vault, "--once", *flags)

    captured = capsys.readouterr()
    assert exit_code == EXIT_MISUSE
    assert operation.calls == []
    assert captured.out == ""
    assert "--adopt-band" in captured.err


def test_the_mode_with_no_id_exits_2(
    operation: RecordedOperation, template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as stopped:
        _loop(template_vault, "--adopt-band")

    assert stopped.value.code == EXIT_MISUSE
    assert operation.calls == []
    assert capsys.readouterr().out == ""


def test_a_baseline_from_other_than_keep_or_mean_exits_2(
    operation: RecordedOperation, template_vault: Path
) -> None:
    with pytest.raises(SystemExit) as stopped:
        _loop(template_vault, "--adopt-band", "first", "--baseline-from", "latest")

    assert stopped.value.code == EXIT_MISUSE
    assert operation.calls == []


# --- what the operation refuses is exit 1, with its reason on standard error ----------


def test_what_the_operation_refuses_exits_1_with_its_reason_on_standard_error_only(
    operation: RecordedOperation, template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    operation.answer = err(ErrorCode.INVALID_ARGUMENT, "adopt_band failed because of a reason.")

    exit_code = _loop(template_vault, "--adopt-band", "first")

    captured = capsys.readouterr()
    assert exit_code == EXIT_ERROR
    assert captured.out == ""
    assert "adopt_band failed because of a reason." in captured.err


def test_taking_out_of_use_a_band_that_is_not_there_exits_1_and_writes_nothing(
    template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = _loop(template_vault, "--adopt-band", "none")

    captured = capsys.readouterr()
    assert exit_code == EXIT_ERROR
    assert captured.out == ""
    assert "no band to take out of use" in captured.err


def test_an_id_that_names_no_measurement_exits_1_naming_it_and_writes_nothing(
    template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = _loop(template_vault, "--adopt-band", "no-such-measurement")

    captured = capsys.readouterr()
    assert exit_code == EXIT_ERROR
    assert captured.out == ""
    assert "no-such-measurement" in captured.err


def test_a_topic_the_vault_does_not_hold_exits_1(
    template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(
        [
            "improve",
            "loop",
            "--topic",
            "no-such-topic",
            "--vault",
            str(template_vault),
            "--adopt-band",
            "first",
        ]
    )

    captured = capsys.readouterr()
    assert exit_code == EXIT_ERROR
    assert captured.out == ""
    assert "no-such-topic" in captured.err
