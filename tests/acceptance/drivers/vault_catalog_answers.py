"""Read the answers of the vault catalog's acts, the overview's new rows and the catalog's
pages, in the specification's words.

The specification fixes what an answer says, not the keys it says it under, nor the words
of a state, a verdict or a reason other than the ones it names (``set``, ``absent``,
``unreadable``, ``malformed``, ``read_failed``, ``standalone``, the levels "covers" and
"close"). Each reader below turns the designed answer (the ``vault`` tool's actions
``charter``, ``charter_read``, ``catalog_create``, ``catalog_build`` and ``coverage``, and the
overview's rows) into a value a scenario asserts on. A field the design names and the
specification does not require is read only to reach a value, never asserted for itself.
Scenarios compare against the constants of this module, never against a spelling of their own.
"""

from __future__ import annotations

import json
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from drivers.session_answers import Reply

# ---------------------------------------------------------------------------
# The values the specification names in words: a scenario compares with these constants
# ---------------------------------------------------------------------------

#: A charter's states and the reasons of ``unreadable`` (named by the specification).
SET, ABSENT, UNREADABLE, MALFORMED, READ_FAILED = (
    "set", "absent", "unreadable", "malformed", "read_failed")  # fmt: skip
#: An entry's levels (named by the specification).
COVERS, CLOSE = "covers", "close"
#: The check's verdicts.
COVERED, HOME_VAULT, NOTHING_COVERS = "covered", "a vault is its home", "nothing covers it"
#: What a ready report says is wanted when it names no topic.
NEW_TOPIC, NEW_TOPIC_OR_VAULT = "a new topic in that vault", "a new topic or a new vault"
#: The check's next acts.
OPEN, SEARCH_FIRST = "open the vault and topic", "search that vault first"
REPORTS_OWN_ACT = "the ready report's own act"
#: Why the check answers that there is no catalog.
NONE_BUILT, CANNOT_BE_READ = "none is built", "the catalog cannot be read"
#: A knowledge vault's state, and the reasons of being on its own.
CONNECTED, STALE, ON_ITS_OWN = "connected", "stale", "on its own"
NO_CHARTER, CHARTER_UNREADABLE = "no charter", "charter unreadable"
NO_CATALOG, CATALOG_UNREADABLE, NOT_LISTED = "no catalog", "catalog unreadable", "not listed"
#: The catalog's own state.
CURRENT, CHANGED_BY_HAND = "current", "changed by hand"
#: The overview's value for a vault managed on its own (named by the specification).
STANDALONE = "standalone"


def _answer(reply: Reply, act: str) -> dict[str, Any]:
    assert not reply.refused, f"{act} was refused: {reply.text}"
    return reply.answer


def _field(answer: dict[str, Any], name: str) -> Any:
    assert name in answer, f"the answer holds no '{name}'; it holds {sorted(answer)}"
    return answer[name]


# ---------------------------------------------------------------------------
# The charter's act and read
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Problem:
    kind: str
    field: str
    message: str
    fix: str


@dataclass(frozen=True)
class Drafted:
    """The charter's act's answer. ``draft`` holds the charter as it would be (or was)
    stored, its kind under ``kind``; ``stamp`` is (``approved_at``, ``approved_by``);
    ``is_new`` says the charter is new (no charter is stored); ``changes`` names each field
    that differs from the stored charter."""

    rules: dict[str, str]
    problems: list[Problem]
    draft: dict[str, Any] | None
    stamp: tuple[str, Any] | None
    is_new: bool
    changes: list[str]
    would_commit: bool
    committed: bool | None = None
    commit: str | None = None


def drafted(reply: Reply) -> Drafted:
    """``vault action=charter``. A problem's field is its ``where`` without an entry's index;
    ``changes`` is ``{state: "new"}`` with no charter stored, else the fields it names."""
    answer = _answer(reply, "the charter's act")
    rules = dict(_field(answer, "rules"))
    problems = [
        Problem(p["kind"], str(p["where"]).split("[")[0], p["message"], p["fix"])
        for p in _field(answer, "problems")
    ]
    draft = _field(answer, "draft")
    changes = _field(answer, "changes")
    stored = dict(draft) if isinstance(draft, dict) else None
    return Drafted(
        rules=rules,
        problems=problems,
        draft=stored,
        stamp=(stored["approved_at"], stored["approved_by"]) if stored else None,
        is_new=changes.get("state") == "new",
        changes=list(changes.get("fields", [])),
        would_commit=bool(_field(answer, "would_commit")),
        committed=answer.get("committed"),
        commit=answer.get("commit"),
    )


