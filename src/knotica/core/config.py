"""Per-call config resolution -- ``config.toml`` schema and the unconfigured contract.

The server is stateless: ``config.toml`` and the vault are the only state, and
both are resolved **fresh on every call** (no module-level cache, deliberately
-- a config written after boot must take effect without a restart; an
mtime-cache is a sanctioned later optimization, not MVP). The only I/O here is
reading that one TOML file plus existence checks on the configured vault path.

Schema (``~/.config/knotica/config.toml``)::

    schema_version = 1
    default_vault  = "main"
    catalog_vault  = "catalog"      # optional: the generated vault, never a knowledge vault

    [vaults.main]
    path = "~/dev/data/knotica"   # ~ and $ENV expanded at resolution time

Three internal states collapse to one external contract:

* ``UNCONFIGURED`` -- no config file, unreadable/invalid TOML, or the
  requested/default vault is unresolvable.
* ``CONFIGURED_NO_VAULT`` -- the configured path is missing or not an
  initialized knotica vault (no git repo / no root ``SCHEMA.md``).
* ``READY`` -- the path resolves to an initialized vault.

Externally, anything short of ``READY`` is the single ``NOT_CONFIGURED``
result with state-specific remediation; :func:`diagnose` preserves the
three-state distinction for ``knotica doctor``. Resolution declines the catalog
to every caller that does not pass ``reads_catalog``: :func:`resolve` refuses it
with ``INVALID_ARGUMENT``, the one place a unit named with the catalog stops.

:func:`configured_vaults` (which also lists each root) gives every vault one
:class:`VaultProblem`, an error of the system being ``UNREADABLE``, so one vault
never fails the listing of the others; :func:`diagnose` still raises it.
"""

import os
import stat
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final

from knotica.core.errors import DEFAULT_FIX, ErrorCode, KnoticaError, NotConfiguredCause

#: Environment variable overriding the config file location (test hook and
#: power-user escape hatch). An explicit function argument wins over it.
CONFIG_PATH_ENV_VAR = "KNOTICA_CONFIG"

#: Default config location, unexpanded (``~`` resolved at call time -- never
#: bind the home directory at import time).
DEFAULT_CONFIG_PATH = "~/.config/knotica/config.toml"


class ConfigState(StrEnum):
    """The three internal configuration states (``doctor`` reports these)."""

    UNCONFIGURED = "UNCONFIGURED"
    CONFIGURED_NO_VAULT = "CONFIGURED_NO_VAULT"
    READY = "READY"


@dataclass(frozen=True, slots=True)
class ResolvedVault:
    """A vault that resolution found ready to use."""

    name: str
    path: Path


@dataclass(frozen=True, slots=True)
class ConfigDiagnosis:
    """Full resolution outcome, preserving the internal three-state machine.

    ``vault`` is populated exactly when ``state`` is ``READY``. ``detail``
    states what was found (or what is wrong and why); ``remediation`` is the
    state-specific fix text (empty when ``READY``). ``catalog`` names the catalog
    when resolution declined it, and is ``""`` otherwise.
    """

    state: ConfigState
    detail: str
    remediation: str
    vault: ResolvedVault | None = None
    catalog: str = ""

    def __post_init__(self) -> None:
        declined_as_no_vault = self.state is ConfigState.CONFIGURED_NO_VAULT and self.vault is None
        if self.catalog and not declined_as_no_vault:
            raise ValueError("a declined catalog is configured_no_vault with no vault")


class VaultProblem(StrEnum):
    """Why a vault cannot be read, in precedence order; ``detail`` names no path nor error."""

    NO_PATH = "no_path"
    MISSING = "missing"
    NOT_GIT = "not_git"
    NOT_VAULT = "not_vault"
    UNREADABLE = "unreadable"

    @property
    def detail(self) -> str:
        return _PROBLEM_DETAILS[self]


_PROBLEM_DETAILS: Final[Mapping[VaultProblem, str]] = MappingProxyType(
    {
        VaultProblem.NO_PATH: "no path configured under its [vaults] table",
        VaultProblem.MISSING: "that path does not exist or is not a directory",
        VaultProblem.NOT_GIT: "that directory is not a git repository",
        VaultProblem.NOT_VAULT: (
            "that directory has no root SCHEMA.md (not an initialized knotica vault)"
        ),
        VaultProblem.UNREADABLE: "that path could not be read",
    }
)


