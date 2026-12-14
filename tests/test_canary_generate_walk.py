"""The generation walk (``knotica.evals.canary.walk``): one candidate at a time through a scripted model.

The walk takes a plan and a client and asks about the records in the plan's order: a generator
call, then a criteria review, then (when that passes) an overlap review, for each. The client is a
scripted fake that keeps the whole text of every call, so what each call was shown is asserted
on, and that reports its usage at the ceilings the spend rule prices. Every record, question,
answer and quote is invented; the one secret-shaped string is assembled at run time.
"""

import ast
import hashlib
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from knotica.core.operation_classes import TransactionOperation, render_trailer_block
from knotica.core.operations.create_topic import qa_dataset_path
from knotica.core.principal import Principal
from knotica.core.records import QARecord
from knotica.core.vault_layout import CANARY_DIR
from knotica.core.vcs import VaultVcs
from knotica.evals.canary import prompts, walk
from knotica.evals.canary.generate import (
    Plan,
    Tokens,
    candidate_tokens,
    plan_generation,
    usd_of,
)
from knotica.evals.canary.output import render
from knotica.evals.canary.refusals import RefusalReason
from knotica.evals.canary.output import Refused
from knotica.evals.canary.seal import (
    DropReason,
    Flag,
    Seed,
    StoppedBy,
    canary_body,
    canary_id,
    parse_canary_line,
    sheet_path,
    staging_path,
)
from knotica.evals.canary.staging import Accepted, Dropped, read_staging
from knotica.evals.canary.summary import PrincipalId, PrincipalRef
from knotica.evals.canary.walk import GenerationRun, run_generation
from knotica.evals.config import JUDGE_SNAPSHOT
from knotica.evals.golden.contract import golden_dataset_path
from knotica.evals.llm import Completion, Message, TokenUsage
from knotica.core.records.qa import question_digest
from knotica.store import LocalFSStore
from support.principal import TEST_PRINCIPAL
from support.vault import git_head_sha, git_is_ignored, run_git

TOPIC = "memory-core"
SEED = Seed("0123456789abcdef0123456789abcdef")
SOURCES = f"sources/{TOPIC}"
TODAY = date(2026, 12, 13)
RUNNER = PrincipalRef(kind="human", id=PrincipalId("test-owner"))
SCRIBE = Principal("agent", "scribe", "mcp")
ACCEPT = json.dumps({"verdict": "accept"})

#: Each stored record's key, how many words of prose it holds, and who stored it (a person,
#: an agent, or a commit with no trailer block).
STORED_BY_NOBODY = {"ledger-s01-opening": 60, "plain-s01-a": 65, "plain-s02-b": 55}
STORED_BY_PERSON = {"guide-s01-birds": 75, "guide-s02-trees": 95, "memo": 120}
STORED_BY_AGENT = {"scribe-s01-note": 80, "scribe-s02-extra": 70}
KEYS = tuple({**STORED_BY_NOBODY, **STORED_BY_PERSON, **STORED_BY_AGENT})


def compact(key: str) -> str:
    return key.replace("-", "")


def marker(key: str) -> str:
    """One word that only this record holds: what the fake finds a call's record by."""
    return f"zz{compact(key)}zz"


def prose(key: str, words: int) -> str:
    body = " ".join([marker(key), *(f"{compact(key)}w{n}" for n in range(words))])
    return f"# {key}\n\n{body}\n"


def fields_for(key: str, **changes: str) -> dict[str, str]:
    """A candidate with no flag: its words are mostly its own, its quote is in its record."""
    stem = compact(key)
    return {
        "question": f"Which {stem}alpha {stem}beta {stem}gamma {stem}delta figure is stated for {stem}",
        "reference_answer": f"{stem} states seven items",
        "support": f"{marker(key)} {stem}w0",
        **changes,
    }


def drop_reply(reason: str) -> str:
    return json.dumps({"verdict": "drop", "reason": reason})


@dataclass(frozen=True)
class Call:
    """One call to the client as it arrived, with the usage the fake reported for it."""

    kind: str
    snapshot: str
    system: str
    content: str
    temperature: float
    max_tokens: int
    json_schema: dict[str, object] | None
    record: str | None
    usage: TokenUsage


