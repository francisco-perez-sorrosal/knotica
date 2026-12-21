"""The typed list of configured vaults, and the shared listing projected from it.

``configured_vaults`` reads ``config.toml`` once and answers either the file's own
problem or one entry per configured vault, each with the first reason of a
closed set that keeps it from being read. ``list_vaults`` is a projection of
that list, so a vault whose root the process may not search or list is
listed not ready instead of failing the listing. The per-call resolution
(``diagnose`` and ``resolve``) is deliberately left as it was: it still raises
the system's error for such a root.
"""

from __future__ import annotations

import dataclasses
import errno
import json
import os
import shutil
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path

import pytest

from knotica.core.config import (
    ConfigDiagnosis,
    ConfiguredVault,
    ConfigProblem,
    ConfiguredVaults,
    ConfigState,
    ResolvedVault,
    VaultProblem,
    diagnose,
    list_vaults,
    resolve,
    configured_vaults,
)
from knotica.core.errors import ErrorCode, KnoticaError, NotConfiguredCause

#: A root the process may not search: nothing inside it can be reached.
NOT_SEARCHABLE = 0o600
#: A root the process may search but not list: what it holds is reached by name only.
NOT_LISTABLE = 0o300

# ---------------------------------------------------------------------------
# Fixture builders
# ---------------------------------------------------------------------------


def _vault(parent: Path, name: str) -> Path:
    """A folder that passes every existence check: a ``.git`` and a root ``SCHEMA.md``."""
    root = parent / name
    (root / ".git").mkdir(parents=True)
    (root / "SCHEMA.md").write_text("schema_version: 1\n", encoding="utf-8")
    return root


def _write_config(file: Path, vaults: Mapping[str, Path | None], default: str = "") -> Path:
    lines = ["schema_version = 1", f'default_vault = "{default}"', ""]
    for name, root in vaults.items():
        lines.append(f"[vaults.{name}]")
        if root is not None:
            lines.append(f"path = {json.dumps(str(root))}")
    file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return file


def _only_entry(config_file: Path) -> ConfiguredVault:
    vaults = configured_vaults(config_file)
    assert isinstance(vaults, ConfiguredVaults), vaults
    (entry,) = vaults.entries
    return entry


@contextmanager
def _held_at(path: Path, mode: int) -> Iterator[Path]:
    """Hold ``path`` at ``mode`` for the test, then give its permissions back."""
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        pytest.skip("permissions do not bind for the superuser")
    before = path.stat().st_mode & 0o777
    path.chmod(mode)
    try:
        yield path
    finally:
        path.chmod(before)


def _missing(tmp_path: Path) -> Path:
    return tmp_path / "no-such-folder"


def _a_file(tmp_path: Path) -> Path:
    file = tmp_path / "a-file"
    file.write_text("not a folder\n", encoding="utf-8")
    return file


def _no_git(tmp_path: Path) -> Path:
    root = _vault(tmp_path, "no-git")
    (root / ".git").rmdir()
    return root


def _neither_git_nor_schema(tmp_path: Path) -> Path:
    root = tmp_path / "plain"
    root.mkdir()
    return root


def _no_schema(tmp_path: Path) -> Path:
    root = _vault(tmp_path, "no-schema")
    (root / "SCHEMA.md").unlink()
    return root


def _schema_a_folder(tmp_path: Path) -> Path:
    root = _vault(tmp_path, "schema-folder")
    (root / "SCHEMA.md").unlink()
    (root / "SCHEMA.md").mkdir()
    return root


def _a_path_holding_a_nul_byte(tmp_path: Path) -> Path:
    """TOML accepts ``\\u0000`` in a path, and the system refuses to look such a path up."""
    return tmp_path / "x\x00y"


def _ready(tmp_path: Path) -> Path:
    return _vault(tmp_path, "ready")


# ---------------------------------------------------------------------------
# The closed set of reasons
# ---------------------------------------------------------------------------


