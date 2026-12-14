"""A path that something else names is read through one seam, and never in a dot location.

``knotica.core.named_paths`` holds the rule: a path a caller, a page's link, a note's
anchor or a review row names answers exactly as a path that is not there when its
location -- links followed, ``.`` dropped, ``..`` folded -- has a segment beginning with
a dot. At a commit the same fold is lexical, because git follows no link in a tree.

The world is a throwaway vault holding an ordinary page, a figure, a page-shaped file in
a topic's canary folder, a link to that folder, a link to an ordinary folder, a link
that loops and a link inside the canary folder that leaves the vault, all committed once.

``NAMED_PATH_READERS`` is the one tuple of units that read a path something else names: a
row drives the real unit against the world and returns its reply as text, and one probe
holds every row to the same oracle -- the reply for a name in a dot location is the reply
for a name that never existed. A unit that reads such a path is a row; a reader added
without one is the gap this tuple exists to close.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from knotica.core.named_paths import (
    is_canary_location,
    named_commits,
    named_exists,
    read_named,
    read_named_at,
)
from knotica.core.notes.anchor import AnchorRecord, parse_note
from knotica.core.notes.reconcile import reconcile_notes
from knotica.core.notes.resolve import Projection
from knotica.core.notes.store import NotesListing, _PassCache, list_notes, read_note
from knotica.core.notes_config import DEFAULT_COMPLETE_ORPHAN_THRESHOLD, DEFAULT_GUESS_THRESHOLD
from knotica.core.vcs import VaultVcs
from knotica.mcp_server.tools_dispatch_notes_common import _drift_live_quote
from knotica.store import LocalFSStore, PathOutsideVaultError
from support.bound import capture_note, reanchor
from support.vault import git_commit_count, git_head_sha, run_git

TOPIC = "topic"
PAGE_TEXT = "An ordinary page.\n"
HIDDEN_TEXT = "A sentence that only the canary folder may hold.\n"
HIDDEN = f"{TOPIC}/.knotica/canary/hidden.md"
ORDINARY = f"{TOPIC}/page.md"
NEVER_WAS = f"{TOPIC}/never-was.md"

#: Every spelling of the hidden file the store resolves: as written, through a folder
#: link, with a single dot, and folded out of an ordinary folder.
HIDDEN_NAMES = (
    pytest.param(HIDDEN, id="direct"),
    pytest.param(f"{TOPIC}/hiddenlink/hidden.md", id="folder-link"),
    pytest.param(f"{TOPIC}/./.knotica/canary/hidden.md", id="single-dot"),
    pytest.param(f"{TOPIC}/pages/../.knotica/canary/hidden.md", id="double-dot"),
)
#: Every spelling of an ordinary page the store resolves to a location with no dot segment.
ORDINARY_NAMES = (
    pytest.param(ORDINARY, id="direct"),
    pytest.param(f"{TOPIC}/./page.md", id="single-dot"),
    pytest.param(f"{TOPIC}/pages/../page.md", id="double-dot"),
    pytest.param(f"{TOPIC}/ordinarylink/inner.md", id="folder-link"),
    pytest.param("./topic/page.md", id="leading-single-dot"),
)


@dataclass(frozen=True)
class World:
    store: LocalFSStore
    vcs: VaultVcs
    commit: str
    root: Path


@pytest.fixture
def world(tmp_path: Path) -> World:
    root = tmp_path / "vault"
    (root / TOPIC / ".knotica" / "canary").mkdir(parents=True)
    (root / TOPIC / "pages").mkdir()
    (root / HIDDEN).write_text(HIDDEN_TEXT, encoding="utf-8")
    (root / ORDINARY).write_text(PAGE_TEXT, encoding="utf-8")
    (root / TOPIC / "pages" / "inner.md").write_text(PAGE_TEXT, encoding="utf-8")
    (root / TOPIC / "figure.png").write_bytes(b"\x89PNG")
    (root / TOPIC / "hiddenlink").symlink_to(".knotica/canary")
    (root / TOPIC / "ordinarylink").symlink_to("pages")
    (root / TOPIC / "loop").symlink_to("loop")
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / TOPIC / ".knotica" / "canary" / "out").symlink_to(outside)
    (root / TOPIC / ".knotica" / "alias").symlink_to("canary")
    (root / TOPIC / ".other").mkdir()
    (root / TOPIC / ".other" / "alias").symlink_to("../.knotica/canary")
    (root / TOPIC / ".knotica" / "elsewhere").symlink_to(outside)
    run_git(root, "init", "-q", "-b", "main")
    run_git(root, "config", "user.name", "Tester")
    run_git(root, "config", "user.email", "tester@example.invalid")
    run_git(root, "add", "-A")
    run_git(root, "commit", "-q", "-m", "the world")
    return World(LocalFSStore(root), VaultVcs(root), git_head_sha(root), root)


# ---------------------------------------------------------------------------
# The head: named_exists and read_named
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", HIDDEN_NAMES)
def test_a_file_in_a_dot_location_does_not_exist_and_reads_as_absent(
    world: World, name: str
) -> None:
    assert world.store.exists(name), "the world must hold the file the seam refuses"

    assert named_exists(world.store, name) is False
    assert read_named(world.store, name) is None


@pytest.mark.parametrize("name", ORDINARY_NAMES)
def test_an_ordinary_page_exists_and_reads_under_every_spelling_the_store_resolves(
    world: World, name: str
) -> None:
    assert named_exists(world.store, name) is True
    assert read_named(world.store, name) == PAGE_TEXT


def test_a_figure_exists_and_a_missing_name_does_not(world: World) -> None:
    assert named_exists(world.store, f"{TOPIC}/./figure.png") is True
    assert named_exists(world.store, NEVER_WAS) is False
    assert read_named(world.store, NEVER_WAS) is None


def test_a_folder_exists_but_reading_it_raises_what_reading_it_raises_today(
    world: World,
) -> None:
    assert named_exists(world.store, TOPIC) is True
    with pytest.raises(IsADirectoryError):
        read_named(world.store, TOPIC)


def test_a_link_that_loops_is_absent_and_never_raises(world: World) -> None:
    name = f"{TOPIC}/loop"

    assert named_exists(world.store, name) is False
    assert read_named(world.store, name) is None


@pytest.mark.parametrize("name", ["../outside.md", "/etc/hosts"])
def test_a_path_that_leaves_the_vault_raises_as_the_store_does(world: World, name: str) -> None:
    with pytest.raises(PathOutsideVaultError):
        named_exists(world.store, name)
    with pytest.raises(PathOutsideVaultError):
        read_named(world.store, name)


def test_the_vault_root_is_not_a_dot_location(world: World) -> None:
    assert named_exists(world.store, "") is True


# ---------------------------------------------------------------------------
# At a commit: read_named_at
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        pytest.param(HIDDEN, id="direct"),
        pytest.param(f"./{HIDDEN}", id="leading-single-dot"),
        pytest.param(f"{TOPIC}/./.knotica/canary/hidden.md", id="single-dot"),
        pytest.param(f"{TOPIC}/pages/../.knotica/canary/hidden.md", id="double-dot"),
        pytest.param(f"{TOPIC}/hiddenlink/hidden.md", id="folder-link"),
    ],
)
def test_a_file_in_a_dot_location_reads_as_absent_at_a_commit_that_holds_it(
    world: World, name: str
) -> None:
    assert world.vcs.read_file_at(world.commit, HIDDEN) == HIDDEN_TEXT, "git holds the file"

    assert read_named_at(world.vcs, world.commit, name) is None


def test_an_ordinary_page_reads_at_a_commit_as_git_reads_it(world: World) -> None:
    assert read_named_at(world.vcs, world.commit, ORDINARY) == PAGE_TEXT
    assert read_named_at(world.vcs, world.commit, NEVER_WAS) is None


@pytest.mark.parametrize("name", ["../outside.md", f"{TOPIC}/../../outside.md", "/page.md"])
def test_a_path_that_leaves_the_root_reads_as_absent_at_a_commit(world: World, name: str) -> None:
    assert read_named_at(world.vcs, world.commit, name) is None


@pytest.mark.parametrize(
    "name",
    [
        pytest.param(HIDDEN, id="direct"),
        pytest.param(f"./{HIDDEN}", id="leading-single-dot"),
        pytest.param(f"{TOPIC}/./.knotica/canary/hidden.md", id="single-dot"),
        pytest.param(f"{TOPIC}/pages/../.knotica/canary/hidden.md", id="double-dot"),
        pytest.param(f"{TOPIC}/hiddenlink/hidden.md", id="folder-link"),
    ],
)
def test_the_history_of_a_file_in_a_dot_location_is_empty_though_git_holds_it(
    world: World, name: str
) -> None:
    assert world.vcs.path_commit_shas(HIDDEN) == [world.commit], "git holds the history"

    assert named_commits(world.vcs, name) == []


def test_the_history_of_an_ordinary_page_is_what_git_answers(world: World) -> None:
    assert named_commits(world.vcs, ORDINARY) == [world.commit]
    assert named_commits(world.vcs, ORDINARY, limit=1) == world.vcs.path_commit_shas(
        ORDINARY, limit=1
    )


@pytest.mark.parametrize("name", [NEVER_WAS, "../outside.md", "/page.md"])
def test_the_history_of_a_name_that_never_existed_or_leaves_the_root_is_empty(
    world: World, name: str
) -> None:
    assert named_commits(world.vcs, name) == []


#: Names that git reads as a revision range, not as a path in a tree, and that fold to a
#: location with no dot segment: the files in dot folders are the text such a read returned.
RANGE_SHAPED_NAMES = (
    pytest.param(f"{TOPIC}/..", id="folder-then-parent"),
    pytest.param(f"{TOPIC}/pages/..", id="nested-folder-then-parent"),
    pytest.param(f"{ORDINARY}..", id="file-then-two-dots"),
    pytest.param(f"{ORDINARY}..HEAD", id="file-to-head"),
    pytest.param(f"{ORDINARY}..main", id="file-to-branch"),
    pytest.param(f"{TOPIC}..HEAD", id="folder-to-head"),
)


@pytest.mark.parametrize("name", RANGE_SHAPED_NAMES)
def test_a_name_git_would_read_as_a_range_reads_as_absent_at_a_commit(
    world: World, name: str
) -> None:
    assert read_named_at(world.vcs, world.commit, name) is None


@pytest.mark.parametrize(
    "name", [f"{TOPIC}/.knotica/canary/out", f"{TOPIC}/.knotica/canary/out/x.md"]
)
def test_a_link_out_of_the_vault_inside_a_dot_folder_answers_as_a_name_that_never_was(
    world: World, name: str
) -> None:
    assert named_exists(world.store, name) is False
    assert read_named(world.store, name) is None
    assert is_canary_location(world.store, name) is True


# ---------------------------------------------------------------------------
# The canary folder
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        pytest.param(f"{TOPIC}/.knotica/canary", id="the-folder-itself"),
        pytest.param(HIDDEN, id="a-file-in-it"),
        pytest.param(f"{TOPIC}/hiddenlink", id="a-link-to-it"),
        pytest.param(f"{TOPIC}/hiddenlink/hidden.md", id="a-file-through-the-link"),
        pytest.param(f"{TOPIC}/pages/../.knotica/canary/hidden.md", id="a-folded-name"),
    ],
)
def test_a_name_at_or_under_a_topics_canary_folder_is_a_canary_location(
    world: World, name: str
) -> None:
    assert is_canary_location(world.store, name) is True


@pytest.mark.parametrize(
    "name",
    [
        pytest.param(f"{TOPIC}/.knotica/alias", id="a-link-beside-it"),
        pytest.param(f"{TOPIC}/.knotica/alias/hidden.md", id="a-file-through-that-link"),
        pytest.param(f"{TOPIC}/.other/alias", id="a-link-in-another-dot-folder"),
    ],
)
def test_a_link_inside_a_dot_folder_that_leads_to_the_canary_folder_is_a_canary_location(
    world: World, name: str
) -> None:
    assert is_canary_location(world.store, name) is True


@pytest.mark.parametrize(
    "name",
    [
        ORDINARY,
        f"{TOPIC}/.knotica",
        f"{TOPIC}/loop",
        NEVER_WAS,
        "",
        pytest.param(f"{TOPIC}/.knotica/elsewhere", id="a-link-out-of-the-vault"),
        pytest.param("../outside", id="a-name-that-leaves-the-vault"),
    ],
)
def test_any_other_name_is_not_a_canary_location(world: World, name: str) -> None:
    assert is_canary_location(world.store, name) is False


# ---------------------------------------------------------------------------
# The notes overlay: an anchor names a page, at the head and at the commit it was pinned at
# ---------------------------------------------------------------------------

NOTE_ID = "20261213-080000-on-a-named-page"
HIDDEN_QUOTE = HIDDEN_TEXT.strip()
PAGE_QUOTE = PAGE_TEXT.strip()
#: The hidden file's bytes as a reply spells them: no quote of an anchor ends this way.
HIDDEN_BYTES_IN_A_REPLY = repr(HIDDEN_TEXT)[1:-1]
THRESHOLDS = {
    "guess_threshold": DEFAULT_GUESS_THRESHOLD,
    "complete_orphan_threshold": DEFAULT_COMPLETE_ORPHAN_THRESHOLD,
}
TOUCHED_AGAIN = "touched again"


def _write_note_anchored_on(world: World, name: str, quote: str) -> AnchorRecord:
    """A note whose one anchor, pinned at the world's commit, names ``name`` and quotes ``quote``."""
    text = (
        "---\ntype: note\nschema_version: 1\n"
        f"id: {NOTE_ID}\ntopic: {TOPIC}\nintent: reflection\n"
        'created: "2026-12-13T08:00:00Z"\nupdated: "2026-12-13T08:00:00Z"\n'
        "status: active\ntags: []\npromoted: none\n---\n\n"
        f"A note written by hand.\n\n## Anchors\n\n"
        f"- [[{name.removesuffix('.md')}]] — `span` · pinned@`{world.commit}`\n"
        f"  > {quote}\n"
    )
    path = world.root / "notes" / TOPIC / f"{NOTE_ID}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return _anchor_on(world, name, quote)


