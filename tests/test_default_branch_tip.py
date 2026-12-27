"""The default branch's commits are read from the branch, whatever else carries its name.

Git looks a bare name up among the tags before the branches, so a tag named like the default
branch would be read in its place. Each read here is asked twice of one scratch vault, before
and after such a tag is put on the first commit, and must answer the same.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from knotica.core.autonomy import Acting, reads_on, refuse_if_switched_off
from knotica.core.branch_scoreboard import gather_branch_scoreboard
from knotica.core.config import ConfiguredVault
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.floors.replay import replay
from knotica.core.goals.pre_canary import pre_canary_rows
from knotica.core.last_activity import read_last_activity
from knotica.core.operation_classes import TransactionOperation, render_trailer_block
from knotica.core.operations.unattended_repair_read import read_facts
from knotica.core.overview_read import _read_vault_history
from knotica.core.principal import Principal
from knotica.core.prompt_diff import prompt_diff
from knotica.core.catalog.state import NoCatalog
from knotica.core.session.claim import claim
from knotica.core.session.end import end
from knotica.core.session.flight import counts_by_topic, in_flight_items
from knotica.core.session.work_item import Outcome
from knotica.core.status import _topic_autonomy
from knotica.core.touch_metric import read_touch_metric
from knotica.core.unattended_read import read_vault_history
from knotica.core.vcs import VaultVcs
from knotica.service.manager import _topics_of
from knotica.store import LocalFSStore
from support.vault import git_head_sha, run_git

TOPIC = "tides"
PAGE, SWITCH = f"{TOPIC}/page.md", f"{TOPIC}/.knotica/autonomy.json"
SOURCES = f"sources/{TOPIC}"
PROMPT = ".knotica/prompts/query.md"
REFUSED_WORK = f"work/refused/{TOPIC}/g-001.0a1b2c3d4e5f"
COMPILED = f"compile/{TOPIC}/0a1b2c3d4e5f"
PERSON = Principal("human", "owner", "cli")
LOOP = Principal("policy", "loop", "loop")
ON = '{"schema_version": 1, "state": "on"}\n'
OFF = '{"schema_version": 1, "state": "off"}\n'


def _commit(vault: Path, files: dict[str, str], subject: str) -> str:
    for name, content in files.items():
        path = vault / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    run_git(vault, "add", "-A")
    block = render_trailer_block(PERSON, TransactionOperation.WRITE_PAGE)
    run_git(vault, "commit", "-q", "-m", subject, "-m", block)
    return git_head_sha(vault)


def _new_vault(root: Path, branch: str = "main") -> Path:
    root.mkdir()
    run_git(root, "init", "-q", "-b", branch)
    run_git(root, "config", "user.name", "Tester")
    run_git(root, "config", "user.email", "tester@example.invalid")
    first = {
        "SCHEMA.md": "# Schema\n",
        f"{TOPIC}/SCHEMA.md": "# Schema\n",
        PAGE: "# Page\n",
        SWITCH: ON,
        PROMPT: "# Query\n",
        f"{SOURCES}/early2020a.md": "early\n",
    }
    _commit(root, first, "the first")
    return root


@pytest.fixture
def vault(tmp_path: Path) -> Path:
    """A vault whose default branch moved on from its first commit in all that is read of it."""
    root = _new_vault(tmp_path / "vault")
    run_git(root, "branch", "pushed")
    run_git(root, "branch", "-q", "--set-upstream-to=pushed", "main")
    for branch in (REFUSED_WORK, COMPILED):
        run_git(root, "checkout", "-q", "-b", branch)
        _commit(root, {f"{TOPIC}/{branch.partition('/')[0]}.md": "work\n"}, f"on {branch}")
        run_git(root, "checkout", "-q", "main")
        run_git(root, "merge", "-q", "--no-ff", "-m", "bring it in", branch)
    second = {
        PAGE: "# Page\n\nLonger.\n",
        SWITCH: OFF,
        PROMPT: "# Query\n\nCite.\n",
        f"{SOURCES}/late2024e.md": "late\n",
    }
    _commit(root, second, "the second")
    run_git(root, "branch", "side")
    return root


def _shadow(vault: Path, branch: str = "main") -> None:
    """Tag the first commit with the default branch's name."""
    first = run_git(vault, "rev-list", "--max-parents=0", "HEAD").strip()
    run_git(vault, "tag", branch, first)


def _rows_up_to_the_side(vcs: VaultVcs) -> object:
    cut = vcs.ref_sha("side")
    return pre_canary_rows(vcs, TOPIC, cut, {"g-001": ["late2024e"]})


def _is_refused(vcs: VaultVcs) -> bool:
    try:
        refuse_if_switched_off(vcs, Acting(LOOP, TOPIC))
    except KnoticaError:
        return True
    return False