@dataclass(frozen=True)
class CharterState:
    """The charter's read's answer: ``state``, ``reason`` (of ``unreadable``) and the fields
    as stored, the kind under ``kind``."""

    state: str
    reason: str | None
    fields: dict[str, Any] = field(default_factory=dict)


def charter_state(reply: Reply) -> CharterState:
    """``vault action=charter_read``: its ``state``, ``reason`` and every other field."""
    answer = _answer(reply, "the charter's read")
    fields = {k: v for k, v in answer.items() if k not in ("vault", "state", "reason", "note")}
    return CharterState(_field(answer, "state"), answer.get("reason"), fields)


def principal_id(stamp: Any) -> str:
    """The id of the principal an ``approved_by`` names, written as an object or as
    ``kind:id``."""
    if isinstance(stamp, dict):
        return str(stamp.get("id", ""))
    return str(stamp).rpartition(":")[2]


# ---------------------------------------------------------------------------
# Creating the catalog and the build
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Created:
    """Creating the catalog's answer: the folder and name it would use (or used), whether it
    committed and the catalog's first commit."""

    folder: str
    name: str
    committed: bool
    commit: str | None


def created(reply: Reply) -> Created:
    """``vault action=catalog_create``: ``path`` and ``name``; with apply, ``created`` and
    ``commit``."""
    answer = _answer(reply, "creating the catalog")
    return Created(
        folder=str(_field(answer, "path")),
        name=str(_field(answer, "name")),
        committed=bool(answer.get("created", False)),
        commit=answer.get("commit"),
    )


@dataclass(frozen=True)
class Listed:
    """One vault the build's answer lists: its charter's state (``SET``, ``ABSENT``,
    ``UNREADABLE``, or the vault's reason when it cannot be read), its repository (``None``
    for none) and its topics' names."""

    name: str
    charter: str
    repository: str | None
    topics: list[str]


@dataclass(frozen=True)
class Built:
    catalog: str | None  # the answer's own field naming the catalog built, never a listed vault
    uncommitted: list[str]
    added: list[str]
    changed: list[str]
    removed: list[str]
    would_commit: bool
    listed: list[Listed]
    committed: bool | None
    commit: str | None
    says_nothing_changed: bool
    text: str


def built(reply: Reply) -> Built:
    """``vault action=catalog_build`` on a machine with a catalog; an answer that is the
    offer of a machine with none fails the scenario saying so."""
    answer = _answer(reply, "the build")
    assert answer.get("state") != "no_catalog", f"the build answered there is no catalog: {answer}"
    changes = _field(answer, "changes")
    added, changed, removed = (list(changes.get(k, [])) for k in ("added", "changed", "removed"))
    would_commit = bool(_field(answer, "would_commit"))
    return Built(
        catalog=answer.get("catalog"),
        uncommitted=list(answer.get("uncommitted", [])),
        added=added,
        changed=changed,
        removed=removed,
        would_commit=would_commit,
        listed=[
            Listed(
                name=v["name"],
                charter=v["charter"] if v.get("status") == "read" else str(v.get("reason", "")),
                repository=v.get("repository"),
                topics=list(v.get("topics", [])),
            )
            for v in _field(answer, "vaults")
        ],
        committed=answer.get("committed"),
        commit=answer.get("commit"),
        says_nothing_changed=not (added or changed or removed or would_commit),
        text=json.dumps(answer, ensure_ascii=False, sort_keys=True),
    )


@dataclass(frozen=True)
class Offer:
    """What the build (and the check) answers on a machine with no catalog: the question for
    the person, what creating needs, the proposed name and folder, the creating call, and the
    note that creating is a person's act; ``words`` is the offer as answered."""

    question: str
    needs: list[str]
    name: str
    folder: str
    call: str
    note: str
    words: dict[str, Any]