_KINDS = {
    prompts.GENERATOR_INSTRUCTIONS: "generator",
    prompts.CRITERIA_REVIEW_INSTRUCTIONS: "criteria",
    prompts.OVERLAP_REVIEW_INSTRUCTIONS: "overlap",
}
_QUESTION = re.compile(r"Candidate question:\n(.*?)\n\nCandidate reference answer:", re.DOTALL)


@dataclass
class ScriptedClient:
    """A model that answers by a script, keeps every call whole and reports usage at the ceilings."""

    drafts: Mapping[str, dict[str, str] | str] = field(default_factory=dict)
    criteria: Mapping[str, str] = field(default_factory=dict)
    overlap: Mapping[str, str] = field(default_factory=dict)
    overlap_default: str = ACCEPT
    cache_tokens: int = 0
    fail: Callable[[Call], BaseException | None] = lambda call: None
    calls: list[Call] = field(default_factory=list)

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
        assert len(messages) == 1 and messages[0].role == "user"
        content = messages[0].content
        kind = _KINDS[system]
        record = next((key for key in KEYS if marker(key) in content), None)
        usage = _usage_at_the_ceiling(kind, system, content, max_tokens, self.cache_tokens)
        call = Call(
            kind, snapshot, system, content, temperature, max_tokens, json_schema, record, usage
        )
        self.calls.append(call)
        failure = self.fail(call)
        if failure is not None:
            raise failure
        return Completion(text=self._reply(call), usage=usage)

    def _reply(self, call: Call) -> str:
        if call.kind == "generator":
            assert call.record is not None
            draft = self.drafts.get(call.record, fields_for(call.record))
            return draft if isinstance(draft, str) else json.dumps(draft)
        match = _QUESTION.search(call.content)
        assert match is not None
        if call.kind == "criteria":
            return self.criteria.get(match.group(1), ACCEPT)
        return self.overlap.get(match.group(1), self.overlap_default)

    def of_kind(self, kind: str) -> list[Call]:
        return [call for call in self.calls if call.kind == kind]


def _usage_at_the_ceiling(
    kind: str, system: str, content: str, max_tokens: int, cache_tokens: int
) -> TokenUsage:
    """What the spend rule assumes of a call: its prompt's bytes in (and a reply's worth for a review)."""
    prompt = len(system.encode()) + len(content.encode())
    carried = 0 if kind == "generator" else prompts.GENERATOR_MAX_TOKENS
    return TokenUsage(
        input_tokens=prompt + carried, output_tokens=max_tokens, cache_read_tokens=cache_tokens
    )


# --- A vault with its records stored by three kinds of commit -------------------------------


@dataclass(frozen=True)
class World:
    root: Path
    vcs: VaultVcs
    store: LocalFSStore
    commits: Mapping[str, str]


def commit_files(root: Path, files: Mapping[str, str], message: str) -> str:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    run_git(root, "add", "-A")
    run_git(root, "commit", "-q", "-m", message)
    return git_head_sha(root)


def records(words_by_key: Mapping[str, int]) -> dict[str, str]:
    return {f"{SOURCES}/{key}.md": prose(key, words) for key, words in words_by_key.items()}


@pytest.fixture(autouse=True)
def _blind_git(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the developer's own git configuration out of what git ignores in these vaults."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", "/dev/null")


@pytest.fixture
def world(tmp_path: Path) -> World:
    root = tmp_path / "vault"
    root.mkdir()
    run_git(root, "init", "-q", "-b", "main")
    run_git(root, "config", "user.name", "Tester")
    run_git(root, "config", "user.email", "tester@example.invalid")
    person = render_trailer_block(TEST_PRINCIPAL, TransactionOperation.REPAIR)
    agent = render_trailer_block(SCRIBE, TransactionOperation.REPAIR)
    commits = {
        "nobody": commit_files(root, records(STORED_BY_NOBODY), "store the records"),
        "person": commit_files(root, records(STORED_BY_PERSON), f"store\n\n{person}"),
        "agent": commit_files(root, records(STORED_BY_AGENT), f"store\n\n{agent}"),
    }
    return World(root, VaultVcs(root), LocalFSStore(root), commits)


def put_questions(world: World, path: str, *questions: str) -> None:
    target = world.root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        "".join(
            QARecord(
                id=f"qa-{number}",
                topic=TOPIC,
                created="2026-07-16",
                query=question,
                pages_used=("a-page",),
                answer="An answer.",
                citations=("key",),
                verdict="good",
                corrected_answer=None,
                source="curate_example",
                model="test-worker-snapshot-00000000",
            ).to_json_line()
            + "\n"
            for number, question in enumerate(questions, start=1)
        ),
        encoding="utf-8",
    )
    commit_files(world.root, {}, "store questions")


