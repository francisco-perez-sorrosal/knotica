import type { JSX } from "preact";

import { Icon, type IconName } from "../../icons";
import type { CanaryAlarm, CanaryReport } from "../../types";

/**
 * The canary's two status lines on the SCALAR TREND card: the alarm (a glyph,
 * a lead, then the server's own sentence, the state said once) and the canary's
 * facts.
 * Both sit in one element, `CANARY_STATUS_ID`, which is what both chart canvases
 * are described by, so the text is the canvases' equivalent and shows whether
 * the chart is open or closed.
 *
 * The server decides every state and words every sentence; this file formats
 * the numbers it sent and picks a glyph and a tone for a state it was told. It
 * derives no state, difference or margin. Quiet is not good news -- silence is
 * not absence of damage -- so it takes the neutral tone and no completion glyph.
 */

export const CANARY_STATUS_ID = "observe-canary-status";

const SCALAR_DECIMALS = 4;

/** What an older server's missing `canary` key reads as. */
const NO_CANARY: CanaryReport = { state: "none" };

interface StatusRows {
  readonly topics?: ReadonlyArray<{ topic: string; canary?: CanaryReport }>;
}

/** The topic's canary report, or none when the server predates the key. */
export function canaryReportOf(
  status: StatusRows | null,
  topic: string,
): CanaryReport {
  return (
    status?.topics?.find((row) => row.topic === topic)?.canary ?? NO_CANARY
  );
}

interface AlarmLine {
  readonly icon: IconName | null;
  readonly word: string;
  readonly tone: "neutral" | "warn";
}

/** What the lead names, bold, before the server's sentence. */
const ALARM_SUBJECT = "Canary alarm";

/**
 * The state is said once. The server's sentence for quiet and unarmed already
 * opens with its state ("Quiet: ...", "Unarmed: ..."), and an unloadable
 * canary's alarm is unarmed, so the lead there names only its subject; fired's
 * sentence opens with the fall, so the lead carries the word. Checked against
 * the sentence rather than assumed, so a server that rewords one cannot make
 * the card say it twice, or not at all.
 */
function leadWord(alarm: CanaryAlarm): string {
  return alarm.message.toLowerCase().startsWith(alarm.state)
    ? ALARM_SUBJECT
    : `${ALARM_SUBJECT} ${alarm.state}`;
}

function alarmLine(
  canary: Exclude<CanaryReport, { state: "none" }>,
): AlarmLine {
  const word = leadWord(canary.alarm);
  // An unloadable canary has a glyph of its own: a broken set of files is not
  // an alarm that is merely not armed, and it is not the alarm that fired. The
  // broken circle says "not whole"; a cross read as a control that dismisses.
  if (canary.state === "unloadable") {
    return { icon: "state:pending", word, tone: "warn" };
  }
  return { ...alarmGlyph(canary.alarm), word };
}

function alarmGlyph(alarm: CanaryAlarm): Omit<AlarmLine, "word"> {
  switch (alarm.state) {
    case "fired":
      // The alert glyph: a fired alarm is the most urgent state on the card
      // and must not read as "waiting" (the dotted circle).
      return { icon: "state:blocked", tone: "warn" };
    case "quiet":
      // Quiet is not good news: no completion glyph, no good tone.
      return { icon: null, tone: "neutral" };
    case "unarmed":
      return { icon: "state:unknown", tone: "neutral" };
    default:
      return assertNever(alarm);
  }
}

function assertNever(value: never): never {
  throw new Error(`Unhandled canary alarm: ${JSON.stringify(value)}`);
}

function plural(count: number, noun: string): string {
  return `${count} ${noun}${count === 1 ? "" : "s"}`;
}

/** What the looks are when none is a reading. The band's own count is added
 * only when it says something the looks do not: said alone when it is all of
 * them, it would name the same five twice. */
function repeatsOnly(looks: number, bandRepeats: number | null): string {
  const what =
    looks === 1
      ? "the one a repeat of a noise measurement"
      : "all of them repeats of noise measurements";
  if (bandRepeats === null || bandRepeats <= 0 || bandRepeats > looks) {
    return what;
  }
  return bandRepeats === looks
    ? `${what} that set the band`
    : `${what}, ${bandRepeats} of which set the band`;
}

