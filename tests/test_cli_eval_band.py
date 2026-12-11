"""``knotica improve eval``: the scalar it prints is shown with the band in use, or says there is none.

The evaluation itself is replaced at the command's boundary by a stand-in that returns one
canned record, so what is pinned is only the report: the live vault's loop state and the
golden set in force decide whether the band is in use, stale or absent, and the table and
the ``--json`` object say so in the same terms.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from knotica.cli import main
from knotica.cli.common import EXIT_SUCCESS
from knotica.core.band import Band, Multiples
from knotica.core.loop_state import LoopState, loop_state_path
from knotica.core.records import MetricsComponents, MetricsRecord
from knotica.evals.golden import golden_manifest_path
from knotica.evals.harness import EvalRunResult

TOPIC = "agentic-systems"
INSTRUMENT = "hv-fingerprint-alpha"
GOLDEN_IN_FORCE = "a" * 64
SPREAD = 0.01234
SCALAR = 0.8137


def _record() -> MetricsRecord:
    return MetricsRecord(
        topic=TOPIC,
        timestamp="2026-07-15T12:00:00+00:00",
        generation=2,
        harness_version=INSTRUMENT,
        scalar=SCALAR,
        components=MetricsComponents(
            qa_accuracy=0.92, citation_validity=0.71, lint_violations=0.13, token_cost=0.04
        ),
        n_examples=24,
        corpus_ref="git:c0ffee1234567",
        artifact_ref=f"{TOPIC}/.knotica/eval-manifest-2.json",
    )


def _band(*, golden_manifest_sha: str, harness_version: str = INSTRUMENT) -> Band:
    return Band(
        spread=SPREAD,
        repeats=5,
        questions=24,
        measurement_ids=("20261208T101500Z-0a1b2c3d",),
        harness_version=harness_version,
        golden_manifest_sha=golden_manifest_sha,
        adopted_at=datetime(2026, 12, 8, 10, 15, tzinfo=UTC),
        multiples=Multiples(),
    )


def _write(vault: Path, relative: str, text: str) -> None:
    target = vault / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def _put_golden_set_in_force(vault: Path, sha: str = GOLDEN_IN_FORCE) -> None:
    _write(vault, golden_manifest_path(TOPIC), json.dumps({"sha256": sha}))


def _put_band_into_use(vault: Path, band: Band, baseline_instrument: str = INSTRUMENT) -> None:
    state = LoopState(
        topic=TOPIC,
        baseline_scalar=0.8,
        baseline_harness_version=baseline_instrument,
        baseline_golden_manifest_sha=band.golden_manifest_sha,
        band=band,
    )
    _write(vault, loop_state_path(TOPIC), state.model_dump_json())


@pytest.fixture
def evaluation(monkeypatch: pytest.MonkeyPatch, vault_config: Path) -> None:
    result = EvalRunResult(record=_record(), clone_root=Path("/nowhere/clone"))
    monkeypatch.setattr("knotica.cli.eval.run_eval", lambda topic, **_: result)


def _eval(capsys: pytest.CaptureFixture[str], *flags: str) -> str:
    exit_code = main(["improve", "eval", "--topic", TOPIC, *flags])
    captured = capsys.readouterr()
    assert exit_code == EXIT_SUCCESS, captured.err
    return captured.out


def _scalar_line(table: str) -> str:
    (line,) = (line for line in table.splitlines() if line.strip().startswith("scalar"))
    return line.strip()


@pytest.mark.usefixtures("evaluation")
def test_the_table_prints_the_scalar_plus_or_minus_the_band_when_it_is_in_use(
    template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _put_golden_set_in_force(template_vault)
    _put_band_into_use(template_vault, _band(golden_manifest_sha=GOLDEN_IN_FORCE))

    line = _scalar_line(_eval(capsys))

    assert line.endswith(f"{SCALAR:.4f} ± {SPREAD:.4f}"), line


@pytest.mark.usefixtures("evaluation")
def test_the_table_says_no_band_is_in_use_when_none_was_put_into_use(
    template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    line = _scalar_line(_eval(capsys))

    assert line.endswith(f"{SCALAR:.4f} (no band in use)"), line


@pytest.mark.usefixtures("evaluation")
def test_the_table_says_the_band_is_stale_when_the_golden_set_in_force_was_replaced(
    template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _put_golden_set_in_force(template_vault, sha="b" * 64)
    _put_band_into_use(template_vault, _band(golden_manifest_sha=GOLDEN_IN_FORCE))

    line = _scalar_line(_eval(capsys))

    assert line.endswith(f"{SCALAR:.4f} (no band in use: the adopted band is stale)"), line


@pytest.mark.usefixtures("evaluation")
def test_the_table_says_the_band_is_stale_when_the_baseline_was_measured_by_another_instrument(
    template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _put_golden_set_in_force(template_vault)
    _put_band_into_use(
        template_vault,
        _band(golden_manifest_sha=GOLDEN_IN_FORCE),
        baseline_instrument="hv-fingerprint-beta",
    )

    line = _scalar_line(_eval(capsys))

    assert line.endswith(f"{SCALAR:.4f} (no band in use: the adopted band is stale)"), line


@pytest.mark.usefixtures("evaluation")
def test_the_json_carries_the_band_in_use_with_its_spread(
    template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _put_golden_set_in_force(template_vault)
    _put_band_into_use(template_vault, _band(golden_manifest_sha=GOLDEN_IN_FORCE))

    band = json.loads(_eval(capsys, "--json"))["band"]

    assert band["state"] == "in_use"
    assert band["spread"] == pytest.approx(SPREAD)


@pytest.mark.usefixtures("evaluation")
def test_the_json_says_none_alone_when_no_band_was_put_into_use(
    capsys: pytest.CaptureFixture[str],
) -> None:
    payload = json.loads(_eval(capsys, "--json"))

    assert payload["band"] == {"state": "none"}
    assert payload["scalar"] == pytest.approx(SCALAR)


@pytest.mark.usefixtures("evaluation")
def test_the_json_names_the_reason_when_the_band_is_stale(
    template_vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _put_golden_set_in_force(template_vault, sha="b" * 64)
    _put_band_into_use(template_vault, _band(golden_manifest_sha=GOLDEN_IN_FORCE))

    band = json.loads(_eval(capsys, "--json"))["band"]

    assert (band["state"], band["reason"]) == ("stale", "golden set")
