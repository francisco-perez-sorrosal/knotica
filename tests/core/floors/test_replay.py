"""The replay: each commit of the default branch's own line that changes a page, judged.

Every case builds a real repository. The traceability floor is stood in by one that reads a
word of the changed pages, so what the replay does is told apart from what a floor finds.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from knotica.core.floors import judge as judging
from knotica.core.floors.change import Change, NotText
from knotica.core.floors.replay import Replay, TopicReplay, UnreadableHistoryError, replay
from knotica.core.floors.verdict import Finding, Floor, FloorResult, Outcome
from knotica.core.operation_classes import TransactionOperation, render_trailer_block
from knotica.core.page import TopicNotFoundError
from knotica.core.principal import Principal
from knotica.core.vcs import GitError, VaultVcs
from knotica.core.vcs_trees import TreeEntry
from support.vault import git_head_sha, run_git

TOPIC, OTHER = "memory-core", "tides"
PAGE, SECOND_PAGE = f"{TOPIC}/page.md", f"{TOPIC}/second.md"
BAD = "BAD"


@pytest.fixture(autouse=True)
def _floors(monkeypatch: pytest.MonkeyPatch) -> None:
    """Traceability fails a changed page that says ``BAD``; the other floors find nothing."""
    monkeypatch.setitem(judging.FLOOR_CHECKS, Floor.TRACEABILITY, _traceability)
    for floor in (Floor.QUOTATIONS, Floor.STRUCTURE, Floor.SOURCE_PRESERVATION):
        monkeypatch.setitem(judging.FLOOR_CHECKS, floor, lambda _change: FloorResult(examined=0))


def _traceability(change: Change) -> FloorResult:
    pages = [p for p in change.after.pages(change.topic) if p in change.touched_paths]
    findings = []
    for page in pages:
        blob = change.after.read(page)
        if isinstance(blob, NotText) or BAD in blob.raw:
            findings.append(Finding(Outcome.FAILED, page, "a claim", "It cites nothing."))
    return FloorResult(examined=len(pages), findings=tuple(findings))


@pytest.fixture
def vault(tmp_path: Path) -> Path:
    root = tmp_path / "vault"
    root.mkdir()
    run_git(root, "init", "-q", "-b", "main")
    run_git(root, "config", "user.name", "Tester")
    run_git(root, "config", "user.email", "tester@example.invalid")
    commit(root, {PAGE: "the page\n", SECOND_PAGE: "another\n"}, "the first")
    return root


def commit(
    vault: Path,
    files: dict[str, str | None],
    subject: str = "a change",
    principal: Principal | None = None,
) -> str:
    """One commit that writes ``files`` (``None`` removes one); its id."""
    for name, content in files.items():
        path = vault / name
        if content is None:
            path.unlink()
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    run_git(vault, "add", "-A")
    body = []
    if principal is not None:
        body = ["-m", render_trailer_block(principal, TransactionOperation.WRITE_PAGE)]
    run_git(vault, "commit", "-q", "--allow-empty", "-m", subject, *body)
    return git_head_sha(vault)


def replayed(vault: Path, topic: str | None = TOPIC) -> Replay:
    return replay(VaultVcs(vault), topic)


def only_topic(vault: Path, topic: str = TOPIC) -> TopicReplay:
    (found,) = replayed(vault, topic).topics
    return found


def judged_commits(found: TopicReplay) -> list[tuple[str, str]]:
    return [(judged.verdict.commit, judged.verdict.base) for judged in found.judged]


# --- which commits are judged -----------------------------------------------------------------


def test_each_commit_of_the_line_that_changes_a_page_is_judged_and_a_merge_is_one(
    vault: Path,
) -> None:
    first = git_head_sha(vault)
    on_main = commit(vault, {PAGE: "the page, longer\n"})
    no_page = commit(vault, {"log.md": "a line\n"})
    run_git(vault, "checkout", "-q", "-b", "side")
    brought_in = [commit(vault, {PAGE: f"the page on the side {n}\n"}) for n in (1, 2)]
    run_git(vault, "checkout", "-q", "main")
    run_git(vault, "merge", "--no-ff", "-q", "-m", "merge the side", "side")
    merge = git_head_sha(vault)

    found = only_topic(vault)

    assert judged_commits(found) == [(on_main, first), (merge, no_page)]
    assert not {first, *brought_in} & {sha for sha, _ in judged_commits(found)}
    assert (found.commits_on_the_line, found.commits_not_judged) == (4, 2)


def test_a_removed_page_is_a_change_and_what_is_no_page_of_the_topic_is_not(vault: Path) -> None:
    removal = commit(vault, {SECOND_PAGE: None})
    commit(
        vault,
        {
            f"{TOPIC}/SCHEMA.md": "a schema\n",
            f"{TOPIC}/reports/guillotine/a.md": "a report\n",
            f"{TOPIC}/.knotica/note.md": "a record\n",
            f"{TOPIC}/table.csv": "1,2\n",
            f"sources/{TOPIC}/new2020one.md": "a source\n",
            "index.md": "an index\n",
        },
    )
    commit(vault, {})

    found = only_topic(vault)

    assert [sha for sha, _ in judged_commits(found)] == [removal]
    assert (found.commits_on_the_line, found.commits_not_judged) == (4, 3)


def test_two_topics_of_one_commit_get_a_verdict_each_and_no_topic_means_every_one(
    vault: Path,
) -> None:
    both = commit(vault, {PAGE: "changed\n", f"{OTHER}/tide.md": "a tide\n"})
    commit(vault, {f"sources/{OTHER}/a.md": "a source\n", ".knotica/x.md": "x\n"})
    (vault / "uncommitted").mkdir()
    (vault / "uncommitted" / "page.md").write_text("not committed\n", encoding="utf-8")

    found = replayed(vault, None).topics

    assert [one.topic for one in found] == [TOPIC, OTHER]
    assert [[sha for sha, _ in judged_commits(one)] for one in found] == [[both], [both]]
    ids = {one.judged[0].verdict.id for one in found}
    assert len(ids) == 2


@pytest.mark.parametrize("name", ["no-such-topic", "sources", ".knotica", "index.md", ""])
def test_a_name_that_is_no_topic_of_the_tip_is_refused(vault: Path, name: str) -> None:
    commit(vault, {f"sources/{TOPIC}/a.md": "a source\n", ".knotica/x.md": "x\n"})

    with pytest.raises(TopicNotFoundError):
        replayed(vault, name)


def test_a_topic_written_as_a_folder_is_the_topic(vault: Path) -> None:
    assert only_topic(vault, f"{TOPIC}/").topic == TOPIC


def test_a_vault_with_no_commit_cannot_be_replayed_and_the_error_names_no_path(
    tmp_path: Path,
) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    run_git(empty, "init", "-q", "-b", "main")

    with pytest.raises(UnreadableHistoryError) as refused:
        replayed(empty)

    assert str(tmp_path) not in str(refused.value)


# --- what it cannot judge ----------------------------------------------------------------------


class _Breaks(VaultVcs):
    """The vault's git, which cannot list the tree of one commit."""

    def __init__(self, root: Path, commit_id: str, error: Exception) -> None:
        super().__init__(root)
        self.broken, self.error = commit_id, error

    def tree_entries(self, commit: str) -> dict[str, TreeEntry]:
        if commit == self.broken:
            raise self.error
        return super().tree_entries(commit)


