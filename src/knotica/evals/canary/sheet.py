"""The review sheet: what a person reads before signing a canary set.

``canary.review.md`` is plain Markdown, a pure function of the staging file and the summary
computed from it: values in, text out. It reads no vault and writes no file; the staging
module writes it, once, beside the staging file, and the freeze removes it. Its five
sections follow the person's questions in the order they are worth asking: what would I
sign, which documents do the questions come from, which candidates do I open first, the
candidates by document, and what was dropped before review (with how many replies left no
candidate at all). Section 2 comes before any candidate's text, since distrusting a document
should change what is generated.

A candidate's text is shown on the one line of its label, with every run of whitespace a
single space, so a heading mark, a table bar, a fence or a list mark in it sits mid-line and
is never read as structure; the characters that begin an inline construct (a link, an
autolink, a code span, a table cell) are backslash-escaped, so what the reader sees is the
text as given. The source record is never inlined: its path is.
"""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from knotica.core.vault_layout import SOURCES_DIR
from knotica.evals.canary.output import VaultRef, falls_short
from knotica.evals.canary.seal import DocumentKey, DropReason, Flag, with_vault
from knotica.evals.canary.select import document_key_of
from knotica.evals.canary.signing import outcome_of
from knotica.evals.canary.staging import Accepted, Candidate, Dropped, StagingFile, Unrowed
from knotica.evals.canary.summary import Coverage, GenerationSummary, PrincipalRef, StoredBy

__all__ = ["render_sheet"]

_MACHINE_KINDS = ("agent", "gate", "policy")
_NOT_RECORDED = "not recorded"
_NO_FLAG = "(no flag)"
_NOTHING_TO_OPEN = (
    "No candidate was flagged and every document was stored by a person or reads unknown."
)
_UNREVIEWED_WORDS = "the run stopped before this candidate's review finished"
_INLINE_MARKUP = re.compile(r"[\\`\[\]<|]")
_FREEZE_COMMAND = "knotica improve freeze --canary"


# --- The place of each candidate ----------------------------------------------------------


@dataclass(frozen=True)
class _InSet:
    """A place in the would-be set, counted from 1 in the selection order."""

    place: int


@dataclass(frozen=True)
class _Spare:
    """The n-th accepted candidate past the size: it moves into the set when a member is dropped."""

    place: int


_Status = _InSet | _Spare | Dropped


@dataclass(frozen=True)
class _Entry:
    candidate: Candidate
    document: DocumentKey
    status: _Status


def _entries(staging: StagingFile) -> tuple[_Entry, ...]:
    """Each candidate with its place: the would-be set and its spares are signing's, in the file's order."""
    outcome = outcome_of(staging, ())
    in_set = {c.candidate_id: _InSet(n) for n, c in enumerate(outcome.members, start=1)}
    spare = {c.candidate_id: _Spare(n) for n, c in enumerate(outcome.spares, start=1)}
    entries: list[_Entry] = []
    for candidate in staging.candidates:
        key, verdict = candidate.candidate_id, candidate.verdict
        status: _Status = verdict if isinstance(verdict, Dropped) else in_set.get(key) or spare[key]
        entries.append(_Entry(candidate, document_key_of(candidate.citation_key), status))
    return tuple(entries)


def _status_words(status: _Status) -> str:
    match status:
        case _InSet(place=place):
            return f"in set #{place}"
        case _Spare(place=place):
            return f"spare {place}"
        case Dropped(reason=reason):
            return f"dropped: {reason}"


# --- The sheet ----------------------------------------------------------------------------


def render_sheet(
    staging: StagingFile,
    summary: GenerationSummary,
    *,
    topic: str,
    generated_on: date,
    confirmed_usd: float,
    vault: VaultRef | None = None,
) -> str:
    """The sheet's text for a generation: five sections, one fact per line, every id in full.

    ``topic`` names the title, the commands and each record's path; ``generated_on`` and
    ``confirmed_usd`` are what the staging file does not hold. A candidate whose document
    the summary does not cover is refused: the summary is the one computed from this file.
    ``vault`` only changes how the two freeze commands are spelled: it is no part of the summary
    or the staging file, so a digest is the same with and without it.
    """
    entries = _entries(staging)
    _require_coverage(entries, summary)
    sections = [
        _title(topic),
        _signing(staging, summary, _freeze_command(topic, vault), generated_on, confirmed_usd),
        _sources(summary),
        _open_first(entries, summary),
        _by_document(entries, summary, topic),
        _dropped_before_review(entries, staging.unrowed),
    ]
    return "\n\n".join("\n".join(section) for section in sections) + "\n"


