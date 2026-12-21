"""Unit tests for the shared additive ``config.toml`` writer."""

import tomllib
from pathlib import Path

import pytest

from knotica.core import config as config_mod
from knotica.core import config_write
from knotica.core.errors import ErrorCode, KnoticaError


def _load(path: Path) -> dict:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def test_read_config_returns_empty_on_missing_file(tmp_path: Path):
    assert config_write.read_config(tmp_path / "absent.toml") == {}


def test_read_config_returns_empty_on_invalid_toml(tmp_path: Path):
    bad = tmp_path / "config.toml"
    bad.write_text("this is = = not valid toml", encoding="utf-8")
    assert config_write.read_config(bad) == {}


def test_upsert_vault_writes_a_default_entry_and_creates_parent_dir(tmp_path: Path):
    cfg = tmp_path / "nested" / "config.toml"  # parent intentionally absent

    config_write.upsert_vault(cfg, "main", tmp_path / "vault", make_default=True)

    data = _load(cfg)
    assert data["schema_version"] == 1
    assert data["default_vault"] == "main"
    assert data["vaults"]["main"]["path"] == str(tmp_path / "vault")


def test_upsert_vault_is_additive_preserving_other_vaults_and_tables(tmp_path: Path):
    cfg = tmp_path / "config.toml"
    cfg.write_text(
        'schema_version = 1\ndefault_vault = "main"\n\n'
        '[vaults.main]\npath = "/data/main"\n\n'
        "[loop]\neval_min_interval_hours = 1\n",
        encoding="utf-8",
    )

    config_write.upsert_vault(cfg, "research", "/data/research", make_default=False)

    data = _load(cfg)
    assert data["vaults"]["research"]["path"] == "/data/research"
    assert data["vaults"]["main"]["path"] == "/data/main", "pre-existing vault must survive"
    assert data["default_vault"] == "main", "make_default=False must not move the default"
    assert data["loop"]["eval_min_interval_hours"] == 1, "sibling [loop] table must round-trip"


def test_upsert_vault_make_default_moves_the_default_vault(tmp_path: Path):
    cfg = tmp_path / "config.toml"

    config_write.upsert_vault(cfg, "main", "/data/main", make_default=True)
    config_write.upsert_vault(cfg, "research", "/data/research", make_default=True)

    data = _load(cfg)
    assert data["default_vault"] == "research"
    assert set(data["vaults"]) == {"main", "research"}


def test_dump_config_toml_round_trips_scalars_vaults_and_tables():
    original = {
        "schema_version": 1,
        "default_vault": "main",
        "vaults": {"main": {"path": "/data/main"}, "r": {"path": "/data/r"}},
        "loop": {"eval_min_interval_hours": 1, "eval_window": "22:00-02:00"},
        "gapfill": {"enabled": True},
    }

    rendered = config_write.dump_config_toml(original)

    assert tomllib.loads(rendered) == original


def test_dump_config_toml_round_trips_a_nested_sub_table():
    """``[gapfill.search]`` is a shipped nested table -- it must survive a dump.

    A dict nested inside a top-level table is the shape ``discovery/config.py``
    reads (``SEARCH_CONFIG_SECTION = "gapfill.search"``). Rendering it as an
    inline JSON object produced a file that no longer parsed.
    """
    original = {
        "schema_version": 1,
        "vaults": {"main": {"path": "/data/main"}},
        "gapfill": {
            "enabled": True,
            "search": {"provider": "youcom", "mailto": "me@example.com"},
        },
    }

    rendered = config_write.dump_config_toml(original)

    assert tomllib.loads(rendered) == original


def test_dump_config_toml_emits_sub_table_headers_after_their_parents_scalars():
    """Scalars must precede sub-table headers, or TOML reparents them.

    ``enabled`` written *after* ``[gapfill.search]`` would silently land in the
    sub-table, so the round-trip above would still pass while the meaning moved.
    """
    rendered = config_write.dump_config_toml(
        {"gapfill": {"search": {"provider": "youcom"}, "enabled": True}}
    )

    assert rendered.index("enabled = true") < rendered.index("[gapfill.search]")
    assert tomllib.loads(rendered) == {
        "gapfill": {"enabled": True, "search": {"provider": "youcom"}}
    }


