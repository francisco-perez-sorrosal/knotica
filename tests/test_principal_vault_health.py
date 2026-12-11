"""The principal recorded by the vault-health writers and the vault's first commit.

``apply_guillotine``/``persist_guillotine_artifacts``, ``repair_vault`` (OKF repair),
``repair_pdf_sources`` (source reflow) and ``migrate`` each take the principal as an
argument and record it, with their own exact operation, as the commit's trailer block,
leaving the subject as it was. ``scaffold_vault`` does the same for the commit that
initializes a vault. The ``vault_health`` dispatcher resolves a call's declaration once,
before any commit, and so does the ``vault`` dispatcher's ``create``; the command-line
commands resolve ``--principal-kind``/``--principal-id`` the same way. A worktree restore
(``doctor repair``) makes no commit and so records nothing.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from knotica.cli import main
from knotica.core.operations.guillotine import apply_guillotine, persist_guillotine_artifacts
from knotica.core.operations.migrate import migrate
from knotica.core.operations.reflow_sources import repair_pdf_sources
from knotica.core.records import SourceProvenance, body_sha256, render_source_document
from knotica.core.vault_scaffold import scaffold_vault
from knotica.guillotine.runner import run_guillotine
from knotica.okf.repair import RepairOptions, repair_vault
from knotica.store import LocalFSStore
from support.dispatch import build_verb_server, call_tool, payload_of
from support.principal import TEST_PRINCIPAL
from support.vault import git_commit_count, run_git

TOPIC = "agentic-systems"
CLAIM = "Open-source agents are inherently unsafe for serious users."
CLAIM_PAGE = f"""---
type: concept
topic: {TOPIC}
confidence: high
sources: []
status: active
tags: []
created: 2026-07-07
updated: 2026-07-07
---

# Agent Safety

