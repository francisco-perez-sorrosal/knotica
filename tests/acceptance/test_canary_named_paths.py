"""Acceptance: a path a caller, a page, an anchor or a review row names is never read in a dot folder.

The notes overlay, ``golden.load`` and the OKF export each read a file that something else
names. A name whose location, links followed, has a segment beginning with a dot (such
as a topic's canary folder) is answered exactly as a page that is not there: a capture
anchors to the topic with today's warning, a recorded anchor resolves as one on a missing
page, ``golden.load`` reports the page as absent, and the export copies nothing from it
while listing it among its warnings. These scenarios place a readable file in a topic's
canary folder, name it directly and through a folder link, and compare every reply with
the reply to a name that never existed. Replies are read over the stdio transport a host
uses, so what is compared is what a client receives.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from drivers.canary_named_paths import (
    DIRECT,
    HIDDEN_LINE,
    HIDDEN_SENTENCE,
    NAME_FORMS,
    NEVER_WAS,
    as_never_was,
    commit_hidden_file,
    commit_note_anchored_on,
    vault_path,
    without,
    write_golden_staging_row,
)
from drivers.diagnostics import StdioReply, call_over_stdio, stdio_answer
from drivers.entry_points import TOPIC, page_content
from drivers.evaluations import command_text, run_knotica
from drivers.scripted_models import ScriptedModels
from drivers.vault_history import every_commit
from support.vault import run_git

DOT_NOTE = "20261213-080000-on-a-dot-page"
MISSING_NOTE = "20261213-080001-on-a-missing-page"


@pytest.fixture
def pinned(vault_config: Path, template_vault: Path) -> str:
    """The commit at which the hidden file was first readable."""
    return commit_hidden_file(template_vault)


def _notes(action: str, **arguments: Any) -> tuple[str, dict[str, Any]]:
    return "tend", {"action": "notes", "notes_action": action, "topic": TOPIC, **arguments}


def _capture(note: str, page_name: str) -> tuple[str, dict[str, Any]]:
    arguments = {"topic": TOPIC, "note": note, "quote": HIDDEN_SENTENCE}
    return "note_capture", {**arguments, "pages": [f"{vault_path(page_name)}.md"]}


def _error_code(reply: StdioReply) -> str | None:
    error = (reply.structured or {}).get("error") if isinstance(reply.structured, dict) else None
    return error.get("code") if isinstance(error, dict) else None


def _items_naming(drift: dict[str, Any], note_id: str) -> str:
    items = [item for item in drift["items"] if note_id in json.dumps(item)]
    return json.dumps(items, sort_keys=True).replace(note_id, "<note>")


# ---------------------------------------------------------------------------
# The notes overlay
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", NAME_FORMS)
def test_a_capture_claiming_a_page_in_a_dot_folder_is_anchored_to_the_topic_as_for_a_missing_page(
    name: str, pinned: str, tmp_path: Path
) -> None:
    replies = call_over_stdio(
        [_capture("a note on the hidden page", name), _capture("a note on no page", NEVER_WAS)],
        tmp_path,
    )

    on_dot, on_missing = (stdio_answer(reply) for reply in replies)
    anchors = [[without(a, "pinned_at") for a in r["anchors"]] for r in (on_dot, on_missing)]
    codes = [[w.get("code") for w in r.get("warnings", [])] for r in (on_dot, on_missing)]
    assert anchors[0] == anchors[1], anchors
    assert codes[0] == codes[1] == ["ANCHOR_DEGRADED"], codes
    assert HIDDEN_LINE not in json.dumps(on_dot)


def test_an_anchor_recorded_on_a_page_in_a_dot_folder_reads_and_drifts_as_one_on_a_missing_page(
    pinned: str, template_vault: Path, tmp_path: Path
) -> None:
    name = DIRECT
    commit_note_anchored_on(template_vault, DOT_NOTE, name, pinned)
    commit_note_anchored_on(template_vault, MISSING_NOTE, NEVER_WAS, pinned)

    replies = call_over_stdio(
        [
            _notes("read", note_id=DOT_NOTE),
            _notes("read", note_id=MISSING_NOTE),
            _notes("drift"),
            _notes("list"),
        ],
        tmp_path,
    )

    read_dot, read_missing, drift, listing = (stdio_answer(reply) for reply in replies)
    dot_anchor = as_never_was(read_dot["anchors"], vault_path(name))
    assert dot_anchor == as_never_was(read_missing["anchors"], vault_path(NEVER_WAS))
    assert _items_naming(drift, DOT_NOTE).replace(vault_path(name), NEVER_WAS) == _items_naming(
        drift, MISSING_NOTE
    ).replace(vault_path(NEVER_WAS), NEVER_WAS)
    texts = [reply.text or "" for reply in replies]
    assert [text for text in texts if HIDDEN_LINE in text] == []


@pytest.mark.parametrize("name", NAME_FORMS)
def test_reanchoring_onto_a_page_in_a_dot_folder_is_refused_as_onto_a_missing_page(
    name: str, pinned: str, template_vault: Path, tmp_path: Path
) -> None:
    commit_note_anchored_on(template_vault, MISSING_NOTE, NEVER_WAS, pinned)
    before = every_commit(template_vault)

    def reanchor(page_name: str) -> tuple[str, dict[str, Any]]:
        return _notes(
            "reanchor",
            note_id=MISSING_NOTE,
            anchor=0,
            page=f"{vault_path(page_name)}.md",
            quote=HIDDEN_SENTENCE,
            mode="apply",
        )

    onto_dot, onto_missing = call_over_stdio(
        [reanchor(name), reanchor("never-was-either")], tmp_path
    )

    assert onto_dot.is_error and onto_missing.is_error, (onto_dot, onto_missing)
    assert _error_code(onto_dot) == _error_code(onto_missing)
    assert every_commit(template_vault) == before
    assert HIDDEN_LINE not in json.dumps(onto_dot.structured)


# ---------------------------------------------------------------------------
# The golden review's load
# ---------------------------------------------------------------------------


def _golden_load(vault: Path, page_name: str, workdir: Path) -> dict[str, Any]:
    write_golden_staging_row(vault, page_name)
    workdir.mkdir(parents=True, exist_ok=True)
    request = ("improve", {"action": "golden", "golden_action": "load", "topic": TOPIC})
    return stdio_answer(call_over_stdio([request], workdir)[0])


@pytest.mark.parametrize("name", NAME_FORMS)
def test_golden_load_reports_a_page_in_a_dot_folder_as_a_page_that_does_not_exist(
    name: str, pinned: str, template_vault: Path, tmp_path: Path
) -> None:
    on_dot = _golden_load(template_vault, name, tmp_path / "dot")
    on_missing = _golden_load(template_vault, NEVER_WAS, tmp_path / "missing")

    assert as_never_was(on_dot, name) == as_never_was(on_missing, NEVER_WAS)
    assert HIDDEN_LINE not in json.dumps(on_dot)


# ---------------------------------------------------------------------------
# The OKF export
# ---------------------------------------------------------------------------

LEAK_BYTES = b"zqleakbytes from inside a dot folder\n"
FIGURE_BYTES = b"zqfigurebytes of an ordinary figure\n"


def _export_a_page_embedding(vault: Path, target: str, bundle: Path) -> Any:
    (vault / TOPIC / ".knotica" / "canary").mkdir(parents=True, exist_ok=True)
    (vault / TOPIC / ".knotica" / "canary" / "leak.png").write_bytes(LEAK_BYTES)
    (vault / "figure.png").write_bytes(FIGURE_BYTES)
    text = page_content(TOPIC, "embedder").replace(
        "A page written by an acceptance scenario.",
        f"See ![figure](./figure.png) and ![x]({target}).",
    )
    (vault / TOPIC / "embedder.md").write_text(text, encoding="utf-8")
    run_git(vault, "add", "-A", "-f")
    run_git(vault, "commit", "-q", "-m", "a page embedding two targets")
    return run_knotica(ScriptedModels({}), "tend", "okf", "export", "--output", str(bundle))


EMBEDDED = [
    pytest.param(f"{TOPIC}/.knotica/canary/leak.png", id="direct"),
    pytest.param(f"{TOPIC}/hiddenlink/leak.png", id="link-on-the-way"),
]


def _bundle_bytes(bundle: Path) -> list[bytes]:
    return [path.read_bytes() for path in bundle.rglob("*") if path.is_file()]


@pytest.mark.parametrize("target", EMBEDDED)
def test_the_export_copies_no_target_in_a_dot_folder_and_lists_it_among_its_warnings(
    target: str, pinned: str, template_vault: Path, tmp_path: Path
) -> None:
    bundle = tmp_path / "bundle"

    run = _export_a_page_embedding(template_vault, target, bundle)

    report = (bundle / "okf-export-report.md").read_text(encoding="utf-8")
    assert run.exit_code == 0, command_text(run)
    assert [data for data in _bundle_bytes(bundle) if LEAK_BYTES in data] == []
    assert target in report.split("## Warnings", 1)[-1]


def test_a_link_written_dot_slash_figure_is_exported_as_today(
    pinned: str, template_vault: Path, tmp_path: Path
) -> None:
    bundle = tmp_path / "bundle"

    run = _export_a_page_embedding(template_vault, f"{TOPIC}/.knotica/canary/leak.png", bundle)

    assert run.exit_code == 0, command_text(run)
    assert (bundle / "figure.png").read_bytes() == FIGURE_BYTES