def test_dump_config_toml_round_trips_a_list_valued_sub_table_key():
    """The documented ``provider = ["youcom", "exa"]`` fallback chain is a list."""
    original = {"gapfill": {"search": {"provider": ["youcom", "exa"]}}}

    assert tomllib.loads(config_write.dump_config_toml(original)) == original


def test_upsert_vault_preserves_a_nested_gapfill_search_table(tmp_path: Path):
    """The end-to-end regression guard for silent whole-config destruction.

    Two ordinary ``vault action=add`` calls used to corrupt ``config.toml`` on the
    first write and then -- because ``read_config`` swallows the parse error and
    returns ``{}`` -- rebuild it from nothing on the second, deleting every vault,
    ``default_vault`` and sibling table with no error.
    """
    cfg = tmp_path / "config.toml"
    cfg.write_text(
        'schema_version = 1\ndefault_vault = "main"\n\n'
        '[vaults.main]\npath = "/data/main"\n\n'
        '[vaults.r]\npath = "/data/r"\n\n'
        "[loop]\neval_min_interval_hours = 1\n\n"
        '[models]\ndefault = "sonnet"\n\n'
        "[gapfill]\nenabled = true\n\n"
        '[gapfill.search]\nprovider = "youcom"\nmailto = "me@example.com"\n',
        encoding="utf-8",
    )

    config_write.upsert_vault(cfg, "second", "/data/second", make_default=False)
    config_write.upsert_vault(cfg, "third", "/data/third", make_default=False)

    data = _load(cfg)
    assert set(data["vaults"]) == {"main", "r", "second", "third"}
    assert data["default_vault"] == "main"
    assert data["loop"]["eval_min_interval_hours"] == 1
    assert data["models"]["default"] == "sonnet"
    assert data["gapfill"]["enabled"] is True
    assert data["gapfill"]["search"] == {"provider": "youcom", "mailto": "me@example.com"}


def test_dump_config_toml_rejects_a_vault_name_that_is_not_a_toml_bare_key():
    """A space in the name emitted ``[vaults.my name]``, which does not parse."""
    with pytest.raises(KnoticaError) as exc:
        config_write.dump_config_toml({"vaults": {"my name": {"path": "/data/x"}}})

    assert exc.value.code is ErrorCode.INVALID_ARGUMENT
    assert "[A-Za-z0-9_-]+" in exc.value.message, "the error must name the allowed characters"


def test_dump_config_toml_rejects_a_dotted_vault_name_that_would_silently_nest():
    """The quieter half of the same defect: ``[vaults.my.name]`` parses, wrongly.

    It reads back as ``vaults -> my -> name``, so the vault the caller asked for
    never exists and a phantom ``my`` with no path takes its place.
    """
    with pytest.raises(KnoticaError) as exc:
        config_write.dump_config_toml({"vaults": {"my.name": {"path": "/data/x"}}})

    assert exc.value.code is ErrorCode.INVALID_ARGUMENT


def test_dump_config_toml_still_accepts_hyphen_underscore_and_digit_names():
    """The guard must not narrow past the TOML bare-key set the schema allows."""
    original = {"vaults": {"work-notes_2": {"path": "/data/x"}}}

    assert tomllib.loads(config_write.dump_config_toml(original)) == original


def test_upsert_vault_rejects_an_invalid_name_leaving_the_config_byte_identical(tmp_path: Path):
    cfg = tmp_path / "config.toml"
    config_write.upsert_vault(cfg, "main", "/data/main", make_default=True)
    before = cfg.read_text(encoding="utf-8")

    with pytest.raises(KnoticaError) as exc:
        config_write.upsert_vault(cfg, "my name", "/data/x", make_default=True)

    assert exc.value.code is ErrorCode.INVALID_ARGUMENT
    assert cfg.read_text(encoding="utf-8") == before, "a rejected write must not touch the file"


