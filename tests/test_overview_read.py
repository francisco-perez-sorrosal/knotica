"""The overview's reader of one topic (``knotica.core.overview_read.read_topic``).

A topic is read in two halves. The gathering reads the loop state and the golden set in
force once each, the metrics window, the dataset digest of the two newest generations'
manifests, and the attention row (which pays the canary's report once); the pure half
then builds the score, the band, the trend and the topic's activity from what was read.
Only the gathering is guarded: a failure of reading there makes the topic a hole, and
anything else, a ``TypeError`` in the gathering or a ``ValueError`` in the pure half,
fails the call. Fixture vaults are real; each injected failure replaces one reader the
module calls.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest
from support.bound import create_topic
from test_loop_heartbeat_clock import NAIVE_BEAT, _write_raw_heartbeat
from test_status_canary import CountingStore, build, put
from test_status_canary_wiring import (
    READS_OF_A_TOPIC_WITH_A_CANARY_AND_A_BAND,
    READS_OF_A_TOPIC_WITH_NO_CANARY,
)

from knotica.core import overview_read, status_canary
from knotica.core.gapfill.queue_io import suggestions_path
from knotica.core.gate_inputs import read_golden_manifest_sha
from knotica.core.config import ConfigProblem, vault_catalog
from knotica.core.last_activity import (
    ActivityRead,
    ActivityUnavailable,
    Times,
    fold_activity,
    read_last_activity,
)
from knotica.core.loop_state import loop_state_path, read_loop_state
from knotica.core.metrics import BASELINE_PROBE_HARNESS_VERSION, MAX_METRICS_LIMIT, metrics_path
from knotica.core.overview import (
    Managed,
    Overview,
    TopicHole,
    TopicRead,
    VaultRead,
    render_overview,
    score_of,
)
from knotica.core.overview_read import READ_FAILURES, read_overview, read_topic
from knotica.core.records import MetricsComponents, MetricsRecord
from knotica.core.status_attention import attention_row
from knotica.core.status_noise import band_of
from knotica.core.topic_trend import TrendReason, Unknown
from knotica.core.vcs import GitError, VaultVcs
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
CANARY_TOPIC = "memory-core"
VAULT = "main"
HARNESS = "harness-a"
OTHER_HARNESS = "harness-b"
DIGEST = "d" * 64
OTHER_DIGEST = "e" * 64
NO_ACTIVITY = ActivityUnavailable()
#: A metrics file that is absent costs its ``exists``; one that is present, its ``read_text`` too.
METRICS_READS_ABSENT, METRICS_READS_PRESENT = 1, 2
#: Each generation's manifest is one ``read_text``; the link check reads no file.
MANIFEST_READS_OF_TWO_GENERATIONS = 2
#: The attention view's pinned figures for a topic include the listing's check that the folder
#: is a topic (its ``exists`` and ``list_dir``); the vault's listing pays those, not this reader.
READS_THE_LISTING_PAYS_A_TOPIC = 2


# --- fixtures ---------------------------------------------------------------------------------


def _record(
    generation: int, *, harness: str = HARNESS, scalar: float = 0.5, n_examples: int = 10
) -> MetricsRecord:
    return MetricsRecord(
        topic=TOPIC,
        timestamp=f"2026-12-{generation % 28 + 1:02d}T10:00:00Z",
        generation=generation,
        harness_version=harness,
        scalar=scalar,
        components=MetricsComponents(
            qa_accuracy=scalar, citation_validity=1.0, lint_violations=0, token_cost=1.0
        ),
        n_examples=n_examples,
        corpus_ref="git:" + "a" * 40,
        artifact_ref=None,
    )


def _probe(generation: int) -> MetricsRecord:
    return _record(generation, harness=BASELINE_PROBE_HARNESS_VERSION, scalar=0.0, n_examples=0)


def _write_metrics(vault: Path, records: list[MetricsRecord]) -> None:
    put(vault, metrics_path(TOPIC), "".join(record.to_json_line() + "\n" for record in records))


def _manifest_path(generation: int) -> str:
    return f"{TOPIC}/.knotica/eval-runs/gen-{generation}/manifest.json"


def _write_manifest(vault: Path, generation: int, text: str) -> None:
    put(vault, _manifest_path(generation), text)


def _digest_manifest(digest: str) -> str:
    return json.dumps({"dataset_sha256": digest})


def _two_evaluations(vault: Path, *, newest_digest: str = DIGEST) -> None:
    _write_metrics(vault, [_record(1, scalar=0.4), _record(2, scalar=0.6)])
    _write_manifest(vault, 1, _digest_manifest(DIGEST))
    _write_manifest(vault, 2, _digest_manifest(newest_digest))


def _read(
    vault: Path,
    topic: str = TOPIC,
    *,
    store: LocalFSStore | None = None,
    activity: ActivityRead | ActivityUnavailable = NO_ACTIVITY,
) -> Any:
    return read_topic(store or LocalFSStore(vault), vault, VAULT, topic, activity)


def _read_topic_ok(vault: Path, topic: str = TOPIC, **options: Any) -> TopicRead:
    entry = _read(vault, topic, **options)
    assert isinstance(entry, TopicRead), f"expected a read topic, got {entry!r}"
    return entry


def _counting(monkeypatch: pytest.MonkeyPatch, name: str) -> list[dict[str, Any]]:
    """Wrap the reader ``name`` the module calls, recording each call's keyword arguments."""
    calls: list[dict[str, Any]] = []
    original: Callable[..., Any] = getattr(overview_read, name)

    def spy(*args: Any, **kwargs: Any) -> Any:
        calls.append(kwargs)
        return original(*args, **kwargs)

    monkeypatch.setattr(overview_read, name, spy)
    return calls