def put_golden(world: World, *questions: str) -> None:
    put_questions(world, golden_dataset_path(TOPIC), *questions)


def put_trainset(world: World, *questions: str) -> None:
    put_questions(world, qa_dataset_path(TOPIC), *questions)


def freeze_canary(world: World, question: str) -> None:
    """A canary in force of one invented question, committed as a person's freeze would."""
    answer = "The canary holds it."
    line = parse_canary_line(
        json.dumps(
            {
                "id": canary_id(question, answer),
                "question": question,
                "reference_answer": answer,
                "citation_key": "guide-s01-birds",
                "support": "the canary quote",
            }
        ),
        1,
    )
    body = canary_body([line])
    manifest = {
        "sha256": hashlib.sha256(body.encode()).hexdigest(),
        "version": "2026-12-01",
        "source": "canary-generation",
        "split": "canary",
        "size": 1,
        "question_digests": [question_digest(question)],
        "generated": {},
    }
    folder = f"{TOPIC}/.knotica/{CANARY_DIR}"
    commit_files(
        world.root,
        {f"{folder}/canary.jsonl": body, f"{folder}/MANIFEST.json": json.dumps(manifest)},
        "freeze a canary",
    )


def make_plan(world: World, *, size: int = 1, confirmed_usd: float | None = 1000.0) -> Plan:
    plan = plan_generation(
        world.vcs,
        world.store,
        topic=TOPIC,
        ref=None,
        seed=SEED,
        size=size,
        excluded_documents=(),
        confirmed_usd=confirmed_usd,
        judge_snapshot=JUDGE_SNAPSHOT,
    )
    assert isinstance(plan, Plan), plan
    return plan


def walk_it(
    world: World, client: ScriptedClient, plan: Plan | None = None, **plan_args: Any
) -> GenerationRun | Refused:
    chosen = plan if plan is not None else make_plan(world, **plan_args)
    return run_generation(
        chosen, client, vcs=world.vcs, store=world.store, principal=RUNNER, generated_on=TODAY
    )


def generated(world: World, client: ScriptedClient, **plan_args: Any) -> GenerationRun:
    result = walk_it(world, client, **plan_args)
    assert isinstance(result, GenerationRun), result
    return result


def staged(world: World) -> Any:
    staging = read_staging(world.store, TOPIC)
    assert staging is not None
    return staging


def verdict_of(world: World, question: str) -> Any:
    return next(c.verdict for c in staged(world).candidates if c.question == question)


# --- What each call is shown ----------------------------------------------------------------


def test_the_generator_is_shown_one_record_and_nothing_else(world: World) -> None:
    put_golden(world, "Which ferry crossed the strait first?")
    plan = make_plan(world, size=2)
    client = ScriptedClient()

    walk_it(world, client, plan)

    assert client.of_kind("generator")
    for call in client.of_kind("generator"):
        assert call.record is not None
        expected = prompts.generator_request(plan.texts[call.record])
        assert (call.system, call.content) == (expected.system, expected.message.content)
        assert not [key for key in KEYS if key != call.record and marker(key) in call.content]
        assert "ferry" not in call.content
        assert not [key for key in KEYS if f"{compact(key)}alpha" in call.content]


