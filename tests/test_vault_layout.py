"""Behavioral contract of the single folder-family module.

Derived from the folder-family contract, not from the implementation --
``core/vault_layout.py`` did not exist when this file was written, so every
expectation below is specified independently of it:

- ``RESERVED_TOP_LEVEL_NAMES`` is declared exactly once, a ``frozenset``, and
  now includes ``"notes"`` alongside the six names that exist today;
- ``TOP_LEVEL_FAMILY_DIRS`` is exactly ``{"sources", "notes"}``;
- ``SCORED_FAMILIES`` is exactly ``{"page", "source"}`` -- ``"note"`` is
  deliberately excluded, since that exclusion is the entire point of the
  folder-family concept;
- ``family_of``/``topic_of`` are **identity-preserving** for every layout that
  exists in a real vault today (``<topic>/page.md``, ``sources/<topic>/x.md``,
  a nested subdirectory under a topic such as guillotine reports,
  ``<topic>/SCHEMA.md``, and the vault-root reserved files) -- this is the
  guard against a "behaviour-preserving refactor" silently moving topic
  attribution and, downstream, eval scores. Only the
  previously-unrepresentable ``notes/<topic>/...`` layout is allowed to
  return something genuinely new;
- ``notes/<topic>/...`` mirrors ``sources/<topic>/...``'s existing
  ``len(parts) >= 3`` threshold for deriving a topic from a family
  directory, exactly as today's ``_classify`` does for ``sources/``;
- a structurally invalid vault-relative path (absolute, escaping the vault
  via a ``..`` segment anywhere, or empty) raises ``ValueError`` rather than
  silently returning a garbage topic derived from ``".."`` or ``"/"`` as a
  path segment -- a decision pinned by this test file, since no prior
  behaviour exists to preserve for these inputs (today's ``_classify`` was
  never exercised with them and would either crash with an unrelated
  ``IndexError`` or return nonsense);
- a dot-prefixed top-level segment (e.g. ``.knotica/...``) is *not*
  special-cased -- every real call site already filters dot-folders out of
  its own file walk before ``family_of``/``topic_of`` ever see them, so this
  module does not re-implement that filtering; a bare root-level filename
  with no reserved-name significance is governed by the same positional
  ``len(parts) == 1`` rule as the reserved root files, not by a reserved-name
  lookup (that business logic lives in ``lint._check_reserved_names``).
"""

from pathlib import PurePosixPath

import pytest

from knotica.core.vault_layout import (
    CANARY_DIR,
    NOTES_DIR,
    RESERVED_TOP_LEVEL_NAMES,
    SCORED_FAMILIES,
    SOURCES_DIR,
    TOP_LEVEL_FAMILY_DIRS,
    Landing,
    family_of,
    is_canary_location,
    is_dot_location,
    is_protected_machine_record,
    machine_record_kind,
    merge_refusal,
    topic_of,
)

# ---------------------------------------------------------------------------
# Module-level constants -- the single declaration, its family/scoring sets.
# ---------------------------------------------------------------------------


def test_reserved_top_level_names_is_a_frozenset_of_the_six_pre_existing_names_plus_notes():
    assert isinstance(RESERVED_TOP_LEVEL_NAMES, frozenset)
    assert RESERVED_TOP_LEVEL_NAMES == frozenset(
        {
            "sources",
            "notes",
            "index.md",
            "log.md",
            "SCHEMA.md",
            "START_HERE.md",
            ".knotica",
            ".git",
        }
    )


def test_notes_is_a_member_of_reserved_top_level_names():
    assert "notes" in RESERVED_TOP_LEVEL_NAMES


def test_top_level_family_dirs_is_exactly_sources_and_notes():
    assert TOP_LEVEL_FAMILY_DIRS == frozenset({SOURCES_DIR, NOTES_DIR})
    assert TOP_LEVEL_FAMILY_DIRS == frozenset({"sources", "notes"})


def test_sources_dir_and_notes_dir_constants_are_the_literal_directory_names():
    assert SOURCES_DIR == "sources"
    assert NOTES_DIR == "notes"


def test_scored_families_is_page_and_source_only_note_is_never_scored():
    assert SCORED_FAMILIES == frozenset({"page", "source"})
    assert "note" not in SCORED_FAMILIES


# ---------------------------------------------------------------------------
# family_of / topic_of -- identity-preserving for every layout that exists
# today (only notes/<topic>/... may return something new).
# ---------------------------------------------------------------------------

