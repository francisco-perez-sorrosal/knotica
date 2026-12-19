"""Acceptance: the incident, replayed on a scratch vault, named and repaired with one confirm.

After an attributed, pushed history, the daemon of this build does nothing on topics nobody
switched on. Sixteen unpushed commits with no trailer block then raise ``instrument_changed``
on the first topic and ``unattended_commits`` on both; the preview answers ``undo``; an
agent's apply is refused; a person's apply moves the default branch back to the upstream's
commit, keeps a verified bundle, makes no commit and leaves the upstream as it was. With a
person's page above them the preview answers ``revert``, and the apply switches the topic
off, reverts forward and restores the band as the person's acts. The repair never touches an
attended commit, a remote, the configuration, a canary file or another vault.
"""

from __future__ import annotations

import hashlib
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from drivers.control_center import Configured, error_code, footprint, write_config
from drivers.entry_points import TOPIC, Declaration, McpClient, _data
from drivers.incident_replay import (
    LOOP_STATE,
    PROMOTED_PROMPT,
    SECOND,
    UNATTENDED_COUNT,
    Incident,
    attributed_history,
    bare_refs,
    sixteen_unattended_commits,
    tracked_tree,
    working_tree_matches_head,
)
from drivers.scripted_models import ScriptedModels
from drivers.unattended import (
    AN_AGENT,
    PERSON,
    action_kinds,
    apply_over_mcp,
    applied,
    band_restoring_fails,
    bundles_written_corrupt,
    daemon_cycles,
    files_opened_under,
    json_at_head,
    left_kinds,
    person_only_writers_called_as,
    plan,
    preview_from_cli,
    preview_over_mcp,
    rows_of,
    switched,
)
from drivers.vault_history import every_commit, principal, principal_trailers
from drivers.vault_states import new_vault
from support.vault import run_git

ALL_KINDS = [Declaration("human", "owner"), *[Declaration(k, f"{k}-acceptance") for k in ("agent", "gate", "policy")]]  # fmt: skip


@pytest.fixture
def models(vault_config: Path) -> ScriptedModels:
    return ScriptedModels({})


@pytest.fixture
def bystander(vault_config: Path, template_vault: Path, vault_seed: Path, tmp_path: Path) -> Path:
    """A second configured vault, not the default, that nothing may change."""
    other = new_vault(vault_seed, tmp_path, "bystander")
    write_config(
        vault_config, [Configured("main", template_vault), Configured("bystander", other)], "main"
    )
    return other


@pytest.fixture
def history(
    models: ScriptedModels, template_vault: Path, tmp_path: Path, bystander: Path
) -> Incident:
    return attributed_history(models, template_vault, tmp_path)


@pytest.fixture
def incident(history: Incident) -> Incident:
    sixteen_unattended_commits(history)
    return history


def replayed_under_a_persons_page(history: Incident) -> Incident:
    """A person switches the first topic on (pushed), the sixteen commits follow, and a
    person writes a page above them.

    Called first by each scenario rather than as a fixture: the switch is a surface this
    step adds, so a missing one fails the scenario instead of erroring its setup.
    """
    switched(TOPIC, "on", "main")
    run_git(history.vault, "push", "-q")
    pushed = replace(history, pushed_head=run_git(history.vault, "rev-parse", "HEAD").strip())
    sixteen_unattended_commits(pushed)
    written = McpClient().write_page(TOPIC, "a-persons-page", "a person writes after", PERSON)
    assert not written.is_error, written.payload
    return pushed


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# Prevention: nobody switched either topic on
# ---------------------------------------------------------------------------


def test_the_daemon_of_this_build_does_nothing_on_either_topic_over_three_cycles(
    history: Incident,
) -> None:
    before = footprint(history.vault)

    ran = daemon_cycles(3, fake_tick=False)

    assert ran.ticks == [] and ran.model_requests == 0
    assert footprint(history.vault) == before


# ---------------------------------------------------------------------------
# Detection
# ---------------------------------------------------------------------------


def test_the_replayed_incident_raises_instrument_changed_once_and_counts_the_unattended_commits(
    incident: Incident,
) -> None:
    assert {t: r["count"] for t, r in rows_of("instrument_changed").items()} == {TOPIC: 1}
    assert {t: r["count"] for t, r in rows_of("unattended_commits").items()} == UNATTENDED_COUNT


# ---------------------------------------------------------------------------
# The undo
# ---------------------------------------------------------------------------


def test_the_preview_answers_undo_with_the_sixteen_commits_all_flagged_and_no_switch_or_restore(
    incident: Incident,
) -> None:
    answer = plan("main")

    assert answer["scenario"] == "undo"
    assert len(answer["commits"]) == 16
    assert all(commit["flagged"] for commit in answer["commits"]), answer["commits"]
    assert action_kinds(answer) == ["bundle", "move_branch"]


def test_the_command_prints_the_same_plan_as_one_json_object(incident: Incident) -> None:
    import json

    run = preview_from_cli("main", "--json")

    assert run.exit_code == 0, run.stderr
    printed = json.loads(run.stdout)
    assert (printed["scenario"], printed["plan_id"]) == ("undo", plan("main")["plan_id"])