def test_each_review_is_shown_exactly_what_the_requirement_lists(world: World) -> None:
    put_golden(world, "Which ferry crossed the strait first?")
    put_trainset(world, "Who kept the harbour ledger?")
    freeze_canary(world, "What did the canary ask about?")
    plan = make_plan(world, size=2)
    client = ScriptedClient()

    walk_it(world, client, plan)

    assert plan.held_questions == (
        "Which ferry crossed the strait first?",
        "Who kept the harbour ledger?",
    )
    assert client.of_kind("criteria") and client.of_kind("overlap")
    for call in client.of_kind("criteria"):
        assert call.record is not None
        written = fields_for(call.record)
        candidate = prompts.Candidate(
            written["question"], written["reference_answer"], written["support"]
        )
        expected = prompts.criteria_review_request(candidate, plan.texts[call.record])
        assert (call.system, call.content) == (expected.system, expected.message.content)
    for call in client.of_kind("overlap"):
        match = _QUESTION.search(call.content)
        assert match is not None
        answer = next(
            fields_for(key)["reference_answer"]
            for key in KEYS
            if fields_for(key)["question"] == match.group(1)
        )
        expected = prompts.overlap_review_request(match.group(1), answer, plan.held_questions)
        assert (call.system, call.content) == (expected.system, expected.message.content)
        assert call.record is None
        assert "canary" not in call.content and "w0" not in call.content


def test_every_call_uses_the_judges_model_at_temperature_zero_with_its_requests_schema(
    world: World,
) -> None:
    client = ScriptedClient()

    walk_it(world, client, size=2)

    stand_in = prompts.Candidate("a", "b", "c")
    schemas = {
        "generator": prompts.generator_request("r").json_schema,
        "criteria": prompts.criteria_review_request(stand_in, "r").json_schema,
        "overlap": prompts.overlap_review_request("a", "b", ()).json_schema,
    }
    ceilings = {
        "generator": prompts.GENERATOR_MAX_TOKENS,
        "criteria": prompts.CRITERIA_REVIEW_MAX_TOKENS,
        "overlap": prompts.OVERLAP_REVIEW_MAX_TOKENS,
    }
    assert len(client.calls) >= 3
    for call in client.calls:
        assert call.snapshot == JUDGE_SNAPSHOT
        assert call.temperature == 0.0
        assert call.json_schema == schemas[call.kind]
        assert call.max_tokens == ceilings[call.kind]


def test_the_records_are_asked_about_one_candidate_at_a_time_in_the_selection_order(
    world: World,
) -> None:
    plan = make_plan(world, size=2)
    client = ScriptedClient()

    walk_it(world, client, plan)

    asked = [call.record for call in client.of_kind("generator")]
    assert asked == list(plan.selection.order[: len(asked)])
    sequence = "".join(call.kind[0] for call in client.calls)
    assert sequence == "gco" * len(asked)


def test_the_walk_starts_no_thread_and_reads_no_clock() -> None:
    tree = ast.parse(Path(walk.__file__).read_text(encoding="utf-8"))
    imported = {
        name.split(".")[0]
        for node in ast.walk(tree)
        for name in (
            [alias.name for alias in node.names]
            if isinstance(node, ast.Import)
            else [node.module or ""]
            if isinstance(node, ast.ImportFrom)
            else []
        )
    }
    attributes = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}

    assert not imported & {"threading", "concurrent", "asyncio", "multiprocessing", "time"}
    assert not attributes & {"now", "today", "utcnow", "monotonic", "perf_counter", "time"}


def test_a_preview_is_not_a_run(world: World) -> None:
    preview = make_plan(world, confirmed_usd=None)
    client = ScriptedClient()

    with pytest.raises(ValueError, match="confirmed"):
        walk_it(world, client, preview)

    assert client.calls == []


# --- Why a candidate is dropped -------------------------------------------------------------


def first_two(plan: Plan) -> tuple[str, str]:
    return plan.selection.order[0], plan.selection.order[1]


@pytest.mark.parametrize("reason", [reason.value for reason in prompts.REVIEWER_REASONS])
def test_a_reviewers_drop_keeps_its_reason_and_asks_no_further_review(
    world: World, reason: str
) -> None:
    plan = make_plan(world)
    first, _ = first_two(plan)
    question = fields_for(first)["question"]
    client = ScriptedClient(criteria={question: drop_reply(reason)})

    generated(world, client)

    assert verdict_of(world, question) == Dropped(DropReason(reason))
    assert question not in "".join(call.content for call in client.of_kind("overlap"))


