"""``knotica improve goals`` and ``improve goals check``: the goals on the command line.

Each case runs ``knotica.cli.main`` in process against a configured scratch vault with real git
history, a scripted model client in place of the real one, and reads the exit status and both
streams. The read prints what ``goals.read`` answers, so these cases hold what the command adds:
the table and its words, the preview that asks nothing, the amount that caps a run, the lines
and the summary of a run, and the exit status each case ends in.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from support.vault import git_commit_count, run_git

import knotica.cli as cli_mod
from knotica.cli import goals as goals_cli
from knotica.cli.common import (
    EXIT_ACCESS_DENIED,
    EXIT_ERROR,
    EXIT_MISUSE,
    EXIT_NOT_CONFIGURED,
    EXIT_SUCCESS,
)
from knotica.core.access import SHIPPED_POLICY, Policy
from knotica.core.capabilities import CLASSES
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.goals.check import ESTIMATE_INPUT_TOKENS, ESTIMATE_OUTPUT_TOKENS
from knotica.core.goals.read import read_goals
from knotica.core.goals.record import GoalsRecord, goals_path, parse_goals
from knotica.core.operations.goals_record import approve_goals
from knotica.core.principal import Principal
import knotica.evals.llm as llm_mod
from knotica.evals.llm import Completion, FakeLLMClient, TokenUsage
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
OWNER = Principal("human", "owner", "mcp")
STORED = ("wang2024awm", "wang2024awm-s02-method", "smith2025case")
FIRST, SECOND, THIRD = "g-001", "g-002", "g-003"
START = datetime(2026, 12, 17, 10, 0, 0, tzinfo=UTC)
LATER = datetime(2026, 12, 19, 10, 0, 0, tzinfo=UTC)
MUST_CITE = ["wang2024awm", "wang2024awm-s02-method"]
RIGHT = ("wang2024awm",)
WRONG = ("smith2025case",)

#: One request of the size the estimate assumes, at the shipped query model's price.
REQUEST_USD = 0.06
REQUEST_USAGE = TokenUsage(input_tokens=ESTIMATE_INPUT_TOKENS, output_tokens=ESTIMATE_OUTPUT_TOKENS)
COSTLY_USAGE = TokenUsage(input_tokens=ESTIMATE_INPUT_TOKENS, output_tokens=50_000_000)

AN_AGENT = ["--principal-kind", "agent", "--principal-id", "night-run"]


class Ran:
    """One run of the command line: its exit status and what it said on each stream."""

    def __init__(self, code: int, out: str, err: str) -> None:
        self.code, self.out, self.err = code, out, err


type RunCommand = Callable[..., Ran]


@pytest.fixture
def run(capsys: pytest.CaptureFixture[str]) -> RunCommand:
    def _run(*arguments: str, policy: Policy | None = None) -> Ran:
        capsys.readouterr()
        try:
            code = cli_mod.main(["improve", *arguments], policy=policy or SHIPPED_POLICY)
        except SystemExit as refused:  # a parser refusal carries its exit status
            code = refused.code if isinstance(refused.code, int) else EXIT_MISUSE
        captured = capsys.readouterr()
        return Ran(code, captured.out, captured.err)

    return _run


# --- the world ----------------------------------------------------------------------------


def question(number: int) -> str:
    return f"What does the stored source say about workflow item {number}?"


def a_goal(number: int) -> dict[str, Any]:
    return {
        "question": question(number),
        "must_cite": MUST_CITE,
        "sibling": f"Which method does workflow item {number} rely on, per its source?",
    }


CHARTER = {
    "summary": "What agents keep between sessions, and how they find it again.",
    "covers": ["workflow memory", "retrieval of past sessions"],
    "leaves_out": ["model fine-tuning"],
    "owner_words": "I want this topic to tell me what an agent should remember.",
}


def approve(vault: Path, **request: Any) -> None:
    approve_goals(
        LocalFSStore(vault),
        vault,
        TOPIC,
        request,
        mode="apply",
        clock=lambda: START,
        principal=OWNER,
    )


def kept(number: int) -> dict[str, Any]:
    """Goal ``g-00<number>`` as the first approval drafted it, so an approval keeps it."""
    return {"id": f"g-{number:03d}", **a_goal(number)}


@pytest.fixture
def vault(vault_config: Path, template_vault: Path) -> Path:
    """The configured template vault with its sources stored and three goals approved, none checked."""
    for name in STORED:
        relative = f"sources/{TOPIC}/{name}.md"
        if not (template_vault / relative).exists():
            (template_vault / relative).write_text(f"The text of {name}.\n", encoding="utf-8")
            run_git(template_vault, "add", "--", relative)
            run_git(template_vault, "commit", "-q", "-m", f"by hand: {relative}")
    approve(template_vault, charter=CHARTER, goal_list=[a_goal(1), a_goal(2), a_goal(3)])
    return template_vault


def says(cited: Sequence[str] = RIGHT, usage: TokenUsage = REQUEST_USAGE) -> Completion:
    text = json.dumps({"answer": "An answer.", "citations": list(cited)})
    return Completion(text=text, usage=usage)


class Model:
    """The model the command builds, replaced by a scripted one; ``built`` counts the builds."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.client = FakeLLMClient(says())
        self.built = 0
        monkeypatch.setattr(llm_mod, "AnthropicClient", self._build)

    def _build(self) -> FakeLLMClient:
        self.built += 1
        return self.client

    def replies(self, *replies: Completion) -> None:
        self.client = FakeLLMClient(list(replies))

    @property
    def requests(self) -> int:
        return self.client.call_count


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch) -> Model:
    return Model(monkeypatch)


