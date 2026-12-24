"""Behavioral tests for the ``vault`` dispatcher (config-level KB switching).

Tested at the payload-builder layer (the functions the dispatcher routes to
verbatim). Config side effects run against the redirected ``vault_config`` /
``unconfigured_env`` fixtures; credential env vars are controlled per test so
the headless report is deterministic regardless of the host's real environment.
"""

from __future__ import annotations

import functools
from collections.abc import Callable
from pathlib import Path

import pytest

from knotica.core import config as config_mod
from knotica.core import config_write
from knotica.core.config import ConfigDiagnosis, ConfigState, ResolvedVault
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.evals.llm import API_KEY_ENV_VAR, OAUTH_TOKEN_ENV_VAR
from knotica.mcp_server import tools_dispatch_vault as vd
from support.dispatch import build_dispatch_server, call_tool, payload_of
from support.principal import TEST_PRINCIPAL

_create_payload = functools.partial(vd._create_payload, principal=TEST_PRINCIPAL)


def _clear_creds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(OAUTH_TOKEN_ENV_VAR, raising=False)
    monkeypatch.delenv(API_KEY_ENV_VAR, raising=False)


# ---------------------------------------------------------------------------
# list / status (integration through config.toml)
# ---------------------------------------------------------------------------


def test_list_reports_configured_vaults_and_default(vault_config: Path) -> None:
    payload = vd._list_payload()

    assert payload["default_vault"] == "main"
    assert [v["name"] for v in payload["vaults"]] == ["main"]
    assert payload["vaults"][0]["ready"] is True


