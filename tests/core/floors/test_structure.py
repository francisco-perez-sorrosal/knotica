"""The structure floor: only a lint finding the change brings to the topic fails it.

Both sides are linted by the real lint. A finding is known by its check, its page and its
message, counted, and never by its line. What cannot be read is a doubt, on either side.
"""

from __future__ import annotations

import pytest

from knotica.core import lint
from knotica.core.floors import structure
from knotica.core.floors.change import Blob, Change, Entry, EntryKind, NotText, Snapshot, Text
from knotica.core.floors.verdict import Finding, FloorResult, Outcome

TOPIC = "memory-core"
A, B, C = (f"{TOPIC}/{name}.md" for name in "abc")
SOURCE = f"sources/{TOPIC}/rivera2021tides.md"

Held = str | EntryKind | None
"""A file's text, what stands there in its place, or ``None`` for bytes that are no text."""


def page(text: str = "", *, sources: str = "") -> str:
    return (
        f"---\ntype: concept\ntopic: {TOPIC}\ncreated: 2026-01-01\nupdated: 2026-01-01\n"
        f"confidence: high\nsources: [{sources}]\nstatus: active\ntags: [x]\n---\n{text}\n"
    )


def catalog(*paths: str) -> str:
    return "\n".join(f"- [[{path.removesuffix('.md')}]]" for path in paths)


#: A vault lint finds nothing in.
SOUND: dict[str, Held] = {
    "SCHEMA.md": "---\nschema_version: 1\n---\n",
    "index.md": catalog(A, B),
    A: page("Plain."),
    B: page("Plain too."),
    SOURCE: "said",
}


def snapshot(files: dict[str, Held], commit: str) -> Snapshot:
    entries: dict[str, Entry] = {}
    blobs: dict[str, Blob] = {}
    for path, held in files.items():
        object_id = f"id of {held!r}"
        kind = held if isinstance(held, EntryKind) else EntryKind.FILE
        entries[path] = Entry(kind, object_id)
        blobs[object_id] = Text(held) if isinstance(held, str) else NotText("not UTF-8 text")
    return Snapshot(commit, entries, blobs)


def without(files: dict[str, Held], *paths: str) -> dict[str, Held]:
    return {path: held for path, held in files.items() if path not in paths}


def checked(base: dict[str, Held], after: dict[str, Held]) -> FloorResult:
    return structure.check(Change(TOPIC, snapshot(base, "b" * 40), snapshot(after, "a" * 40)))


def the_finding(result: FloorResult) -> Finding:
    (finding,) = result.findings
    return finding


# --- what is new ----------------------------------------------------------------------------------


def test_a_change_that_touches_no_file_leaves_nothing_to_judge() -> None:
    assert checked(SOUND, SOUND) == FloorResult(examined=0)


def test_a_change_that_adds_no_finding_passes_and_counts_the_topics_files_it_touches() -> None:
    after = SOUND | {
        A: page("Other words."),
        SOURCE: "said more",
        "index.md": catalog(A, B) + "\n",
        "second/x.md": "another topic's",
    }

    assert checked(SOUND, after) == FloorResult(examined=2)


def test_a_new_finding_fails_with_its_page_and_lints_own_message() -> None:
    finding = the_finding(checked(SOUND, SOUND | {A: page("See [[gone]].")}))

    assert (finding.outcome, finding.page) == (Outcome.FAILED, A)
    assert finding.about.startswith("Wikilink [[gone]] does not resolve")
    assert "link-unresolved" in finding.reason


def test_a_finding_that_is_gone_makes_up_for_none_that_is_new() -> None:
    finding = the_finding(
        checked(SOUND | {A: page("[[one]] [[two]]")}, SOUND | {A: page("[[three]]")})
    )

    assert finding.outcome is Outcome.FAILED
    assert "[[three]]" in finding.about


def test_findings_both_sides_hold_pass_however_many() -> None:
    faulty = SOUND | {A: page("[[one]] [[two]]"), C: "no frontmatter"}

    assert checked(faulty, faulty | {B: page("Other words.")}) == FloorResult(examined=1)


def test_a_finding_held_more_often_is_listed_once_with_both_counts() -> None:
    finding = the_finding(
        checked(SOUND | {A: page("[[one]]")}, SOUND | {A: page("[[one]] [[one]]\n[[one]]")})
    )

    assert finding.outcome is Outcome.FAILED
    assert "3 times" in finding.reason and "once" in finding.reason


def test_a_finding_held_less_often_passes() -> None:
    result = checked(SOUND | {A: page("[[one]] [[one]]")}, SOUND | {A: page("[[one]]")})

    assert result.outcome is Outcome.PASSED


