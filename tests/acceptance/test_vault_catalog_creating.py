"""Acceptance: how a machine comes to have a catalog, and why it is never the default vault.

Creating and registering the catalog is a person's act, refused to every other principal and
refused again where the folder and the configuration are written. On a machine with no
catalog the build refuses nothing and writes nothing: it answers an offer (the question for
the person, a proposed name and folder, the creating call) that the check carries word for
word. At a terminal the command line puts that offer to the person; without one it prints it
and exits 2. Once registered, any caller builds it, and no route makes it the default vault.
"""

from __future__ import annotations

import json
import re
import subprocess
import tomllib
from pathlib import Path
from typing import Any

import pytest

from drivers.control_center import vault_call, write_config
from drivers.entry_points import McpClient, _data
from drivers.goals_world import trailers
from drivers.session_answers import refusal
from drivers.vault_catalog_acts import (
    A_PERSON,
    AN_AGENT,
    APPLY,
    BUILD,
    CATALOG,
    CLI,
    DRY_RUN,
    EVERY_KIND,
    MCP,
    NOT_PERSONS,
    _mcp_reply,
    approved,
    at_a_terminal,
    build,
    catalog_created,
    check,
    create_catalog,
    policy_granting_instrument_to_agent,
    rebuilt,
    run_act_on_the_command_line,
)
from drivers.vault_catalog_answers import built, created, offered, says_there_is_no_catalog
from drivers.vault_catalog_surfaces import new_operations
from drivers.vault_catalog_world import (
    ALPHA,
    BETA,
    T2,
    Configured,
    Machine,
    alpha_charter,
    commit_page,
    files_of,
    knowledge_vault,
    machine_written,
    newest_commit,
    three_vaults,
)
from support.vault import run_git

PROPOSED = "knotica-catalog"


@pytest.fixture
def machine(vault_config: Path, vault_seed: Path, tmp_path: Path) -> Machine:
    """alpha (the default), beta and gamma (missing); no catalog."""
    (tmp_path / "vaults").mkdir()
    return three_vaults(vault_config, vault_seed, tmp_path / "vaults")


def _catalogued(machine: Machine) -> Path:
    approved(ALPHA, alpha_charter())
    folder = machine.root / CATALOG
    catalog_created(folder)
    return folder


def _written(machine: Machine, *more: Path) -> Any:
    folders = {**machine.vaults, CATALOG: machine.root / CATALOG}
    folders.update({str(path): path for path in more})
    return machine_written(machine.config, folders)


def _beside_alpha(machine: Machine, name: str = PROPOSED) -> Path:
    return machine.path(ALPHA).parent / name


def _registered(machine: Machine) -> dict[str, Any]:
    return dict(tomllib.loads(machine.config.read_text("utf-8")).get("vaults", {}))


def _same(a: str | Path, b: str | Path) -> bool:
    return Path(a).resolve() == Path(b).resolve()


# --- creating the catalog -----------------------------------------------------------------------

PERSONS = [
    pytest.param(A_PERSON, A_PERSON.principal_id, id="a-person"),
    pytest.param(None, "owner", id="undeclared"),
]


@pytest.mark.parametrize(("declaration", "_id"), PERSONS)
def test_creating_the_catalog_in_dry_run_answers_folder_and_name_and_writes_nothing(
    declaration: Any, _id: str, machine: Machine
) -> None:
    folder = machine.root / CATALOG
    before = _written(machine)

    answered = created(create_catalog(CATALOG, folder, declaration=declaration))

    assert _same(answered.folder, folder) and answered.name == CATALOG, answered
    assert not folder.exists() and _written(machine) == before


