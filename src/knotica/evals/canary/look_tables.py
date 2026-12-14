"""The text of a canary look and a canary measurement: its tables, as the interface design sketches them.

Layouts only, called by :mod:`knotica.evals.canary.output` through :func:`look_printed`: the
house's header, label rows whose values start at column 21, blank lines, the next step. A
person compares two runs by eye, so widths and decimals are fixed here once, in
:mod:`knotica.evals.canary.tables`' vocabulary. A look prints aggregates and no
per-question row; an unscored one prints no score of any kind (its values hold none).
"""

import json
import textwrap

from knotica.core.comparison import Verdict
from knotica.core.records.canary import (
    AlarmDecision,
    Decided,
    DecidedState,
    LookOutcome,
    LookReason,
    Unarmed,
)
from knotica.evals.canary.alarm_tables import VaultRef, alarm_words
from knotica.evals.canary.look_output import (
    CanaryBandView,
    CeilingKind,
    CeilingMet,
    LookCommitWhy,
    LookOutput,
    LookPreview,
    LookRecorded,
    MeasurementCommitWhy,
    MeasurementPreview,
    MeasurementRecorded,
    document,
)
from knotica.evals.canary.tables import (
    INDENT,
    NEXT,
    confirmable_usd,
    continued,
    git_short,
    money,
    plural,
    row,
)

_LOOK_COMMAND = "knotica eval --canary"
_MEASUREMENT_COMMAND = "knotica eval --canary --repeats"
_DIGEST_SHOWN = 8
_SHORT_REF = 8
_ELLIPSIS = "…"
_SEPARATOR = " · "
_NO_BAND = "(no canary band in use)"
_STALE_BAND = "(no canary band in use: the adopted band is stale)"
#: What a look without a band in use can and cannot do: it records a scalar and decides nothing.
_CANNOT_FIRE = (
    "this look cannot fire or clear the alarm, though it still records a scalar; to arm "
    "the alarm, measure first with --repeats and put the band into use"
)
_PREVIEW_ONLY = f"{INDENT}Preview only: no model was called and nothing was written."
_AT_THIS_SET = "at this canary set"
#: A row's value is wrapped to the width the house's rows wrap at, under the label's column.
_VALUE_WIDTH = 88 - len(row("", ""))

_LOOK_COMMIT_WHY: dict[LookCommitWhy, str] = {
    "main-reading": "the newest main reading's",
    "ref": "--ref",
    "head": "the vault's head: no main reading yet",
}
_MEASUREMENT_COMMIT_WHY: dict[MeasurementCommitWhy, str] = {
    "main-baseline": "the main baseline's commit",
    "ref": "--ref",
    "main-reading": "the newest main reading's: the main baseline records no commit",
    "head": "the vault's head",
}
_UNPAIRED = (
    "none: no main reading at this commit on the current instrument "
    "(the look cannot fire or clear the alarm)"
)
_UNSCORED: dict[LookOutcome, str] = {
    LookOutcome.CEILING: "a per-run limit was reached; no score is recorded",
    LookOutcome.FAILED: "a request failed or a question could not be graded; no score is recorded",
    LookOutcome.INTERRUPTED: "the run was interrupted; no score is recorded",
}
#: Why a look's alarm was not armed, in the words the reports use for the topic's alarm.
_UNARMED_WORDS: dict[LookReason, str] = {
    LookReason.NO_BAND: "no canary band is in use. A person measures the canary's noise and "
    "puts its band into use.",
    LookReason.BAND_STALE: "the canary's band was measured on another canary set, or its "
    "baseline on another instrument, so it is not applied.",
    LookReason.READING_MISMATCH: "the newest look ran on another instrument or canary set than "
    "the canary's baseline.",
    LookReason.UNPAIRED: "the newest look's commit has no main reading on the same instrument "
    "to pair it with.",
    LookReason.MAIN_NO_BASELINE: "the topic has no main baseline.",
    LookReason.MAIN_BASELINE_MISMATCH: "the main baseline was taken on another instrument or "
    "golden set than the paired main reading.",
    LookReason.MAIN_BASELINE_COMMIT: "the canary's baseline and the main baseline were taken at "
    "different commits. A person measures the canary at the main baseline's commit and puts "
    "its band into use again.",
    LookReason.MAIN_NO_BASELINE_QUALITY: "the main baseline's answer quality cannot be derived "
    "from the stored records.",
    LookReason.MAIN_NO_BAND: "the main band is not in use.",
}