def _anchor_on(world: World, name: str, quote: str) -> AnchorRecord:
    return AnchorRecord(page=name, heading="", fidelity="span", pinned_at=world.commit, quote=quote)


def _listing(world: World) -> NotesListing:
    return list_notes(world.store, world.vcs, TOPIC, **THRESHOLDS)


def _touch_both_pages_again(world: World) -> None:
    """Give the hidden file and the ordinary page a second commit each, once."""
    if len(world.vcs.path_commit_shas(HIDDEN, limit=2)) >= 2:
        return
    for page in (HIDDEN, ORDINARY):
        with (world.root / page).open("a", encoding="utf-8") as handle:
            handle.write("A line added later.\n")
    run_git(world.root, "add", "-A", "--", TOPIC)
    run_git(world.root, "commit", "-q", "-m", TOUCHED_AGAIN)


def _fuzzy_listing(world: World) -> NotesListing:
    """The real listing with every anchor forced into the drift queue as ``fuzzy``."""
    fuzzy = Projection("fuzzy", "span", (0, 1), 0.8, None, True)
    return NotesListing(
        notes=tuple(
            replace(
                note, resolved_anchors=tuple((anchor, fuzzy) for anchor, _ in note.resolved_anchors)
            )
            for note in _listing(world).notes
        ),
        skipped_malformed=0,
    )


