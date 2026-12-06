"""The principal recorded by compile runs, compile state and the compile promote merge.

``run_compile`` records the principal on every commit it makes: the compile-state
commits on the vault and the artifact commit on its clone, the one that becomes the
``compile/<topic>/<sha>`` branch. ``compile_promote`` records it on the merge commit
(a decision, ``compile-promote``, whose message above the block is git's own) and on
the compile-state and metrics commits that follow it. ``branch_delete`` records it on
the compile-state commits it writes. The ``compile`` and ``branches`` dispatchers and
the ``improve compile`` and ``improve promote`` commands resolve the declaration once,
before any commit.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from knotica.cli import main
from knotica.core.branch_delete import branch_delete
from knotica.core.compile_promote import compile_promote
from knotica.core.compile_run import run_compile
from knotica.core.compile_state import (
    CompileStage,
    CompileState,
    record_compile_promoted,
    write_compile_state,
)
from knotica.core.operation_classes import OPERATION_BY_TRAILER, MergeOperation
from knotica.core.principal import Principal
from knotica.programs.query import bootstrap_query_artifact
from knotica.store import LocalFSStore
from support.dispatch import build_verb_server, call_tool, payload_of
from support.principal import TEST_PRINCIPAL
from support.trainset import populate_query_trainset
from support.vault import git_commit_count, git_head_sha, run_git

TOPIC = "agentic-systems"
AGENT = {"principal_kind": "agent", "principal_id": "worker-1"}


# --- reading a commit back ----------------------------------------------------------


def _trailers(vault: Path, revision: str = "HEAD") -> list[str]:
    """A commit's trailers, as git itself parses them."""
    out = run_git(vault, "log", "-1", "--format=%(trailers:only,unfold)", revision)
    return [line for line in out.splitlines() if line]


def _subject(vault: Path, revision: str = "HEAD") -> str:
    return run_git(vault, "log", "-1", "--format=%s", revision).strip()


def _block(kind: str, principal_id: str, surface: str, operation: str) -> list[str]:
    return [
        f"Knotica-Principal-Kind: {kind}",
        f"Knotica-Principal-Id: {principal_id}",
        f"Knotica-Surface: {surface}",
        f"Knotica-Operation: {operation}",
    ]


def _owner_block(surface: str, operation: str) -> list[str]:
    return _block("human", "owner", surface, operation)


def _tester_block(operation: str) -> list[str]:
    return _block("human", "test-owner", "cli", operation)


def _commits_since(vault: Path, base: str, revision: str = "HEAD") -> list[str]:
    """Every commit reachable from ``revision`` and not from ``base``, newest first."""
    return run_git(vault, "rev-list", f"{base}..{revision}").split()


def _message_above_block(vault: Path, revision: str) -> str:
    """A commit's message without its trailer block, as git wrote it."""
    body = run_git(vault, "log", "-1", "--format=%B", revision)
    return body.split("\n\nKnotica-Principal-Kind:")[0].rstrip("\n")


# --- seeding ------------------------------------------------------------------------


def _seeded_head(vault: Path) -> str:
    """Seed the trainset a compile needs, and return the commit the run starts from."""
    populate_query_trainset(LocalFSStore(vault), vault, TOPIC)
    return git_head_sha(vault)


def _compile_after_seed(vault: Path, **extra: Any) -> str:
    """Run a real compile with a stub optimizer and scorer; return its branch."""
    result = run_compile(
        LocalFSStore(vault),
        vault,
        TOPIC,
        use_mipro=False,
        optimize_fn=lambda s, t, train, **k: bootstrap_query_artifact(s, t, train, golden_n=20),
        compare_fn=lambda *a: (0.41, 0.72),
        **extra,
    )
    assert result.branch is not None
    return result.branch


def _compile(vault: Path, **extra: Any) -> str:
    _seeded_head(vault)
    return _compile_after_seed(vault, **extra)


# --- a compile run ------------------------------------------------------------------


def test_every_commit_a_compile_run_makes_on_the_vault_records_the_principal(
    template_vault: Path,
) -> None:
    base = _seeded_head(template_vault)

    _compile_after_seed(template_vault, principal=TEST_PRINCIPAL)

    made = _commits_since(template_vault, base)
    assert made, "a compile run commits its progress to the vault"
    assert [_trailers(template_vault, sha) for sha in made] == [
        _tester_block("compile-state")
    ] * len(made)


