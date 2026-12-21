"""The catalog's one-writer guard: is a folder a catalog, and refuse every operation but its build.

Resolution declines the catalog by its name; this is the second line, for a write given a folder.
It reads the root alone, never git or the configuration, so ``VaultTransaction`` can call it before
it looks at anything else. Presence is what counts: whatever stands at the stamp's path (an empty
file, a folder, a link, even a dangling one) makes the folder a catalog.
"""

from __future__ import annotations

import os
from pathlib import PurePath

from knotica.core.catalog.stamp import STAMP_PATH
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.operation_classes import TransactionOperation

_FIX = (
    "Write in a knowledge vault (vault action=list names them), or refresh the catalog with"
    " vault action=catalog_build mode=apply."
)


def is_catalog_root(root: str | PurePath) -> bool:
    """Whether anything stands at the stamp's path under ``root``."""
    return os.path.lexists(os.path.join(root, STAMP_PATH))


def refuse_unless_build(root: str | PurePath, operation: TransactionOperation) -> None:
    """Refuse ``operation`` on a catalog's root unless it is the build; admit anything elsewhere."""
    if operation is TransactionOperation.CATALOG_BUILD or not is_catalog_root(root):
        return
    raise KnoticaError(
        ErrorCode.INVALID_ARGUMENT,
        f"{operation.subject_op} failed because {root} is the catalog, which only its build writes.",
        fix=_FIX,
    )