def _notes_list(world: World, name: str) -> str:
    _write_note_anchored_on(world, name, HIDDEN_QUOTE)
    return repr(_listing(world))


def _notes_read(world: World, name: str) -> str:
    _write_note_anchored_on(world, name, HIDDEN_QUOTE)
    return repr(read_note(world.store, world.vcs, TOPIC, NOTE_ID, **THRESHOLDS))


def _notes_page_at_the_head(world: World, name: str) -> str:
    return repr(_PassCache().head(world.store, _anchor_on(world, name, HIDDEN_QUOTE)))


def _notes_page_at_the_pinned_commit(world: World, name: str) -> str:
    return repr(_PassCache().historical(world.vcs, _anchor_on(world, name, HIDDEN_QUOTE)))


def _notes_drift_reconciliation(world: World, name: str) -> str:
    _write_note_anchored_on(world, name, HIDDEN_QUOTE)
    _touch_both_pages_again(world)
    transitions = reconcile_notes(
        world.store, world.vcs, TOPIC, listing=_fuzzy_listing(world), **THRESHOLDS
    )
    return repr(transitions)


def _notes_drift_live_quote(world: World, name: str) -> str:
    fuzzy = Projection("fuzzy", "span", (0, len(HIDDEN_TEXT)), 0.8, None, True)
    return repr(_drift_live_quote(world.store, _anchor_on(world, name, HIDDEN_QUOTE), fuzzy))


