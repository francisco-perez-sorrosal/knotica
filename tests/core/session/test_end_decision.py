"""The decision to end a session, and the dry run that answers it without writing.

``end`` refuses by argument first (the entry's own rules, the topic, the journal, the writer floor,
the four cases of an outcome against an open claim), and only then asks which of the five
conditions of an unclean exit hold. The dry run answers every condition that holds, the entry it
would append, what it would do to the claim and the notes, and writes nothing.
"""

from __future__ import annotations

import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from support.vault import run_git

from knotica.core import branch_namespaces as names
from knotica.core import format_level
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.operations.progress_append import append_progress
from knotica.core.principal import Principal
from knotica.core.progress_journal import journal_path
from knotica.core.session.checkout import CheckoutFacts, OffDefaultBranch
from knotica.core.session.claim import ClaimName, claim
from knotica.core.session.end import Exit, Finding, OpenClaim, end, judge_exit
from knotica.core.session.work_item import Outcome, UncleanCondition, WorkItemName
from knotica.core.vcs import GitError, VaultVcs
from knotica.store import LocalFSStore

TOPIC = "agentic-systems"
ITEM = "the-item"
GOALS_RECORD = f"{TOPIC}/.knotica/goals.json"
NOON = datetime(2026, 12, 16, 12, 0, 0, tzinfo=UTC)
OWNER = Principal("human", "owner", "cli")
MODES = ["dry-run", "apply"]
LISTED_PATHS = 10
CLEAN = CheckoutFacts(
    off_default=None, merge_in_progress=False, unmerged_paths=(), topic_changes=()
)


def _end(
    vault: Path,
    *,
    item: str = "",
    outcome: Outcome | None = None,
    mode: str = "dry-run",
    title: str = "Closed the item",
    body: str = "Both keys cited.\n",
    topic: str = TOPIC,
) -> dict[str, Any]:
    return end(
        LocalFSStore(vault),
        vault,
        topic,
        title,
        body,
        item,
        outcome,
        mode=mode,
        clock=lambda: NOON,
        principal=OWNER,
    )


def _refusal(vault: Path, **arguments: Any) -> KnoticaError:
    with pytest.raises(KnoticaError) as refused:
        _end(vault, **arguments)
    return refused.value


def _claimed(vault: Path, item: str = ITEM, *, commits: int = 0) -> tuple[str, Path]:
    """An open claim of ``item`` through the claim step itself, holding ``commits`` commits."""
    answer = claim(LocalFSStore(vault), vault, TOPIC, item, mode="apply")
    copy = Path(answer["copy"])
    for number in range(commits):
        _commit_in(copy, f"{TOPIC}/claimed-{number}.md", f"claimed {number}\n")
    return answer["candidate"], copy


def _commit_in(checkout: Path, relative: str, text: str) -> None:
    (checkout / relative).parent.mkdir(parents=True, exist_ok=True)
    (checkout / relative).write_text(text, encoding="utf-8")
    run_git(checkout, "add", "--", relative)
    run_git(checkout, "commit", "-q", "-m", f"by hand: {relative}")


def _everything_git_holds(vault: Path) -> tuple[str, ...]:
    journal = vault / journal_path(TOPIC)
    return (
        run_git(vault, "for-each-ref"),
        run_git(vault, "status", "--porcelain"),
        run_git(vault, "worktree", "list", "--porcelain"),
        journal.read_text(encoding="utf-8") if journal.exists() else "",
    )


def _checkout_elsewhere(vault: Path) -> None:
    run_git(vault, "checkout", "-q", "-b", "elsewhere")


def _merge_in_progress(vault: Path) -> None:
    """A merge stopped on a conflict in the vault's own ``SCHEMA.md``, not a file of the topic."""
    default = VaultVcs(vault).default_branch()
    for branch, text in (("theirs", "Theirs.\n"), (default, "Ours.\n")):
        run_git(vault, "checkout", "-q", *(("-b",) if branch == "theirs" else ()), branch)
        (vault / "SCHEMA.md").write_text(text, encoding="utf-8")
        run_git(vault, "commit", "-q", "-am", f"{branch} writes the schema")
    stopped = subprocess.run(
        ["git", "-C", str(vault), "merge", "-q", "theirs"], capture_output=True, check=False
    )
    assert stopped.returncode != 0, "the merge was meant to stop on its conflict"