#: (rel_path, expected_family, expected_topic) for every layout a real vault
#: contains today. Hand-derived from the vault constitution and the codebase's
#: own path helpers (e.g. ``guillotine/paths.py:reports_dir``), independently
#: of the not-yet-written implementation.
EXISTING_LAYOUTS = (
    # A plain content page.
    ("agentic-systems/agent-memory.md", "page", "agentic-systems"),
    # A stored source under sources/<topic>/.
    ("sources/agentic-systems/wang2024awm.md", "source", "agentic-systems"),
    # A nested subdirectory under a topic (guillotine reports,
    # vault-template/SCHEMA.md:177's documented `reports/*.md` family) --
    # still just a page of its first path segment, regardless of depth.
    ("agentic-systems/reports/guillotine/2026-07-01-1200.md", "page", "agentic-systems"),
    # A topic's schema overlay.
    ("agentic-systems/SCHEMA.md", "page", "agentic-systems"),
    # Vault-root reserved files -- no topic.
    ("index.md", "page", ""),
    ("log.md", "page", ""),
    ("START_HERE.md", "page", ""),
    ("SCHEMA.md", "page", ""),
    # The sources directory itself with no filename (2-part path) -- mirrors
    # today's _classify len(parts) >= 3 threshold: no third segment means no
    # topic can be derived.
    ("sources/agentic-systems", "source", ""),
)

NEW_LAYOUTS = (
    # notes/<topic>/... is the one layout unrepresentable before this module
    # -- it is allowed to return the genuinely new family "note".
    ("notes/agentic-systems/20260729-120000-reflection.md", "note", "agentic-systems"),
    # notes/<topic> with no filename -- same len(parts) >= 3 threshold
    # applied to notes as sources already has.
    ("notes/agentic-systems", "note", ""),
)


@pytest.mark.parametrize(("rel_path", "expected_family", "expected_topic"), EXISTING_LAYOUTS)
def test_family_and_topic_are_identity_preserved_for_every_layout_that_exists_today(
    rel_path: str, expected_family: str, expected_topic: str
) -> None:
    assert family_of(rel_path) == expected_family
    assert topic_of(rel_path) == expected_topic


@pytest.mark.parametrize(("rel_path", "expected_family", "expected_topic"), NEW_LAYOUTS)
def test_notes_layout_is_the_only_case_allowed_to_return_something_new(
    rel_path: str, expected_family: str, expected_topic: str
) -> None:
    assert family_of(rel_path) == expected_family
    assert topic_of(rel_path) == expected_topic


# ---------------------------------------------------------------------------
# Edge cases: inputs that are not a legitimate vault-relative content path.
# ---------------------------------------------------------------------------

INVALID_VAULT_RELATIVE_PATHS = (
    pytest.param("../escape.md", id="leading-parent-segment"),
    pytest.param("agentic-systems/../../etc/passwd", id="embedded-parent-segment"),
    pytest.param("/agentic-systems/page.md", id="absolute-path"),
    pytest.param("", id="empty-string"),
)


@pytest.mark.parametrize("rel_path", INVALID_VAULT_RELATIVE_PATHS)
def test_family_of_raises_on_a_path_that_is_not_vault_relative(rel_path: str) -> None:
    with pytest.raises(ValueError):
        family_of(rel_path)


@pytest.mark.parametrize("rel_path", INVALID_VAULT_RELATIVE_PATHS)
def test_topic_of_raises_on_a_path_that_is_not_vault_relative(rel_path: str) -> None:
    with pytest.raises(ValueError):
        topic_of(rel_path)


def test_dot_prefixed_top_level_segment_is_not_special_cased():
    # .knotica/ and .git/ are already excluded from every real call site's
    # file walk before family_of/topic_of ever see them (ripgrep's docstring:
    # "dot-folders ... are skipped"; iter_page_paths does the same). This
    # module does not re-implement that filtering -- a dot-prefixed segment
    # falls through the same positional rule as any other non-family
    # top-level directory, exactly like today's _classify.
    assert family_of(".knotica/locks/vault.lock") == "page"
    assert topic_of(".knotica/locks/vault.lock") == ".knotica"


def test_bare_root_level_filename_with_no_reserved_name_significance_has_no_topic():
    # The len(parts) == 1 rule is positional, not a reserved-names lookup --
    # that business logic lives in lint._check_reserved_names, not here.
    assert family_of("scratch.md") == "page"
    assert topic_of("scratch.md") == ""


# ---------------------------------------------------------------------------
# Machine records only knotica writes on the default branch: no merge brings one in.
# ---------------------------------------------------------------------------

