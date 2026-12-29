"""Build the vault states the session protocol's scenarios read, through surfaces that exist.

Every builder here is bound at the base: it writes through an existing unit (``progress``,
``hot`` and ``goals`` of the ``improve`` lane, the attention view's own records, the canary's
acts) or commits by hand with git, as a person outside knotica would. None of them reaches
the protocol's own acts; those live in ``drivers.session_protocol``.

The scratch vault is the template vault the fixtures build (topic ``agentic-systems``, one
stored source ``wang2024awm``), configured as the default vault ``main``. Nothing here calls
a model: a goal check runs under ``model_replaced`` with a ``FakeLLMClient``.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from drivers.goals_world import (
    GOALS_RECORD,
    HOT_LAYER,
    PROGRESS_JOURNAL,
    STORED_SOURCE,
    a_charter,
    a_goal,
    answer,
    approve,
    call,
    check,
    citing,
    commit_file_by_hand,
    model_replaced,
    read_goals,
)
from drivers.vault_history import principal
from drivers.vault_states import add_topic, commit_all, commit_dated
from support.vault import run_git

TOPIC = "agentic-systems"
VAULT = "main"
SECOND = "second-topic"

GOLDEN = f"{TOPIC}/.knotica/datasets/golden.jsonl"
GOALS_RECORD_PATH = GOALS_RECORD
FORMAT_RECORD = ".knotica/format.json"
A_TOPIC_PAGE = f"{TOPIC}/a-page-in-progress.md"
A_PERSONS_PAGE = principal("human", "owner", "cli", "write-page")

# ---------------------------------------------------------------------------
# "Writes nothing", as the specification defines it
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Written:
    """What "writes nothing" counts: refs, the checked-out ref, the files git tracks (as the
    index records them and as they stand on disk) and the files git would show as untracked.
    Files git ignores and git's own internal files are not counted."""

    refs: str
    checked_out: str
    staged: str
    tracked: dict[str, str]
    untracked: dict[str, str]


