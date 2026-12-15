"""Build the vault states the overview reads, in each vault's documented layout.

Every builder writes files and commits them by hand, the way a person, an agent or an
older knotica could leave a vault: a topic is a folder at the vault's root holding a
page; a topic's scalar history is ``<topic>/.knotica/metrics.jsonl``, one record a line
(``generation``, ``scalar``, ``harness_version``, ``n_examples``, ``timestamp`` and the
rest of an evaluation's record); a generation's manifest is
``<topic>/.knotica/eval-runs/gen-<N>/manifest.json`` naming its ``dataset_sha256``; a
band in use is stored in ``<topic>/.knotica/loop-state.json`` beside the golden set in
force (``<topic>/.knotica/datasets/MANIFEST.json``), and a builder that puts one there
first checks, through ``metrics_read``, that the band reads as the scenario needs.

Commits that carry a principal's trailer block, or none, are made with a committer date
the scenario chooses, in any time zone.

Holes: a vault whose configuration names no path, a missing path, a folder with no
``.git``, one with no root ``SCHEMA.md``, a root the process may not search or may not
list; a topic folder the process may not list, a topic whose records it may not read, and
a topic holding a record whose reader fails on it (bytes in no text encoding where the
gap-fill queue or the gap records belong). A malformed line of the scalar history is no
hole: it is a line its reader skips, written here as it stands.
Permissions taken away are given back when the scenario ends; a scenario that needs a
permission to bind skips where it does not (the superuser).
"""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from drivers.entry_points import page_content
from support.dispatch import fresh_vault
from support.vault import run_git

#: The instrument the evaluation records of these scenarios carry, unless one says otherwise.
HARNESS = "acceptance-overview-harness"
#: The digest of the golden set the evaluations and the band were taken on.
GOLDEN = "b" * 64
#: Harness versions of a baseline probe's record: never an evaluation record.
PROBE_HARNESSES = (
    "naive-cold-start",
    "lexical-cold-start",
    "lexical-cold-start-train",
    "retrieval-cold-start",
)
#: A band's spread that is a power of two, so ``alarm * spread * sqrt(2)`` is the same
#: number in every order of multiplication, and a difference can sit exactly on it.
EXACT_SPREAD = 1 / 64
DEFAULT_ALARM = 3


def margin(spread: float = EXACT_SPREAD, alarm: float = DEFAULT_ALARM) -> float:
    return alarm * spread * math.sqrt(2)


# ---------------------------------------------------------------------------
# Vaults and topics
# ---------------------------------------------------------------------------


def new_vault(vault_seed: Path, tmp_path: Path, label: str) -> Path:
    """A fresh git vault from the template, with its own history."""
    return fresh_vault(vault_seed, tmp_path, label)


def add_topic(vault: Path, name: str) -> Path:
    """A topic folder at the vault's root holding one page, committed."""
    folder = vault / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "first-page.md").write_text(page_content(name, "first-page"), encoding="utf-8")
    commit_all(vault, f"add topic {name}")
    return folder


def commit_all(vault: Path, message: str) -> str:
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-q", "--allow-empty", "-m", message)
    return run_git(vault, "rev-parse", "HEAD").strip()


def topic_names_as_knotica_lists_them(scope_answer: dict[str, Any]) -> list[str]:
    return list(scope_answer["topics"])


# ---------------------------------------------------------------------------
# Evaluation records, manifests and the band
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Record:
    """One line of a topic's ``metrics.jsonl``."""

    generation: int
    scalar: float
    harness_version: str = HARNESS
    n_examples: int = 20
    timestamp: str = ""

    def line(self, topic: str) -> str:
        stamp = self.timestamp or f"2026-12-{(self.generation % 28) + 1:02d}T10:00:00Z"
        body = {
            "schema_version": 1,
            "topic": topic,
            "timestamp": stamp,
            "generation": self.generation,
            "harness_version": self.harness_version,
            "scalar": self.scalar,
            "components": {
                "qa_accuracy": 0.5,
                "citation_validity": 1.0,
                "lint_violations": 0.0,
                "token_cost": 0.0,
            },
            "n_examples": self.n_examples,
            "corpus_ref": "git:" + "c" * 40,
            "artifact_ref": None,
        }
        return json.dumps(body)


