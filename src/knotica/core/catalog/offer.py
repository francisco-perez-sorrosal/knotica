"""The offer a build or a check answers when no catalog is registered, and its one renderer.

The proposal is a pure function of the configured vaults: a name no entry holds and a folder
beside a vault the person already keeps. It is never derived from the home directory, so the
offer names a place the person has already chosen to put vaults. ``offer_payload`` is the only
place the offer's words are written, so the build and the check answer word for word alike.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import count
from pathlib import Path

from knotica.core.config import ConfiguredVault, ConfiguredVaults

DEFAULT_CATALOG_NAME = "knotica-catalog"

OFFER_QUESTION = "This machine has no catalog. Create one?"
OFFER_NOTE = "Creating the catalog is a person's act: ask the person, and create only on their yes."
_CREATE_CALL = "vault action=catalog_create name={name} path={path} mode=dry-run"


@dataclass(frozen=True, slots=True)
class CatalogOffer:
    """The name and the folder proposed for the catalog the person is asked to create."""

    name: str
    path: Path


def propose_offer(configured: ConfiguredVaults) -> CatalogOffer | None:
    """The proposal for ``configured``, or ``None`` when no vault has a folder to sit beside."""
    beside = _vault_to_sit_beside(configured)
    if beside is None or beside.root is None:
        return None
    name = _first_free_name(configured)
    return CatalogOffer(name, beside.root.parent / name)


def offer_payload(offer: CatalogOffer) -> dict[str, object]:
    """The offer as the build and the check answer it."""
    return {
        "question": OFFER_QUESTION,
        "needs": ["name", "path"],
        "proposed": {"name": offer.name, "path": str(offer.path)},
        "call": _CREATE_CALL.format(name=offer.name, path=offer.path),
        "note": OFFER_NOTE,
    }


def _vault_to_sit_beside(configured: ConfiguredVaults) -> ConfiguredVault | None:
    """The default vault if it has a folder, else the first knowledge vault in name order that has."""
    with_a_folder = [entry for entry in configured.knowledge if entry.root is not None]
    default = next((e for e in with_a_folder if e.name == configured.default_name), None)
    return default or next(iter(with_a_folder), None)


def _first_free_name(configured: ConfiguredVaults) -> str:
    """``knotica-catalog``, else the first ``-2``, ``-3`` and so on no entry holds in any case.

    Two names that differ only in case make the build refuse, so a name held in another case
    counts as taken.
    """
    held = {entry.name.casefold() for entry in configured.entries}
    held.add(configured.catalog_name.casefold())
    candidates = (
        DEFAULT_CATALOG_NAME if n == 1 else f"{DEFAULT_CATALOG_NAME}-{n}" for n in count(1)
    )
    return next(name for name in candidates if name.casefold() not in held)
