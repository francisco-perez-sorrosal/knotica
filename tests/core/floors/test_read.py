"""A replayed commit read from git as a change: its two snapshots and the trials on its base.

Every case builds a real repository. A wrong tree, or a trial laid at the wrong person's door,
would show nowhere else: the floors compute on what this reader hands them.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable
from pathlib import Path

import pytest

from knotica.core.floors.change import (
    Another,
    Applier,
    NotText,
    Person,
    Text,
    Trial,
    TrialVerdict,
    Unnamed,
)
from knotica.core.floors.read import ChangeReader, UnreadableChangeError
from knotica.core.operation_classes import TransactionOperation, render_trailer_block
from knotica.core.operations import unattended_repair
from knotica.core.operations.guillotine import apply_guillotine
from knotica.core.principal import Principal
from knotica.core.vcs import VaultVcs
from knotica.core.vcs_trees import PathWriter
from knotica.guillotine.models import GuillotineResult, Passage, PassageRole, Verdict
from knotica.guillotine.report import render_report_json
from knotica.guillotine.runner import run_guillotine
from knotica.store import LocalFSStore
from support.vault import git_head_sha, git_status_porcelain, run_git

TOPIC = "memory-core"
PAGE = f"{TOPIC}/page.md"
#: The page whose one line the trials put on trial.
TRIED = f"{TOPIC}/tried.md"
SOURCE = f"sources/{TOPIC}/rivera2021tides.md"
REPORTS = f"{TOPIC}/reports/guillotine"
TRIAL = "2026-12-01-the-tides"
RECORD = f"{REPORTS}/{TRIAL}.json"

PAGE_PASSAGE = "- The tide turns twice. [[sources/memory-core/rivera2021tides]]"
PERSON = Principal("human", "owner", "cli")
AGENT = Principal("agent", "worker-7", "mcp")
THE_TRIAL = Trial(TRIAL, TrialVerdict.RETRACT, (PAGE_PASSAGE,), Person())


@pytest.fixture
def vault(tmp_path: Path) -> Path:
    root = tmp_path / "vault"
    root.mkdir()
    run_git(root, "init", "-q", "-b", "main")
    run_git(root, "config", "user.name", "Tester")
    run_git(root, "config", "user.email", "tester@example.invalid")
    _write(root, PAGE, "the page\n")
    _write(root, TRIED, f"{PAGE_PASSAGE}\n")
    _write(root, SOURCE, "the source\n")
    _commit(root)
    return root


def _write(vault: Path, name: str, content: str | bytes) -> None:
    path = vault / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)


def _commit(
    vault: Path,
    principal: Principal | None = None,
    operation: TransactionOperation = TransactionOperation.GUILLOTINE_VERDICT,
) -> str:
    run_git(vault, "add", "-A")
    body = [] if principal is None else ["-m", render_trailer_block(principal, operation)]
    run_git(vault, "commit", "-q", "--allow-empty", "-m", "a change", *body)
    return git_head_sha(vault)


def _drop(vault: Path, principal: Principal | None = None) -> str:
    """Leave no page of the topic citing anything: who applied a trial is read only for a loss."""
    for page in sorted((vault / TOPIC).glob("*.md")):
        page.write_text("Nothing is cited.\n", encoding="utf-8")
    return _commit(vault, principal)


def _passage(path: str, text: str, line_start: int = 1) -> Passage:
    return Passage(
        path=path,
        line_start=line_start,
        line_end=line_start + text.count("\n"),
        text=text,
        role=PassageRole.ASSERTS,
        strength="strong",
        modality="unqualified",
        risk="high",
        reason="it says so",
        suggested_action="retract",
        is_source=path.startswith("sources/"),
    )


def _record(
    verdict: Verdict = Verdict.RETRACT, *, applied: bool = True, also: Iterable[Passage] = ()
) -> str:
    """A trial's record as the guillotine itself writes it, with the passages ``also`` in it."""
    result = GuillotineResult(
        claim="The tide turns twice",
        normalized_claim="the tide turns twice",
        topic=TOPIC,
        recommendation=verdict,
        risk_score=70,
        summary="",
        passages=[
            _passage(TRIED, PAGE_PASSAGE),
            _passage(SOURCE, "Tides turn twice a day."),
            *also,
        ],
    )
    return json.dumps(render_report_json(result, "r.md", "r.diff", "r.json", dry_run=not applied))


