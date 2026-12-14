"""The dataset units hand out nothing of a topic's canary, whichever role or alias asks.

A canary is a second frozen question set that only a person may read through its own acts, so
the units that show a topic's datasets (the inventory and the records of a role) must return
none of its text, none of its ids and nothing that counts its files, and must refuse every
spelling of "canary" as the unknown role it is. Each case reads a vault richly stocked with the
four other sets before and after a canary and its local files are written beside them; what the
unit returns must be identical, and a search of the whole payload for words that appear nowhere
else in the vault must find nothing. The roles and the aliases are taken from the module at run
time, so one added later is covered. Every question, answer and quote here is invented.
"""

import ast
import hashlib
import inspect
import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from support.bound import reviewed_relative_path, save_golden_review
from support.dispatch import build_dispatch_server, call_tool, payload_of
from support.trainset import populate_query_trainset
from test_canary_alarm_on_read import _canary_band, _canary_baseline, fired
from test_canary_in_force import write_canary
from test_canary_measurement_record import measurement

from knotica.core import datasets_inventory
from knotica.core.band import CanaryState
from knotica.core.datasets_inventory import (
    DATASET_ROLES,
    gather_datasets_inventory,
    load_dataset_records,
)
from knotica.core.errors import KnoticaError
from knotica.core.golden_review import staging_relative_path
from knotica.core.records.qa import question_digest
from knotica.core.trainset import load_query_train_examples
from knotica.evals.canary.seal import (
    CanaryQuestion,
    CitationKey,
    canary_body,
    canary_id,
    canary_state_path,
    parse_canary_line,
    sheet_path,
    staging_path,
)
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
CANARY_ID_SHAPE = re.compile(r"canary-[0-9a-f]{16}")
#: What a path at or under the canary's folder, or one of its files, would carry.
PATH_FRAGMENTS = (".knotica/canary", "canary.jsonl", "canary.staging", "canary.review")
#: The word and each spelling of it a person or an agent might try as a role.
CANARY_SPELLINGS = (
    "canary",
    "canary_set",
    "canary-staging",
    "canary_staging",
    "canary_reviewed",
    "Canary",
    "CANARY_SET",
    "canary-set",
    "canary_manifest",
    "canary-readings",
)
NO_SUCH_ROLE = "no_such_role"
REAL_PROBE = "knotica.core.baseline_probe.maybe_auto_baseline_probe"


# --- A canary whose every field holds a word no other file of the vault holds ---------------


def marker(field: str, number: int) -> str:
    """A word that appears in no page, set, record or sentence of these tests but the canary's."""
    return f"{field}vexillum{number}"


def marked_question(number: int) -> CanaryQuestion:
    """One canary question, a marker in each of its four texts."""
    question = f"What did the authors say about {marker('question', number)} in the retry layer?"
    answer = f"They said {marker('answer', number)} was the cheapest."
    return parse_canary_line(
        json.dumps(
            {
                "id": canary_id(question, answer),
                "question": question,
                "reference_answer": answer,
                "citation_key": CitationKey(f"{marker('key', number)}-s01"),
                "support": f"the quote {marker('quote', number)} appears there",
            }
        ),
        number,
    )


@dataclass(frozen=True)
class CanaryText:
    """A canary written into a vault and every string no other unit may return of it."""

    topic: str
    questions: tuple[CanaryQuestion, ...]
    manifest_sha: str

    def needles(self) -> tuple[str, ...]:
        words = [
            marker(field, number)
            for number in range(1, len(self.questions) + 1)
            for field in ("question", "answer", "key", "quote")
        ]
        ids = [question.id for question in self.questions]
        digests = [question_digest(question.question) for question in self.questions]
        return (*words, *ids, *digests, self.manifest_sha, *PATH_FRAGMENTS)

    def found_in(self, payload: object) -> list[str]:
        """What of the canary a payload, serialised whole, holds: nothing, in a passing test."""
        text = json.dumps(payload, ensure_ascii=False, default=str).lower()
        found = [needle for needle in self.needles() if needle.lower() in text]
        return [*found, *CANARY_ID_SHAPE.findall(text)]