@pytest.mark.parametrize(
    "fault",
    [
        pytest.param("[[gone]]\n", id="in-the-body"),
        pytest.param("---\ntype: concept\nnot an entry\n---\n", id="frontmatter-that-is-no-entry"),
        pytest.param("---\ntags: x\ntags: y\n---\n", id="a-duplicate-key"),
    ],
)
def test_a_finding_that_moves_to_another_line_is_not_new(fault: str) -> None:
    moved = fault.replace("---\n", "---\nstatus: active\n", 1) if "---" in fault else f"\n\n{fault}"

    assert checked(SOUND | {A: fault}, SOUND | {A: moved}).outcome is Outcome.PASSED


# --- where a finding may stand --------------------------------------------------------------------


def test_a_change_elsewhere_that_breaks_an_untouched_page_fails_there() -> None:
    base = SOUND | {A: page("See [[b]].", sources="rivera2021tides")}

    result = checked(base, without(base, B, SOURCE) | {"index.md": catalog(A)})

    assert [(one.outcome, one.page) for one in result.findings] == [(Outcome.FAILED, A)] * 2


def test_a_page_the_index_no_longer_lists_fails_though_only_the_index_changed() -> None:
    result = checked(SOUND, SOUND | {"index.md": catalog(A)})

    assert result.outcome is Outcome.FAILED
    assert {finding.page for finding in result.findings} == {B}


def test_findings_of_the_vault_and_of_other_topics_are_left_out() -> None:
    after = SOUND | {
        "SCHEMA.md": "no version",
        "index.md": catalog(A, B) + "\n[[second/none]]",
        "log.md": f"## [2026-11-20] write_page | {TOPIC} | a page\n- {TOPIC}/gone.md\n",
        "second/x.md": "[[gone]]",
        A: page("Other words."),
    }

    assert checked(SOUND, after).outcome is Outcome.PASSED


def test_a_topic_that_is_new_held_nothing_before_and_one_that_is_gone_holds_nothing_now() -> None:
    nothing = without(SOUND, A, B, SOURCE) | {"index.md": ""}
    faulty = SOUND | {A: page("[[gone]]")}

    assert the_finding(checked(nothing, faulty)).outcome is Outcome.FAILED
    assert checked(faulty, nothing).outcome is Outcome.PASSED


# --- what cannot be read --------------------------------------------------------------------------


@pytest.mark.parametrize("held", [None, EntryKind.LINK, EntryKind.SUBMODULE])
def test_a_page_that_cannot_be_read_is_a_doubt_and_hides_no_fault_elsewhere(held: Held) -> None:
    doubt = the_finding(checked(SOUND, SOUND | {A: held}))
    both = checked(SOUND, SOUND | {A: held, B: page("[[gone]]")})

    assert (doubt.outcome, doubt.page) == (Outcome.DOUBTFUL, A)
    assert both.outcome is Outcome.FAILED
    assert [one.page for one in both.of(Outcome.FAILED)] == [B]


def test_a_link_to_a_page_that_cannot_be_read_is_not_broken() -> None:
    result = checked(SOUND, SOUND | {A: page("[[b]]"), B: None})

    assert {finding.page for finding in result.findings} == {B}


def test_a_page_nothing_links_to_is_a_doubt_while_a_file_cannot_be_read() -> None:
    after = SOUND | {C: page()}

    new = checked(SOUND, after)
    unsure = checked(SOUND, after | {"second/x.md": None})

    assert [one.outcome for one in new.findings] == [Outcome.FAILED] * 2
    assert [one.outcome for one in unsure.findings] == [Outcome.DOUBTFUL] * 2
    assert all("second/x.md" in one.reason for one in unsure.findings)


def test_a_finding_on_a_page_the_base_could_not_read_is_a_doubt() -> None:
    base = SOUND | {A: None}

    assert the_finding(checked(base, SOUND | {A: page("[[gone]]")})).outcome is Outcome.DOUBTFUL
    assert checked(base, SOUND).outcome is Outcome.PASSED


@pytest.mark.parametrize("held", [EntryKind.LINK, EntryKind.SUBMODULE])
def test_a_finding_in_a_folder_the_base_could_not_read_is_a_doubt(held: Held) -> None:
    behind, beside = f"{TOPIC}/deep/er/d.md", f"{TOPIC}/deep-sea/d.md"
    base = SOUND | {f"{TOPIC}/deep": held}
    real = SOUND | {behind: page("[[gone]]"), beside: page("[[gone]]")}

    result = checked(base, real)

    unsure = result.of(Outcome.DOUBTFUL)
    assert [one.page for one in unsure] == [behind] * 3, "no such page, not indexed, no link to it"
    assert all(f"{TOPIC}/deep cannot be read on the base" in one.reason for one in unsure)
    assert [one.page for one in result.of(Outcome.FAILED)] == [beside] * 3


