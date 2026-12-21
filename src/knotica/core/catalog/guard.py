"""The catalog's one-writer guard: is a folder a catalog, and refuse every writer but its build.

The second line after resolution, for a write given a folder. A folder is judged at the top of its
repository, found as git finds it with no git or configuration read; whatever stands at the
stamp's path there (an empty file, a folder, a link, even a dangling one) makes a catalog.
"""

from __future__ import annotations

import os
from pathlib import Path, PurePath

from knotica.core.catalog.stamp import STAMP_PATH
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.operation_classes import TransactionOperation

_FIX = (
    "Write in a knowledge vault (vault action=list names them), or refresh the catalog with"
    " vault action=catalog_build mode=apply."
)


def is_catalog_root(root: str | PurePath) -> bool:
    """Whether anything stands at the stamp's path at the top of the repository ``root`` is in."""
    return _stamped_top(root) is not None


def refuse_unless_build(root: str | PurePath, operation: TransactionOperation) -> None:
    """Refuse ``operation`` in a catalog unless it is the build; admit anything elsewhere."""
    if operation is not TransactionOperation.CATALOG_BUILD:
        _refuse_in_a_catalog(root, operation.subject_op)


def refuse_a_span(root: str | PurePath) -> None:
    """Refuse a span in a catalog: the build writes through a transaction, never a span."""
    _refuse_in_a_catalog(root, subject="Changing the vault")


def _refuse_in_a_catalog(root: str | PurePath, subject: str) -> None:
    if (top := _stamped_top(root)) is not None:
        message = f"{subject} failed because {top} is the catalog, which only its build writes."
        raise KnoticaError(ErrorCode.INVALID_ARGUMENT, message, fix=_FIX)


def _stamped_top(folder: str | PurePath) -> Path | None:
    """The nearest of ``folder`` and its parents holding ``.git`` (else ``folder``), if stamped."""
    start = Path(os.path.abspath(folder))
    top = next((d for d in (start, *start.parents) if os.path.lexists(d / ".git")), start)
    return top if os.path.lexists(top / STAMP_PATH) else None