def test_an_apply_declaring_agent_is_refused_and_changes_nothing(incident: Incident) -> None:
    plan_id = plan("main")["plan_id"]
    before = footprint(incident.vault)

    result = apply_over_mcp("main", plan_id, AN_AGENT)

    assert error_code(result) == "ACCESS_DENIED", result.payload
    assert footprint(incident.vault) == before


def test_a_persons_apply_returns_the_branch_to_the_upstreams_commit_and_makes_no_commit(
    incident: Incident,
) -> None:
    commits_before = every_commit(incident.vault)

    applied("main", plan("main")["plan_id"])

    assert run_git(incident.vault, "rev-parse", "HEAD").strip() == incident.pushed_head
    assert working_tree_matches_head(incident.vault)
    assert tracked_tree(incident.vault, "HEAD") == tracked_tree(
        incident.vault, f"origin/{incident.branch}"
    )
    assert every_commit(incident.vault) <= commits_before


def test_the_undo_keeps_a_bundle_that_verifies_and_restores_the_old_head(
    incident: Incident,
) -> None:
    old_head = run_git(incident.vault, "rev-parse", "HEAD").strip()

    done = applied("main", plan("main")["plan_id"])

    bundle = incident.vault / done["bundle"]
    assert ".git" in Path(done["bundle"]).parts, done["bundle"]
    run_git(incident.vault, "bundle", "verify", "-q", str(bundle))
    heads = run_git(incident.vault, "bundle", "list-heads", str(bundle))
    assert old_head in heads, heads
    run_git(incident.vault, "fetch", "-q", str(bundle), f"{old_head}:refs/heads/recovered")
    assert (
        run_git(incident.vault, "rev-list", "--count", f"{incident.pushed_head}..recovered").strip()
        == "16"
    )


def test_the_undo_leaves_the_upstream_the_configuration_and_the_other_vault_as_they_were(
    incident: Incident, vault_config: Path, bystander: Path
) -> None:
    before = (bare_refs(incident.upstream), digest(vault_config), footprint(bystander))

    with files_opened_under("canary") as opened:
        applied("main", plan("main")["plan_id"])

    assert (bare_refs(incident.upstream), digest(vault_config), footprint(bystander)) == before
    assert opened == []


def test_after_the_undo_both_signals_clear(incident: Incident) -> None:
    applied("main", plan("main")["plan_id"])

    assert (rows_of("instrument_changed"), rows_of("unattended_commits")) == ({}, {})


# ---------------------------------------------------------------------------
# The revert, with a person's page above the unattended commits
# ---------------------------------------------------------------------------


def test_with_a_persons_commit_above_them_the_preview_answers_revert(
    history: Incident,
) -> None:
    replayed_under_a_persons_page(history)

    answer = plan("main")

    assert answer["scenario"] == "revert"
    assert action_kinds(answer) == ["switch_off", "revert", "restore_band"]


def test_the_revert_apply_makes_three_commits_recorded_human_in_order(
    history: Incident,
) -> None:
    vault = replayed_under_a_persons_page(history).vault
    before = run_git(vault, "rev-parse", "HEAD").strip()

    applied("main", plan("main")["plan_id"])

    made = run_git(vault, "rev-list", "--reverse", f"{before}..HEAD").split()
    assert [principal_trailers(vault, sha) for sha in made] == [
        principal("human", "owner", "mcp", operation)
        for operation in ("autonomy", "unattended-revert", "band-adopt")
    ]


def test_the_revert_undoes_the_unattended_content_and_keeps_the_persons_page(
    history: Incident,
) -> None:
    vault = replayed_under_a_persons_page(history).vault

    applied("main", plan("main")["plan_id"])

    assert not (vault / PROMOTED_PROMPT).exists()
    assert (vault / TOPIC / "a-persons-page.md").exists()
    assert json_at_head(vault, f"{TOPIC}/.knotica/autonomy.json") == {
        "schema_version": 1,
        "state": "off",
    }


def test_the_band_and_its_ten_run_mean_return_from_the_reference_measurements(
    history: Incident,
) -> None:
    replay = replayed_under_a_persons_page(history)
    reference = replay.reference_loop_state

    applied("main", plan("main")["plan_id"])

    restored = json_at_head(replay.vault, LOOP_STATE) or {}
    kept = ("baseline_runs", "baseline_scalar", "baseline_measurements")
    assert {k: restored.get(k) for k in kept} == {k: reference.get(k) for k in kept}
    assert restored["band"]["measurement_ids"] == reference["band"]["measurement_ids"]
    assert (rows_of("instrument_changed"), rows_of("unattended_commits")) == ({}, {})


def test_a_failure_at_the_band_restore_keeps_the_two_commits_made_and_a_new_preview_answers_restore(
    history: Incident,
) -> None:
    vault = replayed_under_a_persons_page(history).vault
    before = run_git(vault, "rev-parse", "HEAD").strip()

    with band_restoring_fails():
        result = apply_over_mcp("main", plan("main")["plan_id"], PERSON)

    done = _data(result.payload).get("done", [])
    assert [action["kind"] for action in done] == ["switch_off", "revert"], result.payload
    assert len(run_git(vault, "rev-list", f"{before}..HEAD").split()) == 2
    assert plan("main")["scenario"] == "restore"