def offered(reply: Reply) -> Offer:
    """The offer an answer carries; an answer with none fails the scenario saying so."""
    answer = _answer(reply, "the act")
    assert "offer" in answer, f"the answer carries no offer to create the catalog: {answer}"
    offer = answer["offer"]
    proposed = _field(offer, "proposed")
    return Offer(
        question=str(_field(offer, "question")),
        needs=list(_field(offer, "needs")),
        name=str(_field(proposed, "name")),
        folder=str(_field(proposed, "path")),
        call=str(_field(offer, "call")),
        note=str(_field(offer, "note")),
        words=dict(offer),
    )


def says_there_is_no_catalog(reply: Reply) -> bool:
    """Whether the answer says this machine has no catalog."""
    return _answer(reply, "the act").get("state") == "no_catalog"


@dataclass(frozen=True)
class CatalogWords:
    """The words the catalog's pages use where a vault or topic has nothing to say."""

    no_description: str
    no_charter: str
    charter_unreadable: str
    no_remote: str


def catalog_words() -> CatalogWords:
    """The catalog's own words, as its page of what is not scored gives them."""
    return CatalogWords(
        no_description="no description",
        no_charter="no charter",
        charter_unreadable="cannot be read",
        no_remote="no remote",
    )


def _listing_folder(catalog: str) -> Path:
    """The catalog's folder of listing pages, the one the check scores."""
    configured = tomllib.loads(Path(os.environ["KNOTICA_CONFIG"]).read_text("utf-8"))
    registered = configured.get("vaults", {}).get(catalog, {}).get("path")
    assert registered, f"the configuration registers no catalog named {catalog}"
    return Path(registered).expanduser() / "vaults"


def listing_texts(catalog: str = "atlas") -> dict[tuple[str, str | None], str]:
    """The text of every page of the catalog's listing, by its entry: the vault its folder's
    own page is titled with, and its topic (``None`` for the vault's own page)."""
    texts: dict[tuple[str, str | None], str] = {}
    for own in sorted(_listing_folder(catalog).glob("*/vault.md")):
        vault = _titled(own)
        texts[vault, None] = own.read_text("utf-8")
        for page in sorted((own.parent / "topics").glob("*.md")):
            texts[vault, _titled(page)] = page.read_text("utf-8")
    return texts


def _titled(page: Path) -> str:
    return page.read_text("utf-8").splitlines()[0].removeprefix("# ")


def listing_pages(vault: str, catalog: str = "atlas") -> list[tuple[str, str]]:
    """The catalog's pages holding ``vault``'s listing, as (topic, page) for ``read_page``,
    in the listing's order: the vault's own page under ``vaults/``, its page of what is not
    scored (``about/<folder>.md``, outside the scanned folder), then each topic's page. The
    vault's folder is the one whose own page's title names it."""
    listing = _listing_folder(catalog)
    folders = [
        own.parent
        for own in sorted(listing.glob("*/vault.md"))
        if own.read_text("utf-8").splitlines()[:1] == [f"# {vault}"]
    ]
    assert folders, f"the catalog holds no page titled {vault} under {listing}"
    folder = folders[0]
    scored = [folder / "vault.md", *sorted((folder / "topics").glob("*.md"))]
    about = listing.parent / "about" / f"{folder.name}.md"
    pages = [("vaults", page.relative_to(listing).with_suffix("").as_posix()) for page in scored]
    return [pages[0], *([("about", folder.name)] if about.is_file() else []), *pages[1:]]


@dataclass(frozen=True)
class VaultList:
    """``vault`` with ``list``: every configured vault's name, and which one is the catalog
    (``None`` when it says none is)."""

    names: list[str]
    catalog: str | None


def vault_list(answer: dict[str, Any]) -> VaultList:
    """``vault action=list``: the names under ``vaults``, and ``catalog_vault`` (``""`` for
    none)."""
    return VaultList(
        names=[str(entry["name"]) for entry in _field(answer, "vaults")],
        catalog=str(_field(answer, "catalog_vault")) or None,
    )


# ---------------------------------------------------------------------------
# The check
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Entry:
    vault: str
    topic: str | None  # None: the vault's own entry
    level: str
    score: float
    no_longer_configured: bool = False
    share: float | None = None  # None: the answer states none