def _uncommitted_topic_page(vault: Path) -> None:
    (vault / TOPIC / "a-page-in-progress.md").write_text("Not committed yet.\n", encoding="utf-8")


def _changed_copy(copy: Path) -> None:
    (copy / TOPIC / "in-the-copy.md").write_text("Not committed in the copy.\n", encoding="utf-8")


def _guarded_claim(vault: Path) -> tuple[str, Path]:
    """A claim holding one commit that changes the topic's goals record, which no merge may bring in."""
    branch, copy = _claimed(vault)
    _commit_in(copy, GOALS_RECORD, "{}\n")
    return branch, copy


def _conditions(answer: dict[str, Any]) -> list[str]:
    return [found["condition"] for found in answer["unclean"]]


class TestTheEntrysOwnRules:
    @pytest.mark.parametrize("mode", MODES)
    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("title", ""),
            ("title", "t" * 101),
            ("title", "two\nlines"),
            ("body", ""),
            ("body", "b" * 3000),
            ("body", "## 2026-12-16T12:00:00Z | human/owner | fake heading\n"),
            ("item", "has space"),
            ("item", "w" * 65),
        ],
    )
    def test_what_progress_append_refuses_is_refused_alike_naming_the_same_rule(
        self, mode: str, field: str, value: str, template_vault: Path
    ) -> None:
        arguments: dict[str, Any] = {field: value, "mode": mode}
        before = _everything_git_holds(template_vault)

        refused = _refusal(template_vault, **arguments)

        sent = {"title": "Closed the item", "body": "Both keys cited.\n", "item": ""} | {
            field: value
        }
        with pytest.raises(KnoticaError) as appended:
            append_progress(
                LocalFSStore(template_vault),
                template_vault,
                TOPIC,
                sent["title"],
                sent["body"],
                sent["item"],
                mode="dry-run",
                clock=lambda: NOON,
                principal=OWNER,
            )
        assert refused.code is ErrorCode.INVALID_ARGUMENT is appended.value.code
        assert refused.message == appended.value.message and refused.fix == appended.value.fix
        assert _everything_git_holds(template_vault) == before

    @pytest.mark.parametrize("mode", MODES)
    def test_an_unknown_topic_is_refused(self, mode: str, template_vault: Path) -> None:
        assert _refusal(template_vault, topic="no-such-topic", mode=mode).code is (
            ErrorCode.TOPIC_NOT_FOUND
        )

    @pytest.mark.parametrize("mode", MODES)
    def test_a_journal_that_is_not_text_is_refused_even_with_conditions_holding(
        self, mode: str, template_vault: Path
    ) -> None:
        (template_vault / journal_path(TOPIC)).write_bytes(b"\xff\xfe not text")

        refused = _refusal(template_vault, mode=mode)

        assert refused.code is ErrorCode.RECORD_UNREADABLE

    @pytest.mark.parametrize("mode", MODES)
    def test_a_build_below_the_vaults_writer_floor_is_refused_writing_nothing(
        self, mode: str, template_vault: Path
    ) -> None:
        above = int(format_level.FORMAT_LEVEL) + 1
        (template_vault / ".knotica" / "format.json").write_text(
            json.dumps({"writer_floor": above}), encoding="utf-8"
        )
        before = _everything_git_holds(template_vault)

        assert _refusal(template_vault, mode=mode).code is ErrorCode.WRITER_FLOOR
        assert _everything_git_holds(template_vault) == before

    def test_a_mode_that_is_neither_of_the_two_is_refused(self, template_vault: Path) -> None:
        assert _refusal(template_vault, mode="preview").code is ErrorCode.INVALID_ARGUMENT

    @pytest.mark.parametrize("mode", MODES)
    def test_an_argument_refusal_comes_before_any_condition_is_reported(
        self, mode: str, template_vault: Path
    ) -> None:
        _checkout_elsewhere(template_vault)
        _uncommitted_topic_page(template_vault)

        refused = _refusal(template_vault, title="", mode=mode)

        assert refused.code is ErrorCode.INVALID_ARGUMENT


