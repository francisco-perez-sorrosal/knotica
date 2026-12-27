"""The source preservation floor: no stored source is lost from the topic's pages, or damaged.

A lost source passes only when a person put a passage citing it on trial. What the floor cannot
tell asks a person to look, and nothing excuses a damaged source.
"""

from __future__ import annotations

import pytest

from knotica.core.floors import preservation
from knotica.core.floors.change import (
    Another,
    Applier,
    Blob,
    Change,
    Entry,
    EntryKind,
    NotText,
    Person,
    Snapshot,
    Text,
    Trial,
    TrialVerdict,
    Unnamed,
)
from knotica.core.floors.verdict import Finding, FloorResult, Outcome

TOPIC = "memory-core"
PAGE, OTHER_PAGE = f"{TOPIC}/a.md", f"{TOPIC}/concepts/b.md"
RIVERA, OKAFOR = "rivera2021tides", "okafor2019salt"
RIVERA_PATH, OKAFOR_PATH = f"sources/{TOPIC}/{RIVERA}.md", f"sources/{TOPIC}/{OKAFOR}.md"
FOREIGN_PATH = "sources/second/lind2018silence.md"
STORED = "---\ntitle: One\n---\nThe tide.\n"
SOURCES: dict[str, str | None] = {RIVERA_PATH: STORED, OKAFOR_PATH: "The salt.\n"}
CITING, SILENT = f"It rises ({RIVERA}).", "It rises."
NOT_UTF8 = "the file is not UTF-8 text"
LOST = f"No page of the topic cites {RIVERA_PATH} any more, and on the base {PAGE} did"

Files = dict[str, str | None]


def snapshot(files: Files, commit: str, links: tuple[str, ...] = ()) -> Snapshot:
    """The given texts; ``None`` stands for a file whose bytes cannot be had, ``links`` for
    symbolic links."""
    ids = {path: f"id of {path if text is None else repr(text)}" for path, text in files.items()}
    blobs: dict[str, Blob] = {
        ids[path]: NotText(NOT_UTF8) if text is None else Text(text) for path, text in files.items()
    }
    entries = {path: Entry(EntryKind.FILE, object_id) for path, object_id in ids.items()}
    entries |= {path: Entry(EntryKind.LINK, "elsewhere") for path in links}
    return Snapshot(commit=commit, entries=entries, blobs=blobs)


def judged(
    base: Files,
    after: Files,
    *,
    trials: tuple[Trial, ...] = (),
    unreadable_trials: tuple[str, ...] = (),
    links: tuple[str, ...] = (),
) -> FloorResult:
    """The floor's answer; ``links`` stand in the change alone."""
    return preservation.check(
        Change(
            TOPIC,
            base=snapshot(base, "b" * 40),
            after=snapshot(after, "a" * 40, links),
            trials=trials,
            unreadable_trials=unreadable_trials,
        )
    )


def trial(
    name: str = "t1",
    *,
    verdict: TrialVerdict = TrialVerdict.RETRACT,
    passages: tuple[str, ...] = (CITING,),
    applier: Applier | None = None,
) -> Trial:
    return Trial(name, verdict, passages, applier or Person())


def lost_with(*trials: Trial, unreadable: tuple[str, ...] = ()) -> Finding:
    """The one finding when the only citation of a source goes, with these trials on the base."""
    result = judged(
        {**SOURCES, PAGE: CITING},
        {**SOURCES, PAGE: SILENT},
        trials=trials,
        unreadable_trials=unreadable,
    )
    (finding,) = result.findings
    assert (finding.page, finding.about) == (None, RIVERA)
    return finding


# --- what is judged -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("base", "after"),
    [
        pytest.param({PAGE: SILENT}, {PAGE: "It falls."}, id="no-source-on-the-base"),
        pytest.param({PAGE: SILENT}, {**SOURCES, PAGE: CITING}, id="the-first-sources"),
        pytest.param(
            {FOREIGN_PATH: "Silence.", PAGE: f"See [[{FOREIGN_PATH}]]."},
            {FOREIGN_PATH: "Silence.", PAGE: SILENT},
            id="only-another-topics-source-cited",
        ),
        pytest.param(
            {**SOURCES, PAGE: CITING, "second/a.md": "x"},
            {**SOURCES, PAGE: CITING, "second/a.md": "y", f"{TOPIC}/SCHEMA.md": "z"},
            id="no-page-and-no-source-touched",
        ),
    ],
)
def test_a_change_with_nothing_to_preserve_is_not_applicable(base: Files, after: Files) -> None:
    assert judged(base, after) == FloorResult(examined=0)