def test_the_artifact_commit_on_the_compile_branch_records_the_principal(
    template_vault: Path,
) -> None:
    _seeded_head(template_vault)

    branch = _compile_after_seed(template_vault, principal=TEST_PRINCIPAL)

    assert _trailers(template_vault, branch) == _tester_block("compile-state")
    assert (
        _subject(template_vault, branch) == f"knotica(compile): {TOPIC} — compiled query artifact"
    )


def test_a_compile_run_given_no_principal_records_no_block(template_vault: Path) -> None:
    base = _seeded_head(template_vault)

    branch = _compile_after_seed(template_vault)

    assert [_trailers(template_vault, sha) for sha in _commits_since(template_vault, base)] == [
        []
    ] * len(_commits_since(template_vault, base))
    assert _trailers(template_vault, branch) == []


def test_a_failed_compile_records_the_principal_on_its_terminal_state(
    template_vault: Path,
) -> None:
    base = _seeded_head(template_vault)

    def refusing(*_: object, **__: object) -> tuple[float, float]:
        return (0.7, 0.4)

    with pytest.raises(Exception, match="did not beat baseline"):
        run_compile(
            LocalFSStore(template_vault),
            template_vault,
            TOPIC,
            use_mipro=False,
            optimize_fn=lambda s, t, train, **k: bootstrap_query_artifact(s, t, train, golden_n=20),
            compare_fn=refusing,
            principal=TEST_PRINCIPAL,
        )

    assert _trailers(template_vault) == _tester_block("compile-state")
    assert _subject(template_vault) == f"knotica(compile): {TOPIC} — compile failed post-eval"
    assert len(_commits_since(template_vault, base)) >= 2


# --- the compile state writers ------------------------------------------------------


def test_writing_compile_state_records_its_block_and_keeps_the_subject(
    template_vault: Path,
) -> None:
    write_compile_state(
        LocalFSStore(template_vault),
        template_vault,
        CompileState(topic=TOPIC, stage=CompileStage.running),
        title="compile start",
        principal=TEST_PRINCIPAL,
    )

    assert _trailers(template_vault) == _tester_block("compile-state")
    assert _subject(template_vault) == f"knotica(compile): {TOPIC} — compile start"


def test_recording_a_promoted_compile_records_its_block_as_compile_state(
    template_vault: Path,
) -> None:
    record_compile_promoted(
        LocalFSStore(template_vault),
        template_vault,
        TOPIC,
        f"compile/{TOPIC}/abc123",
        merge_sha="1" * 40,
        base_sha="2" * 40,
        head_sha="3" * 40,
        principal=TEST_PRINCIPAL,
    )

    assert _trailers(template_vault) == _tester_block("compile-state")
    assert _subject(template_vault) == f"knotica(compile): {TOPIC} — record compile promote"


# --- the compile promote merge ------------------------------------------------------


def _promote(vault: Path, branch: str, **extra: Any) -> dict[str, Any]:
    payload = compile_promote(LocalFSStore(vault), vault, TOPIC, branch, apply=True, **extra)
    assert "error" not in payload, payload
    return payload


def test_the_promote_merge_is_a_compile_promote_decision_and_its_message_is_gits(
    template_vault: Path, tmp_path: Path
) -> None:
    branch = _compile(template_vault)
    untouched = tmp_path / "git-merges-alone"
    shutil.copytree(template_vault, untouched)
    run_git(untouched, "merge", "--no-ff", "--no-edit", branch)

    merged = _promote(template_vault, branch, principal=TEST_PRINCIPAL)["commit_sha"]

    assert _trailers(template_vault, merged) == _tester_block("compile-promote")
    assert _message_above_block(template_vault, merged) == _message_above_block(untouched, "HEAD")
    assert OPERATION_BY_TRAILER["compile-promote"] is MergeOperation.COMPILE_PROMOTE
    assert MergeOperation.COMPILE_PROMOTE.cls == "decision"


def test_the_records_that_follow_a_promote_carry_the_principal_under_their_own_operations(
    template_vault: Path,
) -> None:
    branch = _compile(template_vault)

    merged = _promote(template_vault, branch, principal=TEST_PRINCIPAL)["commit_sha"]

    after = _commits_since(template_vault, merged)
    assert [_trailers(template_vault, sha) for sha in reversed(after)] == [
        _tester_block("compile-state"),
        _tester_block("metrics-record"),
    ]
    assert _subject(template_vault, after[0]).startswith(f"knotica(compile): {TOPIC}")