def unawaited_note(count: int) -> str:
    """Said once on standard error when the wait for the calls in flight ran out: a count, never a text."""
    return (
        f"{count} request(s) were still in flight when the wait for them ended; "
        "their cost, if any, is not in the record."
    )


def look_printed(value: LookOutput, as_json: bool) -> tuple[str, str]:
    """What a look or a measurement prints: its table or its JSON object, and what goes to standard error."""
    data = json.dumps(document(value), ensure_ascii=False, indent=2) if as_json else _table(value)
    return data, _stopped(value)


def _table(value: LookOutput) -> str:
    match value:
        case LookPreview():
            return look_preview(value)
        case LookRecorded():
            return look_run(value)
        case MeasurementPreview():
            return measurement_preview(value)
        case MeasurementRecorded():
            return measurement_run(value)


def _stopped(value: LookOutput) -> str:
    """The reason a run ended short, which standard error carries; empty for a run that did not."""
    match value:
        case LookRecorded(outcome=LookOutcome.SCORED) | LookPreview() | MeasurementPreview():
            return ""
        case LookRecorded(outcome=outcome):
            return f"Stopped: {outcome}"
        case MeasurementRecorded(stopped_reason=None):
            return ""
        case MeasurementRecorded(stopped_reason=reason):
            return f"Stopped: {reason}"


# --- The previews ---------------------------------------------------------------------------


def look_preview(preview: LookPreview) -> str:
    paired = _UNPAIRED if preview.paired is None else f"main generation {preview.paired}"
    digest = f"{preview.canary_sha[:_DIGEST_SHOWN]}{_ELLIPSIS}"
    lines = [
        f"{_LOOK_COMMAND}    topic: {preview.topic}    (preview)",
        "",
        *_vault_rows(preview.vault),
        row("canary", f"{plural(preview.questions, 'question')} · sha256 {digest}"),
        row("commit", f"{git_short(preview.commit)}  ({_LOOK_COMMIT_WHY[preview.why]})"),
        row("paired with", paired),
        *_wrapped_row("canary band", _band_state(preview.band)),
        row(
            "looks so far", _looks_so_far(preview.looks, f"this would be look {preview.looks + 1}")
        ),
        *_preview_rows(preview, "ceiling per run"),
        "",
        _PREVIEW_ONLY,
        *_to_run_it(preview),
        f"{INDENT}Every look is counted and recorded, whatever its outcome.",
    ]
    return "\n".join(lines)


def measurement_preview(preview: MeasurementPreview) -> str:
    why = _MEASUREMENT_COMMIT_WHY[preview.why]
    lines = [
        f"{_MEASUREMENT_COMMAND}    topic: {preview.topic}    (preview)",
        "",
        *_vault_rows(preview.vault),
        row("corpus", f"{git_short(preview.commit)}  ({why})"),
        row("questions", str(preview.questions)),
        row("repeats asked", str(preview.repeats_asked)),
        row(
            "looks so far",
            _looks_so_far(preview.looks, f"this run adds up to {preview.repeats_asked}"),
        ),
        *_preview_rows(preview, "ceiling per repeat"),
        "",
        _PREVIEW_ONLY,
        *_to_run_it(preview),
    ]
    return "\n".join(lines)


def _looks_so_far(looks: int, then: str) -> str:
    return f"{looks} {_AT_THIS_SET}; {then}"


def _vault_rows(vault: VaultRef | None) -> list[str]:
    """The vault the act reads and writes: these commands take no flag to change it."""
    if vault is None:
        return []
    return [
        row(
            "vault",
            f"{vault.name}  {vault.path}  (the configuration's default; no flag names another)",
        )
    ]


def _band_state(band: CanaryBandView | None) -> str:
    """The band a look would be decided under; with none, that the look cannot fire, and why take it."""
    if band is None:
        return f"{_NO_BAND[:-1]}: {_CANNOT_FIRE})"
    if band.stale is not None:
        return f"{_STALE_BAND[:-1]}; {_CANNOT_FIRE})"
    return f"± {band.spread:.4f} in use"