def test_every_source_stored_on_the_base_is_examined_and_a_sound_change_lists_nothing() -> None:
    result = judged({**SOURCES, PAGE: CITING}, {**SOURCES, PAGE: f"{CITING}\n\nMore."})

    assert result == FloorResult(examined=2)


# --- a source no page cites any more --------------------------------------------------------------


def test_a_source_no_page_cites_any_more_fails_and_names_each_page_that_cited_it() -> None:
    result = judged(
        {**SOURCES, PAGE: CITING, OTHER_PAGE: f"---\nsources: [{RIVERA}]\n---\nText."},
        {**SOURCES, PAGE: SILENT},
    )

    assert result.examined == 2
    (finding,) = result.findings
    assert (finding.outcome, finding.page, finding.about) == (Outcome.FAILED, None, RIVERA)
    assert f"{PAGE}, {OTHER_PAGE}" in finding.reason


@pytest.mark.parametrize(
    "citing",
    [
        pytest.param(CITING, id="a-key"),
        pytest.param(f"See [[sources/{TOPIC}/{RIVERA}|the study]].", id="a-link"),
        pytest.param(f"---\nsources: [{RIVERA}]\n---\nText.", id="the-frontmatter-list"),
        pytest.param(f"---\nsources:\n  - {RIVERA}\n---\nText.", id="the-list-as-a-block"),
        pytest.param(f"---\nsources: {RIVERA}\n---\nText.", id="the-frontmatter-with-no-list"),
        pytest.param(
            f'---\nsources:\n  - "[[sources/{TOPIC}/{RIVERA}]]"\n---\nText.',
            id="a-link-in-the-list",
        ),
        pytest.param(
            f"---\nsources: [{RIVERA}]\nmeta: {{a: b}}\n---\nText.",
            id="a-frontmatter-that-is-broken",
        ),
    ],
)
def test_every_way_to_cite_counts_on_both_sides(citing: str) -> None:
    alone = {**SOURCES, PAGE: citing}

    dropped = judged(alone, {**SOURCES, PAGE: SILENT})
    taken_up = judged({**SOURCES, PAGE: CITING}, {**SOURCES, PAGE: SILENT, OTHER_PAGE: citing})

    assert [finding.about for finding in dropped.findings] == [RIVERA]
    assert taken_up == FloorResult(examined=2)


@pytest.mark.parametrize(
    "after",
    [
        pytest.param(f"---\ntitle: {RIVERA}\n---\nText.", id="another-field-of-the-frontmatter"),
        pytest.param(f"`{RIVERA}`", id="code"),
        pytest.param(f"{RIVERA}-notes", id="part-of-a-longer-word"),
    ],
)
def test_a_key_that_only_stands_there_keeps_no_source_cited(after: str) -> None:
    assert judged({**SOURCES, PAGE: CITING}, {**SOURCES, PAGE: after}).outcome == Outcome.FAILED


def test_a_key_with_a_space_in_it_is_cited_by_the_frontmatter_list() -> None:
    sources: Files = {f"sources/{TOPIC}/session 1.md": "Said."}
    listing = "---\nsources: [session 1]\n---\nText."

    result = judged({**sources, PAGE: listing}, {**sources, PAGE: "Text."})

    assert [finding.about for finding in result.findings] == ["session 1"]


@pytest.mark.parametrize("gone_to", ["second/a.md", f"{TOPIC}/reports/guillotine/r.md"])
def test_a_citation_that_leaves_the_topics_pages_is_lost(gone_to: str) -> None:
    result = judged({**SOURCES, PAGE: CITING}, {**SOURCES, gone_to: CITING})

    assert result.outcome == Outcome.FAILED


def test_another_topics_source_is_lost_as_one_of_its_own_is() -> None:
    base = {**SOURCES, FOREIGN_PATH: "Silence.", PAGE: f"See [[{FOREIGN_PATH}]]."}

    result = judged(base, {**base, PAGE: SILENT})

    assert (result.outcome, result.examined) == (Outcome.FAILED, 3)
    assert FOREIGN_PATH in result.findings[0].reason