def _raising(monkeypatch: pytest.MonkeyPatch, name: str, failure: BaseException) -> None:
    def fail(*_args: object, **_kwargs: object) -> object:
        raise failure

    monkeypatch.setattr(overview_read, name, fail)


# --- what one topic reads as ------------------------------------------------------------------


def test_a_topic_with_no_record_reads_with_no_score_and_an_unknown_trend(
    template_vault: Path,
) -> None:
    topic = _read_topic_ok(template_vault)

    assert topic.name == TOPIC
    assert topic.score is None
    assert topic.trend == Unknown(TrendReason.NO_RECORD)
    assert dict(topic.band) == band_of(None, None)


def test_the_signals_are_the_attention_rows_own(template_vault: Path) -> None:
    store = LocalFSStore(template_vault)
    expected = attention_row(
        store,
        template_vault,
        TOPIC,
        loop_state=read_loop_state(store, TOPIC),
        golden_in_force=read_golden_manifest_sha(store, TOPIC),
    ).signals

    assert _read_topic_ok(template_vault).signals == expected


def test_the_score_is_the_newest_evaluation_record_and_never_a_newer_probe(
    template_vault: Path,
) -> None:
    newest_evaluation = _record(2, scalar=0.7)
    _write_metrics(template_vault, [_record(1), newest_evaluation, _probe(3)])

    assert _read_topic_ok(template_vault).score == score_of(newest_evaluation)


def test_one_evaluation_record_reads_a_trend_of_one_record(template_vault: Path) -> None:
    _write_metrics(template_vault, [_record(1)])

    assert _read_topic_ok(template_vault).trend == Unknown(TrendReason.ONE_RECORD)


def test_two_evaluations_on_one_golden_set_with_no_band_read_no_band(template_vault: Path) -> None:
    _two_evaluations(template_vault)

    assert _read_topic_ok(template_vault).trend == Unknown(TrendReason.NO_BAND)


def test_two_evaluations_on_different_golden_sets_are_not_comparable(template_vault: Path) -> None:
    _two_evaluations(template_vault, newest_digest=OTHER_DIGEST)

    assert _read_topic_ok(template_vault).trend == Unknown(TrendReason.NOT_COMPARABLE)


@pytest.mark.parametrize(
    "manifest",
    [
        "{not json",
        "[]",
        json.dumps({"dataset_sha256": 7}),
        json.dumps({"weights": {}}),
        "[" * 200_000,
    ],
    ids=["malformed", "not-an-object", "digest-not-text", "no-digest", "nested-past-the-parser"],
)
def test_a_manifest_that_names_no_digest_is_not_comparable_and_never_a_hole(
    template_vault: Path, manifest: str
) -> None:
    _two_evaluations(template_vault)
    _write_manifest(template_vault, 2, manifest)

    assert _read_topic_ok(template_vault).trend == Unknown(TrendReason.NOT_COMPARABLE)


