"""The principal recorded by the golden, trainset, metrics and eval writers.

``freeze`` (golden freeze), ``save_golden_review``, ``bootstrap_trainset`` (the trainset
seed), ``append_metrics_record``, ``run_baseline_probe`` and ``run_eval`` (whose commit is
made in an eval clone) each take the principal as an argument and record it, with their
own exact operation, as the commit's trailer block, leaving the subject as it was. The
golden freeze commits under ``curate_example`` and the baseline probe under
``baseline_probe``, so the trailer is the only place their exact operation is written.
The ``golden`` and ``datasets`` dispatchers resolve a call's declaration once, before any
commit, and so do the ``improve`` commands and ``eval``.
"""

from __future__ import annotations

import json
import warnings
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from knotica.cli import main
from knotica.core.arena_eval import build_eval_scorer
from knotica.core.baseline_probe import run_baseline_probe
from knotica.core.golden_review import reviewed_relative_path, save_golden_review
from knotica.core.metrics import (
    append_metrics_record,
    build_baseline_probe_record,
    build_compile_metrics_record,
)
from knotica.core.capabilities import INSTRUMENT_OPERATIONS
from knotica.core.operation_classes import TransactionOperation
from knotica.core.principal import Principal
from knotica.evals.cache import ResponseCache
from knotica.evals.golden import GoldenSetFloorWarning, freeze
from knotica.evals.harness import EvalRunResult, run_eval
from knotica.evals.llm import Completion, FakeLLMClient, TokenUsage
from knotica.evals.train_bootstrap import bootstrap_trainset
from knotica.store import LocalFSStore
from support.dispatch import build_verb_server, call_tool, payload_of
from support.principal import TEST_PRINCIPAL
from support.vault import git_commit_count, run_git

TOPIC = "agentic-systems"
CITATION = "wang2024awm"
PAGE = "agent-workflow-memory"
SNAPSHOT = "test-worker-snapshot"
DECLARED_ID = "worker-1"
FLOOR = 20  # the golden floor, past which a freeze or a review also writes a cold-start probe
JUDGE_MARKER = "impartial grader"


# --- reading a commit back ----------------------------------------------------------


def _trailers(vault: Path, revision: str = "HEAD") -> list[str]:
    """A commit's trailers, as git itself parses them."""
    out = run_git(vault, "log", "-1", "--format=%(trailers:only,unfold)", revision)
    return [line for line in out.splitlines() if line]


def _subject(vault: Path, revision: str = "HEAD") -> str:
    return run_git(vault, "log", "-1", "--format=%s", revision).strip()


def _declared_kind(operation: str) -> str:
    """The kind a caller declares: an instrument operation is only ever a person's."""
    instrument_trailers = {member.trailer for member in INSTRUMENT_OPERATIONS}
    return "human" if operation in instrument_trailers else "agent"


def _block(kind: str, principal_id: str, surface: str, operation: str) -> list[str]:
    return [
        f"Knotica-Principal-Kind: {kind}",
        f"Knotica-Principal-Id: {principal_id}",
        f"Knotica-Surface: {surface}",
        f"Knotica-Operation: {operation}",
    ]


# --- seeding ------------------------------------------------------------------------


def _candidates(count: int) -> list[dict[str, object]]:
    return [
        {
            "question": f"What does reusable workflow memory number {index} record?",
            "reference_answer": "Reusable task strategies persisted and reused across episodes.",
            "citations": [CITATION],
            "pages_used": [PAGE],
        }
        for index in range(count)
    ]


