"""The finding that a baseline is unreachable, at equality and under a band.

``wiki_status`` names a baseline the default branch's own newest reading is worse than, beyond
the worse multiple of the comparison's standard error. With no band that margin is zero: a
baseline equal to the newest reading is silent and one above it fires, as before the decision
existed. With a band in use the margin is the band's. A band that is stale, or that cannot be
told to apply (the golden set in force is unreadable), changes nothing, and the finding stays
silent for another instrument and for a topic that was never measured.

Every test reads the finding through both views that carry it, the summary and the attention
row, which must agree.
"""

from __future__ import annotations

from pathlib import Path

from support.bands import GOLDEN, put_a_band_in_use
from support.baseline_moved import HARNESS, TOPIC, set_by_hand
from support.bound import append_metrics_record

from knotica.core.records import MetricsComponents, MetricsRecord
from knotica.core.status import gather_wiki_status
from knotica.evals.golden import golden_manifest_path
from knotica.store import LocalFSStore

NEWEST = 0.80
# One run on each side, a band spread of 0.02: the standard error is 0.02 * sqrt(2), about 0.0283, and the default
# worse multiple of two puts the margin at about 0.0566 above the newest reading.
WITHIN_THE_MARGIN = NEWEST + 0.05
BEYOND_THE_MARGIN = NEWEST + 0.07


def _record(scalar: float, harness_version: str) -> MetricsRecord:
    return MetricsRecord(
        topic=TOPIC,
        timestamp="2026-12-08T11:00:00Z",
        generation=1,
        harness_version=harness_version,
        scalar=scalar,
        components=MetricsComponents(
            qa_accuracy=scalar, citation_validity=1.0, lint_violations=0.0, token_cost=0.0
        ),
        n_examples=20,
        corpus_ref="git:" + "b" * 40,
        artifact_ref=None,
    )


def _findings(
    vault: Path,
    baseline: float,
    *,
    newest: float | None = NEWEST,
    newest_harness: str = HARNESS,
    banded: bool = False,
    golden_in_force: str | None = GOLDEN,
) -> tuple[object, object]:
    """The finding the summary view and the attention row report for the topic as set up."""
    set_by_hand(vault, baseline)
    store = LocalFSStore(vault)
    if newest is not None:
        append_metrics_record(
            store,
            vault,
            TOPIC,
            _record(newest, newest_harness),
            operation="loop",
            title="seed metrics",
        )
    if banded:
        put_a_band_in_use(vault, golden_in_force=golden_in_force or GOLDEN)
    if golden_in_force is None:
        (vault / golden_manifest_path(TOPIC)).write_text("not json", encoding="utf-8")
    summary = gather_wiki_status(store, vault, topic=TOPIC)
    attention = gather_wiki_status(store, vault, view="attention")
    row = next(row for row in attention["topics"] if row["topic"] == TOPIC)
    return summary["gate"]["baseline_unreachable"], row["gate"]["baseline_unreachable"]


def _fires(findings: tuple[object, object]) -> bool:
    return all(isinstance(finding, dict) for finding in findings)


# --- with no band, at equality -------------------------------------------------------


def test_a_baseline_equal_to_the_newest_reading_is_silent(template_vault: Path) -> None:
    assert _findings(template_vault, NEWEST) == (None, None)


def test_a_baseline_above_the_newest_reading_fires(template_vault: Path) -> None:
    findings = _findings(template_vault, NEWEST + 0.001)

    assert _fires(findings), "a bar even a little above what the corpus measures is unreachable"


def test_the_finding_names_both_scalars(template_vault: Path) -> None:
    summary, _ = _findings(template_vault, BEYOND_THE_MARGIN)

    assert isinstance(summary, dict)
    assert (summary["baseline"], summary["last_scalar"]) == (BEYOND_THE_MARGIN, NEWEST)


def test_a_baseline_below_the_newest_reading_is_silent(template_vault: Path) -> None:
    assert _findings(template_vault, NEWEST - 0.1) == (None, None)


def test_another_instrument_under_the_reading_keeps_the_finding_silent(
    template_vault: Path,
) -> None:
    findings = _findings(template_vault, BEYOND_THE_MARGIN, newest_harness="another-instrument")

    assert findings == (None, None)


def test_a_topic_never_measured_keeps_the_finding_silent(template_vault: Path) -> None:
    assert _findings(template_vault, BEYOND_THE_MARGIN, newest=None) == (None, None)


# --- under a band ------------------------------------------------------------------


def test_a_baseline_above_the_newest_reading_but_within_the_band_is_silent(
    template_vault: Path,
) -> None:
    findings = _findings(template_vault, WITHIN_THE_MARGIN, banded=True)

    assert findings == (None, None)


def test_a_baseline_above_the_newest_reading_beyond_the_band_fires(template_vault: Path) -> None:
    findings = _findings(template_vault, BEYOND_THE_MARGIN, banded=True)

    assert _fires(findings)


def test_a_band_measured_on_another_golden_set_applies_no_margin(template_vault: Path) -> None:
    findings = _findings(template_vault, WITHIN_THE_MARGIN, banded=True, golden_in_force="b" * 64)

    assert _fires(findings), "a band measured on a replaced golden set reads stale"


def test_an_unreadable_golden_set_applies_no_margin(template_vault: Path) -> None:
    findings = _findings(template_vault, WITHIN_THE_MARGIN, banded=True, golden_in_force=None)

    assert _fires(findings)