def test_a_promote_given_no_principal_records_no_block_on_any_commit_it_makes(
    template_vault: Path,
) -> None:
    branch = _compile(template_vault)
    before = git_head_sha(template_vault)

    _promote(template_vault, branch)

    made = _commits_since(template_vault, before)
    assert [_trailers(template_vault, sha) for sha in made] == [[]] * len(made)


def test_a_promote_that_resolves_a_log_conflict_still_records_the_merge_block(
    template_vault: Path,
) -> None:
    branch = f"compile/{TOPIC}/conflict01"
    run_git(template_vault, "checkout", "-q", "-b", branch)
    with (template_vault / "log.md").open("a", encoding="utf-8") as log:
        log.write("\nthe branch's line\n")
    run_git(template_vault, "commit", "-qam", "test: the branch edits the log")
    run_git(template_vault, "checkout", "-q", "-")
    with (template_vault / "log.md").open("a", encoding="utf-8") as log:
        log.write("\nthe default branch's line\n")
    run_git(template_vault, "commit", "-qam", "test: the default branch edits the log")

    merged = _promote(template_vault, branch, principal=TEST_PRINCIPAL)["commit_sha"]

    assert _trailers(template_vault, merged) == _tester_block("compile-promote")
    assert _subject(template_vault, merged) == f"Merge branch '{branch}'"
    assert len(run_git(template_vault, "rev-list", "--parents", "-1", merged).split()) == 3


# --- deleting a compile branch ------------------------------------------------------


def test_deleting_a_compile_branch_records_the_principal_on_both_state_commits(
    template_vault: Path,
) -> None:
    branch = _compile(template_vault)
    before = git_head_sha(template_vault)

    payload = branch_delete(
        LocalFSStore(template_vault),
        template_vault,
        TOPIC,
        branch,
        apply=True,
        principal=TEST_PRINCIPAL,
    )

    made = _commits_since(template_vault, before)
    assert payload["compile_state_cleared"] is True
    assert [_trailers(template_vault, sha) for sha in made] == [_tester_block("compile-state")] * 2
    assert (
        _subject(template_vault, made[-1])
        == f"knotica(compile): {TOPIC} — mark compile branch deleted"
    )


# --- the commands, run through the command line -------------------------------------


def _promote_arguments(branch: str) -> list[str]:
    return ["improve", "promote", "--topic", TOPIC, "--branch", branch, "--apply"]


def _merge_sha(vault: Path) -> str:
    """The promote merge: the newest commit with two parents."""
    return run_git(vault, "rev-list", "--merges", "-1", "HEAD").strip()


def test_a_promote_command_without_a_declaration_records_the_owner(
    vault_config: Path, template_vault: Path
) -> None:
    branch = _compile(template_vault)

    assert main(_promote_arguments(branch)) == 0

    assert _trailers(template_vault, _merge_sha(template_vault)) == _owner_block(
        "cli", "compile-promote"
    )


def test_a_declared_agent_is_recorded_on_its_own_promote_command(
    vault_config: Path, template_vault: Path
) -> None:
    branch = _compile(template_vault)
    declaration = ["--principal-kind", "agent", "--principal-id", "worker-1"]

    assert main([*_promote_arguments(branch), *declaration]) == 0

    assert _trailers(template_vault, _merge_sha(template_vault)) == _block(
        "agent", "worker-1", "cli", "compile-promote"
    )


def test_a_promote_command_with_an_invalid_declaration_is_refused_with_no_commit(
    vault_config: Path, template_vault: Path
) -> None:
    branch = _compile(template_vault)
    before = git_commit_count(template_vault)

    with pytest.raises(SystemExit):
        main([*_promote_arguments(branch), "--principal-kind", "robot"])

    assert git_commit_count(template_vault) == before


class _CompileStub:
    """A stand-in for the run at the command's boundary, recording each call."""

    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def __call__(self, *args: object, **kwargs: object) -> SimpleNamespace:
        self.calls.append(kwargs)
        payload = {
            "topic": TOPIC,
            "stage": "completed",
            "branch": f"compile/{TOPIC}/abc123",
            "scalar_before": 0.4,
            "scalar_after": 0.7,
            "message": "ready",
        }
        return SimpleNamespace(render=lambda: payload)