def test_a_source_not_stored_on_the_base_was_never_there_to_lose() -> None:
    before = {OKAFOR_PATH: "The salt.\n", PAGE: f"See [[{RIVERA_PATH}]]."}

    result = judged(before, {**SOURCES, PAGE: SILENT})

    assert result == FloorResult(examined=1)


# --- a stored source that changes -----------------------------------------------------------------


@pytest.mark.parametrize(
    "stored",
    [
        pytest.param("---\ntitle: One\n---\nThe tidE.\n", id="one-character"),
        pytest.param("---\ntitle: One\n---\nThe tide.\r\n", id="a-line-end"),
        pytest.param("---\ntitle: One\n---\nThe tide.", id="its-last-line-end-gone"),
        pytest.param("---\ntitle: One\nThe tide.\n", id="its-frontmatter-left-open"),
    ],
)
def test_a_source_whose_body_differs_fails(stored: str) -> None:
    base = {**SOURCES, PAGE: SILENT}

    result = judged(base, {**base, RIVERA_PATH: stored})

    assert result == FloorResult(
        examined=2,
        findings=(
            Finding(Outcome.FAILED, None, RIVERA, f"The text of {RIVERA_PATH} was changed."),
        ),
    )


def test_a_source_whose_frontmatter_alone_changed_passes() -> None:
    base = {**SOURCES, PAGE: SILENT}

    result = judged(base, {**base, RIVERA_PATH: "---\ntitle: Two\n---\nThe tide.\n"})

    assert result == FloorResult(examined=2)


@pytest.mark.parametrize("moved_to", [None, f"sources/{TOPIC}/renamed2021.md"])
def test_a_source_no_longer_under_its_name_is_damaged_and_not_lost_while_a_page_names_it(
    moved_to: str | None,
) -> None:
    after: Files = {OKAFOR_PATH: "The salt.\n", PAGE: CITING}
    if moved_to:
        after[moved_to] = STORED

    result = judged({**SOURCES, PAGE: CITING}, after)

    assert result.findings == (
        Finding(Outcome.FAILED, None, RIVERA, f"{RIVERA_PATH} is no longer stored."),
    )


def test_a_source_both_lost_and_deleted_has_two_findings_and_a_trial_clears_only_the_loss() -> None:
    result = judged(
        {**SOURCES, PAGE: CITING}, {OKAFOR_PATH: "The salt.\n", PAGE: SILENT}, trials=(trial(),)
    )

    assert [(f.outcome, f.about) for f in result.findings] == [
        (Outcome.FAILED, RIVERA),
        (Outcome.PASSED, RIVERA),
    ]


def test_a_changed_source_that_cannot_be_read_on_a_side_is_a_doubt() -> None:
    text, unread = {**SOURCES, PAGE: SILENT}, {**SOURCES, RIVERA_PATH: None, PAGE: SILENT}

    for result, side in (
        (judged(text, unread), "after the change"),
        (judged(unread, text), "on the base"),
    ):
        (finding,) = result.findings
        assert (finding.outcome, finding.about) == (Outcome.DOUBTFUL, RIVERA)
        assert f"cannot be read {side}: {NOT_UTF8}" in finding.reason


def test_a_source_left_as_bytes_that_are_no_text_is_told_by_the_bytes_of_its_body() -> None:
    held = snapshot({**SOURCES, PAGE: SILENT}, "b" * 40)
    entries = {**held.entries, RIVERA_PATH: Entry(EntryKind.FILE, "rewritten")}

    def left_with(body: bytes) -> FloorResult:
        blobs = {**held.blobs, "rewritten": NotText(NOT_UTF8, body)}
        return preservation.check(Change(TOPIC, held, Snapshot("a" * 40, entries, blobs)))

    assert left_with(b"The t\xefde.\n").findings == (
        Finding(Outcome.FAILED, None, RIVERA, f"The text of {RIVERA_PATH} was changed."),
    )
    assert left_with(b"The tide.\n") == FloorResult(examined=2), "its frontmatter alone changed"


def test_a_source_that_was_no_text_on_the_base_is_a_doubt_when_it_changes() -> None:
    text = snapshot({**SOURCES, PAGE: SILENT}, "a" * 40)
    entries = {**text.entries, RIVERA_PATH: Entry(EntryKind.FILE, "no text")}
    base = Snapshot("b" * 40, entries, {**text.blobs, "no text": NotText(NOT_UTF8, b"\xff\xfe")})

    (finding,) = preservation.check(Change(TOPIC, base, text)).findings

    assert finding.outcome == Outcome.DOUBTFUL
    assert f"cannot be read on the base: {NOT_UTF8}" in finding.reason