@pytest.mark.parametrize(
    "reply", ['{"verdict": "maybe"}', "accept it", "[]", '{"verdict": "accept", "x": 1}']
)
def test_a_criteria_reply_outside_the_closed_set_drops_the_candidate_as_unparseable(
    world: World, reply: str
) -> None:
    first, _ = first_two(make_plan(world))
    question = fields_for(first)["question"]
    client = ScriptedClient(criteria={question: reply})

    generated(world, client)

    assert verdict_of(world, question) == Dropped(DropReason.UNPARSEABLE)
    assert question not in "".join(call.content for call in client.of_kind("overlap"))


def test_an_overlap_review_that_drops_or_garbles_ends_the_candidate_after_both_reviews(
    world: World,
) -> None:
    first, second = first_two(make_plan(world))
    asked = [fields_for(first)["question"], fields_for(second)["question"]]
    client = ScriptedClient(overlap={asked[0]: drop_reply("overlap"), asked[1]: "no idea"})

    generated(world, client)

    assert verdict_of(world, asked[0]) == Dropped(DropReason.OVERLAP)
    assert verdict_of(world, asked[1]) == Dropped(DropReason.UNPARSEABLE)
    assert [call.record for call in client.of_kind("criteria")][:2] == [first, second]


def test_a_generator_reply_outside_the_format_leaves_no_row_and_is_still_paid_for(
    world: World,
) -> None:
    plan = make_plan(world, size=2)
    bad, good = first_two(plan)
    client = ScriptedClient(drafts={bad: '{"question": "only this"}'})

    run = generated(world, client, size=2)

    stored = [candidate.citation_key for candidate in staged(world).candidates]
    assert bad not in stored and good in stored
    assert [call.record for call in client.of_kind("criteria")][0] == good
    assert run.summary.candidates == len(stored) + 1
    ceiling = sum(call.usage.input_tokens for call in client.calls)
    assert run.summary.spent_usd == usd_of(
        JUDGE_SNAPSHOT, Tokens(ceiling, sum(c.usage.output_tokens for c in client.calls))
    )


def test_a_candidate_identical_to_an_earlier_one_leaves_no_second_row(world: World) -> None:
    first, second = first_two(make_plan(world))
    client = ScriptedClient(drafts={second: fields_for(first)})

    generated(world, client)

    stored = [candidate.citation_key for candidate in staged(world).candidates]
    assert first in stored and second not in stored


@pytest.mark.parametrize(
    "held_by", [put_golden, put_trainset, freeze_canary], ids=["golden", "trainset", "canary"]
)
def test_a_question_equal_to_one_a_set_holds_is_dropped_before_any_review(
    world: World, held_by: Callable[[World, str], None]
) -> None:
    first, _ = first_two(make_plan(world))
    asked = fields_for(first)["question"]
    held_by(world, asked.upper() + "!")
    client = ScriptedClient()

    generated(world, client)

    assert verdict_of(world, asked) == Dropped(DropReason.EQUAL_TEXT)
    reviews = client.of_kind("criteria") + client.of_kind("overlap")
    assert asked not in "".join(call.content for call in reviews)


def test_a_question_equal_to_an_earlier_candidates_is_dropped_before_any_review(
    world: World,
) -> None:
    first, second = first_two(make_plan(world))
    earlier = fields_for(first)["question"]
    later = fields_for(second, question=earlier.upper() + "?", reference_answer="other three words")
    client = ScriptedClient(drafts={second: later})

    generated(world, client)

    assert verdict_of(world, later["question"]) == Dropped(DropReason.EQUAL_TEXT)
    assert verdict_of(world, earlier) == Accepted()
    reviews = client.of_kind("criteria") + client.of_kind("overlap")
    assert later["question"] not in "".join(call.content for call in reviews)


FLAGGING = {
    Flag.QUOTE_NOT_FOUND: ({"support": "a quote that no record holds"}, ()),
    Flag.REFERS_TO_DOCUMENT: (
        {"question": "Which figure does the document state for alpha beta gamma"},
        (),
    ),
    Flag.ANSWER_IN_QUESTION: (
        {"question": "Which seven items does alpha beta gamma delta state?"},
        (),
    ),
    Flag.COPIED_WORDING: (
        {"question": " ".join(f"{compact('plain-s01-a')}w{n}" for n in range(3, 12))},
        (),
    ),
    Flag.NEAR_DUPLICATE: (
        {"question": "Which ferry crossed the strait first"},
        ("Which ferry crossed the strait first today",),
    ),
}