def test_a_missing_manifest_is_not_comparable_and_never_a_hole(template_vault: Path) -> None:
    _two_evaluations(template_vault)
    (template_vault / _manifest_path(2)).unlink()

    assert _read_topic_ok(template_vault).trend == Unknown(TrendReason.NOT_COMPARABLE)


def test_a_manifest_that_is_not_utf8_is_not_comparable_and_never_a_hole(
    template_vault: Path,
) -> None:
    _two_evaluations(template_vault)
    (template_vault / _manifest_path(2)).write_bytes(b'{"dataset_sha256": "\xff"}')

    assert _read_topic_ok(template_vault).trend == Unknown(TrendReason.NOT_COMPARABLE)


def test_a_manifest_reached_through_a_link_is_not_read(template_vault: Path) -> None:
    _two_evaluations(template_vault)
    elsewhere = template_vault / TOPIC / "elsewhere.json"
    elsewhere.write_text(_digest_manifest(DIGEST), encoding="utf-8")
    linked = template_vault / _manifest_path(2)
    linked.unlink()
    linked.symlink_to(elsewhere)

    assert _read_topic_ok(template_vault).trend == Unknown(TrendReason.NOT_COMPARABLE)


def test_no_manifest_is_read_when_the_two_records_carry_different_harnesses(
    template_vault: Path,
) -> None:
    _write_metrics(template_vault, [_record(1, harness=OTHER_HARNESS), _record(2)])
    store = CountingStore(template_vault)

    topic = _read_topic_ok(template_vault, store=store)

    assert topic.trend == Unknown(TrendReason.NOT_COMPARABLE)
    assert [read for read in store.reads if read[1].endswith("manifest.json")] == []


def test_the_topics_activity_is_its_own_times_from_the_vaults_history(
    template_vault: Path,
) -> None:
    activity = fold_activity([], [TOPIC])

    topic = _read_topic_ok(template_vault, activity=activity)

    assert topic.last_activity == activity.topics[TOPIC]
    assert isinstance(topic.last_activity, Times)


def test_a_vault_history_that_could_not_be_read_leaves_the_topics_activity_unavailable(
    template_vault: Path,
) -> None:
    assert _read_topic_ok(template_vault).last_activity == NO_ACTIVITY


def test_a_heartbeat_whose_time_carries_no_offset_reads_as_the_topics_other_records_say(
    template_vault: Path,
) -> None:
    without = _read_topic_ok(template_vault)
    _write_raw_heartbeat(template_vault, NAIVE_BEAT)

    assert _read_topic_ok(template_vault) == without


# --- the metrics window and when it pages back --------------------------------------------------