def _freeze(vault: Path, count: int = 3, **extra: Any) -> None:
    """Freeze ``count`` candidates, expecting the below-floor warning for a small set."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", GoldenSetFloorWarning)
        freeze(LocalFSStore(vault), vault, TOPIC, _candidates(count), **extra)


def _seed_reviewed(vault: Path, count: int = 3) -> None:
    body = "".join(json.dumps(row) + "\n" for row in _candidates(count))
    target = vault / reviewed_relative_path(TOPIC)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(body, encoding="utf-8")
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-m", "test: seed a reviewed golden set")


def _pairs_completion(count: int = 5) -> Completion:
    pairs = [
        {"question": f"seed question {i}?", "answer": f"seed answer {i}."} for i in range(count)
    ]
    return Completion(text=json.dumps(pairs), usage=TokenUsage(input_tokens=10, output_tokens=50))


# --- the writers, called directly ---------------------------------------------------
# Each case seeds what it needs, calls its writer, and returns the commit subject the
# writer has always produced.


def _golden_freeze(vault: Path, **extra: Any) -> str:
    _freeze(vault, **extra)
    return f"knotica(curate_example): {TOPIC} — freeze golden set"


def _golden_review(vault: Path, **extra: Any) -> str:
    save_golden_review(LocalFSStore(vault), vault, TOPIC, _candidates(3), **extra)
    return f"knotica(golden_review): {TOPIC} — save 3 reviewed golden candidates"


def _trainset_seed(vault: Path, **extra: Any) -> str:
    bootstrap_trainset(
        LocalFSStore(vault),
        vault,
        TOPIC,
        FakeLLMClient(_pairs_completion()),
        SNAPSHOT,
        target_n=5,
        per_page=5,
        **extra,
    )
    return f"knotica(seed_train): {TOPIC} — bootstrap trainset from pages"


def _compile_metrics(vault: Path, **extra: Any) -> str:
    record = build_compile_metrics_record(TOPIC, 0.5, merge_sha="0" * 40, generation=1)
    append_metrics_record(
        LocalFSStore(vault),
        vault,
        TOPIC,
        record,
        operation=TransactionOperation.METRICS_RECORD,
        title="compile generation 1",
        **extra,
    )
    return f"knotica(compile): {TOPIC} — compile generation 1"


def _baseline_probe(vault: Path, **extra: Any) -> str:
    run_baseline_probe(LocalFSStore(vault), vault, TOPIC, **extra)
    return f"knotica(baseline_probe): {TOPIC} — naive cold-start 0.0000"


DIRECT_WRITERS: dict[str, tuple[Callable[..., str], str]] = {
    "freeze": (_golden_freeze, "golden-freeze"),
    "save_golden_review": (_golden_review, "golden-review"),
    "bootstrap_trainset": (_trainset_seed, "seed-train"),
    "append_metrics_record": (_compile_metrics, "metrics-record"),
    "run_baseline_probe": (_baseline_probe, "baseline-probe"),
}


@pytest.mark.parametrize("writer", sorted(DIRECT_WRITERS))
def test_a_writer_given_a_principal_records_its_block_and_keeps_the_subject(
    writer: str, template_vault: Path
) -> None:
    act, operation = DIRECT_WRITERS[writer]

    expected_subject = act(template_vault, principal=TEST_PRINCIPAL)

    assert _trailers(template_vault) == _block("human", "test-owner", "cli", operation)
    assert _subject(template_vault) == expected_subject


def test_an_eval_writer_given_no_principal_is_refused_and_commits_nothing(
    template_vault: Path,
) -> None:
    before = git_commit_count(template_vault)

    with pytest.raises(TypeError, match="principal"):
        _golden_freeze(template_vault)

    assert git_commit_count(template_vault) == before


def test_the_golden_freeze_records_golden_freeze_and_never_curate_example(
    template_vault: Path,
) -> None:
    _freeze(template_vault, principal=TEST_PRINCIPAL)

    assert "Knotica-Operation: golden-freeze" in _trailers(template_vault)
    assert "Knotica-Operation: curate-example" not in _trailers(template_vault)


def test_the_two_metrics_members_keep_the_two_subject_names_they_always_carried(
    template_vault: Path,
) -> None:
    _compile_metrics(template_vault, principal=TEST_PRINCIPAL)
    compile_subject = _subject(template_vault)
    run_baseline_probe(
        LocalFSStore(template_vault), template_vault, TOPIC, principal=TEST_PRINCIPAL
    )

    assert compile_subject.startswith("knotica(compile):")
    assert _subject(template_vault).startswith("knotica(baseline_probe):")


# --- the cold-start probe that a freeze or a review at the floor also writes --------


def test_a_freeze_at_the_floor_records_the_principal_on_the_cold_start_probe_it_triggers(
    template_vault: Path,
) -> None:
    _freeze(template_vault, FLOOR, principal=TEST_PRINCIPAL)

    assert _trailers(template_vault, "HEAD~1") == _block(
        "human", "test-owner", "cli", "golden-freeze"
    )
    assert _trailers(template_vault) == _block("human", "test-owner", "cli", "baseline-probe")
    assert _subject(template_vault).startswith("knotica(baseline_probe):")


def test_a_review_at_the_floor_records_the_principal_on_the_cold_start_probe_it_triggers(
    template_vault: Path,
) -> None:
    save_golden_review(
        LocalFSStore(template_vault),
        template_vault,
        TOPIC,
        _candidates(FLOOR),
        principal=TEST_PRINCIPAL,
    )

    assert _trailers(template_vault, "HEAD~1") == _block(
        "human", "test-owner", "cli", "golden-review"
    )
    assert _trailers(template_vault) == _block("human", "test-owner", "cli", "baseline-probe")


# --- the eval record, committed in a clone ------------------------------------------


@pytest.fixture
def eval_group() -> None:
    """Skip a case in a base environment that lacks the eval-only dependency group."""
    pytest.importorskip("dspy")


class _RoutingClient:
    """A zero-network client answering the worker and the judge from canned replies."""

    def complete(self, *, system: str, **_: object) -> Completion:
        usage = TokenUsage(input_tokens=120, output_tokens=60)
        if JUDGE_MARKER in system:
            return Completion(text=json.dumps({"reasoning": "matches", "score": 0.8}), usage=usage)
        return Completion(
            text=json.dumps({"answer": "Reusable.", "citations": [CITATION]}), usage=usage
        )


def _eval_in_clone(vault: Path, clone: Path, **extra: Any) -> None:
    _freeze(vault, principal=TEST_PRINCIPAL)
    run_eval(
        TOPIC,
        source_root=vault,
        llm_client=_RoutingClient(),
        work_root=clone,
        cache=ResponseCache(),
        **extra,
    )


def test_an_eval_run_records_its_principal_and_eval_record_on_the_clone_commit(
    eval_group: None, template_vault: Path, tmp_path: Path
) -> None:
    clone = tmp_path / "eval-clone"

    _eval_in_clone(template_vault, clone, principal=TEST_PRINCIPAL)

    assert _trailers(clone) == _block("human", "test-owner", "cli", "eval-record")
    assert _subject(clone) == f"knotica(eval): {TOPIC} — generation 1"


def test_the_arena_scorer_forwards_its_principal_to_every_eval_it_runs(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _freeze(template_vault, principal=TEST_PRINCIPAL)
    seen: list[dict[str, object]] = []

    def _stub(topic: str, **kwargs: object) -> object:
        seen.append(kwargs)
        return SimpleNamespace(record=SimpleNamespace(scalar=0.5))

    monkeypatch.setattr("knotica.evals.harness.run_eval", _stub)
    score, _ = build_eval_scorer(LocalFSStore(template_vault), TOPIC, principal=TEST_PRINCIPAL)

    score(TOPIC, template_vault, "a candidate prompt body")

    assert [call["principal"] for call in seen] == [TEST_PRINCIPAL]


# --- the commands, run through the command line -------------------------------------


@pytest.fixture
def fake_anthropic(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stand a canned client in for the billed one wherever a command builds it."""
    monkeypatch.setattr(
        "knotica.evals.llm.AnthropicClient", lambda: FakeLLMClient(_pairs_completion())
    )


