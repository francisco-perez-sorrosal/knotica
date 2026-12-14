"""The text of a canary act: its tables, as the interface design sketches them.

Layouts only, called by :mod:`knotica.evals.canary.output` and nothing else: a header, label
rows whose values start at column 21, blank lines, the next step. A person compares two runs
by eye, so widths, decimals and the order of lines are fixed here once. The values taken hold
identifiers, numbers and closed sets, never a record's or a candidate's text (``output`` holds
them to that), so what is printed can only name ids, counts, paths, commits and reasons. Their
types are imported for the checker alone: ``output`` imports this module.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from decimal import Decimal
from typing import TYPE_CHECKING

from knotica.evals.canary.seal import (
    CandidateId,
    CommitSha,
    DocumentKey,
    Digest,
    DropReason,
    Flag,
    StoppedBy,
)
from knotica.evals.canary.summary import Coverage, GenerationSummary, PrincipalRef, StoredBy

if TYPE_CHECKING:
    from knotica.evals.canary import output

# --- Layout ------------------------------------------------------------------------

_INDENT = "  "
#: A row's label is padded to this width, so every value starts at column 21.
_LABEL_WIDTH = 19
_CONTINUATION = " " * (len(_INDENT) + _LABEL_WIDTH)
#: A count that has a second column after it takes this much room, so the column holds
#: whether the count has two digits or three.
_COUNT_WIDTH = 6
_WRAP_WIDTH = 88
_SHORT_COMMIT = 8
_SHORT_ID_HEAD = len("canary-") + 4
_SHORT_ID_TAIL = 2
_MAX_IDS_SHOWN = 3
_FLAG_NAME_WIDTH = 19
_FLAG_COUNT_WIDTH = 2
_COVERAGE_MIN_DOCUMENT_WIDTH = 16
#: Decimals of an amount a preview asks for, rounded up so that it confirms as printed.
_CONFIRMABLE_DECIMALS = 6
#: A candidate costs a generator call, a criteria review and an overlap review at most.
_CALLS_PER_CANDIDATE = 3
_GENERATION_COMMAND = "knotica eval --canary --bootstrap"
_FREEZE_COMMAND = "knotica freeze --canary"
#: The command a person types; the header drops ``improve``, as the generation's does.
_FREEZE_COMMAND_LINE = "knotica improve freeze --canary"
_NOISE_REPEATS = 5
_ELLIPSIS = "…"
_NEXT = f"{_INDENT}Next: "


def row(label: str, value: str) -> str:
    """One label/value row."""
    return f"{_INDENT}{label:<{_LABEL_WIDTH}}{value}"


def continued(value: str) -> str:
    """A further line of the row above, its value under that row's value."""
    return _CONTINUATION + value


def git_ref(commit: CommitSha) -> str:
    """The full commit as the reports spell a corpus: ``git:<sha>``."""
    return f"git:{commit}"


def git_short(commit: CommitSha) -> str:
    return f"git:{commit[:_SHORT_COMMIT]}"


