"""Which goals are pre-canary: ``pre_canary_rows`` and the command that prints it.

A goal is pre-canary when every key it must cite was first stored by the cut commit or one of
its ancestors. The rows are computed by hand here from a real repository: keys added before,
at and after the cut, on a side branch, and under a renamed name.
"""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

from knotica.core.goals.pre_canary import NotOnHistory, pre_canary_rows
from knotica.core.goals.record import (
    CheckState,
    Current,
    Goal,
    GoalsRecord,
    NeverClosed,
    parse_citation_key,
    parse_goal_id,
    parse_goal_text,
    render_goals,
)
from knotica.core.vcs import VaultVcs
from support.vault import git_head_sha, run_git

TOPIC = "memory-core"
SOURCES = f"sources/{TOPIC}"
SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "goals_pre_canary.py"
GOALS = {
    "g-001": ["early2020a", "atcut2022c"],
    "g-002": ["side2021b"],
    "g-003": ["early2020a", "late2024e"],
    "g-004": ["renamed2023d"],
}
EXPECTED = {"g-001": True, "g-002": True, "g-003": False, "g-004": False}


@dataclass(frozen=True)
class History:
    repo: Path
    cut: str
    first: dict[str, str]


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    run_git(repo, "init", "-q", "-b", "main")
    run_git(repo, "config", "user.name", "Tester")
    run_git(repo, "config", "user.email", "tester@example.invalid")
    return repo


def _commit(repo: Path, name: str, content: str = "text\n") -> str:
    target = repo / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    run_git(repo, "add", "--", name)
    run_git(repo, "commit", "-q", "-m", f"add {name}")
    return git_head_sha(repo)


@pytest.fixture
def history(tmp_path: Path) -> History:
    repo = _repo(tmp_path)
    before = _commit(repo, f"{SOURCES}/early2020a.md")
    run_git(repo, "checkout", "-q", "-b", "side")
    side = _commit(repo, f"{SOURCES}/side2021b.md")
    run_git(repo, "checkout", "-q", "main")
    run_git(repo, "merge", "-q", "--no-ff", "-m", "merge side", "side")
    cut = _commit(repo, f"{SOURCES}/atcut2022c.md")
    run_git(repo, "mv", f"{SOURCES}/early2020a.md", f"{SOURCES}/renamed2023d.md")
    run_git(repo, "commit", "-q", "-m", "rename a source")
    renamed = git_head_sha(repo)
    after = _commit(repo, f"{SOURCES}/late2024e.md")
    first = {
        "early2020a": before,
        "side2021b": side,
        "atcut2022c": cut,
        "renamed2023d": renamed,
        "late2024e": after,
    }
    return History(repo, cut, first)


def _footprint(repo: Path) -> tuple[str, str, str, dict[str, bytes]]:
    files = {
        str(path.relative_to(repo)): path.read_bytes()
        for path in sorted(repo.rglob("*"))
        if path.is_file() and ".git" not in path.relative_to(repo).parts
    }
    return (
        run_git(repo, "for-each-ref"),
        run_git(repo, "rev-parse", "HEAD"),
        run_git(repo, "status", "--porcelain", "--ignored"),
        files,
    )


# --- the rows -----------------------------------------------------------------------------


def test_each_keys_first_commit_is_the_one_that_added_that_exact_name(history: History) -> None:
    rows = pre_canary_rows(VaultVcs(history.repo), TOPIC, history.cut, GOALS)

    assert {key: origin.commit for key, origin in rows.origins.items() if origin} == history.first


def test_a_goal_is_pre_canary_when_every_key_was_first_stored_by_the_cut_or_before(
    history: History,
) -> None:
    rows = pre_canary_rows(VaultVcs(history.repo), TOPIC, history.cut, GOALS)

    assert rows.pre_canary == EXPECTED


def test_a_key_stored_on_a_merged_side_branch_before_the_cut_counts(history: History) -> None:
    rows = pre_canary_rows(VaultVcs(history.repo), TOPIC, history.cut, {"g-002": ["side2021b"]})

    assert rows.pre_canary == {"g-002": True}