def _store(vcs: VaultVcs) -> LocalFSStore:
    return LocalFSStore(vcs.root)


READS: dict[str, Callable[[VaultVcs], object]] = {
    "default tip": lambda vcs: vcs.default_tip(),
    "replay": lambda vcs: replay(vcs, TOPIC),
    "topic log": lambda vcs: vcs.topic_log([f"{TOPIC}/"], 10),
    "branch work": lambda vcs: vcs.branch_work("side"),
    "touch metric": read_touch_metric,
    "last activity": lambda vcs: read_last_activity(vcs, [TOPIC]),
    "unattended history": lambda vcs: read_vault_history(vcs, [TOPIC]),
    "repair's facts": lambda vcs: read_facts(_store(vcs), vcs.root).topics,
    "overview": lambda vcs: _read_vault_history(vcs.root, "scratch", [TOPIC], NoCatalog()),
    "switch": lambda vcs: reads_on(vcs, TOPIC),
    "switch at a merge": _is_refused,
    "switch in the status": lambda vcs: _topic_autonomy(vcs, TOPIC),
    "switches the service reads": lambda vcs: _topics_of(ConfiguredVault("v", vcs.root, None)),
    "work in flight": lambda vcs: counts_by_topic(vcs, [TOPIC]),
    "items in flight": lambda vcs: in_flight_items(vcs, TOPIC),
    "a claim's start": lambda vcs: claim(_store(vcs), vcs.root, TOPIC, "g-009", mode="dry-run"),
    "pre-canary rows": _rows_up_to_the_side,
    "prompt diff": lambda vcs: prompt_diff(_store(vcs), vcs.root, TOPIC, branch="side"),
    "scoreboard": lambda vcs: gather_branch_scoreboard(_store(vcs), vcs.root, TOPIC)["entries"],
}


@pytest.mark.parametrize("read", READS.values(), ids=READS.keys())
def test_a_tag_named_like_the_default_branch_changes_no_answer(
    vault: Path, read: Callable[[VaultVcs], object]
) -> None:
    vcs = VaultVcs(vault)
    of_the_branch = read(vcs)
    _shadow(vault)

    assert read(vcs) == of_the_branch


def test_a_tag_named_like_the_default_branch_guards_no_file_at_a_sessions_end(
    tmp_path: Path,
) -> None:
    vault = _new_vault(tmp_path / "vault")
    _commit(vault, {f"{TOPIC}/.knotica/loop-state.json": "{}\n"}, "the loop's state")
    held = claim(LocalFSStore(vault), vault, TOPIC, "g-009", mode="apply")
    _commit(Path(held["copy"]), {f"{TOPIC}/added.md": "added\n"}, "one page")

    def conditions_at_the_end() -> list[str]:
        answer = end(
            LocalFSStore(vault),
            vault,
            TOPIC,
            "Closed the item",
            "Done.\n",
            "g-009",
            Outcome.PUBLISH,
            mode="dry-run",
            clock=lambda: datetime(2026, 12, 16, 12, tzinfo=UTC),
            principal=PERSON,
        )
        return [found["condition"] for found in answer["unclean"]]

    of_the_branch = conditions_at_the_end()
    _shadow(vault)

    # Not compared whole: under such a tag git also names the checked-out branch otherwise.
    assert of_the_branch == []
    assert "merge_guarded_files" not in conditions_at_the_end()


def test_a_checked_out_default_that_a_tag_shadows_is_read_from_the_branch(tmp_path: Path) -> None:
    vault = _new_vault(tmp_path / "vault", branch="trunk")
    second = _commit(vault, {PAGE: "# Page\n\nLonger.\n"}, "the second")
    _shadow(vault, "trunk")

    assert VaultVcs(vault).default_ref() == "refs/heads/trunk"
    assert VaultVcs(vault).default_tip() == second


def test_a_default_whose_own_name_begins_like_a_ref_is_read_from_the_branch(
    tmp_path: Path,
) -> None:
    vault = _new_vault(tmp_path / "vault", branch="heads/trunk")

    assert VaultVcs(vault).default_ref() == "refs/heads/heads/trunk"
    assert VaultVcs(vault).default_tip() == git_head_sha(vault)


def test_a_shadowed_work_branch_taken_for_the_default_gives_no_permission(tmp_path: Path) -> None:
    work = f"loop/c/{TOPIC}/pass"
    vault = _new_vault(tmp_path / "vault", branch=work)
    _shadow(vault, work)

    with pytest.raises(KnoticaError) as refused:
        refuse_if_switched_off(VaultVcs(vault), Acting(LOOP, TOPIC))

    assert refused.value.code is ErrorCode.ACCESS_DENIED