def _preview_rows(preview: LookPreview | MeasurementPreview, ceiling: str) -> list[str]:
    estimate = confirmable_usd(preview.estimated_usd)
    return [
        row("judge", preview.models.judge),
        row("worker", preview.models.worker),
        row(ceiling, f"${money(preview.max_usd)} and {preview.max_total_tokens} tokens"),
        row("estimated cost", f"${estimate}    (basis: {preview.estimate_basis})"),
    ]


def _to_run_it(preview: LookPreview | MeasurementPreview) -> list[str]:
    """The amount to confirm, and why it is more than the estimate when it is."""
    amount = confirmable_usd(preview.confirm_usd)
    lines = [f"{INDENT}To run it, repeat the command with --confirm-usd {amount} (or more)."]
    if preview.confirm_usd > preview.estimated_usd:
        lines.append(
            f"{INDENT}The amount leaves a quarter above the estimate, because the run stops at "
            "what you confirm."
        )
    return lines


# --- A look, after its record was committed ----------------------------------------------------


def look_run(look: LookRecorded) -> str:
    rows = [
        f"{_LOOK_COMMAND}    topic: {look.topic}",
        "",
        *_scored_rows(look),
        *_counted_rows(look),
        row("cost", f"${look.cost_usd:.4f}"),
        row("reading", look.record_path),
    ]
    if look.ceiling is not None:
        rows += [
            "",
            f"{NEXT}look again with a higher {look.ceiling.kind}; this look stays counted.",
        ]
    return "\n".join(rows)


def _scored_rows(look: LookRecorded) -> list[str]:
    """The score and what was decided about it; a look that was not scored says only why not."""
    if look.scalar is None or look.alarm is None:
        return [
            row("outcome", f"{look.outcome}: {_unscored_words(look)}"),
            *_alarm_rows(look, only_if_fired=True),
        ]
    first, *rest = _this_look(look.alarm)
    rows = [
        row("canary scalar", _scalar_line(look.scalar, look.band)),
        row("this look", first),
        *(continued(line) for line in rest),
        *_alarm_rows(look, only_if_fired=False),
    ]
    # A look that could not fire shows no figure of what it could catch.
    if look.detectable_loss_upper is not None and not isinstance(look.alarm, Unarmed):
        loss = look.detectable_loss_upper
        questions = look.detectable_loss_upper_questions
        rows.append(
            row(
                "detectable loss",
                f"{loss:.4f}, about {questions:.1f} questions (at the band's upper bound)",
            )
        )
    return rows


def _unscored_words(look: LookRecorded) -> str:
    """Why no score is recorded; a look that met a ceiling names the ceiling and what it cost.

    An amount stops a look from inside: no request starts once the bill reaches it, and those in
    flight finish, which is why the cost can stand past it. The token limit is only read once
    the look has ended.
    """
    if look.ceiling is None:
        return _UNSCORED[look.outcome]
    cost = f"the look cost ${look.cost_usd:.4f}"
    if look.ceiling.kind is CeilingKind.MAX_TOTAL_TOKENS:
        return f"{cost}, past {_limit(look.ceiling)} (found when it ended); no score is recorded"
    return (
        f"{cost}, reaching {_limit(look.ceiling)} (requests in flight finished); "
        "no score is recorded"
    )


def _limit(ceiling: CeilingMet) -> str:
    amount = (
        f"${ceiling.limit:.4f}"
        if ceiling.kind is not CeilingKind.MAX_TOTAL_TOKENS
        else f"{ceiling.limit:.0f}"
    )
    return f"{ceiling.kind} {amount}"


def _alarm_rows(look: LookRecorded, *, only_if_fired: bool) -> list[str]:
    """Where the alarm stands after this look, and what to do when it stands fired.

    A fired alarm that a look leaves standing is the one case a person acts on: whatever the
    look decided, another look at the same generation cannot clear it, so the row says what
    does. A look that was not scored says nothing of the alarm unless it is fired.
    """
    if look.standing is None:
        return []
    alarm = look.standing.alarm_now
    fired = alarm.state == "fired"
    if only_if_fired and not fired:
        return []
    rows = _wrapped_row("alarm now", alarm_words(alarm))
    return [*rows, *_wrapped_row("what to do", alarm.fix)] if alarm.fix else rows