@pytest.mark.parametrize(
    ("error", "said"),
    [
        pytest.param(GitError("a message with /a/path"), "git cannot list", id="git"),
        pytest.param(KeyError("/a/path"), "raised KeyError", id="unforeseen"),
    ],
)
def test_a_commit_that_cannot_be_judged_is_doubtful_and_the_walk_goes_on(
    vault: Path, error: Exception, said: str
) -> None:
    broken = commit(vault, {PAGE: "changed once\n"})
    commit(vault, {PAGE: "changed twice\n"})
    after = commit(vault, {PAGE: "changed three times\n"})

    (found,) = replay(_Breaks(vault, broken, error), TOPIC).topics

    outcomes = {judged.verdict.commit: judged.verdict.outcome for judged in found.judged}
    assert outcomes[broken] is Outcome.DOUBTFUL and outcomes[after] is Outcome.PASSED
    reason = found.judged[0].verdict.reason
    assert said in reason and "/a/path" not in reason


def _lose_the_tree_of(vault: Path, commit_id: str) -> None:
    tree = run_git(vault, "rev-parse", f"{commit_id}^{{tree}}").strip()
    (vault / ".git" / "objects" / tree[:2] / tree[2:]).unlink()


def _break_the_date_of_the_tip(vault: Path) -> str:
    """Put in the tip's place the same commit with a negative committer date; its id."""
    vcs = VaultVcs(vault)
    lines = vcs._run_bytes(["cat-file", "commit", "HEAD"]).split(b"\n")
    broken = [
        line[: line.index(b">") + 1] + b" -5 +0000" if line.startswith(b"committer ") else line
        for line in lines
    ]
    store = ["hash-object", "-t", "commit", "-w", "--stdin", "--literally"]
    commit_id = vcs._run_bytes(store, b"\n".join(broken)).decode().strip()
    run_git(vault, "update-ref", "refs/heads/main", commit_id)
    return commit_id


def _outcomes(found: TopicReplay) -> dict[str, Outcome]:
    return {judged.verdict.commit: judged.verdict.outcome for judged in found.judged}


