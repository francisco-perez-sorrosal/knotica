"""Acceptance: the catalog is read, never worked in.

Given the catalog's name as its vault, every unit but ``search``, ``read_page`` and ``vault``
with ``status`` is refused before it reads the catalog, asks a model or bills, naming the
catalog and the fix, and writes nothing. The walks over the machine's vaults leave it out:
``vault`` with ``list`` names it and says it is the catalog, ``wiki_status`` offers the
knowledge vaults only, the service's status lists their topics only, the loop refuses a folder
of the catalog for a topic, and a default set by hand to the catalog is refused, not used.

The machine is two knowledge vaults, alpha and beta, each with one topic switched on. The
catalog is created in each scenario's own arrange step, through the act that creates it.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from drivers.control_center import any_call, footprint, vault_call
from drivers.entry_points import McpClient, _data
from drivers.evaluations import run_knotica
from drivers.goals_world import completion, model_replaced
from drivers.scripted_models import ScriptedModels
from drivers.session_answers import Reply, refusal
from drivers.unattended import PERSON, service_status, switched
from drivers.vault_catalog_acts import (
    CATALOG,
    _mcp_reply,
    catalog_created,
    charter_read,
    read_hit,
    search,
)
from drivers.vault_catalog_answers import vault_list
from drivers.vault_catalog_world import (
    ALPHA,
    BETA,
    T1,
    Machine,
    configure,
    create_topic,
    knowledge_vault,
    machine_written,
)

BEEKEEPING = "beekeeping"
SWITCHED_ON = {ALPHA: T1, BETA: BEEKEEPING}
#: A word found only in t1's description, so only the catalog's listing of t1 holds it.
T1_WORD = "quokka"
#: The catalog's folder its build scans: a topic-shaped folder a caller could name.
CATALOGS_FOLDER = "vaults"


@pytest.fixture
def machine(vault_config: Path, vault_seed: Path, tmp_path: Path) -> Machine:
    """alpha (the default) with t1 and beta with beekeeping, each switched on by a person."""
    root = tmp_path / "vaults"
    root.mkdir()
    alpha = knowledge_vault(vault_seed, root, ALPHA)
    beta = knowledge_vault(vault_seed, root, BETA)
    configure(vault_config, {ALPHA: alpha, BETA: beta})
    create_topic(ALPHA, T1, f"Odd mammals: the {T1_WORD}.")
    create_topic(BETA, BEEKEEPING, "Keeping the hive.")
    for vault, topic in SWITCHED_ON.items():
        switched(topic, "on", vault)
    return Machine(vault_config, {ALPHA: alpha, BETA: beta}, root)


def _catalogued(machine: Machine) -> Path:
    folder = machine.root / CATALOG
    catalog_created(folder)
    return folder


def _written(machine: Machine) -> Any:
    """What "writes nothing" counts, and every file of each vault and of the catalog, ignored
    files among them, where a spend or evaluation record would be kept."""
    folders = {**machine.vaults, CATALOG: machine.root / CATALOG}
    return machine_written(machine.config, folders), {
        name: footprint(path) for name, path in folders.items() if path and (path / ".git").exists()
    }


def _fake() -> Any:
    from knotica.evals.llm import FakeLLMClient

    return FakeLLMClient(completion("unused", []))


def _without(text: str, path: Path) -> str:
    return text.replace(str(path.resolve()), "").replace(str(path), "")


def _names_the_catalog(said: str, machine: Machine) -> bool:
    """Whether ``said`` names the catalog, by its name or by its folder, and says that it is the
    catalog. The catalog's folder bears its name and the test's temporary folder bears the
    test's, so both are taken out of ``said`` before its words are read."""
    folder = machine.root / CATALOG
    bare = _without(_without(said, folder), machine.root.parent)
    named = CATALOG in bare or _without(said, folder) != said
    return named and "catalog" in bare.lower()


def _says_to_name_a_knowledge_vault(fix: str) -> bool:
    return "knowledge vault" in fix.lower()


def _tool(tool: str, arguments: dict[str, Any]) -> Callable[[], Reply]:
    return lambda: _mcp_reply(McpClient().call(tool, arguments))


QUESTION = f"What is a {T1_WORD}?"

UNITS_NAMED_WITH_THE_CATALOG = [
    pytest.param(_tool("list_topics", {"vault": CATALOG}), id="list_topics"),
    pytest.param(_tool("wiki_status", {"view": "scope", "vault": CATALOG}), id="wiki_status-scope"),
    pytest.param(_tool("wiki_status", {"vault": CATALOG}), id="wiki_status-default-view"),
    pytest.param(_tool("tend", {"action": "lint_check", "vault": CATALOG}), id="lint_check"),
    pytest.param(
        _tool("query", {"question": QUESTION, "topic": CATALOGS_FOLDER, "vault": CATALOG}),
        id="query",
    ),
    pytest.param(
        _tool(
            "improve",
            {
                "action": "datasets",
                "datasets_action": "bootstrap",
                "topic": CATALOGS_FOLDER,
                "vault": CATALOG,
            },
        ),
        id="datasets-bootstrap",
    ),  # fmt: skip
    pytest.param(lambda: charter_read(CATALOG), id="charter-read"),
]