def _cli_freeze(vault: Path) -> list[str]:
    _seed_reviewed(vault)
    return ["improve", "freeze", "--topic", TOPIC]


def _cli_bootstrap_train(vault: Path) -> list[str]:
    return ["improve", "bootstrap-train", "--topic", TOPIC, "--target", "5"]


CLI_COMMANDS: dict[str, tuple[Callable[[Path], list[str]], str]] = {
    "improve freeze": (_cli_freeze, "golden-freeze"),
    "improve bootstrap-train": (_cli_bootstrap_train, "seed-train"),
}


@pytest.mark.parametrize("command", sorted(CLI_COMMANDS))
def test_a_command_without_a_declaration_records_the_owner_through_the_cli(
    command: str, vault_config: Path, template_vault: Path, fake_anthropic: None
) -> None:
    arguments, operation = CLI_COMMANDS[command]

    assert main([*arguments(template_vault)]) == 0

    assert _trailers(template_vault) == _block("human", "owner", "cli", operation)


@pytest.mark.parametrize("command", sorted(CLI_COMMANDS))
def test_a_declared_agent_is_recorded_on_its_own_command(
    command: str, vault_config: Path, template_vault: Path, fake_anthropic: None
) -> None:
    arguments, operation = CLI_COMMANDS[command]
    kind = _declared_kind(operation)
    declaration = ["--principal-kind", kind, "--principal-id", DECLARED_ID]

    assert main([*arguments(template_vault), *declaration]) == 0

    assert _trailers(template_vault) == _block(kind, DECLARED_ID, "cli", operation)


@pytest.mark.parametrize("command", sorted(CLI_COMMANDS))
def test_an_invalid_declaration_is_refused_with_no_commit(
    command: str, vault_config: Path, template_vault: Path, fake_anthropic: None
) -> None:
    arguments, _ = CLI_COMMANDS[command]
    seeded = arguments(template_vault)
    before = git_commit_count(template_vault)

    with pytest.raises(SystemExit):
        main([*seeded, "--principal-kind", "robot"])

    assert git_commit_count(template_vault) == before


