"""``LocalFSStore.read_text_as_stored``: a file's text with every line ending as it was stored.

``read_text`` reads ``\\r\\n`` and ``\\r`` as ``\\n``, as Python's text mode does. A writer that
reads a file and writes it back whole needs the bytes as they are, or its write changes the parts
it means to keep. These tests pin both reads side by side, and the errors they share.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from knotica.store import LocalFSStore

MIXED = b"first\r\nsecond\rthird\nlast"


def _vault_with(tmp_path: Path, name: str, content: bytes) -> LocalFSStore:
    (tmp_path / name).write_bytes(content)
    return LocalFSStore(tmp_path)


def test_read_text_reads_every_line_ending_as_a_newline(tmp_path: Path) -> None:
    store = _vault_with(tmp_path, "note.md", MIXED)

    assert store.read_text("note.md") == "first\nsecond\nthird\nlast"


def test_a_read_as_stored_keeps_every_line_ending(tmp_path: Path) -> None:
    store = _vault_with(tmp_path, "note.md", MIXED)

    assert store.read_text_as_stored("note.md") == MIXED.decode("utf-8")


def test_a_read_as_stored_of_a_missing_file_raises_file_not_found(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        LocalFSStore(tmp_path).read_text_as_stored("absent.md")


def test_a_read_as_stored_of_bytes_that_are_not_utf8_raises_a_decode_error(
    tmp_path: Path,
) -> None:
    store = _vault_with(tmp_path, "note.md", b"\xff\xfe not text")

    with pytest.raises(UnicodeDecodeError):
        store.read_text_as_stored("note.md")


def test_a_read_as_stored_of_a_named_pipe_raises_without_opening_it(tmp_path: Path) -> None:
    os.mkfifo(tmp_path / "pipe.md")

    with pytest.raises(OSError, match="not a regular file"):
        LocalFSStore(tmp_path).read_text_as_stored("pipe.md")
