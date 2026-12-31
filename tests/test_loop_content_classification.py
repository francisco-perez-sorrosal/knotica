"""Which vault paths wake the autonomous loop -- and which must never.

``LoopRunner._content_changed_since`` is the gate in front of every observation,
and a ``True`` from it bills a real eval run. These tests pin both directions of
that gate per folder family with real git commits on ``template_vault``: an
unscored personal note is inert, while pages, stored sources and the evolvable
prompt substrate all still trigger. No eval ever executes -- the injected
evaluate raises if reached.

The over-broadness half matters as much as the exclusion half: an exclusion that
accidentally silenced ``.knotica/prompts/`` would stop the loop observing its own
evolvable substrate, and one applied per *commit* rather than per *path* would
silence a bundled note-plus-page ingest.
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from support.bound import LoopRunner, write_loop_state
from knotica.core.loop_state import empty_loop_state
from knotica.core.vault_layout import NOTES_DIR, SOURCES_DIR
from knotica.core.vcs import GitError, VaultVcs
from knotica.store import LocalFSStore
from support.vault import run_git

TOPIC = "agentic-systems"

NOTE_PATH = f"{NOTES_DIR}/{TOPIC}/reflection.md"
PAGE_PATH = f"{TOPIC}/freshly-ingested.md"
SOURCE_PATH = f"{SOURCES_DIR}/{TOPIC}/newpaper2026.md"
PROMPT_PATH = ".knotica/prompts/query.md"


def _unreachable_evaluate(*_args, **_kwargs):
    raise AssertionError(
        "evaluate must not be called -- these tests exercise the change classifier only, "
        "never a real observation cycle"
    )


def _runner(vault: Path) -> LoopRunner:
    return LoopRunner(vault, TOPIC, evaluate=_unreachable_evaluate, arena_enabled=False)


def _commit_writes(vault: Path, bodies: dict[str, str]) -> str:
    """Land every vault-relative path in ``bodies`` in one default-branch commit."""
    vcs = VaultVcs(vault)
    vcs.checkout_branch(vcs.default_branch())
    for rel_path, body in bodies.items():
        target = vault / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8")
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-m", f"test: write {', '.join(bodies)}")
    return vcs.head_sha()


def test_a_personal_note_write_does_not_wake_the_loop(template_vault: Path) -> None:
    """Hand-authoring a note in Obsidian must not bill an eval run.

    Notes are an unscored folder family: nothing they hold can move the eval
    scalar, so an observation triggered by one is pure cost.
    """
    vcs = VaultVcs(template_vault)
    before = vcs.head_sha()

    after = _commit_writes(template_vault, {NOTE_PATH: "# reflection\n\nA private thought.\n"})

    assert _runner(template_vault)._content_changed_since(before, after) is False, (
        "a write under notes/ must classify as unscored -- writing a personal note must "
        "never wake the loop and bill an eval run"
    )


@pytest.mark.parametrize(
    ("rel_path", "why"),
    [
        (PAGE_PATH, "a new KB page is scored content"),
        (SOURCE_PATH, "a stored source is scored content"),
        (PROMPT_PATH, "prompts are the loop's own evolvable substrate"),
    ],
)
def test_scored_and_evolvable_paths_still_wake_the_loop(
    template_vault: Path, rel_path: str, why: str
) -> None:
    vcs = VaultVcs(template_vault)
    before = vcs.head_sha()

    after = _commit_writes(template_vault, {rel_path: f"# {rel_path}\n\nbody\n"})

    assert _runner(template_vault)._content_changed_since(before, after) is True, (
        f"{rel_path} must still trigger a fresh observation: {why}"
    )


def test_a_note_bundled_with_a_page_still_wakes_the_loop(template_vault: Path) -> None:
    """The exclusion is per-path, not per-commit: one scored path is enough."""
    vcs = VaultVcs(template_vault)
    before = vcs.head_sha()

    after = _commit_writes(
        template_vault,
        {NOTE_PATH: "# reflection\n\nA private thought.\n", PAGE_PATH: "# page\n\nbody\n"},
    )

    assert _runner(template_vault)._content_changed_since(before, after) is True, (
        "a commit touching both an unscored note and a scored page must still be observed -- "
        "the note must not silence its companion"
    )


# --- when git does not answer ---------------------------------------------------------------------


def _git_times_out(*_args: object, **_options: object) -> list[str]:
    raise subprocess.TimeoutExpired("git diff", 60)


def _git_fails(*_args: object, **_options: object) -> list[str]:
    raise GitError("git diff failed (exit 128): cannot allocate memory")


def _git_does_not_start(*_args: object, **_options: object) -> list[str]:
    raise BlockingIOError("Resource temporarily unavailable")


def _observed_up_to(vault: Path, commit: str) -> None:
    state = empty_loop_state(TOPIC)
    cursors = {VaultVcs(vault).default_branch(): commit}
    write_loop_state(LocalFSStore(vault), vault, state.model_copy(update={"cursors": cursors}))


@pytest.mark.parametrize("failure", [_git_times_out, _git_fails, _git_does_not_start])
def test_a_pass_that_git_does_not_answer_bills_nothing_and_leaves_the_cursor(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch, failure: Callable[..., list[str]]
) -> None:
    """Even with a new page there: the next pass asks git again and finds it."""
    _observed_up_to(template_vault, VaultVcs(template_vault).head_sha())
    head = _commit_writes(template_vault, {PAGE_PATH: "# new\n"})
    monkeypatch.setattr(VaultVcs, "changed_paths", failure)

    result = _runner(template_vault).observe_default()

    assert (result.acted, result.evaluation_asked) == (False, False)
    assert "git did not say" in result.message
    assert VaultVcs(template_vault).head_sha() == head


def test_a_git_that_answers_nothing_at_all_is_not_read_as_a_rewritten_history(
    template_vault: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The look for the old commit fails with the rest, and a failed look answers "not there"."""
    _observed_up_to(template_vault, VaultVcs(template_vault).head_sha())
    _commit_writes(template_vault, {PAGE_PATH: "# new\n"})
    monkeypatch.setattr(VaultVcs, "changed_paths", _git_fails)
    monkeypatch.setattr(VaultVcs, "commit_present", lambda *_args: False)

    result = _runner(template_vault).observe_default()

    assert (result.acted, result.evaluation_asked) == (False, False)
    assert "git did not say" in result.message


def test_a_cursor_the_history_no_longer_holds_still_wakes_the_loop(template_vault: Path) -> None:
    head = VaultVcs(template_vault).head_sha()

    assert _runner(template_vault)._content_changed_since("0" * 40, head) is True
