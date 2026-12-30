"""Print the test files of one part of the suite: ``test_shard.py <part>/<parts>``.

Every ``tests/**/test_*.py`` lands in exactly one part, dealt in turn from the sorted list, so
the parts together are the suite and a new file needs no registration anywhere.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def shard(part: int, parts: int, root: Path = REPO_ROOT) -> list[str]:
    """The files of ``part`` (from 1) of ``parts``, relative to ``root``."""
    if not 1 <= part <= parts:
        raise ValueError(f"part {part} of {parts} does not exist")
    files = sorted(path.relative_to(root).as_posix() for path in root.glob("tests/**/test_*.py"))
    return files[part - 1 :: parts]


if __name__ == "__main__":
    part, _, parts = sys.argv[1].partition("/")
    print("\n".join(shard(int(part), int(parts))))