class TestTheOutcomeAgainstTheOpenClaim:
    @pytest.mark.parametrize("mode", MODES)
    def test_a_claimed_item_with_no_outcome_is_refused_naming_both_outcomes(
        self, mode: str, template_vault: Path
    ) -> None:
        branch, _ = _claimed(template_vault, commits=3)
        before = _everything_git_holds(template_vault)

        refused = _refusal(template_vault, item=ITEM, mode=mode)

        assert refused.code is ErrorCode.INVALID_ARGUMENT
        text = f"{refused.message} {refused.fix}"
        assert branch in text and "publish" in text and "keep_open" in text
        assert _everything_git_holds(template_vault) == before

    @pytest.mark.parametrize("mode", MODES)
    def test_the_refusal_of_a_claimed_item_with_no_outcome_reads_no_commit_of_the_claim(
        self, mode: str, template_vault: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        branch, _ = _claimed(template_vault, commits=3)

        def unreadable(self: VaultVcs, ref: str) -> None:
            raise GitError(f"the commits of {ref} cannot be read")

        monkeypatch.setattr(VaultVcs, "branch_work", unreadable)

        refused = _refusal(template_vault, item=ITEM, mode=mode)

        assert refused.code is ErrorCode.INVALID_ARGUMENT
        assert branch in refused.message

    @pytest.mark.parametrize("mode", MODES)
    @pytest.mark.parametrize("outcome", list(Outcome))
    @pytest.mark.parametrize("item", ["", "a-name-nobody-claimed"])
    def test_an_outcome_with_no_open_claim_to_act_on_is_refused_saying_so(
        self, mode: str, outcome: Outcome, item: str, template_vault: Path
    ) -> None:
        _claimed(template_vault, "another-item")
        before = _everything_git_holds(template_vault)

        refused = _refusal(template_vault, item=item, outcome=outcome, mode=mode)

        assert refused.code is ErrorCode.INVALID_ARGUMENT
        assert "no open claim" in f"{refused.message} {refused.fix}"
        assert _everything_git_holds(template_vault) == before

    @pytest.mark.parametrize("item", ["", "a-name-nobody-claimed"])
    def test_with_no_claim_and_no_outcome_the_end_goes_on_and_moves_no_branch(
        self, item: str, template_vault: Path
    ) -> None:
        answer = _end(template_vault, item=item)

        assert answer["claim"] == {"result": "none"}
        assert answer["unclean"] == [] and answer["notes"] == []

    def test_the_item_matches_an_open_claim_whatever_the_letter_case(
        self, template_vault: Path
    ) -> None:
        branch, _ = _claimed(template_vault, "The-Item", commits=0)

        answer = _end(template_vault, item="THE-item", outcome=Outcome.KEEP_OPEN)

        assert answer["claim"]["candidate"] == branch

    def test_a_claim_of_a_topic_whose_name_starts_alike_is_not_this_topics(
        self, template_vault: Path
    ) -> None:
        run_git(template_vault, "branch", names.claim_branch("agentic", ITEM))

        refused = _refusal(template_vault, item=ITEM, outcome=Outcome.PUBLISH)

        assert "no open claim" in refused.message

    def test_a_name_the_journal_accepts_and_a_branch_cannot_carry_names_no_claim(
        self, template_vault: Path
    ) -> None:
        assert _end(template_vault, item="two..dots")["claim"] == {"result": "none"}
        refused = _refusal(template_vault, item="two..dots", outcome=Outcome.PUBLISH)
        assert "no open claim" in refused.message


@pytest.mark.parametrize(
    ("condition", "outcome"),
    [(1, Outcome.PUBLISH), (1, Outcome.KEEP_OPEN)]
    + [(2, Outcome.PUBLISH), (2, Outcome.KEEP_OPEN)]
    + [(3, Outcome.PUBLISH), (3, Outcome.KEEP_OPEN)]
    + [(4, Outcome.PUBLISH), (4, Outcome.KEEP_OPEN)]
    + [(5, Outcome.PUBLISH)],
)
class TestEachConditionAlone:
    def test_the_dry_run_answers_it_with_its_fix_and_writes_nothing(
        self, condition: int, outcome: Outcome, template_vault: Path
    ) -> None:
        _build(template_vault, condition)
        before = _everything_git_holds(template_vault)

        answer = _end(template_vault, item=ITEM, outcome=outcome)

        assert _conditions(answer) == [list(UncleanCondition)[condition - 1].value]
        found = answer["unclean"][0]
        assert found["message"].strip() and found["fix"].strip()
        assert answer["mode"] == "dry-run" and answer["committed"] is False
        assert _everything_git_holds(template_vault) == before


def _build(vault: Path, condition: int) -> None:
    """A vault in which only condition ``condition`` of the unclean exit holds, with ITEM claimed."""
    if condition == 5:
        _guarded_claim(vault)
        return
    _, copy = _claimed(vault, commits=1)
    {
        1: lambda: _checkout_elsewhere(vault),
        2: lambda: _merge_in_progress(vault),
        3: lambda: _uncommitted_topic_page(vault),
        4: lambda: _changed_copy(copy),
    }[condition]()


class TestWhatEachConditionSays:
    def test_the_checkout_off_its_default_branch_names_the_branch_and_the_one_to_return_to(
        self, template_vault: Path
    ) -> None:
        _checkout_elsewhere(template_vault)
        default = VaultVcs(template_vault).default_branch()

        found = _end(template_vault)["unclean"][0]

        assert "elsewhere" in found["message"] and default in found["fix"]
        assert "count" not in found and "paths" not in found

    def test_a_detached_checkout_is_off_the_default_branch_too(self, template_vault: Path) -> None:
        run_git(template_vault, "checkout", "-q", "--detach")

        found = _end(template_vault)["unclean"][0]

        assert found["condition"] == "off_default_branch" and "detached" in found["message"]

    def test_a_merge_in_progress_is_one_condition_with_the_merge_to_finish_or_abort(
        self, template_vault: Path
    ) -> None:
        _merge_in_progress(template_vault)

        found = _end(template_vault)["unclean"]

        assert [one["condition"] for one in found] == ["merge_in_progress"]
        assert "merge --abort" in found[0]["fix"] and "SCHEMA.md" in found[0]["message"]

    def test_uncommitted_topic_files_are_counted_and_the_first_ten_listed(
        self, template_vault: Path
    ) -> None:
        for number in range(LISTED_PATHS + 2):
            (template_vault / TOPIC / f"new-{number:02d}.md").write_text("x\n", encoding="utf-8")

        found = _end(template_vault)["unclean"][0]

        assert found["condition"] == "uncommitted_changes" and found["count"] == 12
        assert found["paths"] == [f"{TOPIC}/new-{number:02d}.md" for number in range(LISTED_PATHS)]

    def test_one_uncommitted_topic_file_holds_changes_and_several_hold_them(
        self, template_vault: Path
    ) -> None:
        (template_vault / TOPIC / "new-00.md").write_text("x\n", encoding="utf-8")
        one = _end(template_vault)["unclean"][0]["message"]
        (template_vault / TOPIC / "new-01.md").write_text("x\n", encoding="utf-8")
        two = _end(template_vault)["unclean"][0]["message"]

        assert one.startswith(f"1 file of {TOPIC} holds changes not committed")
        assert two.startswith(f"2 files of {TOPIC} hold changes not committed")

    def test_the_copys_changed_deleted_and_new_files_are_all_counted_and_an_ignored_one_is_not(
        self, template_vault: Path
    ) -> None:
        _, copy = _claimed(template_vault, commits=1)
        (copy / TOPIC / "claimed-0.md").write_text("changed\n", encoding="utf-8")
        _commit_in(copy, f"{TOPIC}/to-delete.md", "x\n")
        (copy / TOPIC / "to-delete.md").unlink()
        (copy / TOPIC / "brand-new.md").write_text("new\n", encoding="utf-8")
        ignored = copy / TOPIC / ".obsidian"
        ignored.mkdir(parents=True)
        (ignored / "workspace.json").write_text("{}\n", encoding="utf-8")

        found = _end(template_vault, item=ITEM, outcome=Outcome.KEEP_OPEN)["unclean"][0]

        assert found["condition"] == "claim_uncommitted" and found["count"] == 3
        assert sorted(found["paths"]) == sorted(
            f"{TOPIC}/{name}" for name in ("claimed-0.md", "to-delete.md", "brand-new.md")
        )
        assert str(copy) in found["message"]

    def test_the_guarded_files_are_named_with_what_the_guard_calls_them(
        self, template_vault: Path
    ) -> None:
        _guarded_claim(template_vault)

        found = _end(template_vault, item=ITEM, outcome=Outcome.PUBLISH)["unclean"][0]

        assert found["condition"] == "merge_guarded_files" and found["count"] == 1
        assert found["paths"] == [GOALS_RECORD]
        assert "goals record" in found["message"] and "keep_open" in found["fix"]

    def test_three_conditions_at_once_are_all_named_in_the_lists_order(
        self, template_vault: Path
    ) -> None:
        _guarded_claim(template_vault)
        _uncommitted_topic_page(template_vault)
        _checkout_elsewhere(template_vault)

        answer = _end(template_vault, item=ITEM, outcome=Outcome.PUBLISH)

        assert _conditions(answer) == [
            "off_default_branch",
            "uncommitted_changes",
            "merge_guarded_files",
        ]


class TestTheGuardedFilesUnderKeepOpen:
    def test_they_are_a_note_naming_the_files_and_the_fix_and_no_condition(
        self, template_vault: Path
    ) -> None:
        _guarded_claim(template_vault)
        before = _everything_git_holds(template_vault)

        answer = _end(template_vault, item=ITEM, outcome=Outcome.KEEP_OPEN)

        assert answer["unclean"] == []
        (note,) = answer["notes"]
        assert note["note"] == "merge_guarded_files" and note["paths"] == [GOALS_RECORD]
        assert note["count"] == 1 and "before publishing" in note["fix"]
        assert answer["claim"]["result"] == "kept_open"
        assert _everything_git_holds(template_vault) == before

    def test_a_claim_changing_no_guarded_file_gives_no_note(self, template_vault: Path) -> None:
        _claimed(template_vault, commits=2)

        assert _end(template_vault, item=ITEM, outcome=Outcome.KEEP_OPEN)["notes"] == []


class TestWhatNeverRefusesAnEnd:
    def test_another_topics_uncommitted_change(self, template_vault: Path) -> None:
        (template_vault / "other-topic").mkdir()
        (template_vault / "other-topic" / "page.md").write_text("x\n", encoding="utf-8")

        assert _end(template_vault)["unclean"] == []

    def test_a_file_git_ignores_in_the_topic(self, template_vault: Path) -> None:
        folder = template_vault / TOPIC / ".obsidian"
        folder.mkdir(parents=True)
        (folder / "workspace.json").write_text("{}\n", encoding="utf-8")

        assert _end(template_vault)["unclean"] == []

    def test_commits_not_pushed(self, template_vault: Path, tmp_path: Path) -> None:
        remote = tmp_path / "remote.git"
        run_git(tmp_path, "init", "-q", "--bare", str(remote))
        default = VaultVcs(template_vault).default_branch()
        run_git(template_vault, "remote", "add", "origin", str(remote))
        run_git(template_vault, "push", "-q", "-u", "origin", default)
        _commit_in(template_vault, f"{TOPIC}/not-pushed.md", "x\n")

        assert _end(template_vault)["unclean"] == []

    def test_a_lint_violation_committed_in_the_topic(self, template_vault: Path) -> None:
        _commit_in(
            template_vault, f"{TOPIC}/broken.md", "A page with no front matter [[nowhere]]\n"
        )

        assert _end(template_vault)["unclean"] == []

    def test_a_failing_goal(self, template_vault: Path) -> None:
        _commit_in(
            template_vault,
            GOALS_RECORD,
            json.dumps({"goals": [{"id": "g-001", "status": "approved"}]}),
        )

        assert _end(template_vault)["unclean"] == []


class TestTheDryRunsAnswer:
    def test_the_entry_is_the_one_apply_would_append_and_nothing_is_committed(
        self, template_vault: Path
    ) -> None:
        answer = _end(template_vault, item="g-001", title="Closed g-001", body="Two keys.\n")

        assert answer["topic"] == TOPIC and answer["mode"] == "dry-run"
        assert answer["committed"] is False and answer["commit"] is None
        assert answer["entry"] == {
            "id": "2026-12-16T12:00:00Z",
            "at": "2026-12-16T12:00:00Z",
            "principal": {"kind": "human", "id": "owner", "surface": "cli"},
            "title": "Closed g-001",
            "work_item": "g-001",
            "body": "Two keys.\n",
        }

    def test_the_entry_is_the_one_progress_append_would_answer(self, template_vault: Path) -> None:
        appended = append_progress(
            LocalFSStore(template_vault),
            template_vault,
            TOPIC,
            "Closed the item",
            "Both keys cited.\n",
            "",
            mode="dry-run",
            clock=lambda: NOON,
            principal=OWNER,
        )

        assert _end(template_vault)["entry"] == appended["entry"]

    def test_the_entry_is_answered_with_conditions_holding_too(self, template_vault: Path) -> None:
        _checkout_elsewhere(template_vault)

        answer = _end(template_vault)

        assert answer["unclean"] and answer["entry"]["title"] == "Closed the item"

    def test_the_entrys_id_takes_the_first_free_suffix_of_the_journal(
        self, template_vault: Path
    ) -> None:
        stored = "## 2026-12-16T12:00:00Z | human/owner | Earlier\n\nBody.\n"
        (template_vault / journal_path(TOPIC)).write_text(stored, encoding="utf-8")

        assert _end(template_vault)["entry"]["id"] == "2026-12-16T12:00:00Z-2"

    def test_the_answer_is_the_same_on_a_second_call(self, template_vault: Path) -> None:
        _claimed(template_vault, commits=1)

        assert _end(template_vault, item=ITEM, outcome=Outcome.PUBLISH) == _end(
            template_vault, item=ITEM, outcome=Outcome.PUBLISH
        )


class TestWhatBecomesOfTheClaim:
    def test_publishing_a_claim_with_commits_names_the_published_branch_it_would_take(
        self, template_vault: Path
    ) -> None:
        branch, _ = _claimed(template_vault, commits=2)
        tip = VaultVcs(template_vault).ref_sha(branch)

        answer = _end(template_vault, item=ITEM, outcome=Outcome.PUBLISH)

        assert answer["claim"] == {
            "result": "published",
            "work_item": ITEM,
            "candidate": branch,
            "commits": 2,
            "published_branch": names.published_branch(TOPIC, ITEM, tip),
        }

    def test_publishing_a_claim_with_no_commit_would_remove_it(self, template_vault: Path) -> None:
        branch, _ = _claimed(template_vault)

        assert _end(template_vault, item=ITEM, outcome=Outcome.PUBLISH)["claim"] == {
            "result": "removed",
            "work_item": ITEM,
            "candidate": branch,
            "commits": 0,
        }

    @pytest.mark.parametrize("commits", [0, 3])
    def test_keeping_a_claim_open_leaves_it_as_it_is(
        self, commits: int, template_vault: Path
    ) -> None:
        branch, _ = _claimed(template_vault, commits=commits)

        assert _end(template_vault, item=ITEM, outcome=Outcome.KEEP_OPEN)["claim"] == {
            "result": "kept_open",
            "work_item": ITEM,
            "candidate": branch,
            "commits": commits,
        }

    def test_a_claim_whose_copy_was_removed_by_hand_has_no_copy_to_hold_a_condition(
        self, template_vault: Path
    ) -> None:
        _, copy = _claimed(template_vault, commits=1)
        run_git(template_vault, "worktree", "remove", "--force", str(copy))

        answer = _end(template_vault, item=ITEM, outcome=Outcome.PUBLISH)

        assert answer["unclean"] == [] and answer["claim"]["result"] == "published"


class TestJudgeExit:
    """The pure part: the five conditions from the facts, and condition 5 only under publish."""

    @staticmethod
    def _claim(**facts: Any) -> OpenClaim:
        defaults: dict[str, Any] = {
            "name": ClaimName(WorkItemName(ITEM), names.claim_branch(TOPIC, ITEM)),
            "tip": "0" * 40,
            "commits": 1,
            "copy": Path("/copy"),
            "copy_changes": (),
            "guarded": (),
        }
        return OpenClaim(**(defaults | facts))

    def _judge(
        self,
        checkout: CheckoutFacts = CLEAN,
        claim: OpenClaim | None = None,
        outcome: Outcome | None = None,
    ) -> Exit:
        return judge_exit(TOPIC, "main", checkout, claim, outcome)

    def test_a_clean_world_has_no_condition_and_no_note(self) -> None:
        assert self._judge() == Exit((), ())

    def test_all_five_hold_in_the_lists_order(self) -> None:
        checkout = CheckoutFacts(OffDefaultBranch("x"), True, ("index.md",), (f"{TOPIC}/a.md",))
        claim = self._claim(
            copy_changes=(f"{TOPIC}/b.md",), guarded=((GOALS_RECORD, "a topic's goals record"),)
        )

        found = self._judge(checkout, claim, Outcome.PUBLISH)

        assert [one.condition for one in found.unclean] == list(UncleanCondition)
        assert found.notes == ()

    def test_condition_five_is_a_note_under_keep_open_and_absent_with_no_commit_to_guard(
        self,
    ) -> None:
        guarded = ((GOALS_RECORD, "a topic's goals record"),)

        kept = self._judge(claim=self._claim(guarded=guarded), outcome=Outcome.KEEP_OPEN)

        assert kept.unclean == ()
        assert [(note.condition, note.paths) for note in kept.notes] == [
            (UncleanCondition.MERGE_GUARDED_FILES, (GOALS_RECORD,))
        ]

    def test_an_unmerged_file_alone_is_the_merge_condition(self) -> None:
        checkout = CheckoutFacts(None, False, ("index.md",), ())

        found = self._judge(checkout)

        assert [one.condition for one in found.unclean] == [UncleanCondition.MERGE_IN_PROGRESS]
        assert isinstance(found.unclean[0], Finding)


class TestThePredictionOfTheMergeGuard:
    def test_it_lists_the_files_a_branch_changed_since_its_fork_that_no_merge_may_bring_in(
        self, template_vault: Path
    ) -> None:
        branch, _ = _guarded_claim(template_vault)
        vcs = VaultVcs(template_vault)

        refused = vcs.predicted_merge_refusals(branch, into=vcs.default_branch())

        assert [path for path, _what in refused] == [GOALS_RECORD]
        assert "goals record" in refused[0][1]

    def test_a_branch_changing_only_pages_is_refused_nothing(self, template_vault: Path) -> None:
        branch, _ = _claimed(template_vault, commits=2)

        assert VaultVcs(template_vault).predicted_merge_refusals(branch) == []
