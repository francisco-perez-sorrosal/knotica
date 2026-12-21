"""Creating the catalog: a person's act that scaffolds the folder with one commit and registers it.

Only a person creates the catalog. Any other principal is refused before anything is read,
whatever its arguments: this is the refusal where the folder and the configuration are written,
so no policy that grants ``instrument`` to another kind reaches either. A person's call is refused,
writing nothing, for a name or a folder it cannot use, a catalog already registered and a machine
with no knowledge vault; every refusal holds in both modes, so a dry run never answers what an
apply would refuse. A dry run writes nothing. An apply gathers and renders the first listing, then
makes its effects in the order the ``_apply`` list gives. It opens no transaction and runs no build
after the first commit.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from knotica.core.catalog.build import BuildMode, Gather, _buildable
from knotica.core.catalog.listing import Listing
from knotica.core.catalog.render import render
from knotica.core.config import ConfigProblem, ConfiguredVaults, _root_of, configured_vaults
from knotica.core.config_write import BARE_KEY_DESCRIPTION, is_bare_key, register_catalog
from knotica.core.errors import DEFAULT_FIX, ErrorCode, KnoticaError, NotConfiguredCause
from knotica.core.principal import Principal
from knotica.core.vault_scaffold import scaffold_catalog

_DOING = "Creating the catalog"
_PERSONS_ACT = (
    "Creating the catalog is a person's act: ask the person to run knotica vault catalog create"
    " --name NAME --path PATH."
)
_ARGUMENTS_FIX = "Pass name=<a new vault name> and path=<a folder that does not exist yet>."
_FOLDER_FIX = "Choose a folder that does not exist yet, or an empty one."


@dataclass(frozen=True)
class WouldCreate:
    """A dry run's answer: where the catalog would be made, its name, and the listing it would hold."""

    name: str
    path: Path
    listing: Listing

    @property
    def message(self) -> str:
        return (
            f"Would create the catalog at {self.path}, register it as {self.name}, and build it"
            f" once listing {len(self.listing.vaults)} knowledge vaults. Nothing was written."
        )


@dataclass(frozen=True)
class Created:
    """An apply's answer: the catalog made at ``path``, registered as ``name``, and its commit."""

    name: str
    path: Path
    commit: str
    listing: Listing


def create_catalog(
    config_path: Path,
    name: str,
    path: str | Path,
    principal: Principal,
    mode: BuildMode,
    gather: Gather,
) -> WouldCreate | Created:
    """Create the catalog at ``path`` and register it as ``name``, or answer what that would do.

    ``path`` is expanded as the configuration expands one (``$VAR`` and ``~``) and must then be
    absolute. ``gather`` lists the knowledge vaults; it is called only once every refusal of the
    arguments and the configuration has passed.

    Raises:
        KnoticaError: ``ACCESS_DENIED`` for a principal that is not a person; ``INVALID_ARGUMENT``
            for a name or a folder it cannot use, a name already configured or equal to one once
            case is folded, a catalog already registered, and a listing whose pages could not be
            files; ``NOT_CONFIGURED`` when no knowledge vault is configured.
    """
    if principal.kind != "human":
        raise KnoticaError(
            ErrorCode.ACCESS_DENIED,
            f"{_DOING} failed because a principal of kind {principal.kind} is not a person.",
            fix=_PERSONS_ACT,
        )
    folder = _folder(name, path)
    configured = _configured(config_path, name)
    _refuse_an_occupied(folder)
    listing = _buildable(gather(configured))
    if mode == "dry-run":
        return WouldCreate(name, folder, listing)
    return _apply(config_path, name, folder, principal, listing)


def _apply(
    config_path: Path, name: str, folder: Path, principal: Principal, listing: Listing
) -> Created:
    """The effects, in this order and no other:

    1. the folder and its one commit (``scaffold_catalog``: a build's commit carrying the person,
       which removes what it made when it fails, so the disk is left as it was);
    2. the registration (``register_catalog``: one atomic write of the configuration), last, so
       a failure before it leaves the configuration as it was and at most an unregistered folder,
       which the next call refuses as a folder that holds files, naming it.
    """
    commit = scaffold_catalog(folder, render(listing), principal, len(listing.vaults))
    register_catalog(config_path, name, folder)
    return Created(name, folder, commit, listing)


def _folder(name: str, path: str | Path) -> Path:
    """Refuse an argument that cannot be used, and answer the folder ``path`` names."""
    if not name:
        raise _refused("it was given no name", _ARGUMENTS_FIX)
    if not is_bare_key(name):
        raise _refused(f"{name!r} is not a vault name", f"Use only {BARE_KEY_DESCRIPTION}.")
    raw = os.fspath(path)
    if not raw:
        raise _refused("it was given no folder", _ARGUMENTS_FIX)
    folder = _root_of(raw)
    if not folder.is_absolute():
        raise _refused(
            f"{raw} is not an absolute path", "Pass the folder's absolute path, or one under ~."
        )
    return folder


def _configured(config_path: Path, name: str) -> ConfiguredVaults:
    """The configuration, once it has no catalog, no vault named ``name`` and a knowledge vault."""
    configured = configured_vaults(config_path)
    if isinstance(configured, ConfigProblem):
        raise _not_configured(
            f"the configuration cannot be used: {configured.detail}", configured.kind
        )
    if configured.catalog_name:
        raise _refused(
            f"this machine already has one: {configured.catalog_name}",
            "Refresh it with vault action=catalog_build mode=apply; a machine has one catalog.",
        )
    names = [entry.name for entry in configured.entries]
    if name in names:
        raise _refused(f"{name} is already a configured vault", "Choose another name.")
    _refuse_a_case_collision([*names, name])
    if not configured.knowledge:
        raise _not_configured("no knowledge vault is configured", NotConfiguredCause.NO_VAULT)
    return configured


def _refuse_a_case_collision(names: list[str]) -> None:
    """Two vault names equal once case is folded would share a folder on many file systems."""
    first_of: dict[str, str] = {}
    for name in names:
        folded = name.casefold()
        if folded in first_of:
            raise _refused(
                f"two vault names, {first_of[folded]} and {name}, differ only in letter case",
                "Choose another name, or rename one of them in the configuration.",
            )
        first_of[folded] = name


def _refuse_an_occupied(folder: Path) -> None:
    """A folder may be absent or empty; a link, a file or a folder holding anything is refused."""
    if not os.path.lexists(folder):
        return
    if folder.is_symlink() or not folder.is_dir():
        raise _refused(f"{folder} is not a folder", _FOLDER_FIX)
    if any(folder.iterdir()):
        raise _refused(f"{folder} holds files", _FOLDER_FIX)


def _refused(cause: str, fix: str) -> KnoticaError:
    return KnoticaError(ErrorCode.INVALID_ARGUMENT, f"{_DOING} failed because {cause}.", fix=fix)


def _not_configured(cause: str, kind: NotConfiguredCause) -> KnoticaError:
    return KnoticaError(
        ErrorCode.NOT_CONFIGURED,
        f"{_DOING} failed because {cause}.",
        fix=DEFAULT_FIX[ErrorCode.NOT_CONFIGURED],
        cause=kind,
    )