# ---------------------------------------------------------------------------
# A claimed page and a reanchor's target
# ---------------------------------------------------------------------------

NOTES_DIRECTORY = "notes"
SHAPE_OF_A_RESULT = (
    "fidelity",
    "duplicate",
    "warnings",
    "error",
    "code",
    "message",
    "anchor_index",
    "kind",
)
DRIFTED_PHRASE = "may keep"
DRIFTED_PAGE_TEXT = "An ordinary pages.\n"


def _what_a_note_file_records(world: World, note_id: str) -> list[tuple[str, str, str, str]]:
    """The anchors a note file holds, less the commit each was pinned at."""
    text = (world.root / NOTES_DIRECTORY / TOPIC / f"{note_id}.md").read_text(encoding="utf-8")
    document, _ = parse_note(text)
    assert document is not None
    return [(a.page, a.fidelity, a.kind, a.quote) for a in document.anchors]


def _shape_of(result: dict[str, object]) -> dict[str, object]:
    """What a caller reads of an envelope: not the ids and the commit that differ per call."""
    return {key: result[key] for key in SHAPE_OF_A_RESULT if key in result}


def _note_capture(world: World, name: str) -> str:
    result = capture_note(
        world.store,
        world.root,
        world.vcs,
        TOPIC,
        f"A note claiming {name}",
        quote=HIDDEN_QUOTE,
        pages=[name],
    )
    anchors = _what_a_note_file_records(world, str(result["note_id"]))
    return repr((_shape_of(result), anchors))


