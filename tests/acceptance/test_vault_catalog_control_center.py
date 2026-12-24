"""Acceptance: each vault's state and the catalog's row in the control center, the dashboard,
and the server's routing instructions.

A knowledge vault is connected, stale, or on its own (``standalone``) with a reason, the same
on ``vault`` with ``overview`` and on ``knotica overview --json``. No state raises an
attention signal or changes a topic row. The catalog has a row of its own, never a knowledge
vault's, with its state, its newest build and the number of vaults it lists.
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from drivers.control_center import entry, overview, overview_from_cli, topic_rows
from drivers.goals_world import commit_file_by_hand
from drivers.vault_catalog_acts import CATALOG, VAULT_CHARTER, approved, catalog_created, rebuilt
from drivers.vault_catalog_answers import (
    CATALOG_UNREADABLE,
    CHANGED_BY_HAND,
    CHARTER_UNREADABLE,
    CONNECTED,
    CURRENT,
    NO_CATALOG,
    NO_CHARTER,
    NOT_LISTED,
    ON_ITS_OWN,
    STALE,
    STANDALONE,
    catalog_row,
    knowledge_rows,
    vault_state,
)
from drivers.vault_catalog_surfaces import LATER_SENTENCE, REPO, check_spelling, dashboard_sources
from drivers.vault_catalog_surfaces import (
    dashboard_words,
    routing_passage,
    server_instructions,
)
from drivers.vault_catalog_world import (
    add_to_config,
    alpha_charter,
    commit_all,
    commit_page,
    configure,
    create_topic,
    knowledge_vault,
    newest_commit,
    remove_from_config,
)

SUBJECT, TWIN, OTHER = "subject", "twin", "other"


@contextmanager
def _at_one_time() -> Iterator[None]:
    """Every commit made in the body carries one time, read once: a topic row names the time of
    its newest commit, so the twins' commits made a second apart would read apart."""
    at = f"@{int(datetime.now(UTC).timestamp())} +0000"
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("GIT_AUTHOR_DATE", at)
        patch.setenv("GIT_COMMITTER_DATE", at)
        yield


class World:
    """A subject vault and its twin, built alike through the same bound acts, each pair of
    their commits at one time; the step's own acts touch the subject alone, so the twin holds
    none of the step's records."""

    def __init__(self, config: Path, seed: Path, root: Path) -> None:
        self.config, self.root, self.seed = config, root, seed
        self.paths: dict[str, Path | None] = {
            SUBJECT: knowledge_vault(seed, root, SUBJECT),
            TWIN: knowledge_vault(seed, root, TWIN),
        }
        self.configure()
        with _at_one_time():
            for name in (SUBJECT, TWIN):
                create_topic(name, "rivers", "Water and its course.")

    def configure(self) -> None:
        """Rewrite the configuration: only before the catalog is created, which registers itself."""
        configure(self.config, self.paths)

    @property
    def catalog(self) -> Path:
        return self.root / CATALOG

    def page_in_both(self) -> None:
        with _at_one_time():
            for name in (SUBJECT, TWIN):
                path = self.paths[name]
                assert path is not None
                commit_page(path, "rivers", "later", "A later page.\n")

    def knowledge(self) -> list[str]:
        return sorted(self.paths)


def _a(w: World) -> None:
    pass


def _b(w: World) -> None:
    approved(SUBJECT, alpha_charter())


def _c(w: World) -> None:
    approved(SUBJECT, alpha_charter())
    catalog_created(w.catalog)
    shutil.rmtree(w.catalog)


def _d(w: World) -> None:
    approved(SUBJECT, alpha_charter())
    path = w.paths.pop(SUBJECT)
    w.configure()
    catalog_created(w.catalog)
    assert path is not None
    w.paths[SUBJECT] = path
    add_to_config(w.config, SUBJECT, path)


def _e(w: World) -> None:
    approved(SUBJECT, alpha_charter())
    catalog_created(w.catalog)


def _f(w: World) -> None:
    _e(w)
    w.page_in_both()


def _g(w: World) -> None:
    _f(w)
    rebuilt(w.knowledge())