def _freeze_command(topic: str, vault: VaultRef | None) -> str:
    return with_vault(f"{_FREEZE_COMMAND} --topic {topic}", vault)


def _require_coverage(entries: tuple[_Entry, ...], summary: GenerationSummary) -> None:
    missing = sorted({entry.document for entry in entries} - set(summary.coverage))
    if missing:
        raise ValueError(f"the summary does not cover the documents: {', '.join(missing)}")


def _title(topic: str) -> list[str]:
    return [
        f"# Canary review — {_text(topic)}",
        "",
        "> Local and uncommitted: ignored by git, never committed by knotica, removed by the freeze.",
        "> It holds the exam's questions and answers. Keep it out of every agent session: do not paste it,",
        "> attach it, or open it where an agent can read your screen or files.",
    ]


# --- 1. What you would sign ----------------------------------------------------------------


def _signing(
    staging: StagingFile,
    summary: GenerationSummary,
    command: str,
    generated_on: date,
    confirmed_usd: float,
) -> list[str]:
    seed_how = "drawn" if summary.seed_drawn else "passed"
    spent = f"spent ${summary.spent_usd:.4f} of {_usd(confirmed_usd)} confirmed"
    return [
        "## 1. What you would sign",
        "",
        f"- Would-be set: {_set_words(summary)}",
        *_how_to_freeze(summary, command),
        f"- Drawn from `git:{summary.corpus_ref}` · seed `{summary.seed}` ({seed_how}) · "
        f"generated by {_code(_principal_text(staging.principal))} on "
        f"{generated_on.isoformat()} (UTC)",
        f"- {_models_words(summary)} · stopped by {summary.stopped_by} · {spent}",
        f"- Scrubbed by the writer: {summary.scrubbed}",
    ]


def _how_to_freeze(summary: GenerationSummary, command: str) -> list[str]:
    """The command that freezes the set, or what to do when the freeze is certain to refuse it."""
    if falls_short(summary.accepted, summary.size):
        return ["- The freeze refuses a short set: generate again, or with a smaller --size."]
    return [
        f"- Digest with no drops: `sha256:{summary.digest}`",
        "- With drops, preview again and confirm the digest that preview prints:",
        f"  `{command} --drop <id> …`",
        "- To freeze with no drops:",
        f"  `{command} --confirm-digest {summary.digest}`",
    ]


def _set_words(summary: GenerationSummary) -> str:
    if falls_short(summary.accepted, summary.size):
        return (
            f"all {summary.accepted} accepted candidates, short of the size {summary.size} "
            "(the freeze refuses a short set)."
        )
    spares = summary.accepted - summary.size
    return (
        f"the first {summary.size} accepted candidates in the selection order, "
        f"of {summary.accepted} accepted ({spares} {'spare' if spares == 1 else 'spares'})."
    )


def _models_words(summary: GenerationSummary) -> str:
    generator, reviewer = summary.models.generator, summary.models.reviewer
    if generator == reviewer:
        return f"Generator and reviewer: {_code(generator)}"
    return f"Generator {_code(generator)} · reviewer {_code(reviewer)}"


def _usd(amount: float) -> str:
    """An amount with at least two decimals, and more only when it has them."""
    whole, _, decimals = format(Decimal(repr(amount)), "f").removesuffix(".0").partition(".")
    return f"${whole}.{decimals:0<2}"


# --- 2. Where the questions come from -----------------------------------------------------------


