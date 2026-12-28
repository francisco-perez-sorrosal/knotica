"""The replay with commits close in time read as one change.

Every case builds a real repository with dated commits, and the floors that judge are the real
ones: what one commit breaks and the next one mends is a fault alone and none together.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from knotica.core.floors.replay import TopicReplay, replay
from knotica.core.floors.verdict import Floor, Outcome
from knotica.core.operation_classes import TransactionOperation, render_trailer_block
from knotica.core.principal import Principal
from knotica.core.vcs import GitError, VaultVcs
from knotica.core.vcs_trees import TreeEntry
from support.vault import git_head_sha, run_git

from .test_replay import _break_the_date_of_the_tip, _lose_the_tree_of

TOPIC, OTHER = "memory-core", "tides"
PAGE, NEW_PAGE, TIDE = f"{TOPIC}/page.md", f"{TOPIC}/new.md", f"{OTHER}/tide.md"
SOURCE = f"sources/{TOPIC}/rivera2021tides.md"
CITING, SILENT = "It rises (rivera2021tides).", "It rises."
WITHIN = 10
MINUTE = 60
NIGHT_RUN = Principal("agent", "night-run", "mcp")

Files = dict[str, str | None]


#: What lint asks of a page, so that a new one brings no finding of its own.
FIELDS = """\
type: concept
topic: memory-core
created: 2026-03-02
updated: 2026-03-02
confidence: high
status: active
tags: []
sources: []"""


def page(text: str) -> str:
    return f"---\n{FIELDS}\n---\n# A page\n\n{text}\n"


def index(*pages: str) -> str:
    return "# Index\n\n" + "".join(f"- [[{path.removesuffix('.md')}]]\n" for path in pages)


@pytest.fixture
def vault(tmp_path: Path) -> Path:
    root = tmp_path / "vault"
    root.mkdir()
    run_git(root, "init", "-q", "-b", "main")
    run_git(root, "config", "user.name", "Tester")
    run_git(root, "config", "user.email", "tester@example.invalid")
    schema = "---\ntype: schema\nschema_version: 1\n---\n# Schema\n"
    files: Files = {PAGE: page(CITING), TIDE: page("A tide."), SOURCE: "The tide.\n"}
    commit(root, {**files, "SCHEMA.md": schema, "index.md": index(PAGE, TIDE)}, at=-86_400)
    return root


def commit(
    vault: Path,
    files: Files,
    *,
    at: int,
    subject: str = "a change",
    principal: Principal | None = None,
) -> str:
    """One commit dated ``at`` seconds from a set moment that writes ``files``; its id."""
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
    with pytest.MonkeyPatch.context() as dated:
        for variable in ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE"):
            dated.setenv(variable, f"@{1_772_442_764 + at} +0000")
        run_git(vault, "commit", "-q", "--allow-empty", "-m", subject, *body)
    return git_head_sha(vault)


def edits(vault: Path, *moments: int) -> list[str]:
    """One commit at each moment, each of which only adds words to the page; their ids."""
    text = CITING
    made = []
    for number, at in enumerate(moments):
        text += f" Then {number}."
        made.append(commit(vault, {PAGE: page(text)}, at=at))
    return made


def replayed(vault: Path, *, within: int = WITHIN, topic: str = TOPIC) -> TopicReplay:
    (found,) = replay(VaultVcs(vault), topic, within_minutes=within).topics
    return found


def runs(found: TopicReplay) -> list[list[str]]:
    return [[commit.sha for commit in run.commits] for run in found.judged]


def outcomes(found: TopicReplay, floor: Floor | None = None) -> list[Outcome]:
    verdicts = [run.verdict for run in found.judged]
    return [v.outcome if floor is None else v.floors[floor].outcome for v in verdicts]


# --- a run is one change --------------------------------------------------------------------------


def test_a_link_whose_page_the_next_commit_writes_fails_alone_and_passes_in_the_run(
    vault: Path,
) -> None:
    first = git_head_sha(vault)
    links = commit(vault, {PAGE: page(f"{CITING} See [[{TOPIC}/new]].")}, at=0)
    writes = commit(
        vault,
        {NEW_PAGE: page(f"See [[{TOPIC}/page]]."), "index.md": index(PAGE, NEW_PAGE, TIDE)},
        at=3 * MINUTE,
        subject="Write the page",
    )

    alone, together = replayed(vault, within=0), replayed(vault)

    assert outcomes(alone, Floor.STRUCTURE) == [Outcome.FAILED, Outcome.PASSED]
    assert outcomes(together) == [Outcome.PASSED]
    (run,) = together.judged
    assert (run.verdict.base, run.verdict.commit) == (first, writes)
    assert run.verdict.id == f"{TOPIC}.{writes[:12]}"
    assert [one.sha for one in run.commits] == [links, writes]
    assert (run.commit.subject, run.commit.sha) == ("Write the page", writes)


def test_a_page_added_and_removed_in_one_run_leaves_nothing_to_judge(vault: Path) -> None:
    commit(vault, {NEW_PAGE: page("A draft."), "index.md": index(PAGE, NEW_PAGE, TIDE)}, at=0)
    commit(vault, {NEW_PAGE: None, "index.md": index(PAGE, TIDE)}, at=MINUTE)

    (run,) = replayed(vault).judged

    assert replayed(vault, within=0).judged[1].verdict.marked_pages
    assert run.verdict.sizes.pages == ()
    assert run.verdict.outcome is Outcome.NOT_APPLICABLE


@pytest.mark.parametrize(
    ("last_words", "in_the_run"),
    [(f"Again: {CITING}", Outcome.PASSED), (f"Again: {SILENT}", Outcome.FAILED)],
    ids=["cited-again", "still-lost"],
)
def test_a_source_lost_in_a_run_is_judged_by_what_the_run_leaves(
    vault: Path, last_words: str, in_the_run: Outcome
) -> None:
    commit(vault, {PAGE: page(SILENT)}, at=0)
    commit(vault, {PAGE: page(last_words)}, at=MINUTE)

    alone = outcomes(replayed(vault, within=0), Floor.SOURCE_PRESERVATION)

    assert alone[0] is Outcome.FAILED
    assert outcomes(replayed(vault), Floor.SOURCE_PRESERVATION) == [in_the_run]


def test_a_trial_recorded_inside_the_run_is_not_among_those_that_count(vault: Path) -> None:
    edits(vault, 0)
    # A record that cannot be read asks for a look at every loss it might have cleared.
    commit(vault, {f"{TOPIC}/reports/guillotine/t1.json": "no record"}, at=MINUTE)
    commit(vault, {PAGE: page(SILENT)}, at=2 * MINUTE)

    alone = outcomes(replayed(vault, within=0), Floor.SOURCE_PRESERVATION)

    assert alone[-1] is Outcome.DOUBTFUL
    assert outcomes(replayed(vault), Floor.SOURCE_PRESERVATION) == [Outcome.FAILED]


# --- which commits form one -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("gap", "is_one"),
    [(600, True), (601, False), (0, True), (-600, True), (-601, False)],
)
def test_a_gap_of_the_minutes_given_joins_and_a_second_more_parts_whichever_way_it_goes(
    vault: Path, gap: int, is_one: bool
) -> None:
    earlier, later = edits(vault, 0, gap)

    assert runs(replayed(vault)) == ([[earlier, later]] if is_one else [[earlier], [later]])


def test_the_gap_is_to_the_commit_before_so_a_run_may_last_longer_than_the_minutes(
    vault: Path,
) -> None:
    made = edits(vault, *(nth * 9 * MINUTE for nth in range(4)))

    assert runs(replayed(vault)) == [made]


def test_with_no_minutes_each_commit_is_alone_those_of_one_second_too(vault: Path) -> None:
    made = edits(vault, 0, 0)

    assert runs(replayed(vault, within=0)) == [[sha] for sha in made]


def test_a_run_of_one_reads_as_the_commit_does_alone(vault: Path) -> None:
    edits(vault, 0, 3600)
    commit(vault, {PAGE: page(SILENT), TIDE: page("Both.")}, at=7200)

    assert replayed(vault) == replayed(vault, within=0)


def test_an_undated_commit_is_alone_and_parts_the_commits_around_it(vault: Path) -> None:
    before, _ = edits(vault, 0, MINUTE)
    undated = _break_the_date_of_the_tip(vault)
    after = commit(vault, {PAGE: page(f"{CITING} After.")}, at=2 * MINUTE)

    found = replayed(vault)

    assert runs(found) == [[before], [undated], [after]]
    assert found.judged[1].verdict.outcome is Outcome.DOUBTFUL


def test_a_commit_git_cannot_list_is_alone_though_git_can_say_what_it_changed(
    vault: Path,
) -> None:
    before = edits(vault, 0)
    loses = commit(vault, {PAGE: page(f"{CITING} One."), TIDE: page("Lost.")}, at=MINUTE)
    lost = run_git(vault, "rev-parse", f"{loses}:{OTHER}").strip()
    still_lost = [
        commit(vault, {PAGE: page(f"{CITING} {word}.")}, at=at * MINUTE)
        for at, word in ((2, "Two"), (3, "Three"))
    ]
    mends = commit(vault, {PAGE: page(f"{CITING} Four."), TIDE: page("Back.")}, at=4 * MINUTE)
    after = commit(vault, {PAGE: page(f"{CITING} Four. Five.")}, at=5 * MINUTE)
    (vault / ".git" / "objects" / lost[:2] / lost[2:]).unlink()

    found = replayed(vault)

    alone = [loses, *still_lost, mends]
    assert runs(found) == [before, *([sha] for sha in alone), [after]]
    assert outcomes(found)[1:5] == [Outcome.DOUBTFUL] * 4


def test_a_commit_whose_tree_is_lost_is_alone_and_so_is_the_one_read_against_it(
    vault: Path,
) -> None:
    made = edits(vault, *(nth * MINUTE for nth in range(5)))
    _lose_the_tree_of(vault, made[1])

    assert runs(replayed(vault)) == [made[:1], made[1:2], made[2:3], made[3:]]


def test_two_undated_commits_side_by_side_are_not_joined(vault: Path) -> None:
    undated = []
    for nth in range(2):
        commit(vault, {PAGE: page(f"{CITING} Edit {nth}.")}, at=nth * MINUTE)
        undated.append(_break_the_date_of_the_tip(vault))

    assert runs(replayed(vault)) == [[sha] for sha in undated]


class _CannotList(VaultVcs):
    """A vault in which git cannot list the files of one commit."""

    lost = ""

    def tree_entries(self, commit: str) -> dict[str, TreeEntry]:
        if commit == self.lost:
            raise GitError("cannot list")
        return super().tree_entries(commit)


def test_a_commit_read_against_one_git_cannot_list_is_alone(vault: Path) -> None:
    vcs = _CannotList(vault)
    vcs.lost = commit(vault, {"log.md": "a line\n"}, at=0)
    made = edits(vault, MINUTE, 2 * MINUTE)

    (found,) = replay(vcs, TOPIC, within_minutes=WITHIN).topics

    assert runs(found) == [made[:1], made[1:]]
    assert outcomes(found) == [Outcome.DOUBTFUL, Outcome.PASSED]


# --- what stands between, and other topics --------------------------------------------------------


def test_each_topic_has_its_own_runs_and_the_others_work_between_is_no_doubt(vault: Path) -> None:
    ours = commit(vault, {PAGE: page(f"{CITING} One.")}, at=0)
    theirs = commit(vault, {TIDE: page("A tide, and more.")}, at=6 * MINUTE)
    ours_again = commit(vault, {PAGE: page(f"{CITING} One. Two.")}, at=9 * MINUTE)
    theirs_later = commit(vault, {TIDE: page("A tide, and more yet.")}, at=17 * MINUTE)

    found, other = replayed(vault), replayed(vault, topic=OTHER)

    assert runs(found) == [[ours, ours_again]]
    assert runs(other) == [[theirs], [theirs_later]]
    assert found.judged[0].verdict.not_judged == ()
    assert found.judged[0].verdict.outcome is Outcome.PASSED


def test_another_topics_file_that_a_commit_of_the_run_changed_is_named_as_not_judged(
    vault: Path,
) -> None:
    commit(vault, {PAGE: page(f"{CITING} One."), TIDE: page("Changed with it.")}, at=0)
    commit(vault, {f"sources/{OTHER}/a2020b.md": "Between.\n"}, at=MINUTE)
    commit(vault, {PAGE: page(f"{CITING} One. Two.")}, at=2 * MINUTE)

    (run,) = replayed(vault).judged

    assert run.verdict.not_judged == (TIDE,)
    assert run.verdict.outcome is Outcome.DOUBTFUL


def test_another_topics_file_that_only_the_last_commit_changed_is_named_too(vault: Path) -> None:
    edits(vault, 0)
    commit(vault, {PAGE: page(f"{CITING} Later."), TIDE: page("Changed.")}, at=MINUTE)

    (run,) = replayed(vault).judged

    assert run.verdict.not_judged == (TIDE,)


def test_an_index_line_a_commit_between_dropped_fails_the_run(vault: Path) -> None:
    edits(vault, 0)
    commit(vault, {"index.md": index(TIDE), TIDE: page("Between.")}, at=MINUTE)
    commit(vault, {PAGE: page(f"{CITING} Later.")}, at=2 * MINUTE)

    assert outcomes(replayed(vault, within=0), Floor.STRUCTURE) == [Outcome.PASSED] * 2
    assert outcomes(replayed(vault), Floor.STRUCTURE) == [Outcome.FAILED]


def test_what_a_commit_between_did_to_the_topics_sources_is_part_of_the_run(vault: Path) -> None:
    edits(vault, 0)
    commit(vault, {SOURCE: "Damaged.\n"}, at=MINUTE)
    commit(vault, {PAGE: page(f"{CITING} Later.")}, at=2 * MINUTE)

    alone = outcomes(replayed(vault, within=0), Floor.SOURCE_PRESERVATION)

    assert Outcome.FAILED not in alone
    assert outcomes(replayed(vault), Floor.SOURCE_PRESERVATION) == [Outcome.FAILED]


# --- what is said of it ---------------------------------------------------------------------------


def test_the_counts_are_of_commits_and_the_outcomes_of_verdicts(vault: Path) -> None:
    edits(vault, 0, MINUTE, 2 * MINUTE)
    commit(vault, {"log.md": "a line\n"}, at=3 * MINUTE)
    commit(vault, {PAGE: page("Much later.")}, at=86_400)

    found = replayed(vault)

    counts = (found.commits_on_the_line, found.commits_judged, found.commits_not_judged)
    assert counts == (6, 4, 2)
    assert len(found.judged) == sum(found.verdicts_by_outcome.values()) == 2


@pytest.mark.parametrize(
    ("second", "named"),
    [
        (NIGHT_RUN, "night-run"),
        (Principal("agent", "night-run", "cli"), "night-run"),
        (Principal("agent", "day-run", "mcp"), None),
        (Principal("policy", "night-run", "mcp"), None),
        (None, None),
    ],
    ids=["the-same", "by-another-surface", "another", "another-kind", "unnamed"],
)
def test_a_run_names_the_principal_only_when_all_its_commits_name_it(
    vault: Path, second: Principal | None, named: str | None
) -> None:
    commit(vault, {PAGE: page(f"{CITING} One.")}, at=0, principal=NIGHT_RUN)
    commit(vault, {PAGE: page(f"{CITING} One. Two.")}, at=MINUTE, principal=second)

    (run,) = replayed(vault).judged

    assert (None if run.principal is None else run.principal.id) == named