def _object_id(vault: Path, name: str, commit: str = "HEAD") -> str:
    return run_git(vault, "rev-parse", f"{commit}:{name}").strip()


def _forget(vault: Path, object_id: str) -> None:
    (vault / ".git" / "objects" / object_id[:2] / object_id[2:]).unlink()


class _Asked(VaultVcs):
    """The vault's git, keeping what it was asked for: objects by id, last writers by path."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.asked: list[str] = []
        self.asked_who_wrote: list[str] = []

    def last_writer(self, commit: str, path: str) -> PathWriter | None:
        self.asked_who_wrote.append(path)
        return super().last_writer(commit, path)

    def read_objects(self, object_ids: Iterable[str]) -> dict[str, bytes | None]:
        ids = list(object_ids)
        self.asked += ids
        return super().read_objects(ids)


# --- the two snapshots ------------------------------------------------------------------------


def test_a_commit_is_read_as_its_parent_and_itself_with_line_ends_as_stored(vault: Path) -> None:
    parent = git_head_sha(vault)
    _write(vault, PAGE, "the page\r\nwith a line\r\n")
    _write(vault, f"{TOPIC}/new.md", "new\n")
    commit = _commit(vault)
    _write(vault, PAGE, "an edit that is not committed\n")

    change = ChangeReader(VaultVcs(vault)).commit(TOPIC, commit, parent)

    assert (change.topic, change.base.commit, change.after.commit) == (TOPIC, parent, commit)
    assert change.base.read(PAGE) == Text("the page\n")
    assert change.after.read(PAGE) == Text("the page\r\nwith a line\r\n")
    assert change.touched_paths == (f"{TOPIC}/new.md", PAGE)
    assert (change.trials, change.unreadable_trials) == ((), ())


def test_a_file_whose_text_cannot_be_had_says_why_and_the_others_are_read(vault: Path) -> None:
    _write(vault, f"{TOPIC}/binary.md", b"\xff\xfe not text")
    _write(vault, f"{TOPIC}/lost.md", "lost\n")
    os.symlink("page.md", vault / TOPIC / "link.md")
    parent = _commit(vault)
    commit = _commit(vault)
    _forget(vault, _object_id(vault, f"{TOPIC}/lost.md"))

    base = ChangeReader(VaultVcs(vault)).commit(TOPIC, commit, parent).base

    assert base.read(f"{TOPIC}/binary.md") == NotText(
        "the file is not UTF-8 text", b"\xff\xfe not text"
    )
    assert base.read(f"{TOPIC}/lost.md") == NotText("git can no longer read the file's content")
    assert isinstance(base.read(f"{TOPIC}/link.md"), NotText)
    assert base.read(PAGE) == Text("the page\n")


@pytest.mark.parametrize(
    ("stored", "body"),
    [
        (b"---\r\ntitle: \xe9\r\n---\r\nThe tide.\r\n", b"The tide.\r\n"),
        (b"---\ntitle: One\n---\nThe t\xefde.\n", b"The t\xefde.\n"),
        ("---\n---\nThe tide.\n".encode("utf-16"), "---\n---\nThe tide.\n".encode("utf-16")),
    ],
    ids=["in-the-frontmatter", "in-the-body", "another-encoding"],
)
def test_a_file_that_is_no_text_keeps_the_exact_bytes_of_its_body(
    vault: Path, stored: bytes, body: bytes
) -> None:
    _write(vault, SOURCE, stored)
    tip = _commit(vault)

    held = ChangeReader(VaultVcs(vault)).commit(TOPIC, tip, tip).after.read(SOURCE)

    assert held == NotText("the file is not UTF-8 text", body)


def test_a_damaged_file_of_another_topic_leaves_the_change_readable(vault: Path) -> None:
    damaged = "other-topic/page.md"
    _write(vault, damaged, os.urandom(2000).hex())
    parent = _commit(vault)
    _write(vault, PAGE, "changed\n")
    commit = _commit(vault)
    object_id = _object_id(vault, damaged)
    stored = vault / ".git" / "objects" / object_id[:2] / object_id[2:]
    content = stored.read_bytes()
    stored.chmod(0o644)
    stored.write_bytes(content[: len(content) // 2])

    change = ChangeReader(VaultVcs(vault)).commit(TOPIC, commit, parent)

    assert change.after.read(damaged) == NotText("git can no longer read the file's content")
    assert (change.base.read(PAGE), change.after.read(PAGE)) == (
        Text("the page\n"),
        Text("changed\n"),
    )


def test_nothing_below_a_dot_folder_and_nothing_but_pages_and_trials_is_asked_of_git(
    vault: Path,
) -> None:
    unread = [
        f"{TOPIC}/.knotica/canary/sealed.md",
        f"{TOPIC}/.knotica/loop-state.json",
        ".obsidian/note.md",
        f"{REPORTS}/.hidden.json",
        f"{REPORTS}/.hidden/a.json",
        f"{REPORTS}/{TRIAL}.diff",
        f"{TOPIC}/data.json",
        "other-topic/reports/guillotine/another.json",
    ]
    for name in unread:
        _write(vault, name, f"never read: {name}\n")
    _write(vault, RECORD, _record())
    parent = _commit(vault, PERSON)
    _write(vault, f"{TOPIC}/.knotica/canary/sealed.md", "never read, changed\n")
    _write(vault, PAGE, "changed\n")
    _write(vault, TRIED, "- The tide turns twice.\n")
    commit = _commit(vault)
    vcs = _Asked(vault)

    change = ChangeReader(vcs).commit(TOPIC, commit, parent)

    assert change.trials == (THE_TRIAL,)
    assert set(vcs.asked) == {
        _object_id(vault, PAGE, parent),
        _object_id(vault, PAGE, commit),
        _object_id(vault, TRIED, parent),
        _object_id(vault, TRIED, commit),
        _object_id(vault, SOURCE),
        _object_id(vault, RECORD),
    }


def test_a_file_that_did_not_change_is_read_once_in_a_whole_history(vault: Path) -> None:
    line = [git_head_sha(vault)]
    for text in ("two\n", "three\n", "two\n"):
        _write(vault, PAGE, text)
        line.append(_commit(vault))
    vcs = _Asked(vault)
    reader = ChangeReader(vcs)

    changes = [reader.commit(TOPIC, line[i + 1], line[i]) for i in range(3)]

    assert [change.after.read(PAGE) for change in changes] == [
        Text("two\n"),
        Text("three\n"),
        Text("two\n"),
    ]
    assert len(vcs.asked) == len(set(vcs.asked)) == 5


def test_a_commit_git_cannot_read_raises_one_error_that_does_not_say_where_the_vault_is(
    vault: Path,
) -> None:
    parent = git_head_sha(vault)
    _write(vault, PAGE, "changed\n")
    commit = _commit(vault)
    _forget(vault, run_git(vault, "rev-parse", f"{commit}^{{tree}}").strip())
    reader = ChangeReader(VaultVcs(vault))

    with pytest.raises(UnreadableChangeError) as raised:
        reader.commit(TOPIC, commit, parent)

    assert str(raised.value) == f"git cannot list the files of commit {commit[:12]}"


def test_reading_a_change_writes_nothing_and_answers_whatever_is_checked_out(vault: Path) -> None:
    _write(vault, RECORD, _record())
    parent = _commit(vault, PERSON)
    commit = _drop(vault)
    expected = ChangeReader(VaultVcs(vault)).commit(TOPIC, commit, parent)
    assert expected.trials == (THE_TRIAL,)
    run_git(vault, "checkout", "-q", "-b", "elsewhere", f"{parent}~1")
    _write(vault, PAGE, "an edit that is not committed\n")
    status = git_status_porcelain(vault)
    (vault / ".git" / "index.lock").write_bytes(b"")
    before = _every_file(vault)

    assert ChangeReader(VaultVcs(vault)).commit(TOPIC, commit, parent) == expected

    assert _every_file(vault) == before
    (vault / ".git" / "index.lock").unlink()
    assert git_status_porcelain(vault) == status


def _every_file(vault: Path) -> dict[str, bytes]:
    return {str(path): path.read_bytes() for path in vault.rglob("*") if path.is_file()}


# --- the trials on the base -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("principal", "applier"),
    [
        (PERSON, Person()),
        (AGENT, Another("agent", "worker-7")),
        (Principal("gate", "loop", "loop"), Another("gate", "loop")),
        (Principal("policy", "nightly", "loop"), Another("policy", "nightly")),
        (None, Unnamed()),
    ],
    ids=["person", "agent", "gate", "policy", "no-block"],
)
def test_an_applied_trial_names_who_applied_it(
    vault: Path, principal: Principal | None, applier: Applier
) -> None:
    _write(vault, RECORD, _record())
    parent = _commit(vault, principal)
    commit = _drop(vault, PERSON)

    change = ChangeReader(VaultVcs(vault)).commit(TOPIC, commit, parent)

    assert change.trials == (Trial(TRIAL, TrialVerdict.RETRACT, (PAGE_PASSAGE,), applier),)
    assert change.unreadable_trials == ()


def test_a_block_that_is_not_complete_names_no_one(vault: Path) -> None:
    _write(vault, RECORD, _record())
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-q", "-m", "by hand", "-m", "Knotica-Principal-Kind: human")
    parent = git_head_sha(vault)

    (trial,) = ChangeReader(VaultVcs(vault)).commit(TOPIC, _drop(vault), parent).trials

    assert trial.applier == Unnamed()


def test_a_trial_recorded_twice_is_the_last_writers_at_each_point_of_the_history(
    vault: Path,
) -> None:
    _write(vault, RECORD, _record(applied=False))
    dry_run = _commit(vault, AGENT)
    _write(vault, RECORD, _record())
    by_a_person = _commit(vault, PERSON)
    _write(vault, RECORD, _record(Verdict.DISPUTE))
    by_an_agent = _commit(vault, AGENT)
    last = _drop(vault)
    reader = ChangeReader(VaultVcs(vault))

    bases = [dry_run, by_a_person, by_an_agent]
    found = [reader.commit(TOPIC, last, base).trials for base in bases]

    assert found[0] == ()
    assert [trial.applier for trial in found[1]] == [Person()]
    assert [trial.applier for trial in found[2]] == [Another("agent", "worker-7")]


def _applier(vault: Path) -> Applier:
    """Who applied the one trial that stands at the newest commit; the vault is left as it was."""
    tip = git_head_sha(vault)
    (trial,) = ChangeReader(VaultVcs(vault)).commit(TOPIC, _drop(vault), tip).trials
    run_git(vault, "reset", "-q", "--hard", tip)
    return trial.applier


# --- a commit that wrote a trial's record and did not apply the trial -------------------------


@pytest.mark.parametrize("principal", [PERSON, AGENT], ids=["person", "agent"])
def test_a_commit_of_another_operation_applied_no_trial(vault: Path, principal: Principal) -> None:
    _write(vault, RECORD, _record())
    _commit(vault, principal, TransactionOperation.WRITE_PAGE)

    assert _applier(vault) == Unnamed()


def _a_person_writes_a_page(vault: Path) -> None:
    _write(vault, PAGE, "the page, longer\n")
    _commit(vault, PERSON, TransactionOperation.WRITE_PAGE)


def _an_agent_applies(vault: Path) -> None:
    _write(vault, RECORD, _record())
    _commit(vault, AGENT)


def test_an_agents_apply_fixed_up_into_a_persons_write_was_applied_by_no_one_known(
    vault: Path, tmp_path: Path
) -> None:
    _a_person_writes_a_page(vault)
    _an_agent_applies(vault)
    editor = tmp_path / "fix-up-the-second"
    editor.write_text(
        '#!/bin/sh\nsed "2s/^pick/fixup/" "$1" > "$1.new" && mv "$1.new" "$1"\n',
        encoding="utf-8",
    )
    editor.chmod(0o755)
    run_git(vault, "-c", f"sequence.editor='{editor}'", "rebase", "-q", "-i", "HEAD~2")
    message = run_git(vault, "log", "-1", "--format=%B")
    assert "agent" not in message, "only the person's block is left"

    assert _applier(vault) == Unnamed()


def test_a_trial_amended_into_a_persons_write_was_applied_by_no_one_known(vault: Path) -> None:
    _a_person_writes_a_page(vault)
    _write(vault, RECORD, _record())
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-q", "--amend", "--no-edit")

    assert _applier(vault) == Unnamed()


def test_a_person_who_changes_only_a_records_mode_did_not_apply_the_trial(vault: Path) -> None:
    _an_agent_applies(vault)
    assert _applier(vault) == Another("agent", "worker-7")
    (vault / RECORD).chmod(0o755)
    _commit(vault, PERSON, TransactionOperation.WRITE_PAGE)
    assert "100755" in run_git(vault, "ls-tree", "HEAD", RECORD)

    assert _applier(vault) == Unnamed()


def test_a_person_who_renames_a_record_did_not_apply_the_trial(vault: Path) -> None:
    _an_agent_applies(vault)
    run_git(vault, "mv", RECORD, f"{REPORTS}/renamed.json")
    _commit(vault, PERSON, TransactionOperation.WRITE_PAGE)

    assert _applier(vault) == Unnamed()


# --- trials applied by knotica's own operations -----------------------------------------------

CLAIM = "The tide always turns twice a day in every sea."


@pytest.fixture
def wiki(template_vault: Path) -> Path:
    """A vault as knotica makes one, with a page that makes the claim to be tried."""
    _write(template_vault, SOURCE, "the source\n")
    page = f"---\ntype: concept\n---\n\n# Tides\n\n{CLAIM} (rivera2021tides)\n"
    _write(template_vault, TRIED, page)
    _commit(template_vault, PERSON, TransactionOperation.WRITE_PAGE)
    return template_vault


def _apply(wiki: Path, principal: Principal, verdict: str = "retract") -> str:
    """Try the claim and apply the trial as the guillotine does; the path of its record."""
    store = LocalFSStore(wiki)
    result, diff = run_guillotine(store, wiki, CLAIM, topic=TOPIC, verdict=verdict)
    answer = apply_guillotine(store, wiki, result, diff, summary=CLAIM, principal=principal)
    assert "error" not in answer, answer
    return str(answer["json_path"])


@pytest.mark.parametrize(
    ("principal", "applier"),
    [(PERSON, Person()), (AGENT, Another("agent", "worker-7"))],
    ids=["person", "agent"],
)
def test_a_trial_the_guillotine_applied_names_who_applied_it(
    wiki: Path, principal: Principal, applier: Applier
) -> None:
    _apply(wiki, principal)

    assert _applier(wiki) == applier


def test_a_window_the_guillotine_cut_near_the_top_of_a_page_loses_its_frontmatter(
    wiki: Path,
) -> None:
    page = f"---\ntype: concept\nsources: [rivera2021tides]\n---\n\n{CLAIM} (rivera2021tides)\n"
    _write(wiki, TRIED, page)
    _commit(wiki, PERSON, TransactionOperation.WRITE_PAGE)
    record = json.loads((wiki / _apply(wiki, PERSON)).read_text(encoding="utf-8"))
    assert "---" in record["passages"][0]["text"], "the window reaches into the frontmatter"
    tip = git_head_sha(wiki)

    (trial,) = ChangeReader(VaultVcs(wiki)).commit(TOPIC, _drop(wiki), tip).trials

    assert (trial.passages, trial.unplaced) == ((f"\n{CLAIM} (rivera2021tides)",), ())


def test_a_trial_an_agent_applied_and_a_person_applied_again_is_the_persons(wiki: Path) -> None:
    by_the_agent = _apply(wiki, AGENT)

    # Another verdict: the same one within the same second would leave the record as it is.
    assert _apply(wiki, PERSON, "dispute") == by_the_agent, "both write one record"

    assert _applier(wiki) == Person()


def test_a_person_whose_repair_restores_an_agents_trial_did_not_apply_it(
    wiki: Path, tmp_path: Path
) -> None:
    record = _apply(wiki, AGENT)
    applied = (wiki / record).read_bytes()
    upstream = tmp_path / "upstream.git"
    run_git(tmp_path, "init", "-q", "--bare", str(upstream))
    run_git(wiki, "remote", "add", "origin", str(upstream))
    run_git(wiki, "push", "-q", "-u", "origin", "HEAD")
    (wiki / record).unlink()
    _commit(wiki)
    # With a person's commit on top, the repair restores the file; without one, it moves the
    # branch back to the agent's own commit.
    _a_person_writes_a_page(wiki)
    store = LocalFSStore(wiki)

    plan = unattended_repair.preview(store, wiki)
    unattended_repair.apply(store, wiki, plan_id=plan["plan_id"], principal=PERSON)

    assert (wiki / record).read_bytes() == applied, "the repair put the record back"
    assert _applier(wiki) == Unnamed()


# --- which trials stand on the base, and which cannot be read ---------------------------------


def test_a_trial_the_change_itself_brings_is_not_on_its_base(vault: Path) -> None:
    parent = git_head_sha(vault)
    _write(vault, RECORD, _record())
    commit = _commit(vault, PERSON)

    assert ChangeReader(VaultVcs(vault)).commit(TOPIC, commit, parent).trials == ()


def test_trials_come_in_the_order_of_their_names_each_with_its_own_verdict(vault: Path) -> None:
    _write(vault, f"{REPORTS}/b.json", _record(Verdict.RETRACT))
    _write(vault, f"{REPORTS}/a.json", _record(Verdict.DISPUTE))
    parent = _commit(vault, PERSON)

    trials = ChangeReader(VaultVcs(vault)).commit(TOPIC, _drop(vault), parent).trials

    assert [(trial.name, trial.verdict) for trial in trials] == [
        ("a", TrialVerdict.DISPUTE),
        ("b", TrialVerdict.RETRACT),
    ]


def _the_trial(vault: Path, *also: Passage) -> Trial:
    """The one trial, as it is read once a person has applied it with the passages ``also``."""
    _write(vault, RECORD, _record(also=also))
    tip = _commit(vault, PERSON)
    (trial,) = ChangeReader(VaultVcs(vault)).commit(TOPIC, _drop(vault), tip).trials
    return trial


def test_a_trial_keeps_only_the_passages_of_the_topics_pages(vault: Path) -> None:
    no_pages = (f"{TOPIC}/SCHEMA.md", f"{REPORTS}/an-earlier-trial.md", "other-topic/page.md")
    for path in no_pages:
        _write(vault, path, "The tide turns.\n")

    trial = _the_trial(vault, *(_passage(path, "The tide turns.") for path in no_pages))

    assert (trial.passages, trial.unplaced) == ((PAGE_PASSAGE,), ())


def test_a_trial_keeps_the_passage_of_a_page_that_is_gone_since(vault: Path) -> None:
    _the_trial(vault)
    (vault / TRIED).unlink()
    _write(vault, PAGE, "Said elsewhere (rivera2021tides).\n")
    parent = _commit(vault, PERSON, TransactionOperation.WRITE_PAGE)

    (trial,) = ChangeReader(VaultVcs(vault)).commit(TOPIC, _drop(vault), parent).trials

    assert trial == THE_TRIAL


def test_who_applied_a_trial_is_asked_only_when_it_could_clear_a_loss_of_the_change(
    vault: Path,
) -> None:
    other = f"sources/{TOPIC}/okafor2019salt.md"
    _write(vault, other, "The salt.\n")
    _write(vault, f"{TOPIC}/salt.md", "- Salt stays (okafor2019salt).\n")
    _write(vault, RECORD, _record())
    _write(vault, f"{REPORTS}/it-stands.json", _record(Verdict.KEEP))
    tried = _commit(vault, PERSON)
    _write(vault, PAGE, "no citation goes\n")
    nothing_lost = _commit(vault)
    _write(vault, f"{TOPIC}/salt.md", "- Salt stays.\n")
    another_lost = _commit(vault)
    lost = _drop(vault)
    vcs = _Asked(vault)
    reader = ChangeReader(vcs)

    before = [
        reader.commit(TOPIC, nothing_lost, tried),
        reader.commit(TOPIC, another_lost, nothing_lost),
    ]
    assert [change.trials for change in before] == [(), ()]
    assert vcs.asked_who_wrote == []

    assert reader.commit(TOPIC, lost, another_lost).trials == (THE_TRIAL,)
    assert vcs.asked_who_wrote == [RECORD]


# --- what of a trial's window is the page's text ----------------------------------------------

FRONTED = "---\nsources:\n  - rivera2021tides\nnote: tides\n---\n\n# Tides\n\n- It turns.\n"
LEFT_OPEN = "---\nsources:\n  - rivera2021tides\n# Tides\n"
RULED = "- It turns.\n- rivera2021tides\n---\nMore.\n"


def _window(page: str, first: int, last: int) -> str:
    return "\n".join(page.splitlines()[first - 1 : last])


@pytest.mark.parametrize(
    ("page", "lines", "kept"),
    [
        pytest.param(FRONTED, (1, 4), "", id="only-frontmatter"),
        pytest.param(FRONTED, (3, 5), "", id="up-to-the-closing-fence"),
        pytest.param(FRONTED, (3, 7), "\n# Tides", id="across-the-closing-fence"),
        pytest.param(FRONTED, (6, 9), "\n# Tides\n\n- It turns.", id="right-below-the-frontmatter"),
        pytest.param(FRONTED, (7, 9), "# Tides\n\n- It turns.", id="further-below"),
        pytest.param(FRONTED.replace("\n", "\r\n"), (3, 7), "\n# Tides", id="other-line-ends"),
        pytest.param(LEFT_OPEN, (1, 4), LEFT_OPEN.rstrip(), id="a-fence-that-is-never-closed"),
        pytest.param(RULED, (1, 4), RULED.rstrip(), id="items-above-a-rule"),
    ],
)
def test_a_trials_window_is_cut_where_its_pages_frontmatter_ends(
    vault: Path, page: str, lines: tuple[int, int], kept: str
) -> None:
    first, last = lines
    _write(vault, PAGE, page)

    trial = _the_trial(vault, _passage(PAGE, _window(page, first, last), first))

    assert (trial.passages, trial.unplaced) == ((PAGE_PASSAGE, kept), ())


@pytest.mark.parametrize(
    "committed",
    [
        pytest.param(FRONTED.replace("note: tides\n", ""), id="edited-and-not-committed"),
        pytest.param("---\n", id="shorter"),
        pytest.param(b"\xff" + FRONTED.encode(), id="no-text"),
        pytest.param(None, id="never-committed"),
    ],
)
def test_a_window_its_page_does_not_hold_where_the_record_says_is_kept_apart(
    vault: Path, committed: str | bytes | None
) -> None:
    edited = f"{TOPIC}/edited.md"
    if committed is not None:
        _write(vault, edited, committed)
    window = _window(FRONTED, 3, 7)

    trial = _the_trial(vault, _passage(edited, window, 3))

    assert (trial.passages, trial.unplaced) == ((PAGE_PASSAGE,), (window,))


def test_a_window_is_cut_by_the_page_as_it_was_when_the_trial_was_applied(vault: Path) -> None:
    _write(vault, PAGE, FRONTED)
    _the_trial(vault, _passage(PAGE, _window(FRONTED, 3, 7), 3))
    _write(vault, PAGE, "Another text (rivera2021tides).\n")
    parent = _commit(vault, PERSON, TransactionOperation.WRITE_PAGE)

    (trial,) = ChangeReader(VaultVcs(vault)).commit(TOPIC, _drop(vault), parent).trials

    assert (trial.passages, trial.unplaced) == ((PAGE_PASSAGE, "\n# Tides"), ())


def _without(field: str) -> str:
    record = json.loads(_record())
    del record[field]
    return json.dumps(record)


@pytest.mark.parametrize(
    "content",
    [
        "{ not json",
        "[]",
        "[" * 100_000,
        _record().replace("RETRACT", "BURN"),
        _record().replace('"applied"', '"perhaps"'),
        _without("passages"),
        _without("status"),
        b"\xff\xfe",
    ],
    ids=[
        "not-json",
        "not-an-object",
        "nested-without-end",
        "unknown-verdict",
        "unknown-status",
        "no-passages",
        "no-status",
        "not-text",
    ],
)
def test_a_record_that_cannot_be_parsed_is_remembered_by_name(
    vault: Path, content: str | bytes
) -> None:
    _write(vault, RECORD, content)
    _write(vault, f"{REPORTS}/sound.json", _record())
    parent = _commit(vault, PERSON)

    change = ChangeReader(VaultVcs(vault)).commit(TOPIC, _drop(vault), parent)

    assert change.unreadable_trials == (TRIAL,)
    assert [trial.name for trial in change.trials] == ["sound"]


def test_a_record_git_cannot_give_is_remembered_by_name(vault: Path) -> None:
    _write(vault, RECORD, _record())
    os.symlink(f"{TRIAL}.json", vault / REPORTS / "link.json")
    parent = _commit(vault, PERSON)
    commit = _commit(vault)
    _forget(vault, _object_id(vault, RECORD))

    change = ChangeReader(VaultVcs(vault)).commit(TOPIC, commit, parent)

    assert (change.trials, change.unreadable_trials) == ((), (TRIAL, "link"))


def test_a_dry_run_clears_nothing_so_the_rest_of_its_record_need_not_parse(vault: Path) -> None:
    _write(vault, RECORD, '{"status": "dry-run", "recommendation": "BURN"}')
    parent = _commit(vault, PERSON)

    change = ChangeReader(VaultVcs(vault)).commit(TOPIC, _commit(vault), parent)

    assert (change.trials, change.unreadable_trials) == ((), ())


def test_a_trial_whose_history_cannot_be_read_is_remembered_by_name(vault: Path) -> None:
    first_tree = run_git(vault, "rev-parse", "HEAD^{tree}").strip()
    _write(vault, RECORD, _record())
    _commit(vault, PERSON)
    _write(vault, PAGE, "changed\n")
    parent = _commit(vault)
    commit = _drop(vault)
    _forget(vault, first_tree)

    change = ChangeReader(VaultVcs(vault)).commit(TOPIC, commit, parent)

    assert (change.trials, change.unreadable_trials) == ((), (TRIAL,))
    assert change.base.read(PAGE) == Text("changed\n")
