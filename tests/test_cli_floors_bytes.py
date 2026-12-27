"""``knotica improve floors replay``: one history prints one set of bytes, on every machine.

Each case builds a real repository and runs the command through the command line's entry
function. What differs between machines (the locale's encoding, the time zone, the dates a
commit may carry) is put in place around the call. One floor is stood in by one that fails a
page saying ``BAD``, so that a verdict is printed in full.
"""

from __future__ import annotations

import io
import json
import re
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from knotica.cli import floors as floors_cli
from knotica.cli import main
from knotica.core.floors import judge as judging
from knotica.core.floors.change import Change, Text
from knotica.core.floors.verdict import Finding, Floor, FloorResult, Outcome
from knotica.core.vcs import VaultVcs
from support.vault import run_git

TOPIC, VAULT = "memory-core", "scratch"
PAGE = f"{TOPIC}/page.md"
DATED = "2026-03-02T09:12:44+00:00"


def _fails_a_page_that_says_bad(change: Change) -> FloorResult:
    pages = [page for page in change.after.pages(change.topic) if page in change.touched_paths]
    findings = []
    for page in pages:
        text = change.after.read(page)
        if isinstance(text, Text) and "BAD" in text.raw:
            findings.append(Finding(Outcome.FAILED, page, "a claim", "It cites no source."))
    return FloorResult(examined=len(pages), findings=tuple(findings))


@pytest.fixture(autouse=True)
def _floors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(judging.FLOOR_CHECKS, Floor.TRACEABILITY, _fails_a_page_that_says_bad)
    for floor in (Floor.QUOTATIONS, Floor.STRUCTURE, Floor.SOURCE_PRESERVATION):
        monkeypatch.setitem(judging.FLOOR_CHECKS, floor, lambda _change: FloorResult(examined=0))