#: Case-folds to an ASCII ``k``, so ``.<KELVIN SIGN>notica`` is ``.knotica`` on a
#: case-insensitive filesystem.
KELVIN_SIGN = "\N{KELVIN SIGN}"


@pytest.mark.parametrize(
    "rel_path",
    (
        pytest.param("agentic-systems/.knotica/loop-state.json", id="a-topics-loop-state"),
        pytest.param(
            "agentic-systems/.knotica/noise/20261208T101500Z-0a1b2c3d.json",
            id="a-topics-noise-record",
        ),
        pytest.param("agentic-systems/.knotica/noise/nested/stray.json", id="deeper-under-noise"),
        pytest.param("agentic-systems/.knotica/Verdicts/v1.JSON", id="a-verdict-case-folded"),
    ),
)
def test_a_topics_loop_state_and_anything_under_its_noise_folder_are_protected(
    rel_path: str,
) -> None:
    assert is_protected_machine_record(rel_path)


@pytest.mark.parametrize(
    "rel_path",
    (
        pytest.param(".knotica/loop-state.json", id="vault-root-machine-folder"),
        pytest.param("agentic-systems/.knotica/noise", id="the-noise-folder-itself"),
        pytest.param("agentic-systems/.knotica/verdicts", id="the-verdicts-folder-itself"),
        pytest.param("agentic-systems/verdicts/page.md", id="a-page-folder-named-verdicts"),
        pytest.param("agentic-systems/.knotica/metrics.jsonl", id="the-evaluations-record"),
        pytest.param("agentic-systems/.knotica/eval-runs/gen-1/manifest.json", id="a-run-manifest"),
        pytest.param("agentic-systems/.knotica/compiled/query_v1.json", id="a-compiled-artifact"),
        pytest.param("agentic-systems/loop-state.json", id="a-page-named-like-the-state"),
        pytest.param("agentic-systems/noise/page.md", id="a-page-folder-named-noise"),
        pytest.param("agentic-systems/sub/.knotica/loop-state.json", id="nested-below-a-topic"),
        pytest.param(".knotica/prompts/query.md", id="a-root-prompt"),
    ),
)
def test_every_other_path_a_merge_brings_in_is_not_protected(rel_path: str) -> None:
    assert not is_protected_machine_record(rel_path)


@pytest.mark.parametrize(
    "rel_path",
    (
        pytest.param("agentic-systems/.knotica/LOOP-STATE.JSON", id="upper-case-state-name"),
        pytest.param("agentic-systems/.KNOTICA/loop-state.json", id="upper-case-machine-folder"),
        pytest.param("agentic-systems/.knotica/Noise/n1.json", id="capitalized-noise-folder"),
        pytest.param(
            f"agentic-systems/.{KELVIN_SIGN}notica/loop-state.json", id="kelvin-sign-for-k"
        ),
    ),
)
def test_a_spelling_a_case_insensitive_filesystem_folds_onto_a_record_is_protected(
    rel_path: str,
) -> None:
    # On the macOS default filesystem each of these lands on the real record.
    assert is_protected_machine_record(rel_path)


@pytest.mark.parametrize("rel_path", INVALID_VAULT_RELATIVE_PATHS)
def test_is_protected_machine_record_raises_on_a_path_that_is_not_vault_relative(
    rel_path: str,
) -> None:
    with pytest.raises(ValueError):
        is_protected_machine_record(rel_path)


# ---------------------------------------------------------------------------
# What a merge may not leave behind: the records, and anything standing in for
# the folders they are read through.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("rel_path", "landing"),
    (
        pytest.param("agentic-systems", "link", id="a-link-for-an-existing-topic"),
        pytest.param("new-topic", "link", id="a-link-for-a-new-topic"),
        pytest.param(".knotica", "link", id="a-link-for-the-vaults-machine-folder"),
        pytest.param("agentic-systems/.knotica", "link", id="a-link-for-the-machine-folder"),
        pytest.param("agentic-systems/.knotica", "file", id="a-file-for-the-machine-folder"),
        pytest.param("agentic-systems/.knotica/noise", "link", id="a-link-for-the-records"),
        pytest.param("agentic-systems/.knotica/noise", "file", id="a-file-for-the-records"),
        pytest.param("agentic-systems/.knotica/metrics.jsonl", "link", id="a-link-in-the-folder"),
        pytest.param("agentic-systems/.knotica/datasets", "link", id="a-link-for-a-subfolder"),
        pytest.param("agentic-systems/.KNOTICA", "link", id="upper-case-machine-folder"),
        pytest.param("agentic-systems/.Knotica/NOISE", "link", id="mixed-case-records-folder"),
        pytest.param(f"agentic-systems/.{KELVIN_SIGN}notica", "link", id="kelvin-sign-for-k"),
        pytest.param("agentic-systems/.knotica/loop-state.json", "nothing", id="a-deleted-state"),
        pytest.param("agentic-systems/.knotica/loop-state.json", "link", id="a-linked-state"),
        pytest.param("agentic-systems/.knotica/noise/n1.json", "file", id="a-record"),
    ),
)
def test_a_merge_may_not_leave_a_record_or_a_stand_in_for_the_folders_it_is_read_through(
    rel_path: str, landing: Landing
) -> None:
    assert merge_refusal(rel_path, landing) is not None