def test_status_reports_ready_active_vault_and_clean_misconfig_in_lean_mode(
    vault_config: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_creds(monkeypatch)

    payload = vd._status_payload()

    assert payload["config_state"] == "READY"
    assert payload["active_vault"]["name"] == "main"
    assert payload["active_vault"]["ready"] is True
    assert payload["headless"]["credential_mode"] == "none"
    assert payload["misconfig"] == [], "a ready lean host has nothing to flag"


def test_status_flags_an_unconfigured_host(
    unconfigured_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_creds(monkeypatch)

    payload = vd._status_payload()

    assert payload["config_state"] == ConfigState.UNCONFIGURED.value
    assert payload["active_vault"]["ready"] is False
    assert payload["misconfig"], "an unconfigured host must surface a misconfig message"


# ---------------------------------------------------------------------------
# use
# ---------------------------------------------------------------------------


def test_use_switches_the_active_vault(vault_config: Path, template_vault: Path) -> None:
    config_write.upsert_vault(
        config_mod.config_file_path(), "research", template_vault, make_default=False
    )

    payload = vd._use_payload("research")

    assert payload["active_vault"] == "research"
    assert payload["ready"] is True
    assert config_mod.list_vaults()["default_vault"] == "research"


def test_use_rejects_an_unknown_vault(vault_config: Path) -> None:
    with pytest.raises(KnoticaError) as exc:
        vd._use_payload("ghost")

    assert exc.value.code is ErrorCode.INVALID_ARGUMENT
    assert config_mod.list_vaults()["default_vault"] == "main", "default must not move"


def test_use_requires_a_name(vault_config: Path) -> None:
    with pytest.raises(KnoticaError) as exc:
        vd._use_payload("   ")

    assert exc.value.code is ErrorCode.INVALID_ARGUMENT


# ---------------------------------------------------------------------------
# add
# ---------------------------------------------------------------------------


def test_add_registers_a_vault_without_switching(vault_config: Path, template_vault: Path) -> None:
    payload = vd._add_payload("research", str(template_vault), make_default=False)

    assert payload["name"] == "research"
    assert payload["made_default"] is False
    assert payload["ready"] is True
    catalog = config_mod.list_vaults()
    assert catalog["default_vault"] == "main"
    assert {v["name"] for v in catalog["vaults"]} == {"main", "research"}


def test_add_with_make_default_switches_active(vault_config: Path, template_vault: Path) -> None:
    vd._add_payload("research", str(template_vault), make_default=True)

    assert config_mod.list_vaults()["default_vault"] == "research"


def test_add_requires_a_name(vault_config: Path, template_vault: Path) -> None:
    with pytest.raises(KnoticaError):
        vd._add_payload("", str(template_vault), make_default=False)


def test_add_requires_a_path(vault_config: Path) -> None:
    with pytest.raises(KnoticaError):
        vd._add_payload("research", "   ", make_default=False)


def test_add_rejects_a_name_that_is_not_a_toml_bare_key(
    vault_config: Path, template_vault: Path
) -> None:
    """A space or a dot in the name corrupts config.toml at the write seam."""
    with pytest.raises(KnoticaError) as exc:
        vd._add_payload("my vault", str(template_vault), make_default=False)

    assert exc.value.code is ErrorCode.INVALID_ARGUMENT
    assert "[A-Za-z0-9_-]+" in exc.value.message, "the error must name the allowed characters"
    catalog = config_mod.list_vaults()
    assert {v["name"] for v in catalog["vaults"]} == {"main"}, "the config must be untouched"


def test_add_rejects_a_dotted_name_that_would_register_a_phantom_vault(
    vault_config: Path, template_vault: Path
) -> None:
    with pytest.raises(KnoticaError) as exc:
        vd._add_payload("my.vault", str(template_vault), make_default=False)

    assert exc.value.code is ErrorCode.INVALID_ARGUMENT
    assert {v["name"] for v in config_mod.list_vaults()["vaults"]} == {"main"}


# ---------------------------------------------------------------------------
# create
# ---------------------------------------------------------------------------


def test_create_scaffolds_and_registers_a_new_vault(vault_config: Path, tmp_path: Path) -> None:
    target = tmp_path / "new-vault"

    payload = _create_payload("scratch", str(target), "", make_default=False)

    assert payload["name"] == "scratch"
    assert payload["created"] is True
    assert payload["made_default"] is False
    assert payload["ready"] is True
    assert (target / "SCHEMA.md").is_file()
    assert (target / ".git").is_dir()
    catalog = config_mod.list_vaults()
    assert catalog["default_vault"] == "main"
    assert {v["name"] for v in catalog["vaults"]} == {"main", "scratch"}


def test_create_with_make_default_switches_active(vault_config: Path, tmp_path: Path) -> None:
    target = tmp_path / "new-vault"

    _create_payload("scratch", str(target), "", make_default=True)

    assert config_mod.list_vaults()["default_vault"] == "scratch"


def test_create_requires_a_name(vault_config: Path, tmp_path: Path) -> None:
    with pytest.raises(KnoticaError):
        _create_payload("", str(tmp_path / "new-vault"), "", make_default=False)


def test_create_requires_a_path(vault_config: Path) -> None:
    with pytest.raises(KnoticaError):
        _create_payload("scratch", "   ", "", make_default=False)


def test_create_rejects_an_invalid_name_before_scaffolding_anything(
    vault_config: Path, tmp_path: Path
) -> None:
    """The name check must precede the scaffold, or a rejected create still writes.

    ``create`` is the one action with a filesystem side effect ahead of the config
    write, so validating late would leave an orphan vault on disk that no config
    entry points at.
    """
    target = tmp_path / "new-vault"

    with pytest.raises(KnoticaError) as exc:
        _create_payload("my vault", str(target), "", make_default=False)

    assert exc.value.code is ErrorCode.INVALID_ARGUMENT
    assert not target.exists(), "nothing may be scaffolded for a name that cannot be registered"


def test_create_rejects_clobbering_a_non_empty_non_vault_directory(
    vault_config: Path, tmp_path: Path
) -> None:
    target = tmp_path / "not-a-vault"
    target.mkdir()
    (target / "unrelated.txt").write_text("pre-existing content", encoding="utf-8")

    with pytest.raises(KnoticaError) as exc:
        _create_payload("scratch", str(target), "", make_default=False)

    assert exc.value.code is ErrorCode.INVALID_ARGUMENT
    catalog_names = {v["name"] for v in config_mod.list_vaults()["vaults"]}
    assert "scratch" not in catalog_names, "a failed scaffold must not register the vault"


def test_create_produces_a_bare_vault_without_the_demo_topic(
    vault_config: Path, tmp_path: Path
) -> None:
    target = tmp_path / "decision-making"

    _create_payload("decision-making", str(target), "choices", make_default=False)

    assert (target / "choices" / "SCHEMA.md").is_file(), "the requested topic is seeded"
    assert not (target / "agentic-systems").exists(), (
        "a dashboard-created KB must be bare — no packaged demo topic"
    )
    assert not (target / "sources" / "agentic-systems").exists()


# ---------------------------------------------------------------------------
# the catalog is never made the default
# ---------------------------------------------------------------------------

_CATALOG_AS_DEFAULT = (
    "Making cat the default vault failed because it is the catalog, which holds nothing to work in."
)


@pytest.fixture
def catalog_registered(vault_config: Path, tmp_path: Path) -> Path:
    """``vault_config`` with a catalog ``cat`` registered beside ``main``; returns the config."""
    config_write.register_catalog(vault_config, "cat", tmp_path / "cat")
    return vault_config


def _refusal_of(route: Callable[[], object]) -> KnoticaError:
    with pytest.raises(KnoticaError) as exc:
        route()
    return exc.value


@pytest.mark.parametrize(
    "route",
    [
        pytest.param(lambda folder: vd._use_payload("cat"), id="use"),
        pytest.param(lambda folder: vd._add_payload("cat", str(folder), True), id="add"),
        pytest.param(
            lambda folder: _create_payload("cat", str(folder), "", make_default=True), id="create"
        ),
    ],
)
def test_no_action_makes_the_catalog_the_default_and_the_configuration_is_unchanged(
    catalog_registered: Path, tmp_path: Path, route: Callable[[Path], object]
) -> None:
    before = catalog_registered.read_bytes()

    refusal = _refusal_of(lambda: route(tmp_path / "elsewhere"))

    assert refusal.code is ErrorCode.INVALID_ARGUMENT
    assert refusal.message == _CATALOG_AS_DEFAULT
    assert refusal.fix == "Choose a knowledge vault: vault action=list names them."
    assert catalog_registered.read_bytes() == before


def test_use_of_a_knowledge_vault_works_with_a_catalog_registered(
    catalog_registered: Path, template_vault: Path
) -> None:
    config_write.upsert_vault(catalog_registered, "research", template_vault, make_default=False)

    payload = vd._use_payload("research")

    assert payload["ready"] is True
    assert config_mod.list_vaults()["default_vault"] == "research"
    assert config_mod.list_vaults()["catalog_vault"] == "cat"


def test_add_and_create_make_a_knowledge_vault_the_default_with_a_catalog_registered(
    catalog_registered: Path, template_vault: Path, tmp_path: Path
) -> None:
    vd._add_payload("research", str(template_vault), True)
    after_add = config_mod.list_vaults()["default_vault"]

    _create_payload("scratch", str(tmp_path / "new-vault"), "", make_default=True)

    assert (after_add, config_mod.list_vaults()["default_vault"]) == ("research", "scratch")
    assert config_mod.list_vaults()["catalog_vault"] == "cat"


def test_a_default_set_by_hand_to_the_catalog_is_left_alone_until_a_person_uses_another(
    catalog_registered: Path, template_vault: Path
) -> None:
    data = config_write.read_config(catalog_registered)
    data["default_vault"] = "cat"
    config_write.atomic_write(catalog_registered, config_write.dump_config_toml(data))

    vd._add_payload("research", str(template_vault), False)
    kept = config_mod.list_vaults()["default_vault"]
    vd._use_payload("main")

    assert (kept, config_mod.list_vaults()["default_vault"]) == ("cat", "main")


# ---------------------------------------------------------------------------
# headless status + misconfig (pure units, env/deps controlled)
# ---------------------------------------------------------------------------


def test_headless_credential_mode_prefers_oauth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(OAUTH_TOKEN_ENV_VAR, "tok")
    monkeypatch.setenv(API_KEY_ENV_VAR, "key")

    assert vd._headless_status()["credential_mode"] == "oauth"


def test_headless_credential_mode_falls_back_to_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(OAUTH_TOKEN_ENV_VAR, raising=False)
    monkeypatch.setenv(API_KEY_ENV_VAR, "key")

    assert vd._headless_status()["credential_mode"] == "api_key"


def test_headless_credential_mode_is_none_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_creds(monkeypatch)

    status = vd._headless_status()
    assert status["credential_mode"] == "none"
    assert status["ready"] is False


def _ready_diag() -> ConfigDiagnosis:
    return ConfigDiagnosis(
        state=ConfigState.READY,
        detail="ready",
        remediation="",
        vault=ResolvedVault(name="main", path=Path("/v")),
    )


def test_misconfig_empty_when_config_ready_and_headless_consistent() -> None:
    catalog = {
        "default_vault": "main",
        "catalog_vault": "",
        "vaults": [{"name": "main", "path": "/v", "ready": True}],
    }
    headless = {"credential_mode": "none", "deps_installed": False}

    assert vd._collect_misconfig(_ready_diag(), catalog, headless) == []


def test_misconfig_flags_credential_present_but_deps_missing() -> None:
    catalog = {
        "default_vault": "main",
        "catalog_vault": "",
        "vaults": [{"name": "main", "path": "/v", "ready": True}],
    }
    headless = {"credential_mode": "api_key", "deps_installed": False}

    issues = vd._collect_misconfig(_ready_diag(), catalog, headless)

    assert any("anthropic/dspy" in message for message in issues)


def test_misconfig_flags_a_not_ready_configured_vault() -> None:
    catalog = {
        "default_vault": "main",
        "catalog_vault": "",
        "vaults": [{"name": "broken", "path": "/nope", "ready": False, "detail": "no SCHEMA.md"}],
    }
    headless = {"credential_mode": "none", "deps_installed": False}

    issues = vd._collect_misconfig(_ready_diag(), catalog, headless)

    assert any("broken" in message for message in issues)


def test_validate_action_rejects_an_unknown_action() -> None:
    with pytest.raises(KnoticaError) as exc:
        vd._validate_action("frobnicate")

    assert exc.value.code is ErrorCode.INVALID_ARGUMENT


# ---------------------------------------------------------------------------
# no action leaves a second entry on the catalog's folder, nor makes a folder first
# ---------------------------------------------------------------------------


@pytest.fixture
def catalog_on_disk(vault_config: Path, tmp_path: Path) -> Path:
    """``vault_config`` with a catalog ``cat`` registered on an empty folder; returns the folder."""
    folder = tmp_path / "cat"
    folder.mkdir()
    config_write.register_catalog(vault_config, "cat", folder)
    return folder


def _add(name: str, path: Path, make_default: bool) -> object:
    return vd._add_payload(name, str(path), make_default)


def _create(name: str, path: Path, make_default: bool) -> object:
    return _create_payload(name, str(path), "", make_default=make_default)


@pytest.mark.parametrize("make_default", [False, True], ids=["registered", "made-default"])
@pytest.mark.parametrize("route", [_add, _create], ids=["add", "create"])
def test_add_and_create_refuse_the_catalogs_name_and_create_no_folder(
    catalog_on_disk: Path,
    vault_config: Path,
    tmp_path: Path,
    route: Callable[[str, Path, bool], object],
    make_default: bool,
) -> None:
    before = vault_config.read_bytes()
    elsewhere = tmp_path / "elsewhere"

    refusal = _refusal_of(lambda: route("cat", elsewhere, make_default))

    assert refusal.code is ErrorCode.INVALID_ARGUMENT
    expected = (
        _CATALOG_AS_DEFAULT if make_default else "Adding cat failed because it is the catalog."
    )
    assert refusal.message == expected
    assert vault_config.read_bytes() == before
    assert not elsewhere.exists(), "no folder is made before the refusal"


@pytest.mark.parametrize("route", [_add, _create], ids=["add", "create"])
def test_add_and_create_refuse_the_catalogs_folder_and_scaffold_nothing_in_it(
    catalog_on_disk: Path,
    vault_config: Path,
    route: Callable[[str, Path, bool], object],
) -> None:
    before = vault_config.read_bytes()

    refusal = _refusal_of(lambda: route("alias", catalog_on_disk, False))

    assert refusal.code is ErrorCode.INVALID_ARGUMENT
    assert refusal.message == (
        f"Adding alias failed because {catalog_on_disk} is the catalog's folder (cat)."
    )
    assert "vault=cat" in refusal.fix
    assert vault_config.read_bytes() == before
    assert list(catalog_on_disk.iterdir()) == [], "nothing is scaffolded in the catalog's folder"


def test_misconfig_names_a_default_set_by_hand_to_the_catalogs_folder_and_the_catalog() -> None:
    listing = {
        "default_vault": "alias",
        "catalog_vault": "cat",
        "vaults": [
            {"name": "alias", "path": "/c", "ready": True},
            {"name": "cat", "path": "/c", "ready": True},
        ],
    }
    headless = {"credential_mode": "none", "deps_installed": False}

    issues = vd._collect_misconfig(_ready_diag(), listing, headless, aliases=frozenset({"alias"}))

    assert len(issues) == 1, issues
    assert "'alias'" in issues[0] and "(cat)" in issues[0]
    assert "choose a knowledge vault" in issues[0]


# ---------------------------------------------------------------------------
# the charter's, the catalog's and the check's actions are routed to their answers
# ---------------------------------------------------------------------------


def _routed(action: str, **arguments: object) -> dict[str, object]:
    call: dict[str, object] = {
        "name": "",
        "path": "",
        "make_default": False,
        "topic": "",
        "declaration": ("", "", ""),
    }
    return vd._dispatch(action, **{**call, **arguments})  # type: ignore[arg-type]


def test_the_actions_read_first_then_the_steps_acts_by_class_then_the_admin_acts() -> None:
    assert vd._ACTIONS == (
        "list",
        "overview",
        "status",
        "coverage",
        "charter_read",
        "charter",
        "catalog_build",
        "catalog_create",
        "use",
        "add",
        "create",
    )


def test_coverage_with_no_catalog_answers_so_and_routes_with_one_vault(vault_config: Path) -> None:
    payload = _routed("coverage", question="what does workflow memory store")

    assert (payload["state"], payload["reason"]) == ("no_catalog", "not_built")


def test_the_description_says_coverage_sends_a_named_vault_to_be_searched_first() -> None:
    said = vd._VAULT_DISPATCH_DESCRIPTION

    assert "search the home or nearest vault it names first" in said
    assert "answer only from its pages" in said
    assert "gap report ready to offer" in said


def test_charter_read_answers_the_named_vaults_charter(vault_config: Path) -> None:
    payload = _routed("charter_read", name="main")

    assert payload["vault"] == "main"


def test_the_charters_dry_run_with_nothing_drafted_writes_nothing(vault_config: Path) -> None:
    payload = _routed("charter", name="main", mode="dry-run")

    assert (payload["mode"], payload["would_commit"]) == ("dry-run", False)


def test_the_build_with_no_catalog_answers_the_offer(vault_config: Path) -> None:
    payload = _routed("catalog_build", mode="dry-run")

    assert (payload["state"], "offer" in payload) == ("no_catalog", True)


def test_creating_the_catalog_in_a_dry_run_makes_nothing(
    vault_config: Path, tmp_path: Path
) -> None:
    folder = tmp_path / "the-catalog"

    payload = _routed("catalog_create", name="the-catalog", path=str(folder))

    assert (payload["would_create"], folder.exists()) == (True, False)


def test_the_published_tool_called_with_no_mode_is_a_dry_run(
    vault_config: Path, tmp_path: Path
) -> None:
    folder = tmp_path / "the-catalog"
    server = build_dispatch_server(vd.register_dispatch_vault_tools)
    call = {"action": "catalog_create", "name": "the-catalog", "path": str(folder)}

    payload = payload_of(call_tool(server, "vault", call))

    assert (payload["would_create"], folder.exists()) == (True, False)


@pytest.mark.parametrize("kind", ["agent", "gate", "policy"])
def test_creating_the_catalog_as_a_non_person_is_refused_where_it_writes(
    vault_config: Path, tmp_path: Path, kind: str
) -> None:
    folder = tmp_path / "the-catalog"

    with pytest.raises(KnoticaError) as refused:
        _routed(
            "catalog_create",
            name="the-catalog",
            path=str(folder),
            mode="apply",
            declaration=(kind, "somebody", "mcp"),
        )

    assert (refused.value.code, folder.exists()) == (ErrorCode.ACCESS_DENIED, False)
