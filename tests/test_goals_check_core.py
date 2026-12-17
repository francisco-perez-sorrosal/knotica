"""One goal's check: what it is quoted at, and how it is asked and recorded.

``quote_check`` prices a check without a client or a request; ``ask_and_record`` asks the
goal's question through the path ``query`` answers by, decides it, and hands the answer to the
one writer. These tests drive both against a real vault and scripted model clients: the number
of requests a first close, a re-close and a failing check make, what a failed request leaves in
the record (nothing), and what a quote refuses before anything is spent.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from support.vault import git_commit_count, git_head_sha, git_status_porcelain, run_git

from knotica.core.compiled import (
    CompiledArtifact,
    CompiledDemo,
    artifact_write_bodies,
    compiled_artifact_path,
    compiled_manifest_path,
)
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.goals import check
from knotica.core.goals.check import (
    Asked,
    CheckQuote,
    CheckResult,
    Failed,
    QuotedState,
    ask_and_record,
    quote_check,
)
from knotica.core.goals.record import (
    Answered,
    Closed,
    Evidence,
    GoalsRecord,
    NeverClosed,
    NotAnswered,
    goals_path,
    parse_goals,
)
from knotica.core.models_config import ModelsConfig
from knotica.core.operations.goals_record import NotRecorded, Recorded, approve_goals
from knotica.core.principal import Principal
from knotica.core.query_engine import answer_question
from knotica.evals.llm import Completion, Message, TokenUsage
from knotica.evals.runner import MessagesApiRunner
from knotica.store import LocalFSStore
from knotica.core.vcs import VaultVcs

TOPIC = "agentic-systems"
OWNER = Principal("human", "owner", "mcp")
ASKER = Principal("agent", "night-run", "mcp")
STORED = ("wang2024awm", "wang2024awm-s02-method", "smith2025case")
FIRST, SECOND = "g-001", "g-002"
START = datetime(2026, 12, 17, 10, 0, 0, tzinfo=UTC)
LATER = datetime(2026, 12, 18, 9, 30, 0, tzinfo=UTC)
MODELS = ModelsConfig()
GOALS = goals_path(TOPIC)
CHECK_SOURCE = Path(check.__file__)

MUST_CITE = ["wang2024awm"]
RIGHT = ("wang2024awm",)
WRONG = ("smith2025case",)


# --- the world ----------------------------------------------------------------------------


def question(number: int) -> str:
    return f"What does the stored source say about workflow item {number}?"


def sibling(number: int) -> str:
    return f"Which method does workflow item {number} rely on, per its source?"


def a_goal(number: int) -> dict[str, Any]:
    return {"question": question(number), "must_cite": MUST_CITE, "sibling": sibling(number)}


def approve(vault: Path, **raw: Any) -> None:
    approve_goals(
        LocalFSStore(vault),
        vault,
        TOPIC,
        raw,
        mode="apply",
        clock=lambda: START,
        principal=OWNER,
    )


@pytest.fixture
def vault(template_vault: Path) -> Path:
    """The template vault with its sources stored and no goals."""
    for name in STORED:
        relative = f"sources/{TOPIC}/{name}.md"
        if not (template_vault / relative).exists():
            (template_vault / relative).write_text(f"The text of {name}.\n", encoding="utf-8")
            run_git(template_vault, "add", "--", relative)
            run_git(template_vault, "commit", "-q", "-m", f"by hand: {relative}")
    return template_vault


@pytest.fixture
def approved(vault: Path) -> Path:
    """The vault with two goals approved: ``FIRST`` and ``SECOND``, neither ever checked."""
    charter = {
        "summary": "What agents keep between sessions, and how they find it again.",
        "covers": ["workflow memory"],
        "leaves_out": ["model fine-tuning"],
        "owner_words": "I want this topic to tell me what an agent should remember.",
    }
    approve(vault, charter=charter, goal_list=[a_goal(1), a_goal(2)])
    return vault


class Scripted:
    """A model client replaying scripted replies in order, the last one for every call after."""

    def __init__(self, *replies: Callable[[], Completion]) -> None:
        self._replies = replies
        self.calls: list[dict[str, Any]] = []

    def complete(
        self,
        *,
        snapshot: str,
        system: str,
        messages: list[Message],
        temperature: float = 0.0,
        max_tokens: int,
        json_schema: dict[str, object] | None = None,
    ) -> Completion:
        self.calls.append(
            {
                "snapshot": snapshot,
                "system": system,
                "user": messages[-1].content,
                "max_tokens": max_tokens,
                "json_schema": json_schema,
            }
        )
        return self._replies[min(len(self.calls), len(self._replies)) - 1]()

    @property
    def asked(self) -> list[str]:
        return [call["user"] for call in self.calls]


def says(cited: Sequence[str], answer: str = "An answer.") -> Callable[[], Completion]:
    text = json.dumps({"answer": answer, "citations": list(cited)})
    return lambda: Completion(text=text, usage=TokenUsage(input_tokens=10, output_tokens=20))


def breaks(error: Exception) -> Callable[[], Completion]:
    def raise_it() -> Completion:
        raise error

    return raise_it


def quote(vault: Path, goal_id: str = FIRST, *, models: ModelsConfig = MODELS) -> CheckQuote:
    return quote_check(LocalFSStore(vault), VaultVcs(vault), TOPIC, goal_id, models=models)


def ask(
    vault: Path,
    goal_id: str,
    client: Scripted,
    *,
    expected: QuotedState | None = None,
    when: datetime = START,
    principal: Principal = ASKER,
) -> CheckResult:
    return ask_and_record(
        LocalFSStore(vault),
        vault,
        TOPIC,
        goal_id,
        expected=expected if expected is not None else quote(vault, goal_id).state,
        llm_client=client,
        clock=lambda: when,
        principal=principal,
    )


def landed(result: CheckResult) -> Recorded:
    assert isinstance(result, Asked), result
    assert isinstance(result.result, Recorded), result.result
    return result.result


def stored(vault: Path, goal_id: str = FIRST) -> Any:
    record = parse_goals((vault / GOALS).read_text(encoding="utf-8"))
    assert isinstance(record, GoalsRecord)
    return next(goal for goal in record.goals if goal.id == goal_id)


def store_compiled_artifact(vault: Path) -> None:
    artifact = CompiledArtifact(
        optimized_instructions="Compiled instructions with demos about AWM gains.",
        demos=(CompiledDemo("q", "a", ("wang2024awm",)),),
    )
    body, manifest = artifact_write_bodies(artifact)
    store = LocalFSStore(vault)
    store.write_text_atomic(compiled_artifact_path(TOPIC), body)
    store.write_text_atomic(compiled_manifest_path(TOPIC), manifest)


@pytest.fixture
def no_model_client(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("a quote must not construct a model client")

    monkeypatch.setattr("knotica.core.query_engine.AnthropicClient", refuse)


# --- the quote --------------------------------------------------------------------------------


def test_a_goal_never_closed_is_quoted_at_two_queries_and_never_names_its_sibling(
    approved: Path, no_model_client: None
) -> None:
    quoted = quote(approved)

    assert (quoted.goal_id, quoted.question, quoted.must_cite) == (
        FIRST,
        question(1),
        ("wang2024awm",),
    )
    assert (quoted.passes, quoted.last_check, quoted.checks_run) == (False, None, 0)
    assert (quoted.model, quoted.runner, quoted.queries) == (MODELS.query, "baseline", 2)
    assert quoted.estimate_basis == "price_table"
    assert quoted.estimated_usd == pytest.approx(0.08)
    assert sibling(1) not in repr(quoted)
    assert quoted.state == QuotedState(MODELS.query, "baseline", 0)


def test_a_closed_goal_is_quoted_at_one_query_with_its_last_check(approved: Path) -> None:
    landed(ask(approved, FIRST, Scripted(says(RIGHT))))

    quoted = quote(approved)

    assert (quoted.queries, quoted.passes, quoted.checks_run) == (1, True, 1)
    assert quoted.estimated_usd == pytest.approx(0.04)
    assert isinstance(quoted.last_check, Evidence) and quoted.last_check.verdict == "pass"


def test_a_healthy_compiled_artifact_makes_the_quoted_runner_compiled(approved: Path) -> None:
    store_compiled_artifact(approved)

    assert quote(approved).runner == "compiled"


def test_a_model_the_price_table_lacks_is_quoted_unpriced(approved: Path) -> None:
    quoted = quote(approved, models=ModelsConfig(query="a-model-nobody-priced"))

    assert (quoted.estimated_usd, quoted.estimate_basis, quoted.queries) == (None, "unpriced", 2)
    assert quoted.model == "a-model-nobody-priced"


def test_a_quote_commits_nothing_and_changes_no_file(approved: Path, no_model_client: None) -> None:
    head, commits = git_head_sha(approved), git_commit_count(approved)

    quote(approved)

    assert (git_head_sha(approved), git_commit_count(approved)) == (head, commits)
    assert git_status_porcelain(approved) == ""


def test_a_quote_of_an_unknown_topic_is_the_topic_not_found_error(approved: Path) -> None:
    with pytest.raises(LookupError, match="no-such-topic"):
        quote_check(
            LocalFSStore(approved), VaultVcs(approved), "no-such-topic", FIRST, models=MODELS
        )


# --- what is refused before anything is spent -------------------------------------------------


def prepared(*steps: Callable[[Path], object]) -> Callable[[Path], None]:
    """Approve the two goals, then break the vault in the given ways."""

    def prepare(vault: Path) -> None:
        approve(vault, goal_list=[a_goal(1), a_goal(2)], charter=_a_charter())
        for step in steps:
            step(vault)

    return prepare


def _a_charter() -> dict[str, Any]:
    return {
        "summary": "What agents keep between sessions.",
        "covers": ["workflow memory"],
        "leaves_out": [],
        "owner_words": "I want this topic to tell me what an agent should remember.",
    }


def hand_edit(vault: Path, edit: Callable[[dict[str, Any]], None]) -> None:
    data = json.loads((vault / GOALS).read_text(encoding="utf-8"))
    edit(data)
    (vault / GOALS).write_text(json.dumps(data, indent=2), encoding="utf-8")


REFUSALS = [
    pytest.param(
        prepared(), "g-009", ErrorCode.GOAL_NOT_FOUND, "has no goal g-009", id="no such goal"
    ),
    pytest.param(
        lambda vault: None,
        FIRST,
        ErrorCode.GOAL_NOT_FOUND,
        "has no goals yet",
        id="no goals at all",
    ),
    pytest.param(
        prepared(lambda vault: approve(vault, retire=[FIRST])),
        FIRST,
        ErrorCode.INVALID_ARGUMENT,
        "g-001 was retired on 2026-12-17; only current goals are checked",
        id="a retired goal",
    ),
    pytest.param(
        prepared(lambda vault: (vault / GOALS).write_text("{not json", encoding="utf-8")),
        FIRST,
        ErrorCode.INVALID_FRONTMATTER,
        "goals record of agentic-systems cannot be read",
        id="an unreadable record",
    ),
    pytest.param(
        prepared(lambda vault: hand_edit(vault, lambda data: data.update(schema_version=2))),
        FIRST,
        ErrorCode.INVALID_FRONTMATTER,
        "A newer knotica wrote the goals record",
        id="a record a newer build wrote",
    ),
    pytest.param(
        prepared(lambda vault: run_git(vault, "checkout", "-q", "-b", "side")),
        FIRST,
        ErrorCode.INVALID_ARGUMENT,
        "not its default branch",
        id="a vault off its default branch",
    ),
]


@pytest.mark.parametrize(("prepare", "goal_id", "code", "words"), REFUSALS)
def test_a_quote_refuses_what_a_check_could_not_record(
    vault: Path,
    prepare: Callable[[Path], None],
    goal_id: str,
    code: ErrorCode,
    words: str,
) -> None:
    prepare(vault)

    with pytest.raises(KnoticaError) as refused:
        quote(vault, goal_id)

    assert refused.value.code == code and words in refused.value.message


@pytest.mark.parametrize(("prepare", "goal_id", "code", "words"), REFUSALS)
def test_a_check_refuses_the_same_before_it_asks_anything(
    vault: Path,
    prepare: Callable[[Path], None],
    goal_id: str,
    code: ErrorCode,
    words: str,
) -> None:
    prepare(vault)
    client = Scripted(says(RIGHT))

    with pytest.raises(KnoticaError) as refused:
        ask(vault, goal_id, client, expected=QuotedState(MODELS.query, "baseline", 0))

    assert refused.value.code == code and words in refused.value.message
    assert client.calls == []


def test_a_goal_missing_from_a_vault_without_goals_points_at_the_charter(vault: Path) -> None:
    with pytest.raises(KnoticaError) as refused:
        quote(vault, FIRST)

    assert "/knotica:charter" in refused.value.fix


# --- asking and recording ---------------------------------------------------------------------


def test_a_first_close_makes_two_requests_and_records_the_goal_and_its_sibling_in_one_commit(
    approved: Path,
) -> None:
    head, commits = git_head_sha(approved), git_commit_count(approved)
    client = Scripted(says(RIGHT, "The goal's answer."), says(RIGHT, "The sibling's answer."))

    result = ask(approved, FIRST, client)

    recorded = landed(result)
    assert isinstance(result, Asked) and result.answer == "The goal's answer."
    assert (recorded.effect, recorded.sibling_proposed) == ("closed", True)
    assert git_commit_count(approved) == commits + 1
    assert len(client.calls) == 2 and {call["snapshot"] for call in client.calls} == {MODELS.query}
    assert question(1) in client.asked[0] and sibling(1) not in client.asked[0]
    assert sibling(1) in client.asked[1]
    goal = stored(approved)
    assert goal.check.passes and isinstance(goal.check.closure, Closed)
    outcome = goal.check.closure.sibling_check
    assert isinstance(outcome, Answered) and outcome.evidence.verdict == "pass"
    for evidence in (goal.check.last_check, outcome.evidence):
        assert evidence.asked_at_commit == head
        assert (evidence.model, evidence.runner) == (MODELS.query, "baseline")
        assert (evidence.requested_by, evidence.at) == (ASKER, "2026-12-17T10:00:00Z")


def test_a_check_sends_the_model_exactly_the_request_query_sends(approved: Path) -> None:
    reference = Scripted(says(RIGHT))
    answer_question(
        LocalFSStore(approved),
        TOPIC,
        question(1),
        runner=MessagesApiRunner(reference, MODELS.query),
    )
    client = Scripted(says(RIGHT))

    ask(approved, FIRST, client)

    assert client.calls[0] == reference.calls[0]


def test_a_failing_check_makes_one_request_and_never_asks_the_sibling(approved: Path) -> None:
    client = Scripted(says(WRONG))

    recorded = landed(ask(approved, FIRST, client))

    assert len(client.calls) == 1 and sibling(1) not in client.asked[0]
    assert (recorded.effect, recorded.sibling_proposed) == ("stayed_open", False)
    assert recorded.evidence.reasons == ("must_cite_not_cited",)
    assert isinstance(stored(approved).check.closure, NeverClosed)


def test_a_re_close_makes_one_request_and_keeps_the_time_of_the_first_close(
    approved: Path,
) -> None:
    landed(ask(approved, FIRST, Scripted(says(RIGHT), says(RIGHT)), when=START))
    first_close = stored(approved).check.closure.closed_at
    assert landed(ask(approved, FIRST, Scripted(says(WRONG)), when=LATER)).effect == "reopened"
    client = Scripted(says(RIGHT))

    recorded = landed(ask(approved, FIRST, client, when=LATER))

    assert len(client.calls) == 1 and sibling(1) not in client.asked[0]
    assert (recorded.effect, recorded.sibling_proposed) == ("closed", False)
    assert stored(approved).check.closure.closed_at == first_close == "2026-12-17T10:00:00Z"


def test_a_sibling_whose_request_fails_leaves_the_goal_closed_and_not_answered(
    approved: Path,
) -> None:
    client = Scripted(says(RIGHT), breaks(TimeoutError("the sibling timed out")))

    recorded = landed(ask(approved, FIRST, client))

    assert (recorded.effect, recorded.sibling_proposed) == ("closed", False)
    goal = stored(approved)
    assert goal.check.passes and goal.check.closure.sibling_check == NotAnswered()


def test_a_sibling_that_fails_the_rule_leaves_the_goal_closed(approved: Path) -> None:
    landed(ask(approved, FIRST, Scripted(says(RIGHT), says(WRONG))))

    goal = stored(approved)
    assert goal.check.passes
    outcome = goal.check.closure.sibling_check
    assert isinstance(outcome, Answered) and outcome.evidence.verdict == "fail"


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(RuntimeError("the connection dropped"), id="a raising client"),
        pytest.param(TimeoutError("no reply in time"), id="a timing-out client"),
        pytest.param(KnoticaError(ErrorCode.LLM_API_ERROR, "no credential"), id="no credential"),
    ],
)
def test_a_goal_whose_own_request_fails_records_nothing_and_says_so(
    approved: Path, error: Exception
) -> None:
    before = (approved / GOALS).read_bytes()
    commits = git_commit_count(approved)
    client = Scripted(breaks(error))

    result = ask(approved, FIRST, client)

    assert isinstance(result, Failed) and result.error.code == ErrorCode.LLM_API_ERROR
    assert "Nothing was recorded" in result.fix
    assert len(client.calls) == 1
    assert ((approved / GOALS).read_bytes(), git_commit_count(approved)) == (before, commits)


def test_a_citation_is_valid_only_when_the_head_commit_stores_it(approved: Path) -> None:
    (approved / "sources" / TOPIC / "new2025.md").write_text("Not committed.\n", encoding="utf-8")
    client = Scripted(says(("new2025", "wang2024awm")))

    recorded = landed(ask(approved, FIRST, client))

    assert recorded.evidence.verdict == "fail"
    assert recorded.evidence.reasons == ("unresolved_citation",)
    assert recorded.evidence.unresolved == ("new2025",)
    assert len(client.calls) == 1


def test_a_goal_checked_by_another_call_while_it_was_asked_records_nothing_more(
    approved: Path,
) -> None:
    def retired_meanwhile() -> Completion:
        approve(approved, retire=[FIRST])
        return says(RIGHT)()

    commits = git_commit_count(approved)

    result = ask(approved, FIRST, Scripted(retired_meanwhile))

    assert isinstance(result, Asked) and isinstance(result.result, NotRecorded)
    assert git_commit_count(approved) == commits + 1


def test_a_runner_that_moved_since_the_quote_asks_nothing(approved: Path) -> None:
    state = quote(approved).state
    store_compiled_artifact(approved)
    client = Scripted(says(RIGHT))

    result = ask(approved, FIRST, client, expected=state)

    assert isinstance(result, Failed) and result.error.code == ErrorCode.INVALID_ARGUMENT
    assert "Nothing was recorded" in result.fix
    assert client.calls == []


def test_the_reply_carries_the_full_answer_while_the_record_keeps_a_capped_copy(
    approved: Path,
) -> None:
    long_answer = "A word of the answer. " * 400

    result = ask(approved, FIRST, Scripted(says(RIGHT, long_answer)))

    recorded = landed(result)
    assert isinstance(result, Asked) and result.answer == long_answer
    assert recorded.evidence.answer_truncated and len(recorded.evidence.answer) <= 2000
    assert stored(approved).check.last_check.answer == recorded.evidence.answer


def test_a_check_asks_with_the_model_the_quote_named(approved: Path) -> None:
    quoted = quote(approved, models=ModelsConfig(query="the-model-in-the-quote"))
    client = Scripted(says(RIGHT))

    recorded = landed(ask(approved, FIRST, client, expected=quoted.state))

    assert {call["snapshot"] for call in client.calls} == {"the-model-in-the-quote"}
    assert recorded.evidence.model == "the-model-in-the-quote"


def test_the_check_reads_no_wall_clock_and_builds_no_client() -> None:
    source = CHECK_SOURCE.read_text(encoding="utf-8")

    for forbidden in ("now(", "utcnow", "time.time", "AnthropicClient", "resolve_models_config"):
        assert forbidden not in source