def stored(vault: Path) -> dict[str, Any]:
    record = parse_goals((vault / goals_path(TOPIC)).read_text(encoding="utf-8"))
    assert isinstance(record, GoalsRecord)
    return {goal.id: goal for goal in record.goals}


def check_first(
    vault: Path, model: Model, goal_id: str, *replies: Completion, at: datetime
) -> None:
    """Check one goal through the command, as an earlier run of it would have."""
    model.replies(*replies)
    amount = "1.0"
    ran = _main(
        "goals", "check", "--topic", TOPIC, "--goal", goal_id, "--confirm-usd", amount, at=at
    )
    assert ran == EXIT_SUCCESS


def _main(*arguments: str, at: datetime) -> int:
    original = goals_cli._clock  # noqa: SLF001 -- the seam a test replaces
    goals_cli._clock = lambda: at  # noqa: SLF001
    try:
        return cli_mod.main(["improve", *arguments])
    finally:
        goals_cli._clock = original  # noqa: SLF001


def in_every_state(vault: Path, model: Model) -> None:
    """g-001 closed and then reopened, g-002 closed, g-003 failing on its first check."""
    check_first(vault, model, FIRST, says(RIGHT), at=START)
    check_first(vault, model, FIRST, says(WRONG), at=LATER)
    check_first(vault, model, SECOND, says(RIGHT), at=START)


# --- improve goals --------------------------------------------------------------------------


def test_the_goals_command_prints_the_rate_the_charter_and_a_row_per_goal(
    vault: Path, run: RunCommand
) -> None:
    ran = run("goals", "--topic", TOPIC)

    lines = ran.out.splitlines()
    assert ran.code == EXIT_SUCCESS and ran.err == ""
    assert lines[0] == f"{TOPIC}: 0 of 3 passing"
    assert lines[1].startswith("Charter") and "What agents keep between sessions" in lines[1]
    assert lines[2] == "Covers      workflow memory; retrieval of past sessions"
    assert lines[3] == "Leaves out  model fine-tuning"
    header, *rows = lines[4:]
    assert header.split() == ["#", "id", "state", "question", "sources"]
    assert [row.split()[:2] for row in rows] == [["1", FIRST], ["2", SECOND], ["3", THIRD]]
    assert all("failing, never checked" in row for row in rows)
    assert all("wang2024awm, +1" in row and question(1)[:20] in row for row in rows[:1])