@dataclass(frozen=True)
class ReadyReport:
    """A gap report ready to file: ``vault`` and ``topic`` may be ``None``; ``wants`` is
    ``NEW_TOPIC`` or ``NEW_TOPIC_OR_VAULT`` when it names no topic, else ``None``."""

    vault: str | None
    topic: str | None
    question: str
    reason: str
    wants: str | None


@dataclass(frozen=True)
class Checked:
    """The check's answer. ``catalog`` is ``None`` when it answered from a catalog, else
    ``NONE_BUILT`` or ``CANNOT_BE_READ``."""

    catalog: str | None
    names_the_creating_act: bool
    says_creating_is_a_persons_act: bool
    cover_share: float | None  # None: the answer states none
    close_threshold: float | None
    entries: list[Entry]
    further: int
    verdict: str | None
    home: str | None
    nearest_vault: str | None
    report: ReadyReport | None
    next_act: str | None  # OPEN, SEARCH_FIRST or REPORTS_OWN_ACT
    next_message: str
    says_not_answered_here: bool  # in the verdict's own sentence
    says_filing_is_a_separate_write_on_a_persons_go_ahead: bool
    says_to_answer_only_from_the_vaults_pages: bool
    says_what_to_do_when_the_pages_do_not_answer: bool
    older: list[str]
    not_listed: list[str]
    no_longer_configured: list[str]
    says_a_build_refreshes: bool
    changed_by_hand: bool
    answer: dict[str, Any]


_VERDICTS = {"covered": COVERED, "no_topic": HOME_VAULT, "uncovered": NOTHING_COVERS}
_WANTED = {"none": None, "new_topic": NEW_TOPIC, "new_topic_or_vault": NEW_TOPIC_OR_VAULT}
_NEXT_ACTS = {"open": OPEN, "search_first": SEARCH_FIRST, "offer_new_vault": REPORTS_OWN_ACT}
_NO_CATALOG = {"not_built": NONE_BUILT, "unreadable": CANNOT_BE_READ}


def _number(stated: Any) -> float | None:
    return None if stated is None else float(stated)


def _sentences(texts: list[str]) -> list[str]:
    """Each sentence of ``texts``, in lower case: a sentence ends at ``.``, ``!`` or ``?``."""
    return [part for text in texts for part in re.split(r"(?<=[.!?])\s+", text.lower())]


def _in_one_sentence(sentences: list[str], *words: str) -> bool:
    """Whether one sentence holds every one of ``words``: each of the check's points is said
    in a sentence of its own, never pieced together from words strewn across the answer."""
    return any(all(word in sentence for word in words) for sentence in sentences)


def checked(reply: Reply) -> Checked:
    """``vault action=coverage``: its ``no_catalog`` answer or its ``answered`` one. What
    the answer says in words is read from its ``message``, its ``next`` message and, with no
    catalog, its offer."""
    answer = _answer(reply, "the check")
    following = answer.get("next") or {}
    next_message = str(following.get("message") or "")
    said = " ".join(str(part) for part in (answer.get("message"), next_message) if part)
    offer = answer.get("offer") or {}
    lowered = (said + " " + json.dumps(offer, ensure_ascii=False)).lower()
    sentences = _sentences([said, *(str(v) for v in offer.values() if isinstance(v, str))])
    next_sentences = _sentences([next_message])
    common: dict[str, Any] = {
        "names_the_creating_act": "catalog create" in lowered or "catalog_create" in lowered,
        "says_creating_is_a_persons_act": _in_one_sentence(sentences, "creat", "person's act"),
        "says_not_answered_here": "not answered here" in str(answer.get("message")).lower(),
        "says_filing_is_a_separate_write_on_a_persons_go_ahead": _in_one_sentence(
            sentences, "fil", "separate write", "go-ahead"
        ),
        "says_to_answer_only_from_the_vaults_pages": _in_one_sentence(
            next_sentences, "answer", "only from", "pages"
        ),
        "says_what_to_do_when_the_pages_do_not_answer": (
            _in_one_sentence(next_sentences, "not answer", "user")
            and _in_one_sentence(next_sentences, "offer", "report")
        ),
        "next_act": _NEXT_ACTS.get(following.get("act"), following.get("act")),
        "next_message": next_message,
        "answer": answer,
    }
    if _field(answer, "state") == "no_catalog":
        return Checked(
            catalog=_NO_CATALOG.get(answer.get("reason"), answer.get("reason")),
            cover_share=None, close_threshold=None, entries=[], further=0, verdict=None,
            home=None, nearest_vault=None, report=None, older=[], not_listed=[],
            no_longer_configured=[],
            says_a_build_refreshes=False, changed_by_hand=False, **common,
        )  # fmt: skip
    thresholds = _field(answer, "thresholds")
    catalog = _field(answer, "catalog")
    report = answer.get("gap_report")
    refreshes = str(catalog.get("message") or "").lower()
    return Checked(
        catalog=None,
        cover_share=_number(thresholds.get("cover_share")),
        close_threshold=float(thresholds["close"]),
        entries=[
            Entry(
                e["vault"],
                e.get("topic"),
                e["level"],
                float(e["score"]),
                not e.get("configured", True),
                _number(e.get("share")),
            )
            for e in _field(answer, "entries")
        ],  # fmt: skip
        further=int(_field(answer, "further_entries")),
        verdict=_VERDICTS.get(answer.get("verdict"), answer.get("verdict")),
        home=answer.get("home"),
        nearest_vault=answer.get("nearest"),
        report=ReadyReport(
            vault=report.get("vault"),
            topic=report.get("topic"),
            question=report.get("question"),
            reason=str(report.get("reason", "")),
            wants=_WANTED.get(answer.get("wanted"), answer.get("wanted")),
        )
        if isinstance(report, dict)
        else None,
        older=list(catalog.get("listed_older", [])),
        not_listed=list(catalog.get("not_listed", [])),
        no_longer_configured=list(catalog.get("no_longer_configured", [])),
        says_a_build_refreshes="build" in refreshes and "refresh" in refreshes,
        changed_by_hand=bool(catalog.get("changed_by_hand")),
        **common,
    )


