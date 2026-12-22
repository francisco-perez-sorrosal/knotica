"""Reading one vault at its default branch's newest commit, the way the catalog lists it.

``gather_vault`` answers what a vault's own committed state says and nothing of its working tree:
its charter, its topics and what describes each (the topic's charter, the index), the address of
its remote without a credential, and the commit all of it came from. A link is never followed, so a
charter or an index that is a link says nothing; a topic whose own charter cannot be used is listed
from the index alone. The worlds are scratch vaults made by the shared world's helpers.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from support.vault import run_git

from knotica.core.catalog.gather import gather_vault
from knotica.core.catalog.listing import (
    CharterCoverage,
    Chartered,
    ReadVault,
    Uncharted,
    coverage_text,
    folder_of,
)
from knotica.core.config import ConfiguredVault
from knotica.core.goals.record import Charter, UtcSecond, charter_path, render_charter
from knotica.core.vault_charter import CHARTER_PATH, VaultCharter, VaultKind
from knotica.core.vault_charter import render as render_vault_charter
from knotica.core.vcs import VaultVcs

from .worlds import OWNER, Topic, commit_all, knowledge_vault, tip_of

APPROVED_AT = UtcSecond("2026-12-02T09:00:00Z")
MARKER = "zzmarker-outside-the-vault"
ORIGIN = "https://tok3n@example.invalid/team/alpha.git"


def vault_charter(kind: VaultKind = VaultKind.SUBJECT, summary: str = "Rocks.") -> VaultCharter:
    return VaultCharter(
        schema_version=1,
        kind=kind,
        summary=summary,
        covers=("basalt", "gneiss"),
        leaves_out=("sonatas",),
        owner_words="I keep this vault by the harbour.",
        approved_at=APPROVED_AT,
        approved_by=OWNER,
    )


def topic_charter(
    summary: str = "Mammals and their kin.", leaves_out: tuple[str, ...] = ()
) -> Charter:
    return Charter(
        schema_version=1,
        summary=summary,
        covers=("whales", "bats"),
        leaves_out=leaves_out,
        owner_words="Only the warm-blooded.",
        approved_at=APPROVED_AT,
        approved_by=OWNER,
    )


def alpha(seed: Path, root: Path) -> Path:
    """t1 with a topic charter, t2 described by the index with two pages, t3 with nothing."""
    topics = {
        "t1": Topic(description="Mammals.", charter=topic_charter(leaves_out=("fish",))),
        "t2": Topic(
            description="Ice and what it leaves.",
            entries=(("glacier", "A river of ice."), ("moraine", "What it drops.")),
        ),
        "t3": Topic(),
    }
    return knowledge_vault(seed, root, "alpha", topics, charter=vault_charter(), origin=ORIGIN)


def entry_of(vault: Path, name: str = "alpha") -> ConfiguredVault:
    return ConfiguredVault(name, vault, None)


def gathered(vault: Path, name: str = "alpha") -> ReadVault:
    return gather_vault(entry_of(vault, name))


def topic_of(vault: ReadVault, name: str) -> Any:
    return next(topic for topic in vault.topics if topic.name == name)


def commit_link(vault: Path, relative: str, target: Path | str) -> None:
    """Replace ``relative`` with a symbolic link to ``target`` in one commit."""
    path = vault / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    os.symlink(target, path)
    commit_all(vault, f"a link at {relative}")


def outside(root: Path, name: str, text: str) -> Path:
    path = root / "elsewhere" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def everything_said(vault: ReadVault) -> str:
    return repr(vault) + "".join(coverage_text(topic) for topic in vault.topics)


# --- the criterion's vaults ------------------------------------------------------------------


def test_the_vault_is_listed_by_its_name_folder_commit_and_topics_in_name_order(
    vault_seed: Path, tmp_path: Path
) -> None:
    vault = alpha(vault_seed, tmp_path)

    read = gathered(vault)

    assert (read.name, read.folder, read.commit) == ("alpha", "alpha", tip_of(vault))
    assert [topic.name for topic in read.topics] == ["t1", "t2", "t3"]


def test_the_vault_charter_is_listed_without_the_owners_words(
    vault_seed: Path, tmp_path: Path
) -> None:
    read = gathered(alpha(vault_seed, tmp_path))

    assert read.charter == Chartered("subject", "Rocks.", ("basalt", "gneiss"), ("sonatas",))
    assert "harbour" not in everything_said(read)


@pytest.mark.parametrize("kind", list(VaultKind))
def test_the_vaults_kind_is_listed_as_its_word(
    vault_seed: Path, tmp_path: Path, kind: VaultKind
) -> None:
    vault = knowledge_vault(vault_seed, tmp_path, "alpha", charter=vault_charter(kind))

    charter = gathered(vault).charter

    assert isinstance(charter, Chartered) and charter.kind == kind.value


def test_a_topic_with_a_charter_is_listed_from_the_charter_and_the_index(
    vault_seed: Path, tmp_path: Path
) -> None:
    t1 = topic_of(gathered(alpha(vault_seed, tmp_path)), "t1")

    assert t1.charter_coverage == CharterCoverage("Mammals and their kin.", ("whales", "bats"))
    assert t1.index_line == "Mammals."
    assert t1.leaves_out == ("fish",)
    assert t1.folder == "t1"


def test_a_topic_the_index_describes_is_listed_from_the_index_with_its_page_entries(
    vault_seed: Path, tmp_path: Path
) -> None:
    t2 = topic_of(gathered(alpha(vault_seed, tmp_path)), "t2")

    assert t2.charter_coverage is None
    assert t2.index_line == "Ice and what it leaves."
    assert t2.page_entries == ("A river of ice.", "What it drops.")
    assert t2.leaves_out == ()


def test_a_topic_created_with_no_description_is_listed_with_its_name_alone(
    vault_seed: Path, tmp_path: Path
) -> None:
    t3 = topic_of(gathered(alpha(vault_seed, tmp_path)), "t3")

    assert (t3.charter_coverage, t3.index_line, t3.page_entries) == (None, None, ())


def test_an_entry_standing_in_another_topics_section_is_listed_on_the_topic_its_link_names(
    vault_seed: Path, tmp_path: Path
) -> None:
    vault = alpha(vault_seed, tmp_path)
    index = vault / "index.md"
    text = index.read_text("utf-8").replace(
        "### t3", "- [[t3/stray]] — Found above its heading.\n\n### t3"
    )
    index.write_text(text, encoding="utf-8")
    commit_all(vault, "an entry of t3 under t2")

    read = gathered(vault)

    assert topic_of(read, "t2").page_entries == ("A river of ice.", "What it drops.")
    assert topic_of(read, "t3").page_entries == ("Found above its heading.",)


def test_a_vault_with_no_charter_is_uncharted_and_its_topics_come_from_the_index(
    vault_seed: Path, tmp_path: Path
) -> None:
    topics = {"rivers": Topic(description="Water."), "lakes": Topic(description="Still water.")}
    beta = knowledge_vault(vault_seed, tmp_path, "beta", topics)

    read = gathered(beta, "beta")

    assert read.charter == Uncharted("absent")
    assert [(t.name, t.index_line) for t in read.topics] == [
        ("lakes", "Still water."),
        ("rivers", "Water."),
    ]


def test_a_vault_with_no_topics_lists_none(vault_seed: Path, tmp_path: Path) -> None:
    assert gathered(knowledge_vault(vault_seed, tmp_path, "empty"), "empty").topics == ()


def test_a_charter_of_a_newer_version_is_listed_like_any_other(
    vault_seed: Path, tmp_path: Path
) -> None:
    vault = knowledge_vault(vault_seed, tmp_path, "alpha", charter=vault_charter())
    newer = (
        (vault / CHARTER_PATH)
        .read_text("utf-8")
        .replace('"schema_version": 1', '"schema_version": 2')
    )
    (vault / CHARTER_PATH).write_text(newer, encoding="utf-8")
    commit_all(vault, "a newer charter")

    assert isinstance(gathered(vault).charter, Chartered)


def test_the_listing_order_of_topics_is_by_name_whatever_the_order_they_were_made_in(
    vault_seed: Path, tmp_path: Path
) -> None:
    topics = {"zeta": Topic(), "alpha-topic": Topic(), "mid": Topic()}
    vault = knowledge_vault(vault_seed, tmp_path, "alpha", topics)

    assert [t.name for t in gathered(vault).topics] == ["alpha-topic", "mid", "zeta"]


def test_a_topics_charter_leaves_out_never_reaches_its_scored_text(
    vault_seed: Path, tmp_path: Path
) -> None:
    t1 = topic_of(gathered(alpha(vault_seed, tmp_path)), "t1")

    assert "fish" not in coverage_text(t1)
    assert "warm-blooded" not in coverage_text(t1)


# --- the repository ---------------------------------------------------------------------------


def test_the_repository_is_the_origin_without_the_user_part_of_its_address(
    vault_seed: Path, tmp_path: Path
) -> None:
    assert (
        gathered(alpha(vault_seed, tmp_path)).repository == "https://example.invalid/team/alpha.git"
    )


def test_a_vault_with_no_origin_has_no_repository(vault_seed: Path, tmp_path: Path) -> None:
    assert gathered(knowledge_vault(vault_seed, tmp_path, "alpha")).repository is None


# --- the committed state, never the working tree ----------------------------------------------


def test_a_change_made_and_not_committed_changes_nothing(vault_seed: Path, tmp_path: Path) -> None:
    vault = alpha(vault_seed, tmp_path)
    clean = gathered(vault)

    (vault / "index.md").write_text("# Index\n\n### rewritten\n\nBy hand.\n", encoding="utf-8")
    (vault / CHARTER_PATH).write_text("not a charter", encoding="utf-8")
    (vault / charter_path("t1")).unlink()
    (vault / "brand-new" / "page.md").parent.mkdir()
    (vault / "brand-new" / "page.md").write_text("# page\n", encoding="utf-8")

    assert gathered(vault) == clean


def test_a_page_committed_only_on_a_claims_branch_changes_nothing(
    vault_seed: Path, tmp_path: Path
) -> None:
    vault = alpha(vault_seed, tmp_path)
    clean = gathered(vault)

    run_git(vault, "checkout", "-q", "-b", "claim/work")
    (vault / "t3" / "late.md").write_text("# late\n", encoding="utf-8")
    index = vault / "index.md"
    index.write_text(index.read_text("utf-8") + "\n### claimed\n\nOnly here.\n", encoding="utf-8")
    commit_all(vault, "work on a claim")

    assert gathered(vault) == clean


def test_a_checkout_detached_at_an_older_commit_changes_nothing(
    vault_seed: Path, tmp_path: Path
) -> None:
    vault = alpha(vault_seed, tmp_path)
    clean = gathered(vault)

    run_git(vault, "checkout", "-q", "--detach", "HEAD~1")

    assert gathered(vault) == clean


# --- links are never followed -----------------------------------------------------------------


def test_an_index_that_is_a_link_says_nothing_and_the_topics_are_listed_by_name(
    vault_seed: Path, tmp_path: Path
) -> None:
    vault = alpha(vault_seed, tmp_path)
    target = outside(tmp_path, "index.md", f"### t1\n\n{MARKER}\n\n- [[t1/p]] — {MARKER}\n")
    commit_link(vault, "index.md", target)

    read = gathered(vault)

    assert MARKER not in everything_said(read)
    assert [t.name for t in read.topics] == ["t1", "t2", "t3"]
    assert {t.index_line for t in read.topics} == {None}
    assert {t.page_entries for t in read.topics} == {()}


def test_a_vault_charter_that_is_a_link_to_a_valid_charter_says_nothing(
    vault_seed: Path, tmp_path: Path
) -> None:
    vault = alpha(vault_seed, tmp_path)
    target = outside(tmp_path, "charter.json", render_vault_charter(vault_charter(summary=MARKER)))
    commit_link(vault, CHARTER_PATH, target)

    read = gathered(vault)

    assert read.charter == Uncharted("unreadable")
    assert MARKER not in everything_said(read)


def test_a_vault_whose_machine_folder_is_a_link_has_no_readable_charter(
    vault_seed: Path, tmp_path: Path
) -> None:
    vault = alpha(vault_seed, tmp_path)
    target = outside(tmp_path, "charter.json", render_vault_charter(vault_charter(summary=MARKER)))
    shutil.rmtree(vault / ".knotica")
    commit_link(vault, ".knotica", target.parent)

    read = gathered(vault)

    assert read.charter == Uncharted("unreadable")
    assert MARKER not in everything_said(read)


def test_a_topic_charter_that_is_a_link_to_a_valid_charter_is_listed_from_the_index_alone(
    vault_seed: Path, tmp_path: Path
) -> None:
    vault = alpha(vault_seed, tmp_path)
    target = outside(tmp_path, "charter.json", render_charter(topic_charter(summary=MARKER)))
    commit_link(vault, charter_path("t1"), target)

    t1 = topic_of(gathered(vault), "t1")

    assert t1.charter_coverage is None and t1.index_line == "Mammals."
    assert MARKER not in repr(t1)


def test_a_topic_charter_that_is_a_link_whose_own_text_is_a_charter_is_not_read(
    vault_seed: Path, tmp_path: Path
) -> None:
    vault = alpha(vault_seed, tmp_path)
    commit_link(vault, charter_path("t1"), render_charter(topic_charter(summary=MARKER)).strip())

    t1 = topic_of(gathered(vault), "t1")

    assert t1.charter_coverage is None
    assert MARKER not in repr(t1)


def test_a_topic_charter_that_is_not_utf8_costs_only_that_topic_its_charter(
    vault_seed: Path, tmp_path: Path
) -> None:
    topics = {
        "good": Topic(description="Fine.", charter=topic_charter("The good one.")),
        "bad": Topic(description="Damaged.", charter=topic_charter()),
    }
    vault = knowledge_vault(vault_seed, tmp_path, "alpha", topics)
    (vault / charter_path("bad")).write_bytes(b'{"summary": "\xff\xfe"}')
    commit_all(vault, "a damaged charter")

    read = gathered(vault)

    assert topic_of(read, "bad").charter_coverage is None
    assert topic_of(read, "bad").index_line == "Damaged."
    assert topic_of(read, "good").charter_coverage == CharterCoverage(
        "The good one.", ("whales", "bats")
    )


# --- what is a topic --------------------------------------------------------------------------


def test_a_section_of_a_topic_the_vault_no_longer_holds_is_not_listed(
    vault_seed: Path, tmp_path: Path
) -> None:
    vault = alpha(vault_seed, tmp_path)
    index = vault / "index.md"
    index.write_text(index.read_text("utf-8") + "\n### removed\n\nGone.\n", encoding="utf-8")
    commit_all(vault, "a section for a removed topic")

    assert [t.name for t in gathered(vault).topics] == ["t1", "t2", "t3"]


def test_the_reports_section_is_not_a_topic(vault_seed: Path, tmp_path: Path) -> None:
    vault = alpha(vault_seed, tmp_path)
    index = vault / "index.md"
    index.write_text(
        index.read_text("utf-8") + "\n### Reports\n\n- [[t1/r]] — a report.\n", "utf-8"
    )
    commit_all(vault, "a reports section")

    assert "Reports" not in [t.name for t in gathered(vault).topics]


def test_a_topic_folder_that_is_a_link_is_not_a_topic(vault_seed: Path, tmp_path: Path) -> None:
    vault = alpha(vault_seed, tmp_path)
    elsewhere = tmp_path / "elsewhere" / "folder"
    elsewhere.mkdir(parents=True)
    (elsewhere / "page.md").write_text("# page\n", encoding="utf-8")
    commit_link(vault, "linked", elsewhere)

    assert [t.name for t in gathered(vault).topics] == ["t1", "t2", "t3"]


def test_a_reserved_a_dot_and_a_file_at_the_top_are_not_topics(
    vault_seed: Path, tmp_path: Path
) -> None:
    vault = alpha(vault_seed, tmp_path)
    (vault / ".hidden").mkdir()
    (vault / ".hidden" / "x.md").write_text("# x\n", encoding="utf-8")
    (vault / "notes").mkdir()
    (vault / "notes" / "n.md").write_text("# n\n", encoding="utf-8")
    (vault / "README.md").write_text("# readme\n", encoding="utf-8")
    commit_all(vault, "other things at the top")

    assert [t.name for t in gathered(vault).topics] == ["t1", "t2", "t3"]


def test_a_topic_named_with_a_space_is_listed_under_its_own_folder_name(
    vault_seed: Path, tmp_path: Path
) -> None:
    vault = knowledge_vault(vault_seed, tmp_path, "alpha")
    (vault / "sea ice").mkdir()
    (vault / "sea ice" / "page.md").write_text("# page\n", encoding="utf-8")
    commit_all(vault, "a topic with a space")

    (topic,) = gathered(vault).topics

    assert (topic.name, topic.folder) == ("sea ice", folder_of("sea ice"))


# --- the cost ---------------------------------------------------------------------------------


def hand_made(vault: Path, topics: int, chartered: int) -> None:
    """``topics`` topics in one hand commit, the first ``chartered`` of them with a charter."""
    sections = []
    for number in range(topics):
        name = f"topic-{number:03d}"
        (vault / name / ".knotica").mkdir(parents=True)
        (vault / name / "page.md").write_text("# page\n", encoding="utf-8")
        if number < chartered:
            text = render_charter(topic_charter(f"Topic {number}."))
            (vault / charter_path(name)).write_text(text, encoding="utf-8")
        sections.append(f"### {name}\n\nTopic {number}.\n\n- [[{name}/page]] — a page.")
    index = vault / "index.md"
    index.write_text(index.read_text("utf-8") + "\n" + "\n\n".join(sections) + "\n", "utf-8")
    commit_all(vault, "topics by hand")


def git_processes_of(vault: Path, monkeypatch: pytest.MonkeyPatch) -> int:
    started: list[str] = []
    original = VaultVcs._run

    def counted(self: VaultVcs, arguments: Any, **kwargs: Any) -> Any:
        started.append(arguments[0])
        return original(self, arguments, **kwargs)

    with monkeypatch.context() as patched:
        patched.setattr(VaultVcs, "_run", counted)
        gathered(vault)
    return len(started)


@pytest.mark.parametrize("chartered", [0, 3])
def test_a_vault_of_a_hundred_topics_costs_the_git_processes_of_one_of_two(
    vault_seed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chartered: int
) -> None:
    few = knowledge_vault(vault_seed, tmp_path, "few", charter=vault_charter(), origin=ORIGIN)
    many = knowledge_vault(vault_seed, tmp_path, "many", charter=vault_charter(), origin=ORIGIN)
    hand_made(few, 2, chartered)
    hand_made(many, 100, chartered)

    assert git_processes_of(few, monkeypatch) == git_processes_of(many, monkeypatch) > 0


def test_a_hundred_topics_are_all_listed_with_their_charters_where_they_have_one(
    vault_seed: Path, tmp_path: Path
) -> None:
    vault = knowledge_vault(vault_seed, tmp_path, "many")
    hand_made(vault, 100, 3)

    read = gathered(vault)

    assert len(read.topics) == 100
    assert [t.charter_coverage is not None for t in read.topics[:4]] == [True, True, True, False]


def test_gathering_moves_no_ref_and_writes_nothing(vault_seed: Path, tmp_path: Path) -> None:
    vault = alpha(vault_seed, tmp_path)
    before: Mapping[str, str] = {
        "refs": run_git(vault, "for-each-ref"),
        "status": run_git(vault, "status", "--porcelain", "--ignored"),
        "head": run_git(vault, "symbolic-ref", "-q", "HEAD"),
    }

    gathered(vault)

    assert before == {
        "refs": run_git(vault, "for-each-ref"),
        "status": run_git(vault, "status", "--porcelain", "--ignored"),
        "head": run_git(vault, "symbolic-ref", "-q", "HEAD"),
    }
