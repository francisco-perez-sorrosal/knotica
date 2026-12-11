"""The principal recorded by the curation and note writers.

``curate_example``, ``capture_note``, ``reanchor``, ``detach``, ``archive`` and
``promote_note`` each take the principal as an argument and record it, with their own
exact operation, as the commit's trailer block, leaving the subject as it was. A
promotion forwards the principal to whichever writer it delegates to. Over MCP each
handler resolves the call's declaration once, before any commit: an undeclared call
records the owner, a declared one records itself for that call only, and a malformed
one is refused with no commit. A note write keeps its title derived from the note's
id (or its own text) alone, so the trailer block never changes what a subject says.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from knotica.core.operations.capture_note import capture_note
from knotica.core.operations.curate_example import curate_example
from knotica.core.operations.promote_note import promote_note
from knotica.core.operations.reanchor_note import archive, detach, reanchor
from knotica.core.vcs import VaultVcs
from knotica.store import LocalFSStore
from support.dispatch import build_verb_server, call_tool, payload_of
from support.principal import TEST_PRINCIPAL
from support.vault import git_commit_count, run_git

TOPIC = "agentic-systems"
PAGE = f"{TOPIC}/planning-loops.md"
QUOTE = "Planning loops interleave deliberation with action."
NOTE_TEXT = "a reflection worth revisiting"
QUESTION = "How do planning loops interleave deliberation with action?"
ANSWER = "They alternate a planning step with an acting step."
EXPECTED_GAP_COMMIT_TITLE = "1 knowledge gaps at gen-0"


# --- seeding ------------------------------------------------------------------------


def _seed_note(vault: Path, *, intent: str = "reflection") -> str:
    """Seed one page and capture a note pinned to it at span fidelity; return its id."""
    target = vault / PAGE
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"# Planning loops\n\n{QUOTE}\n", encoding="utf-8")
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-m", "test: seed the page a note is pinned to")
    result = capture_note(
        LocalFSStore(vault),
        vault,
        VaultVcs(vault),
        TOPIC,
        NOTE_TEXT,
        quote=QUOTE,
        pages=[PAGE],
        intent=intent,
        principal=TEST_PRINCIPAL,
    )
    assert "error" not in result, result
    return str(result["note_id"])


# --- reading a commit back ----------------------------------------------------------


def _head_trailers(vault: Path) -> list[str]:
    """The HEAD commit's trailers, as git itself parses them."""
    out = run_git(vault, "log", "-1", "--format=%(trailers:only,unfold)")
    return [line for line in out.splitlines() if line]


def _head_subject(vault: Path) -> str:
    return run_git(vault, "log", "-1", "--format=%s").strip()


def _block(kind: str, principal_id: str, surface: str, operation: str) -> list[str]:
    return [
        f"Knotica-Principal-Kind: {kind}",
        f"Knotica-Principal-Id: {principal_id}",
        f"Knotica-Surface: {surface}",
        f"Knotica-Operation: {operation}",
    ]


def _subject(subject_op: str, title: str) -> str:
    return f"knotica({subject_op}): {TOPIC} — {title}"


# --- the writers, called directly ---------------------------------------------------
# Each case seeds what it needs, calls its writer, and returns the commit subject the
# writer has always produced.


def _capture(vault: Path, **extra: Any) -> str:
    capture_note(LocalFSStore(vault), vault, VaultVcs(vault), TOPIC, NOTE_TEXT, **extra)
    return _subject("note_capture", NOTE_TEXT)


def _curate(vault: Path, **extra: Any) -> str:
    curate_example(LocalFSStore(vault), vault, TOPIC, QUESTION, (PAGE,), ANSWER, "good", **extra)
    return _subject("curate_example", QUESTION)


def _reanchor(vault: Path, **extra: Any) -> str:
    note_id = _seed_note(vault)
    reanchor(LocalFSStore(vault), vault, VaultVcs(vault), TOPIC, note_id, 0, **extra)
    return _subject("note_reanchor", f"note {note_id}")


def _detach(vault: Path, **extra: Any) -> str:
    note_id = _seed_note(vault)
    detach(LocalFSStore(vault), vault, VaultVcs(vault), TOPIC, note_id, 0, **extra)
    return _subject("note_detach", f"note {note_id}")


def _archive(vault: Path, **extra: Any) -> str:
    note_id = _seed_note(vault)
    archive(LocalFSStore(vault), vault, VaultVcs(vault), TOPIC, note_id, **extra)
    return _subject("note_archive", f"note {note_id}")


def _promote_to_trainset(vault: Path, **extra: Any) -> str:
    note_id = _seed_note(vault)
    promote_note(
        LocalFSStore(vault),
        vault,
        TOPIC,
        note_id,
        "trainset",
        question=QUESTION,
        answer=ANSWER,
        **extra,
    )
    return _subject("curate_example", QUESTION)


def _promote_to_gap(vault: Path, **extra: Any) -> str:
    note_id = _seed_note(vault, intent="question")
    promote_note(LocalFSStore(vault), vault, TOPIC, note_id, "gap", question=QUESTION, **extra)
    return _subject("gap_record", EXPECTED_GAP_COMMIT_TITLE)