@pytest.mark.parametrize(
    ("rel_path", "landing"),
    (
        pytest.param("agentic-systems/figures/plot.png", "link", id="a-link-among-pages"),
        pytest.param("sources/agentic-systems", "link", id="a-link-for-a-sources-folder"),
        pytest.param("index.md", "file", id="a-file-at-the-top-level"),
        pytest.param("agentic-systems/.knotica/metrics.jsonl", "file", id="an-evaluations-record"),
        pytest.param("agentic-systems/.knotica", "nothing", id="a-removed-stand-in"),
        pytest.param("agentic-systems/.knotica/noise", "nothing", id="a-removed-records-stand-in"),
        pytest.param("agentic-systems/sub/.knotica", "link", id="a-link-below-a-pages-folder"),
    ),
)
def test_a_merge_may_leave_anything_else(rel_path: str, landing: Landing) -> None:
    assert merge_refusal(rel_path, landing) is None


def test_a_refusal_says_a_link_stands_where_the_machine_folder_belongs() -> None:
    assert merge_refusal("agentic-systems/.knotica", "link") == (
        "a link where a topic's machine folder belongs"
    )


# ---------------------------------------------------------------------------
# A topic's frozen golden set: only a person's freeze writes it, so no merge may
# change it -- and nothing else in its datasets folder is held back.
# ---------------------------------------------------------------------------

GOLDEN_SET_REFUSAL = "a topic's frozen golden set"


@pytest.mark.parametrize(
    ("rel_path", "landing"),
    (
        pytest.param("agentic-systems/.knotica/datasets/golden.jsonl", "file", id="the-questions"),
        pytest.param("agentic-systems/.knotica/datasets/MANIFEST.json", "file", id="the-manifest"),
        pytest.param("agentic-systems/.knotica/datasets/golden.jsonl", "nothing", id="deleted"),
        pytest.param("agentic-systems/.knotica/datasets/MANIFEST.json", "link", id="a-link"),
        pytest.param("agentic-systems/.knotica/datasets/manifest.json", "file", id="lower-case"),
        pytest.param("agentic-systems/.KNOTICA/Datasets/GOLDEN.JSONL", "file", id="upper-case"),
        pytest.param("new-topic/.knotica/datasets/golden.jsonl", "file", id="a-topic-with-none"),
    ),
)
def test_a_merge_may_not_change_a_topics_frozen_golden_set(rel_path: str, landing: Landing) -> None:
    assert merge_refusal(rel_path, landing) == GOLDEN_SET_REFUSAL


def test_the_golden_set_the_freeze_writes_is_the_one_a_merge_may_not_change() -> None:
    from knotica.evals.golden.contract import golden_dataset_path, golden_manifest_path

    refusals = {
        merge_refusal(path("agentic-systems"), "file")
        for path in (
            golden_dataset_path,
            golden_manifest_path,
        )
    }

    assert refusals == {GOLDEN_SET_REFUSAL}


@pytest.mark.parametrize(
    ("landing", "refusal"),
    (
        pytest.param("link", "a link where a topic's datasets folder belongs", id="a-link"),
        pytest.param("file", "a file where a topic's datasets folder belongs", id="a-file"),
    ),
)
def test_nothing_but_a_folder_may_stand_where_a_topics_datasets_folder_belongs(
    landing: Landing, refusal: str
) -> None:
    assert merge_refusal("agentic-systems/.knotica/DATASETS", landing) == refusal