def test_the_reasons_are_declared_in_the_order_the_first_applying_one_wins() -> None:
    assert [problem.value for problem in VaultProblem] == [
        "no_path",
        "missing",
        "not_git",
        "not_vault",
        "unreadable",
    ]


@pytest.mark.parametrize("problem", list(VaultProblem))
def test_each_reason_carries_a_sentence_holding_no_path_and_no_error_text(
    problem: VaultProblem,
) -> None:
    assert problem.detail and "/" not in problem.detail and "Errno" not in problem.detail, (
        problem.detail
    )


# ---------------------------------------------------------------------------
# A configured vault holds a root exactly when its table names a path
# ---------------------------------------------------------------------------


def test_an_entry_with_no_root_must_be_the_no_path_reason() -> None:
    with pytest.raises(ValueError, match="root"):
        ConfiguredVault(name="a", root=None, problem=VaultProblem.MISSING)


def test_an_entry_of_the_no_path_reason_cannot_hold_a_root(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="root"):
        ConfiguredVault(name="a", root=tmp_path, problem=VaultProblem.NO_PATH)


def test_a_ready_entry_holds_its_root_and_no_problem(tmp_path: Path) -> None:
    entry = ConfiguredVault(name="a", root=tmp_path, problem=None)

    assert (entry.root, entry.problem) == (tmp_path, None)


def test_an_entry_cannot_be_changed_once_built(tmp_path: Path) -> None:
    entry = ConfiguredVault(name="a", root=tmp_path, problem=None)

    with pytest.raises(dataclasses.FrozenInstanceError):
        entry.problem = VaultProblem.MISSING  # type: ignore[misc]


# ---------------------------------------------------------------------------
# The configured list
# ---------------------------------------------------------------------------


def test_no_config_file_is_a_config_problem_not_a_list(tmp_path: Path) -> None:
    assert isinstance(configured_vaults(tmp_path / "absent.toml"), ConfigProblem)


def test_a_config_file_that_is_not_toml_is_a_config_problem(tmp_path: Path) -> None:
    file = tmp_path / "config.toml"
    file.write_text("this is = = not toml\n", encoding="utf-8")

    assert isinstance(configured_vaults(file), ConfigProblem)


@pytest.mark.parametrize(
    ("content", "kind"),
    [
        pytest.param(None, NotConfiguredCause.NO_FILE, id="absent"),
        pytest.param(b"this is = = not toml\n", NotConfiguredCause.INVALID_FILE, id="not-toml"),
        pytest.param(b'default_vault = "\xff"\n', NotConfiguredCause.INVALID_FILE, id="not-utf8"),
    ],
)
def test_a_config_problem_names_what_is_wrong_with_the_file(
    content: bytes | None, kind: NotConfiguredCause, tmp_path: Path
) -> None:
    file = tmp_path / "config.toml"
    if content is not None:
        file.write_bytes(content)

    problem = configured_vaults(file)

    assert isinstance(problem, ConfigProblem)
    assert problem.kind is kind


def test_a_config_path_that_is_a_folder_is_an_unreadable_file(tmp_path: Path) -> None:
    folder = tmp_path / "config.toml"
    folder.mkdir()

    problem = configured_vaults(folder)

    assert isinstance(problem, ConfigProblem)
    assert problem.kind is NotConfiguredCause.UNREADABLE_FILE


def test_a_config_file_the_process_may_not_read_is_an_unreadable_file(tmp_path: Path) -> None:
    file = tmp_path / "config.toml"
    file.write_text('default_vault = "main"\n', encoding="utf-8")

    with _held_at(file, 0):
        problem = configured_vaults(file)

    assert isinstance(problem, ConfigProblem)
    assert problem.kind is NotConfiguredCause.UNREADABLE_FILE


def test_a_config_problem_is_never_one_of_naming_no_vault() -> None:
    with pytest.raises(ValueError, match="no_vault"):
        ConfigProblem(kind=NotConfiguredCause.NO_VAULT, detail="names no vault")