@pytest.mark.parametrize(("declaration", "principal"), PERSONS)
def test_creating_the_catalog_with_apply_registers_a_repository_whose_first_commit_is_a_build(
    declaration: Any, principal: str, machine: Machine
) -> None:
    folder = machine.root / CATALOG

    answered = created(create_catalog(CATALOG, folder, mode=APPLY, declaration=declaration))

    (first,) = run_git(folder, "rev-list", "HEAD").split()
    assert (answered.committed, answered.commit) == (True, first)
    assert CATALOG in _registered(machine)
    assert trailers(folder, first)["Knotica-Operation"] in new_operations()
    assert trailers(folder, first)["Knotica-Principal-Id"] == principal
    assert [f for f in run_git(folder, "ls-files").split() if f != "log.md"], "no listing"


def test_once_created_vault_list_names_the_catalog_and_search_answers_from_it(
    machine: Machine,
) -> None:
    _catalogued(machine)

    listed = [item["name"] for item in _data(vault_call("list").payload)["vaults"]]
    found = McpClient().call("search", {"query": ALPHA, "vault": CATALOG})

    assert CATALOG in listed and not found.is_error


def _refusals(machine: Machine) -> list[Any]:
    occupied = machine.root / "occupied"
    occupied.mkdir()
    (occupied / "a-file.md").write_text("here\n", encoding="utf-8")
    return [
        (None, machine.root / CATALOG, "name"),
        (CATALOG, None, "folder"),
        (ALPHA, machine.root / CATALOG, ALPHA),
        (CATALOG, occupied, "occupied"),
    ]


@pytest.mark.parametrize("mode", [DRY_RUN, APPLY])
@pytest.mark.parametrize(
    "case", range(4), ids=["no-name", "no-folder", "name-configured", "folder-holds-files"]
)
def test_creating_the_catalog_is_refused_naming_cause_and_fix_writing_nothing(
    case: int, mode: str, machine: Machine
) -> None:
    name, folder, cause = _refusals(machine)[case]
    before = _written(machine)

    reply = create_catalog(name, folder, mode=mode, declaration=A_PERSON)

    message, fix = refusal(reply)
    assert reply.code == "INVALID_ARGUMENT" and cause in message, (reply.code, message)
    assert fix.strip(), reply.text
    assert _written(machine) == before and not (machine.root / CATALOG).exists()


@pytest.mark.parametrize("mode", [DRY_RUN, APPLY])
def test_creating_a_second_catalog_is_refused_naming_the_registered_one(
    mode: str, machine: Machine
) -> None:
    _catalogued(machine)
    before = _written(machine)

    reply = create_catalog("second", machine.root / "second", mode=mode, declaration=A_PERSON)

    assert reply.refused and CATALOG in reply.message, reply.text
    assert _written(machine) == before and not (machine.root / "second").exists()


@pytest.mark.parametrize("surface", [MCP, CLI])
@pytest.mark.parametrize("mode", [DRY_RUN, APPLY])
@pytest.mark.parametrize("declaration", NOT_PERSONS, ids=lambda d: d.kind)
def test_creating_the_catalog_is_refused_access_denied_to_every_principal_not_a_person(
    declaration: Any, mode: str, surface: str, machine: Machine
) -> None:
    before = _written(machine)

    reply = create_catalog(
        CATALOG, machine.root / CATALOG, mode=mode, declaration=declaration, surface=surface
    )

    message, fix = refusal(reply)
    assert reply.code == "ACCESS_DENIED" and "person" in (message + fix).lower()
    assert "principal_kind" not in (message + fix) and "--principal-kind" not in (message + fix)
    assert _written(machine) == before and not (machine.root / CATALOG).exists()


def test_an_agent_granted_instrument_is_still_refused_where_the_folder_and_configuration_are_written(
    machine: Machine,
) -> None:
    before = _written(machine)

    with policy_granting_instrument_to_agent():
        reply = create_catalog(CATALOG, machine.root / CATALOG, mode=APPLY, declaration=AN_AGENT)

    assert reply.refused, reply.text
    assert _written(machine) == before and not (machine.root / CATALOG).exists()


