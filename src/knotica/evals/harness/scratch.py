"""The evaluation's one door to the operating system's temp directory.

Every scratch directory the evaluation makes, and the root of its on-disk judge cache, is
named here, so the facility some platforms lack is used by this module alone (the portability
ratchet holds each module's use of it to a frozen set). Each caller keeps its own prefix,
lifetime and clean-up: this module only makes the directory, or names the path.

The temp directory's default parent is read when a directory is made or a root is named,
never at import: the test suite redirects ``tempfile.tempdir`` for a session and for single
tests, and each redirection must be honoured.
"""

import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


def new_scratch_directory(prefix: str) -> Path:
    """A fresh directory under the temp directory that the caller removes when it chooses."""
    return Path(tempfile.mkdtemp(prefix=prefix))


@contextmanager
def scratch_directory(prefix: str) -> Iterator[Path]:
    """A fresh directory under the temp directory, removed on every exit of the block."""
    with tempfile.TemporaryDirectory(prefix=prefix) as made:
        yield Path(made)


def temp_storage_root(*parts: str) -> Path:
    """A path under the temp directory, named and not created (a cache makes its own)."""
    return Path(tempfile.gettempdir()).joinpath(*parts)