@pytest.mark.parametrize(
    "content",
    [None, b"this is = = not toml\n"],
    ids=["absent", "not-toml"],
)
def test_resolve_still_refuses_a_bad_config_file_with_no_cause(
    content: bytes | None, tmp_path: Path
) -> None:
    file = tmp_path / "config.toml"
    if content is not None:
        file.write_bytes(content)

    with pytest.raises(KnoticaError) as refused:
        resolve(config_path=file)

    assert refused.value.not_configured_cause is None
    assert "cause" not in refused.value.envelope()["error"]


def test_the_entries_come_in_name_order_with_the_configured_default(tmp_path: Path) -> None:
    roots = {name: _vault(tmp_path, name) for name in ("gamma", "alpha", "beta")}
    file = _write_config(tmp_path / "config.toml", roots, default="beta")

    vaults = configured_vaults(file)

    assert vaults == ConfiguredVaults(
        default_name="beta",
        entries=tuple(ConfiguredVault(n, roots[n], None) for n in ("alpha", "beta", "gamma")),
    )


def test_a_table_with_no_path_is_the_no_path_reason_with_no_root(tmp_path: Path) -> None:
    file = _write_config(tmp_path / "config.toml", {"bare": None})

    assert _only_entry(file) == ConfiguredVault("bare", None, VaultProblem.NO_PATH)


REASONS = [
    pytest.param(_missing, VaultProblem.MISSING, id="a-path-that-does-not-exist"),
    pytest.param(_a_file, VaultProblem.MISSING, id="a-path-that-is-a-file"),
    pytest.param(_a_path_holding_a_nul_byte, VaultProblem.MISSING, id="a-path-with-a-nul-byte"),
    pytest.param(_no_git, VaultProblem.NOT_GIT, id="a-folder-with-no-git"),
    pytest.param(_neither_git_nor_schema, VaultProblem.NOT_GIT, id="no-git-and-no-schema"),
    pytest.param(_no_schema, VaultProblem.NOT_VAULT, id="no-root-schema"),
    pytest.param(_schema_a_folder, VaultProblem.NOT_VAULT, id="a-root-schema-that-is-a-folder"),
    pytest.param(_ready, None, id="a-ready-vault"),
]


@pytest.mark.parametrize(("make", "problem"), REASONS)
def test_each_root_reads_the_first_reason_that_applies_to_it(
    make: Callable[[Path], Path], problem: VaultProblem | None, tmp_path: Path
) -> None:
    root = make(tmp_path)
    file = _write_config(tmp_path / "config.toml", {"v": root})

    assert _only_entry(file) == ConfiguredVault("v", root, problem)


@pytest.mark.parametrize(
    "mode",
    [
        pytest.param(NOT_SEARCHABLE, id="a-root-it-may-not-search"),
        pytest.param(NOT_LISTABLE, id="a-root-it-may-not-list"),
    ],
)
def test_a_root_the_process_cannot_read_is_unreadable(mode: int, tmp_path: Path) -> None:
    root = _vault(tmp_path, "locked")
    file = _write_config(tmp_path / "config.toml", {"v": root})

    with _held_at(root, mode):
        entry = _only_entry(file)

    assert entry == ConfiguredVault("v", root, VaultProblem.UNREADABLE)


def test_an_unlistable_root_with_no_schema_reads_not_vault_the_earlier_reason(
    tmp_path: Path,
) -> None:
    root = _no_schema(tmp_path)
    file = _write_config(tmp_path / "config.toml", {"v": root})

    with _held_at(root, NOT_LISTABLE):
        entry = _only_entry(file)

    assert entry.problem is VaultProblem.NOT_VAULT


def test_any_error_of_the_system_while_listing_the_root_reads_unreadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = _write_config(tmp_path / "config.toml", {"v": _vault(tmp_path, "v")})

    def failing_listing(_: object) -> list[str]:
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(os, "listdir", failing_listing)

    assert _only_entry(file).problem is VaultProblem.UNREADABLE


