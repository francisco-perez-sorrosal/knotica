"""The script that measures routing through the catalog against searching every vault.

The rule it applies is the falsifier record's; these tests pin the verdict function over
crafted counts, the generator at the record's parameters, the two routers and the threshold
sweep over crafted scores, and what a run prints and leaves behind.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from knotica.core.catalog.coverage import Entry
from knotica.search import RipgrepBackend

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "measure_catalog_routing.py"
RECORD = ROOT / ".ai-state" / "measurements" / "CATALOG_FALSIFIER.md"
HEAVY_PACKAGES = ("anthropic", "dspy", "litellm")


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("measure_catalog_routing", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


script: Any = _load()


# --- the verdict, by the record's four rules ----------------------------------------------------


@pytest.mark.parametrize(
    ("questions", "b", "c", "expected"),
    [
        (0, 0, 0, "cannot tell"),
        (39, 30, 0, "cannot tell"),
        (60, 0, 0, "fired"),
        (60, 5, 5, "fired"),
        (60, 3, 7, "fired"),
        (60, 2, 0, "cannot tell"),
        (60, 12, 10, "cannot tell"),
        (60, 3, 0, "cannot tell"),
        (60, 10, 7, "cannot tell"),
        (60, 4, 0, "not fired"),
        (60, 24, 12, "not fired"),
        (60, 23, 12, "cannot tell"),
        (40, 40, 0, "not fired"),
    ],
)
def test_the_verdict_is_the_first_of_the_records_four_rules_that_applies(
    questions: int, b: int, c: int, expected: str
) -> None:
    assert script.verdict(questions, b, c) == expected


# --- the generator, at the record's parameters --------------------------------------------------


@pytest.fixture(scope="module")
def world() -> Any:
    return script.build_world()


def test_the_world_holds_four_vaults_of_a_hundred_pages_with_four_to_six_topics(world: Any) -> None:
    assert [v.name for v in world.vaults] == ["vault-a", "vault-b", "vault-c", "vault-d"]
    assert [len(v.pages) for v in world.vaults] == [100] * 4
    assert [len(v.topics) for v in world.vaults] == [4, 5, 5, 6]
    assert [v.name for v in world.listing.vaults] == [v.name for v in world.vaults]


def test_every_vault_has_a_charter_and_half_its_topics_in_name_order_have_one(world: Any) -> None:
    for listed in world.listing.vaults:
        chartered = [topic.charter_coverage is not None for topic in listed.topics]
        half = len(chartered) // 2

        assert listed.charter.summary
        assert chartered == [True] * half + [False] * (len(chartered) - half)
        assert all(topic.index_line for topic in listed.topics)


def test_a_third_of_each_pages_words_come_from_the_shared_pool_and_the_rest_from_its_own(
    world: Any,
) -> None:
    for number, vault in enumerate(world.vaults):
        own = f"own{chr(ord('a') + number)}"
        for page in vault.pages:
            shared = [word for word in page.words if word.startswith("common")]
            assert len(shared) == len(page.words) // 3
            assert all(word.startswith(own) for word in page.words if word not in shared)


def test_the_questions_are_forty_eight_in_scope_and_twelve_out_in_each_half(world: Any) -> None:
    for half in (world.calibration, world.reading):
        assert len(half) == 60
        assert sum(q.vault is None for q in half) == 12
        for vault in world.vaults:
            assert sum(q.vault == vault.name for q in half) == 12
    everything = (*world.calibration, *world.reading)
    assert sum(q.vault is not None for q in everything) == 96


def test_an_in_scope_question_is_made_from_the_body_of_one_page_of_its_label(world: Any) -> None:
    vaults = {v.name: v for v in world.vaults}
    for question in (*world.calibration, *world.reading):
        if question.vault is None:
            continue
        words = set(question.text.split())
        bodies = [set(p.words) for p in vaults[question.vault].pages_of(question.topic)]

        assert len(words) == script.QUESTION_WORDS
        assert any(words <= body for body in bodies), question


def test_no_question_holds_a_word_found_only_in_a_charter_or_the_index(world: Any) -> None:
    bodies = {word for vault in world.vaults for page in vault.pages for word in page.words}
    described: set[str] = set()
    for listed in world.listing.vaults:
        described |= set(listed.charter.summary.split())
        described |= {word for line in listed.charter.covers for word in line.split()}
        for topic in listed.topics:
            described |= set((topic.index_line or "").split())
            if topic.charter_coverage is not None:
                described |= set(topic.charter_coverage.summary.split())
    only_described = described - bodies

    assert only_described, "the listing has words that no page holds"
    for question in (*world.calibration, *world.reading):
        assert not only_described & set(question.text.split())


def test_an_out_of_scope_question_holds_only_words_found_in_no_vault(world: Any) -> None:
    bodies = {word for vault in world.vaults for page in vault.pages for word in page.words}
    out = [q for q in (*world.calibration, *world.reading) if q.vault is None]

    assert len(out) == 24
    assert all(not set(q.text.split()) & bodies for q in out)


def test_a_vaults_own_words_are_found_in_no_other_vault(world: Any) -> None:
    for number, vault in enumerate(world.vaults):
        foreign = {w for page in vault.pages for w in page.words if w.startswith("own")}
        assert {w[:4] for w in foreign} == {f"own{chr(ord('a') + number)}"}


def test_the_same_seed_makes_the_same_world_and_another_seed_a_different_one(world: Any) -> None:
    assert script.build_world(script.SEED) == world
    assert script.build_world(script.SEED + 1) != world


# --- the routers and the sweep, over crafted scores ---------------------------------------------


def _found(*scores: tuple[str, str | None, float]) -> tuple[Entry, ...]:
    return tuple(Entry(v, t, s) for v, t, s in scores)


def _scored(found: Any, vault: str | None, topic: str | None, best: tuple[Any, float]) -> Any:
    return script.Scored(script.Question("q", vault, topic), found, *best)


def test_through_the_catalog_the_vault_of_the_first_covering_entry_is_named() -> None:
    found = _found(("alpha", "t1", 3.0), ("beta", None, 2.5), ("beta", "t2", 1.0))
    scored = _scored(found, "alpha", "t1", (None, 0.0))

    assert scored.catalog_right(3.0) and scored.catalog_right(2.0)
    assert scored.top_score == 3.0
    assert scored.has_its_topic_first(2.0)
    assert not _scored(found, "beta", "t2", (None, 0.0)).catalog_right(2.0)


def test_through_the_catalog_nothing_is_named_when_no_entry_covers() -> None:
    found = _found(("alpha", "t1", 3.0))

    assert _scored(found, None, None, (None, 0.0)).catalog_right(3.5)
    assert not _scored(found, "alpha", "t1", (None, 0.0)).catalog_right(3.5)
    assert not _scored(found, None, None, (None, 0.0)).has_its_topic_first(3.5)


def test_directly_a_best_vault_below_the_threshold_names_nothing() -> None:
    in_scope = _scored((), "alpha", "t1", ("alpha", 4.0))
    out_of_scope = _scored((), None, None, ("alpha", 4.0))

    assert in_scope.direct_right(4.0) and not in_scope.direct_right(4.5)
    assert out_of_scope.direct_right(4.5) and not out_of_scope.direct_right(4.0)


def test_each_vault_is_searched_once_and_equal_best_scores_go_to_the_lower_name(
    tmp_path: Path,
) -> None:
    for name, text in (("beta", "wombat\n"), ("alpha", "wombat\n"), ("gamma", "quokka\n")):
        (tmp_path / name).mkdir()
        (tmp_path / name / "page.md").write_text(f"# {name}\n\n{text}", encoding="utf-8")
    backends = {
        n: RipgrepBackend(tmp_path / n, in_process=True) for n in ("beta", "alpha", "gamma")
    }

    tied = script.search_each_vault(backends, "wombat")
    other = script.search_each_vault(backends, "quokka")

    assert tied[0] == "alpha" and tied[1] > 0
    assert other[0] == "gamma"
    assert script.search_each_vault(backends, "ghost000") == (None, 0.0)


def test_the_sweep_takes_the_threshold_with_the_most_correct_and_the_lower_of_equals() -> None:
    counts = {1.0: 2, 2.0: 5, 3.0: 5, 4.0: 1}

    assert script.lowest_best([3.0, 1.0, 2.0, 4.0, 2.0], counts.__getitem__) == 2.0
    assert script.lowest_best([3.0, 1.0], lambda cut: 7) == 1.0
    with pytest.raises(ValueError, match="no question scored"):
        script.lowest_best([], lambda cut: 0)


def test_the_thresholds_are_set_on_the_calibration_half_and_applied_to_the_reading_half() -> None:
    calibration = [
        _scored(_found(("alpha", None, 4.0)), "alpha", None, ("alpha", 9.0)),
        _scored(_found(("alpha", None, 2.0)), "beta", None, ("beta", 5.0)),
        _scored(_found(("alpha", None, 1.0)), None, None, ("alpha", 2.0)),
    ]
    reading = [_scored(_found(("alpha", None, 3.0)), "alpha", None, ("alpha", 6.0))]

    read = script.read(calibration, reading)

    # From 2.0 and from 4.0 up the catalog gets the first and third right and the second never;
    # the lower of the two equal counts is taken. Directly, only 5.0 gets all three right.
    assert read.cover == 2.0
    assert read.direct == 5.0
    assert read.catalog == (True,)
    assert read.search == (True,)
    assert (read.b, read.c) == (0, 0)


# --- a run --------------------------------------------------------------------------------------


def _run(root: Path, name: str, *args: str) -> subprocess.CompletedProcess[str]:
    temp = root / f"{name}-tmp"
    temp.mkdir()
    env = {
        **os.environ,
        "TMPDIR": str(temp),
        "KNOTICA_CONFIG": str(root / f"{name}-never.toml"),
    }
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=600,
        check=False,
    )


@pytest.fixture(scope="module")
def runs_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("runs")


@pytest.fixture(scope="module")
def runs(runs_root: Path) -> dict[str, subprocess.CompletedProcess[str]]:
    return {
        "first": _run(runs_root, "first"),
        "second": _run(runs_root, "second"),
        "timed": _run(runs_root, "timed", "--time"),
    }


def _the_records_reading() -> str:
    """The script's whole output as the falsifier's record quotes it under "Reading"."""
    section = RECORD.read_text(encoding="utf-8").split("\n## Reading\n", 1)[1]
    return section.split("\n```\n", 2)[1] + "\n"


def test_a_run_at_the_records_seed_prints_the_reading_the_record_holds(runs: Any) -> None:
    assert runs["first"].returncode == 0, runs["first"].stderr
    assert runs["first"].stdout == _the_records_reading()


def test_two_runs_at_the_same_seed_print_the_same_bytes(runs: Any) -> None:
    assert runs["first"].returncode == 0, runs["first"].stderr
    assert runs["first"].stdout == runs["second"].stdout
    assert runs["first"].stdout.endswith("\n")


def test_the_reading_is_in_the_records_form_and_cannot_tell_at_the_larger_sizes(runs: Any) -> None:
    lines = runs["first"].stdout.splitlines()
    decimal = r"\d+\.\d{4}"

    assert lines[0] == "catalog falsifier: generator 1, seed 20261219"
    assert re.fullmatch(
        r"100 pages: reading half 60; catalog correct \d+; direct correct \d+; b \d+; c \d+;"
        rf" verdict (fired|not fired|cannot tell); cover threshold {decimal};"
        rf" direct threshold {decimal}; close threshold {decimal}",
        lines[1],
    ), lines[1]
    assert lines[2] == "1000 pages: cannot tell (read at step 3.6)"
    assert lines[3] == "10000 pages: cannot tell (read at step 3.6)"
    assert re.fullmatch(
        r"catalog: in scope \d+ of 48, out of scope \d+ of 12; .* \d+ of 48", lines[4]
    )
    assert re.fullmatch(r"direct: in scope \d+ of 48, out of scope \d+ of 12", lines[5])


def test_the_close_threshold_printed_is_the_cover_threshold_times_the_fraction(runs: Any) -> None:
    found = re.search(r"cover threshold (\S+); .*close threshold (\S+)", runs["first"].stdout)
    assert found is not None

    assert float(found.group(2)) == pytest.approx(float(found.group(1)) / 2, abs=1e-4)


def test_standard_output_holds_no_path_and_no_time_and_standard_error_holds_the_path(
    runs: Any, tmp_path: Path
) -> None:
    first, timed = runs["first"], runs["timed"]
    throwaway = re.search(r"throwaway folder: (\S+)", first.stderr)

    assert throwaway is not None and "catalog-falsifier-" in throwaway.group(1)
    assert throwaway.group(1) not in first.stdout
    assert "/" not in first.stdout.replace("(read at step 3.6)", "")
    assert " s " not in first.stdout and "seconds" not in first.stdout
    assert "a question takes" not in first.stderr
    assert re.search(
        r"a question takes \d+\.\d{4} s through the catalog, \d+\.\d{4} s directly", timed.stderr
    )
    assert timed.stdout == first.stdout


@pytest.mark.parametrize("name", ["first", "second", "timed"])
def test_a_run_removes_its_throwaway_folder_and_writes_nothing_else(
    runs: Any, runs_root: Path, name: str
) -> None:
    assert runs[name].returncode == 0, runs[name].stderr
    assert list((runs_root / f"{name}-tmp").iterdir()) == []
    assert not (runs_root / f"{name}-never.toml").exists()


def test_a_run_loads_no_model_client(tmp_path: Path) -> None:
    child = (
        "import json, runpy, sys\n"
        "sys.argv = [sys.argv[1]]\n"
        "try:\n"
        "    runpy.run_path(sys.argv[0], run_name='__main__')\n"
        "except SystemExit:\n"
        "    pass\n"
        f"print(json.dumps(sorted(p for p in {HEAVY_PACKAGES!r} if p in sys.modules)))\n"
    )
    temp = tmp_path / "tmp"
    temp.mkdir()
    done = subprocess.run(
        [sys.executable, "-c", child, str(SCRIPT)],
        capture_output=True,
        text=True,
        env={**os.environ, "TMPDIR": str(temp)},
        timeout=600,
        check=False,
    )

    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout.splitlines()[-1]) == []