def put(root: Path, relative: str, text: str) -> None:
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def write_canary_records(root: Path, topic: str, *, size: int = 3) -> CanaryText:
    """The frozen set and its manifest, the band and baseline, a reading and a measurement."""
    questions = tuple(marked_question(number) for number in range(1, size + 1))
    body = write_canary(root, questions, topic=topic)
    sha = hashlib.sha256(body.encode()).hexdigest()
    state = CanaryState(
        topic=topic,
        band=_canary_band(canary_manifest_sha=sha),
        baseline=_canary_baseline().model_copy(update={"canary_manifest_sha": sha}),
    )
    put(root, canary_state_path(topic), state.model_dump_json())
    look = fired(1, 7, topic=topic, canary_manifest_sha=sha)
    put(root, look.record_path, look.to_json())
    kept = measurement(topic=topic, canary_manifest_sha=sha)
    put(root, kept.record_path, kept.to_json())
    return CanaryText(topic, questions, sha)


def write_local_files(root: Path, canary: CanaryText) -> None:
    """The two files a generation leaves and a freeze removes: the candidates and the sheet."""
    put(root, staging_path(canary.topic), canary_body(canary.questions))
    sheet = "".join(
        f"- {question.question}\n  {question.reference_answer}\n  {question.support}\n"
        for question in canary.questions
    )
    put(root, sheet_path(canary.topic), f"# Canary candidates\n\n{sheet}")


def write_canary_folder(root: Path, topic: str = TOPIC) -> CanaryText:
    """Every file the canary's folder can hold, written."""
    canary = write_canary_records(root, topic)
    write_local_files(root, canary)
    return canary


# --- A vault stocked with the four other sets -----------------------------------------------


def _candidate(number: int, *, question: str | None = None) -> dict[str, Any]:
    return {
        "question": question or f"What is concept {number} for the canary-free tests?",
        "reference_answer": f"Concept {number} is defined in the wiki.",
        "citations": [],
        "pages_used": [],
    }


@pytest.fixture
def stocked(template_vault: Path) -> Path:
    """A vault whose topic holds a trainset, a sealed held-out set, reviewed candidates (one
    repeating a trainset question) and staged candidates: every role the units show has rows."""
    store = LocalFSStore(template_vault)
    with patch(REAL_PROBE, return_value=None):
        populate_query_trainset(store, template_vault, TOPIC)
        train_question = load_query_train_examples(store, TOPIC)[0].query
        reviewed = [_candidate(0, question=train_question), *map(_candidate, range(1, 4))]
        save_golden_review(store, template_vault, TOPIC, reviewed)
    staged = "".join(json.dumps(_candidate(number)) + "\n" for number in range(10, 13))
    put(template_vault, staging_relative_path(TOPIC), staged)
    assert store.exists(reviewed_relative_path(TOPIC))
    return template_vault


def aliases_of_the_records_unit() -> dict[str, str]:
    """The alias map the records unit normalises a role with, read from the module's source.

    The map is a local of ``_normalize_role``, so it cannot be imported; its dictionary literal
    is found in the function's syntax tree and evaluated, which copies no key by hand.
    """
    tree = ast.parse(inspect.getsource(datasets_inventory))
    (function,) = (
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "_normalize_role"
    )
    literals = [
        ast.literal_eval(node.value)
        for node in ast.walk(function)
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict)
    ]
    assert len(literals) == 1, "_normalize_role no longer holds exactly one alias map literal"
    return dict(literals[0])


ALIASES = aliases_of_the_records_unit()
SPELLINGS = (*DATASET_ROLES, *ALIASES)


def reads_in_the_stocked_vault(vault: Path, read: Callable[[str], object]) -> tuple[Any, Any]:
    """What ``read`` returns for each spelling before and after a canary is written beside it."""
    before = {spelling: read(spelling) for spelling in SPELLINGS}
    canary = write_canary_folder(vault)
    after = {spelling: read(spelling) for spelling in SPELLINGS}
    return (before, after), canary


def assert_the_canary_changed_nothing(
    reads: tuple[dict[str, object], dict[str, object]], canary: CanaryText
) -> None:
    before, after = reads
    assert after == before, "a canary's files changed what a unit returns"
    leaks = {spelling: canary.found_in(payload) for spelling, payload in after.items()}
    assert {spelling: found for spelling, found in leaks.items() if found} == {}


# --- The roles and the aliases ---------------------------------------------------------------


def test_the_alias_map_read_from_the_module_names_only_roles_and_is_the_one_the_unit_uses(
    stocked: Path,
) -> None:
    store = LocalFSStore(stocked)

    assert ALIASES and set(ALIASES.values()) <= set(DATASET_ROLES)
    resolved = {alias: load_dataset_records(store, TOPIC, alias)["role"] for alias in ALIASES}
    assert resolved == ALIASES