# ---------------------------------------------------------------------------
# The shared listing is a projection of the configured list
# ---------------------------------------------------------------------------


def test_the_listing_keeps_its_shape_for_a_ready_and_a_broken_vault(tmp_path: Path) -> None:
    ready = _vault(tmp_path, "ready")
    missing = tmp_path / "gone"
    file = _write_config(
        tmp_path / "config.toml", {"ready": ready, "gone": missing, "bare": None}, "ready"
    )

    assert list_vaults(file) == {
        "default_vault": "ready",
        "catalog_vault": "",
        "vaults": [
            {"name": "bare", "path": "", "ready": False, "detail": VaultProblem.NO_PATH.detail},
            {
                "name": "gone",
                "path": str(missing),
                "ready": False,
                "detail": VaultProblem.MISSING.detail,
            },
            {"name": "ready", "path": str(ready), "ready": True, "detail": ""},
        ],
    }


def test_the_listing_of_a_config_problem_is_empty(tmp_path: Path) -> None:
    assert list_vaults(tmp_path / "absent.toml") == {
        "default_vault": "",
        "catalog_vault": "",
        "vaults": [],
    }


def test_the_listing_answers_beside_a_root_it_may_not_search(tmp_path: Path) -> None:
    ready = _vault(tmp_path, "ready")
    locked = _vault(tmp_path, "locked")
    file = _write_config(tmp_path / "config.toml", {"ready": ready, "locked": locked}, "ready")

    with _held_at(locked, NOT_SEARCHABLE):
        listing = list_vaults(file)

    assert listing["vaults"] == [
        {
            "name": "locked",
            "path": str(locked),
            "ready": False,
            "detail": VaultProblem.UNREADABLE.detail,
        },
        {"name": "ready", "path": str(ready), "ready": True, "detail": ""},
    ]


# ---------------------------------------------------------------------------
# The per-call resolution is left as it was
# ---------------------------------------------------------------------------


def test_diagnose_still_raises_the_systems_error_for_a_root_it_may_not_search(
    tmp_path: Path,
) -> None:
    locked = _vault(tmp_path, "locked")
    file = _write_config(tmp_path / "config.toml", {"locked": locked}, "locked")

    with _held_at(locked, NOT_SEARCHABLE), pytest.raises(PermissionError):
        diagnose(config_path=file)


def test_resolve_still_raises_the_systems_error_for_a_root_it_may_not_search(
    tmp_path: Path,
) -> None:
    locked = _vault(tmp_path, "locked")
    file = _write_config(tmp_path / "config.toml", {"locked": locked}, "locked")

    with _held_at(locked, NOT_SEARCHABLE), pytest.raises(PermissionError):
        resolve(config_path=file)


@pytest.mark.parametrize(
    ("make", "sentence"),
    [
        pytest.param(_missing, "that path does not exist or is not a directory", id="missing"),
        pytest.param(_no_git, "that directory is not a git repository", id="not-git"),
        pytest.param(
            _no_schema,
            "that directory has no root SCHEMA.md (not an initialized knotica vault)",
            id="not-vault",
        ),
    ],
)
def test_diagnose_names_each_problem_in_the_words_it_always_used(
    make: Callable[[Path], Path], sentence: str, tmp_path: Path
) -> None:
    root = make(tmp_path)
    file = _write_config(tmp_path / "config.toml", {"v": root}, "v")

    assert diagnose(config_path=file).detail == f"Vault 'v' points at {root}, but {sentence}."


# ---------------------------------------------------------------------------
# The catalog among the configured vaults, and resolution declining it
# ---------------------------------------------------------------------------

DECLINED = (
    "Using cat as the vault failed because it is the catalog, which only search and"
    " read_page read and only its build writes."
)
DECLINED_FIX = (
    "Pass a knowledge vault (vault action=list names them); refresh the catalog with"
    " vault action=catalog_build mode=apply."
)