@dataclass(frozen=True, slots=True)
class ConfiguredVault:
    """A configured vault and its first problem; no ``root`` exactly when ``NO_PATH``."""

    name: str
    root: Path | None
    problem: VaultProblem | None

    def __post_init__(self) -> None:
        if (self.root is None) != (self.problem is VaultProblem.NO_PATH):
            raise ValueError(f"vault {self.name!r}: root is absent exactly when no_path")


@dataclass(frozen=True, slots=True)
class ConfiguredVaults:
    """Every configured vault, in name order, and the default's and the catalog's names.

    ``entries`` holds the catalog's entry too; a consumer that acts on vaults as on
    knowledge vaults walks ``knowledge``. ``catalog_name`` is ``""`` when none is registered.
    ``catalog_aliases`` names the other entries whose root is the catalog's folder on disk.
    """

    default_name: str
    entries: tuple[ConfiguredVault, ...]
    catalog_name: str = ""
    catalog_aliases: frozenset[str] = frozenset()

    @property
    def knowledge(self) -> tuple[ConfiguredVault, ...]:
        """Every entry but the catalog's, under its name or another."""
        not_knowledge = self.catalog_aliases | {self.catalog_name}
        return tuple(entry for entry in self.entries if entry.name not in not_knowledge)

    @property
    def catalog(self) -> ConfiguredVault | None:
        """The catalog's entry; a name that has no entry reads as one with no path."""
        if not self.catalog_name:
            return None
        named = (entry for entry in self.entries if entry.name == self.catalog_name)
        return next(named, ConfiguredVault(self.catalog_name, None, VaultProblem.NO_PATH))


@dataclass(frozen=True, slots=True)
class ConfigProblem:
    """The config file itself is absent, unreadable or not TOML: ``kind`` says which, ``detail`` why.

    A file that parses but names no vault is not a problem of the file, so ``kind`` is never
    ``NO_VAULT``.
    """

    kind: NotConfiguredCause
    detail: str

    def __post_init__(self) -> None:
        if self.kind is NotConfiguredCause.NO_VAULT:
            raise ValueError("a problem of the config file is never no_vault")


def config_file_path(override: str | os.PathLike[str] | None = None) -> Path:
    """Return the config file location: argument > ``$KNOTICA_CONFIG`` > default.

    ``$ENV`` references and ``~`` in the chosen value are expanded at call
    time, so tests and setup flows can redirect the config without touching
    the real home directory.
    """
    raw = os.fspath(override) if override is not None else os.environ.get(CONFIG_PATH_ENV_VAR)
    if not raw:
        raw = DEFAULT_CONFIG_PATH
    return Path(os.path.expandvars(raw)).expanduser()


def resolve(
    vault: str | None = None,
    config_path: str | os.PathLike[str] | None = None,
    *,
    reads_catalog: bool = False,
) -> ResolvedVault:
    """Resolve the vault for one call, or raise the ``NOT_CONFIGURED`` error.

    Reads ``config.toml`` fresh, picks the explicit ``vault`` name if given
    (else ``default_vault``), expands the path, and verifies it is an
    initialized vault. Anything short of ``READY`` raises
    :class:`~knotica.core.errors.KnoticaError` with code ``NOT_CONFIGURED``
    and the state-specific remediation -- adapters render it into the result
    envelope, so all surfaces degrade identically. The catalog declined to a
    caller that does not read it raises ``INVALID_ARGUMENT`` instead.
    """
    diagnosis = diagnose(vault=vault, config_path=config_path, reads_catalog=reads_catalog)
    if diagnosis.vault is not None:
        return diagnosis.vault
    raise KnoticaError(
        code=ErrorCode.INVALID_ARGUMENT if diagnosis.catalog else ErrorCode.NOT_CONFIGURED,
        message=diagnosis.detail,
        fix=diagnosis.remediation,
    )