def write_records(vault: Path, topic: str, records: Sequence[Record | str]) -> None:
    """Write the topic's scalar history, oldest first (uncommitted); a ``str`` is a line as
    it stands, malformed or not."""
    path = vault / topic / ".knotica" / "metrics.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [r.line(topic) if isinstance(r, Record) else r for r in records]
    path.write_text("".join(line + "\n" for line in lines), encoding="utf-8")


def write_manifest(
    vault: Path, topic: str, generation: int, dataset_sha256: str | None = GOLDEN, *, text: str = ""
) -> None:
    """A generation's ``manifest.json`` naming ``dataset_sha256``, or ``text`` as written."""
    folder = vault / topic / ".knotica" / "eval-runs" / f"gen-{generation}"
    folder.mkdir(parents=True, exist_ok=True)
    body: dict[str, Any] = {
        "manifest_schema_version": 2,
        "generation": generation,
        "topic": topic,
        "harness_version": HARNESS,
    }
    if dataset_sha256 is not None:
        body["dataset_sha256"] = dataset_sha256
    (folder / "manifest.json").write_text(text or json.dumps(body), encoding="utf-8")


def write_folder_without_manifest(vault: Path, topic: str, generation: int) -> None:
    folder = vault / topic / ".knotica" / "eval-runs" / f"gen-{generation}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "notes.txt").write_text("no manifest here\n", encoding="utf-8")


@dataclass(frozen=True)
class BandSpec:
    """The band a topic holds: ``in_use``, ``stale`` (another golden set in force) or ``none``."""

    state: str = "in_use"
    spread: float = EXACT_SPREAD
    harness_version: str = HARNESS
    alarm: float | None = None


def write_band(vault: Path, topic: str, band: BandSpec) -> None:
    """Store the loop state and the golden set in force for ``band`` (uncommitted)."""
    knotica = vault / topic / ".knotica"
    (knotica / "datasets").mkdir(parents=True, exist_ok=True)
    in_force = GOLDEN if band.state != "stale" else "d" * 64
    (knotica / "datasets" / "MANIFEST.json").write_text(
        json.dumps({"sha256": in_force, "version": "2026-12-01", "split": "held_out", "size": 20}),
        encoding="utf-8",
    )
    state = _loop_state(topic, band.harness_version)
    if band.state != "none":
        multiples = {} if band.alarm is None else {"alarm": band.alarm}
        state["band"] = {
            "spread": band.spread,
            "repeats": 5,
            "questions": 20,
            "measurement_ids": ["20261201T100000Z-aaaaaaaa"],
            "harness_version": band.harness_version,
            "golden_manifest_sha": GOLDEN,
            "adopted_at": "2026-12-01T10:30:00Z",
            "multiples": multiples,
        }
    (knotica / "loop-state.json").write_text(json.dumps(state), encoding="utf-8")


def _loop_state(topic: str, harness_version: str) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "topic": topic,
        "stage": "passed",
        "baseline_policy": "latest",
        "baseline_scalar": 0.5,
        "baseline_harness_version": harness_version,
        "baseline_corpus_ref": "git:" + "c" * 40,
        "baseline_golden_manifest_sha": GOLDEN,
        "candidate_branch": None,
        "candidate_sha": None,
        "last_scalar": 0.5,
        "last_generation": 1,
        "last_harness_version": harness_version,
        "last_decision": "pass",
        "last_error": None,
        "cursors": {},
        "updated_at": "2026-12-01T10:31:00Z",
        "last_eval_started_at": None,
        "pending_retry": False,
        "last_failure_retryable": True,
    }