def _with_catalog(file: Path, value: str) -> Path:
    """Name the catalog with the top-level TOML ``value``, written before every table."""
    file.write_text(f"catalog_vault = {value}\n" + file.read_text(encoding="utf-8"), "utf-8")
    return file


def _machine(tmp_path: Path, default: str = "kv", catalog: str = '"cat"') -> Path:
    """Two knowledge vaults and a catalog, every folder ready; ``catalog`` names one of them."""
    roots = {name: _vault(tmp_path, name) for name in ("cat", "kv", "other")}
    return _with_catalog(_write_config(tmp_path / "config.toml", roots, default), catalog)


def _configured(file: Path) -> ConfiguredVaults:
    vaults = configured_vaults(file)
    assert isinstance(vaults, ConfiguredVaults), vaults
    return vaults


def test_with_no_catalog_named_every_entry_is_knowledge_and_there_is_no_catalog(
    tmp_path: Path,
) -> None:
    roots = {name: _vault(tmp_path, name) for name in ("kv", "other")}
    vaults = _configured(_write_config(tmp_path / "config.toml", roots, "kv"))

    assert (vaults.catalog_name, vaults.catalog) == ("", None)
    assert vaults.knowledge == vaults.entries


def test_the_named_catalog_is_split_from_the_knowledge_vaults(tmp_path: Path) -> None:
    vaults = _configured(_machine(tmp_path))

    assert vaults.catalog_name == "cat"
    assert vaults.catalog == ConfiguredVault("cat", tmp_path / "cat", None)
    assert [entry.name for entry in vaults.knowledge] == ["kv", "other"]
    assert [entry.name for entry in vaults.entries] == ["cat", "kv", "other"]


def test_a_catalog_naming_no_entry_cannot_be_read_and_leaves_every_entry_knowledge(
    tmp_path: Path,
) -> None:
    vaults = _configured(_machine(tmp_path, catalog='"ghost"'))

    assert vaults.catalog == ConfiguredVault("ghost", None, VaultProblem.NO_PATH)
    assert vaults.knowledge == vaults.entries


@pytest.mark.parametrize(
    "value",
    [
        pytest.param('""', id="an-empty-string"),
        pytest.param("7", id="an-integer"),
        pytest.param('["cat"]', id="a-list"),
    ],
)
def test_a_catalog_name_that_is_not_a_non_empty_string_is_no_catalog(
    value: str, tmp_path: Path
) -> None:
    vaults = _configured(_machine(tmp_path, catalog=value))

    assert (vaults.catalog_name, vaults.catalog) == ("", None)
    assert vaults.knowledge == vaults.entries
    assert resolve("cat", tmp_path / "config.toml").name == "cat"


@pytest.mark.parametrize(
    "requested",
    [
        pytest.param("cat", id="the-catalog-given-as-the-vault"),
        pytest.param(None, id="the-catalog-as-the-default-with-no-vault-given"),
    ],
)
def test_resolution_declines_the_catalog_by_name_and_says_what_to_pass(
    requested: str | None, tmp_path: Path
) -> None:
    file = _machine(tmp_path, default="cat")

    diagnosis = diagnose(requested, file)

    assert diagnosis == ConfigDiagnosis(
        state=ConfigState.CONFIGURED_NO_VAULT,
        detail=DECLINED,
        remediation=DECLINED_FIX,
        catalog="cat",
    )


def test_a_reader_of_the_catalog_resolves_it_ready(tmp_path: Path) -> None:
    file = _machine(tmp_path, default="cat")

    for requested in ("cat", None):
        diagnosis = diagnose(requested, file, reads_catalog=True)
        assert (diagnosis.state, diagnosis.catalog) == (ConfigState.READY, "")
        assert resolve(requested, file, reads_catalog=True).path == tmp_path / "cat"


