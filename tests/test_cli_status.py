"""Behavioral tests for ``knotica status`` — deterministic vault counts.

``status`` reports mechanical counts (pages per topic, curated examples, unpushed
commits) as a width-aware table or ``--json``. These
tests pin the numbers against ground truth *computed from the fixture vault*
(never a hardcoded literal that could drift): the count the command reports must
equal what is actually on disk, and must track a real change (adding a page bumps
the count), so the assertion is non-vacuous. They also pin the surface contract:
``--topic`` scopes the counts, ``--json`` is stable machine output, and an
unconfigured vault exits 3 with the uniform not-configured remediation.

RED until the ``status`` command lands: the registered stub raises
``NotImplementedError`` (empty stdout, exit 1), so every assertion fails until
the paired ``status`` implementation commits.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

from knotica.cli.common import UNCONFIGURED_MESSAGE
from support.vault import run_git
from test_canary_in_force import QUESTIONS, write_canary

SEED_TOPIC = "agentic-systems"


def _cli(*args: str) -> list[str]:
    console = Path(sys.executable).with_name("knotica")
    if console.exists():
        return [str(console), *args]
    return [
        sys.executable,
        "-c",
        "import sys; from knotica.cli import main; sys.exit(main())",
        *args,
    ]


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["NO_COLOR"] = "1"
    return subprocess.run(_cli(*args), capture_output=True, text=True, env=env, timeout=60)


def _content_page_count(vault: Path, topic: str) -> int:
    """Ground truth: ``.md`` pages under a topic, excluding its ``SCHEMA.md`` overlay."""
    topic_dir = vault / topic
    return sum(
        1
        for path in topic_dir.iterdir()
        if path.is_file() and path.suffix == ".md" and path.name != "SCHEMA.md"
    )


def _add_content_page(vault: Path, topic: str, name: str) -> None:
    (vault / topic / name).write_text("# extra page\n", encoding="utf-8")
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-m", f"test: add {name}")


def _string_values(obj: object) -> list[str]:
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        return [s for value in obj.values() for s in _string_values(value)]
    if isinstance(obj, list):
        return [s for item in obj for s in _string_values(item)]
    return []


def _int_values(obj: object) -> list[int]:
    if isinstance(obj, bool):
        return []
    if isinstance(obj, int):
        return [obj]
    if isinstance(obj, dict):
        return [n for value in obj.values() for n in _int_values(value)]
    if isinstance(obj, list):
        return [n for item in obj for n in _int_values(item)]
    return []


# ---------------------------------------------------------------------------
# Counts equal fixture ground truth (and track a real change)
# ---------------------------------------------------------------------------


def test_page_count_equals_fixture_ground_truth(vault_config: Path, template_vault: Path):
    expected = _content_page_count(template_vault, SEED_TOPIC)
    assert expected > 0, "fixture precondition: the seed topic has content pages"

    result = _run("status")

    assert result.returncode == 0, result.stderr
    assert str(expected) in result.stdout, (
        f"status must report the {expected} content pages actually on disk; got {result.stdout!r}"
    )


def test_page_count_tracks_an_added_page(vault_config: Path, template_vault: Path):
    """Non-vacuity guard: adding one page bumps the reported count by exactly one,
    proving the number is derived from the vault, not a constant."""
    before = _content_page_count(template_vault, SEED_TOPIC)
    _add_content_page(template_vault, SEED_TOPIC, "brand-new-page.md")
    after = _content_page_count(template_vault, SEED_TOPIC)
    assert after == before + 1

    result = _run("status", "--json")

    payload = json.loads(result.stdout)
    assert after in _int_values(payload), (
        f"after adding a page the count must be {after}; JSON values: {_int_values(payload)!r}"
    )


# ---------------------------------------------------------------------------
# --topic scoping
# ---------------------------------------------------------------------------


def test_topic_scoping_counts_only_the_named_topic(vault_config: Path, template_vault: Path):
    """A second topic's pages must not leak into ``--topic <seed>`` counts."""
    seed_pages = _content_page_count(template_vault, SEED_TOPIC)
    other = template_vault / "other-topic"
    other.mkdir()
    (other / "one.md").write_text("# one\n", encoding="utf-8")
    (other / "two.md").write_text("# two\n", encoding="utf-8")
    run_git(template_vault, "add", "-A")
    run_git(template_vault, "commit", "-m", "test: add a second topic")

    scoped = _run("status", "--topic", SEED_TOPIC, "--json")

    assert scoped.returncode == 0, scoped.stderr
    payload = json.loads(scoped.stdout)
    ints = _int_values(payload)
    assert seed_pages in ints, (
        f"--topic {SEED_TOPIC} must report its own {seed_pages} pages; saw {ints!r}"
    )
    assert seed_pages + 2 not in ints, (
        "the second topic's pages must not be counted under --topic scoping"
    )