DIRECT_WRITERS: dict[str, tuple[Callable[..., str], str]] = {
    "capture_note": (_capture, "note-capture"),
    "curate_example": (_curate, "curate-example"),
    "reanchor": (_reanchor, "note-reanchor"),
    "detach": (_detach, "note-detach"),
    "archive": (_archive, "note-archive"),
    "promote_note_to_trainset": (_promote_to_trainset, "curate-example"),
    "promote_note_to_gap": (_promote_to_gap, "gap-record"),
}


@pytest.mark.parametrize("writer", sorted(DIRECT_WRITERS))
def test_a_writer_given_a_principal_records_its_block_and_keeps_the_subject(
    writer: str, template_vault: Path
) -> None:
    act, operation = DIRECT_WRITERS[writer]

    expected_subject = act(template_vault, principal=TEST_PRINCIPAL)

    assert _head_trailers(template_vault) == _block("human", "test-owner", "cli", operation)
    assert _head_subject(template_vault) == expected_subject


def test_a_note_writer_given_no_principal_is_refused_and_commits_nothing(
    template_vault: Path,
) -> None:
    before = git_commit_count(template_vault)

    with pytest.raises(TypeError, match="principal"):
        _capture(template_vault)

    assert git_commit_count(template_vault) == before


def test_a_duplicate_example_with_a_principal_makes_no_commit(template_vault: Path) -> None:
    _curate(template_vault, principal=TEST_PRINCIPAL)
    before = git_commit_count(template_vault)

    _curate(template_vault, principal=TEST_PRINCIPAL)

    assert git_commit_count(template_vault) == before


# --- the handlers, called over MCP --------------------------------------------------


def _call(tool: str, arguments: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
    result = call_tool(build_verb_server(), tool, arguments)
    return bool(result.isError), payload_of(result)


def _curate_arguments(vault: Path) -> dict[str, Any]:
    return {"topic": TOPIC, "query": QUESTION, "answer": ANSWER, "verdict": "good"}


def _capture_arguments(vault: Path) -> dict[str, Any]:
    return {"topic": TOPIC, "note": NOTE_TEXT}


def _note_action(action: str, **extra: Any) -> Callable[[Path], dict[str, Any]]:
    def arguments(vault: Path) -> dict[str, Any]:
        note_id = _seed_note(vault, intent="question")
        return {
            "action": action,
            "topic": TOPIC,
            "note_id": note_id,
            "mode": "apply",
            "anchor": 0,
            **extra,
        }

    return arguments


# Each call: the tool, the arguments it is called with (seeding what it needs first),
# and the operation its commit is recorded under.
MCP_CALLS: dict[str, tuple[str, Callable[[Path], dict[str, Any]], str]] = {
    "curate_example": ("curate_example", _curate_arguments, "curate-example"),
    "note_capture": ("note_capture", _capture_arguments, "note-capture"),
    "notes reanchor": ("notes", _note_action("reanchor"), "note-reanchor"),
    "notes detach": ("notes", _note_action("detach"), "note-detach"),
    "notes archive": ("notes", _note_action("archive"), "note-archive"),
    "notes promote to trainset": (
        "notes",
        _note_action("promote", target="trainset", question=QUESTION, answer=ANSWER),
        "curate-example",
    ),
    "notes promote to gap": (
        "notes",
        _note_action("promote", target="gap", question=QUESTION),
        "gap-record",
    ),
}


@pytest.mark.parametrize("call", sorted(MCP_CALLS))
def test_a_call_without_a_declaration_records_the_owner_through_mcp(
    call: str, vault_config: Path, template_vault: Path
) -> None:
    tool, arguments, operation = MCP_CALLS[call]

    errored, body = _call(tool, arguments(template_vault))

    assert not errored, body
    assert _head_trailers(template_vault) == _block("human", "owner", "mcp", operation)


@pytest.mark.parametrize("call", sorted(MCP_CALLS))
def test_a_declared_agent_is_recorded_on_its_own_call(
    call: str, vault_config: Path, template_vault: Path
) -> None:
    tool, arguments, operation = MCP_CALLS[call]
    declaration = {"principal_kind": "agent", "principal_id": "worker-1"}

    errored, body = _call(tool, {**arguments(template_vault), **declaration})

    assert not errored, body
    assert _head_trailers(template_vault) == _block("agent", "worker-1", "mcp", operation)


def test_a_declared_agent_does_not_carry_over_to_the_next_undeclared_call(
    vault_config: Path, template_vault: Path
) -> None:
    declaration = {"principal_kind": "agent", "principal_id": "worker-1"}
    _call("note_capture", {**_capture_arguments(template_vault), **declaration})

    _call("note_capture", {"topic": TOPIC, "note": "another reflection entirely"})

    assert _head_trailers(template_vault) == _block("human", "owner", "mcp", "note-capture")


@pytest.mark.parametrize("call", sorted(MCP_CALLS))
def test_an_invalid_declaration_is_refused_naming_the_value_with_no_commit(
    call: str, vault_config: Path, template_vault: Path
) -> None:
    tool, arguments, _ = MCP_CALLS[call]
    seeded = arguments(template_vault)
    before = git_commit_count(template_vault)

    errored, body = _call(tool, {**seeded, "principal_kind": "robot"})

    assert errored
    assert body["error"]["code"] == "INVALID_ARGUMENT"
    assert "robot" in body["error"]["message"]
    assert git_commit_count(template_vault) == before