def test_a_lost_tree_makes_the_commits_that_need_it_doubtful_and_the_walk_goes_on(
    vault: Path,
) -> None:
    before = commit(vault, {PAGE: f"{BAD}\n"})
    broken = commit(vault, {PAGE: "changed twice\n"})
    on_the_broken = commit(vault, {PAGE: "changed three times\n"})
    after = commit(vault, {PAGE: f"{BAD} again\n"})
    _lose_the_tree_of(vault, broken)

    found = only_topic(vault)

    assert _outcomes(found) == {
        before: Outcome.FAILED,
        broken: Outcome.DOUBTFUL,
        on_the_broken: Outcome.DOUBTFUL,
        after: Outcome.FAILED,
    }
    assert (found.commits_on_the_line, found.commits_not_judged) == (5, 1)
    for judged in found.judged[1:3]:
        assert f"git cannot list the files of commit {broken[:12]}" in judged.verdict.reason
        assert str(vault) not in judged.verdict.reason


def test_a_commit_with_no_date_git_can_read_is_doubtful_and_the_walk_goes_on(vault: Path) -> None:
    before = commit(vault, {PAGE: f"{BAD}\n"})
    commit(vault, {PAGE: "changed twice\n"})
    broken = _break_the_date_of_the_tip(vault)
    after = commit(vault, {PAGE: f"{BAD} again\n"})

    found = only_topic(vault)

    assert _outcomes(found) == {
        before: Outcome.FAILED,
        broken: Outcome.DOUBTFUL,
        after: Outcome.FAILED,
    }
    assert (found.commits_on_the_line, found.commits_not_judged) == (4, 1)
    assert "no committer date git can read" in found.judged[1].verdict.reason


def test_a_commit_with_no_date_that_changes_no_page_is_counted_and_not_judged(vault: Path) -> None:
    commit(vault, {"log.md": "a line\n"})
    _break_the_date_of_the_tip(vault)

    found = only_topic(vault)

    assert (found.commits_on_the_line, found.judged) == (2, ())


# --- what it says of the history ---------------------------------------------------------------


def test_the_verdicts_come_oldest_first_with_what_their_commit_says(vault: Path) -> None:
    agent = Principal("agent", "night-run", "mcp")
    older = commit(vault, {PAGE: f"{BAD}\n"}, "Add a claim", agent)
    newer = commit(vault, {PAGE: "sound\n"}, "Mend it")

    found = only_topic(vault)

    assert [(j.commit.sha, j.commit.subject) for j in found.judged] == [
        (older, "Add a claim"),
        (newer, "Mend it"),
    ]
    named = [j.commit.principal for j in found.judged]
    assert (named[0].kind, named[0].id, named[1]) == ("agent", "night-run", None)
    assert all((j.commit.committed_at or 0) > 0 for j in found.judged)


def test_every_count_is_given_the_zeros_included(vault: Path) -> None:
    commit(vault, {PAGE: f"{BAD}\n"})
    commit(vault, {PAGE: "sound\n"})
    commit(vault, {PAGE: "sound, and longer\n"})

    found = only_topic(vault)

    assert found.verdicts_by_outcome == {
        Outcome.FAILED: 1,
        Outcome.DOUBTFUL: 0,
        Outcome.PASSED: 2,
        Outcome.NOT_APPLICABLE: 0,
    }
    assert list(found.floors_by_outcome) == list(Floor)
    assert found.floors_by_outcome[Floor.TRACEABILITY] == found.verdicts_by_outcome
    assert found.floors_by_outcome[Floor.STRUCTURE] == {
        Outcome.FAILED: 0,
        Outcome.DOUBTFUL: 0,
        Outcome.PASSED: 0,
        Outcome.NOT_APPLICABLE: 3,
    }


def test_two_replays_of_one_history_are_equal_values(vault: Path) -> None:
    commit(vault, {PAGE: f"{BAD}\n", f"{OTHER}/tide.md": "a tide\n"})
    commit(vault, {PAGE: "sound\n"})

    assert replayed(vault, None) == replayed(vault, None)


def test_the_progress_tells_each_topic_and_each_commit_of_the_line_walked(vault: Path) -> None:
    commit(vault, {f"{OTHER}/tide.md": "a tide\n"})
    told: list[tuple[str, int, int]] = []

    replay(VaultVcs(vault), None, progress=lambda *said: told.append(said))

    assert told == [(TOPIC, 0, 2), (TOPIC, 1, 2), (OTHER, 0, 2), (OTHER, 1, 2)]


def test_a_newest_commit_whose_tree_is_lost_refuses_the_replay(vault: Path) -> None:
    commit(vault, {f"{TOPIC}/a.md": "one"})
    _lose_the_tree_of(vault, git_head_sha(vault))

    with pytest.raises(UnreadableHistoryError, match="cannot read the default branch"):
        replayed(vault)