# ---------------------------------------------------------------------------
# The confirm is bound to the plan that was shown
# ---------------------------------------------------------------------------


def test_an_apply_whose_plan_the_vault_no_longer_gives_is_refused_and_changes_nothing(
    incident: Incident,
) -> None:
    stale = plan("main")["plan_id"]
    McpClient().write_page(TOPIC, "made-after-the-preview", "after", PERSON)
    before = footprint(incident.vault)

    result = apply_over_mcp("main", stale, PERSON)

    assert error_code(result) == "INVALID_ARGUMENT", result.payload
    assert footprint(incident.vault) == before


def test_an_apply_whose_bundle_does_not_verify_moves_nothing(incident: Incident) -> None:
    head = run_git(incident.vault, "rev-parse", "HEAD").strip()

    with bundles_written_corrupt():
        apply_over_mcp("main", plan("main")["plan_id"], PERSON)

    assert run_git(incident.vault, "rev-parse", "HEAD").strip() == head


@pytest.mark.parametrize("declaration", ALL_KINDS, ids=lambda d: d.kind)
def test_the_preview_answers_every_principal_kind_and_writes_nothing(
    declaration: Declaration, incident: Incident
) -> None:
    before = footprint(incident.vault)

    result = preview_over_mcp("main", declaration)

    assert not result.is_error and _data(result.payload)["scenario"] == "undo", result.payload
    assert footprint(incident.vault) == before


def test_a_second_apply_with_the_same_plan_changes_nothing(incident: Incident) -> None:
    plan_id = plan("main")["plan_id"]
    applied("main", plan_id)
    before = footprint(incident.vault)

    apply_over_mcp("main", plan_id, PERSON)

    assert footprint(incident.vault) == before


def test_the_branch_move_and_the_reverts_writer_refuse_an_agent_below_every_entry_point(
    incident: Incident,
) -> None:
    before = footprint(incident.vault)

    answered = person_only_writers_called_as(AN_AGENT, incident.vault)

    assert (answered["move_branch"], answered["revert"]) == ("ACCESS_DENIED", "ACCESS_DENIED")
    assert footprint(incident.vault) == before


# ---------------------------------------------------------------------------
# The table's edges
# ---------------------------------------------------------------------------


def test_uncommitted_changes_to_a_tracked_file_block_the_plan_and_name_the_repair(
    incident: Incident,
) -> None:
    (incident.vault / "log.md").write_text("changed by hand\n", encoding="utf-8")

    answer = plan("main")

    assert (answer["scenario"], answer["actions"]) == ("blocked_dirty", [])
    assert "knotica tend doctor repair" in str(answer["left"]), answer["left"]


def test_a_runner_alive_on_a_topic_switched_off_blocks_the_plan(incident: Incident) -> None:
    from drivers.attention_states import runner_alive

    runner_alive(incident.vault, SECOND)

    answer = plan("main")

    assert (answer["scenario"], answer["actions"]) == ("blocked_runner", [])


def test_a_changed_golden_set_is_only_ever_left_for_the_persons_own_freeze(
    incident: Incident,
) -> None:
    golden = incident.vault / TOPIC / ".knotica" / "datasets" / "golden.jsonl"
    golden.write_text(golden.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    run_git(incident.vault, "commit", "-q", "-am", "an unattended change to the golden set")

    answer = plan("main")

    assert (TOPIC, "golden_set") in left_kinds(answer)
    assert all("golden" not in str(action) for action in answer["actions"]), answer["actions"]


def test_a_reverted_path_a_person_changed_afterwards_is_kept_and_left_under_paths(
    history: Incident,
) -> None:
    vault = replayed_under_a_persons_page(history).vault
    (vault / PROMOTED_PROMPT).write_text(
        "A person rewrote the promoted prompt.\n", encoding="utf-8"
    )
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-q", "-m", "a person's prompt\n\n" + "\n".join(f"{k}: {v}" for k, v in principal("human", "owner", "cli", "write-page")))  # fmt: skip

    answer = plan("main")
    applied("main", answer["plan_id"])

    assert (TOPIC, "paths") in left_kinds(answer)
    assert (vault / PROMOTED_PROMPT).read_text(encoding="utf-8").startswith("A person rewrote")


def test_no_attended_commit_is_removed_or_reverted_by_either_repair(
    history: Incident,
) -> None:
    vault = replayed_under_a_persons_page(history).vault
    attended = _attended_commits(vault)

    applied("main", plan("main")["plan_id"])

    reachable = set(run_git(vault, "rev-list", "HEAD").split())
    assert attended <= reachable
    assert (vault / TOPIC / "a-persons-page.md").exists()


def _attended_commits(vault: Path) -> set[str]:
    found: set[str] = set()
    for sha in run_git(vault, "rev-list", "HEAD").split():
        trailers: dict[str, Any] = dict(principal_trailers(vault, sha))
        if trailers.get("Knotica-Surface") not in (None, "loop"):
            found.add(sha)
    return found