def _h(w: World) -> None:
    path = w.paths[SUBJECT]
    assert path is not None
    commit_file_by_hand(path, VAULT_CHARTER, b"{ not json")
    catalog_created(w.catalog)


def _i(w: World) -> None:
    catalog_created(w.catalog)


def _j(w: World) -> None:
    w.paths[SUBJECT] = w.root / "not-here"
    w.configure()


STATES = [
    pytest.param(_a, (ON_ITS_OWN, NO_CHARTER), id="a-no-charter-no-catalog"),
    pytest.param(_b, (ON_ITS_OWN, NO_CATALOG), id="b-charter-no-catalog"),
    pytest.param(_c, (ON_ITS_OWN, CATALOG_UNREADABLE), id="c-catalog-folder-removed"),
    pytest.param(_d, (ON_ITS_OWN, NOT_LISTED), id="d-configured-after-the-build"),
    pytest.param(_e, (CONNECTED, None), id="e-listed-at-its-newest-commit"),
    pytest.param(_f, (STALE, None), id="f-a-page-committed-after"),
    pytest.param(_g, (CONNECTED, None), id="g-built-again"),
    pytest.param(_h, (ON_ITS_OWN, CHARTER_UNREADABLE), id="h-charter-unreadable-and-listed"),
    pytest.param(_i, (ON_ITS_OWN, NO_CHARTER), id="i-no-charter-and-listed"),
]


@pytest.fixture
def world(vault_config: Path, vault_seed: Path, tmp_path: Path) -> World:
    return World(vault_config, vault_seed, tmp_path)


def _cli_overview() -> dict[str, Any]:
    run = overview_from_cli("--json")
    assert run.exit_code == 0, run.stderr
    return dict(json.loads(run.stdout))


@pytest.mark.parametrize(("build", "expected"), STATES)
def test_each_vault_state_reads_the_same_on_the_tool_and_the_command_line(
    build: Callable[[World], None], expected: tuple[str, str | None], world: World
) -> None:
    build(world)

    on_the_tool = vault_state(knowledge_rows(overview())[SUBJECT])
    on_the_line = vault_state(knowledge_rows(_cli_overview())[SUBJECT])

    assert (on_the_tool.state, on_the_tool.reason) == expected
    assert on_the_line == on_the_tool


@pytest.mark.parametrize(("build", "expected"), [p for p in STATES if p.values[1][0] == ON_ITS_OWN])
def test_a_vault_on_its_own_keeps_the_managed_value_standalone(
    build: Callable[[World], None], expected: Any, world: World
) -> None:
    build(world)

    assert vault_state(knowledge_rows(overview())[SUBJECT]).managed == STANDALONE


def test_a_vault_whose_folder_is_missing_is_a_hole_with_its_reason_as_at_the_base(
    world: World,
) -> None:
    _j(world)

    hole = entry(SUBJECT)

    assert hole == {
        "name": SUBJECT,
        "default": True,
        "managed": STANDALONE,
        "status": "unavailable",
        "reason": "missing",
    }


@pytest.mark.parametrize(("build", "expected"), STATES)
def test_no_state_changes_a_topic_row_or_the_attention_counts_from_the_twins(
    build: Callable[[World], None], expected: Any, world: World
) -> None:
    build(world)

    assert topic_rows(SUBJECT) == topic_rows(TWIN)
    assert entry(SUBJECT)["attention"] == entry(TWIN)["attention"]


# --- the catalog's row --------------------------------------------------------------------------


def _row() -> Any:
    return catalog_row(overview())


def test_the_catalog_is_listed_as_the_catalog_never_as_a_knowledge_vault(world: World) -> None:
    _e(world)

    rows, row = knowledge_rows(overview()), _row()

    assert CATALOG not in rows and row.name == CATALOG
    assert (row.has_topics, row.has_attention) == (False, False)


def test_after_a_build_the_catalog_reads_current_with_its_build_and_the_vaults_it_lists(
    world: World,
) -> None:
    _e(world)

    row = _row()

    assert (row.state, row.built_commit, row.vaults_listed) == (
        CURRENT,
        newest_commit(world.catalog),
        2,
    )
    assert row.built_at


