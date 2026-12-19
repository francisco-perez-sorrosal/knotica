"""The decision to claim a work item, and the dry run that answers it without writing."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from knotica.core import branch_namespaces as names
from knotica.core import format_level
from knotica.core.errors import ErrorCode, KnoticaError
from knotica.core.operation_classes import render_trailer_block
from knotica.core.principal import Principal
from knotica.core.session.claim import ClaimName, Held, Start, claim, decide_claim
from knotica.core.session.work_item import ClaimHandle, Collision, WorkItemName
from knotica.core.vcs import VaultVcs
from knotica.store import LocalFSStore
from support.principal import TEST_OPERATION
from support.vault import run_git

TOPIC = "agentic-systems"
ANOTHER_TOPIC = "agentic"
TIP = "0123456789abcdef0123456789abcdef01234567"
AN_AGENT = Principal("agent", "claude", "mcp")
LAST_COMMIT = datetime(2026, 12, 16, 22, 41, 7, tzinfo=UTC)

#: One item name per rule of the work-item alphabet and of git's ref names that a claim breaks.
BAD_NAMES = [
    "",
    "w" * 65,
    "has space",
    "has@sign",
    "tab\there",
    "two..dots",
    "trailing.",
    "trailing/",
    "/leading",
    "double//slash",
    "part/.hidden",
    ".hidden",
    "part./next",
    "name.lock",
    "part.LOCK/next",
    "néné",
]


def _named(item: str) -> ClaimName:
    return ClaimName(WorkItemName(item), names.claim_branch(TOPIC, item))


def _decide(item: str, *open_items: str) -> Start | Held:
    return decide_claim(
        TOPIC, WorkItemName(item), [_named(open_item) for open_item in open_items], TIP
    )


class TestDecideClaim:
    def test_an_item_nobody_holds_starts_at_the_default_tip_on_the_claims_branch(self) -> None:
        decision = _decide("g-001", "g-002")

        assert decision == Start(ClaimHandle(names.claim_branch(TOPIC, "g-001")), TIP)

    def test_with_no_open_claim_at_all_the_item_starts(self) -> None:
        assert isinstance(_decide("g-001"), Start)

    @pytest.mark.parametrize("held", ["g-001", "G-001", "g-001".upper()])
    def test_an_open_claim_of_the_same_item_holds_it_whatever_the_letter_case(
        self, held: str
    ) -> None:
        decision = _decide("g-001", held)

        assert decision == Held(_named(held), Collision.SAME)

    @pytest.mark.parametrize(
        ("item", "held"),
        [("a/b", "a"), ("a", "a/b"), ("team/x/y", "team"), ("Team", "team/x"), ("a/b/c", "a/B")],
    )
    def test_a_name_inside_an_open_claims_name_or_around_it_cannot_sit_beside_it(
        self, item: str, held: str
    ) -> None:
        decision = _decide(item, held)

        assert decision == Held(_named(held), Collision.NESTS)

    @pytest.mark.parametrize(
        ("item", "held"),
        [("a", "ab"), ("a-b", "a"), ("a/b", "a/c"), ("a.b", "a"), ("team/x", "teammate")],
    )
    def test_names_that_merely_start_alike_do_not_collide(self, item: str, held: str) -> None:
        assert isinstance(_decide(item, held), Start)

    def test_the_first_collision_in_the_order_given_is_the_one_named(self) -> None:
        decision = _decide("a/b", "z", "a", "a/b/c")

        assert decision == Held(_named("a"), Collision.NESTS)


# ---------------------------------------------------------------------------
# The dry run, on a scratch vault
# ---------------------------------------------------------------------------


def _dry_run(vault: Path, item: str, topic: str = TOPIC) -> dict[str, object]:
    return claim(LocalFSStore(vault), vault, topic, item, mode="dry-run")


def _refusal(vault: Path, item: str, *, topic: str = TOPIC, mode: str = "dry-run") -> KnoticaError:
    with pytest.raises(KnoticaError) as refused:
        claim(LocalFSStore(vault), vault, topic, item, mode=mode)
    return refused.value


def _everything_git_holds(vault: Path) -> tuple[str, ...]:
    return (
        run_git(vault, "for-each-ref"),
        run_git(vault, "worktree", "list"),
        run_git(vault, "status", "--porcelain", "--ignored"),
        run_git(vault, "rev-parse", "HEAD"),
    )


def _open_a_claim(vault: Path, item: str, *, commits: int = 0, topic: str = TOPIC) -> str:
    """A claim's branch made by plain git, holding ``commits`` commits by the agent."""
    branch = names.claim_branch(topic, item)
    default = VaultVcs(vault).default_branch()
    run_git(vault, "switch", "-q", "-c", branch, default)
    for number in range(commits):
        page = vault / topic / f"claimed-{number}.md"
        page.write_text(f"claimed {number}\n", encoding="utf-8")
        run_git(vault, "add", str(page.relative_to(vault)))
        message = f"work {number}\n\n{render_trailer_block(AN_AGENT, TEST_OPERATION)}"
        run_git(vault, "commit", "-q", "-m", message)
    run_git(vault, "switch", "-q", default)
    return branch


