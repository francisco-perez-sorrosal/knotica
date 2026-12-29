"""Bring source candidates to each way an evaluation can end, and read the ending they get.

Bound at the base: suggestions are approved, opened, submitted, re-opened and withdrawn through
the existing units; a candidate's odd shapes (no shared history, a commit by hand) are made with
git; branches are read by their documented names. A refusal's reason is read where the interface
puts it, ``refusal_reason`` inside the ``gate_outcome`` that the suggestions' read answers.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from drivers.access_calls import vault_lock_held
from drivers.entry_points import McpClient, _data, _open_source_ingest, page_content
from drivers.floors_gate import (
    Candidate,
    _candidate,
    _fill,
    gate_only_run,
    in_another_checkout,
    kept_under,
    reopen,
    suggestion_as_read,
)
from drivers.evaluations import CliRun
from drivers.floors_world import Edit, plant
from drivers.session_protocol import claim_copy
from drivers.session_world import TOPIC, VAULT
from drivers.vault_states import _git_dated
from support.dispatch import build_verb_server, call_tool, payload_of
from support.source_candidate import candidate_source, gap_record, seed_suggestions
from support.vault import run_git

#: Why a source is refused, spelled as the interface spells it.
CONFLICTED, GUARDED, WORSE_THAN_BASELINE = "merge_conflicted", "merge_guarded", "worse"
EVALUATION_FAILED, NOT_APPROVED = "evaluation_failed", "suggestion_not_approved"

MERGED, REFUSED = "merged", "refused"

#: A day after every commit a scenario plants, for a refusal newer than the one under test.
LATER = "2026-11-25T10:00:00+00:00"


class BrokenScenario(RuntimeError):
    """A scenario's own setup did not reach the state it needs: a mistake in the scenario, never
    the behaviour it waits for, so no marker of an expected failure accepts it."""


def premise(holds: bool, said: str) -> None:
    if not holds:
        raise BrokenScenario(said)


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------


def opened_sources(vault: Path, count: int) -> list[str]:
    """``count`` approved suggestions, each with its own ingest session open; their ids."""
    from knotica.core import gapfill
    from knotica.store import LocalFSStore

    records = [
        gapfill.build_suggestion_records(
            gap_record(gap_id=f"gap-{n}", qa_id=f"golden-{n}"),
            [candidate_source()],
            proposer_version=1,
            clock=lambda: "2026-07-19T00:00:00Z",
        )[0]
        for n in range(count)
    ]
    seed_suggestions(LocalFSStore(vault), vault, records)
    suggested = [record.suggestion_id for record in records]
    for suggestion in suggested:
        _fill("suggestions_review", suggestion_id=suggestion, action="approve", mode="apply")
        _open_source_ingest(suggestion)
    return suggested


def session_of(suggestion: str) -> str:
    """The branch of the suggestion's open session; asking again gives the same one."""
    return _open_source_ingest(suggestion)


def written(vault: Path, suggestion: str, *edits: Edit) -> Candidate:
    """The suggestion's open session with each edit committed on its copy, not submitted yet."""
    branch = session_of(suggestion)
    copy = claim_copy(vault, branch)
    for number, edit in enumerate(edits, start=1):
        plant(copy, edit, f"ingest {number}")
    return _candidate(vault, branch, suggestion)


def written_from(vault: Path, suggestion: str, start: str, *edits: Edit) -> Candidate:
    """As ``written``, after the session's copy was set back by hand to the commit ``start``."""
    run_git(claim_copy(vault, session_of(suggestion)), "reset", "-q", "--hard", start)
    return written(vault, suggestion, *edits)


def with_no_shared_history(vault: Path, candidate: Candidate) -> Candidate:
    """``candidate`` as one commit of the same files that has no parent, under the same name."""
    alone = run_git(
        vault, "commit-tree", f"{candidate.tip}^{{tree}}", "-m", "a history of its own"
    ).strip()
    run_git(vault, "update-ref", f"refs/heads/{candidate.branch}", alone, candidate.tip)
    return Candidate(candidate.branch, alone, (alone,), candidate.named)


def published(vault: Path, candidate: Candidate) -> Candidate:
    """``candidate`` submitted while the vault is checked out elsewhere: it is published and
    stays so, as the submission's own answer says, because no pass can judge it there."""
    answered = in_another_checkout(vault, lambda: submission(candidate.named))
    premise(answered.is_error and "stays published" in answered.text, answered.text)
    (branch,) = [b for b, tip in kept_under(vault, "loop/c/").items() if tip == candidate.tip]
    return Candidate(branch, candidate.tip, candidate.commits, candidate.named)