@pytest.mark.parametrize("flag", list(FLAGGING), ids=[flag.value for flag in FLAGGING])
def test_a_flag_marks_the_candidate_by_id_and_never_drops_it(world: World, flag: Flag) -> None:
    changes, golden = FLAGGING[flag]
    key = "plain-s01-a"
    changes = (
        {"reference_answer": "alpha beta gamma delta", **changes}
        if flag is Flag.ANSWER_IN_QUESTION
        else changes
    )
    if golden:
        put_golden(world, *golden)
    client = ScriptedClient(drafts={key: fields_for(key, **changes)})

    run = generated(world, client, size=7)

    flagged = next(c for c in staged(world).candidates if c.citation_key == key)
    assert flag in flagged.flags
    assert flagged.verdict == Accepted()
    assert run.summary.flags[flag] == (flagged.candidate_id,)


# --- Where the walk stops -------------------------------------------------------------------


def test_the_walk_stops_at_the_target_without_starting_another_candidate(world: World) -> None:
    client = ScriptedClient()

    run = generated(world, client, size=1)

    assert run.summary.stopped_by is StoppedBy.TARGET
    assert run.summary.accepted == 2
    assert len(client.of_kind("generator")) == 2


def test_the_walk_stops_when_the_records_are_exhausted(world: World) -> None:
    client = ScriptedClient(overlap_default=drop_reply("overlap"))

    run = generated(world, client, size=3)

    assert run.summary.stopped_by is StoppedBy.RECORDS_EXHAUSTED
    assert run.summary.candidates == len(KEYS)
    assert len(client.of_kind("generator")) == len(KEYS)


def tiny_drafts(plan: Plan) -> dict[str, dict[str, str]]:
    """One byte per field, so that a review's prompt is no longer than the one the estimate prices."""
    return {
        key: {"question": letter, "reference_answer": "x", "support": "x"}
        for key, letter in zip(plan.selection.order, "abcdefgh", strict=True)
    }


def ceiling_usd(plan: Plan, keys: tuple[str, ...]) -> float:
    """What the candidates written from ``keys`` cost with every one of their calls at its ceiling."""
    total = Tokens(0, 0)
    for key in keys:
        total += candidate_tokens(plan.texts[key], plan.held_questions)
    return usd_of(JUDGE_SNAPSHOT, total)


def test_no_candidate_is_started_whose_calls_at_their_ceilings_would_pass_the_amount(
    world: World,
) -> None:
    estimate = make_plan(world, confirmed_usd=None).estimate
    assert estimate.candidates_priced == 4
    plan = make_plan(world, confirmed_usd=estimate.usd)
    order = plan.selection.order
    assert ceiling_usd(plan, order[:4]) <= estimate.usd < ceiling_usd(plan, order[:5]), (
        "the amount must cover four candidates of this order at their ceilings and not a fifth"
    )
    client = ScriptedClient(drafts=tiny_drafts(plan), overlap_default=drop_reply("overlap"))

    run = generated(world, client, size=1, confirmed_usd=estimate.usd)

    assert run.summary.stopped_by is StoppedBy.CONFIRMED_AMOUNT
    assert [call.record for call in client.of_kind("generator")] == list(order[:4])
    assert len(client.calls) == 12
    assert run.summary.spent_usd == ceiling_usd(plan, order[:4])
    assert run.confirmed_usd == estimate.usd


def test_the_spend_so_far_is_priced_from_the_usage_each_call_reported(world: World) -> None:
    client = ScriptedClient(cache_tokens=7)

    run = generated(world, client, size=1)

    reported = sum(call.usage.input_tokens + call.usage.cache_read_tokens for call in client.calls)
    produced = sum(call.usage.output_tokens for call in client.calls)
    assert run.summary.spent_usd == usd_of(JUDGE_SNAPSHOT, Tokens(reported, produced))