# --- a unit given the catalog's name as its vault -----------------------------------------------


@pytest.mark.parametrize("unit", UNITS_NAMED_WITH_THE_CATALOG)
def test_each_unit_but_search_and_read_page_given_it_is_refused_asking_no_model_writing_nothing(
    unit: Callable[[], Reply], machine: Machine
) -> None:
    _catalogued(machine)
    before = _written(machine)

    with model_replaced(_fake()) as fake:
        reply = unit()

    message, fix = refusal(reply)
    assert reply.code == "INVALID_ARGUMENT", (reply.code, message)
    assert _names_the_catalog(message, machine), message
    assert _says_to_name_a_knowledge_vault(fix), fix
    assert fake.calls == [], "a model was asked"
    assert _written(machine) == before


def test_search_and_read_page_given_the_catalogs_name_answer_from_it(machine: Machine) -> None:
    _catalogued(machine)

    hits = search(T1_WORD)

    assert hits, f"search on the catalog found nothing for {T1_WORD}"
    assert T1_WORD in read_hit(hits[0])


def test_bootstrap_train_on_the_command_line_given_its_name_exits_3_naming_it_writing_nothing(
    machine: Machine,
) -> None:
    _catalogued(machine)
    before = _written(machine)

    run = run_knotica(
        ScriptedModels({}),
        "improve", "bootstrap-train", "--topic", CATALOGS_FOLDER, "--vault", CATALOG,
    )  # fmt: skip

    assert run.exit_code == 3, run.stderr
    assert _names_the_catalog(run.stderr, machine), run.stderr
    assert _says_to_name_a_knowledge_vault(run.stderr), run.stderr
    assert _written(machine) == before


# --- the walks over the machine's vaults --------------------------------------------------------


def test_the_list_names_both_knowledge_vaults_and_the_catalog_and_says_which_is_the_catalog(
    machine: Machine,
) -> None:
    _catalogued(machine)

    listed = vault_list(_data(vault_call("list").payload))

    assert sorted(listed.names) == sorted([ALPHA, BETA, CATALOG])
    assert listed.catalog == CATALOG


def test_the_status_of_alpha_offers_alpha_and_beta_as_available_vaults_and_never_the_catalog(
    machine: Machine,
) -> None:
    _catalogued(machine)

    status = _data(any_call("wiki_status", {"vault": ALPHA}).payload)

    assert sorted(entry["name"] for entry in status["available_vaults"]) == [ALPHA, BETA]


def test_the_services_status_lists_the_topics_of_alpha_and_beta_and_nothing_of_the_catalog(
    machine: Machine,
) -> None:
    _catalogued(machine)

    listed = service_status().get("topics", [])

    assert sorted((entry.get("vault"), entry.get("topic")) for entry in listed) == sorted(
        SWITCHED_ON.items()
    )


def test_the_loop_switching_on_the_folder_of_the_catalog_is_refused_naming_it_writing_nothing(
    machine: Machine,
) -> None:
    folder = _catalogued(machine)
    before = _written(machine)

    run = run_knotica(
        ScriptedModels({}),
        "improve", "loop", "--topic", CATALOGS_FOLDER, "--vault", str(folder),
        "--autonomy", "on",
        declaration=PERSON,
    )  # fmt: skip

    assert run.exit_code != 0, run.stdout
    assert _names_the_catalog(run.stdout + run.stderr, machine), run.stdout + run.stderr
    assert _written(machine) == before


def _default_by_hand(config: Path, name: str) -> None:
    text = config.read_text("utf-8")
    config.write_text(
        re.sub(r'(?m)^default_vault = ".*"$', f'default_vault = "{name}"', text), "utf-8"
    )


def test_with_the_catalog_set_as_default_by_hand_a_query_naming_no_vault_is_refused_unasked(
    machine: Machine,
) -> None:
    _catalogued(machine)
    _default_by_hand(machine.config, CATALOG)
    before = _written(machine)

    with model_replaced(_fake()) as fake:
        reply = _tool("query", {"question": QUESTION, "topic": CATALOGS_FOLDER})()

    message, fix = refusal(reply)
    assert reply.code == "INVALID_ARGUMENT", (reply.code, message)
    assert _names_the_catalog(message, machine), message
    assert _says_to_name_a_knowledge_vault(fix), fix
    assert fake.calls == [], "a model was asked"
    assert _written(machine) == before