def test_a_knowledge_vault_resolves_beside_a_catalog_as_it_did_without_one(
    tmp_path: Path,
) -> None:
    file = _machine(tmp_path)

    assert diagnose("other", file) == ConfigDiagnosis(
        state=ConfigState.READY,
        detail=f"Vault 'other' ready at {tmp_path / 'other'}.",
        remediation="",
        vault=resolve("other", file),
    )
    assert resolve(config_path=file).name == "kv"


def test_resolve_refuses_the_catalog_as_an_invalid_argument_and_naming_its_fix(
    tmp_path: Path,
) -> None:
    with pytest.raises(KnoticaError) as refused:
        resolve("cat", _machine(tmp_path))

    assert (refused.value.code, refused.value.message) == (ErrorCode.INVALID_ARGUMENT, DECLINED)
    assert refused.value.fix == DECLINED_FIX


def test_resolve_still_answers_not_configured_for_a_vault_that_is_not_ready(
    tmp_path: Path,
) -> None:
    file = _machine(tmp_path)
    (tmp_path / "kv" / "SCHEMA.md").unlink()

    with pytest.raises(KnoticaError) as refused:
        resolve("kv", file)

    assert refused.value.code is ErrorCode.NOT_CONFIGURED


def test_the_catalog_that_is_also_a_hole_is_declined_before_its_folder_is_looked_at(
    tmp_path: Path,
) -> None:
    file = _machine(tmp_path)
    shutil.rmtree(tmp_path / "cat")

    declined = diagnose("cat", file)
    read = diagnose("cat", file, reads_catalog=True)

    assert (declined.catalog, declined.detail) == ("cat", DECLINED)
    assert (read.state, read.catalog, read.vault) == (ConfigState.CONFIGURED_NO_VAULT, "", None)
    assert VaultProblem.MISSING.detail in read.detail
    assert _configured(file).catalog == ConfiguredVault(
        "cat", tmp_path / "cat", VaultProblem.MISSING
    )


def test_a_diagnosis_that_declines_the_catalog_holds_no_vault() -> None:
    ready = ResolvedVault(name="cat", path=Path("/cat"))

    with pytest.raises(ValueError, match="catalog"):
        ConfigDiagnosis(ConfigState.READY, "ready", "", vault=ready, catalog="cat")
    with pytest.raises(ValueError, match="catalog"):
        ConfigDiagnosis(ConfigState.UNCONFIGURED, DECLINED, DECLINED_FIX, catalog="cat")


def test_the_listing_names_the_catalog_and_still_lists_every_entry(tmp_path: Path) -> None:
    listing = list_vaults(_machine(tmp_path))

    assert (listing["default_vault"], listing["catalog_vault"]) == ("kv", "cat")
    assert [row["name"] for row in listing["vaults"]] == ["cat", "kv", "other"]


def test_the_listing_with_no_catalog_names_it_empty(tmp_path: Path) -> None:
    file = _write_config(tmp_path / "config.toml", {"kv": _vault(tmp_path, "kv")}, "kv")

    assert list_vaults(file)["catalog_vault"] == ""


# ---------------------------------------------------------------------------
# The catalog's folder under another name is declined as the catalog is
# ---------------------------------------------------------------------------

ALIAS_DECLINED = (
    "Using alias as the vault failed because its folder is the catalog's (cat), which only"
    " search and read_page read and only its build writes."
)


def _linked(catalog: Path) -> Path:
    link = catalog.with_name("link-to-the-catalog")
    link.symlink_to(catalog, target_is_directory=True)
    return link


def _cased(catalog: Path) -> Path:
    variant = catalog.with_name(catalog.name.upper())
    if not variant.is_dir():
        pytest.skip("this volume tells the cases of a path apart")
    return variant


SPELLINGS = [
    pytest.param(lambda catalog: catalog, id="the-same-path"),
    pytest.param(_linked, id="a-link-to-it"),
    pytest.param(_cased, id="its-path-in-another-case"),
]