class _EvalStub:
    """A stand-in for the harness at the command's boundary, recording each call."""

    def __init__(self, clone_root: Path) -> None:
        self.calls: list[dict[str, object]] = []
        self._clone_root = clone_root

    def __call__(self, topic: str, **kwargs: object) -> EvalRunResult:
        self.calls.append(kwargs)
        record = build_baseline_probe_record(
            topic,
            0.5,
            generation=1,
            n_examples=3,
            corpus_ref="git:" + "0" * 40,
            runner_mode="stub",
        )
        return EvalRunResult(record=record, clone_root=self._clone_root)


@pytest.fixture
def eval_stub(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> _EvalStub:
    stub = _EvalStub(tmp_path / "eval-clone")
    monkeypatch.setattr("knotica.cli.eval.run_eval", stub)
    return stub


def test_an_eval_command_without_a_declaration_runs_the_harness_as_the_owner(
    vault_config: Path, eval_stub: _EvalStub
) -> None:
    assert main(["eval", "--topic", TOPIC]) == 0

    assert [call["principal"] for call in eval_stub.calls] == [Principal("human", "owner", "cli")]


def test_an_eval_command_with_a_declared_agent_runs_the_harness_as_that_agent(
    vault_config: Path, eval_stub: _EvalStub
) -> None:
    declaration = ["--principal-kind", "agent", "--principal-id", "worker-1"]

    assert main(["eval", "--topic", TOPIC, *declaration]) == 0

    assert [call["principal"] for call in eval_stub.calls] == [
        Principal("agent", "worker-1", "cli")
    ]


def test_an_eval_command_with_an_invalid_declaration_never_reaches_the_harness(
    vault_config: Path, eval_stub: _EvalStub
) -> None:
    with pytest.raises(SystemExit):
        main(["eval", "--topic", TOPIC, "--principal-kind", "robot"])

    assert eval_stub.calls == []


# --- the dispatchers, called over MCP -----------------------------------------------


def _call(tool: str, arguments: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
    result = call_tool(build_verb_server(), tool, arguments)
    return bool(result.isError), payload_of(result)


def _mcp_golden_save(vault: Path) -> tuple[str, dict[str, Any]]:
    return "golden", {
        "action": "save",
        "topic": TOPIC,
        "accepted_json": json.dumps(_candidates(3)),
    }


def _mcp_datasets_freeze(vault: Path) -> tuple[str, dict[str, Any]]:
    _seed_reviewed(vault)
    return "datasets", {"action": "freeze", "topic": TOPIC}


def _mcp_datasets_bootstrap_train(vault: Path) -> tuple[str, dict[str, Any]]:
    return "datasets", {"action": "bootstrap_train", "topic": TOPIC, "target": 5}


MCP_CALLS: dict[str, tuple[Callable[[Path], tuple[str, dict[str, Any]]], str]] = {
    "golden save": (_mcp_golden_save, "golden-review"),
    "datasets freeze": (_mcp_datasets_freeze, "golden-freeze"),
    "datasets bootstrap_train": (_mcp_datasets_bootstrap_train, "seed-train"),
}


@pytest.mark.parametrize("call", sorted(MCP_CALLS))
def test_a_call_without_a_declaration_records_the_owner_through_mcp(
    call: str, vault_config: Path, template_vault: Path, fake_anthropic: None
) -> None:
    build, operation = MCP_CALLS[call]
    tool, arguments = build(template_vault)

    errored, body = _call(tool, arguments)

    assert not errored, body
    assert _trailers(template_vault) == _block("human", "owner", "mcp", operation)


@pytest.mark.parametrize("call", sorted(MCP_CALLS))
def test_a_declared_agent_is_recorded_on_its_own_call(
    call: str, vault_config: Path, template_vault: Path, fake_anthropic: None
) -> None:
    build, operation = MCP_CALLS[call]
    tool, arguments = build(template_vault)

    kind = _declared_kind(operation)
    declaration = {"principal_kind": kind, "principal_id": DECLARED_ID}

    errored, body = _call(tool, {**arguments, **declaration})

    assert not errored, body
    assert _trailers(template_vault) == _block(kind, DECLARED_ID, "mcp", operation)


@pytest.mark.parametrize("call", sorted(MCP_CALLS))
def test_an_invalid_declaration_is_refused_naming_the_value_with_no_commit(
    call: str, vault_config: Path, template_vault: Path, fake_anthropic: None
) -> None:
    build, _ = MCP_CALLS[call]
    tool, arguments = build(template_vault)
    before = git_commit_count(template_vault)

    errored, body = _call(tool, {**arguments, "principal_kind": "robot"})

    assert errored
    assert body["error"]["code"] == "INVALID_ARGUMENT"
    assert "robot" in body["error"]["message"]
    assert git_commit_count(template_vault) == before