# ---------------------------------------------------------------------------
# The topic column is truncated to the $COLUMNS budget
# ---------------------------------------------------------------------------


def test_a_long_topic_name_is_truncated_to_the_columns_budget(
    vault_config: Path, template_vault: Path, monkeypatch
):
    """At 100 columns the 30 fixed characters of a row leave a 70-wide topic cell: 69 characters and an ellipsis."""
    long_topic = "-".join(["a-topic"] * 12)
    topic_dir = template_vault / long_topic
    topic_dir.mkdir()
    (topic_dir / "one.md").write_text("# one\n", encoding="utf-8")
    run_git(template_vault, "add", "-A")
    run_git(template_vault, "commit", "-m", "test: add a long-named topic")
    monkeypatch.setenv("COLUMNS", "100")

    result = _run("status")

    assert result.returncode == 0, result.stderr
    assert f"  {long_topic[:69]}…  " in result.stdout, (
        f"the topic cell must be 70 wide: 69 characters and an ellipsis; got {result.stdout!r}"
    )
    assert long_topic not in result.stdout


# ---------------------------------------------------------------------------
# --json stability + unconfigured exit 3
# ---------------------------------------------------------------------------


def test_json_output_is_stable_machine_readable(vault_config: Path, template_vault: Path):
    result = _run("status", "--json")

    payload = json.loads(result.stdout)
    assert json.loads(json.dumps(payload)) == payload, "JSON output must round-trip"
    assert SEED_TOPIC in " ".join(_string_values(payload)), (
        "the JSON must name the topic it is counting"
    )


def test_unconfigured_vault_exits_three_with_the_setup_remediation(
    unconfigured_env: Path,
):
    result = _run("status")

    assert result.returncode == 3, (
        f"unconfigured must exit 3 (got {result.returncode}); stderr: {result.stderr!r}"
    )
    assert UNCONFIGURED_MESSAGE in result.stderr


# ---------------------------------------------------------------------------
# The three counts reported beside pages: curated, last lint, unpushed
# ---------------------------------------------------------------------------


def _write_qa_record(vault: Path, topic: str, query: str) -> None:
    """Append one query-train curated example, the way the flywheel would."""
    from knotica.core.operations.create_topic import qa_dataset_path

    path = vault / qa_dataset_path(topic)
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "id": query.replace(" ", "-"),
        "schema_version": 1,
        "topic": topic,
        "created": "2026-08-05",
        "query": query,
        "pages_used": [],
        "answer": "an answer",
        "citations": [],
        "verdict": "good",
        "corrected_answer": None,
        "source": "curate_example",
        "model": "test-model",
    }
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n")
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-m", "test: curate an example")


def test_curated_example_count_tracks_a_real_curated_example(
    vault_config: Path, template_vault: Path
):
    """The curated count is derived from `qa.jsonl`, not reported as a constant."""
    before = json.loads(_run("status", "--json").stdout)["totals"]["curated"]

    _write_qa_record(template_vault, SEED_TOPIC, "what is agent workflow memory")

    after = json.loads(_run("status", "--json").stdout)["totals"]["curated"]
    assert after == before + 1, f"curated must track qa.jsonl; {before} -> {after}"


def test_last_lint_reports_the_latest_lint_date_recorded_in_the_log(
    vault_config: Path, template_vault: Path
):
    """`last_lint` reads `log.md`; the fixture has no lint entry, so it starts empty."""
    assert json.loads(_run("status", "--json").stdout)["last_lint"] is None

    log = template_vault / "log.md"
    log.write_text(
        log.read_text(encoding="utf-8")
        + f"\n## 2026-08-05\n* **Update**: lint · {SEED_TOPIC} — clean ([[index]])\n",
        encoding="utf-8",
    )
    run_git(template_vault, "add", "-A")
    run_git(template_vault, "commit", "-m", "test: record a lint run")

    assert json.loads(_run("status", "--json").stdout)["last_lint"] == "2026-08-05"


def test_unpushed_counts_commits_the_remote_has_not_seen(
    vault_config: Path, template_vault: Path, tmp_path: Path
):
    """`unpushed` is `None` without an upstream and a real count once one exists."""
    assert json.loads(_run("status", "--json").stdout)["unpushed"] is None

    remote = tmp_path / "remote.git"
    run_git(template_vault, "init", "--bare", str(remote))
    run_git(template_vault, "remote", "add", "origin", str(remote))
    branch = run_git(template_vault, "rev-parse", "--abbrev-ref", "HEAD").strip()
    run_git(template_vault, "push", "-u", "origin", branch)
    assert json.loads(_run("status", "--json").stdout)["unpushed"] == 0

    _add_content_page(template_vault, SEED_TOPIC, "unpushed-page.md")

    assert json.loads(_run("status", "--json").stdout)["unpushed"] == 1


