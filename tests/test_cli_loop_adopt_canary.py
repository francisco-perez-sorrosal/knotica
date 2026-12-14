"""``knotica improve loop --adopt-band ID ... --canary``: a person's act on the canary's band.

The command parses, checks the misuse (exit 2), calls the operation and prints through the
canary's output modules, on standard error alone: the band and the baseline put into use, the
conservative loss with its basis, and where the alarm stands now in the words module's sentence.
A refusal is the main adoption's grammar (exit 1) and writes nothing; an agent, a gate and a
policy are refused at the edge (exit 6). Nothing of an exception or of a canary's files is
printed: a failure that is not the adoption's own refusal is the closed one.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from support.vault import git_head_sha, git_status_porcelain
from test_adopt_canary_band import (
    COMMIT,
    FIRST_ID,
    HARNESS,
    MAIN_STATE,
    MARKER,
    OTHER_COMMIT,
    SECOND_ID,
    STATE_PATH,
    TOPIC,
    build_world,
    stored,
)

from knotica.cli import loop as loop_command
from knotica.cli import main
from knotica.cli.common import EXIT_ACCESS_DENIED, EXIT_ERROR, EXIT_MISUSE, EXIT_SUCCESS
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.loop_state import loop_state_path

CLOSING_FIX = "Nothing was written; correct the request and put the measurements into use again."
IDS = (FIRST_ID, SECOND_ID)


@pytest.fixture
def world(template_vault: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A frozen canary and two measurements; the main baseline on the canary's instrument."""
    monkeypatch.setitem(MAIN_STATE, "baseline_harness_version", HARNESS)
    build_world(template_vault)
    return template_vault


def _adopt(vault: Path, *flags: str, ids: tuple[str, ...] = IDS) -> int:
    return main(
        ["improve", "loop", "--topic", TOPIC, "--vault", str(vault), "--adopt-band", *ids, *flags]
    )


def _canary(vault: Path, *flags: str, ids: tuple[str, ...] = IDS) -> int:
    return _adopt(vault, "--canary", *flags, ids=ids)


def _heard(capsys: pytest.CaptureFixture[str]) -> tuple[str, str]:
    captured = capsys.readouterr()
    return captured.out, captured.err


def _before(vault: Path) -> tuple[str, str]:
    return git_head_sha(vault), git_status_porcelain(vault)


# --- putting the band into use: what a person reads -----------------------------------------