def no_longer_approved(suggestion: str) -> None:
    """A person takes the approval back, after which no approved suggestion stands behind it.

    In a thread of its own: a stand-in evaluation calls this inside the submission's event loop,
    and a second loop cannot run in that thread.
    """
    with ThreadPoolExecutor(max_workers=1) as person:
        person.submit(
            _fill,
            "suggestions_review",
            suggestion_id=suggestion,
            action="withdraw",
            reason="not wanted any more",
            mode="apply",
        ).result()


# ---------------------------------------------------------------------------
# What a submission answers, and what became of the source
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Submission:
    """What ``source_ingest_submit`` answered, a result or an error."""

    is_error: bool
    verdict: str | None
    text: str


def submission(suggestion: str) -> Submission:
    arguments = {"topic": TOPIC, "vault": VAULT, "suggestion_id": suggestion, "mode": "apply"}
    result = call_tool(build_verb_server(), "source_ingest_submit", arguments)
    if getattr(result, "isError", False):  # an error that escaped is words, not JSON
        return Submission(True, None, result.content[0].text)
    payload = payload_of(result)
    text = json.dumps(payload, ensure_ascii=False)
    return Submission(False, _data(payload).get("verdict"), text)


def refused_as_worse(suggestion: str) -> None:
    """The source submitted under an evaluation that reads worse: refused, as at the base."""
    answered = submission(suggestion)
    premise(answered.verdict == REFUSED, answered.text)


def a_pass(vault: Path) -> CliRun:
    """One pass that gates a candidate and observes nothing; whatever the candidate, it ends
    with a result, so an error that escapes it fails the scenario."""
    try:
        return gate_only_run(vault)
    except Exception as escaped:
        raise AssertionError(f"the pass ended with an error, not a result: {escaped}") from escaped


@dataclass(frozen=True)
class Ending:
    """What the suggestions' read says became of a source at the gate."""

    verdict: str | None
    reason: str | None
    reading: float | None
    text: str


def ending_of(suggestion: str) -> Ending:
    outcome = suggestion_as_read(suggestion)["gate_outcome"] or {}
    return Ending(
        verdict=outcome.get("verdict"),
        reason=outcome.get("refusal_reason"),
        reading=outcome.get("scalar"),
        text=json.dumps(outcome, ensure_ascii=False),
    )


def commits_kept(vault: Path) -> set[str]:
    """Every commit that a branch of a refused source still names or leads to."""
    return set(run_git(vault, "rev-list", "--branches=loop/x/*").split())


def newer_refused_sources(vault: Path, count: int) -> set[str]:
    """``count`` other refused sources of the topic under their documented names, each one
    commit newer than anything a scenario plants; their branches."""
    names = {f"loop/x/{TOPIC}/source-{n:08x}" for n in range(count)}
    for name in names:
        run_git(vault, "branch", name, "HEAD")
        _newer_commit(vault, name)
    return names


def _newer_commit(vault: Path, branch: str) -> None:
    folder = vault.parent / "a-newer-refusal"
    run_git(vault, "worktree", "add", "-q", str(folder), branch)
    _git_dated(folder, LATER, "commit", "-q", "--allow-empty", "-m", "a newer refusal")
    run_git(vault, "worktree", "remove", "--force", str(folder))


# ---------------------------------------------------------------------------
# Re-opening, and the catalog
# ---------------------------------------------------------------------------


def reopened(vault: Path, suggestion: str) -> tuple[dict[str, Any], Path]:
    """The re-opening's answer, and the session's own copy of the vault."""
    answered = reopen(suggestion)
    return answered, claim_copy(vault, answered["candidate"])


def pages_to_write_again(answered: dict[str, Any]) -> set[str]:
    """The pages both sides changed, which stand in the copy as the wiki has them."""
    return set(answered["pages_to_write_again"])


def writes_a_catalogued_page(branch: str, page: str) -> None:
    """``write_page`` of a new page, with its line for the wiki's catalog, on ``branch``."""
    arguments = {
        "topic": TOPIC,
        "page": page,
        "content": page_content(TOPIC, page),
        "summary": f"write {page}",
        "index_entry": f"What {page} is about",
        "candidate": branch,
        "vault": VAULT,
    }
    wrote = McpClient().call("write_page", arguments)
    assert not wrote.is_error, wrote.payload


def catalog_lines(vault: Path, *pages: str) -> list[str]:
    """The lines of the wiki's catalog on the default branch that name one of ``pages``."""
    lines = run_git(vault, "show", "HEAD:index.md").splitlines()
    return [line for line in lines if any(page in line for page in pages)]


# ---------------------------------------------------------------------------
# While the vault cannot be written
# ---------------------------------------------------------------------------


@contextmanager
def holding_the_lock_from(vault: Path) -> Iterator[Any]:
    """Gives an act that takes the vault's lock, which is held until the context ends."""
    with ExitStack() as stack:
        yield lambda: stack.enter_context(vault_lock_held(vault))
