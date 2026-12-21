"""Resolution lets only search, read_page and the vault's status open the catalog.

The catalog here is a folder made by hand (its ``SCHEMA.md``, one listing page and its own git)
registered as ``catalog_vault`` beside the knowledge vault ``main``; no build has stamped it yet.
Every other published tool and billed command, given the catalog's name as its vault or reaching
it as a default set by hand, is refused before it reads, asks a model or bills, and writes
nothing. ``vault`` with ``list`` names the catalog, ``wiki_status`` never offers it, and a
default set by hand to it is reported in ``misconfig``, never rewritten.
"""

from __future__ import annotations

import hashlib
import socket
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from support.dispatch import build_full_server, call_tool, payload_of
from support.vault import run_git

import knotica.cli as cli_mod
from knotica.cli.common import UNCONFIGURED_MESSAGE
from knotica.evals import llm
from knotica.evals.llm import API_KEY_ENV_VAR, Completion, FakeLLMClient, TokenUsage
from knotica.mcp_server import tools_dispatch_vault

CATALOG = "cat"
KNOWLEDGE = "main"
#: The folder the catalog lists its vaults under: a topic-shaped name a caller could pass.
CATALOGS_FOLDER = "vaults"
#: A word only the catalog's listing page holds, so a hit on it comes from the catalog.
LISTING_WORD = "quokka"
LISTING_PAGE = f"{KNOWLEDGE}/vault"


# --- the machine: one knowledge vault and a catalog made by hand ------------------------------


@pytest.fixture
def catalog(vault_config: Path, template_vault: Path, tmp_path: Path) -> Path:
    """A hand-made catalog folder registered beside ``main``, which stays the default."""
    folder = tmp_path / CATALOG
    page = folder / CATALOGS_FOLDER / f"{LISTING_PAGE}.md"
    page.parent.mkdir(parents=True)
    (folder / "SCHEMA.md").write_text("# The catalog\n", "utf-8")
    page.write_text(f"# main\n\nOdd mammals: the {LISTING_WORD}.\n", "utf-8")
    for arguments in (
        ("init",),
        ("config", "user.name", "knotica-tests"),
        ("config", "user.email", "tests@knotica.invalid"),
        ("config", "commit.gpgsign", "false"),
        ("add", "-A"),
        ("commit", "-m", "catalog: made by hand"),
    ):
        run_git(folder, *arguments)
    _write_config(vault_config, default=KNOWLEDGE, knowledge=template_vault, catalog=folder)
    return folder


def _write_config(file: Path, *, default: str, knowledge: Path, catalog: Path) -> None:
    file.write_text(
        f'schema_version = 1\ndefault_vault = "{default}"\ncatalog_vault = "{CATALOG}"\n\n'
        f'[vaults.{KNOWLEDGE}]\npath = "{knowledge}"\n\n[vaults.{CATALOG}]\npath = "{catalog}"\n',
        "utf-8",
    )


def _default_by_hand(config: Path, name: str) -> None:
    text = config.read_text("utf-8")
    config.write_text(text.replace('default_vault = "main"', f'default_vault = "{name}"'), "utf-8")


#: The two ways a unit reaches the catalog: named as its vault, or as a default set by hand.
REACHED = ["named", "default-set-by-hand"]


def _reach(config: Path, reached: str) -> dict[str, str]:
    """The ``vault`` argument that names the catalog, or none once the default names it."""
    if reached == "named":
        return {"vault": CATALOG}
    _default_by_hand(config, CATALOG)
    return {}


@pytest.fixture
def fake_model(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeLLMClient]:
    """Every model client knotica builds is one fake; a credential is set; no network opens.

    The credential is a placeholder so that no unit stops at a missing credential before it
    reaches resolution: the refusal under test must be resolution's.
    """
    fake = FakeLLMClient(Completion(text="unused", usage=TokenUsage(1, 1)))
    knotica_modules = [m for n, m in list(sys.modules.items()) if n.startswith("knotica") and m]
    for module in knotica_modules:
        if getattr(module, "AnthropicClient", None) is llm.AnthropicClient:
            monkeypatch.setattr(module, "AnthropicClient", lambda *_a, **_k: fake)
    monkeypatch.setenv(API_KEY_ENV_VAR, "placeholder-never-sent")
    real_connect = socket.socket.connect

    def _refuse_the_network(sock: socket.socket, address: Any) -> None:
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            raise RuntimeError("a resolution test opened a network connection")
        real_connect(sock, address)

    monkeypatch.setattr(socket.socket, "connect", _refuse_the_network)
    yield fake