@pytest.mark.parametrize("kind", [EntryKind.LINK, EntryKind.SUBMODULE])
def test_a_source_replaced_by_what_is_no_file_is_no_longer_stored(kind: EntryKind) -> None:
    held = snapshot({**SOURCES, PAGE: SILENT}, "b" * 40)
    replaced = {**held.entries, RIVERA_PATH: Entry(kind, "elsewhere")}

    result = preservation.check(Change(TOPIC, held, Snapshot("a" * 40, replaced, held.blobs)))

    assert result.findings == (
        Finding(Outcome.FAILED, None, RIVERA, f"{RIVERA_PATH} is no longer stored."),
    )


def test_a_link_on_the_base_that_changes_is_a_doubt() -> None:
    text = snapshot({**SOURCES, PAGE: SILENT}, "a" * 40)
    linked = Snapshot(
        "b" * 40, {**text.entries, RIVERA_PATH: Entry(EntryKind.LINK, "elsewhere")}, text.blobs
    )

    elsewhere = Snapshot(
        "a" * 40, {**text.entries, RIVERA_PATH: Entry(EntryKind.LINK, "a third place")}, text.blobs
    )

    for after in (text, elsewhere):
        (finding,) = preservation.check(Change(TOPIC, linked, after)).findings
        assert finding.outcome == Outcome.DOUBTFUL
        assert "cannot be read on the base: a link stands in for the file" in finding.reason


def test_an_unreadable_source_is_no_doubt_when_left_alone_and_a_failure_when_deleted() -> None:
    base = {**SOURCES, RIVERA_PATH: None, PAGE: SILENT}

    left = judged(base, {**base, PAGE: "It falls."})
    deleted = judged(base, {OKAFOR_PATH: "The salt.\n", PAGE: SILENT})

    assert (left.outcome, deleted.outcome) == (Outcome.PASSED, Outcome.FAILED)


# --- a page that cannot be read -------------------------------------------------------------------


@pytest.mark.parametrize("as_link", [False, True], ids=["no-text", "a-link"])
def test_a_loss_is_a_doubt_when_a_page_that_cited_the_source_cannot_be_read_any_more(
    as_link: bool,
) -> None:
    after = SOURCES if as_link else {**SOURCES, PAGE: None}

    result = judged({**SOURCES, PAGE: CITING}, after, links=(PAGE,) if as_link else ())

    (finding,) = result.findings
    assert (finding.outcome, finding.about) == (Outcome.DOUBTFUL, RIVERA)
    assert f"{PAGE} cannot be read after the change" in finding.reason


def test_a_page_that_never_cited_the_source_excuses_no_loss_by_becoming_unreadable() -> None:
    result = judged(
        {**SOURCES, PAGE: CITING, OTHER_PAGE: SILENT}, {**SOURCES, PAGE: SILENT, OTHER_PAGE: None}
    )

    assert result.outcome == Outcome.FAILED


@pytest.mark.parametrize("after", [SILENT, None], ids=["mended", "removed"])
def test_a_changed_page_unreadable_on_the_base_is_a_doubt_while_a_source_stands_uncited(
    after: str | None,
) -> None:
    left = {**SOURCES} if after is None else {**SOURCES, PAGE: after}

    result = judged({**SOURCES, PAGE: None}, left)

    (finding,) = result.findings
    assert (finding.outcome, finding.page) == (Outcome.DOUBTFUL, PAGE)
    assert f"cannot be read on the base: {NOT_UTF8}" in finding.reason


def test_a_page_unreadable_on_the_base_is_no_doubt_when_nothing_can_have_been_lost_by_it() -> None:
    unread = {**SOURCES, PAGE: None, OTHER_PAGE: SILENT}

    untouched = judged(unread, {**unread, OTHER_PAGE: "It falls."})
    all_cited = judged(unread, {**unread, PAGE: f"Both ({RIVERA}, {OKAFOR})."})

    assert untouched == all_cited == FloorResult(examined=2)


# --- which sources are lost, asked before any trial is read ---------------------------------------