def _wrapped_row(label: str, text: str) -> list[str]:
    first, *rest = textwrap.wrap(text, width=_VALUE_WIDTH)
    return [row(label, first), *(continued(line) for line in rest)]


def _counted_rows(look: LookRecorded) -> list[str]:
    if look.scalar is None:
        return [row("look", f"{look.look} {_AT_THIS_SET} (counted)")]
    paired = (
        "none" if look.paired_generation is None else f"main generation {look.paired_generation}"
    )
    return [
        row("look", f"{look.look} {_AT_THIS_SET}    outcome {look.outcome}"),
        row("commit", f"{git_short(look.commit)}    paired with {paired}"),
    ]


def _scalar_line(scalar: float, band: CanaryBandView | None) -> str:
    if band is None:
        return f"{scalar:.4f} {_NO_BAND}"
    if band.stale is not None:
        return f"{scalar:.4f} {_STALE_BAND}"
    return f"{scalar:.4f} ± {band.spread:.4f}"


def _this_look(alarm: AlarmDecision) -> list[str]:
    """The decision recorded with the look, in the words the design gives, as one or two lines."""
    match alarm:
        case Unarmed(reason=reason):
            return [f"unarmed ({reason}) -- {_UNARMED_WORDS[reason]}"]
        case Decided(state=DecidedState.FIRED):
            fell = abs(alarm.standard_errors)
            return [
                f"fired -- the canary fell {fell:.1f} standard errors below its baseline;",
                f"the main set's answers {alarm.main.word} (main generation {alarm.main.generation})",
            ]
        case Decided(verdict=Verdict.WORSE):
            return [
                "quiet -- the canary fell, and so did the main set's answers (not the alarm's case)"
            ]
        case Decided():
            return [
                "quiet -- the canary is within its noise of its baseline; "
                f"the main set's answers {alarm.main.word}"
            ]


# --- A measurement, after its record was committed -----------------------------------------------


def measurement_run(done: MeasurementRecorded) -> str:
    kept = f"{done.repeats} kept of {done.repeats_asked} asked"
    runs = _SEPARATOR.join(f"look {run.look} {run.outcome}" for run in done.runs)
    lines = [
        f"{_MEASUREMENT_COMMAND}    topic: {done.topic}",
        "",
        row("corpus", git_short(done.commit)),
        row("repeats", f"{kept}    {_looks_span(done)} {_AT_THIS_SET}"),
        row("runs", runs),
        row("spent", f"${done.cost_usd:.4f}"),
        *_recorded_rows(done),
        row("measurement id", done.measurement_id),
        row("record path", done.record_path),
    ]
    if done.stopped_reason is None:
        lines += ["", *_next_steps(done)]
    return "\n".join(lines)


def _looks_span(done: MeasurementRecorded) -> str:
    if done.first_look == done.looks:
        return f"look {done.looks}"
    return f"looks {done.first_look} to {done.looks}"


def _recorded_rows(done: MeasurementRecorded) -> list[str]:
    """A run that kept fewer than two repeats is still recorded and counted; it says so."""
    match done.repeats:
        case 0:
            return [row("recorded", "no kept repeat: nothing to pool, still counted")]
        case 1:
            return [row("recorded", "one kept repeat: too few for a spread, still counted")]
        case _:
            return []


def _next_steps(done: MeasurementRecorded) -> list[str]:
    """What to do after a kept measurement, from what exists: adopt two, or measure again another day."""
    if done.earlier is not None:
        adopt = (
            f"knotica improve loop --topic {done.topic} --adopt-band {done.earlier} "
            f"{done.measurement_id} --canary --baseline-from mean"
        )
        return [
            f"{NEXT}put these two measurements, taken at {git_short(done.commit)}, into use: {adopt}"
        ]
    again = (
        f"knotica improve eval --canary --repeats {done.repeats_asked} "
        f"--ref {done.commit[:_SHORT_REF]} --topic {done.topic}"
    )
    return [
        f"{NEXT}measure again on another day, at this commit ({git_short(done.commit)}): {again}"
    ]
