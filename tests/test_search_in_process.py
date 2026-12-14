"""The search engine that runs inside the calling process, and nothing else.

Ripgrep is a child process whose command line carries the query's terms, where any
other process on the machine can read them. A caller that must not let a question out
asks the backend for ``in_process=True``: the files are walked and read by this
process, no child is started, and the results are the ones ripgrep's candidate
selection would have given, ranked by the same shared pass.

Three things are held here:

* **Today's behaviour is pinned first**: the default backend still picks ripgrep when it
  is on the path and starts it (the tests that need ripgrep skip without it, as the
  search tests do).
* **The two engines agree** on a small fixture tree: terms with characters that are
  special to a regular expression, a file that is not UTF-8, a file with a NUL byte, a
  file under a symbolic link, a hidden file, a file in UTF-16, ties and their order.
* **No child is started** while the engine searches, and no argument of any start holds a
  word of the query. The spy is the one the canary's look tests reuse.
"""

import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from knotica.search import RipgrepBackend, SearchPage

RG_AVAILABLE = shutil.which("rg") is not None
needs_ripgrep = pytest.mark.skipif(not RG_AVAILABLE, reason="ripgrep is not on PATH")

#: The word most of the fixture's files hold, so one query ranks them all.
COMMON = "zebra"
#: A page is clamped to fifty; the fixture holds fewer files than that.
_ONE_PAGE = 50
#: ripgrep reads a file in blocks of this size and gives up on a file it finds a NUL in
#: the first one; past it, it searches the lines before the one holding the NUL.
_RG_BLOCK = 64 * 1024
_FILLER_LINE = b"filler line\n"


# --------------------------------------------------------------------------------------
# The spy: every way this process can start a child
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Start:
    """One child start seen: the point it came through and the program's file name."""

    point: str
    program: str
    arguments: str = field(repr=False)


@dataclass
class SpawnLog:
    """What a spy saw. It never prints an argument: a failure shows counts and names only."""

    starts: list[Start] = field(default_factory=list)

    def programs(self) -> set[str]:
        return {start.program for start in self.starts if start.program}

    def points(self) -> set[str]:
        return {start.point for start in self.starts}

    def holds(self, word: str) -> bool:
        """Whether any argument (and environment) of any start holds ``word``, in any case."""
        return any(word.lower() in start.arguments.lower() for start in self.starts)


def _program_of(arguments: tuple[Any, ...], keywords: dict[str, Any]) -> str:
    command = arguments[0] if arguments else keywords.get("args", keywords.get("path", ""))
    if isinstance(command, (list, tuple)):
        command = command[0] if command else ""
    if isinstance(command, bytes):
        command = os.fsdecode(command)
    return Path(str(command).split(" ", 1)[0]).name


def _watch(
    monkeypatch: pytest.MonkeyPatch, log: SpawnLog, owner: Any, name: str, label: str
) -> None:
    original = getattr(owner, name, None)
    if original is None:
        return

    def spy(*arguments: Any, **keywords: Any) -> Any:
        # A method is called with its instance first; the command follows it.
        shown = arguments[1:] if label == "subprocess.Popen" else arguments
        log.starts.append(Start(label, _program_of(shown, keywords), repr((shown, keywords))))
        return original(*arguments, **keywords)

    monkeypatch.setattr(owner, name, spy)


def _watch_every_start(monkeypatch: pytest.MonkeyPatch, log: SpawnLog) -> None:
    import asyncio
    import multiprocessing
    import _posixsubprocess

    _watch(monkeypatch, log, subprocess.Popen, "__init__", "subprocess.Popen")
    _watch(monkeypatch, log, _posixsubprocess, "fork_exec", "_posixsubprocess.fork_exec")
    _watch(monkeypatch, log, subprocess, "_fork_exec", "subprocess._fork_exec")
    for name in (
        "system", "fork", "forkpty", "posix_spawn", "posix_spawnp", "execv", "execve", "execvp",
        "execvpe", "spawnv", "spawnve", "spawnvp", "spawnvpe",
    ):  # fmt: skip
        _watch(monkeypatch, log, os, name, f"os.{name}")
    for name in ("create_subprocess_exec", "create_subprocess_shell"):
        _watch(monkeypatch, log, asyncio, name, f"asyncio.{name}")
        _watch(monkeypatch, log, asyncio.subprocess, name, f"asyncio.subprocess.{name}")
    _watch(monkeypatch, log, multiprocessing.Process, "start", "multiprocessing.Process.start")