def test_an_invalid_vault_name_cannot_destroy_the_config_on_the_following_write(tmp_path: Path):
    """The amplification path this guard exists to close.

    An unparseable header is silently swallowed by ``read_config`` (which answers
    a ``TOMLDecodeError`` with ``{}``), so the *next* write used to rebuild the
    file from nothing -- dropping every vault, ``default_vault`` and sibling table.
    """
    cfg = tmp_path / "config.toml"
    cfg.write_text(
        'schema_version = 1\ndefault_vault = "main"\n\n'
        '[vaults.main]\npath = "/data/main"\n\n'
        "[loop]\neval_min_interval_hours = 1\n\n"
        '[gapfill.search]\nprovider = "youcom"\n',
        encoding="utf-8",
    )

    with pytest.raises(KnoticaError):
        config_write.upsert_vault(cfg, "my name", "/data/x", make_default=False)
    config_write.upsert_vault(cfg, "later", "/data/later", make_default=False)

    data = _load(cfg)
    assert set(data["vaults"]) == {"main", "later"}
    assert data["default_vault"] == "main"
    assert data["loop"]["eval_min_interval_hours"] == 1
    assert data["gapfill"]["search"]["provider"] == "youcom"


def test_atomic_write_replaces_contents_and_leaves_no_temp_file(tmp_path: Path):
    target = tmp_path / "config.toml"
    target.write_text("old", encoding="utf-8")

    config_write.atomic_write(target, "new\n")

    assert target.read_text(encoding="utf-8") == "new\n"
    assert [p.name for p in tmp_path.iterdir()] == ["config.toml"], "no temp file may linger"


def test_set_default_vault_flips_to_a_configured_vault(tmp_path: Path):
    cfg = tmp_path / "config.toml"
    config_write.upsert_vault(cfg, "main", "/data/main", make_default=True)
    config_write.upsert_vault(cfg, "research", "/data/research", make_default=False)

    config_write.set_default_vault(cfg, "research")

    data = _load(cfg)
    assert data["default_vault"] == "research"
    assert data["vaults"]["main"]["path"] == "/data/main", "sibling vault must survive"


def test_set_default_vault_rejects_an_unconfigured_vault(tmp_path: Path):
    cfg = tmp_path / "config.toml"
    config_write.upsert_vault(cfg, "main", "/data/main", make_default=True)

    with pytest.raises(KnoticaError) as exc:
        config_write.set_default_vault(cfg, "ghost")

    assert exc.value.code is ErrorCode.INVALID_ARGUMENT
    assert _load(cfg)["default_vault"] == "main", "a rejected switch must not change the config"


def test_a_key_that_needs_quoting_round_trips_byte_losslessly(tmp_path: Path):
    # The third axis, after the vault-name key and the vault-path value: an
    # ordinary key that is not a bare key. `[loop]` and `[gapfill]` knobs are
    # never typed back as a flag, so these are quoted on emission rather than
    # rejected -- but they must come back spelled exactly as they went in.
    cfg = tmp_path / "config.toml"
    original = {
        "schema_version": 1,
        "a key with spaces": "top-level",
        "loop": {"weird key": 1, "quoted.dotted": "kept flat"},
    }

    config_write.atomic_write(cfg, config_write.dump_config_toml(original))

    assert _load(cfg) == original


def test_a_dotted_key_is_quoted_rather_than_silently_nested():
    # The quiet half. Emitted bare, `quoted.dotted = "x"` parses -- as a nested
    # table -- so the config is restructured rather than round-tripped, and the
    # key the caller wrote is gone.
    dumped = config_write.dump_config_toml({"loop": {"a.b": 1}})

    assert tomllib.loads(dumped) == {"loop": {"a.b": 1}}