def _commit_note_anchored_on(world: World, name: str, quote: str) -> None:
    _write_note_anchored_on(world, name, quote)
    run_git(world.root, "add", "-A", "--", NOTES_DIRECTORY)
    run_git(world.root, "commit", "-q", "--allow-empty", "-m", "a note by hand")


def _notes_reanchor_onto(world: World, name: str) -> str:
    """Reanchor a note, anchored on a page that never was, onto ``name``; what it answers and writes."""
    _commit_note_anchored_on(world, NEVER_WAS, HIDDEN_QUOTE)
    commits = git_commit_count(world.root)
    result = reanchor(
        world.store,
        world.root,
        world.vcs,
        TOPIC,
        NOTE_ID,
        0,
        page=name,
        quote=HIDDEN_QUOTE,
    )
    made = git_commit_count(world.root) - commits
    return repr((_shape_of(result), made, _what_a_note_file_records(world, NOTE_ID)))


def _drift_both_pages(world: World) -> None:
    """Rewrite a phrase of the hidden file and of the ordinary page in a commit, once."""
    hidden = world.root / HIDDEN
    hidden.write_text(HIDDEN_TEXT.replace("may hold", DRIFTED_PHRASE), encoding="utf-8")
    (world.root / ORDINARY).write_text(DRIFTED_PAGE_TEXT, encoding="utf-8")
    run_git(world.root, "add", "-A", "--", TOPIC)
    run_git(world.root, "commit", "-q", "--allow-empty", "-m", "drifted")