@pytest.fixture
def watched_spawns(monkeypatch: pytest.MonkeyPatch) -> SpawnLog:
    """A spy on every way a child process can be started; each start is recorded and let through."""
    log = SpawnLog()
    _watch_every_start(monkeypatch, log)
    return log


# --------------------------------------------------------------------------------------
# The fixture tree
# --------------------------------------------------------------------------------------

_SPECIAL = "Price (usd) [a+b]* is $5 ^x \\d+ . ? | ok\nsecond line zebra\n"


def _write(root: Path, rel: str, content: str | bytes) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, str):
        path.write_text(content, encoding="utf-8")
    else:
        path.write_bytes(content)


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """A small vault of invented pages with every kind of file the engines could disagree on."""
    root = tmp_path / "vault"
    _write(root, "demo/alpha.md", _SPECIAL)
    _write(root, "demo/Beta.md", "ZEBRA ZEBRA crossing the road\n")
    _write(root, "demo/sub/gamma.md", "a zebra in a subfolder\n")
    _write(root, "demo/tie-one.md", "tiebreak zebra\n")
    _write(root, "demo/tie-two.md", "tiebreak zebra\n")
    _write(root, "demo/accents.md", "ÉCOLE du zebra\n")
    _write(root, "demo/latin.md", b"caf\xe9 zebra\n")
    _write(root, "demo/nul-early.md", b"zebra\n\x00 junk\n")
    _write(root, "demo/nul-late.md", b"zebra\n" + _FILLER_LINE * (2 * _RG_BLOCK // 12) + b"\x00\n")
    _write(root, "demo/after-nul.md", _FILLER_LINE * (2 * _RG_BLOCK // 12) + b"\x00\nzebra\n")
    _write(root, "demo/utf16.md", "zebra\n".encode("utf-16"))
    _write(root, "demo/plain.txt", "zebra\n")
    _write(root, "demo/.hidden.md", "zebra\n")
    _write(root, ".knotica/prompts/hidden-folder.md", "zebra\n")
    _write(root, "sources/demo/paper.md", "A stored source on the zebra.\n")
    (root / "demo" / "link.md").symlink_to("alpha.md")
    return root


def _paths(page: SearchPage) -> list[str]:
    return [result.path for result in page.results]


def _in_process(root: Path) -> RipgrepBackend:
    return RipgrepBackend(root, in_process=True)


# --------------------------------------------------------------------------------------
# Today's behaviour, pinned
# --------------------------------------------------------------------------------------


def test_the_default_backend_still_picks_ripgrep_when_it_is_installed(tree: Path) -> None:
    assert RipgrepBackend(tree)._rg_path == shutil.which("rg")


@needs_ripgrep
def test_the_default_backend_starts_ripgrep_with_the_terms_on_its_command_line(
    tree: Path, watched_spawns: SpawnLog
) -> None:
    RipgrepBackend(tree).search("marker-word-one marker-word-two")

    assert "rg" in watched_spawns.programs()
    assert watched_spawns.holds("marker-word-one")


def test_the_in_process_backend_never_looks_for_ripgrep(tree: Path) -> None:
    assert _in_process(tree)._rg_path is None


# --------------------------------------------------------------------------------------
# No child process, no word of the query on any command line
# --------------------------------------------------------------------------------------


def test_an_in_process_search_starts_no_child_process_at_all(
    tree: Path, watched_spawns: SpawnLog
) -> None:
    page = _in_process(tree).search(f"{COMMON} invented-marker-word", limit=_ONE_PAGE)

    assert page.total_count > 0
    assert watched_spawns.starts == []


@needs_ripgrep
def test_the_spy_would_have_seen_the_word_had_the_other_engine_run(
    tree: Path, watched_spawns: SpawnLog
) -> None:
    RipgrepBackend(tree).search("invented-marker-word")

    assert watched_spawns.holds("invented-marker-word")


# --------------------------------------------------------------------------------------
# What the in-process engine searches (no ripgrep needed)
# --------------------------------------------------------------------------------------


def test_the_in_process_engine_searches_what_ripgrep_would_and_nothing_it_would_skip(
    tree: Path,
) -> None:
    found = set(_paths(_in_process(tree).search(COMMON, limit=_ONE_PAGE)))

    assert found == {
        "demo/alpha.md",
        "demo/Beta.md",
        "demo/sub/gamma.md",
        "demo/tie-one.md",
        "demo/tie-two.md",
        "demo/accents.md",
        "demo/latin.md",
        "demo/nul-late.md",
        "sources/demo/paper.md",
    }


def test_ties_come_in_path_order(tree: Path) -> None:
    paths = _paths(_in_process(tree).search("tiebreak", limit=_ONE_PAGE))

    assert paths == ["demo/tie-one.md", "demo/tie-two.md"]


def test_an_empty_query_finds_nothing_and_reads_nothing(tree: Path) -> None:
    assert _in_process(tree).search("   ", limit=_ONE_PAGE).results == ()


# --------------------------------------------------------------------------------------
# The two engines agree
# --------------------------------------------------------------------------------------

QUERIES = [
    pytest.param(COMMON, id="plain"),
    pytest.param("ZEBRA crossing", id="mixed-case-two-terms"),
    pytest.param("(usd) [a+b]*", id="brackets-and-star"),
    pytest.param("$5 ^x", id="dollar-and-caret"),
    pytest.param("\\d+", id="a-class-escape"),
    pytest.param(".", id="a-dot"),
    pytest.param("?", id="a-question-mark"),
    pytest.param("|", id="a-bar"),
    pytest.param("(", id="an-unclosed-group"),
    pytest.param("-zebra", id="a-term-that-looks-like-a-flag"),
    pytest.param("école", id="accent-folded"),
    pytest.param("caf zebra", id="around-a-byte-that-is-not-utf-8"),
    pytest.param("tiebreak", id="ties"),
    pytest.param("nothing-here-at-all", id="no-match"),
]


@needs_ripgrep
@pytest.mark.parametrize("query", QUERIES)
def test_both_engines_return_the_same_page_for_the_same_query(tree: Path, query: str) -> None:
    ripgrep = RipgrepBackend(tree)
    assert ripgrep._rg_path is not None, "the comparison would be vacuous"

    expected = ripgrep.search(query, limit=_ONE_PAGE).render()
    actual = _in_process(tree).search(query, limit=_ONE_PAGE).render()

    assert actual == expected


@needs_ripgrep
def test_both_engines_agree_inside_a_topic_too(tree: Path) -> None:
    expected = RipgrepBackend(tree).search(COMMON, topic="demo", limit=_ONE_PAGE).render()
    actual = _in_process(tree).search(COMMON, topic="demo", limit=_ONE_PAGE).render()

    assert actual == expected


@needs_ripgrep
def test_both_engines_leave_out_the_same_files_they_cannot_read_as_text(tree: Path) -> None:
    for left_out in ("demo/nul-early.md", "demo/after-nul.md", "demo/link.md", "demo/utf16.md"):
        assert left_out not in _paths(RipgrepBackend(tree).search(COMMON, limit=_ONE_PAGE))
        assert left_out not in _paths(_in_process(tree).search(COMMON, limit=_ONE_PAGE))
