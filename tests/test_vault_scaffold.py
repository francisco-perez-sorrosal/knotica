"""Behavioral tests for ``knotica.core.vault_scaffold`` -- the shared scaffolder.

``scaffold_vault`` is the console-free extraction backing both ``knotica init``
and ``vault action=create``: copy the packaged template, optionally seed a
topic, git-bootstrap the result. These tests exercise it directly (no CLI
subprocess, no MCP dispatch) against disposable ``tmp_path`` targets.
"""

import json
from pathlib import Path

import pytest

from knotica.core import format_level, vault_layout
from knotica.core.errors import ErrorCode, KnoticaError
from support import bound as vault_scaffold
from support.vault import git_commit_count, git_head_sha, git_status_porcelain, run_git

FLOOR = ".knotica/format.json"


def _vault_inventory(vault: Path) -> set[str]:
    """Every file under ``vault`` (relative), excluding git's own ``.git`` tree."""
    files: set[str] = set()
    for p in vault.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(vault)
        if rel.parts and rel.parts[0] == ".git":
            continue
        files.add(str(rel))
    return files


def test_reserved_topic_names_is_the_same_object_as_vault_layouts_set() -> None:
    assert vault_scaffold.RESERVED_TOPIC_NAMES is vault_layout.RESERVED_TOP_LEVEL_NAMES


def test_scaffolds_a_fresh_vault_with_template_git_and_commit(tmp_path: Path) -> None:
    vault = tmp_path / "vault"

    result = vault_scaffold.scaffold_vault(vault)

    assert result == vault_scaffold.ScaffoldResult(path=vault, created=True, committed=True)
    # A scaffolded vault is bare: constitution present, packaged demo topic stripped.
    inventory = _vault_inventory(vault)
    assert "SCHEMA.md" in inventory and ".knotica/prompts/query.md" in inventory
    assert not any(f.startswith("agentic-systems/") for f in inventory), "scaffold must be bare"
    assert not any(f.startswith("sources/agentic-systems/") for f in inventory)
    assert (vault / ".git").is_dir()
    assert (vault / "SCHEMA.md").is_file()
    assert git_commit_count(vault) >= 1
    assert git_status_porcelain(vault) == ""


def test_rescaffolding_an_initialized_vault_is_idempotent_and_does_not_clobber(
    tmp_path: Path,
) -> None:
    vault = tmp_path / "vault"
    vault_scaffold.scaffold_vault(vault)
    inventory_after_first = _vault_inventory(vault)

    result = vault_scaffold.scaffold_vault(vault)

    assert result.created is False
    assert result.committed is False
    assert _vault_inventory(vault) == inventory_after_first
    assert git_status_porcelain(vault) == ""


def test_non_empty_non_vault_directory_raises_invalid_argument(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "unrelated.txt").write_text("not a knotica vault", encoding="utf-8")

    with pytest.raises(KnoticaError) as exc:
        vault_scaffold.scaffold_vault(vault)

    assert exc.value.code is ErrorCode.INVALID_ARGUMENT


def test_reserved_topic_name_raises_reserved_name(tmp_path: Path) -> None:
    vault = tmp_path / "vault"

    with pytest.raises(KnoticaError) as exc:
        vault_scaffold.scaffold_vault(vault, topic="sources")

    assert exc.value.code is ErrorCode.RESERVED_NAME
    assert not vault.exists(), "a rejected topic must not leave a partially scaffolded vault"


def test_scaffold_with_a_topic_seeds_only_that_topic_and_stays_bare(tmp_path: Path) -> None:
    vault = tmp_path / "vault"

    vault_scaffold.scaffold_vault(vault, topic="decision-making")

    # The requested topic is seeded; the packaged demo topic is not.
    assert (vault / "decision-making" / "SCHEMA.md").is_file()
    assert not (vault / "agentic-systems").exists(), "no demo topic in any scaffolded vault"
    assert not (vault / "sources" / "agentic-systems").exists()
    # index.md / log.md carry no demo entries, but the constitution prose survives.
    index_text = (vault / "index.md").read_text(encoding="utf-8")
    log_text = (vault / "log.md").read_text(encoding="utf-8")
    assert "agentic-systems" not in index_text and "### " not in index_text
    assert "agentic-systems" not in log_text
    assert index_text.startswith("# Index")
    assert log_text.startswith("# Directory Update Log")


def test_a_vault_the_build_initializes_starts_at_the_builds_level_in_its_first_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(format_level, "FORMAT_LEVEL", 4)
    vault = tmp_path / "vault"

    vault_scaffold.scaffold_vault(vault)

    assert git_commit_count(vault) == 1
    assert json.loads(run_git(vault, "show", f"HEAD:{FLOOR}")) == {"writer_floor": 4}


@pytest.mark.parametrize(
    ("level", "refused"), [(1, True), (3, False), (7, False)]
)  # below, at and above the floor an existing vault records
def test_an_existing_vault_is_decided_against_its_floor_and_never_rewritten(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, level: int, refused: bool
) -> None:
    vault = tmp_path / "vault"
    vault_scaffold.scaffold_vault(vault)
    (vault / FLOOR).write_text('{"writer_floor": 3, "kept": true}', encoding="utf-8")
    run_git(vault, "add", FLOOR)
    run_git(vault, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "floor 3")
    monkeypatch.setattr(format_level, "FORMAT_LEVEL", level)
    head = git_head_sha(vault)

    if refused:
        with pytest.raises(KnoticaError) as refusal:
            vault_scaffold.scaffold_vault(vault)
        assert refusal.value.code is ErrorCode.WRITER_FLOOR
    else:
        assert vault_scaffold.scaffold_vault(vault).committed is False

    assert git_head_sha(vault) == head
    assert json.loads((vault / FLOOR).read_text(encoding="utf-8")) == {
        "writer_floor": 3,
        "kept": True,
    }


def test_a_vault_scaffolded_for_knowledge_still_commits_as_an_initialization(
    tmp_path: Path,
) -> None:
    vault = tmp_path / "vault"

    vault_scaffold.scaffold_vault(vault)

    message = run_git(vault, "log", "-1", "--format=%B")
    assert message.startswith("Initialize knotica vault")
    assert "Knotica-Operation: vault-init" in message