@dataclass(frozen=True)
class History:
    """A topic's whole scalar history and the band beside it, as one scenario builds them."""

    records: Sequence[Record] = ()
    band: BandSpec = BandSpec(state="none")
    manifests: dict[int, str | None] = field(default_factory=dict)
    without_manifest: Sequence[int] = ()
    unreadable_manifest: Sequence[int] = ()


def write_history(vault: Path, topic: str, history: History) -> None:
    """Write ``history`` for ``topic``: every record's generation gets a manifest on ``GOLDEN``
    unless ``manifests`` names another digest (``None`` for none), or the generation is
    listed with no manifest or with one that cannot be read. Uncommitted."""
    write_records(vault, topic, history.records)
    write_band(vault, topic, history.band)
    for record in history.records:
        generation = record.generation
        if generation in history.without_manifest:
            write_folder_without_manifest(vault, topic, generation)
        elif generation in history.unreadable_manifest:
            write_manifest(vault, topic, generation, text="{ this is not json")
        else:
            write_manifest(vault, topic, generation, history.manifests.get(generation, GOLDEN))


def require_band_state(band: dict[str, Any], expected: str) -> None:
    """A fixture's own check: the band reads as the scenario built it, on an existing surface."""
    assert band.get("state") == expected, f"the fixture's band reads {band}, not {expected}"


# ---------------------------------------------------------------------------
# Commits with a principal, a date and a time zone
# ---------------------------------------------------------------------------

TRAILER_KEYS = (
    "Knotica-Principal-Kind",
    "Knotica-Principal-Id",
    "Knotica-Surface",
    "Knotica-Operation",
)


def trailer_block(kind: str, *, complete: bool = True) -> list[tuple[str, str]]:
    """A principal's trailer block naming ``kind``; incomplete lacks its surface line."""
    values = (kind, f"{kind}-acceptance", "cli", "write-page")
    block = list(zip(TRAILER_KEYS, values, strict=True))
    return block if complete else [pair for pair in block if pair[0] != "Knotica-Surface"]


def commit_dated(
    vault: Path,
    committed_at: str,
    trailers: Sequence[tuple[str, str]] = (),
    *,
    touching: str | None = None,
    subject: str = "a change",
) -> str:
    """A commit dated ``committed_at`` (ISO 8601 with its offset), changing ``touching``.

    ``touching`` is a path from the vault's root (a file is written there); ``None`` makes
    a commit that changes no file.
    """
    if touching is not None:
        path = vault / touching
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{subject} at {committed_at}\n", encoding="utf-8")
        run_git(vault, "add", "-A")
    message = subject + ("\n\n" + "\n".join(f"{k}: {v}" for k, v in trailers) if trailers else "")
    _git_dated(vault, committed_at, "commit", "-q", "--allow-empty", "-m", message)
    return run_git(vault, "rev-parse", "HEAD").strip()


def merge_dated(
    vault: Path, branch: str, committed_at: str, trailers: Sequence[tuple[str, str]]
) -> str:
    """Merge ``branch`` into the checked-out branch with ``--no-ff``, dated ``committed_at``."""
    message = "merge " + branch + "\n\n" + "\n".join(f"{k}: {v}" for k, v in trailers)
    _git_dated(vault, committed_at, "merge", "--no-ff", "-q", "-m", message, branch)
    return run_git(vault, "rev-parse", "HEAD").strip()


def redate_head(vault: Path, committed_at: str) -> None:
    """Give the checked-out commit the date ``committed_at``.

    A seeded vault's first commit carries the day the suite runs and no attribution, so
    it is the newest unattributed commit of any history built on it until it is dated.
    """
    _git_dated(vault, committed_at, "commit", "--amend", "--no-edit", "-q", "--date", committed_at)


def checked_out_branch(vault: Path) -> str:
    return run_git(vault, "symbolic-ref", "--short", "HEAD").strip()


def _git_dated(vault: Path, committed_at: str, *args: str) -> None:
    env = {
        **os.environ,
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_SYSTEM": os.devnull,
        "GIT_COMMITTER_DATE": committed_at,
        "GIT_AUTHOR_DATE": committed_at,
    }
    subprocess.run(["git", "-C", str(vault), *args], check=True, capture_output=True, env=env)