@pytest.mark.parametrize(
    "rel_path",
    (
        pytest.param("agentic-systems/.knotica/datasets/golden.staging.jsonl", id="staging"),
        pytest.param("agentic-systems/.knotica/datasets/qa.jsonl", id="the-training-set"),
        pytest.param("agentic-systems/.knotica/compiled/MANIFEST.json", id="a-compiles-manifest"),
        pytest.param("agentic-systems/datasets/golden.jsonl", id="a-page-folder-named-datasets"),
        pytest.param(".knotica/datasets/golden.jsonl", id="vault-root-machine-folder"),
        pytest.param("agentic-systems/sub/.knotica/datasets/golden.jsonl", id="nested"),
    ),
)
def test_every_other_file_beside_or_named_like_the_golden_set_may_merge(rel_path: str) -> None:
    assert merge_refusal(rel_path, "file") is None


@pytest.mark.parametrize(
    ("rel_path", "landing", "refusal"),
    (
        pytest.param("agentic-systems/.knotica/loop-state.json", "nothing", "a topic's loop state", id="state"),
        pytest.param("agentic-systems/.knotica/noise/n1.json", "file", "a measurement record", id="noise"),
    ),
)  # fmt: skip
def test_a_merge_refused_before_the_canary_is_refused_with_the_same_words(
    rel_path: str, landing: Landing, refusal: str
) -> None:
    assert merge_refusal(rel_path, landing) == refusal


@pytest.mark.parametrize("landing", ("file", "nothing"))
@pytest.mark.parametrize(
    "rel_path",
    (
        pytest.param("agentic-systems/canary/x.md", id="a-page-folder-named-canary"),
        pytest.param("agentic-systems/.knotica/canaryx/x.md", id="a-longer-name"),
        pytest.param(".knotica/canary/x.md", id="the-root-machine-folder"),
    ),
)
def test_a_folder_or_name_that_only_resembles_the_canary_folder_still_merges(
    rel_path: str, landing: Landing
) -> None:
    assert merge_refusal(rel_path, landing) is None


CANARY_REFUSAL = "a file of a topic's canary folder"
REVIEWED_REFUSAL = "a topic's reviewed golden candidates"
CANARY_FILES = (
    pytest.param("agentic-systems/.knotica/canary/canary.jsonl", id="the-questions"),
    pytest.param("agentic-systems/.knotica/canary/readings/r1.json", id="a-reading"),
    pytest.param("new-topic/.KNOTICA/Canary/State.JSON", id="case-folded-a-topic-with-none"),
)


@pytest.mark.parametrize("landing", ("file", "link", "nothing"))
@pytest.mark.parametrize("rel_path", CANARY_FILES)
def test_a_merge_may_not_change_a_file_of_a_topics_canary_folder(
    rel_path: str, landing: Landing
) -> None:
    assert merge_refusal(rel_path, landing) == CANARY_REFUSAL


@pytest.mark.parametrize("landing", ("file", "link"))
def test_nothing_but_a_folder_may_stand_where_a_topics_canary_folder_belongs(
    landing: Landing,
) -> None:
    assert merge_refusal("agentic-systems/.KNOTICA/CANARY", landing) == (
        f"a {landing} where a topic's canary folder belongs"
    )


@pytest.mark.parametrize("landing", ("file", "link", "nothing"))
def test_a_merge_may_not_change_a_topics_reviewed_golden_candidates(landing: Landing) -> None:
    from knotica.core.golden_review import reviewed_relative_path

    reviewed = reviewed_relative_path("agentic-systems")
    assert merge_refusal(reviewed.upper(), landing) == REVIEWED_REFUSAL
    assert merge_refusal(reviewed, landing) == REVIEWED_REFUSAL


# ---------------------------------------------------------------------------
# A topic's autonomy switch and the vault's format record: only a person's switch writes
# the first and only a build's first write on the default branch writes the second, so no
# merge may change either. The format record is the first record kind at the vault's root.
# ---------------------------------------------------------------------------

AUTONOMY_REFUSAL = "a topic's autonomy switch"
FORMAT_REFUSAL = "the vault's format record"
FLOORS_REFUSAL = "a topic's floors switch"