def written_state(vault: Path) -> Written:
    checked_out = (
        subprocess.run(
            ["git", "-C", str(vault), "symbolic-ref", "-q", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
        or run_git(vault, "rev-parse", "HEAD").strip()
    )
    tracked = run_git(vault, "ls-files", "-z").split("\0")
    untracked = run_git(vault, "ls-files", "--others", "--exclude-standard", "-z").split("\0")
    return Written(
        refs=run_git(vault, "for-each-ref", "--format=%(refname) %(objectname)"),
        checked_out=checked_out,
        staged=run_git(vault, "ls-files", "-s"),
        tracked={path: _digest(vault / path) for path in tracked if path},
        untracked={path: _digest(vault / path) for path in untracked if path},
    )


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "missing"


# ---------------------------------------------------------------------------
# The journal, the hot layer and the goal list, through the units of their own
# ---------------------------------------------------------------------------


def journal(count: int, declaration: Any = None) -> list[str]:
    """``count`` entries appended through ``progress.append``; their titles, oldest first."""
    titles = [f"Session {n}" for n in range(1, count + 1)]
    for title in titles:
        answer(
            call(
                "progress",
                "append",
                declaration,
                entry_title=title,
                entry_body=f"What {title.lower()} did.",
                mode="apply",
            )
        )
    return titles


def journal_not_utf8(vault: Path) -> None:
    commit_file_by_hand(vault, PROGRESS_JOURNAL, b"## \xff\xfe not UTF-8\n")


def goal_list_malformed(vault: Path) -> None:
    commit_file_by_hand(vault, GOALS_RECORD, b"{ not json")


def hot_layer(text: str) -> None:
    answered = answer(call("hot", "write", None, hot_text=text, mode="apply"))
    assert answered.get("committed") is True, answered


def hot_layer_over_the_cap(vault: Path) -> None:
    """A hot layer a hand left longer than the cap: 40 lines of 80 bytes."""
    commit_file_by_hand(vault, HOT_LAYER, ("h" * 79 + "\n").encode("utf-8") * 40)


def hot_layer_not_utf8(vault: Path) -> None:
    commit_file_by_hand(vault, HOT_LAYER, b"\xff\xfe a hot layer not UTF-8\n")


def goals(count: int, *, siblings: Sequence[str] | None = None) -> list[str]:
    """``count`` approved goals, never checked; their ids in the goal list's order."""
    drafts = [a_goal(number) for number in range(1, count + 1)]
    for draft, sibling in zip(drafts, siblings or [], strict=False):
        draft["sibling"] = sibling
    approve(drafts, charter=a_charter())
    return [item["id"] for item in read_goals()["items"]]


def none_approved() -> None:
    """A charter whose every goal was retired: the goal list reads ``none_approved``."""
    (goal_id,) = goals(1)
    approve([], retire=[goal_id])


def goal_checked(goal_id: str, *, passes: bool) -> dict[str, Any]:
    """One confirmed check of ``goal_id``; a pass cites the stored source, a fail cites none.

    A passing check asks twice (the question, then the sibling of a goal that closes)."""
    answers = (
        [citing(STORED_SOURCE), citing(STORED_SOURCE)] if passes else [citing("nothing2000here")]
    )
    from knotica.evals.llm import FakeLLMClient

    with model_replaced(FakeLLMClient(answers)):
        return check(goal_id)


# ---------------------------------------------------------------------------
# The gap record
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Gap:
    gap_id: str
    origin: str = "measured"
    status: str = "open"
    quality_delta: float = -0.3
    detected_at: str = "2026-11-18T23:01:00Z"


def gap_record(vault: Path, gaps: Sequence[Gap], *, unreadable_lines: int = 0) -> None:
    """The topic's gap record holding ``gaps`` and ``unreadable_lines`` lines no reader parses."""
    from knotica.core.gap_classifier import gaps_path

    lines = [_gap_line(gap) for gap in gaps] + ["{ this line cannot be read"] * unreadable_lines
    path = vault / gaps_path(TOPIC)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
    commit_all(vault, f"record {len(gaps)} gaps")


def _gap_line(gap: Gap) -> str:
    from knotica.core.records import GapEvidence, GapRecord

    return GapRecord(
        gap_id=gap.gap_id,
        topic=TOPIC,
        qa_id=f"golden-{gap.gap_id}",
        fault_class="genuine_gap",
        status=gap.status,
        classifier_version=1,
        detected_generation=5,
        detected_at=gap.detected_at,
        scalar_at_detection=0.9,
        baseline_scalar=0.96,
        question=f"What does the wiki say about {gap.gap_id}?",
        reference_pages=("a-page",),
        reference_pages_exist=False,
        evidence=GapEvidence(
            quality_delta=gap.quality_delta,
            qa_accuracy_delta=gap.quality_delta,
            citation_validity_delta=0.0,
            retrieval_trace=(),
            pages_added=(),
            pages_removed=(),
            prior_generation=4,
        ),
        manifest_ref=f"{TOPIC}/.knotica/eval-runs/gen-5/manifest.json",
        origin=gap.origin,
    ).to_json_line()


def gaps_read() -> dict[str, Any]:
    """The topic's gaps as the existing ``gaps_read`` unit answers them."""
    from drivers.entry_points import McpClient, _data

    result = McpClient().call("fill", {"action": "gaps_read", "topic": TOPIC, "vault": VAULT})
    assert not result.is_error, result.payload
    return dict(_data(result.payload))


# ---------------------------------------------------------------------------
# History of the topic, another topic and the vault's own files
# ---------------------------------------------------------------------------


def day(n: int, hour: int = 10) -> str:
    return f"2026-11-{n:02d}T{hour:02d}:00:00+00:00"


def mixed_history(vault: Path) -> list[str]:
    """15 commits of the topic, 5 of another topic only and 2 of the vault's own files only,
    interleaved in time. Every odd commit of the topic carries a person's principal block.
    The topic's commits, newest first."""
    add_topic(vault, SECOND)
    topic_commits: list[str] = []
    for n in range(1, 16):
        trailers = A_PERSONS_PAGE if n % 2 else ()
        sha = commit_dated(
            vault, day(n), trailers, touching=f"{TOPIC}/history-{n}.md", subject=f"topic {n}"
        )
        topic_commits.append(sha)
        if n <= 5:
            commit_dated(vault, day(n, 11), (), touching=f"{SECOND}/other-{n}.md", subject="other")
        if n <= 2:
            commit_dated(vault, day(n, 12), (), touching=f"own-file-{n}.md", subject="vault's own")
    return list(reversed(topic_commits))


# ---------------------------------------------------------------------------
# The health check's conditions, each built alone
# ---------------------------------------------------------------------------


def checkout_elsewhere(vault: Path) -> None:
    run_git(vault, "checkout", "-q", "-b", "elsewhere")


def merge_in_progress(vault: Path) -> None:
    """A merge stopped on a conflict in the vault's own ``SCHEMA.md``, not a file of the topic."""
    default = run_git(vault, "symbolic-ref", "--short", "HEAD").strip()
    run_git(vault, "checkout", "-q", "-b", "theirs")
    (vault / "SCHEMA.md").write_text("Theirs.\n", encoding="utf-8")
    commit_all(vault, "theirs")
    run_git(vault, "checkout", "-q", default)
    (vault / "SCHEMA.md").write_text("Ours.\n", encoding="utf-8")
    commit_all(vault, "ours")
    stopped = subprocess.run(
        ["git", "-C", str(vault), "merge", "-q", "theirs"], capture_output=True, check=False
    )
    assert stopped.returncode != 0, "the merge was meant to stop on its conflict"


def uncommitted_topic_change(vault: Path) -> None:
    """A new page of the topic that git does not ignore, never committed."""
    (vault / A_TOPIC_PAGE).write_text("A page not committed yet.\n", encoding="utf-8")


def uncommitted_change_of_another_topic(vault: Path) -> None:
    add_topic(vault, SECOND)
    (vault / SECOND / "first-page.md").write_text("Changed, not committed.\n", encoding="utf-8")


def ignored_file_in_the_topic(vault: Path) -> None:
    folder = vault / TOPIC / ".obsidian"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "workspace.json").write_text("{}\n", encoding="utf-8")


def floor_above_the_build(vault: Path) -> None:
    from knotica.core import format_level

    above = int(format_level.FORMAT_LEVEL) + 1
    commit_file_by_hand(vault, FORMAT_RECORD, json.dumps({"writer_floor": above}).encode())


def refused_source_candidate(vault: Path) -> None:
    from drivers.attention_states import suggestions

    suggestions(vault, TOPIC, refused=1)


def arena_aborted(vault: Path) -> None:
    from drivers.attention_states import arena_stage

    arena_stage(vault, TOPIC, "aborted")


def baseline_unreachable(vault: Path) -> None:
    from drivers.attention_states import baseline_out_of_reach

    baseline_out_of_reach(vault, TOPIC)


def instrument_changed(vault: Path) -> None:
    """A person's page, then the golden set changed by a commit that names no person."""
    commit_dated(vault, "2026-12-01T10:00:00+00:00", A_PERSONS_PAGE, touching=f"{TOPIC}/p.md")
    commit_dated(vault, "2026-12-03T10:00:00+00:00", (), touching=GOLDEN)


def canary_alarm(vault: Path) -> None:
    from drivers.canary_world import FALLEN, armed_world, look
    from drivers.scripted_models import ScriptedModels

    models = ScriptedModels({})
    reading = look(models, armed_world(models, vault), vault, FALLEN)
    assert reading["alarm"]["state"] == "fired", reading


def unattended_commits(vault: Path) -> None:
    """An attributed, pushed history, then one unpushed commit of the topic naming no one."""
    commit_dated(vault, "2026-12-01T10:00:00+00:00", A_PERSONS_PAGE, touching=f"{TOPIC}/p.md")
    upstream = vault.parent / "upstream.git"
    run_git(vault.parent, "init", "-q", "--bare", str(upstream))
    run_git(vault, "remote", "add", "origin", str(upstream))
    run_git(vault, "push", "-q", "-u", "origin", "HEAD")
    commit_dated(vault, "2026-12-11T10:00:00+00:00", (), touching=f"{TOPIC}/change-1.md")


def unpushed_commit(vault: Path) -> None:
    """A pushed history and one commit of a person not pushed yet."""
    upstream = vault.parent / "upstream.git"
    run_git(vault.parent, "init", "-q", "--bare", str(upstream))
    run_git(vault, "remote", "add", "origin", str(upstream))
    run_git(vault, "push", "-q", "-u", "origin", "HEAD")
    commit_dated(vault, "2026-12-11T10:00:00+00:00", A_PERSONS_PAGE, touching=f"{TOPIC}/q.md")


def lint_violation(vault: Path) -> None:
    """A page of the topic with no frontmatter and a link to no page, committed by hand."""
    commit_file_by_hand(vault, f"{TOPIC}/unlinted.md", b"# Unlinted\n\nSee [[no-such-page]].\n")


def signal_kinds(topic: str = TOPIC) -> list[str]:
    """The kinds the attention view raises for ``topic``: the existing read this suite's
    fixtures are proven against."""
    from drivers.control_center import topic_row

    return [row["kind"] for row in topic_row(VAULT, topic)["signals"]]


# ---------------------------------------------------------------------------
# A large vault
# ---------------------------------------------------------------------------


def large_history(vault: Path, *, pages: int = 10_000, commits: int = 1_000) -> None:
    """``pages`` pages in the topic over ``commits`` commits, built with ``git fast-import``."""
    branch = run_git(vault, "symbolic-ref", "--short", "HEAD").strip()
    parent = run_git(vault, "rev-parse", "HEAD").strip()
    per_commit = pages // commits
    stream: list[str] = []
    for n in range(commits):
        files = "".join(
            _inline(f"{TOPIC}/bulk-{n * per_commit + k:05d}.md") for k in range(per_commit)
        )
        stream.append(
            f"commit refs/heads/{branch}\nmark :{n + 1}\n"
            f"committer t <t@knotica.invalid> {1764000000 + n} +0000\ndata 5\nbulk\n"
            + (f"from {parent}\n" if n == 0 else "")
            + files
        )
    subprocess.run(
        ["git", "-C", str(vault), "fast-import", "--quiet"],
        input="".join(stream),
        text=True,
        check=True,
    )
    run_git(vault, "reset", "-q", "--hard", branch)


def _inline(path: str) -> str:
    body = f"# {path}\n\nA page of a large vault.\n"
    return f"M 644 inline {path}\ndata {len(body.encode())}\n{body}\n"


def add_second_topic(vault: Path) -> None:
    add_topic(vault, SECOND)
