"""The principal recorded by the arena's state, history and winner promotion.

The arena commits under one subject name, ``arena``, for two different things. The
race's own bookkeeping (its state at every stage and its history row) is a *record*
of what the run produced: the member ``arena-state``. Promoting the winning prompt
into the topic's ``query.md`` is a *decision*: the member ``arena-promote``. Both
carry the principal the race was given, and neither changes the commit subject.
Reading a race, status or history, never commits, so it takes no declaration.
"""

from __future__ import annotations

from pathlib import Path

from knotica.core.arena import (
    EVAL_SCORER_ID,
    HEURISTIC_SCORER,
    ArenaStage,
    ArenaState,
    ScorerInfo,
    VariantSpec,
    append_arena_history,
    race_variants,
    write_arena_state,
)
from knotica.store import LocalFSStore
from support.principal import TEST_PRINCIPAL
from support.vault import git_head_sha, run_git

TOPIC = "agentic-systems"
GOLDEN_SHA = "222e2eb707b9da30"
BASELINE = 0.5

_EVAL_SCORER = ScorerInfo(
    id=EVAL_SCORER_ID,
    comparable_to_eval=True,
    n_examples=21,
    golden_manifest_sha=GOLDEN_SHA,
)


# --- reading a commit back ----------------------------------------------------------


def _trailers(vault: Path, revision: str = "HEAD") -> list[str]:
    """A commit's trailers, as git itself parses them."""
    out = run_git(vault, "log", "-1", "--format=%(trailers:only,unfold)", revision)
    return [line for line in out.splitlines() if line]


def _subject(vault: Path, revision: str = "HEAD") -> str:
    return run_git(vault, "log", "-1", "--format=%s", revision).strip()


def _tester_block(operation: str) -> list[str]:
    return [
        "Knotica-Principal-Kind: human",
        "Knotica-Principal-Id: test-owner",
        "Knotica-Surface: cli",
        f"Knotica-Operation: {operation}",
    ]


def _commits_since(vault: Path, base: str) -> list[str]:
    """Every commit made after ``base``, oldest first."""
    return run_git(vault, "rev-list", "--reverse", f"{base}..HEAD").split()


def _variants() -> list[VariantSpec]:
    return [VariantSpec(id=f"v{i}", label=f"variant-{i}", body=f"body {i}") for i in (1, 2)]


def _race(vault: Path, *, best: float, **extra: object) -> ArenaState:
    """A race whose second variant scores ``best`` and whose first scores far below."""
    scalars = iter([0.1, best])
    return race_variants(
        LocalFSStore(vault),
        vault,
        TOPIC,
        _variants(),
        baseline_scalar=BASELINE,
        score=lambda *_a: next(scalars),
        scorer=_EVAL_SCORER,
        baseline_golden_manifest_sha=GOLDEN_SHA,
        **extra,  # type: ignore[arg-type]
    )


# --- the two writers ----------------------------------------------------------------


def test_writing_arena_state_records_the_state_member_and_keeps_the_subject(
    template_vault: Path,
) -> None:
    write_arena_state(
        LocalFSStore(template_vault),
        template_vault,
        ArenaState(topic=TOPIC, stage=ArenaStage.racing),
        title="arena race r1 start",
        principal=TEST_PRINCIPAL,
    )

    assert _trailers(template_vault) == _tester_block("arena-state")
    assert _subject(template_vault) == f"knotica(arena): {TOPIC} — arena race r1 start"


def test_appending_arena_history_records_the_state_member_and_keeps_the_subject(
    template_vault: Path,
) -> None:
    append_arena_history(
        LocalFSStore(template_vault),
        template_vault,
        TOPIC,
        {"race_id": "r1"},
        principal=TEST_PRINCIPAL,
    )

    assert _trailers(template_vault) == _tester_block("arena-state")
    assert _subject(template_vault) == f"knotica(arena): {TOPIC} — arena history"


def test_the_arena_writers_given_no_principal_record_no_block(template_vault: Path) -> None:
    store = LocalFSStore(template_vault)

    write_arena_state(store, template_vault, ArenaState(topic=TOPIC), title="arena state")
    assert _trailers(template_vault) == []

    append_arena_history(store, template_vault, TOPIC, {"race_id": "r1"})
    assert _trailers(template_vault) == []


# --- a race -------------------------------------------------------------------------


def test_a_race_with_a_winner_promotes_as_a_decision_and_records_the_rest(
    template_vault: Path,
) -> None:
    base = git_head_sha(template_vault)

    state = _race(template_vault, best=0.9, principal=TEST_PRINCIPAL)

    assert state.stage == ArenaStage.completed
    made = _commits_since(template_vault, base)
    promotions = [sha for sha in made if _subject(template_vault, sha).endswith("promote query.md")]
    assert len(promotions) == 1
    assert _trailers(template_vault, promotions[0]) == _tester_block("arena-promote")
    others = [sha for sha in made if sha not in promotions]
    assert others, "a race commits its state at every stage and its history row"
    assert [_trailers(template_vault, sha) for sha in others] == [
        _tester_block("arena-state")
    ] * len(others)


def test_the_promotion_is_a_decision_member_distinct_from_the_state_records(
    template_vault: Path,
) -> None:
    base = git_head_sha(template_vault)

    _race(template_vault, best=0.9, principal=TEST_PRINCIPAL)

    operations = {
        line
        for sha in _commits_since(template_vault, base)
        for line in _trailers(template_vault, sha)
        if line.startswith("Knotica-Operation:")
    }
    assert operations == {
        "Knotica-Operation: arena-state",
        "Knotica-Operation: arena-promote",
    }


def test_a_race_nobody_wins_records_state_only_and_never_a_promotion(
    template_vault: Path,
) -> None:
    base = git_head_sha(template_vault)

    state = _race(template_vault, best=0.2, principal=TEST_PRINCIPAL)

    assert state.stage == ArenaStage.reverted
    made = _commits_since(template_vault, base)
    assert [_trailers(template_vault, sha) for sha in made] == [_tester_block("arena-state")] * len(
        made
    )


def test_a_race_that_aborts_records_its_state_as_the_principal(template_vault: Path) -> None:
    base = git_head_sha(template_vault)

    state = race_variants(
        LocalFSStore(template_vault),
        template_vault,
        TOPIC,
        _variants(),
        baseline_scalar=BASELINE,
        score=lambda *_a: 0.9,
        scorer=HEURISTIC_SCORER,
        principal=TEST_PRINCIPAL,
    )

    assert state.stage == ArenaStage.aborted
    made = _commits_since(template_vault, base)
    assert len(made) == 1
    assert _trailers(template_vault) == _tester_block("arena-state")
    assert _subject(template_vault).endswith("aborted")


def test_a_race_given_no_principal_records_no_block_on_any_commit(template_vault: Path) -> None:
    base = git_head_sha(template_vault)

    _race(template_vault, best=0.9)

    made = _commits_since(template_vault, base)
    assert made
    assert [_trailers(template_vault, sha) for sha in made] == [[]] * len(made)
