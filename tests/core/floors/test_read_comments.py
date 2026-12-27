"""What a trial's window cites is what its page shows there, wherever a comment is cut.

A window is a few lines cut out of a page, so one end of a comment can stand outside it. Read
alone, its lines would then show what the page hides, and a trial would clear the loss of a
source that no reader ever saw it examine.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from knotica.core.floors import preservation
from knotica.core.floors.change import Person, Trial
from knotica.core.floors.read import ChangeReader
from knotica.core.floors.verdict import Outcome
from knotica.core.operation_classes import TransactionOperation, render_trailer_block
from knotica.core.operations.guillotine import apply_guillotine
from knotica.core.operations.write_page import write_page
from knotica.core.principal import Principal
from knotica.core.vcs import VaultVcs
from knotica.guillotine.runner import run_guillotine
from knotica.store import LocalFSStore
from support.vault import git_head_sha, run_git

TOPIC = "memory-core"
TRIED = f"{TOPIC}/tried.md"
OTHER = f"{TOPIC}/other.md"
RECORD = f"{TOPIC}/reports/guillotine/2026-12-01-the-tides.json"
PERSON = Principal("human", "owner", "cli")

CLAIM = "The tide always turns twice a day in every sea"
#: The claim a person tries cites one source; what stands beside it names another.
CLAIMED = f"- {CLAIM} (rivera2021tides)."
NAMED = "- An older reading rested on okafor2019salt alone."
FRONTMATTER = """---
type: concept
topic: memory-core
sources: [rivera2021tides]
created: 2026-12-01
updated: 2026-12-01
status: active
confidence: high
tags: [tides]
---
"""


@pytest.fixture
def wiki(template_vault: Path) -> Path:
    """A vault as knotica makes one, where one page alone shows a citation of the other source."""
    for key in ("rivera2021tides", "okafor2019salt"):
        _write(template_vault, f"sources/{TOPIC}/{key}.md", f"The text of {key}.\n")
    _write(template_vault, OTHER, "- Salt stays in the sea (okafor2019salt).\n")
    _commit(template_vault)
    return template_vault


def _write(vault: Path, name: str, content: str) -> None:
    path = vault / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode("utf-8"))


def _commit(vault: Path, *trailers: str) -> str:
    run_git(vault, "add", "-A")
    run_git(vault, "commit", "-q", "-m", "a change", *(["-m", *trailers] if trailers else []))
    return git_head_sha(vault)


def _loss_after_a_persons_trial(wiki: Path, claims: str) -> Outcome:
    """What the floor reads when knotica writes the page and applies the trial, and a plain commit
    then drops every citation of the other source."""
    store = LocalFSStore(wiki)
    page = f"{FRONTMATTER}\n# Tides\n\n## Key claims\n\n{claims}\n\n## Notes\n"
    written = write_page(store, wiki, TOPIC, "tried", page, "the tides", principal=PERSON)
    assert "error" not in written, written
    result, diff = run_guillotine(store, wiki, CLAIM, topic=TOPIC, verdict="retract")
    applied = apply_guillotine(store, wiki, result, diff, summary=CLAIM, principal=PERSON)
    assert "error" not in applied, applied
    record = json.loads((wiki / str(applied["json_path"])).read_text(encoding="utf-8"))
    windows = [one["text"] for one in record["passages"] if one["path"] == TRIED]
    assert any("okafor2019salt" in text for text in windows), "a window holds the other key"
    assert not any(claims in text for text in windows), "and it cuts what stands around the claim"
    parent = git_head_sha(wiki)
    _write(wiki, OTHER, "- Salt stays in the sea.\n")
    _write(wiki, TRIED, page.replace("okafor2019salt", "it"))
    commit = _commit(wiki)

    change = ChangeReader(VaultVcs(wiki)).commit(TOPIC, commit, parent)
    (finding,) = preservation.check(change).findings
    assert finding.about == "okafor2019salt"
    return finding.outcome


@pytest.mark.parametrize(
    "claims",
    [
        pytest.param(f"{CLAIMED}\n%%\n{NAMED}\n\nmore\n%%", id="percent-marks-cut-below"),
        pytest.param(f"{CLAIMED}\n<!--\n{NAMED}\n\nmore\n-->", id="html-cut-below"),
        pytest.param(f"%%\nfirst\n\n{NAMED}\n%%\n{CLAIMED}", id="percent-marks-cut-above"),
        pytest.param(f"<!--\nfirst\n\n{NAMED}\n-->\n{CLAIMED}", id="html-cut-above"),
    ],
)
def test_a_source_named_only_in_a_comment_the_window_cuts_is_not_cleared(
    wiki: Path, claims: str
) -> None:
    assert _loss_after_a_persons_trial(wiki, claims) is Outcome.FAILED


@pytest.mark.parametrize(
    "claims",
    [
        pytest.param(f"{CLAIMED}\n{NAMED}\n%%\nfirst\n\nmore\n%%", id="comment-cut-below"),
        pytest.param(f"%%\nfirst\n\nmore\n%%\n{NAMED}\n{CLAIMED}", id="comment-cut-above"),
        pytest.param(f"{NAMED}\n{CLAIMED}\nand on.\nand on.\nand on.", id="no-comment"),
    ],
)
def test_a_source_the_page_shows_in_the_window_is_cleared(wiki: Path, claims: str) -> None:
    assert _loss_after_a_persons_trial(wiki, claims) is Outcome.PASSED


# --- which characters of a window its page shows ----------------------------------------------

HIDDEN = "one\n<!--\ntwo okafor2019salt\n\nthree\n--> four\nfive\n"
FRONTED = f"---\nnote: '%%'\n---\n{HIDDEN}"


def _trial_of(vault: Path, page: str, first: int, last: int) -> Trial:
    """The trial a person applied to the lines ``first`` to ``last`` of ``page``, as it is read."""
    _write(vault, TRIED, page)
    window = "\n".join(page.splitlines()[first - 1 : last])
    # The key stands in a second passage, so the trial is read whatever the first one shows.
    passages = [
        {"path": TRIED, "line_start": first, "text": window},
        {"path": OTHER, "line_start": 1, "text": "- Salt stays in the sea (okafor2019salt)."},
    ]
    record = {"status": "applied", "recommendation": "RETRACT", "passages": passages}
    _write(vault, RECORD, json.dumps(record))
    parent = _commit(vault, render_trailer_block(PERSON, TransactionOperation.GUILLOTINE_VERDICT))
    _write(vault, OTHER, "Nothing is cited.\n")
    _write(vault, TRIED, "Nothing is cited.\n")
    (trial,) = ChangeReader(VaultVcs(vault)).commit(TOPIC, _commit(vault), parent).trials
    assert (trial.applier, trial.unplaced) == (Person(), ())
    return trial


@pytest.mark.parametrize(
    ("page", "lines", "shown"),
    [
        pytest.param(HIDDEN, (3, 3), "", id="wholly-inside"),
        pytest.param(HIDDEN, (3, 5), "", id="wholly-inside-over-a-blank-line"),
        pytest.param(HIDDEN, (1, 3), "one", id="its-end-below"),
        pytest.param(HIDDEN, (5, 7), " four\nfive", id="its-opening-above"),
        pytest.param(HIDDEN, (1, 7), "one\n\n four\nfive", id="the-whole-of-it"),
        pytest.param(HIDDEN, (7, 7), "five", id="below-it"),
        pytest.param(FRONTED, (2, 6), "one", id="below-a-frontmatter-with-a-mark"),
        pytest.param(HIDDEN.replace("\n", "\r\n"), (5, 7), " four\nfive", id="other-line-ends"),
        pytest.param(f"\ufeff{HIDDEN}", (5, 7), " four\nfive", id="a-byte-order-mark"),
        pytest.param(f"a\x0cb\u2028c\n{HIDDEN}", (8, 10), " four\nfive", id="ends-of-other-kinds"),
        pytest.param(
            "a %%b%% c <!-- d\ne --> f\ng\n", (1, 1), "a  c ", id="two-that-open-on-a-line"
        ),
        pytest.param("a <!-- b\nc --> d %% e\nf %% g\n", (2, 2), " d ", id="one-ends-one-opens"),
        pytest.param("> a\n> %%\n> b\n> %% c\n> d\n", (3, 5), " c\n> d", id="in-a-block-quote"),
        pytest.param(
            "> a\n> %%\n> b\n> %%\n> c\n", (1, 5), "> a\n> c", id="lines-of-a-quote-left-empty"
        ),
        pytest.param("\ufeff%%\na\n\nb\n%%\nc\n", (4, 6), "c", id="opened-right-after-such-a-mark"),
        pytest.param("- a\n\t%%\n\tb\n\t%%\n\tc\n", (3, 5), "\tc", id="indented-by-tabs"),
    ],
)
def test_a_window_holds_only_what_its_page_shows_outside_comments(
    wiki: Path, page: str, lines: tuple[int, int], shown: str
) -> None:
    assert _trial_of(wiki, page, *lines).passages[0] == shown


@pytest.mark.parametrize(
    ("page", "lines"),
    [
        pytest.param("```\n%%\na\n```\nb\n\n%%\n", (2, 5), id="a-mark-inside-code"),
        pytest.param("a `%%` b\nc `%%` d\n", (1, 2), id="marks-in-code-spans"),
        pytest.param("a 100%% b\n\nc 50%% d\n", (1, 3), id="two-stray-marks"),
        pytest.param("a\n<!-- b\nc\n", (2, 3), id="a-comment-that-never-ends"),
    ],
)
def test_a_mark_that_hides_nothing_on_the_page_hides_nothing_in_a_window(
    wiki: Path, page: str, lines: tuple[int, int]
) -> None:
    first, last = lines
    expected = "\n".join(page.splitlines()[first - 1 : last])

    assert _trial_of(wiki, page, first, last).passages[0] == expected


def test_what_a_comment_hid_from_a_mark_in_cut_code_stays_hidden(wiki: Path) -> None:
    """Alone, the window's first mark would pair with the one that opens the comment and leave
    the comment's own text in sight."""
    page = "```\ncode\n%%\n```\n\n%%\nokafor2019salt\n%%\nshown\n"

    assert _trial_of(wiki, page, 3, 7).passages[0] == "%%\n```\n"
