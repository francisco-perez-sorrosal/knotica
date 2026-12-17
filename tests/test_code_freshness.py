"""The code's fingerprint and the monitor that decides when a changed one ends a process.

The monitor is the six-row machine of the design: one changed reading is a doubt, the same
changed reading twice in a row is the end, a failed reading changes nothing. Fingerprints
here are real ones of a small package in ``tmp_path``, or plain labels for the machine.
"""

import os
from pathlib import Path

import pytest

from knotica.core import code_freshness
from knotica.core.code_freshness import (
    CODE_CHANGED_EXIT_STATUS,
    CodeChanged,
    CodeFingerprint,
    CodeWatch,
    Continue,
    FreshnessMonitor,
    fingerprint_of,
)

START = CodeFingerprint("start")
F = CodeFingerprint("f")
G = CodeFingerprint("g")


def _package(root: Path) -> Path:
    package = root / "pkg"
    (package / "sub").mkdir(parents=True)
    (package / "__init__.py").write_text("")
    (package / "sub" / "mod.py").write_text("x = 1\n")
    return package


def _fingerprint(package: Path) -> CodeFingerprint:
    fingerprint = fingerprint_of(package)
    assert fingerprint is not None
    return fingerprint


def test_the_exit_status_is_75() -> None:
    assert CODE_CHANGED_EXIT_STATUS == 75


def test_an_unchanged_tree_reads_the_same_twice(tmp_path: Path) -> None:
    package = _package(tmp_path)
    assert _fingerprint(package) == _fingerprint(package)


def test_a_fingerprint_is_a_sha256_hex_digest(tmp_path: Path) -> None:
    digest = _fingerprint(_package(tmp_path))
    assert len(digest) == 64
    int(digest, 16)


@pytest.mark.parametrize("relative", ["__init__.py", "sub/mod.py"])
def test_a_touched_file_changes_the_fingerprint(tmp_path: Path, relative: str) -> None:
    package = _package(tmp_path)
    before = _fingerprint(package)
    target = package / relative
    stat = target.stat()
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
    assert _fingerprint(package) != before


def test_a_file_that_grows_changes_the_fingerprint(tmp_path: Path) -> None:
    package = _package(tmp_path)
    before = _fingerprint(package)
    target = package / "sub" / "mod.py"
    stat = target.stat()
    target.write_text("x = 1\ny = 2\n")
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert _fingerprint(package) != before


def test_an_added_or_removed_module_changes_the_fingerprint(tmp_path: Path) -> None:
    package = _package(tmp_path)
    before = _fingerprint(package)
    added = package / "sub" / "new.py"
    added.write_text("")
    with_new = _fingerprint(package)
    added.unlink()
    assert with_new != before
    assert _fingerprint(package) == before


def test_a_renamed_module_changes_the_fingerprint(tmp_path: Path) -> None:
    package = _package(tmp_path)
    before = _fingerprint(package)
    (package / "sub" / "mod.py").rename(package / "sub" / "other.py")
    assert _fingerprint(package) != before


def test_files_that_are_not_source_and_the_bytecode_cache_are_not_read(tmp_path: Path) -> None:
    package = _package(tmp_path)
    before = _fingerprint(package)
    (package / "notes.txt").write_text("not source")
    (package / "__pycache__").mkdir()
    (package / "__pycache__" / "mod.cpython-312.py").write_text("cached")
    (package / "sub" / "__pycache__").mkdir()
    (package / "sub" / "__pycache__" / "mod.py").write_text("cached")
    assert _fingerprint(package) == before