def _added(w: World) -> None:
    w.paths["third"] = knowledge_vault(w.seed, w.root, "third")
    add_to_config(w.config, "third", w.paths["third"])


def _removed(w: World) -> None:
    w.paths.pop(TWIN)
    remove_from_config(w.config, TWIN)


@pytest.mark.parametrize(
    "drift",
    [pytest.param(World.page_in_both, id="page-committed"), pytest.param(_added, id="vault-added"),
     pytest.param(_removed, id="vault-removed")],
)  # fmt: skip
def test_the_catalog_reads_stale_after_a_listed_vault_or_the_configuration_moves(
    drift: Callable[[World], None], world: World
) -> None:
    _e(world)
    drift(world)

    assert _row().state == STALE


def test_a_commit_by_hand_in_the_catalog_reads_changed_by_hand_whatever_else_holds(
    world: World,
) -> None:
    _e(world)
    world.page_in_both()
    (world.catalog / "by-hand.md").write_text("By hand.\n", encoding="utf-8")
    commit_all(world.catalog, "by hand")

    assert _row().state == CHANGED_BY_HAND


def test_the_next_build_after_a_hand_commit_reads_current_again(world: World) -> None:
    _e(world)
    (world.catalog / "by-hand.md").write_text("By hand.\n", encoding="utf-8")
    commit_all(world.catalog, "by hand")

    rebuilt(world.knowledge())

    assert _row().state == CURRENT


def test_a_registered_catalog_whose_folder_is_missing_is_a_hole_with_its_reason(
    world: World,
) -> None:
    _c(world)

    row = _row()

    assert (row.state, row.hole_reason) == (None, "missing")


# --- the dashboard ------------------------------------------------------------------------------


def test_the_dashboard_says_each_state_reason_act_and_the_build_command_in_words() -> None:
    words = dashboard_words()
    text = "\n".join(dashboard_sources().values())

    missing = [w for w in [*words.states.values(), *words.reasons.values(), *words.acts.values(),
                           words.build_command, words.catalog_heading] if w not in text]  # fmt: skip
    assert missing == []


def test_the_sentence_that_connecting_comes_later_appears_nowhere_in_the_dashboard() -> None:
    built_artifact = (REPO / "src" / "knotica" / "dashboard" / "app.html").read_text("utf-8")

    holding = [
        p
        for p, t in {**dashboard_sources(), "app.html": built_artifact}.items()
        if LATER_SENTENCE in t
    ]
    assert holding == []


# --- the server's instructions ------------------------------------------------------------------


def test_the_server_instructions_name_the_check_and_the_one_vault_scope_view_without_a_catalog() -> (
    None
):
    name = check_spelling()

    text = server_instructions()

    assert name in text and "wiki_status" in text and "scope" in text
    assert "go-ahead" in text


def test_the_server_instructions_send_a_question_first_to_the_vault_the_check_names() -> None:
    passage = " ".join(routing_passage().lower().split())

    assert re.search(r"\bsearch [^.]*\bfirst\b", passage), passage
    assert re.search(r"\bonly from [^.]*\bpages\b", passage), passage


def test_the_server_instructions_offer_as_a_gap_what_no_vault_is_near_or_the_search_leaves() -> (
    None
):
    passage = " ".join(routing_passage().lower().split())

    assert re.search(r"\bno vault [^.]*\bnear", passage), passage
    assert re.search(r"\bnot answer", passage), passage
    assert re.search(r"never answer[^.]*as if (?:it were )?covered", passage), passage
    assert re.search(r"gap[^.]*only on the user's go-ahead", passage), passage


def test_the_server_instructions_keep_the_routing_passage_within_a_hundred_and_forty_words() -> (
    None
):
    assert len(routing_passage().split()) <= 140


def test_the_server_instructions_hold_no_numbered_steps() -> None:
    assert re.findall(r"(?m)^\s*\d+[.)]\s", server_instructions()) == []