def history_made_unreadable(vault: Path) -> None:
    """Delete the root commit's object: the folder and its head stay, a walk of history fails."""
    root = run_git(vault, "rev-list", "--max-parents=0", "HEAD").split()[0]
    loose = vault / ".git" / "objects" / root[:2] / root[2:]
    if not loose.is_file():
        pytest.skip("git keeps the root commit in a pack here, so it cannot be removed alone")
    loose.unlink()


# ---------------------------------------------------------------------------
# Holes
# ---------------------------------------------------------------------------


def require_permissions_bind() -> None:
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        pytest.skip("permissions do not bind for the superuser")


@contextmanager
def permissions(path: Path, mode: int) -> Iterator[Path]:
    """Hold ``path`` at ``mode`` for the scenario, then give its permissions back."""
    require_permissions_bind()
    before = path.stat().st_mode & 0o777
    path.chmod(mode)
    try:
        yield path
    finally:
        path.chmod(before)


#: A root the process may not search: listed neither, and nothing inside can be reached.
NOT_SEARCHABLE = 0o600
#: A root the process may search but not list: what it holds can be reached by name only.
NOT_LISTABLE = 0o300
#: A file the process may not read.
NOT_READABLE = 0o000


def folder_without_git(vault: Path) -> Path:
    shutil.rmtree(vault / ".git")
    return vault


def vault_without_schema(vault: Path) -> Path:
    (vault / "SCHEMA.md").unlink()
    commit_all(vault, "remove the root schema")
    return vault


def vault_whose_schema_is_a_folder(vault: Path) -> Path:
    (vault / "SCHEMA.md").unlink()
    (vault / "SCHEMA.md").mkdir()
    (vault / "SCHEMA.md" / "inside.md").write_text("a folder, not the schema\n", encoding="utf-8")
    commit_all(vault, "a folder where the schema belongs")
    return vault


def plain_folder_without_git_or_schema(tmp_path: Path, label: str) -> Path:
    folder = tmp_path / label
    folder.mkdir()
    (folder / "notes.md").write_text("not a vault\n", encoding="utf-8")
    return folder


def a_file_where_the_vault_should_be(tmp_path: Path, label: str) -> Path:
    path = tmp_path / label
    path.write_text("a file, not a folder\n", encoding="utf-8")
    return path


#: Bytes no reader of a text record can decode, so its reader fails on the record rather
#: than skipping one line of it.
UNDECODABLE = b"\xff\xfe a record in no text encoding\n"
#: The records ``record_its_reader_fails_on`` can break, by the name a scenario gives them.
BREAKABLE_RECORDS = ("suggestion-queue", "gap-records")


def record_its_reader_fails_on(vault: Path, topic: str, record: str) -> Path:
    """Replace the topic's ``record`` (one of ``BREAKABLE_RECORDS``) with ``UNDECODABLE``.

    Committed, so the vault is clean and only the record's content is wrong.
    """
    from knotica.core.gap_classifier import gaps_path
    from knotica.core.gapfill import suggestions_path

    relative = {"suggestion-queue": suggestions_path, "gap-records": gaps_path}[record](topic)
    path = vault / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(UNDECODABLE)
    commit_all(vault, f"a {record} no reader can decode")
    return path


def non_utf8_topic(vault: Path) -> str:
    """A topic folder whose name holds the byte 0xff; skips where the filesystem refuses it."""
    name = b"odd-\xff-topic"
    try:
        os.mkdir(os.fsencode(vault) + b"/" + name)
    except OSError as error:
        pytest.skip(f"this filesystem cannot hold a name that is not UTF-8: {error}")
    with open(os.fsencode(vault) + b"/" + name + b"/page.md", "w", encoding="utf-8") as handle:
        handle.write(page_content("odd", "page"))
    return os.fsdecode(name)