def _notes_reanchor_accepting_the_projection(world: World, name: str) -> str:
    """Accept the current projection of an anchor recorded on ``name``, a page that has drifted."""
    _commit_note_anchored_on(world, name, HIDDEN_QUOTE)
    _drift_both_pages(world)
    result = reanchor(world.store, world.root, world.vcs, TOPIC, NOTE_ID, 0)
    return repr((_shape_of(result), _what_a_note_file_records(world, NOTE_ID)))


@dataclass(frozen=True)
class Reader:
    """One unit that reads a path something else names, driven against a world."""

    label: str
    reply: Callable[[World, str], str]


NAMED_PATH_READERS = (
    Reader("notes.list", _notes_list),
    Reader("notes.read", _notes_read),
    Reader("notes store: the page at the head", _notes_page_at_the_head),
    Reader("notes store: the page at the pinned commit", _notes_page_at_the_pinned_commit),
    Reader("notes.drift: the reconciliation after a commit", _notes_drift_reconciliation),
    Reader("notes.drift: the live quote", _notes_drift_live_quote),
    Reader("note_capture: a claimed page", _note_capture),
    Reader("notes.reanchor: onto a page", _notes_reanchor_onto),
    Reader("notes.reanchor: accepting the projection", _notes_reanchor_accepting_the_projection),
)

HIDDEN_NAME_FORMS = (
    pytest.param(HIDDEN, id="direct"),
    pytest.param(f"{TOPIC}/hiddenlink/hidden.md", id="link-on-the-way"),
)


@pytest.mark.parametrize("reader", NAMED_PATH_READERS, ids=lambda reader: reader.label)
@pytest.mark.parametrize("name", HIDDEN_NAME_FORMS)
def test_a_unit_answers_for_a_name_in_a_dot_location_as_for_a_name_that_never_existed(
    world: World, reader: Reader, name: str
) -> None:
    on_dot = reader.reply(world, name)
    on_missing = reader.reply(world, NEVER_WAS)

    assert on_dot.replace(name, NEVER_WAS) == on_missing
    assert HIDDEN_BYTES_IN_A_REPLY not in on_dot


def test_an_anchor_on_an_ordinary_page_resolves_live_as_today(world: World) -> None:
    _write_note_anchored_on(world, ORDINARY, PAGE_QUOTE)

    ((anchor, projection),) = _listing(world).notes[0].resolved_anchors

    assert (anchor.page, projection.status, projection.fidelity) == (ORDINARY, "exact", "span")


def test_an_anchor_on_a_page_that_never_existed_is_invalid_as_today(world: World) -> None:
    _write_note_anchored_on(world, NEVER_WAS, PAGE_QUOTE)

    ((_, projection),) = _listing(world).notes[0].resolved_anchors

    assert projection.status == "anchor-invalid"


