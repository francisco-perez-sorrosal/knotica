"""Every unit that reads a path something else names answers for a dot location as for no page.

``knotica.core.named_paths`` holds the rule (its own tests are in ``test_named_paths.py``):
a path a caller, a page's link, a note's anchor or a review row names answers exactly as
a path that is not there when its location -- links followed, ``.`` dropped, ``..``
folded -- has a segment beginning with a dot. At a commit the same fold is lexical,
because git follows no link in a tree.

The world is the throwaway vault of ``support.named_path_world``.

``NAMED_PATH_READERS`` is the one tuple of units that read a path something else names: a
row drives the real unit against the world and returns its reply as text, and one probe
holds every row to the same oracle -- the reply for a name in a dot location is the reply
for a name that never existed. A unit that reads such a path is a row; a reader added
without one is the gap this tuple exists to close.
"""

from __future__ import annotations

import json
import urllib.parse
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pytest

from knotica.core.golden_review import load_golden_review
from knotica.core.notes.anchor import AnchorRecord, parse_note
from knotica.core.notes.reconcile import reconcile_notes
from knotica.core.notes.resolve import Projection
from knotica.core.notes.store import NotesListing, _PassCache, list_notes, read_note
from knotica.core.notes_config import DEFAULT_COMPLETE_ORPHAN_THRESHOLD, DEFAULT_GUESS_THRESHOLD
from knotica.core.vault_metadata_tree import gather_vault_metadata_tree
from knotica.mcp_server.tools_dispatch_notes_common import _drift_live_quote
from knotica.okf.export import ExportOptions, ExportResult, export_bundle
from knotica.store import LocalFSStore
from support.bound import capture_note, reanchor
from support.named_path_world import (
    HIDDEN,
    HIDDEN_TEXT,
    NEVER_WAS,
    ORDINARY,
    PAGE_TEXT,
    TOPIC,
    World,
    build_world,
)
from support.vault import git_commit_count, git_head_sha, run_git


@pytest.fixture
def world(tmp_path: Path) -> World:
    return build_world(tmp_path)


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


# ---------------------------------------------------------------------------
# A golden review's staging row: the pages its support and pages_used name
# ---------------------------------------------------------------------------

STAGING_ROW_PATH = f"{TOPIC}/.knotica/datasets/golden.staging.jsonl"


def _golden_review_over(world: World, name: str, quote: str) -> dict[str, Any]:
    """What ``load_golden_review`` builds over a staging row whose support and pages name ``name``."""
    row = {
        "question": "Which sentence does the reviewed page hold?",
        "reference_answer": "The sentence the support quotes.",
        "citations": [],
        "pages_used": [name],
        "support": [{"quote": quote, "page": name}],
    }
    path = world.root / STAGING_ROW_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")
    return load_golden_review(world.store, world.root, TOPIC)


def _golden_load(world: World, name: str) -> str:
    review = _golden_review_over(world, name, HIDDEN_QUOTE)
    # A page's name also sits percent-encoded in its Obsidian address; read it as the name.
    return urllib.parse.unquote(repr((review["candidates"], review["pages"])))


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
    Reader("golden.load: the pages of a staging row", _golden_load),
)