def _written(config: Path, *folders: Path) -> tuple[bytes, list[Any]]:
    """The configuration's bytes, and each folder's files (ignored ones too), HEAD and status."""
    states: list[Any] = []
    for folder in folders:
        files = {
            str(path.relative_to(folder)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(folder.rglob("*"))
            if path.is_file() and ".git" not in path.relative_to(folder).parts
        }
        head = run_git(folder, "rev-parse", "HEAD").strip()
        states.append((files, head, run_git(folder, "status", "--porcelain")))
    return config.read_bytes(), states


# --- every published tool but the three, named with the catalog or reaching it by default -----

TOOL_UNITS: list[Any] = [
    pytest.param("list_topics", {}, id="list_topics"),
    pytest.param("list_links", {"topic": CATALOGS_FOLDER, "page": LISTING_PAGE}, id="list_links"),
    pytest.param("wiki_status", {}, id="wiki_status-default-view"),
    pytest.param("wiki_status", {"view": "scope"}, id="wiki_status-scope"),
    pytest.param("tend", {"action": "lint_check"}, id="lint_check"),
    pytest.param(
        "query", {"question": f"What is a {LISTING_WORD}?", "topic": CATALOGS_FOLDER}, id="query"
    ),
    pytest.param(
        "write_page",
        {"topic": CATALOGS_FOLDER, "page": "p", "content": "# p\n", "summary": "s"},
        id="write_page",
    ),
    pytest.param(
        "store_source",
        {
            "topic": CATALOGS_FOLDER,
            "citation_key": "x2024",
            "title": "t",
            "content": "c",
            "source_url": "https://example.invalid",
        },
        id="store_source",
    ),
    pytest.param(
        "gap_report", {"topic": CATALOGS_FOLDER, "question": "What is missing?"}, id="gap_report"
    ),
    pytest.param("learn", {"action": "create_topic", "topic": "fresh"}, id="create_topic"),
    pytest.param(
        "fill",
        {"action": "source_ingest_submit", "topic": CATALOGS_FOLDER, "suggestion_id": "s1"},
        id="source_ingest_submit",
    ),
    pytest.param(
        "fill", {"action": "gapfill_discover", "topic": CATALOGS_FOLDER}, id="gapfill_discover"
    ),
    pytest.param(
        "improve",
        {"action": "compile", "compile_action": "run", "topic": CATALOGS_FOLDER},
        id="compile-run",
    ),
    pytest.param(
        "improve",
        {"action": "datasets", "datasets_action": "bootstrap", "topic": CATALOGS_FOLDER},
        id="datasets-bootstrap",
    ),
    pytest.param(
        "improve",
        {"action": "datasets", "datasets_action": "bootstrap_train", "topic": CATALOGS_FOLDER},
        id="datasets-bootstrap_train",
    ),
    pytest.param(
        "improve",
        {"action": "goals", "goals_action": "check", "topic": CATALOGS_FOLDER},
        id="goals-check",
    ),
    pytest.param(
        "improve",
        {"action": "loop", "loop_action": "run_once", "topic": CATALOGS_FOLDER},
        id="loop-run_once",
    ),
    pytest.param(
        "improve",
        {"action": "loop", "loop_action": "run_eval", "topic": CATALOGS_FOLDER},
        id="loop-run_eval",
    ),
]


@pytest.fixture(scope="module")
def server() -> Any:
    """The published server; it resolves the configuration per call, so one serves every test."""
    return build_full_server()


@pytest.mark.parametrize("reached", REACHED)
@pytest.mark.parametrize(("tool", "arguments"), TOOL_UNITS)
def test_every_other_tool_is_refused_before_it_reads_asks_a_model_or_writes(
    tool: str,
    arguments: dict[str, Any],
    reached: str,
    server: Any,
    catalog: Path,
    template_vault: Path,
    vault_config: Path,
    fake_model: FakeLLMClient,
) -> None:
    named = _reach(vault_config, reached)
    before = _written(vault_config, catalog, template_vault)

    error = payload_of(call_tool(server, tool, {**arguments, **named}))["error"]

    assert error["code"] == "INVALID_ARGUMENT", error
    assert f"Using {CATALOG} as the vault failed because it is the catalog" in error["message"]
    assert "knowledge vault" in error["fix"], error
    assert fake_model.calls == [], "a model was asked"
    assert _written(vault_config, catalog, template_vault) == before


# --- the three that open it ---------------------------------------------------------------------


@pytest.mark.parametrize("reached", REACHED)
def test_search_and_read_page_answer_from_the_catalog(
    reached: str, server: Any, catalog: Path, vault_config: Path, template_vault: Path
) -> None:
    named = _reach(vault_config, reached)
    before = _written(vault_config, catalog, template_vault)

    found = payload_of(call_tool(server, "search", {"query": LISTING_WORD, **named}))
    page = payload_of(
        call_tool(server, "read_page", {"topic": CATALOGS_FOLDER, "page": LISTING_PAGE, **named})
    )

    assert "error" not in found and LISTING_WORD in str(found), found
    assert "error" not in page and LISTING_WORD in page["content"], page
    assert _written(vault_config, catalog, template_vault) == before


def test_the_vaults_status_with_a_default_set_by_hand_to_the_catalog_reports_it_in_misconfig(
    catalog: Path, vault_config: Path, template_vault: Path
) -> None:
    _default_by_hand(vault_config, CATALOG)
    before = _written(vault_config, catalog, template_vault)

    status = tools_dispatch_vault._status_payload()

    assert status["config_state"] == "READY", status
    assert status["active_vault"] == {"name": CATALOG, "path": str(catalog), "ready": True}
    assert status["default_vault"] == CATALOG
    assert [entry["name"] for entry in status["vaults"]] == [CATALOG, KNOWLEDGE]
    named = [issue for issue in status["misconfig"] if CATALOG in issue]
    assert len(named) == 1, status["misconfig"]
    assert "is the catalog" in named[0] and "choose a knowledge vault" in named[0].lower()
    assert _written(vault_config, catalog, template_vault) == before


def test_the_vaults_status_with_a_knowledge_default_reports_no_misconfig_for_the_catalog(
    catalog: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(API_KEY_ENV_VAR, raising=False)
    monkeypatch.delenv(llm.OAUTH_TOKEN_ENV_VAR, raising=False)

    status = tools_dispatch_vault._status_payload()

    assert status["active_vault"]["name"] == KNOWLEDGE
    assert status["misconfig"] == []


# --- the listing and the switcher ---------------------------------------------------------------


def test_the_list_names_the_catalog_among_the_vaults_and_says_which_it_is(catalog: Path) -> None:
    listed = tools_dispatch_vault._list_payload()

    assert listed["catalog_vault"] == CATALOG
    assert listed["default_vault"] == KNOWLEDGE
    assert [entry["name"] for entry in listed["vaults"]] == [CATALOG, KNOWLEDGE]


def test_the_list_with_no_catalog_names_it_empty(vault_config: Path) -> None:
    listed = tools_dispatch_vault._list_payload()

    assert listed["catalog_vault"] == ""
    assert [entry["name"] for entry in listed["vaults"]] == [KNOWLEDGE]


def test_the_switcher_offers_the_knowledge_vaults_and_never_the_catalog(
    server: Any, catalog: Path
) -> None:
    status = payload_of(call_tool(server, "wiki_status", {"vault": KNOWLEDGE}))

    assert [entry["name"] for entry in status["available_vaults"]] == [KNOWLEDGE]
    assert status["default_vault"] == KNOWLEDGE


# --- the billed commands and the commands that read the default ---------------------------------

#: The billed commands that take ``--vault``, and the topic each would bill on.
NAMED_COMMANDS: list[Any] = [
    pytest.param(("improve", "eval", "--topic", CATALOGS_FOLDER), id="improve-eval"),
    pytest.param(("improve", "bootstrap-train", "--topic", CATALOGS_FOLDER), id="bootstrap-train"),
    pytest.param(
        ("improve", "goals", "check", "--topic", CATALOGS_FOLDER, "--failing"), id="goals-check"
    ),
]


@pytest.mark.parametrize("reached", REACHED)
@pytest.mark.parametrize("argv", NAMED_COMMANDS)
def test_every_billed_command_reports_the_catalog_as_a_vault_that_does_not_resolve(
    argv: tuple[str, ...],
    reached: str,
    catalog: Path,
    vault_config: Path,
    template_vault: Path,
    fake_model: FakeLLMClient,
    capsys: pytest.CaptureFixture[str],
) -> None:
    flags = [
        flag
        for name, value in _reach(vault_config, reached).items()
        for flag in (f"--{name}", value)
    ]
    before = _written(vault_config, catalog, template_vault)

    code = cli_mod.main([*argv, *flags])

    said = capsys.readouterr()
    assert code == 3, said
    assert f"Using {CATALOG} as the vault failed because it is the catalog" in said.err
    assert "knowledge vault" in said.err, said.err
    assert fake_model.calls == [], "a model was asked"
    assert _written(vault_config, catalog, template_vault) == before


@pytest.mark.parametrize(
    "argv",
    [pytest.param(("status",), id="status"), pytest.param(("status", "--nudge"), id="nudge")],
)
def test_the_status_and_the_nudge_report_a_default_that_does_not_resolve_never_its_topics(
    argv: tuple[str, ...],
    catalog: Path,
    vault_config: Path,
    template_vault: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _default_by_hand(vault_config, CATALOG)
    before = _written(vault_config, catalog, template_vault)

    code = cli_mod.main(list(argv))

    said = capsys.readouterr()
    assert code == 3, said
    assert f"Using {CATALOG} as the vault failed because it is the catalog" in said.err
    assert CATALOGS_FOLDER not in said.out, said.out
    assert _written(vault_config, catalog, template_vault) == before


def test_compile_with_a_default_set_by_hand_to_the_catalog_exits_3_asking_no_model(
    catalog: Path,
    vault_config: Path,
    template_vault: Path,
    fake_model: FakeLLMClient,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``improve compile`` takes no ``--vault`` and prints only the shared message for a
    default that does not resolve; it says the catalog's detail nowhere, as at the base."""
    _default_by_hand(vault_config, CATALOG)
    before = _written(vault_config, catalog, template_vault)

    code = cli_mod.main(["improve", "compile", "--topic", CATALOGS_FOLDER])

    said = capsys.readouterr()
    assert (code, said.err) == (3, UNCONFIGURED_MESSAGE + "\n")
    assert fake_model.calls == [], "a model was asked"
    assert _written(vault_config, catalog, template_vault) == before


def test_home_with_a_default_set_by_hand_to_the_catalog_reports_it_and_reads_nothing_of_it(
    catalog: Path,
    vault_config: Path,
    template_vault: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _default_by_hand(vault_config, CATALOG)
    before = _written(vault_config, catalog, template_vault)

    code = cli_mod.main(["home"])

    said = capsys.readouterr()
    assert code == 0, said
    assert "is the catalog" in said.out + said.err
    assert f"{CATALOGS_FOLDER}:" not in said.out
    assert _written(vault_config, catalog, template_vault) == before


# --- the catalog's folder under another name is declined as the catalog is ----------------------

ALIAS = "alias"


def _linked(catalog: Path) -> Path:
    link = catalog.with_name("link-to-the-catalog")
    link.symlink_to(catalog, target_is_directory=True)
    return link


def _cased(catalog: Path) -> Path:
    variant = catalog.with_name(catalog.name.upper())
    if not variant.is_dir():
        pytest.skip("this volume tells the cases of a path apart")
    return variant


@pytest.fixture(
    params=[
        pytest.param(lambda folder: folder, id="the-same-path"),
        pytest.param(_linked, id="a-link-to-it"),
        pytest.param(_cased, id="its-path-in-another-case"),
    ]
)
def alias(request: pytest.FixtureRequest, catalog: Path, vault_config: Path) -> Path:
    """The catalog's folder spelled one way, configured as the entry ``alias``; returns it."""
    spelled: Path = request.param(catalog)
    with vault_config.open("a", encoding="utf-8") as config:
        config.write(f'\n[vaults.{ALIAS}]\npath = "{spelled}"\n')
    return spelled


def _reach_the_alias(config: Path, reached: str) -> dict[str, str]:
    if reached == "named":
        return {"vault": ALIAS}
    _default_by_hand(config, ALIAS)
    return {}


@pytest.mark.parametrize("reached", REACHED)
def test_a_unit_given_the_catalogs_folder_under_another_name_is_refused_writing_nothing(
    reached: str, server: Any, alias: Path, catalog: Path, vault_config: Path, template_vault: Path
) -> None:
    named = _reach_the_alias(vault_config, reached)
    before = _written(vault_config, catalog, template_vault)

    error = payload_of(
        call_tool(server, "learn", {"action": "create_topic", "topic": "fresh", **named})
    )["error"]

    assert error["code"] == "INVALID_ARGUMENT", error
    assert error["message"] == (
        f"Using {ALIAS} as the vault failed because its folder is the catalog's ({CATALOG}),"
        " which only search and read_page read and only its build writes."
    )
    assert "knowledge vault" in error["fix"], error
    assert _written(vault_config, catalog, template_vault) == before


def test_a_billed_command_given_the_catalogs_folder_under_another_name_exits_3(
    alias: Path,
    catalog: Path,
    vault_config: Path,
    template_vault: Path,
    fake_model: FakeLLMClient,
    capsys: pytest.CaptureFixture[str],
) -> None:
    before = _written(vault_config, catalog, template_vault)

    code = cli_mod.main(["improve", "eval", "--topic", CATALOGS_FOLDER, "--vault", ALIAS])

    said = capsys.readouterr()
    assert code == 3, said
    assert f"its folder is the catalog's ({CATALOG})" in said.err
    assert fake_model.calls == [], "a model was asked"
    assert _written(vault_config, catalog, template_vault) == before


def test_search_and_read_page_answer_through_the_catalogs_folder_under_another_name(
    server: Any, alias: Path, catalog: Path, vault_config: Path, template_vault: Path
) -> None:
    named = {"vault": ALIAS}

    found = payload_of(call_tool(server, "search", {"query": LISTING_WORD, **named}))
    page = payload_of(
        call_tool(server, "read_page", {"topic": CATALOGS_FOLDER, "page": LISTING_PAGE, **named})
    )

    assert "error" not in found and LISTING_WORD in str(found), found
    assert "error" not in page and LISTING_WORD in page["content"], page


def test_the_switcher_never_offers_the_catalogs_folder_under_another_name(
    server: Any, alias: Path
) -> None:
    status = payload_of(call_tool(server, "wiki_status", {"vault": KNOWLEDGE}))

    assert [entry["name"] for entry in status["available_vaults"]] == [KNOWLEDGE]


def test_the_vaults_status_with_a_default_set_by_hand_to_the_alias_answers_as_for_the_catalog(
    alias: Path, catalog: Path, vault_config: Path, template_vault: Path
) -> None:
    _default_by_hand(vault_config, ALIAS)
    before = _written(vault_config, catalog, template_vault)

    status = tools_dispatch_vault._status_payload()

    assert status["config_state"] == "READY", status
    assert status["active_vault"] == {"name": ALIAS, "path": str(alias), "ready": True}
    assert status["default_vault"] == ALIAS
    named = [issue for issue in status["misconfig"] if f"'{ALIAS}'" in issue]
    assert len(named) == 1, status["misconfig"]
    assert f"({CATALOG})" in named[0] and "choose a knowledge vault" in named[0].lower()
    assert _written(vault_config, catalog, template_vault) == before