@pytest.fixture
def vault(isolated_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A scratch vault of one commit, configured as the default."""
    root = tmp_path / "vault"
    root.mkdir()
    run_git(root, "init", "-q", "-b", "main")
    run_git(root, "config", "user.name", "Tester")
    run_git(root, "config", "user.email", "tester@example.invalid")
    config = tmp_path / "config.toml"
    config.write_text(
        f'schema_version = 1\ndefault_vault = "{VAULT}"\n\n[vaults.{VAULT}]\npath = "{root}"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("KNOTICA_CONFIG", str(config))
    commit(root, {"SCHEMA.md": "# Schema\n", PAGE: "# Page\n"}, "The first")
    return root


def commit(vault: Path, files: dict[str, str], subject: str, date: str = DATED) -> None:
    """One commit dated ``date`` that writes ``files``."""
    for name, content in files.items():
        path = vault / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    run_git(vault, "add", "-A")
    with pytest.MonkeyPatch.context() as dated:
        for variable in ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE"):
            dated.setenv(variable, date)
        run_git(vault, "commit", "-q", "-m", subject)


def written(monkeypatch: pytest.MonkeyPatch, *argv: str, encoding: str = "utf-8") -> bytes:
    """What the replay writes on a standard output that the locale opened with ``encoding``."""
    buffer = io.BytesIO()
    stream = io.TextIOWrapper(buffer, encoding=encoding)
    with monkeypatch.context() as patched:
        patched.setattr(sys, "stdout", stream)
        assert main(["improve", "floors", "replay", *argv]) == 0
        stream.flush()
    return buffer.getvalue()


@pytest.mark.parametrize("form", [(), ("--json",)], ids=["text", "json"])
@pytest.mark.parametrize(
    ("encoding", "subject"),
    [("latin-1", "café"), ("latin-1", "done ✓"), ("ascii", "café")],
)
def test_the_output_is_utf_8_whatever_the_locales_encoding(
    vault: Path,
    monkeypatch: pytest.MonkeyPatch,
    encoding: str,
    subject: str,
    form: tuple[str, ...],
) -> None:
    commit(vault, {PAGE: "BAD\n"}, subject)

    output = written(monkeypatch, *form, encoding=encoding)

    assert output == written(monkeypatch, *form)
    assert subject.encode("utf-8") in output


@pytest.mark.parametrize("form", [(), ("--json",)], ids=["text", "json"])
def test_a_seed_is_the_bytes_typed_however_the_locale_decodes_them(
    vault: Path, monkeypatch: pytest.MonkeyPatch, form: tuple[str, ...]
) -> None:
    for number in range(6):
        commit(vault, {PAGE: f"BAD {number}\n"}, f"change {number}")
    under_utf_8 = written(monkeypatch, "--seed", "é", *form)

    # A Latin-1 locale decodes each typed byte as a character, and encodes it back to the byte.
    monkeypatch.setattr(floors_cli, "fsencode", lambda text: text.encode("latin-1"), raising=False)
    as_latin_1_gives_it = "é".encode().decode("latin-1")

    assert written(monkeypatch, "--seed", as_latin_1_gives_it, *form) == under_utf_8


@pytest.mark.parametrize(
    ("seconds", "shown"),
    [
        (253_402_300_799, "9999-12-31T23:59:59Z"),
        (253_402_300_800, "+10000-01-01T00:00:00Z"),
        (99_999_999_999_999_999, "+3168875820-09-06T09:46:39Z"),
    ],
)
def test_a_commit_dated_past_the_calendar_of_the_clock_is_replayed_with_its_date(
    vault: Path, monkeypatch: pytest.MonkeyPatch, seconds: int, shown: str
) -> None:
    commit(vault, {PAGE: "BAD\n"}, "far ahead", date=f"@{seconds} +0000")

    (topic,) = json.loads(written(monkeypatch, "--json"))["topics"]

    assert topic["verdicts"][0]["committed_at"] == shown
    assert f"    {shown}  far ahead\n".encode() in written(monkeypatch)


def test_a_commit_with_no_date_git_can_read_is_shown_without_one(
    vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commit(vault, {PAGE: "BAD\n"}, "undated")
    vcs = VaultVcs(vault)
    stored = vcs._run_bytes(["cat-file", "commit", "HEAD"])
    broken = re.sub(rb"(\ncommitter [^\n]*>)[^\n]*", rb"\1", stored)
    store = ["hash-object", "-t", "commit", "-w", "--stdin", "--literally"]
    commit_id = vcs._run_bytes(store, broken).decode().strip()
    run_git(vault, "update-ref", "refs/heads/main", commit_id)

    (topic,) = json.loads(written(monkeypatch, "--json"))["topics"]
    text = written(monkeypatch).decode()

    (verdict,) = topic["verdicts"]
    assert (verdict["outcome"], verdict["committed_at"]) == ("doubtful", None)
    assert f"  {TOPIC}.{commit_id[:12]}  " in text and "no committer date git can read" in text


@pytest.fixture
def far_from_utc(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The process's local time, fourteen hours ahead of UTC."""
    monkeypatch.setenv("TZ", "XXX-14")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def test_a_date_is_given_in_utc_wherever_the_replay_runs(
    vault: Path, far_from_utc: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    commit(vault, {PAGE: "BAD\n"}, "dated")

    (topic,) = json.loads(written(monkeypatch, "--json"))["topics"]

    assert topic["verdicts"][0]["committed_at"] == "2026-03-02T09:12:44Z"


def test_the_topics_come_in_the_order_of_their_names(
    vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    others = ["tides", "ants", "quartz", "bees", "zinc", "oaks", "kelp", "iron"]
    commit(vault, {f"{name}/page.md": "a page\n" for name in others}, "eight topics")

    topics = json.loads(written(monkeypatch, "--json"))["topics"]

    assert [topic["topic"] for topic in topics] == sorted([TOPIC, *others])


def test_a_topic_named_on_the_lane_is_the_one_replayed(
    vault: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    commit(vault, {"tides/tide.md": "a tide\n"}, "a second topic")

    assert main(["improve", "--topic", "tides", "floors", "replay", "--json"]) == 0

    topics = json.loads(capsys.readouterr().out)["topics"]
    assert [topic["topic"] for topic in topics] == ["tides"]