HIDDEN_NAME_FORMS = (
    pytest.param(HIDDEN, id="direct"),
    pytest.param(f"{TOPIC}/hiddenlink/hidden.md", id="link-on-the-way"),
    pytest.param(f"{TOPIC}/hiddenlink/out/x.md", id="link-on-the-way-that-leaves-the-vault"),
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


FOLDER_PAGE = f"{TOPIC}/swap/x.md"
#: Nothing like the ordinary page, so a page that now reads as this one replaced it wholesale.
UNRELATED_TEXT = "Zzz kkk qqq xxx jjj vvv.\n"


def _what_the_reconciliation_reports_when_a_folder_page_ends_as(
    world: World, *, a_link_to_the_canary_folder: bool
) -> list[tuple[str, str, str, bool]]:
    """Commit a page twice in a folder, pin a note on it at the first, then end the folder.

    The folder is removed, and a link to the canary folder, whose own ``x.md`` is another
    text, takes its place when asked; the page's name is then a dot location at the head
    though git still holds its history. What the reconciliation of a forced drift reports.
    """
    folder = world.root / TOPIC / "swap"
    folder.mkdir()
    pinned = ""
    for text in (PAGE_TEXT, DRIFTED_PAGE_TEXT):
        (folder / "x.md").write_text(text, encoding="utf-8")
        run_git(world.root, "add", "-A", "--", TOPIC)
        run_git(world.root, "commit", "-q", "-m", "a page in a folder")
        pinned = pinned or git_head_sha(world.root)
    (world.root / TOPIC / ".knotica" / "canary" / "x.md").write_text(
        UNRELATED_TEXT, encoding="utf-8"
    )
    (folder / "x.md").unlink()
    folder.rmdir()
    if a_link_to_the_canary_folder:
        folder.symlink_to(".knotica/canary")
    run_git(world.root, "add", "-A", "--", TOPIC)
    run_git(world.root, "commit", "-q", "-m", "the folder is gone")
    _write_note_anchored_on(replace(world, commit=pinned), FOLDER_PAGE, PAGE_QUOTE)
    transitions = reconcile_notes(
        world.store, world.vcs, TOPIC, listing=_fuzzy_listing(world), **THRESHOLDS
    )
    return [(t.before, t.after, t.rewritten_by, t.superseded) for t in transitions]


def test_the_reconciliation_reads_a_page_whose_folder_became_a_link_to_the_canary_folder_as_gone(
    tmp_path: Path,
) -> None:
    gone = _what_the_reconciliation_reports_when_a_folder_page_ends_as(
        build_world(tmp_path / "gone"), a_link_to_the_canary_folder=False
    )
    linked = _what_the_reconciliation_reports_when_a_folder_page_ends_as(
        build_world(tmp_path / "linked"), a_link_to_the_canary_folder=True
    )

    assert len(gone) == 1, (
        "the history must reach the head read for the comparison to mean anything"
    )
    assert linked == gone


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


@pytest.mark.parametrize(
    ("name", "relative"),
    [
        pytest.param(ORDINARY, ORDINARY, id="direct"),
        pytest.param(f"{TOPIC}/ordinarylink/inner.md", f"{TOPIC}/ordinarylink/inner.md", id="link"),
        pytest.param(f"{TOPIC}/./page.md", f"{TOPIC}/./page.md", id="single-dot"),
        pytest.param("page", ORDINARY, id="bare-name-in-the-topic"),
    ],
)
def test_golden_load_finds_an_ordinary_page_and_locates_its_quote_as_today(
    world: World, name: str, relative: str
) -> None:
    review = _golden_review_over(world, name, PAGE_QUOTE)

    page = review["pages"][name]
    (entry,) = review["candidates"][0]["support"]
    assert (page["exists"], page["relative"]) == (True, relative)
    assert entry["current"]["char_start"] == 0


def test_golden_load_reports_a_page_that_never_existed_as_missing_as_today(world: World) -> None:
    review = _golden_review_over(world, NEVER_WAS, PAGE_QUOTE)

    page = review["pages"][NEVER_WAS]
    (entry,) = review["candidates"][0]["support"]
    assert (page["exists"], page["relative"]) == (False, NEVER_WAS)
    assert "current" not in entry


# ---------------------------------------------------------------------------
# The metadata tree: a topic's .knotica as today, but a canary folder with nothing inside it
# ---------------------------------------------------------------------------


def _every_node(nodes: list[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    for node in nodes:
        yield node
        yield from _every_node(node.get("children", []))


def _tree_of(store_root: Path) -> list[dict[str, Any]]:
    return gather_vault_metadata_tree(LocalFSStore(store_root), store_root)["children"]


def test_the_tree_walks_every_folder_of_a_topics_knotica_as_today(tmp_path: Path) -> None:
    # A folder named canary anywhere but at <topic>/.knotica/canary is an ordinary folder.
    for folder in (f"{TOPIC}/.knotica/datasets/canary", ".knotica/canary"):
        (tmp_path / folder).mkdir(parents=True)
        (tmp_path / folder / "note.json").write_text("{}\n", encoding="utf-8")
    (tmp_path / TOPIC / ".knotica" / "loop-state.json").write_text("{}\n", encoding="utf-8")

    nodes = {node["path"]: node for node in _every_node(_tree_of(tmp_path))}

    assert set(nodes) >= {
        ".knotica/canary/note.json",
        f"{TOPIC}/.knotica/datasets/canary/note.json",
        f"{TOPIC}/.knotica/loop-state.json",
    }
    assert nodes[f"{TOPIC}/.knotica/loop-state.json"]["size"] == len("{}\n")


def _the_worlds_tree(world: World) -> dict[str, dict[str, Any]]:
    """The tree of the world's topic, whose ``.knotica`` also holds a file and a link to a file in the canary folder."""
    knotica = world.root / TOPIC / ".knotica"
    (knotica / "elsewhere").unlink()  # a link out of the vault stops the walk, as it does today
    (knotica / "loop-state.json").write_text("{}\n", encoding="utf-8")
    (knotica / "filealias").symlink_to("canary/hidden.md")
    return {node["path"]: node for node in _every_node(_tree_of(world.root))}


def test_the_tree_lists_a_canary_folder_by_its_name_with_no_entry_inside_it(world: World) -> None:
    nodes = _the_worlds_tree(world)

    canary = nodes[f"{TOPIC}/.knotica/canary"]
    assert (canary["name"], canary["kind"], canary["children"]) == ("canary", "dir", [])
    assert not [path for path in nodes if path.startswith(f"{TOPIC}/.knotica/canary/")]
    assert nodes[f"{TOPIC}/.knotica/loop-state.json"]["size"] == len("{}\n")


@pytest.mark.parametrize("alias", ["alias", "filealias"])
def test_the_tree_lists_a_link_into_the_canary_folder_with_nothing_of_what_it_leads_to(
    world: World, alias: str
) -> None:
    nodes = _the_worlds_tree(world)

    link = nodes[f"{TOPIC}/.knotica/{alias}"]
    assert not {"size", "mtime"} & set(link)
    assert link.get("children", []) == []
    assert "hidden.md" not in json.dumps(list(nodes.values()))


# ---------------------------------------------------------------------------
# The OKF export: an attachment a page embeds, copied unless it is in a dot location
# ---------------------------------------------------------------------------

LEAK_BYTES = b"zqleakbytes from a dot location\n"
FIGURE_BYTES = b"zqfigurebytes of an ordinary figure\n"


def _export_a_page_embedding(world: World, target: str) -> tuple[ExportResult, Path]:
    """Export the world with a page embedding ``target``; its report and the bundle's folder."""
    canary = world.root / TOPIC / ".knotica" / "canary"
    # The page walk follows every link to a folder, and none of these can be walked.
    for unwalkable in (canary / "out", world.root / TOPIC / "loop", world.root / TOPIC / "outlink"):
        unwalkable.unlink()
    (canary / "leak.png").write_bytes(LEAK_BYTES)
    (world.root / "figure.png").write_bytes(FIGURE_BYTES)
    (world.root / TOPIC / "pages" / "fig.png").write_bytes(FIGURE_BYTES)
    (world.root / TOPIC / "folder.png").mkdir()
    page = f"---\ntype: concept\ntitle: Embedder\n---\n\nSee ![x]({target}).\n"
    (world.root / TOPIC / "embedder.md").write_text(page, encoding="utf-8")
    bundle = world.root.parent / "bundle"
    return export_bundle(world.store, ExportOptions(output=bundle)), bundle


def _bundle_holds(bundle: Path, data: bytes) -> bool:
    return any(data in path.read_bytes() for path in bundle.rglob("*") if path.is_file())


@pytest.mark.parametrize(
    "target",
    [
        pytest.param(f"{TOPIC}/.knotica/canary/leak.png", id="direct"),
        pytest.param(f"{TOPIC}/hiddenlink/leak.png", id="link-on-the-way"),
    ],
)
def test_the_export_copies_no_attachment_in_a_dot_location_and_warns_of_it(
    world: World, target: str
) -> None:
    result, bundle = _export_a_page_embedding(world, target)

    assert not _bundle_holds(bundle, LEAK_BYTES)
    assert result.attachments_copied == 0
    assert any(target in warning and "not copy" in warning for warning in result.warnings)


@pytest.mark.parametrize(
    "target",
    [
        pytest.param(f"{TOPIC}/.knotica/canary/never-was.png", id="direct"),
        pytest.param(f"{TOPIC}/hiddenlink/never-was.png", id="link-on-the-way"),
    ],
)
def test_the_export_warns_of_an_attachment_in_a_dot_location_that_never_existed_as_of_one_that_does(
    world: World, target: str
) -> None:
    result, _ = _export_a_page_embedding(world, target)

    assert result.attachments_copied == 0
    assert any(target in warning and "not copy" in warning for warning in result.warnings)


@pytest.mark.parametrize(
    ("target", "copied_to"),
    [
        pytest.param("./figure.png", "figure.png", id="dot-slash-figure"),
        pytest.param(f"{TOPIC}/ordinarylink/fig.png", f"{TOPIC}/ordinarylink/fig.png", id="link"),
    ],
)
def test_the_export_copies_an_ordinary_attachment_as_today(
    world: World, target: str, copied_to: str
) -> None:
    result, bundle = _export_a_page_embedding(world, target)

    assert (bundle / copied_to).read_bytes() == FIGURE_BYTES
    assert result.attachments_copied == 1
    assert not [w for w in result.warnings if "not copy" in w or "missing from vault" in w]


def test_the_export_leaves_out_an_attachment_that_never_existed_without_a_warning_of_its_own_as_today(
    world: World,
) -> None:
    result, bundle = _export_a_page_embedding(world, f"{TOPIC}/never-was.png")

    assert result.attachments_copied == 0
    assert not (bundle / TOPIC / "never-was.png").exists()
    assert not [w for w in result.warnings if "not copy" in w or "missing from vault" in w]


def test_the_export_reports_an_attachment_that_is_no_file_as_missing_as_today(
    world: World,
) -> None:
    result, _ = _export_a_page_embedding(world, f"{TOPIC}/folder.png")

    assert f"referenced attachment missing from vault: {TOPIC}/folder.png" in result.warnings