def test_a_renamed_source_is_first_stored_by_the_rename_and_so_counts_after_the_cut(
    history: History,
) -> None:
    rows = pre_canary_rows(VaultVcs(history.repo), TOPIC, history.cut, {"g-004": ["renamed2023d"]})

    origin = rows.origins["renamed2023d"]
    assert origin is not None and origin.commit == history.first["renamed2023d"]
    assert rows.pre_canary == {"g-004": False}


def test_a_key_never_stored_has_no_origin_and_its_goal_is_not_pre_canary(history: History) -> None:
    rows = pre_canary_rows(VaultVcs(history.repo), TOPIC, history.cut, {"g-009": ["never2020z"]})

    assert rows.origins == {"never2020z": None}
    assert rows.pre_canary == {"g-009": False}


def test_a_key_that_differs_in_letter_case_from_the_stored_name_is_not_found(
    history: History,
) -> None:
    rows = pre_canary_rows(VaultVcs(history.repo), TOPIC, history.cut, {"g-005": ["Early2020A"]})

    assert rows.origins == {"Early2020A": None}
    assert rows.pre_canary == {"g-005": False}


def test_a_goal_that_cites_nothing_is_not_pre_canary(history: History) -> None:
    rows = pre_canary_rows(VaultVcs(history.repo), TOPIC, history.cut, {"g-006": []})

    assert rows.pre_canary == {"g-006": False}


def test_a_key_stored_under_another_topic_is_not_found(history: History) -> None:
    _commit(history.repo, "sources/other-topic/elsewhere2020q.md")

    rows = pre_canary_rows(
        VaultVcs(history.repo), TOPIC, history.cut, {"g-007": ["elsewhere2020q"]}
    )

    assert rows.origins == {"elsewhere2020q": None}


def test_the_origin_carries_the_date_of_the_commit_that_stored_the_key(history: History) -> None:
    rows = pre_canary_rows(VaultVcs(history.repo), TOPIC, history.cut, {"g-002": ["side2021b"]})
    origin = rows.origins["side2021b"]

    committed_on = run_git(history.repo, "log", "-1", "--format=%cs", history.first["side2021b"])
    assert origin is not None and origin.date == committed_on.strip()


def test_a_cut_at_the_first_commit_leaves_every_later_key_after_it(history: History) -> None:
    rows = pre_canary_rows(
        VaultVcs(history.repo),
        TOPIC,
        history.first["early2020a"],
        GOALS,
    )

    assert rows.pre_canary == {"g-001": False, "g-002": False, "g-003": False, "g-004": False}


def test_a_cut_at_the_latest_commit_makes_every_found_goal_pre_canary(history: History) -> None:
    rows = pre_canary_rows(VaultVcs(history.repo), TOPIC, history.first["late2024e"], GOALS)

    assert rows.pre_canary == {"g-001": True, "g-002": True, "g-003": True, "g-004": True}


def test_an_abbreviated_cut_is_answered_with_the_full_commit_id(history: History) -> None:
    rows = pre_canary_rows(VaultVcs(history.repo), TOPIC, history.cut[:10], GOALS)

    assert rows.cut == history.cut
    assert rows.pre_canary == EXPECTED


@pytest.mark.parametrize("cut", ["0" * 40, "--output=elsewhere", "main", "HEAD~1", "", "abc"])
def test_a_cut_that_is_not_a_commit_id_of_the_default_branchs_history_is_refused(
    history: History, cut: str
) -> None:
    with pytest.raises(NotOnHistory):
        pre_canary_rows(VaultVcs(history.repo), TOPIC, cut, GOALS)


def test_a_commit_of_a_branch_never_merged_is_not_on_the_default_branchs_history(
    history: History,
) -> None:
    run_git(history.repo, "checkout", "-q", "-b", "stray")
    stray = _commit(history.repo, f"{SOURCES}/stray2025f.md")
    run_git(history.repo, "checkout", "-q", "main")

    with pytest.raises(NotOnHistory):
        pre_canary_rows(VaultVcs(history.repo), TOPIC, stray, GOALS)


def test_the_computation_leaves_every_ref_and_file_as_it_was(history: History) -> None:
    before = _footprint(history.repo)

    pre_canary_rows(VaultVcs(history.repo), TOPIC, history.cut, GOALS)

    assert _footprint(history.repo) == before