@pytest.mark.parametrize("declaration", EVERY_KIND, ids=lambda d: d.kind)
def test_with_a_catalog_registered_a_principal_of_every_kind_builds_and_the_commit_carries_it(
    declaration: Any, machine: Machine
) -> None:
    folder = _catalogued(machine)
    commit_page(machine.path(ALPHA), T2, "later", "A later page.\n")

    answered = rebuilt(sorted(machine.vaults), declaration=declaration)

    assert answered.committed is True
    assert trailers(folder, newest_commit(folder))["Knotica-Principal-Kind"] == declaration.kind


def test_a_name_and_a_folder_given_to_the_build_change_nothing_and_its_answer_names_the_catalog(
    machine: Machine,
) -> None:
    folder = _catalogued(machine)
    commit_page(machine.path(ALPHA), T2, "later", "A later page.\n")
    elsewhere = machine.root / "elsewhere"

    answered = built(build(mode=APPLY, name="elsewhere", folder=elsewhere))

    assert answered.committed is True and answered.commit == newest_commit(folder)
    assert answered.catalog == CATALOG, answered.catalog
    assert not elsewhere.exists() and "elsewhere" not in _registered(machine)


@pytest.mark.parametrize("given", [{"name": "elsewhere"}, {"folder": "elsewhere"}], ids=str)
def test_the_build_on_the_command_line_given_a_name_or_a_folder_option_exits_2_writing_nothing(
    given: dict[str, str], machine: Machine
) -> None:
    _catalogued(machine)
    commit_page(machine.path(ALPHA), T2, "later", "A later page.\n")
    before = _written(machine)

    run = run_act_on_the_command_line(BUILD, {"mode": APPLY, **given})

    assert run.returncode == 2, run.stderr
    assert _written(machine) == before


# --- the offer, on a machine with no catalog ----------------------------------------------------


@pytest.mark.parametrize("mode", [DRY_RUN, APPLY])
@pytest.mark.parametrize(
    "declaration", [*EVERY_KIND, None], ids=lambda d: d.kind if d else "undeclared"
)
def test_the_build_with_no_catalog_refuses_nothing_writes_nothing_and_answers_the_offer(
    declaration: Any, mode: str, machine: Machine
) -> None:
    before = _written(machine, _beside_alpha(machine))

    reply = build(mode=mode, declaration=declaration)

    assert not reply.refused, reply.text
    assert says_there_is_no_catalog(reply) and offered(reply).name == PROPOSED
    assert _written(machine, _beside_alpha(machine)) == before


def test_the_offer_asks_the_person_proposes_a_name_and_a_folder_and_gives_the_dry_run_call(
    machine: Machine,
) -> None:
    offer = offered(build())

    assert offer.question.strip().endswith("?"), offer.question
    assert len(offer.needs) == 2 and "name" in offer.needs, offer.needs
    assert (offer.name, _same(offer.folder, _beside_alpha(machine))) == (PROPOSED, True)
    assert "catalog_create" in offer.call and "dry-run" in offer.call, offer.call
    assert "person's act" in offer.note.lower(), offer.note


def test_with_the_proposed_name_configured_the_offer_proposes_the_next_free_one(
    machine: Machine, vault_seed: Path
) -> None:
    taken = knowledge_vault(vault_seed, machine.root, PROPOSED)
    named = [Configured(n, p) for n, p in machine.vaults.items()]
    write_config(machine.config, [*named, Configured(PROPOSED, taken)], ALPHA)

    offer = offered(build())

    assert offer.name == f"{PROPOSED}-2"
    assert _same(offer.folder, _beside_alpha(machine, f"{PROPOSED}-2")), offer.folder


def test_with_no_default_vault_the_offer_proposes_the_folder_beside_the_first_vault_by_name(
    vault_config: Path, vault_seed: Path, tmp_path: Path
) -> None:
    (tmp_path / "a-root").mkdir()
    (tmp_path / "b-root").mkdir()
    beta = knowledge_vault(vault_seed, tmp_path / "b-root", BETA)
    alpha = knowledge_vault(vault_seed, tmp_path / "a-root", ALPHA)
    write_config(vault_config, [Configured(BETA, beta), Configured(ALPHA, alpha)], "")

    offer = offered(build())

    assert _same(offer.folder, tmp_path / "a-root" / PROPOSED), offer.folder