@pytest.mark.parametrize(
    ("base", "after"),
    [
        pytest.param({**SOURCES, PAGE: CITING}, {**SOURCES, PAGE: SILENT}, id="one-lost"),
        pytest.param({**SOURCES, PAGE: CITING}, {**SOURCES, PAGE: f"{CITING}."}, id="still-cited"),
        pytest.param({**SOURCES, PAGE: CITING}, {PAGE: SILENT}, id="lost-and-deleted"),
        pytest.param({**SOURCES, PAGE: CITING}, {**SOURCES, PAGE: None}, id="page-unreadable"),
        pytest.param(
            {FOREIGN_PATH: "Silence.", PAGE: f"See [[{FOREIGN_PATH}]]."},
            {FOREIGN_PATH: "Silence.", PAGE: SILENT},
            id="not-applicable",
        ),
    ],
)
def test_the_lost_sources_are_those_the_floor_calls_lost(base: Files, after: Files) -> None:
    change = Change(TOPIC, snapshot(base, "b" * 40), snapshot(after, "a" * 40))

    called_lost = [f for f in preservation.check(change).findings if "any more" in f.reason]

    assert len(preservation.lost_sources(change)) == len(called_lost)
    assert all(path in f.reason for path, f in zip(preservation.lost_sources(change), called_lost))


@pytest.mark.parametrize(
    ("verdict", "window", "answer"),
    [
        (TrialVerdict.RETRACT, CITING, True),
        (TrialVerdict.RETRACT, f"  - {RIVERA}\ntags: [`tide]\n---\n- {CITING}", True),
        (TrialVerdict.RETRACT, SILENT, False),
        (TrialVerdict.RETRACT, f"It falls ({OKAFOR}).", False),
        (TrialVerdict.KEEP, CITING, False),
        (TrialVerdict.QUALIFY, CITING, False),
    ],
    ids=["cites-it", "behind-frontmatter", "silent", "another-source", "keep", "qualify"],
)
def test_only_a_trial_that_names_a_lost_source_and_condemned_it_could_clear(
    verdict: TrialVerdict, window: str, answer: bool
) -> None:
    assert preservation.could_clear(verdict, [window], [RIVERA_PATH]) is answer


def test_a_key_escaped_in_a_links_address_could_clear() -> None:
    window = f"See [the notes](../sources/{TOPIC}/session%201.md)."

    lost = [f"sources/{TOPIC}/session 1.md"]
    assert preservation.could_clear(TrialVerdict.RETRACT, [window], lost)


# --- what a trial clears --------------------------------------------------------------------------


def test_a_loss_with_no_trial_fails() -> None:
    assert lost_with() == Finding(Outcome.FAILED, None, RIVERA, f"{LOST}.")


def test_a_trial_a_person_applied_clears_the_loss_and_is_named() -> None:
    assert lost_with(trial()) == Finding(
        Outcome.PASSED, None, RIVERA, f"{LOST}. The trial t1, which a person applied, clears it."
    )


@pytest.mark.parametrize("verdict", TrialVerdict)
def test_every_verdict_but_keep_and_qualify_clears(verdict: TrialVerdict) -> None:
    kept = verdict in (TrialVerdict.KEEP, TrialVerdict.QUALIFY)

    finding = lost_with(trial(verdict=verdict))

    assert finding.outcome == (Outcome.FAILED if kept else Outcome.PASSED)


@pytest.mark.parametrize(
    ("passages", "clears"),
    [
        pytest.param((), False, id="none"),
        pytest.param((SILENT, f"It falls ({OKAFOR})."), False, id="another-source"),
        pytest.param((SILENT, CITING), True, id="one-of-several"),
        pytest.param((f"## Key claims\n\n- It rises\n  ({RIVERA}).\n- More",), True, id="a-window"),
        pytest.param(
            (f"sources: [{RIVERA}]\ntags: [it rises]\n---\n\n- {CITING}",),
            True,
            id="its-list-and-a-claim",
        ),
        pytest.param((f"- {CITING}\n- More\n\n---\n\nText",), True, id="items-above-a-rule"),
        pytest.param((f"- {CITING}\n- More\n---\nText",), True, id="items-close-above-a-rule"),
        pytest.param((f"Evidence:\n- {CITING}\n- More",), True, id="items-below-a-label"),
        pytest.param((f"Source: {RIVERA}",), True, id="a-label-alone"),
        pytest.param((f"- It rises:\n  - {RIVERA}\n- More",), True, id="a-key-below-its-claim"),
        pytest.param((f"---\n# Tides ({RIVERA})\n\n- It rises.",), True, id="a-title"),
        pytest.param((f"sources: one.\n{CITING}",), True, id="text-that-begins-as-a-field-does"),
        pytest.param((f"sources: {CITING}\nMore text.",), True, id="a-field-in-the-text"),
    ],
)
def test_a_trial_clears_only_what_a_passage_it_examined_cites(
    passages: tuple[str, ...], clears: bool
) -> None:
    finding = lost_with(trial(passages=passages))

    assert finding.outcome == (Outcome.PASSED if clears else Outcome.FAILED)