def diagnose(
    vault: str | None = None,
    config_path: str | os.PathLike[str] | None = None,
    *,
    reads_catalog: bool = False,
) -> ConfigDiagnosis:
    """Run the resolution walk and report which of the three states holds.

    Never raises for configuration problems -- every failure shape maps to a
    diagnosis, so ``doctor`` can distinguish the states that :func:`resolve`
    collapses into one external contract. A name that is the catalog is declined
    before its folder is looked at, unless the caller ``reads_catalog``; so is a name
    whose folder is the catalog's, by the folder's identity.
    """
    file = config_file_path(config_path)
    config = _load_toml(file)
    if isinstance(config, ConfigProblem):
        return _unconfigured(config.detail)

    vault_name = vault if vault is not None else config.get("default_vault")
    if not isinstance(vault_name, str) or not vault_name:
        return _unconfigured(
            f"Config file {file} names no usable default_vault and no vault was requested."
        )
    if not reads_catalog and vault_name == _catalog_name(config):
        return _declined(vault_name, vault_name)
    raw_path = _vault_path_entry(config, vault_name)
    if raw_path is None:
        return _unconfigured(f"Vault '{vault_name}' has no [vaults.{vault_name}] path in {file}.")

    root = _root_of(raw_path)
    if not reads_catalog and (catalog := catalog_on_folder(config, root)):
        return _declined(vault_name, catalog)
    problem = _vault_problem(root)
    if problem is not None:
        return ConfigDiagnosis(
            state=ConfigState.CONFIGURED_NO_VAULT,
            detail=f"Vault '{vault_name}' points at {root}, but {problem}.",
            remediation=(
                f"Fix the path for vault '{vault_name}' in {file}, or run"
                " `/knotica:setup` (Claude Code) or `knotica init` (CLI)"
                " to initialize a vault there."
            ),
        )
    return ConfigDiagnosis(
        state=ConfigState.READY,
        detail=f"Vault '{vault_name}' ready at {root}.",
        remediation="",
        vault=ResolvedVault(name=vault_name, path=root),
    )