def test_putting_the_band_into_use_prints_the_lines_of_the_design_on_standard_error_alone(
    world: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = _canary(world, "--baseline-from", "mean")

    out, err = _heard(capsys)
    state = stored(world)
    assert state.band is not None and state.baseline is not None
    band, baseline = state.band, state.baseline
    lines = err.rstrip("\n").split("\n")
    assert (exit_code, out) == (EXIT_SUCCESS, "")
    assert lines[:4] == [
        f"knotica loop: canary band for topic={TOPIC} put into use  (vault {world})",
        f"  band       ± {band.spread:.4f}  over 5 kept repeats of 3 questions "
        f"(upper bound {band.spread_upper:.4f})",
        f"  baseline   {baseline.scalar:.4f}, mean of 5 repeats, at git:{'1' * 8}",
        "  multiples  better 2 · worse 2 · alarm 3",
    ]


def test_the_loss_line_gives_the_conservative_figure_with_what_it_is_computed_from(
    world: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _canary(world, "--baseline-from", "mean")

    band = stored(world).band
    assert band is not None
    reach = (3.0 + 0.8416) * (1 + 1 / 5) ** 0.5
    _, err = _heard(capsys)
    assert err.split("\n")[4] == (
        f"  loss       {reach * band.spread_upper:.4f}, about "
        f"{reach * band.spread_upper * 3:.1f} questions: the fall the alarm catches 4 times "
        f"in 5 (alarm multiple 3, band upper bound {band.spread_upper:.4f}, "
        "one look against a baseline of 5 runs)"
    )


def test_the_alarm_line_says_it_is_unarmed_when_the_baselines_lie_at_other_commits(
    world: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _canary(world, "--baseline-from", "mean")

    _, err = _heard(capsys)
    assert err.rstrip("\n").split("\n")[-1] == (
        "  alarm      unarmed (main-baseline-commit): the canary's baseline "
        f"(git:{COMMIT[4:12]}) and the main baseline (git:{OTHER_COMMIT[4:12]}) were taken at "
        f"different commits. A person measures the canary at git:{OTHER_COMMIT[4:12]} and puts "
        "its band into use again."
    )


def test_keeping_the_baseline_prints_no_baseline_line_and_still_the_loss(
    world: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _canary(world, "--baseline-from", "mean")
    _heard(capsys)

    exit_code = _canary(world, "--baseline-from", "keep")

    _, err = _heard(capsys)
    assert exit_code == EXIT_SUCCESS
    assert [line.split()[0] for line in err.rstrip("\n").split("\n")[1:]] == [
        "band",
        "multiples",
        "loss",
        "alarm",
    ]


def test_the_loop_command_has_no_json_flag_so_an_adoption_prints_on_standard_error_alone(
    world: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as refused:
        _canary(world, "--baseline-from", "mean", "--json")

    assert refused.value.code == EXIT_MISUSE
    assert "unrecognized arguments: --json" in capsys.readouterr().err
    assert not (world / STATE_PATH).exists()


def test_the_adoption_writes_the_canarys_state_file_and_no_main_file(
    world: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main_state = (world / loop_state_path(TOPIC)).read_bytes()

    _canary(world, "--baseline-from", "mean")

    assert json.loads((world / STATE_PATH).read_text("utf-8"))["band"]["repeats"] == 5
    assert (world / loop_state_path(TOPIC)).read_bytes() == main_state


def test_a_multiple_given_reaches_the_band_and_the_line(
    world: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _canary(world, "--baseline-from", "mean", "--alarm-multiple", "4.5", "--better-multiple", "1")

    _, err = _heard(capsys)
    assert "  multiples  better 1 · worse 2 · alarm 4.5" in err.split("\n")


# --- taking it out of use ---------------------------------------------------------------------


def test_taking_the_band_out_of_use_says_what_that_ends_and_where_the_alarm_stands(
    world: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _canary(world, "--baseline-from", "mean")
    _heard(capsys)

    exit_code = _canary(world, ids=("none",))

    out, err = _heard(capsys)
    assert (exit_code, out) == (EXIT_SUCCESS, "")
    assert err.rstrip("\n").split("\n") == [
        f"knotica loop: canary band for topic={TOPIC} taken out of use; its baseline is kept  (vault {world})",
        "  ends       the alarm for this band: it reads unarmed, a firing that stood ends with "
        "it, and the looks taken under the band no longer decide the alarm (they stay counted "
        "among this set's looks)",
        "  alarm      unarmed (no-band): no canary band is in use. A person measures the "
        "canary's noise and puts its band into use.",
    ]
    assert stored(world).band is None and stored(world).baseline is not None


# --- a misuse is exit 2 and writes nothing ------------------------------------------------------


@pytest.mark.parametrize(
    ("flags", "named"),
    [
        (("--once", "--canary"), ("--canary", "--adopt-band")),
        (("--canary",), ("--canary", "--adopt-band")),
        (("--canary", "--baseline-from", "mean"), ("--canary", "--adopt-band")),
    ],
    ids=["with-once", "alone", "with-a-baseline-flag"],
)
def test_canary_without_adopt_band_is_a_misuse_naming_both_flags(
    flags: tuple[str, ...],
    named: tuple[str, ...],
    world: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    before = _before(world)

    exit_code = main(["improve", "loop", "--topic", TOPIC, "--vault", str(world), *flags])

    _, err = _heard(capsys)
    assert exit_code == EXIT_MISUSE
    assert all(name in err for name in named) and "unrecognized arguments" not in err
    assert _before(world) == before


@pytest.mark.parametrize(
    ("ids", "flags"),
    [
        (("none", FIRST_ID), ()),
        (("none",), ("--baseline-from", "mean")),
        (("none",), ("--alarm-multiple", "2")),
    ],
    ids=["none-with-an-id", "none-with-mean", "none-with-a-multiple"],
)
def test_the_off_form_misuse_is_exit_2_for_the_canary_too(
    ids: tuple[str, ...], flags: tuple[str, ...], world: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = _before(world)

    exit_code = _canary(world, *flags, ids=ids)

    _, err = _heard(capsys)
    assert exit_code == EXIT_MISUSE and "unrecognized arguments" not in err
    assert _before(world) == before


# --- what the operation refuses is exit 1, in the existing grammar -----------------------------------


@pytest.mark.parametrize(
    ("ids", "flags", "begins"),
    [
        (("20250101T000000Z-00000000",), (), "adopt_band failed because '20250101"),
        (
            (FIRST_ID,),
            ("--baseline-from", "mean"),
            "adopt_band failed because the measurements hold 3",
        ),
        (("none",), (), "adopt_band failed because"),
    ],
    ids=["an-id-that-is-no-measurement", "too-few-repeats", "none-with-no-band-in-use"],
)
def test_a_refusal_is_one_line_of_the_adoptions_grammar_with_exit_1_and_writes_nothing(
    ids: tuple[str, ...],
    flags: tuple[str, ...],
    begins: str,
    world: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    before = _before(world)

    exit_code = _canary(world, *flags, ids=ids)

    out, err = _heard(capsys)
    assert (exit_code, out) == (EXIT_ERROR, "")
    assert err.startswith(f"knotica loop: {begins}") and err.rstrip("\n").endswith(CLOSING_FIX)
    assert _before(world) == before


@pytest.mark.parametrize("kind", ["agent", "gate", "policy"])
def test_a_principal_that_is_not_a_person_is_refused_at_the_edge_and_nothing_is_written(
    kind: str, world: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = _before(world)

    exit_code = _canary(
        world, "--baseline-from", "mean", "--principal-kind", kind, "--principal-id", f"{kind}-1"
    )

    out, err = _heard(capsys)
    assert exit_code == EXIT_ACCESS_DENIED and out == ""
    assert "put into use" not in err
    assert _before(world) == before
    assert not (world / STATE_PATH).exists()


# --- nothing of an exception reaches a person ----------------------------------------------------


@pytest.mark.parametrize(
    "failure",
    [
        RuntimeError(MARKER),
        OSError(MARKER),
        KnoticaError(ErrorCode.INVALID_ARGUMENT, MARKER),
        KnoticaError(ErrorCode.ACCESS_DENIED, MARKER),
        KnoticaError(ErrorCode.GIT_ERROR, MARKER),
    ],
    ids=["runtime", "os", "invalid-argument", "access-denied", "git"],
)
def test_a_failure_that_is_not_the_adoptions_own_refusal_prints_no_text_of_it(
    failure: Exception,
    world: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def failing(*_: object, **__: object) -> None:
        raise failure

    monkeypatch.setattr(loop_command, "adopt_canary_band", failing)

    exit_code = _canary(world, "--baseline-from", "mean")

    out, err = _heard(capsys)
    assert exit_code == EXIT_ERROR
    assert MARKER not in out + err
    assert "the canary act failed" in err


def test_an_interrupt_is_the_closed_interrupted_refusal(
    world: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def interrupted(*_: object, **__: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(loop_command, "adopt_canary_band", interrupted)

    exit_code = _canary(world, "--baseline-from", "mean")

    _, err = _heard(capsys)
    assert exit_code == EXIT_ERROR and "the canary act was interrupted" in err


def test_a_store_that_fails_while_the_adoption_reads_prints_no_text_of_the_failure(
    world: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    real = loop_command.LocalFSStore.read_text

    def reading(self: object, path: str) -> str:
        if "measurements" in path:
            raise RuntimeError(MARKER)
        return real(self, path)  # type: ignore[arg-type]

    monkeypatch.setattr(loop_command.LocalFSStore, "read_text", reading)

    exit_code = _canary(world, "--baseline-from", "mean")

    out, err = _heard(capsys)
    assert exit_code == EXIT_ERROR and MARKER not in out + err
    assert not (world / STATE_PATH).exists()


def test_a_canary_planted_with_markers_prints_none_of_them(
    world: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for path in (world / TOPIC / ".knotica" / "canary").glob("*"):
        if path.is_file() and path.name != "MANIFEST.json":
            path.write_text(path.read_text("utf-8") + f"\n{MARKER}\n", encoding="utf-8")

    _canary(world, "--baseline-from", "mean")

    out, err = _heard(capsys)
    assert MARKER not in out + err


@pytest.mark.parametrize(
    ("flags", "said"),
    [
        (["--canary"], "--canary goes only with --adopt-band"),
        (
            ["--canary", "--baseline-from", "mean"],
            "--canary, --baseline-from go only with --adopt-band",
        ),
        (["--baseline-from", "mean"], "--baseline-from goes only with --adopt-band"),
    ],
)
def test_a_flag_left_without_adopt_band_is_said_in_a_sentence_that_agrees_with_its_count(
    world: Path, capsys: pytest.CaptureFixture[str], flags: list[str], said: str
) -> None:
    exit_code = main(["improve", "loop", "--topic", TOPIC, "--vault", str(world), *flags])

    _, err = _heard(capsys)
    assert (exit_code, err.strip()) == (EXIT_MISUSE, f"knotica loop: {said}")