def plural(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def principal_text(ref: PrincipalRef) -> str:
    return ref.kind if ref.id is None else f"{ref.kind}:{ref.id}"


def short_id(candidate: CandidateId) -> str:
    """``canary-`` and the first four and last two hex digits: the table's shortening, never accepted by ``--drop``."""
    return f"{candidate[:_SHORT_ID_HEAD]}{_ELLIPSIS}{candidate[-_SHORT_ID_TAIL:]}"


def confirmable_usd(estimated_usd: float) -> str:
    """The estimate rounded up to six decimals, so that typing it back is never refused."""
    scale = 10**_CONFIRMABLE_DECIMALS
    units = math.ceil(estimated_usd * scale)
    while float(f"{units / scale:.{_CONFIRMABLE_DECIMALS}f}") < estimated_usd:
        units += 1
    return f"{units / scale:.{_CONFIRMABLE_DECIMALS}f}"


def typed_usd(amount: float) -> str:
    """An amount as a person types it: the shortest spelling that reads back, no ``.0``."""
    return format(Decimal(repr(amount)), "f").removesuffix(".0")


def _money(amount: float) -> str:
    """An amount with at least two decimals, and more only when the amount has them."""
    text = typed_usd(amount)
    whole, _, decimals = text.partition(".")
    return f"{whole}.{decimals:0<2}"


# --- Generation's preview --------------------------------------------------------------


def generation_preview(preview: output.GenerationPreview) -> str:
    amount = confirmable_usd(preview.estimate.usd)
    ceilings = preview.ceilings
    review = max(ceilings.criteria_review, ceilings.overlap_review)
    named = "--ref" if preview.ref_named else "the vault's head"
    seed = (
        "drawn at random when it runs"
        if preview.seed_drawn
        else "passed with --seed (it chooses which records are examined)"
    )
    models = preview.models
    lines = [
        f"{_GENERATION_COMMAND}    topic: {preview.topic}    (preview)",
        "",
        row("drawn from", f"{git_short(preview.corpus_ref)}  ({named})"),
        row(
            "size",
            f"{preview.size}    stops once {preview.target} are accepted "
            "(the size and a quarter, rounded up)",
        ),
        row("seed", seed),
        row("left out", _left_out_documents(preview.excluded_documents)),
        row(
            "eligible",
            f"{plural(preview.eligible_records, 'record')} "
            f"in {plural(preview.eligible_documents, 'document')}",
        ),
        row(
            "models",
            f"generator {models.generator} · reviewer {models.reviewer} (the judge's)",
        ),
        row(
            "per call",
            f"at most {ceilings.generator} output tokens to write, {review} to review; "
            "input bounded by its prompt",
        ),
        row(
            "estimated cost",
            f"${amount}    (basis: {preview.estimate.basis}: "
            f"{preview.estimate.candidates_priced} candidates, "
            f"{_CALLS_PER_CANDIDATE} calls each, at their ceilings)",
        ),
        "",
        f"{_INDENT}Preview only: no model was called and nothing was written.",
        f"{_INDENT}To run it, repeat the command with --confirm-usd {amount} (or more).",
        f"{_INDENT}It writes two local files in the topic's canary folder, commits nothing and",
        f"{_INDENT}never spends past the amount you confirm.",
    ]
    return "\n".join(lines)


def _left_out_documents(documents: Sequence[DocumentKey]) -> str:
    if not documents:
        return "no document"
    return f"{plural(len(documents), 'document')}: {', '.join(documents)}"


# --- Generation's run --------------------------------------------------------------------


def generation_run(done: output.GenerationDone) -> str:
    summary = done.summary
    lines = [
        f"{_GENERATION_COMMAND}    topic: {done.topic}",
        "",
        *head_rows(summary, done.confirmed_usd),
        "",
        *body_rows(summary),
        "",
        digest_row(summary),
        "",
        f"{_NEXT}spot-check  {done.sheet}",
        f"{' ' * len(_NEXT)}then preview what you would sign:  "
        f"knotica improve freeze --canary --topic {done.topic}",
    ]
    return "\n".join(lines)


def head_rows(summary: GenerationSummary, confirmed_usd: float | None) -> list[str]:
    models = summary.models
    seed_how = "drawn" if summary.seed_drawn else "passed"
    of_amount = "" if confirmed_usd is None else f" of ${_money(confirmed_usd)}"
    stopped = (
        f"{summary.stopped_by}: {summary.accepted} accepted    "
        f"spent ${summary.spent_usd:.4f}{of_amount}"
    )
    rows = [
        row("drawn from", git_short(summary.corpus_ref)),
        row("run by", principal_text(summary.principal)),
        row("seed", f"{summary.seed}  ({seed_how})"),
        row("models", f"generator {models.generator} · reviewer {models.reviewer}"),
        row("stopped by", stopped),
    ]
    if summary.stopped_by is not StoppedBy.TARGET and summary.accepted >= summary.size:
        rows.append(
            continued(
                f"{summary.accepted} accepted, at least the size: "
                f"the freeze can still take {summary.size}."
            )
        )
    return rows


def body_rows(summary: GenerationSummary) -> list[str]:
    """The counts, the flags and the coverage: what the freeze's preview shows again."""
    return [
        row("candidates", str(summary.candidates)),
        row("accepted", f"{summary.accepted:<{_COUNT_WIDTH}}{_accepted_words(summary)}"),
        *_dropped_rows(summary),
        row("scrubbed", str(summary.scrubbed)),
        "",
        *_flag_rows(summary),
        "",
        *_coverage_rows(summary.coverage),
        row("left out", _left_out(summary)),
    ]


def digest_row(summary: GenerationSummary) -> str:
    return row("digest", f"sha256:{summary.digest}  (changes with --drop)")


def _accepted_words(summary: GenerationSummary) -> str:
    if summary.accepted < summary.size:
        return f"fewer than the size {summary.size}"
    return (
        f"the first {summary.size} in the selection order are the set; "
        f"{summary.accepted - summary.size} are spares"
    )


def _dropped_rows(summary: GenerationSummary) -> list[str]:
    """Reasons by count, the most first, ties in the reasons' own order; wrapped under the first."""
    counts = [(reason, summary.by_reason[reason]) for reason in DropReason]
    by_count = sorted(counts, key=lambda pair: -pair[1])
    lines = _wrapped([f"{reason} {count}" for reason, count in by_count], " · ")
    first, *rest = lines
    prefix = f"{summary.dropped:<{_COUNT_WIDTH}}"
    return [
        row("dropped", prefix + first),
        *(continued(" " * _COUNT_WIDTH + line) for line in rest),
    ]


def _wrapped(items: Sequence[str], separator: str) -> list[str]:
    room = _WRAP_WIDTH - len(_CONTINUATION) - _COUNT_WIDTH
    lines: list[str] = []
    for item in items:
        if lines and len(lines[-1]) + len(separator) + len(item) <= room:
            lines[-1] += separator + item
        else:
            lines.append(item)
    return lines


def _flag_rows(summary: GenerationSummary) -> list[str]:
    rows = [_flag_row(flag, summary.flags[flag]) for flag in Flag]
    first, *rest = rows
    return [row("flags", first), *(continued(line) for line in rest)]


def _flag_row(flag: Flag, ids: Sequence[CandidateId]) -> str:
    text = f"{flag:<{_FLAG_NAME_WIDTH}}{len(ids):>{_FLAG_COUNT_WIDTH}}"
    shown = [short_id(candidate) for candidate in ids[:_MAX_IDS_SHOWN]]
    if len(ids) > _MAX_IDS_SHOWN:
        shown.append(f"{_ELLIPSIS}({len(ids) - _MAX_IDS_SHOWN} more in the sheet)")
    return f"{text}   {' '.join(shown)}".rstrip()


def _coverage_rows(coverage: Mapping[DocumentKey, Coverage]) -> list[str]:
    documents = list(coverage.items())
    width = max([_COVERAGE_MIN_DOCUMENT_WIDTH, *(len(key) + 2 for key, _ in documents)])
    head = f"{'document':<{width}}{'eligible':>8}  {'candidates':>10}  {'accepted':>8}  {'in set':>6}   stored by"
    rows = [row("coverage", head)]
    for key, entry in documents:
        numbers = (
            f"{key:<{width}}{entry.eligible:>8}  {entry.candidates:>10}  "
            f"{entry.accepted:>8}  {entry.in_set:>6}   "
        )
        first, *rest = _stored_by_text(entry.stored_by)
        rows.append(continued(numbers + first))
        rows.extend(continued(" " * len(numbers) + text) for text in rest)
    return rows


def _stored_by_text(stored: Iterable[StoredBy]) -> list[str]:
    texts = [
        f"{principal_text(entry.principal)} {entry.date.isoformat()} ×{entry.records}"
        for entry in stored
    ]
    return texts or ["unknown"]


def _left_out(summary: GenerationSummary) -> str:
    held = summary.excluded_in_force
    in_force = (
        "no record of the canary in force"
        if held is None
        else f"{plural(held.records, 'record')} of the canary in force"
    )
    return f"{_left_out_documents(summary.excluded_documents)} · {in_force}"


# --- The freeze ----------------------------------------------------------------------------


def freeze_preview(preview: output.FreezePreview) -> str:
    """The summary a person signs, the digest of what would be stored, and the command that freezes it."""
    summary = preview.summary
    return "\n".join(
        [
            f"{_FREEZE_COMMAND}    topic: {preview.topic}    (preview)",
            "",
            *head_rows(summary, None),
            "",
            *body_rows(summary),
            "",
            row(
                "would-be set",
                f"{min(summary.size, summary.accepted)} of {summary.accepted} accepted, "
                f"in the selection order; {summary.by_reason[DropReason.PERSON]} dropped by you (person)",
            ),
            row("digest", f"sha256:{summary.digest}  (all 64 digits, unbroken)"),
            continued("the sha256 the frozen set's manifest will carry"),
            "",
            f"{_INDENT}Preview only: nothing was written.",
            f"{_INDENT}To freeze exactly this set:",
            f"{_INDENT * 2}{freeze_command(preview)}",
        ]
    )


def freeze_command(preview: output.FreezePreview) -> str:
    """The one line that freezes exactly what the preview shows: the whole digest, every ``--drop`` id as given."""
    drops = "".join(f" --drop {drop}" for drop in preview.drops)
    confirm = f"--confirm-digest {preview.summary.digest}"
    return f"{_FREEZE_COMMAND_LINE} --topic {preview.topic} {confirm}{drops}"


def freeze_run(done: output.Frozen) -> str:
    frozen = f"{plural(done.n_frozen, 'question')}    commit {done.commit[:_SHORT_COMMIT]} (canary-freeze)"
    repeat = f"knotica improve eval --canary --repeats {_NOISE_REPEATS} --topic {done.topic}"
    return "\n".join(
        [
            f"{_FREEZE_COMMAND}    topic: {done.topic}",
            "",
            row("frozen", frozen),
            row("sha256", done.manifest.sha256),
            *_replaced_rows(done.replaced_sha256),
            _local_files_row(done.removed),
            "",
            f"{_NEXT}measure the canary's noise where the main baseline was taken:",
            f"{' ' * len(_NEXT)}{repeat}   (previews first)",
        ]
    )


def freeze_rerun(done: output.FreezeFinished) -> str:
    """A rerun after a stop between the commit and the removal: nothing committed, the local files gone."""
    already = f"already: the canary in force is sha256 {done.manifest.sha256}; nothing committed"
    return "\n".join(
        [
            f"{_FREEZE_COMMAND}    topic: {done.topic}",
            "",
            row("frozen", already),
            _local_files_row(done.removed),
        ]
    )


def _replaced_rows(old: Digest | None) -> list[str]:
    if old is None:
        return [row("replaced", "nothing")]
    return [
        row("replaced", f"the canary sha256 {old}: its band now reads stale (canary-set),"),
        continued("its alarm starts afresh, and its readings stay in the vault"),
    ]


def _local_files_row(removed: Sequence[str]) -> str:
    return row("local files", f"removed: {', '.join(removed) or 'nothing'}")