def test_each_state_of_a_goal_is_said_in_its_own_words(
    vault: Path, model: Model, run: RunCommand, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COLUMNS", "300")
    in_every_state(vault, model)
    check_first(vault, model, THIRD, says(()), at=START)

    rows = {line.split()[1]: line for line in run("goals", "--topic", TOPIC).out.splitlines()[5:]}

    assert "failing: reopened 19 Dec, closed 17 Dec" in rows[FIRST]
    assert "passing, closed 17 Dec" in rows[SECOND]
    assert "failing: last check 17 Dec cited nothing" in rows[THIRD]


def test_a_check_that_cited_an_unstored_or_the_wrong_source_says_which_reason(
    vault: Path, model: Model, run: RunCommand, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COLUMNS", "300")
    check_first(vault, model, FIRST, says(("not-a-stored-source",)), at=START)
    check_first(vault, model, SECOND, says(WRONG), at=START)

    rows = {line.split()[1]: line for line in run("goals", "--topic", TOPIC).out.splitlines()[5:]}

    assert "cited a source that is not stored" in rows[FIRST]
    assert "did not cite any of wang2024awm, wang2024awm-s02-method" in rows[SECOND]


def test_the_failing_and_passing_filters_keep_the_rank_each_goal_has_among_all(
    vault: Path, model: Model, run: RunCommand
) -> None:
    check_first(vault, model, SECOND, says(RIGHT), at=START)

    failing = run("goals", "--topic", TOPIC, "--failing").out.splitlines()
    passing = run("goals", "--topic", TOPIC, "--passing").out.splitlines()

    assert [line.split()[:2] for line in failing[5:]] == [["1", FIRST], ["3", THIRD]]
    assert [line.split()[:2] for line in passing[5:]] == [["2", SECOND]]


def test_both_filters_together_are_a_misuse_that_reads_nothing(
    vault: Path, run: RunCommand
) -> None:
    ran = run("goals", "--topic", TOPIC, "--failing", "--passing")

    assert (ran.code, ran.out) == (EXIT_MISUSE, "")
    assert "--failing" in ran.err and "--passing" in ran.err


def test_the_json_is_the_object_goals_read_answers_for_the_whole_list(
    vault: Path, model: Model, run: RunCommand
) -> None:
    in_every_state(vault, model)

    ran = run("goals", "--topic", TOPIC, "--json")

    expected = read_goals(LocalFSStore(vault), TOPIC, which="all", limit=50, cursor="")
    shown = json.loads(ran.out)
    assert ran.code == EXIT_SUCCESS
    assert {key: value for key, value in shown.items() if key != "next_stage"} == expected
    assert shown["next_stage"]["lane"] == "improve"


def test_a_topic_with_no_goals_says_so_and_names_how_to_draft_them(
    vault_config: Path, template_vault: Path, run: RunCommand
) -> None:
    ran = run("goals", "--topic", TOPIC)

    assert ran.code == EXIT_SUCCESS and ran.out.splitlines() == [f"{TOPIC}: no goals"]
    assert "/knotica:charter" in ran.err or "goals_action=charter" in ran.err


def test_a_record_that_cannot_be_read_is_exit_one_with_its_json_still_printed(
    vault: Path, run: RunCommand
) -> None:
    (vault / goals_path(TOPIC)).write_text("not a goals record", encoding="utf-8")

    plain = run("goals", "--topic", TOPIC)
    as_json = run("goals", "--topic", TOPIC, "--json")

    assert plain.code == as_json.code == EXIT_ERROR
    assert "cannot be read" in plain.err and "restore it from the vault's history" in plain.err
    assert json.loads(as_json.out)["goals"] == {"state": "unreadable", "reason": "malformed"}


def test_no_line_of_the_table_passes_the_terminal_width(
    vault: Path, run: RunCommand, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COLUMNS", "80")

    ran = run("goals", "--topic", TOPIC)

    assert max(len(line) for line in ran.out.splitlines()) <= 80
    assert question(1)[:12] in ran.out


def test_a_topic_the_vault_does_not_hold_is_exit_one(vault: Path, run: RunCommand) -> None:
    ran = run("goals", "--topic", "no-such-topic")

    assert (ran.code, ran.out) == (EXIT_ERROR, "")
    assert "no-such-topic" in ran.err


def test_a_command_with_no_topic_is_a_misuse(vault: Path, run: RunCommand) -> None:
    assert run("goals").code == EXIT_MISUSE
    assert run("goals", "check", "--failing").code == EXIT_MISUSE


@pytest.mark.parametrize("arguments", [["goals"], ["goals", "check", "--failing"]])
def test_no_vault_configured_is_exit_three(
    arguments: list[str], unconfigured_env: Path, run: RunCommand
) -> None:
    assert run(*arguments, "--topic", TOPIC).code == EXIT_NOT_CONFIGURED


def test_a_vault_the_configuration_does_not_hold_is_exit_three_naming_it(
    vault: Path, run: RunCommand
) -> None:
    ran = run("goals", "--topic", TOPIC, "--vault", "elsewhere")

    assert ran.code == EXIT_NOT_CONFIGURED and "elsewhere" in ran.err


# --- improve goals check: the preview --------------------------------------------------------


def test_a_check_without_an_amount_previews_and_asks_nothing(
    vault: Path, model: Model, run: RunCommand
) -> None:
    commits = git_commit_count(vault)
    before = (vault / goals_path(TOPIC)).read_bytes()

    ran = run("goals", "check", "--topic", TOPIC, "--failing")

    assert ran.code == EXIT_SUCCESS and ran.err == ""
    assert (model.built, model.requests, git_commit_count(vault)) == (0, 0, commits)
    assert (vault / goals_path(TOPIC)).read_bytes() == before
    text = ran.out
    assert "nothing was asked and nothing was written" in text
    assert re.search(
        rf"^Vault\s+\S+ \({re.escape(str(vault))}, the configured default\)", text, re.M
    )
    assert re.search(rf"^Topic\s+{TOPIC}$", text, re.M)
    assert re.search(r"^Goals\s+3 to check: g-001, g-002, g-003 \(priority order\)", text, re.M)
    assert re.search(r"^Model\s+\S+ \(\[models\]\.query\), baseline program", text, re.M)
    assert re.search(
        r"^Queries\s+6: one per goal, plus one sibling for each of the 3 goals", text, re.M
    )
    assert re.search(r"^Estimate\s+\$0\.36 \(about \$0\.06 a query, price table\)", text, re.M)


def test_the_preview_prints_the_command_that_runs_it_with_the_vault_and_a_confirmable_amount(
    vault: Path, model: Model, run: RunCommand
) -> None:
    previewed = run("goals", "check", "--topic", TOPIC, "--failing", "--vault", "main")

    line = next(row for row in previewed.out.splitlines() if row.startswith("To run"))
    command = line.removeprefix("To run").strip()
    assert command.startswith("knotica improve goals check --topic agentic-systems --failing")
    assert "--vault main" in command and "--confirm-usd 0.45" in command
    typed = command.removeprefix("knotica improve ").split()
    assert run(*typed).code == EXIT_SUCCESS


def test_a_vault_named_by_the_flag_is_said_to_be_named_by_it(vault: Path, run: RunCommand) -> None:
    ran = run("goals", "check", "--topic", TOPIC, "--failing", "--vault", "main")

    assert "named by --vault" in ran.out


def test_the_json_of_a_preview_holds_the_plan_and_no_check(
    vault: Path, model: Model, run: RunCommand
) -> None:
    ran = run("goals", "check", "--topic", TOPIC, "--failing", "--json")

    shown = json.loads(ran.out)
    assert ran.code == EXIT_SUCCESS and model.requests == 0
    assert shown["schema_version"] == 1 and shown["preview"] is True
    assert shown["goals_to_check"] == [FIRST, SECOND, THIRD] and shown["queries"] == 6
    assert shown["estimated_usd"] == pytest.approx(6 * REQUEST_USD)
    assert (shown["confirm_usd"], shown["checks"], shown["spent_usd"], shown["stopped"]) == (
        None,
        [],
        0.0,
        None,
    )
    assert shown["vault"]["chosen_by"] == "default" and shown["goals"]["state"] == "counted"


def test_every_goal_named_by_the_flag_is_checked_in_priority_order_and_no_other(
    vault: Path, model: Model, run: RunCommand
) -> None:
    ran = run("goals", "check", "--topic", TOPIC, "--goal", THIRD, "--goal", FIRST)

    assert re.search(r"^Goals\s+2 to check: g-001, g-003 \(priority order\)", ran.out, re.M)


def test_nothing_failing_to_check_is_a_success_that_says_so(
    vault: Path, model: Model, run: RunCommand
) -> None:
    for goal_id in (FIRST, SECOND, THIRD):
        check_first(vault, model, goal_id, says(RIGHT), at=START)
    commits = git_commit_count(vault)

    ran = run("goals", "check", "--topic", TOPIC, "--failing", "--confirm-usd", "1")

    assert (ran.code, ran.out) == (EXIT_SUCCESS, "")
    assert "no failing goal" in ran.err and git_commit_count(vault) == commits


# --- improve goals check: what is refused ----------------------------------------------------


@pytest.mark.parametrize(
    "arguments",
    [
        pytest.param([], id="neither"),
        pytest.param(["--failing", "--goal", FIRST], id="both"),
        pytest.param(["--failing", "--confirm-usd", "-1"], id="negative"),
        pytest.param(["--failing", "--confirm-usd", "0"], id="zero"),
        pytest.param(["--failing", "--confirm-usd", "nan"], id="not-a-number"),
        pytest.param(["--failing", "--confirm-usd", "inf"], id="unbounded"),
        pytest.param(["--failing", "--confirm-usd", "abc"], id="not-an-amount"),
        pytest.param(["--passing"], id="passing-is-not-a-flag-of-check"),
    ],
)
def test_a_misused_check_exits_two_before_it_asks_or_writes_anything(
    vault: Path, model: Model, run: RunCommand, arguments: list[str]
) -> None:
    commits = git_commit_count(vault)

    ran = run("goals", "check", "--topic", TOPIC, *arguments)

    assert ran.code == EXIT_MISUSE and ran.out == ""
    assert (model.built, model.requests, git_commit_count(vault)) == (0, 0, commits)


def test_an_amount_below_the_estimate_is_refused_naming_both_and_asks_nothing(
    vault: Path, model: Model, run: RunCommand
) -> None:
    commits = git_commit_count(vault)

    ran = run("goals", "check", "--topic", TOPIC, "--failing", "--confirm-usd", "0.3599")

    assert (ran.code, ran.out) == (EXIT_ERROR, "")
    assert "$0.3599" in ran.err and "$0.36" in ran.err and "--confirm-usd" in ran.err
    assert (model.built, model.requests, git_commit_count(vault)) == (0, 0, commits)


def test_an_amount_equal_to_the_estimate_is_accepted(
    vault: Path, model: Model, run: RunCommand
) -> None:
    ran = run("goals", "check", "--topic", TOPIC, "--failing", "--confirm-usd", "0.36")

    assert ran.code == EXIT_SUCCESS and model.built == 1


@pytest.mark.parametrize("goal_id", ["g-999", "not-an-id"])
def test_a_goal_the_topic_does_not_hold_is_exit_one(
    vault: Path, model: Model, run: RunCommand, goal_id: str
) -> None:
    ran = run("goals", "check", "--topic", TOPIC, "--goal", goal_id, "--confirm-usd", "1")

    assert (ran.code, ran.out) == (EXIT_ERROR, "")
    assert goal_id in ran.err and model.requests == 0


def test_a_retired_goal_is_exit_one_and_nothing_is_asked(
    vault: Path, model: Model, run: RunCommand
) -> None:
    approve(vault, retire=[SECOND])

    ran = run("goals", "check", "--topic", TOPIC, "--goal", SECOND, "--confirm-usd", "1")

    assert ran.code == EXIT_ERROR and "retired" in ran.err and model.requests == 0


def test_a_record_that_cannot_be_read_refuses_the_check(
    vault: Path, model: Model, run: RunCommand
) -> None:
    (vault / goals_path(TOPIC)).write_text("not a goals record", encoding="utf-8")

    ran = run("goals", "check", "--topic", TOPIC, "--failing", "--confirm-usd", "1")

    assert ran.code == EXIT_ERROR and "cannot be read" in ran.err and model.requests == 0


def test_a_model_the_price_table_does_not_price_is_exit_two_with_or_without_an_amount(
    vault_config: Path, vault: Path, model: Model, run: RunCommand
) -> None:
    with vault_config.open("a", encoding="utf-8") as config:
        config.write('\n[models]\nquery = "a-model-nobody-priced"\n')

    preview = run("goals", "check", "--topic", TOPIC, "--failing")
    confirmed = run("goals", "check", "--topic", TOPIC, "--failing", "--confirm-usd", "5")

    assert preview.code == confirmed.code == EXIT_MISUSE
    assert "a-model-nobody-priced" in confirmed.err and "price table" in confirmed.err
    assert (model.built, model.requests) == (0, 0)


def test_a_policy_that_withholds_operate_refuses_a_check_and_still_reads(
    vault: Path, model: Model, run: RunCommand
) -> None:
    no_operate = Policy({"human": frozenset(CLASSES), "agent": frozenset(CLASSES) - {"operate"}})

    check = run(
        "goals", "check", "--topic", TOPIC, "--failing", "--confirm-usd", "1", *AN_AGENT,
        policy=no_operate,
    )  # fmt: skip
    read = run("goals", "--topic", TOPIC, *AN_AGENT, policy=no_operate)

    assert (check.code, read.code) == (EXIT_ACCESS_DENIED, EXIT_SUCCESS)
    assert model.built == 0


# --- improve goals check: a run --------------------------------------------------------------


def test_a_confirmed_run_checks_each_goal_in_priority_order_one_commit_apiece(
    vault: Path, model: Model, run: RunCommand
) -> None:
    approve(vault, goal_list=[kept(3), kept(1), kept(2)])
    ids_in_priority = [THIRD, FIRST, SECOND]
    commits = git_commit_count(vault)
    model.replies(says(WRONG))

    ran = run("goals", "check", "--topic", TOPIC, "--failing", "--confirm-usd", "1")

    asked = [call.messages[-1].content for call in model.client.calls]
    assert ran.code == EXIT_SUCCESS, ran.err
    assert [next(n for n in (1, 2, 3) if question(n) in text) for text in asked] == [3, 1, 2]
    assert git_commit_count(vault) == commits + 3
    assert [line.split()[0] for line in ran.out.splitlines()[:3]] == ids_in_priority


def test_a_failing_verdict_is_a_line_and_not_a_failure(
    vault: Path, model: Model, run: RunCommand
) -> None:
    model.replies(says(WRONG))

    ran = run("goals", "check", "--topic", TOPIC, "--goal", FIRST, "--confirm-usd", "1")

    line = ran.out.splitlines()[0]
    assert ran.code == EXIT_SUCCESS
    assert re.fullmatch(r"g-001  fail  did not cite any of .+  recorded [0-9a-f]{7}", line)
    assert not stored(vault)[FIRST].check.passes


def test_a_passing_verdict_says_what_it_cited_and_that_the_goal_closed(
    vault: Path, model: Model, run: RunCommand
) -> None:
    model.replies(says(RIGHT))

    ran = run("goals", "check", "--topic", TOPIC, "--goal", FIRST, "--confirm-usd", "1")

    line = ran.out.splitlines()[0]
    assert re.fullmatch(
        r"g-001  pass  cited wang2024awm; closed; sibling offered  recorded \w{7}", line
    )


def test_a_first_close_whose_sibling_request_failed_says_so_on_its_line(
    vault: Path, model: Model, run: RunCommand
) -> None:
    answers_once = FakeLLMClient(says(RIGHT))

    class SiblingDown:
        def complete(self, **request: Any) -> Completion:
            if answers_once.call_count:
                raise KnoticaError(ErrorCode.LLM_API_ERROR, "The model service is down.")
            return answers_once.complete(**request)

    model.client = SiblingDown()  # type: ignore[assignment]

    ran = run("goals", "check", "--topic", TOPIC, "--goal", FIRST, "--confirm-usd", "1")

    line = ran.out.splitlines()[0]
    assert ran.code == EXIT_SUCCESS, ran.err
    assert re.fullmatch(
        r"g-001  pass  cited wang2024awm; closed; sibling not answered  recorded \w{7}", line
    )


def test_a_run_that_checked_every_goal_exits_zero_though_its_last_check_passed_the_amount(
    vault: Path, model: Model, run: RunCommand
) -> None:
    model.replies(says(RIGHT, COSTLY_USAGE), says(RIGHT))

    ran = run("goals", "check", "--topic", TOPIC, "--goal", FIRST, "--confirm-usd", "0.12")

    assert ran.code == EXIT_SUCCESS and model.requests == 2
    assert "Stopped" not in ran.err and "Not checked" not in ran.err
    assert "closed; sibling offered" in ran.out.splitlines()[0]
    assert ran.out.splitlines()[-1].startswith("Checked 1 of 1;")


def test_the_summary_names_what_was_checked_what_was_spent_and_the_new_pass_rate(
    vault: Path, model: Model, run: RunCommand
) -> None:
    model.replies(says(RIGHT), says(RIGHT), says(WRONG), says(RIGHT), says(RIGHT))

    ran = run("goals", "check", "--topic", TOPIC, "--failing", "--confirm-usd", "0.5")

    summary = ran.out.splitlines()[-1]
    assert summary == f"Checked 3 of 3; spent $0.30 of $0.50; {TOPIC} now 2 of 3 passing."


def test_the_run_signs_each_verdict_with_the_requester_the_command_declared(
    vault: Path, model: Model, run: RunCommand
) -> None:
    run("goals", "check", "--topic", TOPIC, "--goal", FIRST, "--confirm-usd", "1", *AN_AGENT)

    evidence = stored(vault)[FIRST].check.last_check
    assert (evidence.requested_by.kind, evidence.requested_by.id) == ("agent", "night-run")


def test_the_run_reads_the_time_from_the_seam_the_tests_replace(vault: Path, model: Model) -> None:
    check_first(vault, model, FIRST, says(WRONG), at=LATER)

    assert stored(vault)[FIRST].check.last_check.at == "2026-12-19T10:00:00Z"


def test_a_run_that_reaches_the_amount_stops_exits_one_and_names_what_it_left(
    vault: Path, model: Model, run: RunCommand
) -> None:
    model.replies(says(WRONG, COSTLY_USAGE))
    commits = git_commit_count(vault)

    ran = run("goals", "check", "--topic", TOPIC, "--failing", "--confirm-usd", "0.45")

    assert ran.code == EXIT_ERROR and model.requests == 1
    assert git_commit_count(vault) == commits + 1
    assert "does not cover the next check" in ran.err
    assert "Not checked: g-002, g-003." in ran.err and "--confirm-usd" in ran.err
    assert ran.out.splitlines()[-1].startswith("Checked 1 of 3;")


def test_a_request_that_fails_stops_the_run_and_records_nothing_for_its_goal(
    vault: Path, model: Model, run: RunCommand
) -> None:
    class Down:
        def complete(self, **_: Any) -> Completion:
            raise KnoticaError(ErrorCode.LLM_API_ERROR, "The model service is down.")

    model.client = Down()  # type: ignore[assignment]
    commits = git_commit_count(vault)

    ran = run("goals", "check", "--topic", TOPIC, "--failing", "--confirm-usd", "1")

    assert ran.code == EXIT_ERROR and git_commit_count(vault) == commits
    assert re.search(r"^g-001  not checked  The model service is down\.", ran.out, re.M)
    assert "a request failed" in ran.err and "g-001, g-002, g-003" in ran.err


def test_no_credential_is_exit_three_and_nothing_is_recorded(
    vault: Path, monkeypatch: pytest.MonkeyPatch, run: RunCommand
) -> None:
    def no_credential() -> Any:
        raise KnoticaError(ErrorCode.NOT_CONFIGURED, "No credential.", fix="Set one.")

    monkeypatch.setattr(llm_mod, "AnthropicClient", no_credential)
    commits = git_commit_count(vault)

    ran = run("goals", "check", "--topic", TOPIC, "--failing", "--confirm-usd", "1")

    assert ran.code == EXIT_NOT_CONFIGURED and git_commit_count(vault) == commits
    assert "No credential." in ran.err and "Set one." in ran.err


def test_a_goal_retired_while_it_was_asked_stops_the_run_as_not_recorded(
    vault: Path, model: Model, run: RunCommand
) -> None:
    retire_while_asked = model.client

    class Retires:
        def complete(self, **request: Any) -> Completion:
            approve(vault, retire=[FIRST])
            return retire_while_asked.complete(**request)

    model.client = Retires()  # type: ignore[assignment]

    ran = run("goals", "check", "--topic", TOPIC, "--failing", "--confirm-usd", "1")

    assert ran.code == EXIT_ERROR
    assert re.search(r"^g-001  not recorded", ran.out, re.M)
    assert "could not be recorded" in ran.err


def test_the_json_of_a_run_holds_each_check_what_was_spent_and_why_it_stopped(
    vault: Path, model: Model, run: RunCommand
) -> None:
    model.replies(says(RIGHT), says(RIGHT), says(WRONG, COSTLY_USAGE))

    ran = run("goals", "check", "--topic", TOPIC, "--failing", "--confirm-usd", "0.5", "--json")

    shown = json.loads(ran.out)
    assert ran.code == EXIT_ERROR
    assert (shown["preview"], shown["confirm_usd"], shown["stopped"]) == (
        False,
        0.5,
        "amount_reached",
    )
    first = shown["checks"][0]
    assert (first["goal_id"], first["verdict"], first["effect"]) == (FIRST, "pass", "closed")
    assert first["commit"] and first["requested_by"]["kind"] == "human"
    assert shown["spent_usd"] > 0.5 and shown["goals"]["state"] == "counted"


def test_the_command_reads_the_time_from_one_seam() -> None:
    assert callable(goals_cli._clock)  # noqa: SLF001 -- the seam a test replaces
