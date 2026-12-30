"""Which staged records of a verdict a writer left that died before its commit.

Git refuses every merge while the index holds what the last commit does not. A writer stages its
record and commits it next; killed in between, it leaves the record staged, and only a write of the
very same record would commit it. :mod:`knotica.core.transaction` asks here, under the vault's lock,
and puts each one back as the last commit holds it: the verdict can be given, or the ending
recorded, again.

Two shapes alone are a dead writer's: a record ``HEAD`` does not hold, and one that differs from
``HEAD``'s in its fate alone. In both the work tree holds what is staged. Whatever else is staged is
a person's.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from knotica.core.vault_layout import VERDICT_RECORDS_FOLDER
from knotica.core.vcs import StagedFile, VaultVcs, staged_files

__all__ = ["but_for_the_fate", "leftover_verdicts"]


def leftover_verdicts(vcs: VaultVcs) -> tuple[str, ...]:
    """The paths of the records a dead writer left staged in ``vcs``; read-only.

    One git call when no record of a verdict is staged. Raises ``GitError`` when git cannot tell.
    """
    staged = [one for one in staged_files(vcs) if _lies_among_the_verdicts(one.path)]
    # What a merge in progress staged is the merge's.
    if not staged or vcs.is_merge_in_progress():
        return ()
    contents = vcs.read_objects(
        object_id for one in staged for object_id in (one.object_id, one.held_id) if object_id
    )
    return tuple(one.path for one in staged if _is_a_dead_writers(vcs.root, one, contents))


def _lies_among_the_verdicts(path: str) -> bool:
    return path.partition("/")[2].startswith(f"{VERDICT_RECORDS_FOLDER}/")


def _is_a_dead_writers(
    root: Path, record: StagedFile, contents: Mapping[str, bytes | None]
) -> bool:
    # Read here: the module of the records imports, by way of the trial merge, the transaction.
    from knotica.core.floors.recorded import VerdictRecord, parsed_record

    staged = contents[record.object_id]
    if staged is None or _in_the_work_tree(root, record.path) != staged:
        return False
    if not isinstance(parsed_record(record.path, staged), VerdictRecord):
        return False
    if record.held_id is None:
        return True
    held = contents[record.held_id]
    return held is not None and _differ_in_the_fate_alone(staged, held)


def _in_the_work_tree(root: Path, path: str) -> bytes | None:
    """The file's bytes, or ``None`` when there is none or it is, or lies behind, a link."""
    place = root / path
    try:
        return place.read_bytes() if place.resolve() == place else None
    except OSError:
        return None


def _differ_in_the_fate_alone(staged: bytes, held: bytes) -> bool:
    try:
        one, other = json.loads(staged), json.loads(held)
    except ValueError:
        return False
    if not isinstance(other, Mapping) or one == other:  # laid out otherwise: no writer does that
        return False
    return but_for_the_fate(one) == but_for_the_fate(other)


def but_for_the_fate(stored: Mapping[str, Any]) -> dict[str, Any]:
    """A stored record without the one part of it that is ever replaced."""
    return {name: value for name, value in stored.items() if name != "fate"}