def test_a_key_needing_quotes_cannot_destroy_the_config_on_the_following_write(
    tmp_path: Path,
):
    # Emitted bare, `weird key = 1` does not parse at all, and `read_config`
    # answers a parse error with {} -- so the *next* write rebuilt the file
    # from nothing. Same amplifier the vault-name guard exists to close.
    cfg = tmp_path / "config.toml"
    config_write.upsert_vault(cfg, "main", "/data/main", make_default=True)
    data = config_write.read_config(cfg)
    data["loop"] = {"weird key": 1}
    config_write.atomic_write(cfg, config_write.dump_config_toml(data))

    config_write.upsert_vault(cfg, "later", "/data/later", make_default=False)

    written = _load(cfg)
    assert sorted(written["vaults"]) == ["later", "main"]
    assert written["loop"] == {"weird key": 1}


def test_a_vault_path_with_an_astral_character_survives_the_next_write(tmp_path: Path):
    # The key axis is guarded by `is_bare_key`; this is the value axis, and it
    # reaches the same amplifier. `json.dumps` at its default escapes an
    # astral-plane character as a UTF-16 surrogate pair, which TOML rejects --
    # so the config stopped parsing and the write after it rebuilt the file
    # from nothing, taking every other vault with it.
    cfg = tmp_path / "config.toml"
    emoji_path = "/data/\U0001f4da/vault"

    config_write.upsert_vault(cfg, "main", "/data/main", make_default=True)
    config_write.upsert_vault(cfg, "picto", emoji_path, make_default=False)
    config_write.upsert_vault(cfg, "later", "/data/later", make_default=False)

    data = _load(cfg)
    assert data["vaults"]["picto"]["path"] == emoji_path
    assert sorted(data["vaults"]) == ["later", "main", "picto"], (
        "an unparseable config is answered with {}, so the following write "
        "would silently rebuild it from nothing"
    )
    assert data["default_vault"] == "main"


# ---------------------------------------------------------------------------
# Registering the catalog: its entry and ``catalog_vault`` in one write
# ---------------------------------------------------------------------------


def _knowledge_config(path: Path) -> Path:
    """A configuration with one knowledge vault, the default, and a ``[loop]`` table."""
    path.write_text(
        'schema_version = 1\ndefault_vault = "kv"\n\n'
        '[vaults.kv]\npath = "/data/kv"\n\n'
        "[loop]\neval_min_interval_hours = 1\n",
        encoding="utf-8",
    )
    return path


def test_registering_the_catalog_writes_its_entry_and_names_it_the_catalog(tmp_path: Path):
    cfg = _knowledge_config(tmp_path / "config.toml")

    config_write.register_catalog(cfg, "cat", tmp_path / "cat")

    assert _load(cfg) == {
        "schema_version": 1,
        "default_vault": "kv",
        "catalog_vault": "cat",
        "vaults": {"kv": {"path": "/data/kv"}, "cat": {"path": str(tmp_path / "cat")}},
        "loop": {"eval_min_interval_hours": 1},
    }


def test_a_registered_catalog_reads_back_as_the_catalog_and_its_dump_is_a_fixed_point(
    tmp_path: Path,
):
    cfg = _knowledge_config(tmp_path / "config.toml")

    config_write.register_catalog(cfg, "cat", "/data/cat")

    written = cfg.read_text(encoding="utf-8")
    assert config_write.dump_config_toml(config_write.read_config(cfg)) == written
    assert config_mod.list_vaults(cfg)["catalog_vault"] == "cat"
    assert written.index('catalog_vault = "cat"') < written.index("[vaults.kv]"), (
        "the key is a top-level scalar, so it must precede every table header"
    )


def test_registering_the_catalog_creates_the_configuration_when_there_is_none(tmp_path: Path):
    cfg = tmp_path / "nested" / "config.toml"

    config_write.register_catalog(cfg, "cat", "/data/cat")

    assert _load(cfg) == {
        "schema_version": 1,
        "catalog_vault": "cat",
        "vaults": {"cat": {"path": "/data/cat"}},
    }