def test_the_window_is_read_once_when_it_holds_two_evaluation_records(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _two_evaluations(template_vault)
    calls = _counting(monkeypatch, "read_metrics_window")

    _read(template_vault)

    assert calls == [{"limit": MAX_METRICS_LIMIT, "before_generation": None}]


def test_a_window_of_probes_pages_back_for_the_two_older_evaluations(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    probes = [_probe(generation) for generation in range(3, MAX_METRICS_LIMIT + 3)]
    _write_metrics(template_vault, [_record(1, scalar=0.4), _record(2, scalar=0.6), *probes])
    _write_manifest(template_vault, 1, _digest_manifest(DIGEST))
    _write_manifest(template_vault, 2, _digest_manifest(DIGEST))
    calls = _counting(monkeypatch, "read_metrics_window")

    topic = _read_topic_ok(template_vault)

    assert [call["before_generation"] for call in calls] == [None, 3]
    assert topic.score == score_of(_record(2, scalar=0.6))
    assert topic.trend == Unknown(TrendReason.NO_BAND)


def test_a_window_that_has_no_more_is_not_paged_even_with_one_evaluation(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_metrics(template_vault, [_record(1), _probe(2)])
    calls = _counting(monkeypatch, "read_metrics_window")

    _read(template_vault)

    assert len(calls) == 1


# --- what one topic costs, and the canary paid once ---------------------------------------------


@pytest.mark.parametrize("reader", ["read_loop_state", "read_golden_manifest_sha", "attention_row"])
def test_each_shared_read_is_made_once(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch, reader: str
) -> None:
    calls = _counting(monkeypatch, reader)

    _read(template_vault)

    assert len(calls) == 1


def test_a_topic_with_no_canary_costs_its_attention_row_and_the_metrics_exists(
    template_vault: Path,
) -> None:
    store = CountingStore(template_vault)

    _read(template_vault, store=store)

    assert len(store.reads) == (
        READS_OF_A_TOPIC_WITH_NO_CANARY - READS_THE_LISTING_PAYS_A_TOPIC + METRICS_READS_ABSENT
    )


def test_a_topic_with_a_canary_pays_the_canary_once(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    create_topic(LocalFSStore(template_vault), template_vault, CANARY_TOPIC)
    world = build(template_vault)
    assert world.loop is not None
    put(template_vault, loop_state_path(CANARY_TOPIC), world.loop.model_dump_json())
    reports: list[str] = []
    original = status_canary.canary_report

    def spy(store: Any, topic: str, *args: Any, **kwargs: Any) -> Any:
        reports.append(topic)
        return original(store, topic, *args, **kwargs)

    monkeypatch.setattr(status_canary, "canary_report", spy)
    store = CountingStore(template_vault)

    _read_topic_ok(template_vault, CANARY_TOPIC, store=store)

    assert reports == [CANARY_TOPIC]
    assert len(store.reads) == (
        READS_OF_A_TOPIC_WITH_A_CANARY_AND_A_BAND
        - READS_THE_LISTING_PAYS_A_TOPIC
        + METRICS_READS_PRESENT
    )


def test_two_comparable_records_add_one_read_of_each_generations_manifest(
    template_vault: Path,
) -> None:
    _two_evaluations(template_vault)
    attention_cost = CountingStore(template_vault)
    attention_row(
        attention_cost,
        template_vault,
        TOPIC,
        loop_state=read_loop_state(attention_cost, TOPIC),
        golden_in_force=read_golden_manifest_sha(attention_cost, TOPIC),
    )
    store = CountingStore(template_vault)

    _read(template_vault, store=store)

    assert len(store.reads) == (
        len(attention_cost.reads) + METRICS_READS_PRESENT + MANIFEST_READS_OF_TWO_GENERATIONS
    )


# --- the guard: what makes a hole, and what fails the call --------------------------------------


def test_the_guard_catches_reading_failures_and_never_a_type_error() -> None:
    assert set(READ_FAILURES) == {
        OSError,
        GitError,
        UnicodeError,
        ValueError,
        subprocess.TimeoutExpired,
    }
    assert not issubclass(TypeError, READ_FAILURES)


@pytest.mark.parametrize(
    "failure",
    [
        PermissionError(13, "Permission denied"),
        GitError("git failed"),
        UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte"),
        ValueError("a reader refused its record"),
        subprocess.TimeoutExpired(cmd="git", timeout=60.0),
    ],
    ids=["os", "git", "unicode", "value", "git-timeout"],
)
@pytest.mark.parametrize("reader", ["read_loop_state", "read_metrics_window", "attention_row"])
def test_a_reading_failure_in_the_gathering_makes_the_topic_a_hole(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch, reader: str, failure: BaseException
) -> None:
    _raising(monkeypatch, reader, failure)

    assert _read(template_vault) == TopicHole(TOPIC)


def test_a_caught_failure_is_logged_with_the_vault_the_topic_and_the_exception(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _raising(monkeypatch, "read_loop_state", GitError("the object store is damaged"))

    with caplog.at_level(logging.WARNING, logger=overview_read.__name__):
        _read(template_vault)

    [record] = caplog.records
    assert record.levelno == logging.WARNING
    assert VAULT in record.getMessage() and TOPIC in record.getMessage()
    assert "the object store is damaged" in record.getMessage()


def test_a_type_error_in_the_gathering_fails_the_call(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _raising(monkeypatch, "read_golden_manifest_sha", TypeError("a programming error"))

    with pytest.raises(TypeError, match="a programming error"):
        _read(template_vault)


def test_a_value_error_in_the_pure_computation_fails_the_call(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _raising(monkeypatch, "decide_trend", ValueError("a defect in the trend"))

    with pytest.raises(ValueError, match="a defect in the trend"):
        _read(template_vault)


def test_a_suggestion_queue_that_is_not_utf8_reads_as_a_hole_holding_no_path_or_error(
    template_vault: Path,
) -> None:
    put(template_vault, suggestions_path(TOPIC), "")
    (template_vault / suggestions_path(TOPIC)).write_bytes(b'{"status": "\xff"}\n')

    entry = _read(template_vault)
    vault = VaultRead(VAULT, False, Managed.STANDALONE, NO_ACTIVITY, (entry,))
    [rendered] = render_overview(Overview((vault,)))["vaults"][0]["topics"]

    assert entry == TopicHole(TOPIC)
    assert rendered == {"name": TOPIC, "status": "unavailable", "reason": "unreadable"}
    assert str(template_vault) not in json.dumps(rendered)


# --- the vaults: the catalog read, and each vault by the same reader ---------------------------


def write_config(
    tmp_path: Path, vaults: Mapping[str, Path | None], default: str, file: str = "config.toml"
) -> Path:
    """A scratch ``config.toml`` naming ``vaults`` in the given order; ``None`` is no path."""
    lines = ["schema_version = 1", f"default_vault = {json.dumps(default)}", ""]
    for name, root in vaults.items():
        lines.append(f"[vaults.{name}]")
        if root is not None:
            lines.append(f"path = {json.dumps(str(root))}")
        lines.append("")
    config = tmp_path / file
    config.write_text("\n".join(lines), encoding="utf-8")
    return config


def two_vaults(tmp_path: Path, template_vault: Path, vault_seed: Path, default: str) -> Path:
    """A configuration of ``alpha`` (the test's vault) and ``beta`` (a copy of the template)."""
    beta = tmp_path / "beta-vault"
    shutil.copytree(vault_seed, beta)
    return write_config(tmp_path, {"alpha": template_vault, "beta": beta}, default)


def _overview(config: Path) -> Overview:
    overview = read_overview(config)
    assert isinstance(overview, Overview), f"expected an overview, got {overview!r}"
    return overview


def test_every_configured_vault_is_read_in_the_catalogs_order(
    tmp_path: Path, template_vault: Path, vault_seed: Path
) -> None:
    overview = _overview(two_vaults(tmp_path, template_vault, vault_seed, default="alpha"))

    assert [vault.name for vault in overview.vaults] == ["alpha", "beta"]
    assert all(isinstance(vault, VaultRead) for vault in overview.vaults)


@pytest.mark.parametrize(
    ("default", "flags"),
    [
        ("alpha", [True, False]),
        ("beta", [False, True]),
        ("", [False, False]),
        ("nobody", [False, False]),
    ],
    ids=["first", "second", "none-named", "names-no-vault"],
)
def test_default_is_true_for_exactly_the_vault_the_configuration_names(
    tmp_path: Path, template_vault: Path, vault_seed: Path, default: str, flags: list[bool]
) -> None:
    overview = _overview(two_vaults(tmp_path, template_vault, vault_seed, default=default))

    assert [vault.default for vault in overview.vaults] == flags


def test_a_configuration_that_cannot_be_read_is_the_catalogs_own_problem(tmp_path: Path) -> None:
    missing = tmp_path / "no-such-config.toml"

    assert read_overview(missing) == vault_catalog(missing)
    assert isinstance(read_overview(missing), ConfigProblem)


def test_a_vault_is_its_topics_read_by_the_topic_reader_and_its_own_history(
    tmp_path: Path, template_vault: Path
) -> None:
    config = write_config(tmp_path, {"alpha": template_vault}, default="alpha")
    activity = read_last_activity(VaultVcs(template_vault), [TOPIC])
    assert isinstance(activity, ActivityRead)

    (vault,) = _overview(config).vaults

    assert isinstance(vault, VaultRead)
    assert vault.managed is Managed.STANDALONE
    assert vault.last_activity == activity.vault
    assert vault.topics == (
        read_topic(LocalFSStore(template_vault), template_vault, "alpha", TOPIC, activity),
    )