class TestTheDryRun:
    def test_it_answers_the_handle_the_commit_it_would_start_from_and_that_nothing_is_restored(
        self, template_vault: Path
    ) -> None:
        vcs = VaultVcs(template_vault)

        answer = _dry_run(template_vault, "g-001")

        assert answer == {
            "topic": TOPIC,
            "mode": "dry-run",
            "work_item": "g-001",
            "candidate": names.claim_branch(TOPIC, "g-001"),
            "base_commit": vcs.ref_sha(vcs.default_branch()),
            "restored_from": None,
            "notes": [],
        }

    def test_it_writes_nothing(self, template_vault: Path) -> None:
        before = _everything_git_holds(template_vault)

        _dry_run(template_vault, "g-001")

        assert _everything_git_holds(template_vault) == before

    def test_the_answer_is_the_same_on_a_second_call(self, template_vault: Path) -> None:
        assert _dry_run(template_vault, "g-001") == _dry_run(template_vault, "g-001")

    def test_a_claim_of_another_topic_does_not_hold_the_item(self, template_vault: Path) -> None:
        _open_a_claim(template_vault, "g-001", topic=ANOTHER_TOPIC)

        assert _dry_run(template_vault, "g-001")["candidate"] == names.claim_branch(TOPIC, "g-001")

    def test_the_topic_is_named_without_its_stray_spaces_and_slashes(
        self, template_vault: Path
    ) -> None:
        assert _dry_run(template_vault, "g-001", topic=f" {TOPIC}/ ")["topic"] == TOPIC


class TestWhatTheDryRunRefuses:
    @pytest.mark.parametrize("name", BAD_NAMES)
    def test_a_name_no_work_item_or_branch_can_carry_is_refused_naming_its_rule(
        self, name: str, template_vault: Path
    ) -> None:
        before = _everything_git_holds(template_vault)

        refused = _refusal(template_vault, name)

        assert refused.code is ErrorCode.INVALID_ARGUMENT
        assert refused.message.strip() and refused.fix.strip()
        assert _everything_git_holds(template_vault) == before

    def test_an_unknown_topic_is_refused_whatever_the_name(self, template_vault: Path) -> None:
        refused = _refusal(template_vault, "g-001", topic="no-such-topic")

        assert refused.code is ErrorCode.TOPIC_NOT_FOUND

    def test_a_build_below_the_vaults_writer_floor_is_refused_writing_nothing(
        self, template_vault: Path
    ) -> None:
        above = int(format_level.FORMAT_LEVEL) + 1
        (template_vault / ".knotica" / "format.json").write_text(
            json.dumps({"writer_floor": above}), encoding="utf-8"
        )
        before = _everything_git_holds(template_vault)

        refused = _refusal(template_vault, "g-001")

        assert refused.code is ErrorCode.WRITER_FLOOR
        assert _everything_git_holds(template_vault) == before

    def test_a_mode_that_is_neither_of_the_two_is_refused(self, template_vault: Path) -> None:
        refused = _refusal(template_vault, "g-001", mode="preview")

        assert refused.code is ErrorCode.INVALID_ARGUMENT