# ---------------------------------------------------------------------------
# The gate, the loop and each topic's band: in --json, never in the table
# ---------------------------------------------------------------------------

NO_BAND = {"state": "none"}


def test_json_prints_the_gate_with_its_verdict_run_count_and_band(
    vault_config: Path, template_vault: Path
):
    gate = json.loads(_run("status", "--json").stdout)["gate"]

    assert {"verdict", "baseline_runs", "band"} <= gate.keys()
    assert gate["verdict"] is None, "a gate whose state is unknown has no verdict"
    assert gate["band"] == NO_BAND


def test_json_prints_the_loop_with_its_band_and_an_empty_measurement_list(
    vault_config: Path, template_vault: Path
):
    loop = json.loads(_run("status", "--json").stdout)["loop"]

    assert loop["band"] == NO_BAND
    assert loop["baseline_runs"] is None
    assert loop["recorded_measurements"] == []


def test_json_prints_each_topic_row_with_its_band(vault_config: Path, template_vault: Path):
    topics = json.loads(_run("status", "--json").stdout)["topics"]

    assert [row["band"] for row in topics] == [NO_BAND] * len(topics)


def test_the_table_shows_no_band_no_verdict_and_no_scalar(vault_config: Path, template_vault: Path):
    header, _, rows = _run("status").stdout.lower().partition("\n")
    assert header.startswith("knotica status"), "the vault path in the header is not under test"
    table = rows

    for word in ("band", "verdict", "scalar", "baseline"):
        assert word not in table, f"the table must not mention {word!r}: {table!r}"


# ---------------------------------------------------------------------------
# A vault with no canary prints what it always printed, but for one key a row
# ---------------------------------------------------------------------------

KEYS_OF_A_TOPIC_ROW_BEFORE_THE_CANARY = ["topic", "pages", "curated", "to_compile_ready", "band"]
KEYS_OF_THE_PAYLOAD = [
    "schema_version", "vault", "compile_ready_threshold", "topics", "totals", "last_lint",
    "unpushed", "human_touch", "gate", "loop",
]  # fmt: skip


def test_the_json_of_a_vault_with_no_canary_keeps_every_key_it_had(
    vault_config: Path, template_vault: Path
):
    payload = json.loads(_run("status", "--json").stdout)

    assert list(payload) == KEYS_OF_THE_PAYLOAD
    for row in payload["topics"]:
        assert [key for key in row if key != "canary"] == KEYS_OF_A_TOPIC_ROW_BEFORE_THE_CANARY


def test_the_table_of_a_vault_with_no_canary_prints_what_it_always_printed(
    vault_config: Path, template_vault: Path
):
    assert _content_page_count(template_vault, SEED_TOPIC) == 3
    lines = _run("status").stdout.splitlines()

    assert lines[1:5] == [
        "",
        "  topic            pages  curated  to-compile",
        "  agentic-systems      3        0          30",
        "",
    ]
    assert lines[5].startswith("1 topic(s), ")
    assert "canary" not in "\n".join(lines).lower()


def test_json_prints_the_canary_object_of_every_topic_row_reading_none_without_a_canary(
    vault_config: Path, template_vault: Path
):
    (template_vault / "other-topic").mkdir()
    (template_vault / "other-topic" / "one.md").write_text("# one\n", encoding="utf-8")
    run_git(template_vault, "add", "-A")
    run_git(template_vault, "commit", "-m", "test: add a second topic")

    topics = json.loads(_run("status", "--json").stdout)["topics"]

    assert len(topics) == 2
    assert [row["canary"] for row in topics] == [{"state": "none"}] * 2


def test_json_prints_a_topics_frozen_canary_as_the_report_builds_it(
    vault_config: Path, template_vault: Path
):
    write_canary(template_vault, QUESTIONS, topic=SEED_TOPIC)
    run_git(template_vault, "add", "-A")
    run_git(template_vault, "commit", "-m", "test: freeze a canary")

    (row,) = json.loads(_run("status", "--json").stdout)["topics"]

    assert row["canary"]["state"] == "frozen"
    assert row["canary"]["size"] == len(QUESTIONS)
    assert (row["canary"]["looks"], row["canary"]["band"]) == (0, NO_BAND)