def test_the_same_tree_under_another_root_reads_the_same(tmp_path: Path) -> None:
    first = _package(tmp_path / "one")
    second = _package(tmp_path / "two")
    for relative in ("__init__.py", "sub/mod.py"):
        stat = (first / relative).stat()
        os.utime(second / relative, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert _fingerprint(first) == _fingerprint(second)


def test_a_directory_that_is_not_there_has_no_fingerprint(tmp_path: Path) -> None:
    assert fingerprint_of(tmp_path / "absent") is None


def test_a_file_that_cannot_be_read_gives_no_fingerprint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    package = _package(tmp_path)
    real_stat = Path.stat

    def failing_stat(self: Path, **kwargs: object) -> os.stat_result:
        if self.name == "mod.py":
            raise PermissionError(13, "denied")
        return real_stat(self, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "stat", failing_stat)
    assert fingerprint_of(package) is None


def test_the_package_directory_is_the_one_knotica_was_imported_from() -> None:
    import knotica

    assert knotica.__file__ is not None
    assert Path(knotica.__file__).parent == code_freshness.PACKAGE_DIR
    assert _fingerprint(code_freshness.PACKAGE_DIR)


# The machine's six rows ----------------------------------------------------------------


def test_row_current_and_the_same_as_start_stays_current() -> None:
    monitor = FreshnessMonitor(START)
    assert monitor.probe(START) == Continue()
    assert monitor.probe(START) == Continue()
    assert monitor.probe(F) == Continue()  # still a doubt only: no state leaked from above


def test_row_current_and_a_different_one_is_pending() -> None:
    assert FreshnessMonitor(START).probe(F) == Continue()


def test_row_pending_and_the_same_again_ends_naming_both() -> None:
    monitor = FreshnessMonitor(START)
    monitor.probe(F)
    assert monitor.probe(F) == CodeChanged(start=START, now=F)


def test_row_pending_and_another_changed_one_is_pending_on_the_new_one() -> None:
    monitor = FreshnessMonitor(START)
    monitor.probe(F)
    assert monitor.probe(G) == Continue()
    assert monitor.probe(G) == CodeChanged(start=START, now=G)


def test_row_pending_and_the_start_again_is_current() -> None:
    monitor = FreshnessMonitor(START)
    monitor.probe(F)
    assert monitor.probe(START) == Continue()
    assert monitor.probe(F) == Continue()  # a fresh doubt: the earlier f is forgotten


def test_row_a_failed_probe_changes_nothing_from_current() -> None:
    monitor = FreshnessMonitor(START)
    assert monitor.probe(None) == Continue()
    assert monitor.probe(F) == Continue()


def test_row_a_failed_probe_changes_nothing_from_pending() -> None:
    monitor = FreshnessMonitor(START)
    monitor.probe(F)
    assert monitor.probe(None) == Continue()
    assert monitor.probe(F) == CodeChanged(start=START, now=F)


@pytest.mark.parametrize(
    "readings",
    [
        [START, START, START, START],
        [F, G, F, G],
        [F, START, F, START],
        [F, None, START, F],
        [None, None, None],
    ],
)
def test_readings_that_never_repeat_a_changed_one_back_to_back_never_end(
    readings: list[CodeFingerprint | None],
) -> None:
    monitor = FreshnessMonitor(START)
    assert [monitor.probe(reading) for reading in readings] == [Continue()] * len(readings)


def test_a_probe_after_the_end_still_answers_the_end() -> None:
    monitor = FreshnessMonitor(START)
    monitor.probe(F)
    monitor.probe(F)
    assert monitor.probe(F) == CodeChanged(start=START, now=F)


# The watch of one process ---------------------------------------------------------------


def test_a_watch_answers_the_change_only_when_the_same_changed_reading_comes_twice() -> None:
    watch = CodeWatch(START)
    assert watch.probe(F) is None
    assert watch.probe(F) == CodeChanged(start=START, now=F)


def test_a_watch_started_without_a_reading_judges_nothing_until_it_has_one() -> None:
    watch = CodeWatch(None)
    assert watch.probe(None) is None
    assert watch.probe(START) is None, "the first reading that succeeds becomes the start"
    assert watch.probe(F) is None
    assert watch.probe(F) == CodeChanged(start=START, now=F)
