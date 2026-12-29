"""Acceptance: the goals on every surface, the classes and census of the step's units, and
what the answer path never reads.

The pass rate rides each topic row of ``wiki_status`` ``summary``, ``vault`` ``overview``
and ``knotica overview`` exactly as ``goals.read`` answers it; the commands of the
``improve`` group print the goals, preview and run capped checks; a revealed sibling is
offered to the golden review and to nothing else; the census grows by exactly the twelve
units; approving a charter is ``instrument``, a person's act wherever it is attempted.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from drivers.access_calls import published_parameters
from drivers.census import census_entries
from drivers.control_center import knotica_from_cli, overview, topic_row
from drivers.entry_points import McpClient, _data
from drivers.goals_world import (
    A_GATE,
    A_PERSON,
    A_POLICY,
    AN_AGENT,
    GOALS_RECORD,
    STORED_SOURCE,
    a_charter,
    a_goal,
    answer,
    approve,
    asked_questions,
    charter_call,
    check,
    citing,
    commit_file_by_hand,
    commits_after,
    completion,
    first_approval,
    head,
    improve_cli,
    improve_in_process,
    items_by_id,
    kept,
    model_replaced,
    preview,
    read_goals,
    refusal,
    trailers,
)
from knotica.evals.llm import FakeLLMClient

REPO = Path(__file__).resolve().parents[2]
TOPIC = "agentic-systems"

#: The census and the published surface at the step's base, frozen here so no collection reads
#: git history: step 2.4's landed head (`dcbbd5f`), on which this step was rebased.
BASE_UNITS, BASE_READ, BASE_OPERATE, BASE_WRITE, BASE_INSTRUMENT = 130, 54, 16, 32, 20
BASE_ERROR_CODES = frozenset(
    {
        "ACCESS_DENIED",
        "ANCHOR_DEGRADED",
        "GIT_ERROR",
        "INVALID_ARGUMENT",
        "INVALID_CURSOR",
        "INVALID_FRONTMATTER",
        "LLM_API_ERROR",
        "LOCK_BUSY",
        "NOTE_NOT_FOUND",
        "NOT_CONFIGURED",
        "PAGE_NOT_FOUND",
        "RECORD_UNREADABLE",
        "RESERVED_NAME",
        "SEARCH_API_ERROR",
        "SECRET_SCRUBBED",
        "SOURCE_EXISTS",
        "SUGGESTION_NOT_APPROVED",
        "SUGGESTION_NOT_FOUND",
        "TOPIC_NOT_FOUND",
        "WRITER_FLOOR",
    }
)
BASE_INSTRUMENT_OPERATIONS = frozenset(
    {
        "autonomy",
        "band-adopt",
        "baseline-policy",
        "canary-freeze",
        "canary-noise-record",
        "canary-record",
        "golden-freeze",
        "golden-review",
        "rebaseline",
        "unattended-revert",
    }
)
BASE_PLUGIN_COMMANDS = 15
PUBLISHED_TOOLS = 21

NEW_UNITS = {
    "goals.read": "read",
    "hot.read": "read",
    "progress.read": "read",
    "cli: improve goals": "read",
    "cli: improve hot": "read",
    "cli: improve progress": "read",
    "hot.write": "write",
    "progress.append": "write",
    "cli: improve hot write": "write",
    "goals.check": "operate",
    "cli: improve goals check": "operate",
    "goals.charter": "instrument",
}
CHECK_FIELDS = ("passes", "closed_at", "checks_run", "checks_passed", "last_check", "sibling_check")


# --- the status surfaces ------------------------------------------------------------------


def _summary_row() -> dict[str, Any]:
    result = McpClient().call("wiki_status", {"view": "summary"})
    rows = _data(result.payload)["topics"]
    return next(row for row in rows if row.get("name", row.get("topic")) == TOPIC)


@pytest.mark.parametrize("approved", [0, 3])
def test_every_status_surface_answers_the_goals_as_goals_read_does(
    vault_config: Path, template_vault: Path, approved: int
) -> None:
    if approved:
        first_approval(approved)
    expected = read_goals()["goals"]

    over_json = json.loads(knotica_from_cli("overview", "--json").stdout)

    assert _summary_row()["goals"] == expected
    assert topic_row("main", TOPIC)["goals"] == expected
    assert over_json == overview()


@pytest.mark.parametrize(
    ("setup", "words"),
    [
        ("none", "no goals"),
        ("counted", "goals 0 of 3 passing"),
        ("retired", "no approved goals"),
        ("broken", "goals unreadable"),
    ],
)
def test_the_overview_table_prints_the_goals_in_words(
    vault_config: Path, template_vault: Path, setup: str, words: str
) -> None:
    _goals_in_state(template_vault, setup)

    table = knotica_from_cli("overview").stdout

    assert words in table


def _goals_in_state(vault: Path, state: str) -> None:
    if state in ("counted", "broken"):
        first_approval(3)
    if state == "retired":
        ids = list(first_approval(1))
        answer(charter_call("apply", goal_list=[], retire=ids))
    if state == "broken":
        commit_file_by_hand(vault, GOALS_RECORD, b"{ broken")


def test_an_unreadable_goals_record_leaves_the_topics_other_fields_as_they_were(
    vault_config: Path, template_vault: Path
) -> None:
    first_approval(1)
    # The hand-made commit itself moves the topic's last activity; that field is still read.
    moved = ("goals", "last_activity")
    before = {k: v for k, v in topic_row("main", TOPIC).items() if k not in moved}
    commit_file_by_hand(template_vault, GOALS_RECORD, b"{ broken")

    after = topic_row("main", TOPIC)

    assert after["goals"] == {"state": "unreadable", "reason": "malformed"}
    assert {k: v for k, v in after.items() if k not in moved} == before
    assert after["last_activity"]["status"] == "read"


def test_no_field_totals_averages_or_ranks_pass_rates(
    vault_config: Path, template_vault: Path
) -> None:
    first_approval(2)

    answered = overview()

    goal_places = _places_with_goal_words(answered)
    assert goal_places == {"vaults.topics.goals"}, goal_places


def _places_with_goal_words(answer_: Any, place: str = "") -> set[str]:
    found: set[str] = set()
    if isinstance(answer_, dict):
        for key, value in answer_.items():
            here = f"{place}.{key}".lstrip(".")
            if "goal" in key or "pass_rate" in key or "passing" == key:
                found.add(here if key != "passing" else place)
            found |= _places_with_goal_words(value, here)
    elif isinstance(answer_, list):
        for item in answer_:
            found |= _places_with_goal_words(item, place)
    return found


# --- the golden review and the canary -----------------------------------------------------


def _staging_row(vault: Path) -> None:
    """A reviewed row in the golden staging file, written as a plain file as bootstrap does.

    The staging file is never committed (git ignores it), so it is not a hand commit.
    """
    row = {
        "question": "Which sentence does the reviewed page hold?",
        "reference_answer": "It.",
        "citations": [],
        "pages_used": [f"{TOPIC}/agent-memory.md"],
        "support": [],
    }
    staging = vault / TOPIC / ".knotica" / "datasets" / "golden.staging.jsonl"
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(json.dumps(row) + "\n", encoding="utf-8")


def _bytes_of(vault: Path, *relatives: str) -> dict[str, bytes | None]:
    return {r: (vault / r).read_bytes() if (vault / r).is_file() else None for r in relatives}


def test_golden_load_offers_exactly_the_revealed_sibling_and_nothing_reaches_the_sets(
    vault_config: Path, template_vault: Path
) -> None:
    _staging_row(template_vault)
    revealed, sealed, unanswered = first_approval(3)
    watched = (
        f"{TOPIC}/.knotica/datasets/qa.jsonl",
        f"{TOPIC}/.knotica/datasets/golden.staging.jsonl",
    )
    before = _bytes_of(template_vault, *watched)
    from drivers.goals_world import FailsAt

    with model_replaced(FakeLLMClient([citing(STORED_SOURCE), citing(STORED_SOURCE)])):
        check(revealed)
    with model_replaced(FailsAt(FakeLLMClient([citing(STORED_SOURCE)]), at=2)):
        check(unanswered)
    loaded = answer(
        McpClient().call("improve", {"action": "golden", "golden_action": "load", "topic": TOPIC})
    )

    text = json.dumps(loaded)
    sibling_of = {g: a_goal(n)["sibling"] for n, g in enumerate([revealed, sealed, unanswered], 1)}
    assert sibling_of[revealed] in text and revealed in text
    assert sibling_of[sealed] not in text and sibling_of[unanswered] not in text
    assert _bytes_of(template_vault, *watched) == before
    assert not list(template_vault.glob(f"{TOPIC}/.knotica/canary*"))


def test_query_search_and_lint_never_return_the_steps_files(
    vault_config: Path, template_vault: Path
) -> None:
    marker = "Quokkalattice zephyrine"
    for name in ("goals.json", "charter.json", "HOT.md", "progress.md"):
        commit_file_by_hand(template_vault, f"{TOPIC}/.knotica/{name}", f"{marker}\n".encode())
    client = McpClient()
    fake = FakeLLMClient([citing(STORED_SOURCE)])

    with model_replaced(fake):
        queried = client.call("query", {"topic": TOPIC, "question": marker})
    searched = client.call("search", {"query": marker, "topic": TOPIC})
    linted = client.call("tend", {"action": "lint_check", "topic": TOPIC})

    assert marker not in json.dumps([searched.payload, linted.payload])
    assert marker not in json.dumps([c.system for c in fake.calls]) + str(
        [m for c in fake.calls for m in c.messages][1:]
    )
    del queried


# --- the command line ---------------------------------------------------------------------


def test_the_goals_command_prints_the_table_and_its_json_is_goals_read(
    vault_config: Path, template_vault: Path
) -> None:
    first_approval(2)

    table = improve_cli("goals", "--topic", TOPIC)
    as_json = improve_cli("goals", "--topic", TOPIC, "--json")

    assert table.exit_code == 0 and "0 of 2 passing" in table.stdout
    assert "failing, never checked" in table.stdout
    assert json.loads(as_json.stdout) == read_goals(limit=20)


def test_the_check_command_without_an_amount_previews_and_asks_nothing(
    vault_config: Path, template_vault: Path
) -> None:
    first_approval(2)
    before = (template_vault / GOALS_RECORD).read_bytes()

    run = improve_cli("goals", "check", "--topic", TOPIC, "--failing")

    assert run.exit_code == 0 and "--confirm-usd" in run.stdout and "--vault" in run.stdout
    assert (template_vault / GOALS_RECORD).read_bytes() == before


@pytest.mark.parametrize(
    ("args", "status"),
    [
        (["--failing", "--goal", "g-001"], 2),
        ([], 2),
        (["--goal", "g-999"], 1),
        (["--failing", "--confirm-usd", "0.000001"], 1),
        (["--failing", "--confirm-usd", "-1"], 2),
    ],
    ids=["both", "neither", "unknown-goal", "below-estimate", "not-positive"],
)
def test_each_exit_status_of_the_check_command_arises_on_its_case(
    vault_config: Path, template_vault: Path, args: list[str], status: int
) -> None:
    first_approval(2)

    assert improve_cli("goals", "check", "--topic", TOPIC, *args).exit_code == status


# A run with an amount asks a model, so it is driven in this process with the stand-in.


def _priority_unlike_id_order() -> list[tuple[str, dict[str, Any]]]:
    """Three never-checked goals, approved again so their priority is not their id order."""
    by_id = first_approval(3)
    first, second, third = by_id
    order = [third, first, second]
    approve([kept(g, by_id[g]) for g in order])
    return [(g, by_id[g]) for g in order]


def _estimate_of(priority: list[tuple[str, dict[str, Any]]]) -> float:
    """What checking every goal costs, as the free previews of ``goals.check`` price each."""
    return sum(answer(preview(goal_id))["estimated_usd"] for goal_id, _ in priority)


def _goal_asked(request_text: str, priority: list[tuple[str, dict[str, Any]]]) -> str:
    return next(g for g, drafted in priority if drafted["question"] in request_text)


def _check_failing(amount: float) -> Any:
    args = ("goals", "check", "--topic", TOPIC, "--vault", "main", "--failing")
    return improve_in_process(*args, "--confirm-usd", repr(amount))


@pytest.mark.parametrize("factor", [1, 2], ids=["at-the-estimate", "above-the-estimate"])
def test_a_confirmed_amount_checks_the_failing_goals_in_priority_order_one_commit_each(
    vault_config: Path, template_vault: Path, factor: int
) -> None:
    priority = _priority_unlike_id_order()
    amount = factor * _estimate_of(priority)
    before = head(template_vault)
    model = FakeLLMClient([citing("nothing2000here")])

    with model_replaced(model):
        run = _check_failing(amount)

    made = commits_after(template_vault, before)
    assert run.exit_code == 0, run.stderr
    asked = [_goal_asked(text, priority) for text in asked_questions(model)]
    assert asked == [goal_id for goal_id, _ in priority], "one request per goal, by priority"
    operations = [trailers(template_vault, sha)["Knotica-Operation"] for sha in made]
    assert operations == ["goal-verdict"] * len(priority), "one commit per checked goal"


def test_a_run_stops_making_requests_once_it_has_spent_the_confirmed_amount(
    vault_config: Path, template_vault: Path
) -> None:
    """Each answer reports a usage that costs far more than the estimate of the whole run."""
    priority = _priority_unlike_id_order()
    amount = _estimate_of(priority)
    costly = completion("An answer that cost more than planned.", ["nothing2000here"], 50_000_000)
    model = FakeLLMClient([costly])

    with model_replaced(model):
        run = _check_failing(amount)

    checks_run = {g: item["checks_run"] for g, item in items_by_id(read_goals()).items()}
    assert run.exit_code == 1, "a run that stopped short exits 1"
    assert model.call_count == 1, "no request once the amount is spent"
    assert checks_run == {priority[0][0]: 1, priority[1][0]: 0, priority[2][0]: 0}


def test_an_amount_below_the_estimate_is_refused_and_asks_nothing(
    vault_config: Path, template_vault: Path
) -> None:
    priority = _priority_unlike_id_order()
    amount = _estimate_of(priority) / 2
    before = head(template_vault)
    model = FakeLLMClient([citing("nothing2000here")])

    with model_replaced(model):
        run = _check_failing(amount)

    assert run.exit_code != 0, "an amount below the estimate is refused"
    assert (model.call_count, head(template_vault)) == (0, before)


def test_the_goals_commands_exit_three_when_not_configured(unconfigured_env: Path) -> None:
    assert improve_cli("goals", "--topic", TOPIC).exit_code == 3


# --- the charter command ------------------------------------------------------------------


def test_the_charter_command_exists_and_applies_only_after_the_owner_approves() -> None:
    text = (REPO / "commands" / "charter.md").read_text(encoding="utf-8")
    reference = (REPO / "docs" / "reference.md").read_text(encoding="utf-8")

    assert "/knotica:charter" in reference
    assert "principal_kind=" not in text and "principal_id=" not in text
    apply_at = text.index("mode=apply")
    assert "approve" in text[:apply_at].lower(), "the apply must follow the owner's approval"
    assert "goals_action=charter" in text


# --- classes, census, access ---------------------------------------------------------------


def test_the_census_lists_the_twelve_units_with_their_classes_and_grows_by_exactly_them() -> None:
    entries = dict(census_entries())
    counts = {c: sum(1 for v in entries.values() if v == c) for c in set(entries.values())}

    assert {u: entries.get(u) for u in NEW_UNITS} == NEW_UNITS
    # Of the floors: replay, group and verdicts' read, three reads; their switch, two instruments.
    assert len(census_entries()) == BASE_UNITS + 12 + 6 + 11 + 5  # and the session protocol's six
    assert (counts["read"], counts["operate"], counts["write"], counts["instrument"]) == (
        BASE_READ + 6 + 2 + 5 + 3,  # and the session protocol's two
        BASE_OPERATE + 2,
        BASE_WRITE + 3 + 4 + 2,  # and the session protocol's four
        BASE_INSTRUMENT + 1 + 4 + 2,
    )


def test_the_published_surface_and_codes_grow_only_as_the_step_says() -> None:
    from knotica.core.capabilities import INSTRUMENT_OPERATIONS
    from knotica.core.errors import ErrorCode
    from knotica.core.operation_classes import TransactionOperation
    from support.dispatch import build_full_server, list_tools

    trailers = {m.trailer: m.cls for m in TransactionOperation}

    assert len(list_tools(build_full_server())) == PUBLISHED_TOOLS
    assert {c.value for c in ErrorCode} - BASE_ERROR_CODES == {
        "GOAL_NOT_FOUND", "CLAIM_HELD", "UNCLEAN_EXIT"}  # fmt: skip
    assert {
        t: trailers.get(t)
        for t in ("goals-approve", "hot-write", "goal-verdict", "progress-append")
    } == {
        "goals-approve": "decision",
        "hot-write": "decision",
        "goal-verdict": "record",
        "progress-append": "record",
    }
    assert {m.trailer for m in INSTRUMENT_OPERATIONS} - BASE_INSTRUMENT_OPERATIONS == {
        "goals-approve",
        "vault-charter-approve",
        "floors-switch",
    }
    assert len(list((REPO / "commands").glob("*.md"))) - 1 == BASE_PLUGIN_COMMANDS + 1 + 2


def test_no_published_parameter_sets_a_goals_check_fields() -> None:
    offending = {
        tool: names & set(CHECK_FIELDS)
        for tool, names in published_parameters().items()
        if names & set(CHECK_FIELDS)
    }

    assert offending == {}


@pytest.mark.parametrize("declaration", [AN_AGENT, A_GATE, A_POLICY], ids=lambda d: d.kind)
def test_approving_a_charter_is_refused_to_every_kind_but_a_person(
    vault_config: Path, template_vault: Path, declaration: Any
) -> None:
    result = charter_call(
        "apply", goal_list=[a_goal(1)], charter=a_charter(), declaration=declaration
    )

    assert refusal(result).get("code") == "ACCESS_DENIED"
    assert not (template_vault / GOALS_RECORD).exists()


def test_a_person_may_approve_a_charter(vault_config: Path, template_vault: Path) -> None:
    applied = answer(
        charter_call("apply", goal_list=[a_goal(1)], charter=a_charter(), declaration=A_PERSON)
    )

    assert applied["committed"] is True


def test_the_writer_refuses_an_approval_commit_for_a_principal_that_is_not_a_person(
    vault_config: Path, template_vault: Path
) -> None:
    from knotica.core.errors import KnoticaError
    from knotica.core.operation_classes import TransactionOperation
    from knotica.core.principal import Principal
    from knotica.core.transaction import VaultTransaction
    from knotica.store import LocalFSStore

    operation = next((m for m in TransactionOperation if m.trailer == "goals-approve"), None)
    assert operation is not None, "no operation goals-approve is declared"

    with pytest.raises(KnoticaError) as refused:
        with VaultTransaction(
            LocalFSStore(template_vault),
            template_vault,
            operation,
            TOPIC,
            "approval",
            principal=Principal("agent", "night-run", "mcp"),
        ) as txn:
            txn.write(GOALS_RECORD, "{}\n")

    assert refused.value.code == "ACCESS_DENIED"