def _sources(summary: GenerationSummary) -> list[str]:
    in_force = summary.excluded_in_force
    forced = "none" if in_force is None else f"{in_force.records} (sha256:{in_force.sha256})"
    return [
        "## 2. Where the questions come from",
        "",
        "Check this before reading any candidate. A document you do not trust is left out with",
        "`--exclude-document <key>` and a new generation; dropping its candidates one by one keeps the rest of it.",
        "",
        "| document | eligible | candidates | accepted | in set | stored by (principal · date · records) |",
        "|---|---|---|---|---|---|",
        *(_coverage_row(document, held) for document, held in summary.coverage.items()),
        "",
        f"Left out: {_left_out_words(summary)}. Records of the canary in force left out: {forced}.",
        "",
        "Dates: `generated on` above is UTC; each `stored by` date is the day of the storing commit, "
        "in its author's own time zone.",
    ]


def _coverage_row(document: DocumentKey, held: Coverage) -> str:
    counts = f"{held.eligible} | {held.candidates} | {held.accepted} | {held.in_set}"
    return f"| {_text(document)} | {counts} | {_stored_cell(held)} |"


def _stored_cell(held: Coverage) -> str:
    """Each storing commit's principal, day and records; one that is not a person is set in bold."""
    if not held.stored_by:
        return _NOT_RECORDED
    return "; ".join(_stored_entry(stored) for stored in held.stored_by)


def _stored_entry(stored: StoredBy) -> str:
    text = _text(f"{_principal_text(stored.principal)} · {stored.date} · {stored.records}")
    return f"**{text}**" if _is_machine(stored.principal) else text


def _left_out_words(summary: GenerationSummary) -> str:
    left = summary.excluded_documents
    if not left:
        return "no document"
    noun = "document" if len(left) == 1 else "documents"
    return f"{len(left)} {noun}: {', '.join(_text(key) for key in left)}"


# --- 3. Open these first --------------------------------------------------------------------


def _open_first(entries: tuple[_Entry, ...], summary: GenerationSummary) -> list[str]:
    rows = [row for entry in entries if (row := _open_row(entry, summary.coverage[entry.document]))]
    head = [
        "## 3. Open these first",
        "",
        "Candidates in the would-be set or among the spares that a check flagged, then the set's members a",
        "document stored by a non-person contributes. Search an id to reach its entry in section 4.",
        "",
    ]
    if not rows:
        return [*head, _NOTHING_TO_OPEN]
    return [*head, "| id | status | flags | document |", "|---|---|---|---|", *rows]


def _open_row(entry: _Entry, held: Coverage) -> str | None:
    """The row of a candidate that earns a look, in rank order; ``None`` for one that does not."""
    if isinstance(entry.status, Dropped):
        return None
    machines = _machines(held) if isinstance(entry.status, _InSet) else []
    if not entry.candidate.flags and not machines:
        return None
    reason = _flag_words(entry.candidate.flags) or _NO_FLAG
    if machines:
        reason += f" stored by {', '.join(_text(machine) for machine in machines)}"
    return (
        f"| {entry.candidate.candidate_id} | {_status_words(entry.status)} | {reason} "
        f"| {_text(entry.document)} |"
    )


def _machines(held: Coverage) -> list[str]:
    """The principals that are not a person among a document's storing commits, each once."""
    machines = (_principal_text(s.principal) for s in held.stored_by if _is_machine(s.principal))
    return list(dict.fromkeys(machines))


# --- 4. Candidates by document ---------------------------------------------------------------


def _by_document(entries: tuple[_Entry, ...], summary: GenerationSummary, topic: str) -> list[str]:
    shown = [entry for entry in entries if entry.status != Dropped(DropReason.EQUAL_TEXT)]
    documents = list(dict.fromkeys(entry.document for entry in shown))
    lines = [
        "## 4. Candidates by document",
        "",
        "Documents in the order they were first drawn; within a document, records in their rank.",
        "Status is `in set #n` (its place in the would-be set), `spare n` (it moves into the set,",
        "in this order, when a member is dropped) or `dropped: <reason>`.",
        "",
        "Each text is shown flattened onto one line: its line breaks show as spaces, and a backslash",
        "before ` [ ] < | or \\ is this sheet's, not the text's. The exact text, line breaks included,",
        "is in the staging file that lies beside this sheet.",
    ]
    for document in documents:
        lines += ["", _document_heading(document, summary.coverage[document]), ""]
        group = [entry for entry in shown if entry.document == document]
        lines += _joined_by_blank([_entry_lines(entry, topic) for entry in group])
    return lines