class TestAHeldItem:
    def test_it_is_refused_as_held_naming_the_item_the_branch_and_the_topic(
        self, template_vault: Path
    ) -> None:
        branch = _open_a_claim(template_vault, "g-001")
        before = _everything_git_holds(template_vault)

        refused = _refusal(template_vault, "g-001")

        assert refused.code is ErrorCode.CLAIM_HELD
        assert "g-001" in refused.message and branch in refused.message
        assert TOPIC in refused.message
        assert _everything_git_holds(template_vault) == before

    def test_a_claim_holding_no_commit_says_git_shows_no_holder(self, template_vault: Path) -> None:
        _open_a_claim(template_vault, "g-001", commits=0)

        assert "git shows no holder" in _refusal(template_vault, "g-001").message

    def test_a_claim_holding_commits_names_its_first_principal_and_its_newest_time(
        self, template_vault: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        stamp = LAST_COMMIT.strftime("%Y-%m-%dT%H:%M:%S+0000")
        monkeypatch.setenv("GIT_AUTHOR_DATE", stamp)
        monkeypatch.setenv("GIT_COMMITTER_DATE", stamp)
        _open_a_claim(template_vault, "g-001", commits=2)

        message = _refusal(template_vault, "g-001").message

        assert "agent:claude" in message
        assert "2026-12-16T22:41:07Z" in message
        assert "no holder" not in message

    def test_a_name_that_differs_only_in_letter_case_is_refused_and_says_so(
        self, template_vault: Path
    ) -> None:
        branch = _open_a_claim(template_vault, "g-001")

        message = _refusal(template_vault, "G-001").message

        assert "G-001" in message and branch in message
        assert "differ only in letter case" in message

    def test_the_fix_names_the_claim_to_continue_and_the_way_to_another_item(
        self, template_vault: Path
    ) -> None:
        branch = _open_a_claim(template_vault, "g-001")

        fix = _refusal(template_vault, "g-001").fix

        assert f"candidate={branch}" in fix and "choose another item" in fix.lower()

    def test_the_fix_says_how_to_end_a_claim_whose_copy_is_gone(self, template_vault: Path) -> None:
        _open_a_claim(template_vault, "g-001")

        fix = _refusal(template_vault, "g-001").fix

        assert "copy was removed" in fix and "claim_outcome=publish" in fix

    @pytest.mark.parametrize(("asked", "held"), [("team/x", "team"), ("team", "team/x")])
    def test_a_name_that_cannot_lie_beside_an_open_claims_is_refused_naming_both_names(
        self, asked: str, held: str, template_vault: Path
    ) -> None:
        branch = _open_a_claim(template_vault, held, commits=1)

        refused = _refusal(template_vault, asked)

        assert refused.code is ErrorCode.CLAIM_HELD
        assert asked in refused.message and held in refused.message and branch in refused.message
        assert "agent:claude" in refused.message
        assert "one branch under another" in refused.message
        assert "path-prefix" in refused.fix and f"candidate={branch}" in refused.fix

    def test_a_claim_among_more_than_twenty_is_still_found(self, template_vault: Path) -> None:
        default = VaultVcs(template_vault).default_branch()
        for number in range(25):
            run_git(
                template_vault, "branch", names.claim_branch(TOPIC, f"item-{number:02}"), default
            )

        assert _refusal(template_vault, "item-24").code is ErrorCode.CLAIM_HELD

    def test_the_refusal_is_the_same_under_apply(self, template_vault: Path) -> None:
        _open_a_claim(template_vault, "g-001")

        assert _refusal(template_vault, "g-001", mode="apply").code is ErrorCode.CLAIM_HELD
