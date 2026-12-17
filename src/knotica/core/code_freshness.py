"""Has the code on disk changed under a running process? A fingerprint and a monitor.

A long-lived process (the loop daemon, the watcher) runs the code it imported at start. When
the source underneath it changes, the process must end and be started again, or it keeps
writing with a build the vault may no longer accept. :func:`fingerprint_of` reads the
package's source cheaply (path, size and modification time of each ``.py`` file, never its
bytes); :class:`FreshnessMonitor` turns a stream of readings, one per cycle, into "go on" or
"end".

The monitor ends a process only when the same changed fingerprint is read at the top of two
cycles in a row: one changed reading may be an edit still being written, two equal ones are
a settled change. A reading that failed decides nothing. The caller takes its first
fingerprint before any lazy import and probes only between cycles, never inside a tick, so
an end never interrupts a write; it exits with :data:`CODE_CHANGED_EXIT_STATUS` and lets its
supervisor start it again (this module never replaces the process itself).
"""

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import NewType

__all__ = [
    "CODE_CHANGED_EXIT_STATUS",
    "PACKAGE_DIR",
    "CodeChanged",
    "CodeFingerprint",
    "CodeWatch",
    "Continue",
    "FreshnessMonitor",
    "fingerprint_of",
]

# Non-zero, so systemd's ``Restart=on-failure`` restarts it as installed; launchd's
# ``KeepAlive`` restarts any exit. ``EX_TEMPFAIL`` of sysexits.h: try again.
CODE_CHANGED_EXIT_STATUS = 75

# The directory ``knotica`` was imported from: this file sits at ``<package>/core/``.
PACKAGE_DIR = Path(__file__).parent.parent

_SOURCE_SUFFIX = ".py"
_BYTECODE_CACHE = "__pycache__"

CodeFingerprint = NewType("CodeFingerprint", str)


@dataclass(frozen=True)
class Continue:
    """The monitor's answer when the process may go on."""


@dataclass(frozen=True)
class CodeChanged:
    """The monitor's answer when the process must end: both fingerprints, for the log."""

    start: CodeFingerprint
    now: CodeFingerprint


def fingerprint_of(package_dir: Path) -> CodeFingerprint | None:
    """SHA-256 of the sorted ``(relative path, size, mtime_ns)`` of every source file below.

    ``None`` when the tree cannot be read (the directory is gone, a file vanished mid-walk,
    permission denied): a reading that failed is never a reading that differs.
    """
    if not package_dir.is_dir():
        return None
    try:
        entries = sorted(
            (path.relative_to(package_dir).as_posix(), path.stat())
            for path in package_dir.rglob(f"*{_SOURCE_SUFFIX}")
            if _BYTECODE_CACHE not in path.relative_to(package_dir).parts
        )
    except OSError:
        return None
    digest = hashlib.sha256()
    for relative, stat in entries:
        digest.update(f"{relative}\0{stat.st_size}\0{stat.st_mtime_ns}\n".encode())
    return CodeFingerprint(digest.hexdigest())


class FreshnessMonitor:
    """Decides, one probe per cycle, whether the code changed and stayed changed.

    The fingerprint a process started with is ``start``. A probe is ``Current`` while it
    equals ``start``; a different one makes it pending; the same pending one again ends the
    process; a different pending one replaces it; ``start`` again clears it; a failed probe
    (``None``) leaves everything as it was. State lives in this object only, so a restart
    forgets it by design.
    """

    def __init__(self, start: CodeFingerprint) -> None:
        self._start = start
        self._pending: CodeFingerprint | None = None

    def probe(self, now: CodeFingerprint | None) -> Continue | CodeChanged:
        if now is None:
            return Continue()
        if now == self._start:
            self._pending = None
            return Continue()
        if now == self._pending:
            return CodeChanged(start=self._start, now=now)
        self._pending = now
        return Continue()


class CodeWatch:
    """The freshness monitor of one process, started on the first fingerprint it can read.

    A process whose tree could not be read at start has nothing to compare with yet: the first
    reading that succeeds becomes its start, and no cycle is judged before.
    """

    def __init__(self, start: CodeFingerprint | None) -> None:
        self._monitor = None if start is None else FreshnessMonitor(start)

    def probe(self, now: CodeFingerprint | None) -> CodeChanged | None:
        if self._monitor is None:
            self._monitor = None if now is None else FreshnessMonitor(now)
            return None
        answer = self._monitor.probe(now)
        return answer if isinstance(answer, CodeChanged) else None