def test_the_other_writers_keep_the_registered_catalog(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from knotica.mcp_server import tools_vault

    cfg = _knowledge_config(tmp_path / "config.toml")
    config_write.register_catalog(cfg, "cat", "/data/cat")
    monkeypatch.setenv("KNOTICA_CONFIG", str(cfg))

    config_write.upsert_vault(cfg, "kv2", "/data/kv2", make_default=True)
    config_write.set_default_vault(cfg, "kv")
    tools_vault._write_loop_cadence_config({"eval_min_interval_hours": 4})

    data = _load(cfg)
    assert data["catalog_vault"] == "cat"
    assert data["default_vault"] == "kv"
    assert data["loop"] == {"eval_min_interval_hours": 4}
    assert set(data["vaults"]) == {"kv", "kv2", "cat"}


def test_a_failure_before_the_rename_leaves_the_configuration_as_it_was(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    cfg = _knowledge_config(tmp_path / "config.toml")
    before = cfg.read_bytes()

    def _fail(*_args: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(config_write.os, "replace", _fail)

    with pytest.raises(OSError):
        config_write.register_catalog(cfg, "cat", "/data/cat")

    assert cfg.read_bytes() == before
    assert [p.name for p in tmp_path.iterdir()] == ["config.toml"], "no temp file may linger"


def test_a_second_catalog_is_refused_naming_the_registered_one(tmp_path: Path):
    cfg = _knowledge_config(tmp_path / "config.toml")
    config_write.register_catalog(cfg, "cat", "/data/cat")
    before = cfg.read_bytes()

    with pytest.raises(KnoticaError) as exc:
        config_write.register_catalog(cfg, "cat2", "/data/cat2")

    assert exc.value.code is ErrorCode.INVALID_ARGUMENT
    assert exc.value.message == (
        "Creating the catalog failed because this machine already has one: cat."
    )
    assert exc.value.fix == (
        "Refresh it with vault action=catalog_build mode=apply; a machine has one catalog."
    )
    assert cfg.read_bytes() == before


def test_a_catalog_named_by_hand_with_no_entry_still_counts_as_registered(tmp_path: Path):
    cfg = tmp_path / "config.toml"
    cfg.write_text('catalog_vault = "ghost"\n\n[vaults.kv]\npath = "/data/kv"\n', encoding="utf-8")
    before = cfg.read_bytes()

    with pytest.raises(KnoticaError) as exc:
        config_write.register_catalog(cfg, "cat", "/data/cat")

    assert exc.value.message.endswith("already has one: ghost.")
    assert cfg.read_bytes() == before


def test_a_name_already_configured_is_refused_as_the_catalog(tmp_path: Path):
    cfg = _knowledge_config(tmp_path / "config.toml")
    before = cfg.read_bytes()

    with pytest.raises(KnoticaError) as exc:
        config_write.register_catalog(cfg, "kv", "/data/elsewhere")

    assert exc.value.code is ErrorCode.INVALID_ARGUMENT
    assert exc.value.message == (
        "Creating the catalog failed because kv is already a configured vault."
    )
    assert exc.value.fix == "Choose another name."
    assert cfg.read_bytes() == before


def test_a_catalog_name_with_a_dot_is_refused_by_the_bare_key_guard(tmp_path: Path):
    cfg = _knowledge_config(tmp_path / "config.toml")
    before = cfg.read_bytes()

    with pytest.raises(KnoticaError) as exc:
        config_write.register_catalog(cfg, "my.catalog", "/data/cat")

    assert exc.value.code is ErrorCode.INVALID_ARGUMENT
    assert "[A-Za-z0-9_-]+" in exc.value.message
    assert cfg.read_bytes() == before


def test_registering_the_catalog_drops_comments_as_every_writer_does(tmp_path: Path):
    # Stated, not endorsed: the dumper never kept a comment, and this writer is no exception.
    cfg = tmp_path / "config.toml"
    cfg.write_text('# my vaults\n[vaults.kv]\npath = "/data/kv"\n', encoding="utf-8")

    config_write.register_catalog(cfg, "cat", "/data/cat")

    assert "#" not in cfg.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# The catalog is never made the default vault
# ---------------------------------------------------------------------------

_CATALOG_AS_DEFAULT = (
    "Making cat the default vault failed because it is the catalog, which holds nothing to work in."
)
_CHOOSE_A_KNOWLEDGE_VAULT = "Choose a knowledge vault: vault action=list names them."


def _config_with_a_catalog(path: Path) -> Path:
    config_write.register_catalog(_knowledge_config(path), "cat", "/data/cat")
    return path


def test_switching_the_default_to_the_catalog_is_refused_leaving_the_file_as_it_was(
    tmp_path: Path,
):
    cfg = _config_with_a_catalog(tmp_path / "config.toml")
    before = cfg.read_bytes()

    with pytest.raises(KnoticaError) as exc:
        config_write.set_default_vault(cfg, "cat")

    assert exc.value.code is ErrorCode.INVALID_ARGUMENT
    assert exc.value.message == _CATALOG_AS_DEFAULT
    assert exc.value.fix == _CHOOSE_A_KNOWLEDGE_VAULT
    assert cfg.read_bytes() == before


def test_upserting_the_catalog_as_the_default_is_refused_leaving_the_file_as_it_was(
    tmp_path: Path,
):
    cfg = _config_with_a_catalog(tmp_path / "config.toml")
    before = cfg.read_bytes()

    with pytest.raises(KnoticaError) as exc:
        config_write.upsert_vault(cfg, "cat", "/data/elsewhere", make_default=True)

    assert exc.value.code is ErrorCode.INVALID_ARGUMENT
    assert exc.value.message == _CATALOG_AS_DEFAULT
    assert exc.value.fix == _CHOOSE_A_KNOWLEDGE_VAULT
    assert cfg.read_bytes() == before


def test_a_knowledge_vault_still_becomes_the_default_with_a_catalog_registered(tmp_path: Path):
    cfg = _config_with_a_catalog(tmp_path / "config.toml")

    config_write.upsert_vault(cfg, "kv2", "/data/kv2", make_default=True)
    after_upsert = _load(cfg)["default_vault"]
    config_write.set_default_vault(cfg, "kv")

    assert (after_upsert, _load(cfg)["default_vault"]) == ("kv2", "kv")
    assert _load(cfg)["catalog_vault"] == "cat"


def test_a_default_set_by_hand_to_the_catalog_is_kept_by_writes_that_do_not_move_it(
    tmp_path: Path,
):
    cfg = _config_with_a_catalog(tmp_path / "config.toml")
    data = config_write.read_config(cfg)
    data["default_vault"] = "cat"
    config_write.atomic_write(cfg, config_write.dump_config_toml(data))

    config_write.upsert_vault(cfg, "kv2", "/data/kv2", make_default=False)

    assert _load(cfg)["default_vault"] == "cat", "no writer rewrites a person's own default"


# No writer leaves a second entry on the catalog's folder
# ---------------------------------------------------------------------------


def _config_with_a_catalog_on_disk(tmp_path: Path) -> tuple[Path, Path]:
    """A knowledge vault and a catalog ``cat`` whose folder exists; the file and the folder."""
    folder = tmp_path / "cat"
    folder.mkdir()
    cfg = _knowledge_config(tmp_path / "config.toml")
    config_write.register_catalog(cfg, "cat", folder)
    return cfg, folder


def _refused(write: object) -> KnoticaError:
    with pytest.raises(KnoticaError) as exc:
        write()  # type: ignore[operator]
    assert exc.value.code is ErrorCode.INVALID_ARGUMENT
    return exc.value


def test_adding_the_catalogs_name_again_is_refused_leaving_the_file_as_it_was(
    tmp_path: Path,
):
    cfg, _folder = _config_with_a_catalog_on_disk(tmp_path)
    before = cfg.read_bytes()

    refusal = _refused(
        lambda: config_write.upsert_vault(cfg, "cat", "/data/elsewhere", make_default=False)
    )

    assert refusal.message == "Adding cat failed because it is the catalog."
    assert refusal.fix == (
        "Choose another name; the catalog's entry is written once, by creating the catalog."
    )
    assert cfg.read_bytes() == before


def test_adding_an_entry_on_the_catalogs_folder_is_refused_leaving_the_file_as_it_was(
    tmp_path: Path,
):
    cfg, folder = _config_with_a_catalog_on_disk(tmp_path)
    link = tmp_path / "link-to-the-catalog"
    link.symlink_to(folder, target_is_directory=True)
    before = cfg.read_bytes()

    refusal = _refused(lambda: config_write.upsert_vault(cfg, "alias", link, make_default=False))

    assert refusal.message == f"Adding alias failed because {link} is the catalog's folder (cat)."
    assert refusal.fix == (
        "Choose a knowledge vault's folder; read the catalog with search or read_page and"
        " vault=cat."
    )
    assert cfg.read_bytes() == before


def test_an_entry_on_the_catalogs_folder_asked_to_be_the_default_is_refused_naming_the_folder(
    tmp_path: Path,
):
    cfg, folder = _config_with_a_catalog_on_disk(tmp_path)
    before = cfg.read_bytes()

    refusal = _refused(lambda: config_write.upsert_vault(cfg, "alias", folder, make_default=True))

    assert refusal.message == f"Adding alias failed because {folder} is the catalog's folder (cat)."
    assert cfg.read_bytes() == before


def test_switching_the_default_to_an_entry_on_the_catalogs_folder_is_refused(tmp_path: Path):
    cfg, folder = _config_with_a_catalog_on_disk(tmp_path)
    data = config_write.read_config(cfg)
    data["vaults"]["alias"] = {"path": str(folder)}
    config_write.atomic_write(cfg, config_write.dump_config_toml(data))
    before = cfg.read_bytes()

    refusal = _refused(lambda: config_write.set_default_vault(cfg, "alias"))

    assert refusal.message == (
        "Making alias the default vault failed because it is the catalog, "
        "which holds nothing to work in."
    )
    assert refusal.fix == _CHOOSE_A_KNOWLEDGE_VAULT
    assert cfg.read_bytes() == before


def test_the_check_answers_what_the_writer_would_and_writes_nothing(tmp_path: Path):
    cfg, folder = _config_with_a_catalog_on_disk(tmp_path)
    before = cfg.read_bytes()

    for name, path, make_default in (
        ("cat", "/data/elsewhere", False),
        ("cat", "/data/elsewhere", True),
        ("alias", folder, False),
        ("alias", folder, True),
    ):
        checked = _refused(
            lambda: config_write.refuse_an_entry_on_the_catalog(
                cfg, name, path, make_default=make_default
            )
        )
        written = _refused(
            lambda: config_write.upsert_vault(cfg, name, path, make_default=make_default)
        )
        assert (checked.message, checked.fix) == (written.message, written.fix)
    config_write.refuse_an_entry_on_the_catalog(cfg, "kv2", "/data/kv2", make_default=True)
    assert cfg.read_bytes() == before


def test_with_no_catalog_registered_the_check_stats_no_vaults_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    cfg = _knowledge_config(tmp_path / "config.toml")
    stats: list[object] = []
    real_stat = config_write.os.stat

    def _spy(path: object, *args: object, **kwargs: object) -> object:
        stats.append(path)
        return real_stat(path, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(config_write.os, "stat", _spy)
    config_write.refuse_an_entry_on_the_catalog(cfg, "kv2", tmp_path, make_default=True)

    assert [path for path in stats if Path(str(path)) != cfg] == [], "only the file is read"