{CLAIM}
"""
PDF_SOURCE_KEY = "hu2025memory"
PDF_SOURCE_PATH = f"sources/{TOPIC}/{PDF_SOURCE_KEY}.md"
PDF_FIXTURE = (
    Path(__file__).parent / "fixtures" / "text_reflow" / "hu2025memory-s1-intro-raw-excerpt.md"
)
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


def _commit_all(vault: Path, message: str) -> None:
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-m", message)


# --- seeding ------------------------------------------------------------------------


def _seed_claim(vault: Path) -> None:
    (vault / TOPIC / "agent-safety.md").write_text(CLAIM_PAGE, encoding="utf-8")
    _commit_all(vault, "test: seed the contested claim")


def _seed_pdf_source(vault: Path) -> None:
    body = PDF_FIXTURE.read_text(encoding="utf-8")
    provenance = SourceProvenance(
        topic=TOPIC,
        citation_key=PDF_SOURCE_KEY,
        retrieved="2026-07-07T00:00:00Z",
        origin_url="https://example.com/hu2025memory.pdf",
        sha256=body_sha256(body),
        source_type="pdf",
        ingested_by="test",
    )
    target = vault / PDF_SOURCE_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render_source_document(provenance, body), encoding="utf-8")
    _commit_all(vault, "test: seed a hard-wrapped pdf source")


def _make_stale(vault: Path) -> None:
    """Regress the root schema one version, so a migration is available."""
    schema = vault / "SCHEMA.md"
    text = schema.read_text(encoding="utf-8")
    assert "schema_version: 1" in text, "fixture drift: root SCHEMA is no longer version 1"
    schema.write_text(text.replace("schema_version: 1", "schema_version: 0", 1), encoding="utf-8")
    _commit_all(vault, "test: simulate a stale vault")


# --- the writers, called directly ---------------------------------------------------
# Each case seeds what it needs, calls its writer, and returns the commit subject the
# writer has always produced.


def _guillotine_result(vault: Path) -> tuple[Any, str]:
    _seed_claim(vault)
    return run_guillotine(LocalFSStore(vault), vault, CLAIM, topic=TOPIC, verdict="qualify")


def _guillotine_apply(vault: Path, **extra: Any) -> str:
    result, diff = _guillotine_result(vault)
    apply_guillotine(LocalFSStore(vault), vault, result, diff, summary="unsafe claim", **extra)
    return f"knotica(guillotine): {TOPIC} — unsafe claim"


def _guillotine_dry_run(vault: Path, **extra: Any) -> str:
    result, diff = _guillotine_result(vault)
    persist_guillotine_artifacts(
        LocalFSStore(vault), vault, result, diff, summary="unsafe claim", **extra
    )
    return f"knotica(guillotine): {TOPIC} — unsafe claim"


def _okf_repair(vault: Path, **extra: Any) -> str:
    repair_vault(LocalFSStore(vault), RepairOptions(apply=True, force=True), **extra)
    return "knotica(repair): okf — native OKF compatibility"


def _reflow(vault: Path, **extra: Any) -> str:
    _seed_pdf_source(vault)
    repair_pdf_sources(LocalFSStore(vault), vault, **extra)
    return f"knotica(repair): {TOPIC} — reflow PDF source {PDF_SOURCE_KEY}"


def _migrate(vault: Path, **extra: Any) -> str:
    _make_stale(vault)
    envelope = migrate(LocalFSStore(vault), vault, apply=True, **extra)
    assert envelope["applied"] is True, envelope
    return "knotica(migrate): root — schema migration to v1 (root)"


DIRECT_WRITERS: dict[str, tuple[Callable[..., str], str]] = {
    "apply_guillotine": (_guillotine_apply, "guillotine-verdict"),
    "persist_guillotine_artifacts": (_guillotine_dry_run, "guillotine-verdict"),
    "repair_vault": (_okf_repair, "repair"),
    "repair_pdf_sources": (_reflow, "repair"),
    "migrate": (_migrate, "migrate"),
}


@pytest.mark.parametrize("writer", sorted(DIRECT_WRITERS))
def test_a_writer_given_a_principal_records_its_block_and_keeps_the_subject(
    writer: str, template_vault: Path
) -> None:
    act, operation = DIRECT_WRITERS[writer]

    expected_subject = act(template_vault, principal=TEST_PRINCIPAL)

    assert _trailers(template_vault) == _block("human", "test-owner", "cli", operation)
    assert _subject(template_vault) == expected_subject


def test_a_vault_health_writer_given_no_principal_is_refused_and_commits_nothing(
    template_vault: Path,
) -> None:
    before = git_commit_count(template_vault)

    with pytest.raises(TypeError, match="principal"):
        _okf_repair(template_vault)

    assert git_commit_count(template_vault) == before


def test_a_retracting_guillotine_records_its_principal_on_the_filed_gap_as_well(
    template_vault: Path,
) -> None:
    _seed_claim(template_vault)
    store = LocalFSStore(template_vault)
    result, diff = run_guillotine(store, template_vault, CLAIM, topic=TOPIC, verdict="retract")

    apply_guillotine(
        store, template_vault, result, diff, summary="retract the claim", principal=TEST_PRINCIPAL
    )

    assert _trailers(template_vault, "HEAD~1") == _block(
        "human", "test-owner", "cli", "guillotine-verdict"
    )
    assert _trailers(template_vault) == _block("human", "test-owner", "cli", "gap-record")


def test_a_vault_scaffolded_with_a_principal_records_a_vault_init_on_its_commit(
    tmp_path: Path,
) -> None:
    vault = tmp_path / "scaffolded"

    scaffold_vault(vault, topic=TOPIC, principal=TEST_PRINCIPAL)

    assert _trailers(vault) == _block("human", "test-owner", "cli", "vault-init")


# --- the commands, run through the command line -------------------------------------


def _cli_guillotine(vault: Path) -> list[str]:
    _seed_claim(vault)
    return ["guillotine", CLAIM, "--topic", TOPIC, "--apply", "--verdict", "qualify"]


def _cli_okf_repair(vault: Path) -> list[str]:
    return ["okf", "repair", "--apply", "--force"]


def _cli_tend_okf_repair(vault: Path) -> list[str]:
    return ["tend", "okf", "repair", "--apply", "--force"]


def _cli_migrate(vault: Path) -> list[str]:
    _make_stale(vault)
    return ["migrate", "--yes"]


CLI_COMMANDS: dict[str, tuple[Callable[[Path], list[str]], str]] = {
    "guillotine": (_cli_guillotine, "guillotine-verdict"),
    "okf repair": (_cli_okf_repair, "repair"),
    "tend okf repair": (_cli_tend_okf_repair, "repair"),
    "migrate": (_cli_migrate, "migrate"),
}


@pytest.mark.parametrize("command", sorted(CLI_COMMANDS))
def test_a_command_without_a_declaration_records_the_owner_through_the_cli(
    command: str, vault_config: Path, template_vault: Path
) -> None:
    arguments, operation = CLI_COMMANDS[command]

    assert main([*arguments(template_vault)]) == 0

    assert _trailers(template_vault) == _block("human", "owner", "cli", operation)


@pytest.mark.parametrize("command", sorted(CLI_COMMANDS))
def test_a_declared_agent_is_recorded_on_its_own_command(
    command: str, vault_config: Path, template_vault: Path
) -> None:
    arguments, operation = CLI_COMMANDS[command]
    declaration = ["--principal-kind", "agent", "--principal-id", "worker-1"]

    assert main([*arguments(template_vault), *declaration]) == 0

    assert _trailers(template_vault) == _block("agent", "worker-1", "cli", operation)


@pytest.mark.parametrize("command", sorted(CLI_COMMANDS))
def test_an_invalid_declaration_is_refused_with_no_commit(
    command: str, vault_config: Path, template_vault: Path
) -> None:
    arguments, _ = CLI_COMMANDS[command]
    seeded = arguments(template_vault)
    before = git_commit_count(template_vault)

    with pytest.raises(SystemExit):
        main([*seeded, "--principal-kind", "robot"])

    assert git_commit_count(template_vault) == before


# --- the dispatchers, called over MCP -----------------------------------------------


def _call(tool: str, arguments: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
    result = call_tool(build_verb_server(), tool, arguments)
    return bool(result.isError), payload_of(result)


OKF_REPAIR = {"action": "okf_repair", "mode": "apply", "force": True}


def test_an_okf_repair_without_a_declaration_records_the_owner_through_mcp(
    vault_config: Path, template_vault: Path
) -> None:
    errored, body = _call("vault_health", OKF_REPAIR)

    assert not errored, body
    assert _trailers(template_vault) == _block("human", "owner", "mcp", "repair")


def test_a_declared_agent_is_recorded_on_its_own_okf_repair(
    vault_config: Path, template_vault: Path
) -> None:
    errored, body = _call("vault_health", {**OKF_REPAIR, **AGENT})

    assert not errored, body
    assert _trailers(template_vault) == _block("agent", "worker-1", "mcp", "repair")


def test_an_invalid_declaration_on_an_okf_repair_is_refused_naming_the_value_with_no_commit(
    vault_config: Path, template_vault: Path
) -> None:
    before = git_commit_count(template_vault)

    errored, body = _call("vault_health", {**OKF_REPAIR, "principal_kind": "robot"})

    assert errored
    assert body["error"]["code"] == "INVALID_ARGUMENT"
    assert "robot" in body["error"]["message"]
    assert git_commit_count(template_vault) == before


def test_a_worktree_restore_over_mcp_makes_no_commit(
    vault_config: Path, template_vault: Path
) -> None:
    before = git_commit_count(template_vault)
    (template_vault / "SCHEMA.md").write_text("dirty\n", encoding="utf-8")

    errored, body = _call(
        "vault_health", {"action": "repair", "mode": "apply", "all_tracked": True, **AGENT}
    )

    assert not errored, body
    assert git_commit_count(template_vault) == before


def _create(tmp_path: Path, name: str, **extra: Any) -> tuple[bool, dict[str, Any], Path]:
    path = tmp_path / name
    errored, body = _call(
        "vault", {"action": "create", "name": name, "path": str(path), "topic": TOPIC, **extra}
    )
    return errored, body, path


def _every_commit_trailers(vault: Path) -> list[list[str]]:
    shas = run_git(vault, "rev-list", "HEAD").split()
    return [_trailers(vault, sha) for sha in shas]


def test_creating_a_vault_without_a_declaration_records_a_vault_init_by_the_owner_through_mcp(
    isolated_home: Path, tmp_path: Path
) -> None:
    errored, body, vault = _create(tmp_path, "kb-undeclared")

    assert not errored, body
    commits = _every_commit_trailers(vault)
    assert commits
    assert commits == [_block("human", "owner", "mcp", "vault-init")] * len(commits)


def test_creating_a_vault_with_a_declared_agent_records_that_agent(
    isolated_home: Path, tmp_path: Path
) -> None:
    errored, body, vault = _create(tmp_path, "kb-declared", **AGENT)

    assert not errored, body
    assert _every_commit_trailers(vault) == [_block("agent", "worker-1", "mcp", "vault-init")]


def test_creating_a_vault_with_an_invalid_declaration_is_refused_and_creates_nothing(
    isolated_home: Path, tmp_path: Path
) -> None:
    errored, body, vault = _create(tmp_path, "kb-invalid", principal_kind="robot")

    assert errored
    assert body["error"]["code"] == "INVALID_ARGUMENT"
    assert "robot" in body["error"]["message"]
    assert not vault.exists()
    shutil.rmtree(vault, ignore_errors=True)
