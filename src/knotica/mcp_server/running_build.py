"""What a running server says about its own build.

A server keeps the code it loaded when its process started. A checkout that
moves on, or an upgrade in place, changes what is installed and leaves the
running server as it was. So both facts are taken once, when this module is
first imported: the version the installation named then, and the time. Reading
the installed version again at each call would name what is installed now, not
what runs.

The two facts go out in the handshake (the version) and in ``vault
action=status`` (both), where a reader compares them with the release or the
merge they expect.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from typing import Final

__all__ = ["RUNNING_BUILD", "UNKNOWN_VERSION", "RunningBuild"]

_DISTRIBUTION: Final = "knotica"
#: What a package with no installed metadata (a bare source tree) reports.
UNKNOWN_VERSION: Final = "unknown"


@dataclass(frozen=True)
class RunningBuild:
    """The build one server process holds, fixed for the life of that process."""

    version: str
    #: ISO 8601, UTC, to the second.
    started_at: str

    def as_payload(self) -> dict[str, str]:
        return {"version": self.version, "started_at": self.started_at}


def _installed_version() -> str:
    try:
        return version(_DISTRIBUTION)
    except PackageNotFoundError:
        return UNKNOWN_VERSION


def _now_utc() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


RUNNING_BUILD: Final = RunningBuild(version=_installed_version(), started_at=_now_utc())