@pytest.mark.parametrize(
    ("side", "base", "after"),
    [
        ("on the base", {"index.md": None}, {"index.md": catalog(A)}),
        ("after the change", {}, {"index.md": None}),
    ],
)
def test_a_doubt_names_the_side_that_cannot_be_read(
    side: str, base: dict[str, Held], after: dict[str, Held]
) -> None:
    result = checked(SOUND | base, SOUND | after)

    assert B in {finding.page for finding in result.findings}
    assert all(f"index.md cannot be read {side}" in one.reason for one in result.findings)


def test_a_page_that_may_have_lost_its_only_link_with_an_unread_file_is_a_doubt() -> None:
    lonely = SOUND | {"index.md": catalog(A)}
    base = lonely | {"second/x.md": None}

    dropped = checked(base, lonely)

    assert dropped.outcome is Outcome.DOUBTFUL
    assert {finding.page for finding in dropped.findings} == {B}
    assert checked(base, base | {A: page("Other words.")}).outcome is Outcome.PASSED, "untouched"


def test_what_stands_behind_a_linked_folder_is_not_said_to_be_missing() -> None:
    linked = without(SOUND, SOURCE) | {f"sources/{TOPIC}": EntryKind.LINK, "far": EntryKind.LINK}
    cites = page("[[far/x]] and [[farther/y]]", sources="rivera2021tides")

    result = checked(linked, linked | {A: cites})

    assert len(result.of(Outcome.DOUBTFUL)) == 2
    assert "[[farther/y]]" in the_finding(FloorResult(1, result.of(Outcome.FAILED))).about


def test_a_folder_of_the_topic_that_becomes_a_link_is_a_doubt() -> None:
    deep = f"{TOPIC}/deep/d.md"
    base = SOUND | {deep: page(), "index.md": catalog(A, B, deep)}

    result = checked(base, without(base, deep) | {f"{TOPIC}/deep": EntryKind.LINK})

    assert result.outcome is Outcome.DOUBTFUL
    assert f"{TOPIC}/deep" in {finding.page for finding in result.findings}


def test_a_link_the_change_leaves_alone_raises_no_doubt_of_its_own() -> None:
    linked = SOUND | {f"{TOPIC}/figure.png": EntryKind.LINK}

    assert checked(linked, linked | {A: page("Other words.")}).outcome is Outcome.PASSED


@pytest.mark.parametrize(
    ("side", "broken"),
    [
        ("the base", (without(SOUND, "SCHEMA.md"), SOUND)),
        ("the change", (SOUND, without(SOUND, "SCHEMA.md"))),
        ("the change", (SOUND, SOUND | {f"{TOPIC}/SCHEMA.md": None})),
        ("the change", (SOUND, without(SOUND, A, B) | {TOPIC: EntryKind.LINK})),
    ],
    ids=["no-schema-before", "no-schema-after", "overlay-unread", "topic-a-link"],
)
def test_a_side_lint_cannot_read_is_a_doubt_that_names_it(
    side: str, broken: tuple[dict[str, Held], dict[str, Held]]
) -> None:
    finding = the_finding(checked(*broken))

    assert (finding.outcome, finding.page, finding.about) == (Outcome.DOUBTFUL, None, side)
    assert finding.reason.startswith("lint cannot read")


def test_a_new_link_that_leaves_the_vault_fails_as_any_link_to_no_page() -> None:
    finding = the_finding(checked(SOUND, SOUND | {A: page("[[../../outside]]")}))

    assert (finding.outcome, finding.page) == (Outcome.FAILED, A)


def test_a_link_that_left_the_vault_already_hides_no_new_broken_link() -> None:
    base = SOUND | {B: page("[[../../outside]]")}

    finding = the_finding(checked(base, base | {A: page("[[never-written]]")}))

    assert (finding.outcome, finding.page) == (Outcome.FAILED, A)


# --- one lint for one tree ------------------------------------------------------------------------


def test_a_tree_is_linted_once_however_often_bookkeeping_moves(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    linted: list[str] = []

    def counting(store: object, topic: str) -> list[lint.Violation]:
        linted.append(topic)
        return lint.lint_vault(store, topic)  # type: ignore[arg-type]

    monkeypatch.setattr(structure, "lint_vault", counting)
    tree = SOUND | {A: page("Linted for this test alone.")}

    for turn in range(3):
        checked(tree, tree | {f"{TOPIC}/.knotica/metrics.jsonl": f"line {turn}"})
    assert linted == [TOPIC]

    checked(tree, tree | {A: page("And this for the second lint.")})
    assert linted == [TOPIC, TOPIC]


def test_an_unreadable_page_the_change_leaves_alone_is_a_doubt() -> None:
    base = {**SOUND, "index.md": catalog(A, B, C), C: None}

    result = checked(base, {**base, A: page("Reworded.")})

    assert (Outcome.DOUBTFUL, C) in [(found.outcome, found.page) for found in result.findings]
    assert result.outcome is Outcome.DOUBTFUL