def test_the_check_with_no_catalog_carries_the_builds_offer_word_for_word_writing_nothing(
    machine: Machine,
) -> None:
    before = _written(machine, _beside_alpha(machine))

    from_the_check, from_the_build = offered(check("basalt")), offered(build())

    assert from_the_check.words == from_the_build.words
    assert _written(machine, _beside_alpha(machine)) == before


# --- the offer at a terminal, and without one ---------------------------------------------------

AT_A_TERMINAL = ["vault", "catalog"]


def test_at_a_terminal_yes_with_the_proposed_values_creates_the_catalog_in_one_commit(
    machine: Machine,
) -> None:
    folder = _beside_alpha(machine)

    done = at_a_terminal(AT_A_TERMINAL, ["y", "", "", "y"])

    assert done.exit == 0, done.stderr
    assert _same(_registered(machine)[PROPOSED]["path"], folder), _registered(machine)
    (only,) = run_git(folder, "rev-list", "HEAD").split()
    assert trailers(folder, only)["Knotica-Principal-Kind"] == "human"


@pytest.mark.parametrize(
    "answers", [["n"], ["y", "", "", "n"]], ids=["no-to-creating", "no-to-confirming"]
)
def test_at_a_terminal_no_at_any_question_writes_nothing_and_exits_0(
    answers: list[str], machine: Machine
) -> None:
    before = _written(machine, _beside_alpha(machine))

    done = at_a_terminal(AT_A_TERMINAL, answers)

    assert done.exit == 0, done.stderr
    assert _written(machine, _beside_alpha(machine)) == before


@pytest.mark.parametrize(
    "flags", [("--no-input",), ("--json",), ()], ids=["no-input", "json", "not-a-terminal"]
)
def test_without_a_terminal_to_ask_the_build_prints_the_offer_and_the_creating_command_and_exits_2(
    flags: tuple[str, ...], machine: Machine
) -> None:
    before = _written(machine, _beside_alpha(machine))

    run = run_act_on_the_command_line(BUILD, {"mode": DRY_RUN}, flags=flags)

    assert run.returncode == 2, run.stderr
    assert "knotica vault catalog create" in run.stdout + run.stderr, run.stdout + run.stderr
    assert _written(machine, _beside_alpha(machine)) == before


def test_without_a_terminal_the_json_printed_is_the_tools_answer(machine: Machine) -> None:
    run = run_act_on_the_command_line(BUILD, {"mode": DRY_RUN}, flags=("--json",))

    assert (
        json.loads(run.stdout)
        == _mcp_reply(McpClient().call("vault", {"action": "catalog_build"})).answer
    )


def test_with_yes_the_build_creates_the_catalog_with_the_proposed_name_and_folder(
    machine: Machine,
) -> None:
    run = run_act_on_the_command_line(BUILD, {"mode": DRY_RUN}, flags=("--yes", "--json"))

    assert run.returncode == 0, run.stderr
    assert _same(_registered(machine)[PROPOSED]["path"], _beside_alpha(machine))


def test_with_yes_a_principal_that_is_not_a_person_is_refused_access_denied_writing_nothing(
    machine: Machine,
) -> None:
    before = _written(machine, _beside_alpha(machine))

    run = run_act_on_the_command_line(BUILD, {"mode": DRY_RUN}, AN_AGENT, flags=("--yes",))

    assert run.returncode == 6, run.stderr
    assert _written(machine, _beside_alpha(machine)) == before


# --- the catalog is never the default vault -----------------------------------------------------


def _refused_naming_the_catalog(reply: Any, config: bytes, machine: Machine) -> None:
    message, fix = refusal(reply)
    assert reply.code == "INVALID_ARGUMENT" and CATALOG in message, (reply.code, message)
    assert fix.strip(), reply.text
    assert machine.config.read_bytes() == config


