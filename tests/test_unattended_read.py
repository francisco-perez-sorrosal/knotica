"""Reading a vault's history into the detection facts, against real git repositories.

Each scratch vault has a local bare repository as its upstream, so "unpushed" is git's own
answer. What is asserted is the facts the reader builds (marks, authors, switches, references),
the number of git processes a call starts, and that a failure of reading is an answer and
nothing is written.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import pytest
from support.vault import git_head_sha, run_git

from knotica.core.autonomy import Off, On
from knotica.core.loop_state import LoopState, loop_state_path
from knotica.core.operation_classes import TransactionOperation, render_trailer_block
from knotica.core.principal import SCHEDULED_LOOP_PRINCIPAL, Principal
from knotica.core.unattended_facts import (
    Mark,
    NoReference,
    NoUpstream,
    Reference,
    Unattended,
    Unattributed,
    Upstream,
    VaultHistoryFacts,
    flagged_by_topic,
    instrument_drift,
    reference_commit,
)
from knotica.core.unattended_read import HistoryUnavailable, read_vault_history
from knotica.core.vcs import GitError, VaultVcs

PERSON = Principal("human", "owner", "cli")
TOPIC = "memory-core"
OTHER = "build-journal"
GOLDEN = f"{TOPIC}/.knotica/datasets/golden.jsonl"
CANARY_FILE = f"{TOPIC}/.knotica/canary/probe.json"
LOOP_STATE = loop_state_path(TOPIC)
AUTONOMY = f"{TOPIC}/.knotica/autonomy.json"
ON = '{"schema_version": 1, "state": "on"}'
OFF = '{"schema_version": 1, "state": "off"}'
# The most git processes one vault's read may start, whatever it holds.
PROCESS_BOUND = 8

type Files = Mapping[str, str | bytes]


@dataclass
class World:
    """A vault repository, its bare upstream and the commits a scenario makes in it."""

    repo: Path
    origin: Path

    def commit(
        self,
        files: Files | None = None,
        *,
        by: Principal | None = None,
        operation: TransactionOperation = TransactionOperation.REPAIR,
        subject: str = "work",
    ) -> str:
        """One commit: ``by`` is its declared principal, ``None`` a commit with no trailer block."""
        for name, content in (files or {}).items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            data = content.encode() if isinstance(content, str) else content
            path.write_bytes(data)
            run_git(self.repo, "add", "--", name)
        messages = ["-m", subject]
        if by is not None:
            messages += ["-m", render_trailer_block(by, operation)]
        run_git(self.repo, "commit", "-q", "--allow-empty", *messages)
        return git_head_sha(self.repo)

    def loop(self, files: Files | None = None, subject: str = "loop") -> str:
        return self.commit(
            files,
            by=SCHEDULED_LOOP_PRINCIPAL,
            operation=TransactionOperation.LOOP_STATE,
            subject=subject,
        )

    def person(
        self,
        files: Files | None = None,
        operation: TransactionOperation = TransactionOperation.WRITE_PAGE,
    ) -> str:
        return self.commit(files, by=PERSON, operation=operation)

    def push(self) -> None:
        run_git(self.repo, "push", "-q", "-u", "origin", "main")

    @property
    def vcs(self) -> VaultVcs:
        return VaultVcs(self.repo)


def _world(tmp_path: Path, *, upstream: bool = True) -> World:
    repo, origin = tmp_path / "vault", tmp_path / "origin.git"
    repo.mkdir(parents=True)
    run_git(repo, "init", "-q", "-b", "main")
    run_git(repo, "config", "user.name", "Tester")
    run_git(repo, "config", "user.email", "tester@example.invalid")
    if upstream:
        subprocess.run(
            ["git", "init", "-q", "--bare", "-b", "main", str(origin)],
            check=True,
            env={**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull},
        )
        run_git(repo, "remote", "add", "origin", str(origin))
    return World(repo, origin)


@pytest.fixture
def world(tmp_path: Path) -> World:
    return _world(tmp_path)


def read(world: World, *topics: str, rows=None) -> VaultHistoryFacts:  # type: ignore[no-untyped-def]
    facts = read_vault_history(world.vcs, topics or (TOPIC,), rows=rows)
    assert isinstance(facts, VaultHistoryFacts), facts
    return facts


def state_text(topic: str = TOPIC, **fields: object) -> str:
    return LoopState(topic=topic, **fields).model_dump_json()  # type: ignore[arg-type]


# --- the upstream and the unpushed commits ---------------------------------------------------


def test_a_vault_with_no_upstream_has_no_unpushed_commit_and_still_reads_its_history(
    world: World,
) -> None:
    first = world.person({f"{TOPIC}/page.md": "one"})
    world.loop({f"{TOPIC}/log.md": "two"})

    facts = read(world)

    assert (facts.upstream, facts.unpushed) == (NoUpstream(), ())
    assert facts.oldest_attributed == Mark(first, 1)


def test_the_unpushed_commits_are_those_the_upstream_lacks_newest_first(world: World) -> None:
    world.person({f"{TOPIC}/page.md": "one"})
    pushed = world.loop({f"{TOPIC}/a.md": "a"})
    world.push()
    older = world.loop({f"{TOPIC}/b.md": "b"})
    newer = world.commit({f"{OTHER}/c.md": "c"})

    facts = read(world, TOPIC, OTHER)

    assert facts.upstream == Upstream(pushed)
    assert [commit.sha for commit in facts.unpushed] == [newer, older]
    assert [commit.position for commit in facts.unpushed] == [0, 1]


def test_an_unpushed_commit_names_its_parents_its_author_and_the_topics_it_touches(
    world: World,
) -> None:
    base = world.person({f"{TOPIC}/page.md": "one"})
    world.push()
    made = world.loop({f"{TOPIC}/a.md": "a", f"{OTHER}/b.md": "b", "log.md": "entry"})

    (commit,) = read(world, TOPIC, OTHER).unpushed

    assert commit.sha == made
    assert commit.parents == (base,)
    assert commit.author == Unattended("policy")
    assert commit.topics == frozenset({TOPIC, OTHER})


def test_a_folder_that_is_not_a_listed_topic_is_no_topics_touch(world: World) -> None:
    world.person({f"{TOPIC}/page.md": "one"})
    world.push()
    world.commit({"stray/a.md": "a", "root.md": "r"})

    (commit,) = read(world, TOPIC).unpushed

    assert commit.topics == frozenset()


def test_a_commit_with_no_trailer_block_reads_unattributed(world: World) -> None:
    world.person({f"{TOPIC}/page.md": "one"})
    world.push()
    world.commit({f"{TOPIC}/a.md": "a"})

    (commit,) = read(world).unpushed

    assert commit.author == Unattributed()


# --- the switch at each loop commit ----------------------------------------------------------


def test_a_loop_commit_holds_the_switch_as_its_own_tree_read_it(world: World) -> None:
    world.person({f"{TOPIC}/page.md": "one"})
    world.person({AUTONOMY: ON})
    world.push()
    while_on = world.loop({f"{TOPIC}/a.md": "a"})
    world.person({AUTONOMY: OFF})
    while_off = world.loop({f"{TOPIC}/b.md": "b"})

    switches = {commit.sha: commit.switch for commit in read(world).unpushed}

    assert switches[while_on] == {TOPIC: On()}
    assert switches[while_off] == {TOPIC: Off("switched_off")}


def test_a_topic_with_no_record_reads_off_absent_at_a_loop_commit(world: World) -> None:
    world.person({f"{TOPIC}/page.md": "one"})
    world.push()
    world.loop({f"{TOPIC}/a.md": "a"})

    (commit,) = read(world).unpushed

    assert commit.switch == {TOPIC: Off("absent")}


def test_a_commit_that_is_not_a_loop_commit_holds_no_switch(world: World) -> None:
    world.person({AUTONOMY: ON, f"{TOPIC}/page.md": "one"})
    world.push()
    world.person({f"{TOPIC}/a.md": "a"})
    world.commit({f"{TOPIC}/b.md": "b"})

    assert [commit.switch for commit in read(world).unpushed] == [{}, {}]


def test_the_facts_flag_what_the_terms_flag(world: World) -> None:
    world.person({f"{TOPIC}/page.md": "one", f"{OTHER}/page.md": "one"})
    world.person({f"{OTHER}/.knotica/autonomy.json": ON})
    world.push()
    pushed_after = world.commit({f"{TOPIC}/early.md": "e"})
    world.push()
    unattributed = world.commit({f"{TOPIC}/a.md": "a"})
    permitted = world.loop({f"{OTHER}/a.md": "a"})
    forbidden = world.loop({f"{TOPIC}/b.md": "b"})
    world.person({f"{TOPIC}/c.md": "c"})

    flagged = flagged_by_topic(read(world, TOPIC, OTHER))

    assert pushed_after not in {c.sha for cs in flagged.values() for c in cs}
    assert permitted not in {c.sha for cs in flagged.values() for c in cs}
    assert [commit.sha for commit in flagged[TOPIC]] == [forbidden, unattributed]
    assert OTHER not in flagged


# --- marks ------------------------------------------------------------------------------------


def test_the_oldest_attributed_commit_skips_older_commits_with_no_trailer_block(
    world: World,
) -> None:
    world.commit({f"{TOPIC}/old.md": "o"})
    world.commit({f"{TOPIC}/older.md": "o"})
    oldest_attributed = world.person({f"{TOPIC}/page.md": "p"})
    world.loop({f"{TOPIC}/a.md": "a"})

    assert read(world).oldest_attributed == Mark(oldest_attributed, 1)


def test_a_history_with_no_attributed_commit_has_no_oldest_attributed_and_no_reference(
    world: World,
) -> None:
    world.commit({LOOP_STATE: state_text()})
    world.commit({f"{TOPIC}/a.md": "a"})

    facts = read(world)

    assert facts.oldest_attributed is None
    assert facts.topic(TOPIC).reference == NoReference()
    assert reference_commit(facts, TOPIC) is None


@pytest.mark.skipif(
    all(operation.trailer != "unattended-revert" for operation in TransactionOperation),
    reason="the unattended-revert operation joins the closed set with the switch's lane",
)
def test_a_persons_unattended_revert_is_the_vaults_mark(world: World) -> None:
    world.person({f"{TOPIC}/page.md": "one"})
    world.push()
    world.loop({f"{TOPIC}/a.md": "a"})
    revert_operation = next(o for o in TransactionOperation if o.trailer == "unattended-revert")
    revert = world.person({f"{TOPIC}/a.md": "back"}, revert_operation)
    world.loop({f"{TOPIC}/b.md": "b"})

    facts = read(world)

    assert facts.latest_unattended_revert == Mark(revert, 1)
    assert [commit.sha for cs in flagged_by_topic(facts).values() for commit in cs] != []


def test_no_persons_unattended_revert_leaves_the_vaults_mark_empty(world: World) -> None:
    world.person({f"{TOPIC}/page.md": "one"})
    world.loop({f"{TOPIC}/a.md": "a"})

    assert read(world).latest_unattended_revert is None


# --- the instrument's touches and its reference ----------------------------------------------


def test_the_newest_touch_of_the_golden_set_and_of_the_canary_is_kept_with_its_author(
    world: World,
) -> None:
    world.person({f"{TOPIC}/page.md": "p"})
    world.person({GOLDEN: "1"}, TransactionOperation.GOLDEN_FREEZE)
    by_loop = world.loop({GOLDEN: "2", CANARY_FILE: "{}"})
    world.person({f"{TOPIC}/other.md": "x"})
    by_person = world.person({CANARY_FILE: "{}2"}, TransactionOperation.CANARY_FREEZE)

    history = read(world).topic(TOPIC)

    assert history.golden is not None and history.canary is not None
    assert (history.golden.mark.sha, history.golden.author) == (by_loop, Unattended("policy"))
    assert history.canary.mark.sha == by_person
    assert history.canary.author.kind == "human"  # type: ignore[union-attr]


def test_a_persons_last_act_on_the_loop_state_is_kept_and_a_loops_is_not(world: World) -> None:
    world.person({f"{TOPIC}/page.md": "p"})
    act = world.person({LOOP_STATE: state_text()}, TransactionOperation.BAND_ADOPT)
    world.loop({LOOP_STATE: state_text(baseline_scalar=0.5)})
    world.person({f"{TOPIC}/other.md": "x"}, TransactionOperation.REBASELINE)

    assert read(world).topic(TOPIC).loop_state_act == Mark(act, 2)


def test_the_reference_is_the_loop_state_at_the_newer_of_the_persons_act_and_the_oldest_attributed(
    world: World,
) -> None:
    world.person({LOOP_STATE: state_text(baseline_scalar=0.1)})
    world.person({LOOP_STATE: state_text(baseline_scalar=0.3)}, TransactionOperation.REBASELINE)
    world.loop({LOOP_STATE: state_text(baseline_scalar=0.9)})

    facts = read(world)
    reference = facts.topic(TOPIC).reference

    assert isinstance(reference, Reference) and reference.state is not None
    assert reference.state.baseline_scalar == 0.3
    assert reference_commit(facts, TOPIC) == facts.topic(TOPIC).loop_state_act


def test_with_no_persons_act_the_reference_is_the_loop_state_at_the_oldest_attributed_commit(
    world: World,
) -> None:
    world.commit({f"{TOPIC}/old.md": "o"})
    world.loop({LOOP_STATE: state_text(baseline_scalar=0.2)})
    world.loop({LOOP_STATE: state_text(baseline_scalar=0.8)})

    reference = read(world).topic(TOPIC).reference

    assert isinstance(reference, Reference) and reference.state is not None
    assert reference.state.baseline_scalar == 0.2


def test_a_reference_commit_with_no_loop_state_file_is_a_reference_of_no_state(
    world: World,
) -> None:
    world.person({f"{TOPIC}/page.md": "p"})
    world.loop({LOOP_STATE: state_text(baseline_scalar=0.8)})

    assert read(world).topic(TOPIC).reference == Reference(None)


def test_a_reference_that_does_not_parse_is_no_reference_and_no_part(world: World) -> None:
    world.person({LOOP_STATE: "{not json"})
    world.loop({LOOP_STATE: state_text(baseline_scalar=0.8)})

    facts = read(world)

    assert facts.topic(TOPIC).reference == NoReference()
    assert instrument_drift(facts, TOPIC, None) == frozenset()


def test_each_listed_topic_has_its_own_history(world: World) -> None:
    world.person({f"{TOPIC}/page.md": "p", f"{OTHER}/page.md": "p"})
    world.loop({f"{OTHER}/.knotica/datasets/golden.jsonl": "g"})

    facts = read(world, TOPIC, OTHER)

    assert facts.topic(TOPIC).golden is None
    assert facts.topic(OTHER).golden is not None


# --- the canary is a path filter and nothing is opened ----------------------------------------


def test_no_blob_under_a_canary_folder_is_ever_requested(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.person({f"{TOPIC}/page.md": "p"})
    world.push()
    world.loop({CANARY_FILE: "{}", f"{TOPIC}/a.md": "a"})
    requested: list[tuple[str, str]] = []
    real = VaultVcs.read_blobs_at

    def spy(self: VaultVcs, requests: Sequence[tuple[str, str]]) -> list[str | None]:
        requested.extend(requests)
        return real(self, requests)

    monkeypatch.setattr(VaultVcs, "read_blobs_at", spy)

    facts = read(world)

    assert facts.topic(TOPIC).canary is not None
    assert requested and all("canary" not in path for _, path in requested)


# --- a fixed number of git processes ---------------------------------------------------------


def _count_processes(monkeypatch: pytest.MonkeyPatch) -> list[Sequence[str]]:
    started: list[Sequence[str]] = []
    real = VaultVcs._run

    def counting(self: VaultVcs, arguments: Sequence[str], **options: object):  # type: ignore[no-untyped-def]
        started.append(arguments)
        return real(self, arguments, **options)  # type: ignore[arg-type]

    monkeypatch.setattr(VaultVcs, "_run", counting)
    return started


def _fast_import(repo: Path, commits: int, topics: Sequence[str], trailer: str) -> None:
    """``commits`` loop commits on top of ``main``, each touching one page of one topic."""
    base = git_head_sha(repo)
    stream = bytearray()
    for index in range(commits):
        message = f"loop {index}\n\n{trailer}\n".encode()
        page = f"{topics[index % len(topics)]}/page-{index}.md".encode()
        stream += b"commit refs/heads/main\n"
        stream += f"committer T <t@example.invalid> {1_700_000_000 + index} +0000\n".encode()
        stream += f"data {len(message)}\n".encode() + message + b"\n"
        if index == 0:
            stream += f"from {base}\n".encode()
        stream += b"M 100644 inline " + page + b"\ndata 1\nx\n\n"
    subprocess.run(
        ["git", "-C", str(repo), "fast-import", "--quiet"],
        input=bytes(stream),
        check=True,
        env={**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull},
    )


def _unattended_vault(tmp_path: Path, topics: int, commits: int) -> tuple[World, list[str]]:
    world = _world(tmp_path)
    names = [f"topic-{index:02d}" for index in range(topics)]
    world.person({f"{name}/page.md": "p" for name in names})
    world.push()
    block = render_trailer_block(SCHEDULED_LOOP_PRINCIPAL, TransactionOperation.LOOP_STATE)
    _fast_import(world.repo, commits, names, block)
    return world, names


def test_the_git_processes_per_call_are_constant_in_topics_and_commits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    counts = {}
    for topics, commits in ((2, 20), (20, 20), (2, 2000), (20, 2000)):
        world, names = _unattended_vault(tmp_path / f"{topics}-{commits}", topics, commits)
        started = _count_processes(monkeypatch)
        facts = read_vault_history(world.vcs, names)
        monkeypatch.undo()
        assert isinstance(facts, VaultHistoryFacts) and len(facts.unpushed) == commits
        counts[topics, commits] = len(started)

    assert len(set(counts.values())) == 1 and max(counts.values()) <= PROCESS_BOUND, counts


def test_rows_the_caller_passes_are_not_read_again(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.person({f"{TOPIC}/page.md": "p"})
    world.push()
    world.loop({f"{TOPIC}/a.md": "a"})
    rows = world.vcs.history_rows(world.vcs.default_branch())
    started = _count_processes(monkeypatch)

    shared = read(world, rows=rows)

    assert not any("log" in arguments for arguments in started)
    assert shared == read(world)


# --- what cannot be read is an answer ---------------------------------------------------------


def test_a_vault_with_no_commit_is_unavailable_and_raises_nothing(tmp_path: Path) -> None:
    empty = _world(tmp_path, upstream=False)

    assert isinstance(read_vault_history(empty.vcs, [TOPIC]), HistoryUnavailable)


def test_a_switch_that_is_not_text_makes_the_history_unavailable(world: World) -> None:
    world.person({f"{TOPIC}/page.md": "p"})
    world.push()
    world.loop({AUTONOMY: b"\xff\xfe\x00"})

    assert isinstance(read_vault_history(world.vcs, [TOPIC]), HistoryUnavailable)


@pytest.mark.parametrize(
    "failure",
    [
        pytest.param(GitError("rev-list failed"), id="git-error"),
        pytest.param(subprocess.TimeoutExpired("git", 1), id="timeout"),
        pytest.param(OSError("no git"), id="os-error"),
    ],
)
def test_any_failure_of_reading_is_unavailable_never_an_exception(
    world: World, monkeypatch: pytest.MonkeyPatch, failure: BaseException
) -> None:
    world.person({f"{TOPIC}/page.md": "p"})
    world.push()
    world.loop({f"{TOPIC}/a.md": "a"})
    real = VaultVcs._run

    def failing(self: VaultVcs, arguments: Sequence[str], **options: object):  # type: ignore[no-untyped-def]
        if "rev-list" in arguments:
            raise failure
        return real(self, arguments, **options)  # type: ignore[arg-type]

    monkeypatch.setattr(VaultVcs, "_run", failing)

    assert isinstance(read_vault_history(world.vcs, [TOPIC]), HistoryUnavailable)


def test_an_unpushed_commit_the_given_rows_lack_makes_the_history_unavailable(
    world: World,
) -> None:
    world.person({f"{TOPIC}/page.md": "p"})
    world.push()
    stale = world.vcs.history_rows(world.vcs.default_branch())
    world.loop({f"{TOPIC}/a.md": "a"})

    assert isinstance(read_vault_history(world.vcs, [TOPIC], rows=stale), HistoryUnavailable)


# --- nothing is written -----------------------------------------------------------------------


def _snapshot(world: World) -> tuple[str, str, str]:
    return (
        run_git(world.repo, "for-each-ref"),
        run_git(world.repo, "status", "--porcelain", "--ignored"),
        run_git(world.repo, "count-objects", "-v"),
    )


def test_reading_writes_nothing(world: World) -> None:
    world.person({f"{TOPIC}/page.md": "p", AUTONOMY: ON})
    world.push()
    world.loop({f"{TOPIC}/a.md": "a", CANARY_FILE: "{}"})
    world.commit({f"{TOPIC}/b.md": "b"})
    before = _snapshot(world)

    read(world)

    assert _snapshot(world) == before
