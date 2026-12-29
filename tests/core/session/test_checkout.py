"""The three facts of a topic's checkout that a session's health and its end both decide from."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from knotica.core.session.checkout import CheckoutFacts, OffDefaultBranch, checkout_facts
from knotica.core.vcs import VaultVcs
from support.vault import run_git

TOPIC = "agentic-systems"
ANOTHER_TOPIC = "second-topic"
#: A page the template commits in the topic, to change and to delete.
TRACKED_PAGE = f"{TOPIC}/agent-memory.md"


@pytest.fixture
def vault(template_vault: Path) -> Path:
    return template_vault


def facts_of(vault: Path, topic: str = TOPIC) -> CheckoutFacts:
    return checkout_facts(VaultVcs(vault), topic)


def write(vault: Path, rel_path: str, text: str = "Not committed.\n") -> None:
    target = vault / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def stop_a_merge_on(vault: Path, rel_path: str) -> None:
    """A merge that stops on a conflict in ``rel_path``."""
    default = run_git(vault, "symbolic-ref", "--short", "HEAD").strip()
    run_git(vault, "checkout", "-q", "-b", "theirs")
    write(vault, rel_path, "Theirs.\n")
    run_git(vault, "commit", "-q", "-am", "theirs")
    run_git(vault, "checkout", "-q", default)
    write(vault, rel_path, "Ours.\n")
    run_git(vault, "commit", "-q", "-am", "ours")
    stopped = subprocess.run(
        ["git", "-C", str(vault), "merge", "-q", "theirs"], capture_output=True, check=False
    )
    assert stopped.returncode != 0, "the merge was meant to stop on its conflict"


# ---------------------------------------------------------------------------
# The branch
# ---------------------------------------------------------------------------


def test_a_clean_checkout_on_the_default_branch_shows_no_fact(vault: Path) -> None:
    assert facts_of(vault) == CheckoutFacts(
        off_default=None, merge_in_progress=False, unmerged_paths=(), topic_changes=()
    )


def test_a_checkout_on_another_branch_names_it(vault: Path) -> None:
    run_git(vault, "checkout", "-q", "-b", "elsewhere")

    assert facts_of(vault).off_default == OffDefaultBranch("elsewhere")


def test_a_detached_checkout_is_off_the_default_branch_and_names_none(vault: Path) -> None:
    run_git(vault, "checkout", "-q", "--detach")

    assert facts_of(vault).off_default == OffDefaultBranch(None)


# ---------------------------------------------------------------------------
# The merge
# ---------------------------------------------------------------------------


def test_a_merge_stopped_on_a_conflict_shows_itself_and_the_unmerged_file(vault: Path) -> None:
    stop_a_merge_on(vault, "SCHEMA.md")

    facts = facts_of(vault)

    assert facts.merge_in_progress is True
    assert facts.unmerged_paths == ("SCHEMA.md",)
    # The conflict lies outside the topic, so it is no change of the topic.
    assert facts.topic_changes == ()


def test_a_conflict_in_a_page_of_the_topic_is_also_a_change_of_the_topic(vault: Path) -> None:
    stop_a_merge_on(vault, TRACKED_PAGE)

    facts = facts_of(vault)

    assert facts.unmerged_paths == (TRACKED_PAGE,)
    assert facts.topic_changes == (TRACKED_PAGE,)


# ---------------------------------------------------------------------------
# The topic's files
# ---------------------------------------------------------------------------


def test_a_changed_file_of_the_topic_shows(vault: Path) -> None:
    write(vault, TRACKED_PAGE, "Changed.\n")

    assert facts_of(vault).topic_changes == (TRACKED_PAGE,)


def test_a_deleted_file_of_the_topic_shows(vault: Path) -> None:
    (vault / TRACKED_PAGE).unlink()

    assert facts_of(vault).topic_changes == (TRACKED_PAGE,)


def test_a_new_file_of_the_topic_that_git_does_not_ignore_shows(vault: Path) -> None:
    write(vault, f"{TOPIC}/a-page-in-progress.md")

    assert facts_of(vault).topic_changes == (f"{TOPIC}/a-page-in-progress.md",)


def test_a_change_staged_but_not_committed_shows(vault: Path) -> None:
    write(vault, f"{TOPIC}/staged.md")
    run_git(vault, "add", f"{TOPIC}/staged.md")

    assert facts_of(vault).topic_changes == (f"{TOPIC}/staged.md",)


def test_a_change_of_another_topic_does_not_show(vault: Path) -> None:
    write(vault, f"{ANOTHER_TOPIC}/first-page.md")
    write(vault, f"sources/{ANOTHER_TOPIC}/first-source.md")

    assert facts_of(vault).topic_changes == ()


def test_a_file_git_ignores_does_not_show(vault: Path) -> None:
    write(vault, f"{TOPIC}/.obsidian/workspace.json", "{}\n")

    assert facts_of(vault).topic_changes == ()


def test_a_file_of_the_topics_sources_shows(vault: Path) -> None:
    write(vault, f"sources/{TOPIC}/a-new-source.md")

    assert facts_of(vault).topic_changes == (f"sources/{TOPIC}/a-new-source.md",)


def test_a_new_sources_folder_that_git_lists_as_one_directory_still_shows_for_its_topic(
    vault: Path,
) -> None:
    # Git collapses a wholly untracked folder to ``sources/second-topic``, which names no file.
    write(vault, f"sources/{ANOTHER_TOPIC}/first-source.md")

    assert facts_of(vault, ANOTHER_TOPIC).topic_changes == (f"sources/{ANOTHER_TOPIC}",)


def test_a_personal_note_filed_under_the_topic_does_not_show(vault: Path) -> None:
    write(vault, f"notes/{TOPIC}/a-thought.md")

    assert facts_of(vault).topic_changes == ()


def test_a_file_in_the_vault_root_does_not_show(vault: Path) -> None:
    write(vault, "scratch.md")

    assert facts_of(vault).topic_changes == ()


# ---------------------------------------------------------------------------
# The cost and the shape
# ---------------------------------------------------------------------------


def test_the_dirty_files_are_read_with_one_git_status(
    vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vcs = VaultVcs(vault)
    calls: list[list[str]] = []
    real_run = vcs._run

    def recording_run(arguments, **options):  # type: ignore[no-untyped-def]
        calls.append(list(arguments))
        return real_run(arguments, **options)

    monkeypatch.setattr(vcs, "_run", recording_run)

    checkout_facts(vcs, TOPIC)

    assert [call for call in calls if call[0] == "status"] == [["status", "--porcelain"]]


def test_the_facts_are_a_frozen_value(vault: Path) -> None:
    facts = facts_of(vault)

    with pytest.raises(AttributeError):
        facts.merge_in_progress = True  # type: ignore[misc]


def test_reading_the_facts_leaves_a_stale_index_file_as_it_was(vault: Path) -> None:
    """A read takes no lock of the index: the facts come from plumbing that never refreshes it."""
    page = vault / TRACKED_PAGE
    os.utime(page, (page.stat().st_atime, page.stat().st_mtime + 3600))
    index = vault / ".git" / "index"
    before = (index.read_bytes(), index.stat().st_mtime_ns)

    assert VaultVcs(vault).unmerged_paths() == []
    facts_of(vault)

    assert (index.read_bytes(), index.stat().st_mtime_ns) == before