def test_a_persons_trial_that_cites_only_in_a_window_with_no_place_is_a_doubt() -> None:
    finding = lost_with(Trial("t1", TrialVerdict.RETRACT, (SILENT,), Person(), (CITING,)))

    assert finding.outcome == Outcome.DOUBTFUL
    assert finding.reason == (
        f"{LOST}; whether this loss stands cannot be told: the page the trial t1 examined did not "
        "read as its record says when the trial was committed."
    )


@pytest.mark.parametrize(
    ("unplaced", "outcome"),
    [
        pytest.param(
            Trial("t1", TrialVerdict.RETRACT, (CITING,), Person(), (CITING,)),
            Outcome.PASSED,
            id="another-window-clears",
        ),
        pytest.param(
            Trial("t1", TrialVerdict.RETRACT, (), Another("agent", "a"), (CITING,)),
            Outcome.FAILED,
            id="no-person-applied-it",
        ),
        pytest.param(
            Trial("t1", TrialVerdict.KEEP, (), Person(), (CITING,)),
            Outcome.FAILED,
            id="it-let-the-claim-stand",
        ),
        pytest.param(
            Trial("t1", TrialVerdict.RETRACT, (), Person(), (SILENT,)),
            Outcome.FAILED,
            id="it-does-not-cite-the-source",
        ),
    ],
)
def test_a_window_with_no_place_matters_only_when_it_could_have_cleared(
    unplaced: Trial, outcome: Outcome
) -> None:
    assert lost_with(unplaced).outcome == outcome


def test_a_trial_another_principal_applied_clears_nothing_and_the_finding_says_who() -> None:
    finding = lost_with(trial(applier=Another("agent", "night-run")))

    assert finding.outcome == Outcome.FAILED
    assert finding.reason == (
        f"{LOST}. The trial t1 does not clear it: the agent night-run applied it, and only a "
        "person's trial does."
    )


def test_a_trial_whose_applier_is_unnamed_is_a_doubt() -> None:
    finding = lost_with(trial(applier=Unnamed()))

    assert finding.outcome == Outcome.DOUBTFUL
    assert finding.reason == (
        f"{LOST}; whether this loss stands cannot be told: who applied the trial t1 is not known."
    )


def test_a_trial_whose_record_cannot_be_read_is_a_doubt() -> None:
    finding = lost_with(unreadable=("t0",))

    assert finding.outcome == Outcome.DOUBTFUL
    assert "the record of the trial t0 cannot be read" in finding.reason


def test_a_person_clears_before_any_doubt_and_a_doubt_stands_before_another_principal() -> None:
    another, unnamed = trial("a", applier=Another("gate", "g")), trial("b", applier=Unnamed())

    assert lost_with(another, unnamed, trial("c"), unreadable=("t0",)).outcome == Outcome.PASSED
    assert lost_with(another, unnamed).outcome == Outcome.DOUBTFUL
    assert lost_with(another, unreadable=("t0",)).outcome == Outcome.DOUBTFUL


@pytest.mark.parametrize("verdict", [TrialVerdict.KEEP, TrialVerdict.QUALIFY])
def test_an_unnamed_trial_that_could_clear_nothing_raises_no_doubt(verdict: TrialVerdict) -> None:
    assert lost_with(trial(verdict=verdict, applier=Unnamed())).outcome == Outcome.FAILED
    assert lost_with(trial(passages=(SILENT,), applier=Unnamed())).outcome == Outcome.FAILED


def test_an_unreadable_record_matters_only_when_a_source_is_lost() -> None:
    base = {**SOURCES, PAGE: CITING}

    result = judged(base, {**base, OTHER_PAGE: SILENT}, unreadable_trials=("t0",))

    assert result == FloorResult(examined=2)