@pytest.fixture
def compile_stub(monkeypatch: pytest.MonkeyPatch) -> _CompileStub:
    stub = _CompileStub()
    monkeypatch.setattr("knotica.cli.compile.run_compile", stub)
    return stub


def test_a_compile_command_without_a_declaration_runs_the_compile_as_the_owner(
    vault_config: Path, compile_stub: _CompileStub
) -> None:
    assert main(["improve", "compile", "--topic", TOPIC]) == 0

    assert [call["principal"] for call in compile_stub.calls] == [
        Principal("human", "owner", "cli")
    ]


def test_a_compile_command_with_a_declared_agent_runs_the_compile_as_that_agent(
    vault_config: Path, compile_stub: _CompileStub
) -> None:
    declaration = ["--principal-kind", "agent", "--principal-id", "worker-1"]

    assert main(["improve", "compile", "--topic", TOPIC, *declaration]) == 0

    assert [call["principal"] for call in compile_stub.calls] == [
        Principal("agent", "worker-1", "cli")
    ]


def test_a_compile_command_with_an_invalid_declaration_never_reaches_the_compile(
    vault_config: Path, compile_stub: _CompileStub
) -> None:
    with pytest.raises(SystemExit):
        main(["improve", "compile", "--topic", TOPIC, "--principal-kind", "robot"])

    assert compile_stub.calls == []


# --- the dispatchers, called over MCP -----------------------------------------------

PROMOTE_CALLS: dict[str, dict[str, Any]] = {
    "compile promote": {"action": "promote", "mode": "apply"},
    "branches promote": {"action": "promote", "kind": "compile", "mode": "apply"},
}


def _tool(call: str) -> str:
    return call.split()[0]


def _call(tool: str, arguments: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
    result = call_tool(build_verb_server(), tool, arguments)
    return bool(result.isError), payload_of(result)


@pytest.mark.parametrize("call", sorted(PROMOTE_CALLS))
def test_a_promote_over_mcp_without_a_declaration_records_the_owner(
    call: str, vault_config: Path, template_vault: Path
) -> None:
    branch = _compile(template_vault)

    errored, body = _call(_tool(call), {**PROMOTE_CALLS[call], "topic": TOPIC, "branch": branch})

    assert not errored, body
    assert _trailers(template_vault, body["commit_sha"]) == _owner_block("mcp", "compile-promote")


@pytest.mark.parametrize("call", sorted(PROMOTE_CALLS))
def test_a_declared_agent_is_recorded_on_its_own_promote_call(
    call: str, vault_config: Path, template_vault: Path
) -> None:
    branch = _compile(template_vault)

    errored, body = _call(
        _tool(call), {**PROMOTE_CALLS[call], "topic": TOPIC, "branch": branch, **AGENT}
    )

    assert not errored, body
    assert _trailers(template_vault, body["commit_sha"]) == _block(
        "agent", "worker-1", "mcp", "compile-promote"
    )


@pytest.mark.parametrize("call", sorted(PROMOTE_CALLS))
def test_an_invalid_declaration_on_a_promote_is_refused_naming_the_value_with_no_commit(
    call: str, vault_config: Path, template_vault: Path
) -> None:
    branch = _compile(template_vault)
    before = git_commit_count(template_vault)

    errored, body = _call(
        _tool(call),
        {**PROMOTE_CALLS[call], "topic": TOPIC, "branch": branch, "principal_kind": "robot"},
    )

    assert errored
    assert body["error"]["code"] == "INVALID_ARGUMENT"
    assert "robot" in body["error"]["message"]
    assert git_commit_count(template_vault) == before


def test_the_compile_dispatcher_runs_a_compile_as_the_declared_principal(
    vault_config: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict[str, object]] = []

    def stub(*args: object, **kwargs: object) -> SimpleNamespace:
        calls.append(kwargs)
        return SimpleNamespace(render=lambda: {"topic": TOPIC, "stage": "completed"})

    monkeypatch.setattr("knotica.mcp_server.tools_compile.run_compile", stub)

    errored, body = _call("compile", {"action": "run", "topic": TOPIC, **AGENT})

    assert not errored, body
    assert [call["principal"] for call in calls] == [Principal("agent", "worker-1", "mcp")]
