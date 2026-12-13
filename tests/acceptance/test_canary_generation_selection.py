"""Acceptance: which stored records a canary's generation draws from, in what order, at what cost.

A person runs ``improve eval --canary --bootstrap``. Generation walks the topic's stored
source records as they stood at one commit, in an order fixed by the seed and the records'
keys alone, asks the generator about one record at a time, and stops at its target, at
the amount the person confirmed, or at the end of the records. These scenarios store a
corpus of documents of every shape, run generation against a stand-in that records which
record each generator request was about, and hold the order to the specification's rule
recomputed from the seed and the keys.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from drivers.access_calls import vault_state
from drivers.canary_acts import GENEROUS_USD, generate, misuse_naming, printed
from drivers.canary_corpus import (
    ELIGIBLE,
    EVERY_RECORD,
    GUIDE,
    LEDGER,
    MEMO,
    OTHER_SEED,
    SEED,
    TEMPLATE_RECORD,
    commit_corpus,
    keys,
    selection_order,
)
from drivers.canary_models import DROP, OVERLAP, CanaryAuthor, Verdict
from drivers.canary_sets import (
    STAGING_FILE,
    Record,
    canary_questions,
    canary_records,
    commit_canary,
    commit_records,
    head,
)
from drivers.evaluations import command_text
from drivers.vault_history import every_commit
from support.vault import run_git


@pytest.fixture
def corpus_vault(vault_config: Path, template_vault: Path) -> Path:
    commit_corpus(template_vault)
    return template_vault


def _walk_everything(author: CanaryAuthor, *flags: str) -> None:
    """Generate with a size whose target exceeds the eligible records, so every one is walked."""
    generate(author, "--seed", SEED, "--size", "40", *flags, confirm_usd=GENEROUS_USD)


# ---------------------------------------------------------------------------
# The selection order
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("seed", [SEED, OTHER_SEED])
def test_the_generator_is_asked_about_the_eligible_records_in_the_order_the_seed_and_their_keys_give(
    seed: str, corpus_vault: Path
) -> None:
    author = CanaryAuthor(EVERY_RECORD)

    generate(author, "--seed", seed, "--size", "40", confirm_usd=GENEROUS_USD)

    assert author.generator_order() == selection_order(seed, keys(ELIGIBLE))


def test_a_record_the_canary_in_force_asks_about_is_never_drawn_again(
    corpus_vault: Path,
) -> None:
    in_force = commit_canary(corpus_vault, canary_questions(2))
    author = CanaryAuthor([*EVERY_RECORD, *canary_records(in_force.questions)])

    _walk_everything(author)

    assert author.generator_order() == selection_order(SEED, keys(ELIGIBLE))


def test_every_record_of_a_document_named_by_exclude_document_is_left_out(
    corpus_vault: Path,
) -> None:
    author = CanaryAuthor(EVERY_RECORD)

    _walk_everything(author, "--exclude-document", "ledgerbook", "officememo")

    kept = [*GUIDE, TEMPLATE_RECORD]
    assert author.generator_order() == selection_order(SEED, keys(kept))


def test_a_document_key_that_names_no_document_exits_2_before_any_request(
    corpus_vault: Path,
) -> None:
    author = CanaryAuthor(EVERY_RECORD)
    before = every_commit(corpus_vault)

    run = generate(
        author, "--exclude-document", "nosuchdocument", confirm_usd=GENEROUS_USD, replies=False
    )

    assert misuse_naming(run, "nosuchdocument"), command_text(run)
    assert author.requests() == 0
    assert every_commit(corpus_vault) == before


def test_without_ref_generation_draws_from_the_vaults_head(corpus_vault: Path) -> None:
    late = Record("lateaddition-s01-notes")
    commit_records(corpus_vault, [late], "store a record after the corpus")
    author = CanaryAuthor([*EVERY_RECORD, late])

    _walk_everything(author)

    assert author.generator_order() == selection_order(SEED, keys([*ELIGIBLE, late]))


def test_with_ref_generation_draws_from_the_sources_as_they_stood_at_that_commit(
    corpus_vault: Path,
) -> None:
    before_the_planting = head(corpus_vault)
    planted = Record("plantedsource")
    commit_records(corpus_vault, [planted], "store a planted source")
    author = CanaryAuthor([*EVERY_RECORD, planted])

    run = generate(
        author,
        "--seed",
        SEED,
        "--size",
        "40",
        "--ref",
        before_the_planting,
        confirm_usd=GENEROUS_USD,
    )

    assert author.generator_order() == selection_order(SEED, keys(ELIGIBLE))
    assert printed(run)["corpus_ref"] == f"git:{before_the_planting}"


def test_a_ref_off_the_default_branchs_line_exits_1_before_any_request_naming_the_commit(
    corpus_vault: Path,
) -> None:
    default_branch = run_git(corpus_vault, "symbolic-ref", "--short", "HEAD").strip()
    run_git(corpus_vault, "checkout", "-q", "-b", "side")
    off_the_line = commit_records(corpus_vault, [Record("sidebranch-s01-x")], "a side commit")
    run_git(corpus_vault, "checkout", "-q", default_branch)
    author = CanaryAuthor(EVERY_RECORD)

    run = generate(author, "--ref", off_the_line, confirm_usd=GENEROUS_USD, replies=False)

    assert run.exit_code == 1, command_text(run)
    assert author.requests() == 0
    assert off_the_line[:7] in run.stdout + run.stderr, command_text(run)


# ---------------------------------------------------------------------------
# The seed
# ---------------------------------------------------------------------------


def test_a_seed_the_caller_passes_is_the_seed_and_is_marked_as_not_drawn(
    corpus_vault: Path,
) -> None:
    run = generate(
        CanaryAuthor(EVERY_RECORD), "--seed", SEED, "--size", "1", confirm_usd=GENEROUS_USD
    )

    summary = printed(run)
    assert (summary["seed"], summary["seed_drawn"]) == (SEED, False), command_text(run)


def test_without_seed_each_generation_draws_a_different_128_bit_seed(corpus_vault: Path) -> None:
    first = generate(CanaryAuthor(EVERY_RECORD), "--size", "1", confirm_usd=GENEROUS_USD)
    second = generate(CanaryAuthor(EVERY_RECORD), "--size", "1", confirm_usd=GENEROUS_USD)

    seeds = [printed(first)["seed"], printed(second)["seed"]]
    assert [printed(first)["seed_drawn"], printed(second)["seed_drawn"]] == [True, True]
    assert all(re.fullmatch(r"[0-9a-f]{32}", seed) for seed in seeds), seeds
    assert seeds[0] != seeds[1]


# ---------------------------------------------------------------------------
# How far it runs and what it spends
# ---------------------------------------------------------------------------


def test_without_confirm_usd_generation_previews_for_free_writing_nothing(
    corpus_vault: Path,
) -> None:
    author = CanaryAuthor(EVERY_RECORD)
    before = vault_state(corpus_vault)

    run = generate(author, "--seed", SEED)

    preview = printed(run)
    assert run.exit_code == 0, command_text(run)
    assert (preview["preview"], preview["estimate_basis"], preview["size"]) == (
        True,
        "ceiling",
        42,
    )
    assert author.requests() == 0
    assert vault_state(corpus_vault) == before
    assert SEED not in run.stdout + run.stderr, (
        "the preview names whether a seed was passed, never its value"
    )


def test_a_confirmed_amount_below_the_estimate_exits_1_before_any_request_naming_both(
    corpus_vault: Path,
) -> None:
    estimate = printed(generate(CanaryAuthor(EVERY_RECORD)))["estimated_usd"]
    author = CanaryAuthor(EVERY_RECORD)
    too_little = f"{float(estimate) / 2:.4f}"

    run = generate(author, confirm_usd=too_little, replies=False)

    assert run.exit_code == 1, command_text(run)
    assert author.requests() == 0
    assert too_little.rstrip("0") in run.stdout + run.stderr, command_text(run)


def test_generation_stops_at_its_target_the_size_plus_a_quarter_rounded_up_and_exits_0(
    corpus_vault: Path,
) -> None:
    author = CanaryAuthor(EVERY_RECORD)

    run = generate(author, "--seed", SEED, "--size", "2", confirm_usd=GENEROUS_USD)

    summary = printed(run)
    assert run.exit_code == 0, command_text(run)
    assert (summary["stopped_by"], summary["accepted"]) == ("target", 3)
    assert author.generator_order() == selection_order(SEED, keys(ELIGIBLE))[:3]


def test_generation_that_runs_out_of_records_says_so_exits_1_and_keeps_what_it_wrote(
    corpus_vault: Path,
) -> None:
    run = generate(
        CanaryAuthor(EVERY_RECORD), "--seed", SEED, "--size", "40", confirm_usd=GENEROUS_USD
    )

    assert run.exit_code == 1, command_text(run)
    assert printed(run)["stopped_by"] == "records-exhausted"
    assert (corpus_vault / STAGING_FILE).is_file()


def test_generation_starts_no_candidate_whose_calls_at_their_ceilings_would_pass_the_confirmed_amount(
    corpus_vault: Path,
) -> None:
    flags = ("--seed", SEED, "--size", "1", "--exclude-document", TEMPLATE_RECORD.key)
    confirmed = str(printed(generate(CanaryAuthor(EVERY_RECORD), *flags))["estimated_usd"])
    every_overlap_drops = {r.key: Verdict(DROP, "overlap") for r in [*LEDGER, *GUIDE, MEMO]}
    author = CanaryAuthor(EVERY_RECORD, overlap_verdicts=every_overlap_drops)

    run = generate(author, *flags, confirm_usd=confirmed)

    summary = printed(run)
    assert summary["stopped_by"] == "confirmed-amount", command_text(run)
    assert author.priced_usd() <= float(confirmed) + 1e-9
    assert float(summary["spent_usd"]) <= float(confirmed) + 1e-9
    assert len(author.of_kind(OVERLAP)) < len([*LEDGER, *GUIDE, MEMO])
    assert run.exit_code == 1