def test_the_stocked_vault_gives_every_role_rows_so_that_an_unchanged_payload_says_something(
    stocked: Path,
) -> None:
    inventory = gather_datasets_inventory(LocalFSStore(stocked), TOPIC)

    assert {row["role"]: row["count"] > 0 for row in inventory["files"]} == dict.fromkeys(
        DATASET_ROLES, True
    )
    assert inventory["overlaps"]["train_reviewed"] == 1


# --- The units themselves --------------------------------------------------------------------


def test_the_inventory_unit_returns_the_same_payload_after_a_canary_and_none_of_its_text(
    stocked: Path,
) -> None:
    store = LocalFSStore(stocked)
    before = gather_datasets_inventory(store, TOPIC)

    canary = write_canary_folder(stocked)
    after = gather_datasets_inventory(store, TOPIC)

    assert after == before, "a canary's files changed the inventory's counts or rows"
    assert canary.found_in(after) == []


def test_the_records_unit_returns_the_same_rows_after_a_canary_for_every_role_and_alias(
    stocked: Path,
) -> None:
    store = LocalFSStore(stocked)

    reads, canary = reads_in_the_stocked_vault(
        stocked, lambda spelling: load_dataset_records(store, TOPIC, spelling)
    )

    assert_the_canary_changed_nothing(reads, canary)


def test_the_records_unit_with_the_largest_window_still_returns_nothing_of_the_canary(
    stocked: Path,
) -> None:
    store = LocalFSStore(stocked)
    canary = write_canary_folder(stocked)

    leaks = {
        role: canary.found_in(load_dataset_records(store, TOPIC, role, limit=10_000))
        for role in DATASET_ROLES
    }

    assert {role: found for role, found in leaks.items() if found} == {}


@pytest.mark.parametrize("spelling", CANARY_SPELLINGS)
def test_a_canary_spelling_is_an_unknown_role_to_the_records_unit_with_no_canary_text(
    stocked: Path, spelling: str
) -> None:
    canary = write_canary_folder(stocked)
    store = LocalFSStore(stocked)
    with pytest.raises(KnoticaError) as unknown:
        load_dataset_records(store, TOPIC, NO_SUCH_ROLE)
    with pytest.raises(KnoticaError) as refused:
        load_dataset_records(store, TOPIC, spelling)

    assert refused.value.code == unknown.value.code
    assert refused.value.fix == unknown.value.fix
    assert refused.value.message == unknown.value.message.replace(NO_SUCH_ROLE, spelling)
    assert str(refused.value.fix).endswith(", ".join(DATASET_ROLES) + ".")
    assert canary.found_in([refused.value.message, refused.value.fix]) == []


# --- The dispatcher, as a client sees it ------------------------------------------------------


def _datasets_call(action: str, **arguments: str) -> Any:
    from knotica.mcp_server.tools_dispatch_datasets import register_dispatch_datasets_tools

    server = build_dispatch_server(register_dispatch_datasets_tools)
    return call_tool(server, "datasets", {"action": action, "topic": TOPIC, **arguments})


def _on_the_wire(result: Any) -> list[object]:
    """Everything a client receives of one call: the structured payload and each text block."""
    return [payload_of(result), [getattr(block, "text", None) for block in result.content or []]]


def _wire_reads(spellings: Iterable[str]) -> dict[str, list[object]]:
    results = {"inventory": _datasets_call("inventory")}
    results |= {s: _datasets_call("records", role=s) for s in spellings}
    assert not [name for name, result in results.items() if result.isError], "a read was refused"
    return {name: _on_the_wire(result) for name, result in results.items()}


def test_the_dispatcher_returns_the_same_wire_after_a_canary_for_the_inventory_and_every_role(
    vault_config: Path, stocked: Path
) -> None:
    del vault_config
    before = _wire_reads(SPELLINGS)

    canary = write_canary_folder(stocked)
    after = _wire_reads(SPELLINGS)

    assert_the_canary_changed_nothing((before, after), canary)


@pytest.mark.parametrize("spelling", CANARY_SPELLINGS)
def test_a_canary_spelling_is_refused_by_the_dispatcher_as_an_unknown_role_naming_no_text(
    vault_config: Path, stocked: Path, spelling: str
) -> None:
    del vault_config
    canary = write_canary_folder(stocked)
    unknown = payload_of(_datasets_call("records", role=NO_SUCH_ROLE))["error"]

    result = _datasets_call("records", role=spelling)

    assert result.isError
    error = payload_of(result)["error"]
    assert error["code"] == unknown["code"] and error["fix"] == unknown["fix"]
    assert error["message"] == unknown["message"].replace(NO_SUCH_ROLE, spelling)
    assert canary.found_in(_on_the_wire(result)) == []