/**
 * The looks taken, in the server's own count, and what they are made of. The
 * server's `looks` is every reading and every repeat of a noise measurement;
 * `readingCount` is the readings its list holds. The rest are repeats by the
 * server's own definition, so no figure is derived: the line says "the rest".
 * A count the list contradicts (more readings than looks, two reads of
 * different moments) is not used. Null when no look was taken. The clause has
 * no colon of its own: the line it ends may already have one.
 */
function looksClause(
  looks: number,
  readingCount: number | null,
  bandRepeats: number | null,
): string | null {
  if (looks === 0) return null;
  const taken = `${plural(looks, "look")} taken in all`;
  if (readingCount === null || readingCount > looks) return taken;
  if (readingCount === looks) {
    return `${taken}, ${looks === 1 ? "the one a reading" : "all of them readings"}`;
  }
  if (readingCount > 0) {
    const readings =
      readingCount === 1
        ? "1 of them a reading"
        : `${readingCount} of them readings`;
    return `${taken}, ${readings}, the rest repeats of noise measurements`;
  }
  return `${taken}, ${repeatsOnly(looks, bandRepeats)}`;
}

/** `Canary <scalar> ± <spread>`, or the two no-band forms, or no reading yet. */
function scalarText(
  canary: Exclude<CanaryReport, { state: "none" }>,
  readingCount: number | null,
): string {
  if (canary.scalar === null) {
    const noReading =
      readingCount === 0 || (readingCount === null && !canary.looks);
    return noReading
      ? "Canary: no reading yet"
      : "Canary: no scored reading yet";
  }
  const scalar = canary.scalar.toFixed(SCALAR_DECIMALS);
  switch (canary.band.state) {
    case "in_use":
      return `Canary ${scalar} ± ${canary.band.spread.toFixed(SCALAR_DECIMALS)}`;
    case "stale":
      return `Canary ${scalar} (no canary band in use: the adopted band is stale)`;
    case "none":
      return `Canary ${scalar} (no canary band in use)`;
    default:
      return assertNever(canary.band);
  }
}

/** The second line, as plain text (tests read it; the component renders it).
 * Every figure is one the server sent: the canary's baseline is stated here as
 * well as drawn, so the dashed line has a text equivalent. `readingCount` is
 * the length of `metrics_read`'s readings, null while that read is not here. */
export function canaryFactsLine(
  canary: CanaryReport,
  readingCount: number | null = null,
): string {
  if (canary.state === "none") return "";
  if (canary.looks === null) {
    return "Canary: looks are not counted while its manifest cannot be read.";
  }
  if (canary.state === "unloadable") {
    // Nothing of an unloadable canary is a figure to state but the looks.
    const clause = looksClause(canary.looks, readingCount, null);
    return `Canary: ${clause ?? "no looks taken"}`;
  }
  const bandRepeats =
    canary.band.state === "in_use" ? canary.band.repeats : null;
  const parts = [scalarText(canary, readingCount)];
  if (canary.baseline !== null) {
    parts.push(`baseline ${canary.baseline.toFixed(SCALAR_DECIMALS)}`);
  }
  const clause = looksClause(canary.looks, readingCount, bandRepeats);
  if (clause) parts.push(clause);
  return parts.join(" · ");
}

export function CanaryStatus({
  canary,
  readingCount = null,
}: {
  canary: CanaryReport;
  /** How many readings `metrics_read` lists, when it is here. */
  readingCount?: number | null;
}): JSX.Element | null {
  if (canary.state === "none") return null;
  const line = alarmLine(canary);
  return (
    <div
      id={CANARY_STATUS_ID}
      class="canary-status"
      data-state={
        canary.state === "unloadable" ? "unloadable" : canary.alarm.state
      }
    >
      <p class="canary-alarm-line" data-tone={line.tone}>
        {line.icon ? <Icon name={line.icon} size={16} /> : null}
        <strong>{line.word}</strong> <span>{canary.alarm.message}</span>
      </p>
      <p class="canary-facts-line muted">
        {canaryFactsLine(canary, readingCount)}
      </p>
      {canary.alarm.state === "fired" ? (
        <p class="canary-facts-line canary-fix-line">
          <strong>What to do next</strong> {canary.alarm.fix}
        </p>
      ) : null}
    </div>
  );
}