# ---------------------------------------------------------------------------
# The overview: a knowledge vault's state, and the catalog's row
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class VaultState:
    managed: str  # the row's ``managed`` field, as answered
    state: str  # CONNECTED, STALE or ON_ITS_OWN
    reason: str | None


_STATES = {"connected": CONNECTED, "stale": STALE, "standalone": ON_ITS_OWN}
_REASONS = {
    "no_charter": NO_CHARTER,
    "charter_unreadable": CHARTER_UNREADABLE,
    "no_catalog": NO_CATALOG,
    "catalog_unreadable": CATALOG_UNREADABLE,
    "not_listed": NOT_LISTED,
}


def vault_state(row: dict[str, Any]) -> VaultState:
    """A knowledge vault's row: ``managed`` and, on its own, ``managed_reason``."""
    managed = str(_field(row, "managed"))
    reason = row.get("managed_reason")
    return VaultState(managed, _STATES.get(managed, managed), _REASONS.get(reason, reason))


def knowledge_rows(overview: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The overview's rows of knowledge vaults, by name: never the catalog's."""
    return {
        row["name"]: row for row in _field(overview, "vaults") if row.get("managed") != "catalog"
    }


@dataclass(frozen=True)
class CatalogRow:
    name: str
    state: str | None  # CURRENT, STALE, CHANGED_BY_HAND; None for a hole
    built_at: str | None
    built_commit: str | None
    vaults_listed: int | None
    has_topics: bool
    has_attention: bool
    hole_reason: str | None
    row: dict[str, Any]


_CATALOG_STATES = {"current": CURRENT, "stale": STALE, "changed_by_hand": CHANGED_BY_HAND}


def catalog_row(overview: dict[str, Any]) -> CatalogRow:
    """The overview's row whose ``managed`` is ``catalog``; an overview with none fails the
    scenario saying so."""
    rows = [row for row in _field(overview, "vaults") if row.get("managed") == "catalog"]
    assert rows, f"the overview lists no row for the catalog: {overview}"
    (row,) = rows
    hole = row.get("status") == "unavailable"
    state = row.get("catalog_state")
    return CatalogRow(
        name=row["name"],
        state=None if hole else _CATALOG_STATES.get(state, state),
        built_at=row.get("built_at"),
        built_commit=row.get("built_commit"),
        vaults_listed=row.get("vaults_listed"),
        has_topics="topics" in row,
        has_attention="attention" in row,
        hole_reason=row.get("reason") if hole else None,
        row=row,
    )