@pytest.mark.parametrize("landing", ("file", "link", "nothing"))
@pytest.mark.parametrize(
    ("rel_path", "kind", "refusal"),
    (
        pytest.param(
            "agentic-systems/.knotica/autonomy.json", "autonomy", AUTONOMY_REFUSAL, id="a-switch"
        ),
        pytest.param(
            "new-topic/.KNOTICA/Autonomy.JSON", "autonomy", AUTONOMY_REFUSAL, id="case-folded"
        ),
        pytest.param("a-topic/.knotica/floors.json", "floors-switch", FLOORS_REFUSAL, id="floors"),
        pytest.param(
            "a-topic/.Knotica/FLOORS.json", "floors-switch", FLOORS_REFUSAL, id="floors-folded"
        ),
        pytest.param(".knotica/format.json", "format", FORMAT_REFUSAL, id="the-format-record"),
        pytest.param(".KNOTICA/Format.JSON", "format", FORMAT_REFUSAL, id="case-folded-format"),
        pytest.param(
            f".{KELVIN_SIGN}notica/format.json", "format", FORMAT_REFUSAL, id="kelvin-sign-for-k"
        ),
    ),
)
def test_a_merge_may_not_change_a_topics_switches_or_the_format_record(
    rel_path: str, kind: str, refusal: str, landing: Landing
) -> None:
    assert machine_record_kind(rel_path) == kind
    assert is_protected_machine_record(rel_path)
    assert merge_refusal(rel_path, landing) == refusal


@pytest.mark.parametrize(
    "rel_path",
    (
        pytest.param(".knotica/autonomy.json", id="a-switch-at-the-root"),
        pytest.param(".knotica/floors.json", id="a-floors-switch-at-the-root"),
        pytest.param("agentic-systems/floors.json", id="a-page-named-like-the-floors-switch"),
        pytest.param("agentic-systems/.knotica/format.json", id="a-format-record-in-a-topic"),
        pytest.param("agentic-systems/autonomy.json", id="a-page-named-like-the-switch"),
        pytest.param("agentic-systems/format.json", id="a-page-named-like-the-format-record"),
        pytest.param("format.json", id="a-file-at-the-top-level"),
        pytest.param(".knotica/prompts/format.json", id="deeper-in-the-roots-machine-folder"),
        pytest.param("agentic-systems/.knotica/autonomy.json/x", id="below-a-switch"),
        pytest.param("agentic-systems/sub/.knotica/autonomy.json", id="nested-below-a-topic"),
        pytest.param(".knotica/format.jsonl", id="a-longer-name"),
    ),
)
def test_what_only_resembles_a_switch_or_the_format_record_is_not_one(rel_path: str) -> None:
    assert machine_record_kind(rel_path) is None


def test_the_switches_a_writer_stores_are_the_ones_no_merge_changes_and_no_repair_restores() -> (
    None
):
    from knotica.core.autonomy import autonomy_path
    from knotica.core.floors.switch import floors_switch_path
    from knotica.core.operations.unattended_repair_read import is_never_restored

    stored = {
        autonomy_path("agentic-systems"): "autonomy",
        floors_switch_path("agentic-systems"): "floors-switch",
    }

    assert {path: machine_record_kind(path) for path in stored} == stored
    assert all(map(is_never_restored, stored))


# ---------------------------------------------------------------------------
# A topic's goals and its charter: each is written by the one writer of the pair, on the
# default branch, so no merge may add, change, delete or link either.
# ---------------------------------------------------------------------------

GOALS_REFUSAL = "a topic's goals record"
CHARTER_REFUSAL = "a topic's charter"


@pytest.mark.parametrize("landing", ("file", "link", "nothing"))
@pytest.mark.parametrize(
    ("rel_path", "kind", "refusal"),
    (
        pytest.param("agentic-systems/.knotica/goals.json", "goals", GOALS_REFUSAL, id="goals"),
        pytest.param("new-topic/.KNOTICA/Goals.JSON", "goals", GOALS_REFUSAL, id="goals-folded"),
        pytest.param(
            f"agentic-systems/.{KELVIN_SIGN}notica/goals.json", "goals", GOALS_REFUSAL, id="kelvin"
        ),
        pytest.param(
            "agentic-systems/.knotica/charter.json", "charter", CHARTER_REFUSAL, id="charter"
        ),
        pytest.param(
            "new-topic/.KNOTICA/Charter.JSON", "charter", CHARTER_REFUSAL, id="charter-folded"
        ),
    ),
)
def test_a_merge_may_not_change_a_topics_goals_or_its_charter(
    rel_path: str, kind: str, refusal: str, landing: Landing
) -> None:
    assert machine_record_kind(rel_path) == kind
    assert is_protected_machine_record(rel_path)
    assert merge_refusal(rel_path, landing) == refusal