def _document_heading(document: DocumentKey, held: Coverage) -> str:
    stored = "; ".join(_text(f"{_principal_text(s.principal)} · {s.date}") for s in held.stored_by)
    return f"### {_text(document)}  ·  {held.eligible} eligible  ·  stored by {stored or _NOT_RECORDED}"


def _entry_lines(entry: _Entry, topic: str) -> list[str]:
    candidate = entry.candidate
    flags = _flag_words(candidate.flags)
    flagged = f"  ·  flags: {flags}" if flags else ""
    path = f"{SOURCES_DIR}/{topic}/{candidate.citation_key}.md"
    return [
        f"#### {candidate.candidate_id}  ·  {_status_words(entry.status)}{flagged}",
        f"- Record: {_code(candidate.citation_key)} → {_code(path)}",
        f"- Reviewer: {_verdict_words(candidate)}",
        "",
        f"**Question.** {_text(candidate.question)}",
        "",
        f"**Answer.** {_text(candidate.reference_answer)}",
        "",
        f"**Support.** > {_text(candidate.support)}",
    ]


def _verdict_words(candidate: Candidate) -> str:
    match candidate.verdict:
        case Accepted():
            return "accept"
        case Dropped(reason=DropReason.UNREVIEWED as reason):
            return f"drop, {reason} ({_UNREVIEWED_WORDS})"
        case Dropped(reason=DropReason.UNPARSEABLE as reason):
            return f"reply outside the format (dropped: {reason})"
        case Dropped(reason=reason):
            return f"drop, {reason}"


def _joined_by_blank(blocks: list[list[str]]) -> list[str]:
    lines: list[str] = []
    for block in blocks:
        lines += [*([""] if lines else []), *block]
    return lines


# --- 5. Dropped before review -----------------------------------------------------------------


def _dropped_before_review(entries: tuple[_Entry, ...], unrowed: Unrowed) -> list[str]:
    equal = [entry for entry in entries if entry.status == Dropped(DropReason.EQUAL_TEXT)]
    head = ["## 5. Dropped before review", ""]
    if not equal:
        return [*head, "No candidate was dropped before review.", "", _no_candidate_words(unrowed)]
    return [
        *head,
        "Their text equals a question of another set, and nothing is gained by repeating it.",
        "",
        "| id | reason | document |",
        "|---|---|---|",
        *(
            f"| {entry.candidate.candidate_id} | {DropReason.EQUAL_TEXT} | {_text(entry.document)} |"
            for entry in equal
        ),
        "",
        _no_candidate_words(unrowed),
    ]


def _no_candidate_words(unrowed: Unrowed) -> str:
    """How many replies were paid for and left no candidate to show, by why; their text is kept nowhere."""
    if not unrowed.total:
        return "Every reply the generator was paid for is a candidate above."
    return (
        f"Replies that left no candidate: {unrowed.total} "
        f"({DropReason.UNPARSEABLE} {unrowed.unparseable}, "
        f"{DropReason.EQUAL_TEXT} {unrowed.equal_text}). "
        "They were paid for and are counted in the summary; no text of them is kept."
    )


# --- Words and escapes ----------------------------------------------------------------------------


def _flag_words(flags: frozenset[Flag]) -> str:
    return ", ".join(flag for flag in Flag if flag in flags)


def _principal_text(ref: PrincipalRef) -> str:
    return ref.kind if ref.id is None else f"{ref.kind}:{ref.id}"


def _is_machine(ref: PrincipalRef) -> bool:
    return ref.kind in _MACHINE_KINDS


def _flat(value: str) -> str:
    """The value on one line: every run of whitespace, Unicode line breaks included, one space."""
    return " ".join(value.split())


def _text(value: str) -> str:
    """Prose from outside the sheet: one line, with what starts an inline construct escaped."""
    return _INLINE_MARKUP.sub(r"\\\g<0>", _flat(value))


def _code(value: str) -> str:
    return f"`{_flat(value)}`"