# --- the command --------------------------------------------------------------------------


def _run(history: History, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--vault-path",
            str(history.repo),
            "--topic",
            TOPIC,
            "--cut",
            history.cut,
            *arguments,
        ],
        capture_output=True,
        text=True,
        check=False,
    )


def _goal_arguments(goals: dict[str, list[str]]) -> list[str]:
    return [
        part
        for goal_id, keys in goals.items()
        for part in ("--goal", f"{goal_id}={','.join(keys)}")
    ]


def test_the_json_is_one_object_with_the_cut_each_keys_first_commit_and_each_goals_membership(
    history: History,
) -> None:
    result = _run(history, "--json", *_goal_arguments(GOALS))

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {
        "cut": history.cut,
        "keys": history.first,
        "goals": EXPECTED,
    }


def test_a_key_never_stored_prints_null_in_the_json(history: History) -> None:
    result = _run(history, "--json", "--goal", "g-009=never2020z")

    assert json.loads(result.stdout)["keys"] == {"never2020z": None}


def test_with_no_goal_given_the_goals_are_read_from_the_topics_record_on_the_default_branch(
    history: History,
) -> None:
    goals = tuple(
        Goal(
            id=parse_goal_id(goal_id),
            question=parse_goal_text(f"What does the source number {number} say about it?"),
            must_cite=tuple(parse_citation_key(key) for key in keys),
            sibling=parse_goal_text(f"Which claims does source number {number} make about it?"),
            life=Current(),
            check=CheckState(0, 0, None, NeverClosed()),
        )
        for number, (goal_id, keys) in enumerate(GOALS.items(), start=1)
    )
    record = GoalsRecord(schema_version=1, next_id=5, goals=goals)
    _commit(history.repo, f"{TOPIC}/.knotica/goals.json", render_goals(record))

    result = _run(history, "--json")

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["goals"] == EXPECTED


def test_with_no_goal_given_and_no_record_the_command_says_so_and_prints_no_table(
    history: History,
) -> None:
    result = _run(history, "--json")

    assert result.returncode == 2
    assert result.stdout == ""
    assert "goals" in result.stderr


def test_a_cut_not_on_the_default_branch_exits_with_status_2_and_names_the_cut(
    history: History,
) -> None:
    command = [sys.executable, str(SCRIPT), "--vault-path", str(history.repo), "--topic", TOPIC]
    result = subprocess.run(
        [*command, "--cut", "0" * 40, "--goal", "g-001=early2020a"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 2
    assert "0" * 40 in result.stderr


@pytest.mark.parametrize("goal", ["g-001", "=early2020a", "g-001=", "g-001=a,,b"])
def test_a_goal_argument_that_is_not_an_id_and_keys_is_refused(history: History, goal: str) -> None:
    result = _run(history, "--goal", goal)

    assert result.returncode == 2


def test_the_table_lists_each_key_with_its_commit_and_date_and_each_goal_with_its_membership(
    history: History,
) -> None:
    result = _run(history, *_goal_arguments(GOALS))

    assert result.returncode == 0, result.stderr
    assert history.first["side2021b"] in result.stdout
    assert "side2021b" in result.stdout
    assert run_git(history.repo, "log", "-1", "--format=%cs", history.cut).strip() in result.stdout
    assert "g-003" in result.stdout


def test_the_command_leaves_every_ref_and_file_of_the_vault_as_it_was(history: History) -> None:
    before = _footprint(history.repo)

    _run(history, "--json", *_goal_arguments(GOALS))
    _run(history, *_goal_arguments(GOALS))

    assert _footprint(history.repo) == before


def test_the_command_runs_without_any_model_credential(
    history: History, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)

    result = _run(history, "--json", *_goal_arguments(GOALS))

    assert json.loads(result.stdout)["goals"] == EXPECTED


@pytest.mark.parametrize(
    "module",
    ["core/goals/source_names.py", "core/goals/pre_canary.py", "../../scripts/goals_pre_canary.py"],
)
def test_no_part_of_the_command_names_a_folder_of_the_canary(module: str) -> None:
    source = (Path(__file__).resolve().parent.parent / "src" / "knotica" / module).read_text()

    assert ".knotica/canary" not in source and "canary/" not in source
