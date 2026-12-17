"""Unified QueryEngine — facade over MessagesApiRunner with no engine disclosure."""

from __future__ import annotations

import json

import pytest

from knotica.core.compiled import (
    COMPILED_SCHEMA_VERSION,
    CompiledArtifact,
    CompiledDemo,
    artifact_write_bodies,
    compiled_artifact_path,
    compiled_manifest_path,
)
from knotica.core.page import TopicNotFoundError
from knotica.core.query_engine import answer_question, runner_kind, select_runner
from knotica.evals.config import WORKER_SNAPSHOT
from knotica.evals.llm import Completion, FakeLLMClient, TokenUsage
from knotica.evals.compiled_runner import CompiledRunner
from knotica.evals.runner import MessagesApiRunner
from knotica.store import LocalFSStore

RETRIEVED_SOURCE_KEY = "wang2024awm"


def _completion(answer: str, citations: list[str] | None = None) -> Completion:
    return Completion(
        text=json.dumps({"answer": answer, "citations": citations or [RETRIEVED_SOURCE_KEY]}),
        usage=TokenUsage(input_tokens=10, output_tokens=20),
    )


def test_answer_question_returns_user_visible_fields_only(template_vault) -> None:
    store = LocalFSStore(template_vault)
    fake = FakeLLMClient([_completion("Workflow memory abstracts reusable routines.")])
    runner = MessagesApiRunner(llm_client=fake, worker_snapshot=WORKER_SNAPSHOT)
    result = answer_question(
        store,
        "agentic-systems",
        "What is agent workflow memory?",
        runner=runner,
    )
    payload = result.render()
    assert payload["answer"].startswith("Workflow memory")
    assert payload["citations"] == [RETRIEVED_SOURCE_KEY]
    assert payload["topic"] == "agentic-systems"
    assert "engine" not in payload
    assert "dspy" not in payload
    assert "compiled" not in payload
    assert isinstance(payload["pages_used"], list)


def test_answer_question_rejects_unknown_topic(template_vault) -> None:
    store = LocalFSStore(template_vault)
    fake = FakeLLMClient([_completion("unused")])
    runner = MessagesApiRunner(llm_client=fake, worker_snapshot=WORKER_SNAPSHOT)
    with pytest.raises(TopicNotFoundError):
        answer_question(store, "no-such-topic", "Anything?", runner=runner)


def test_answer_question_rejects_empty_question(template_vault) -> None:
    store = LocalFSStore(template_vault)
    with pytest.raises(ValueError, match="non-empty"):
        answer_question(store, "agentic-systems", "   ")


TOPIC = "agentic-systems"


def _store_artifact(store: LocalFSStore, instructions: str) -> None:
    artifact = CompiledArtifact(
        optimized_instructions=instructions,
        demos=(CompiledDemo("q", "a", (RETRIEVED_SOURCE_KEY,)),),
    )
    artifact_body, manifest_body = artifact_write_bodies(artifact)
    store.write_text_atomic(compiled_artifact_path(TOPIC), artifact_body)
    store.write_text_atomic(compiled_manifest_path(TOPIC), manifest_body)


@pytest.fixture
def no_model_client(monkeypatch: pytest.MonkeyPatch) -> None:
    def _fail(*_args, **_kwargs):
        raise AssertionError("a runner preview must not construct a model client")

    monkeypatch.setattr("knotica.core.query_engine.AnthropicClient", _fail)


def test_runner_kind_is_baseline_when_no_compiled_artifact_exists(
    template_vault, no_model_client
) -> None:
    assert runner_kind(LocalFSStore(template_vault), TOPIC) == "baseline"


def test_runner_kind_is_compiled_for_a_healthy_compiled_artifact(
    template_vault, no_model_client
) -> None:
    store = LocalFSStore(template_vault)
    _store_artifact(store, "Compiled instructions with demos about AWM gains.")
    assert runner_kind(store, TOPIC) == "compiled"


def test_runner_kind_is_baseline_for_an_unhealthy_compiled_artifact(
    template_vault, no_model_client
) -> None:
    store = LocalFSStore(template_vault)
    _store_artifact(store, "   ")
    assert runner_kind(store, TOPIC) == "baseline"


def test_runner_kind_is_baseline_when_the_compiled_artifact_is_not_json(
    template_vault, no_model_client
) -> None:
    store = LocalFSStore(template_vault)
    store.write_text_atomic(compiled_artifact_path(TOPIC), "{not json")
    assert runner_kind(store, TOPIC) == "baseline"


def test_runner_kind_is_baseline_for_a_compiled_artifact_of_another_schema_version(
    template_vault, no_model_client
) -> None:
    store = LocalFSStore(template_vault)
    _store_artifact(store, "Compiled instructions with demos about AWM gains.")
    stored = json.loads(store.read_text(compiled_artifact_path(TOPIC)))
    stored["schema_version"] = COMPILED_SCHEMA_VERSION + 1
    store.write_text_atomic(compiled_artifact_path(TOPIC), json.dumps(stored))
    assert runner_kind(store, TOPIC) == "baseline"


@pytest.mark.parametrize("instructions", ["Healthy compiled instructions.", "   "])
def test_runner_kind_names_the_class_select_runner_builds(template_vault, instructions) -> None:
    store = LocalFSStore(template_vault)
    _store_artifact(store, instructions)
    built = select_runner(store, TOPIC, llm_client=FakeLLMClient([_completion("unused")]))
    expected = "compiled" if isinstance(built, CompiledRunner) else "baseline"
    assert runner_kind(store, TOPIC) == expected