def _load_toml(file: Path) -> dict[str, Any] | ConfigProblem:
    """Read and parse the config file; return the table, or what is wrong with the file."""
    try:
        raw = file.read_bytes()
    except FileNotFoundError:
        return ConfigProblem(NotConfiguredCause.NO_FILE, f"No config file found at {file}.")
    except OSError as error:
        return ConfigProblem(
            NotConfiguredCause.UNREADABLE_FILE, f"Config file {file} could not be read ({error})."
        )
    try:
        return tomllib.loads(raw.decode("utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        return ConfigProblem(
            NotConfiguredCause.INVALID_FILE, f"Config file {file} is not valid TOML ({error})."
        )


def list_vaults(
    config_path: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    """List configured vaults for UI switchers: a projection of :func:`configured_vaults`.

    Returns ``{default_vault, catalog_vault, vaults: [{name, path, ready, detail}, …]}``,
    paths expanded (``""`` for no path), the catalog among the vaults. Never raises for an
    unconfigured host (empty listing) or a vault that cannot be read.
    """
    return listing_of(configured_vaults(config_path))


def listing_of(vaults: ConfiguredVaults | ConfigProblem) -> dict[str, Any]:
    """The listing :func:`list_vaults` answers, projected from a list already read."""
    if isinstance(vaults, ConfigProblem):
        return {"default_vault": "", "catalog_vault": "", "vaults": []}
    return {
        "default_vault": vaults.default_name,
        "catalog_vault": vaults.catalog_name,
        "vaults": [_listed(entry) for entry in vaults.entries],
    }


def configured_vaults(
    config_path: str | os.PathLike[str] | None = None,
) -> ConfiguredVaults | ConfigProblem:
    """Read ``config.toml`` once, fresh per call, and give every vault its first problem."""
    config = _load_toml(config_file_path(config_path))
    if isinstance(config, ConfigProblem):
        return config
    default = config.get("default_vault")
    vaults_table = config.get("vaults")
    names = sorted(vaults_table) if isinstance(vaults_table, dict) else []
    entries = tuple(_configured_vault(config, name) for name in names if name)
    catalog_name = _catalog_name(config)
    return ConfiguredVaults(
        default_name=default if isinstance(default, str) else "",
        entries=entries,
        catalog_name=catalog_name,
        catalog_aliases=_catalog_aliases(entries, catalog_name),
    )


def _catalog_aliases(entries: tuple[ConfiguredVault, ...], catalog_name: str) -> frozenset[str]:
    """The other entries whose root is the catalog's folder, told by the folder's identity.

    A name compared is not enough: the same path, a link to it, or another case of it on a
    volume that ignores case all name the one folder, which no knowledge walk may enter.
    """
    catalog = next((entry for entry in entries if entry.name == catalog_name), None)
    if catalog is None or catalog.root is None:
        return frozenset()
    folder = _folder_identity(catalog.root)
    if folder is None:
        return frozenset()
    return frozenset(
        entry.name
        for entry in entries
        if entry.name != catalog_name
        and entry.root is not None
        and _folder_identity(entry.root) == folder
    )


def _folder_identity(root: Path) -> tuple[int, int] | None:
    """The device and inode ``root`` (links followed) names, or None when it cannot be read."""
    try:
        found = os.stat(root)
    except (OSError, ValueError):  # ValueError: a NUL byte in the path, which TOML admits
        return None
    return (found.st_dev, found.st_ino)


def catalog_on_folder(config: Mapping[str, Any], root: Path) -> str:
    """The registered catalog's name when ``root`` is its folder on disk, or ``""``.

    Told by the folder's identity, as the daemon's walk tells it: the same path, a link to it,
    or another case of it on a volume that ignores case. No folder is looked at when no
    catalog with a path is registered; otherwise the catalog's folder, then ``root``. A folder
    that cannot be read is nobody's.
    """
    catalog = _catalog_name(config)
    raw_path = _vault_path_entry(config, catalog) if catalog else None
    if raw_path is None:
        return ""
    folder = _folder_identity(_root_of(raw_path))
    if folder is None or _folder_identity(root) != folder:
        return ""
    return catalog


def _root_of(raw_path: str) -> Path:
    """A configured path as resolution reads it: ``$ENV`` and ``~`` expanded."""
    return Path(os.path.expandvars(raw_path)).expanduser()


def _catalog_name(config: Mapping[str, Any]) -> str:
    """The name ``catalog_vault`` gives, or ``""``: a value that is not text names no catalog."""
    name = config.get("catalog_vault")
    return name if isinstance(name, str) else ""


def _configured_vault(config: dict[str, Any], name: str) -> ConfiguredVault:
    raw_path = _vault_path_entry(config, name)
    if raw_path is None:
        return ConfiguredVault(name=name, root=None, problem=VaultProblem.NO_PATH)
    root = _root_of(raw_path)
    return ConfiguredVault(name=name, root=root, problem=_first_problem(root))


def _first_problem(root: Path) -> VaultProblem | None:
    """Return the first problem of ``root`` in precedence order, or None if it is ready.

    Listing the root comes after the existence checks, so it decides only
    ``UNREADABLE``. Each check stats explicitly because ``Path.exists`` and its
    kin swallow different errors on different Python versions.
    """
    checks = (
        (root, stat.S_ISDIR, VaultProblem.MISSING),
        (root / ".git", lambda _mode: True, VaultProblem.NOT_GIT),
        (root / "SCHEMA.md", stat.S_ISREG, VaultProblem.NOT_VAULT),
    )
    try:
        for path, is_expected_kind, problem in checks:
            if not _is_there_as(path, is_expected_kind):
                return problem
        os.listdir(root)
    except OSError:
        return VaultProblem.UNREADABLE
    return None


def _is_there_as(path: Path, is_expected_kind: Callable[[int], bool]) -> bool:
    """Whether ``path`` (links followed) exists as the expected kind; other errors raise."""
    try:
        return is_expected_kind(os.stat(path).st_mode)
    # A NUL byte (TOML admits one) raises ValueError: not there, as Path.is_dir answers.
    except (FileNotFoundError, NotADirectoryError, ValueError):
        return False


def _listed(entry: ConfiguredVault) -> dict[str, Any]:
    """Project one configured vault onto the listing's row, with the path as configured."""
    return {
        "name": entry.name,
        "path": "" if entry.root is None else str(entry.root),
        "ready": entry.problem is None,
        "detail": "" if entry.problem is None else entry.problem.detail,
    }


@dataclass(frozen=True, slots=True)
class MangledVaultName:
    """A ``[vaults.a.b]`` nesting that was meant to be the single name ``a.b``.

    ``path`` is the raw (unexpanded) value found at the leaf, or ``""`` when the
    leaf carries none -- the writer only ever put a ``path`` there, so an empty
    one means the nesting is deeper or emptier than a mangled name explains, and
    the caller should say so rather than promise a clean repair.
    """

    name: str
    path: str


def detect_mangled_vault_names(
    config_path: str | os.PathLike[str] | None = None,
) -> list[MangledVaultName]:
    """Find vault entries that a dotted name silently nested into sub-tables.

    A vault named with a dot and written *before* the bare-key guard landed
    round-tripped into genuine TOML nesting: ``[vaults.my.name]`` parses as
    ``vaults -> my -> name``, so the guard now sees two individually-valid
    segments and never fires, and the file re-emits unchanged as a fixed point.
    :func:`list_vaults` surfaces the wreckage as a vault ``my`` with no path
    configured, which is visible but not self-explaining.

    Read-only and non-raising: an absent or unparseable config yields ``[]``.
    Repair is the caller's business -- ``doctor`` reports the exact quoted-key
    form a user can paste, and never rewrites ``config.toml`` itself.
    """
    config = _load_toml(config_file_path(config_path))
    if isinstance(config, ConfigProblem):
        return []
    vaults = config.get("vaults")
    if not isinstance(vaults, dict):
        return []
    found: list[MangledVaultName] = []
    for name in sorted(vaults):
        entry = vaults[name]
        if isinstance(entry, dict):
            found.extend(_nested_vault_names(name, entry))
    return found


def _nested_vault_names(prefix: str, table: dict[str, Any]) -> list[MangledVaultName]:
    """Collect the dotted names hiding under ``table``, deepest leaf wins.

    A well-formed entry is ``{"path": "..."}`` -- flat, no dict values -- so it
    contributes nothing. Recursion (rather than a single level) is what handles
    a name carrying two dots, which nests two tables deep.
    """
    found: list[MangledVaultName] = []
    for key in sorted(table):
        value = table[key]
        if not isinstance(value, dict):
            continue
        dotted = f"{prefix}.{key}"
        deeper = _nested_vault_names(dotted, value)
        if deeper:
            found.extend(deeper)
            continue
        raw_path = value.get("path")
        found.append(
            MangledVaultName(name=dotted, path=raw_path if isinstance(raw_path, str) else "")
        )
    return found


def _vault_path_entry(config: Mapping[str, Any], vault_name: str) -> str | None:
    """Return the raw ``[vaults.<name>] path`` string, or None if absent/invalid."""
    vaults = config.get("vaults")
    entry = vaults.get(vault_name) if isinstance(vaults, dict) else None
    raw_path = entry.get("path") if isinstance(entry, dict) else None
    if isinstance(raw_path, str) and raw_path:
        return raw_path
    return None


def _vault_problem(root: Path) -> str | None:
    """Return why ``root`` is not an initialized vault, or None if it is.

    Existence checks only (no content reads) -- this runs on every tool call.
    Deep validation of ``SCHEMA.md`` belongs to ``doctor``/``lint``. Unlike
    :func:`_first_problem` it lets an error of the system escape, as it always has.
    """
    if not root.is_dir():
        return VaultProblem.MISSING.detail
    if not (root / ".git").exists():
        return VaultProblem.NOT_GIT.detail
    if not (root / "SCHEMA.md").is_file():
        return VaultProblem.NOT_VAULT.detail
    return None


def _declined(vault_name: str, catalog: str) -> ConfigDiagnosis:
    """Resolution's one refusal of the catalog, by its name or by its folder under another."""
    what = (
        "it is the catalog" if vault_name == catalog else f"its folder is the catalog's ({catalog})"
    )
    return ConfigDiagnosis(
        state=ConfigState.CONFIGURED_NO_VAULT,
        detail=(
            f"Using {vault_name} as the vault failed because {what}, which only"
            " search and read_page read and only its build writes."
        ),
        remediation=(
            "Pass a knowledge vault (vault action=list names them); refresh the catalog"
            " with vault action=catalog_build mode=apply."
        ),
        catalog=catalog,
    )


def _unconfigured(detail: str) -> ConfigDiagnosis:
    """Build the ``UNCONFIGURED`` diagnosis with the canonical setup fix."""
    return ConfigDiagnosis(
        state=ConfigState.UNCONFIGURED,
        detail=detail,
        remediation=DEFAULT_FIX[ErrorCode.NOT_CONFIGURED],
    )