@pytest.mark.parametrize(
    "action",
    [
        pytest.param(lambda m: {"action": "use", "name": CATALOG}, id="use"),
        pytest.param(
            lambda m: {"action": "add", "name": CATALOG, "path": str(m.root / CATALOG),
                       "make_default": True}, id="add",
        ),
        pytest.param(
            lambda m: {"action": "create", "name": CATALOG, "path": str(m.root / "fresh"),
                       "make_default": True}, id="create",
        ),
    ],
)  # fmt: skip
def test_making_the_catalog_the_default_vault_is_refused_naming_it_and_leaves_the_configuration(
    action: Any, machine: Machine
) -> None:
    _catalogued(machine)
    config = machine.config.read_bytes()

    reply = _mcp_reply(McpClient().call("vault", action(machine)))

    _refused_naming_the_catalog(reply, config, machine)


@pytest.mark.parametrize(
    ("registered_as", "given"),
    [
        pytest.param("main", "a-new-folder", id="the-catalog-registered-under-inits-name"),
        pytest.param(CATALOG, "the-catalogs-folder", id="init-on-the-catalogs-own-folder"),
    ],
)
def test_knotica_init_given_the_catalogs_name_or_folder_is_refused_and_leaves_the_configuration(
    registered_as: str, given: str, machine: Machine, hermetic_bin: Path
) -> None:
    """``knotica init`` registers its vault under one name, ``main``: it is given the catalog's
    name when the catalog is registered as ``main``, and the catalog's folder as its own."""
    from drivers.diagnostics import child_environment, knotica_command

    catalog_created(machine.root / "the-catalogs-folder", name=registered_as)
    config = machine.config.read_bytes()
    target = machine.root / given
    held = files_of(target) if target.exists() else None
    env = {**child_environment(), "PATH": str(hermetic_bin)}

    run = subprocess.run(
        [*knotica_command(), "init", "--yes", "--vault", str(target)],
        capture_output=True, text=True, env=env, timeout=180, stdin=subprocess.DEVNULL,
    )  # fmt: skip

    told = run.stderr.replace(str(target), "")
    assert run.returncode != 0 and re.search(rf"\b{registered_as}\b", told), run.stderr
    assert machine.config.read_bytes() == config
    assert (files_of(target) if target.exists() else None) == held


def test_use_on_a_knowledge_vault_answers_as_at_the_base_with_a_catalog_registered(
    machine: Machine,
) -> None:
    _catalogued(machine)

    used = vault_call("use", name=BETA)

    assert not used.is_error, used.payload
    assert tomllib.loads(machine.config.read_text("utf-8"))["default_vault"] == BETA


def _default_by_hand(machine: Machine, name: str) -> None:
    text = machine.config.read_text("utf-8")
    machine.config.write_text(
        re.sub(r'(?m)^default_vault = ".*"$', f'default_vault = "{name}"', text), "utf-8"
    )


def test_a_default_set_by_hand_to_the_catalog_is_listed_in_misconfig_with_its_fix(
    machine: Machine,
) -> None:
    _catalogued(machine)
    _default_by_hand(machine, CATALOG)

    status = _data(vault_call("status").payload)

    named = [entry for entry in status["misconfig"] if CATALOG in json.dumps(entry)]
    assert named, status["misconfig"]


def test_a_write_resolving_to_a_catalog_set_as_default_by_hand_is_refused_and_nothing_rewrites_it(
    machine: Machine,
) -> None:
    from drivers.vault_catalog_surfaces import BASE_ERROR_CODE_NAMES

    _catalogued(machine)
    _default_by_hand(machine, CATALOG)
    config = machine.config.read_bytes()

    reply = _mcp_reply(
        McpClient().call(
            "write_page", {"topic": T2, "page": "p", "content": "# p\n", "summary": "s"}
        )
    )
    vault_call("status")
    vault_call("overview")

    message, fix = refusal(reply)
    assert reply.code in BASE_ERROR_CODE_NAMES and CATALOG in message + fix, reply.text
    assert machine.config.read_bytes() == config