@pytest.mark.parametrize(
    "rel_path",
    (
        pytest.param(".knotica/goals.json", id="goals-at-the-root"),
        pytest.param("agentic-systems/goals.json", id="a-page-named-like-the-goals"),
        pytest.param("agentic-systems/charter.json", id="a-page-named-like-the-charter"),
        pytest.param("agentic-systems/.knotica/goals.json/x", id="below-the-goals"),
        pytest.param("agentic-systems/.knotica/charter.jsonl", id="a-longer-name"),
        pytest.param("agentic-systems/sub/.knotica/goals.json", id="nested-below-a-topic"),
        pytest.param("agentic-systems/.knotica/datasets/goals.json", id="in-the-datasets-folder"),
    ),
)
def test_what_only_resembles_the_goals_or_the_charter_is_not_one(rel_path: str) -> None:
    assert machine_record_kind(rel_path) is None


def test_the_paths_the_goals_writer_stores_are_the_ones_a_merge_may_not_change() -> None:
    from knotica.core.goals.record import charter_path, goals_path

    assert machine_record_kind(goals_path("agentic-systems")) == "goals"
    assert machine_record_kind(charter_path("agentic-systems")) == "charter"


@pytest.mark.parametrize("landing", ("file", "link", "nothing"))
def test_a_merge_may_not_change_a_candidates_verdict_and_no_repair_restores_one(
    landing: Landing,
) -> None:
    from knotica.core.floors.recorded import verdict_record_path
    from knotica.core.operations.unattended_repair_read import is_never_restored

    stored = verdict_record_path("agentic-systems", "agentic-systems.0123456789ab.5be01c9a")

    assert machine_record_kind(stored) == "verdict"
    assert merge_refusal(stored, landing) == "the record of a candidate's verdict"
    assert is_never_restored(stored)


@pytest.mark.parametrize("landing", ("file", "link"))
def test_nothing_but_a_folder_may_stand_where_a_topics_verdicts_belong(landing: Landing) -> None:
    assert merge_refusal("agentic-systems/.knotica/verdicts", landing) == (
        f"a {landing} where a topic's verdicts folder belongs"
    )


VAULT_CHARTER_REFUSAL = "a vault's charter"


@pytest.mark.parametrize("landing", ("file", "link", "nothing"))
@pytest.mark.parametrize(
    "rel_path",
    (
        pytest.param(".knotica/charter.json", id="vault-charter"),
        pytest.param(".KNOTICA/Charter.JSON", id="vault-charter-folded"),
        pytest.param(f".{KELVIN_SIGN}notica/charter.json", id="kelvin"),
    ),
)
def test_a_merge_may_not_change_the_vaults_own_charter(rel_path: str, landing: Landing) -> None:
    assert machine_record_kind(rel_path) == "vault-charter"
    assert is_protected_machine_record(rel_path)
    assert merge_refusal(rel_path, landing) == VAULT_CHARTER_REFUSAL


def test_the_charter_of_a_topic_named_like_the_machine_folder_is_still_a_topics() -> None:
    assert machine_record_kind(".knotica/.knotica/charter.json") == "charter"


# ---------------------------------------------------------------------------
# The vault root's own machine folder: the ingest journal, the loop's markers and the
# nonces are written there directly, following a link, so no merge may leave one there.
# ---------------------------------------------------------------------------

ROOT_MACHINE_FOLDER_LINK = "a link inside the vault's machine folder"


@pytest.mark.parametrize(
    "rel_path",
    (
        pytest.param(".knotica/ingest-activity.jsonl", id="the-journal"),
        pytest.param(".knotica/locks", id="the-markers-folder"),
        pytest.param(".knotica/locks/run_once-nonce-agentic-systems.json", id="a-nonce"),
        pytest.param(".knotica/prompts", id="the-root-prompts-folder"),
        pytest.param(".knotica/prompts/query.md", id="a-root-prompt"),
        pytest.param(".KNOTICA/Ingest-Activity.JSONL", id="upper-case"),
    ),
)
def test_a_merge_may_not_leave_a_link_under_the_vault_roots_machine_folder(rel_path: str) -> None:
    assert merge_refusal(rel_path, "link") == ROOT_MACHINE_FOLDER_LINK


@pytest.mark.parametrize("landing", ("file", "nothing"))
def test_a_merge_may_change_a_root_prompt(landing: Landing) -> None:
    assert merge_refusal(".knotica/prompts/query.md", landing) is None


def test_a_link_at_the_vault_roots_machine_folder_is_refused_as_a_top_level_link() -> None:
    assert merge_refusal(".knotica", "link") == (
        "a link at the vault's top level, where a topic's folder belongs"
    )


# ---------------------------------------------------------------------------
# Git's own control files: they change how git reads, writes and tracks every file of
# the vault, so no merge may add, change or delete one, at any depth.
# ---------------------------------------------------------------------------