# --- What is written, what is said, what changes --------------------------------------------


def vault_state(world: World) -> tuple[str, str, str]:
    return (
        git_head_sha(world.root),
        run_git(world.root, "status", "--porcelain", "--untracked-files=all"),
        run_git(world.root, "for-each-ref"),
    )


def test_the_two_local_files_exist_afterwards_and_the_vault_has_no_new_commit_or_change(
    world: World,
) -> None:
    before = vault_state(world)
    client = ScriptedClient()

    run = generated(world, client, size=2)

    assert vault_state(world) == before
    for path in (staging_path(TOPIC), sheet_path(TOPIC)):
        assert (world.root / path).is_file()
        assert git_is_ignored(world.root, path)
    staging = staged(world)
    assert (staging.principal.kind, staging.principal.id) == ("human", "test-owner")
    assert staging.corpus_ref == run.summary.corpus_ref == world.commits["agent"]
    assert [c.citation_key for c in staging.candidates] == [
        call.record for call in client.of_kind("generator")
    ]
    sheet = (world.root / sheet_path(TOPIC)).read_text(encoding="utf-8")
    assert TODAY.isoformat() in sheet and f"sha256:{run.summary.digest}" in sheet


def test_the_summary_says_who_stored_each_document_and_unknown_for_a_commit_without_trailers(
    world: World,
) -> None:
    run = generated(world, ScriptedClient(), size=2)

    def stored_by(document: str) -> list[tuple[str, str | None, int]]:
        rows = run.summary.coverage[document].stored_by  # type: ignore[index]
        return [(row.principal.kind, row.principal.id, row.records) for row in rows]

    assert set(run.summary.coverage) == {"ledger", "plain", "guide", "memo", "scribe"}
    assert stored_by("ledger") == [("unknown", None, 1)]
    assert stored_by("plain") == [("unknown", None, 2)]
    assert stored_by("guide") == [("human", "test-owner", 2)]
    assert stored_by("scribe") == [("agent", "scribe", 2)]
    committed = run_git(world.root, "log", "-1", "--format=%cs", world.commits["person"]).strip()
    assert run.summary.coverage["memo"].stored_by[0].date == date.fromisoformat(committed)  # type: ignore[index]


def test_the_scrub_is_the_writers_and_its_count_is_recorded_in_the_staging_header(
    world: World,
) -> None:
    first, _ = first_two(make_plan(world))
    secret = "AK" + "IA" + "B" * 16
    drafts = {first: fields_for(first, reference_answer=f"The key was {secret} indeed")}

    run = generated(world, ScriptedClient(drafts=drafts))

    assert run.summary.scrubbed == 1
    assert staged(world).scrubbed == 1


# --- No text out ----------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["generator"])
def test_a_client_that_raises_with_a_question_in_its_message_ends_in_a_closed_reason(
    world: World, kind: str
) -> None:
    def explode(call: Call) -> BaseException | None:
        if call.kind != kind:
            return None
        return RuntimeError(f"the model said no to: {call.content}")

    client = ScriptedClient(fail=explode)

    result = walk_it(world, client, size=2)

    assert isinstance(result, Refused) and result.reason is RefusalReason.FAILED_NOTHING_BILLED
    shown = repr(result) + "".join(render(result, as_json).stderr for as_json in (False, True))
    shown += "".join(render(result, as_json).stdout for as_json in (False, True))
    for key in KEYS:
        assert marker(key) not in shown
        assert f"{compact(key)}alpha" not in shown
    assert not (world.root / staging_path(TOPIC)).exists()
    assert not (world.root / sheet_path(TOPIC)).exists()


def test_an_interrupt_is_not_swallowed_by_the_walk(world: World) -> None:
    client = ScriptedClient(fail=lambda call: KeyboardInterrupt())

    with pytest.raises(KeyboardInterrupt):
        walk_it(world, client)


def test_what_the_walk_returns_holds_no_question_answer_or_quote(world: World) -> None:
    run = generated(world, ScriptedClient(), size=2)

    shown = repr(run)

    for key in KEYS:
        assert f"{compact(key)}alpha" not in shown
        assert f"{compact(key)} states" not in shown
        assert marker(key) not in shown