def _machine_with_an_alias(
    tmp_path: Path, spelled: Callable[[Path], Path], default: str
) -> tuple[Path, Path]:
    """``_machine`` plus ``alias``, an entry whose path spells the catalog's folder; and that path."""
    file = _machine(tmp_path, default=default)
    alias = spelled(tmp_path / "cat")
    file.write_text(
        file.read_text("utf-8") + f"[vaults.alias]\npath = {json.dumps(str(alias))}\n", "utf-8"
    )
    return file, alias


@pytest.mark.parametrize("spelled", SPELLINGS)
def test_an_entry_on_the_catalogs_folder_is_declined_as_the_catalog_is(
    spelled: Callable[[Path], Path], tmp_path: Path
) -> None:
    file, _alias = _machine_with_an_alias(tmp_path, spelled, default="alias")
    declined = ConfigDiagnosis(
        state=ConfigState.CONFIGURED_NO_VAULT,
        detail=ALIAS_DECLINED,
        remediation=DECLINED_FIX,
        catalog="cat",
    )

    assert diagnose("alias", file) == declined
    assert diagnose(config_path=file) == declined, "a default set by hand to it"
    with pytest.raises(KnoticaError) as refused:
        resolve("alias", file)
    assert (refused.value.code, refused.value.message) == (
        ErrorCode.INVALID_ARGUMENT,
        ALIAS_DECLINED,
    )


@pytest.mark.parametrize("spelled", SPELLINGS)
def test_a_reader_of_the_catalog_resolves_its_folder_under_another_name(
    spelled: Callable[[Path], Path], tmp_path: Path
) -> None:
    file, alias = _machine_with_an_alias(tmp_path, spelled, default="kv")

    diagnosis = diagnose("alias", file, reads_catalog=True)

    assert (diagnosis.state, diagnosis.catalog) == (ConfigState.READY, "")
    assert diagnosis.vault == ResolvedVault("alias", alias)


def test_the_name_is_declined_before_any_folder_is_looked_at(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file, _alias = _machine_with_an_alias(tmp_path, lambda catalog: catalog, default="kv")
    looked_at = _stats_of(monkeypatch)

    assert diagnose("cat", file).detail == DECLINED
    assert looked_at == []


def test_with_no_catalog_registered_resolution_stats_no_other_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    roots = {name: _vault(tmp_path, name) for name in ("cat", "kv")}
    file = _write_config(tmp_path / "config.toml", roots, "kv")
    looked_at = _stats_of(monkeypatch)

    assert diagnose("kv", file).state is ConfigState.READY
    assert looked_at and all(path.is_relative_to(tmp_path / "kv") for path in looked_at)


def test_with_a_catalog_registered_resolution_stats_its_folder_once_more(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = _machine(tmp_path)
    looked_at = _stats_of(monkeypatch)

    assert diagnose("kv", file).state is ConfigState.READY
    assert [path for path in looked_at if not path.is_relative_to(tmp_path / "kv")] == [
        tmp_path / "cat"
    ]


def test_a_catalog_whose_folder_is_missing_has_no_alias(tmp_path: Path) -> None:
    file, _alias = _machine_with_an_alias(tmp_path, lambda catalog: catalog, default="kv")
    shutil.rmtree(tmp_path / "cat")

    diagnosis = diagnose("alias", file)

    assert (diagnosis.state, diagnosis.catalog) == (ConfigState.CONFIGURED_NO_VAULT, "")
    assert VaultProblem.MISSING.detail in diagnosis.detail
    assert _configured(file).catalog_aliases == frozenset()


def _stats_of(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """Record every path ``os.stat`` is asked about from now on, in order."""
    seen: list[Path] = []
    real_stat = os.stat

    def _spy(path: object, *args: object, **kwargs: object) -> os.stat_result:
        seen.append(Path(os.fspath(path)))  # type: ignore[arg-type]
        return real_stat(path, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "stat", _spy)
    return seen