CONTROL_FILE_REFUSAL = (
    "one of git's own control files, which change how git reads, writes and tracks "
    "the vault's files"
)


@pytest.mark.parametrize("landing", ("file", "link", "nothing"))
@pytest.mark.parametrize(
    "rel_path",
    (
        pytest.param(".gitattributes", id="root-attributes"),
        pytest.param(".gitignore", id="root-ignore"),
        pytest.param(".gitmodules", id="root-modules"),
        pytest.param("agentic-systems/.gitattributes", id="a-topics-attributes"),
        pytest.param("agentic-systems/.knotica/.gitignore", id="in-a-machine-folder"),
        pytest.param(".knotica/locks/.gitignore", id="in-the-roots-machine-folder"),
        pytest.param("sources/agentic-systems/.GitAttributes", id="mixed-case"),
        pytest.param(".GITIGNORE", id="upper-case"),
    ),
)
def test_a_merge_may_not_add_change_or_delete_a_git_control_file(
    rel_path: str, landing: Landing
) -> None:
    assert merge_refusal(rel_path, landing) == CONTROL_FILE_REFUSAL


@pytest.mark.parametrize(
    "rel_path",
    (
        pytest.param("agentic-systems/gitattributes.md", id="a-page-named-after-one"),
        pytest.param("agentic-systems/.gitattributes/page.md", id="a-folder-named-after-one"),
        pytest.param("agentic-systems/.gitkeep", id="another-dot-git-name"),
    ),
)
def test_a_name_that_only_resembles_a_git_control_file_still_merges(rel_path: str) -> None:
    assert merge_refusal(rel_path, "file") is None


# ---------------------------------------------------------------------------
# Dot locations and the canary folder -- pure predicates over a location.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("location", "expected"),
    (
        pytest.param("a/b.md", False, id="an-ordinary-page"),
        pytest.param(".knotica/x", True, id="a-root-machine-folder"),
        pytest.param("a/.knotica/canary/x.md", True, id="a-topics-machine-folder"),
        pytest.param("a/./b", False, id="a-dot-segment-is-folded-away"),
        pytest.param("./figure.png", False, id="a-leading-dot-segment-is-folded-away"),
        pytest.param("a/.hidden", True, id="a-hidden-file"),
        pytest.param("a/b.d/c.md", False, id="a-dot-inside-a-name-is-not-a-dot-segment"),
    ),
)
def test_a_location_is_a_dot_location_when_any_segment_begins_with_a_dot(
    location: str, expected: bool
) -> None:
    assert is_dot_location(PurePosixPath(location)) is expected


@pytest.mark.parametrize(
    "location",
    (
        pytest.param("/a/b.md", id="absolute"),
        pytest.param("..", id="parent-only"),
        pytest.param("a/../b", id="embedded-parent"),
    ),
)
def test_a_dot_location_test_refuses_a_path_that_is_not_a_vault_relative_location(
    location: str,
) -> None:
    with pytest.raises(ValueError):
        is_dot_location(PurePosixPath(location))


def test_the_canary_folder_is_named_canary() -> None:
    assert CANARY_DIR == "canary"


@pytest.mark.parametrize(
    ("location", "expected"),
    (
        pytest.param("agentic-systems/.knotica/canary/questions.jsonl", True, id="a-file-in-it"),
        pytest.param("agentic-systems/.knotica/canary/deep/x.md", True, id="a-file-below-it"),
        pytest.param("agentic-systems/.knotica/canary", True, id="the-folder-itself"),
        pytest.param("agentic-systems/.KNOTICA/CANARY/x.md", True, id="case-folded"),
        pytest.param("agentic-systems/.knotica/noise/x.json", False, id="a-sibling-folder"),
        pytest.param("agentic-systems/.knotica", False, id="the-machine-folder-itself"),
        pytest.param("agentic-systems/canary/x.md", False, id="an-ordinary-folder-so-named"),
        pytest.param(".knotica/canary/x.md", False, id="the-root-machine-folder"),
        pytest.param("agentic-systems/.knotica/canaryx/x.md", False, id="a-longer-name"),
    ),
)
def test_a_location_is_a_canary_location_at_or_under_a_topics_canary_folder(
    location: str, expected: bool
) -> None:
    assert is_canary_location(PurePosixPath(location)) is expected


def test_a_canary_location_test_refuses_a_path_that_is_not_a_vault_relative_location() -> None:
    with pytest.raises(ValueError):
        is_canary_location(PurePosixPath("a/../.knotica/canary/x.md"))