@pytest.mark.parametrize(
    ("name", "at_the_head", "at_the_commit"),
    [
        pytest.param(ORDINARY, PAGE_TEXT, PAGE_TEXT, id="direct"),
        # The head follows the link; at a commit git follows none.
        pytest.param(f"{TOPIC}/ordinarylink/inner.md", PAGE_TEXT, "", id="link-on-the-way"),
        pytest.param(NEVER_WAS, None, "", id="missing"),
    ],
)
def test_an_ordinary_page_is_read_at_the_head_and_at_the_pinned_commit_as_today(
    world: World, name: str, at_the_head: str | None, at_the_commit: str
) -> None:
    anchor = _anchor_on(world, name, PAGE_QUOTE)

    assert _PassCache().head(world.store, anchor) == at_the_head
    assert _PassCache().historical(world.vcs, anchor) == at_the_commit


def test_the_drift_reconciliation_and_live_quote_read_an_ordinary_page_as_today(
    world: World,
) -> None:
    _write_note_anchored_on(world, ORDINARY, PAGE_QUOTE)
    _touch_both_pages_again(world)

    (transition,) = reconcile_notes(
        world.store, world.vcs, TOPIC, listing=_fuzzy_listing(world), **THRESHOLDS
    )
    live_quote = _drift_live_quote(
        world.store,
        _anchor_on(world, ORDINARY, PAGE_QUOTE),
        Projection("fuzzy", "span", (0, len(PAGE_QUOTE)), 0.8, None, True),
    )

    assert (transition.before, transition.after, transition.rewritten_by) == (
        "exact",
        "fuzzy",
        TOUCHED_AGAIN,
    )
    assert live_quote == PAGE_QUOTE


ORDINARY_CLAIMS = (
    pytest.param(ORDINARY, id="direct"),
    pytest.param(f"{TOPIC}/ordinarylink/inner.md", id="link-on-the-way"),
    pytest.param(f"{TOPIC}/./page.md", id="single-dot"),
)


@pytest.mark.parametrize("name", ORDINARY_CLAIMS)
def test_a_capture_claiming_an_ordinary_page_is_anchored_to_it_as_today(
    world: World, name: str
) -> None:
    result = capture_note(
        world.store,
        world.root,
        world.vcs,
        TOPIC,
        "A note on an ordinary page",
        quote=PAGE_QUOTE,
        pages=[name],
    )

    assert _what_a_note_file_records(world, str(result["note_id"])) == [
        (name, "span", "pinned", PAGE_QUOTE)
    ]
    assert result["fidelity"] == "span"
    assert "warnings" not in result


def test_a_capture_claiming_a_page_that_never_existed_is_anchored_to_the_topic_as_today(
    world: World,
) -> None:
    result = capture_note(
        world.store,
        world.root,
        world.vcs,
        TOPIC,
        "A note on no page",
        quote=PAGE_QUOTE,
        pages=[NEVER_WAS],
    )

    assert result["fidelity"] == "topic"
    assert [warning["code"] for warning in result["warnings"]] == ["ANCHOR_DEGRADED"]


@pytest.mark.parametrize("name", ORDINARY_CLAIMS)
def test_a_reanchor_onto_an_ordinary_page_succeeds_as_today(world: World, name: str) -> None:
    _commit_note_anchored_on(world, NEVER_WAS, PAGE_QUOTE)

    result = reanchor(
        world.store, world.root, world.vcs, TOPIC, NOTE_ID, 0, page=name, quote=PAGE_QUOTE
    )

    assert result["kind"] == "reanchored"
    assert _what_a_note_file_records(world, NOTE_ID)[-1] == (name, "span", "reanchored", PAGE_QUOTE)


def test_accepting_the_projection_of_an_anchor_on_an_ordinary_page_follows_it_as_today(
    world: World,
) -> None:
    _commit_note_anchored_on(world, ORDINARY, PAGE_QUOTE)
    _drift_both_pages(world)

    result = reanchor(world.store, world.root, world.vcs, TOPIC, NOTE_ID, 0)

    assert result["kind"] == "reanchored"
    assert _what_a_note_file_records(world, NOTE_ID)[-1] == (
        ORDINARY,
        "span",
        "reanchored",
        DRIFTED_PAGE_TEXT.strip(),
    )
